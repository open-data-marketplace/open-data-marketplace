<script setup lang="ts">
import MarketplaceFilterPanel from '../shared/MarketplaceFilterPanel.vue';
import DomainFilterDropdown from '../shared/DomainFilterDropdown.vue';
import MarketplacePage from '../shared/MarketplacePage.vue';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { anonymousVisitor } from '../../services/accessState';
import { usePersistentViewState } from '../../composables/usePersistentViewState';
import { useConfirmedDeletion } from '../../composables/useConfirmedDeletion';
import { ApiError } from '../../services/auth';
import {
  listBusinessRules,
  listRuleManagementDomains,
  deleteBusinessRule,
  type BusinessRuleListItem,
  type UserDomainReference,
  type BusinessRulePage,
  type BusinessRuleFilters,
} from '../../services/businessRules';
import { listDomains, type Domain } from '../../services/domains';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceIconAction from '../shared/MarketplaceIconAction.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import type { FilterOption } from '../shared/FilterDropdown.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';

import BusinessRuleLinks from './BusinessRuleLinks.vue';

const pageSize = 25;
type Presence = '' | 'true' | 'false';
const page = ref<BusinessRulePage | null>(null);
const domains = ref<Domain[]>([]);
// Management choices never replace the broader discovery filters.
const managementDomains = ref<UserDomainReference[]>([]);
const showActions = computed(() => page.value?.items.some((rule) => canManage(rule)));
const currentRules = computed({
  get: () => page.value?.items ?? [],
  set: (items) => {
    if (page.value) page.value.items = items;
  },
});
const { deletingId, deleteError, deleteSuccess, remove } = useConfirmedDeletion(
  currentRules,
  deleteBusinessRule,
  (rule) => `Business Rule "${rule.name}"`,
  (rule) =>
    `Delete draft Business Rule "${rule.name}" and all its versions and applicability links? Linked Entities, Attributes and Data Quality Checks will not be deleted. This cannot be undone.`,
);
let active = true;
if (!anonymousVisitor.value)
  void listRuleManagementDomains()
    .then((items) => {
      if (active) managementDomains.value = items;
    })
    .catch(() => {});
const createHref = computed(() =>
  domain.value.length === 1 &&
  managementDomains.value.some((item) => item.id === Number(domain.value[0]))
    ? `#business-rules/create?domain=${domain.value[0]}`
    : '#business-rules/create',
);
const savedVersion = new URLSearchParams(window.location.hash.split('?')[1]).get('version');
const domainError = ref('');
const searchText = ref('');
const domain = ref<string[]>([]);
// Exact Domain selections share the same hierarchy without including descendants automatically.
const domainOptions = computed<FilterOption[]>(() => [
  ...domains.value.map((item) => ({
    value: String(item.id),
    label: item.name,
    parentValue: item.parent_domain_id == null ? null : String(item.parent_domain_id),
  })),
  // A restored scope remains visible and clearable if its Domain is absent or failed to load.
  ...domain.value
    .filter((id) => !domains.value.some((item) => String(item.id) === id))
    .map((value) => ({ value, label: 'Selected Data Domain' })),
]);
const status = ref<NonNullable<BusinessRuleFilters['status']> | ''>('');
const checks = ref<Presence>('');
const entities = ref<Presence>('');
const attributes = ref<Presence>('');
const offset = ref(0);
const loading = ref(true);
const error = ref('');
let timer: ReturnType<typeof setTimeout> | undefined;
let requestNumber = 0;
let domainRequest = 0;
let resetting = false;

usePersistentViewState(
  'business-rules',
  { q: searchText, domain, status, checks, entities, attributes, offset },
  {
    domain: { pattern: /^[1-9]\d*$/ },
    status: { values: ['', 'published', 'draft', 'retired'] },
    checks: { values: ['', 'true', 'false'] },
    entities: { values: ['', 'true', 'false'] },
    attributes: { values: ['', 'true', 'false'] },
    offset: { step: pageSize },
  },
);
const hasFilters = computed(
  () =>
    !!(
      searchText.value ||
      domain.value.length ||
      status.value ||
      checks.value ||
      entities.value ||
      attributes.value
    ),
);
const relationshipFields = [
  { id: 'checks', label: 'Data Quality Checks', value: checks },
  { id: 'entities', label: 'Logical Entities', value: entities },
  { id: 'attributes', label: 'Logical Attributes', value: attributes },
];
const presence = (value: Presence) => (value === '' ? undefined : value === 'true');
const typeLabel = (value: string) => value.charAt(0).toUpperCase() + value.slice(1).toLowerCase();

function canManage(rule: BusinessRuleListItem) {
  return managementDomains.value.some((item) => item.id === rule.data_domain_id);
}
function editRule(rule: BusinessRuleListItem) {
  window.location.hash = `business-rules/${rule.id}/edit`;
}
async function removeRule(rule: BusinessRuleListItem) {
  // Reload filtered totals and bound the current page after the confirmed server deletion.
  await remove(rule);
  if (deleteSuccess.value) await load();
}

async function loadDomains() {
  const current = ++domainRequest;
  domainError.value = '';
  try {
    const result = await listDomains();
    if (current === domainRequest) domains.value = result;
  } catch {
    if (current === domainRequest) domainError.value = 'Data Domains could not be loaded.';
  }
}

async function load() {
  // Invalidate older requests immediately; a slow response never replaces a newer filter selection.
  const current = ++requestNumber;
  loading.value = true;
  error.value = '';
  try {
    const result = await listBusinessRules({
      search: searchText.value.trim() || undefined,
      data_domain_id: domain.value.length === 1 ? Number(domain.value[0]) : undefined,
      ...(domain.value.length > 1 ? { data_domain_ids: domain.value.map(Number) } : {}),
      status: status.value || undefined,
      has_data_quality_checks: presence(checks.value),
      has_logical_entities: presence(entities.value),
      has_logical_attributes: presence(attributes.value),
      offset: offset.value,
      limit: pageSize,
      sort_by: 'name',
      sort_direction: 'asc',
    });
    if (current !== requestNumber) return;
    if (offset.value > 0 && offset.value >= result.total) {
      offset.value = Math.max(0, Math.floor((result.total - 1) / pageSize) * pageSize);
      void load();
      return;
    }
    page.value = result;
  } catch (caught) {
    if (current !== requestNumber) return;
    page.value = null;
    error.value =
      caught instanceof ApiError && caught.status === 401
        ? 'Sign in to browse Business Rules.'
        : caught instanceof ApiError && caught.status === 403
          ? 'You do not have permission to browse Business Rules.'
          : 'Business Rules could not be loaded. Please try again.';
  } finally {
    if (current === requestNumber) loading.value = false;
  }
}

function resetFilters() {
  // Clear sidebar choices while preserving the current search and table ordering.
  resetting = true;
  clearTimeout(timer);
  domain.value = [];
  status.value = checks.value = entities.value = attributes.value = '';
  offset.value = 0;
  resetting = false;
  void load();
}

function changePage(next: number) {
  offset.value = (next - 1) * pageSize;
  void load();
}

watch(
  searchText,
  () => {
    if (resetting) return;
    requestNumber++;
    loading.value = true;
    offset.value = 0;
    clearTimeout(timer);
    timer = setTimeout(() => void load(), 250);
  },
  { flush: 'sync' },
);
watch(
  [domain, status, checks, entities, attributes],
  () => {
    if (resetting) return;
    clearTimeout(timer);
    offset.value = 0;
    void load();
  },
  { flush: 'sync' },
);

void load();
void loadDomains();
onBeforeUnmount(() => {
  active = false;
  requestNumber++;
  domainRequest++;
  clearTimeout(timer);
});
</script>

<template>
  <MarketplacePage
    class="business-rules"
    hero-family="business-rule"
    background="image"
    title-id="business-rules-title"
    hero-class="business-rules__hero"
    breadcrumb-route="business-rules"
    ><template #header
      ><MarketplacePageHeader
        hero-family="business-rule"
        embedded
        variant="banner"
        title="Business rules"
        title-id="business-rules-title"
        description="Discover governed rules across all Data Domains."
        brand-message="Clear rules. Trusted decisions."
        :show-brand-statement="true"
      >
        <template #leading>
          <EntityIcon
            entity-type="business_rule"
            size="xl"
            variant="soft"
            class="entity-hero-icon"
          />
        </template> </MarketplacePageHeader
    ></template>
    <MarketplaceDetailLayout
      sidebar="filter"
      position="left"
      collapse="navigation"
      class="business-rules__layout"
    >
      <MarketplaceFilterPanel
        :active-count="[domain.length, status, checks, entities, attributes].filter(Boolean).length"
        class="business-rules__filters"
        aria-label="Filter rules"
        :clear-disabled="!hasFilters"
        @clear="resetFilters"
      >
        <template #search
          ><MarketplaceSearchField
            id="business-rules-search"
            v-model="searchText"
            label="Search business rules"
            placeholder="Search business rules"
            class="business-rules__search"
            compact
        /></template>

        <DomainFilterDropdown
          id="business-rules-domain-filter"
          v-model="domain"
          :options="domainOptions"
        />
        <div v-if="domainError" role="alert" class="business-rules__domain-error">
          <p>{{ domainError }}</p>
          <button type="button" @click="loadDomains">Retry Data Domains</button>
        </div>
        <label class="business-rules__field marketplace-filter-panel__field">
          <span>Status</span>
          <select v-model="status" aria-label="Status">
            <option value="">All statuses</option>
            <option value="published">Published</option>
            <option value="draft">Draft</option>
            <option value="retired">Retired</option>
          </select>
        </label>
        <fieldset class="business-rules__relationships">
          <legend>Linked to</legend>
          <label
            v-for="field in relationshipFields"
            :key="field.id"
            class="business-rules__field marketplace-filter-panel__field"
          >
            <span>{{ field.label }}</span>
            <select v-model="field.value.value" :aria-label="field.label">
              <option value="">Any</option>
              <option value="true">Linked</option>
              <option value="false">Not linked</option>
            </select>
          </label>
        </fieldset>
        <template #footer
          ><p class="business-rules__filter-note">
            Filters apply to the latest version of each rule.
          </p></template
        >
      </MarketplaceFilterPanel>
      <section class="business-rules__results" aria-label="Business Rules" :aria-busy="loading">
        <header class="business-rules__results-heading">
          <a
            v-if="managementDomains.length"
            :href="createHref"
            class="button button-secondary business-rules__create"
            >+ Create business rule</a
          >
          <h2>
            Business rules<span v-if="page && !error && !loading">
              ({{ page.total.toLocaleString() }})</span
            >
          </h2>
          <p>Browse the latest version of each rule and its linked logical concepts and checks.</p>
        </header>
        <p v-if="savedVersion" role="status">
          Business Rule version {{ savedVersion }} saved successfully.
        </p>
        <p v-if="deleteError" class="business-rules__delete-error" role="alert">
          {{ deleteError }}
        </p>
        <p v-if="deleteSuccess" role="status">{{ deleteSuccess }}</p>
        <div
          v-if="page && !loading && !error"
          class="business-rules__summary"
          aria-label="Filtered totals"
        >
          <span
            >{{ page.summary.rule_count }}
            {{ page.summary.rule_count === 1 ? 'rule' : 'rules' }}</span
          >
          <span
            >{{ page.summary.domain_count }}
            {{ page.summary.domain_count === 1 ? 'Data Domain' : 'Data Domains' }}</span
          >
          <span>{{ page.summary.linked_check_rule_count }} with linked checks</span>
        </div>
        <p v-if="loading" class="business-rules__state" role="status">Loading Business Rules…</p>
        <div
          v-else-if="error"
          class="business-rules__state business-rules__state--error"
          role="alert"
        >
          <p>{{ error }}</p>
          <button type="button" @click="load">Retry</button>
        </div>
        <div
          v-else-if="!page?.items.length"
          class="business-rules__state marketplace-empty-panel"
          role="status"
        >
          <h3 class="marketplace-empty-heading">
            {{ hasFilters ? 'No business rules match your filters' : 'No business rules yet' }}
          </h3>
          <p class="marketplace-empty-description">
            {{
              hasFilters
                ? 'Try another search or clear your filters.'
                : 'Business rules appear here once they are added to a domain you can access.'
            }}
          </p>
          <button v-if="hasFilters" type="button" @click="resetFilters">Clear filters</button>
          <a
            v-else-if="managementDomains.length"
            :href="createHref"
            class="button button-secondary"
          >
            Create business rule
          </a>
        </div>
        <template v-else>
          <MarketplaceTableSurface
            label="Business Rule catalogue"
            compact
            class="business-rules__table"
          >
            <colgroup>
              <col class="business-rules__col-rule" />
              <col class="business-rules__col-domain" />
              <col class="business-rules__col-type" />
              <col class="business-rules__col-status" />
              <col class="business-rules__col-links" />
              <col v-if="showActions" class="business-rules__col-actions" />
            </colgroup>
            <thead>
              <tr>
                <th scope="col">Business rule</th>
                <th scope="col">Data Domain</th>
                <th scope="col">Type</th>
                <th scope="col">Status</th>
                <th scope="col">Linked to</th>
                <th v-if="showActions" scope="col" class="business-rules__actions-cell">
                  <span class="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="rule in page.items" :key="rule.id">
                <td>
                  <div class="business-rules__rule">
                    <EntityIcon entity-type="business_rule" size="sm" variant="soft" />
                    <div>
                      <a class="business-rules__detail-link" :href="`#business-rules/${rule.id}`"
                        ><strong>{{ rule.name }}</strong></a
                      >
                      <p class="business-rules__description" :title="rule.description ?? undefined">
                        {{ rule.description || 'No description provided.' }}
                      </p>
                      <p class="business-rules__identity">
                        <span class="business-rules__code" :title="rule.code || rule.rule_key">{{
                          rule.code || rule.rule_key
                        }}</span
                        ><span>· v{{ rule.version }}</span>
                      </p>
                    </div>
                  </div>
                </td>
                <td>
                  <a :href="`#domains/${rule.data_domain_id}`">{{ rule.data_domain_name }}</a>
                </td>
                <td>{{ typeLabel(rule.rule_type) }}</td>
                <td>
                  <MarketplaceStatusBadge
                    :label="typeLabel(rule.status)"
                    :tone="
                      rule.status === 'published'
                        ? 'success'
                        : rule.status === 'draft'
                          ? 'warning'
                          : 'neutral'
                    "
                  />
                </td>
                <td>
                  <BusinessRuleLinks :rule="rule" />
                </td>
                <td v-if="showActions" class="business-rules__actions-cell">
                  <div v-if="canManage(rule)" class="business-rules__row-actions">
                    <MarketplaceIconAction
                      name="pencil"
                      :label="`Edit ${rule.name}`"
                      :disabled="deletingId !== null"
                      @click="editRule(rule)"
                    />
                    <MarketplaceIconAction
                      name="trash"
                      :label="
                        deletingId === rule.id ? `Deleting ${rule.name}` : `Delete ${rule.name}`
                      "
                      :title="
                        rule.can_delete
                          ? `Delete ${rule.name}`
                          : 'Only never-published draft rules in Data Domains you can manage can be deleted.'
                      "
                      :disabled="deletingId !== null || !rule.can_delete"
                      danger
                      @click="removeRule(rule)"
                    />
                  </div>
                </td>
              </tr>
            </tbody>
          </MarketplaceTableSurface>
          <TechnicalMetadataPagination
            :offset="offset"
            :count="page.items.length"
            :total="page.total"
            :page-size="pageSize"
            singular="rule"
            plural="rules"
            :loading="loading"
            @page="changePage"
          />
        </template>
        <p class="business-rules__supporting-note">
          Linked checks indicate implementation or evidence, not a quality score.
        </p>
      </section>
    </MarketplaceDetailLayout></MarketplacePage
  >
</template>

<style scoped>
.business-rules__actions-cell {
  text-align: right;
}
.business-rules__row-actions {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
}
.business-rules__col-actions {
  width: calc(var(--space-10) + var(--space-6));
}
.business-rules__create {
  grid-column: 2;
  grid-row: 1;
  justify-self: end;
}
.business-rules a.button.business-rules__create {
  /* Keep catalogue creation a white action while retaining ordinary link navigation. */
  border-color: var(--standard-action-border);
  background: var(--standard-action-background);
  color: var(--standard-action-text);
}
.business-rules a.button.business-rules__create:hover {
  border-color: var(--focus-ring);
  background: var(--standard-action-hover-background);
  color: var(--standard-action-text);
  text-decoration: none;
}
.business-rules a.button.business-rules__create:active {
  background: var(--bg-hover);
}
.business-rules {
  min-height: 100%;
  padding-bottom: var(--space-7);
}
.business-rules :deep(.domains-hero__actions) {
  padding-left: var(--space-5);
  border-left: var(--border-width) solid var(--entity-business-rule-color);
}
.business-rules__layout {
  padding-top: var(--layout-section-gap);
}
.business-rules__results {
  min-width: 0;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);

  display: grid;
  gap: var(--space-3);
}

.business-rules h2 {
  margin: 0;
  font-size: var(--font-size-card-title);
  color: var(--fg-primary);
  font-weight: var(--font-weight-semibold);
  line-height: var(--line-height-heading);
}
.business-rules__reset {
  padding: var(--space-2);
  border: 0;
  background: transparent;
  color: var(--entity-business-rule-color);
  font-weight: var(--font-weight-semibold);
  cursor: pointer;
}
.business-rules__reset:disabled {
  opacity: var(--disabled-opacity);
  cursor: default;
}

.business-rules__search {
  align-self: end;
}

.business-rules :is(select, button):focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}

.business-rules__relationships {
  display: grid;
  gap: var(--space-4);
}

.business-rules__supporting-note,
.business-rules__results-heading p,
.business-rules__rule p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
.business-rules__supporting-note {
  font-style: italic;
}
.business-rules__results-heading {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: var(--space-1) var(--space-3);
  align-items: center;
}
.business-rules__results-heading h2 {
  grid-column: 1;
  grid-row: 1;
}
.business-rules__results-heading p {
  grid-column: 1 / -1;
}
@media (max-width: 600px) {
  .business-rules__results-heading {
    grid-template-columns: minmax(0, 1fr);
  }
  .business-rules__create {
    grid-column: 1;
    grid-row: 3;
    justify-self: start;
  }
}
.business-rules__summary {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  background: var(--entity-business-rule-background);
  color: var(--entity-business-rule-color);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
}
.business-rules__summary span + span {
  border-left: var(--border-width) solid currentColor;
  padding-left: var(--space-3);
}
.business-rules__table {
  border: 0;
  border-radius: 0;
}
.business-rules__table :deep(table) {
  min-width: var(--business-rule-table-min-width);
}
.business-rules__table :deep(th) {
  height: auto;
  padding: var(--space-2);
  background: var(--bg-subtle);
  color: var(--fg-primary);
  white-space: nowrap;
}
.business-rules__table :deep(td) {
  padding: var(--space-3) var(--space-2);
  font-size: var(--font-size-caption);
}
.business-rules__col-rule {
  width: 32%;
}
.business-rules__col-domain {
  width: 14%;
}
.business-rules__col-type {
  width: 13%;
}
.business-rules__col-status {
  width: 11%;
}
.business-rules__col-links {
  width: 30%;
}
.business-rules__rule {
  display: flex;
  align-items: start;
  gap: var(--space-3);
}
.business-rules__rule > div {
  min-width: 0;
}
.business-rules__rule strong {
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
}
.business-rules__description {
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 1;
}
.business-rules__code {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.business-rules__identity {
  display: flex;
  gap: var(--space-1);
}
.business-rules__identity > span:last-child {
  flex-shrink: 0;
  white-space: nowrap;
}
.business-rules__table a {
  color: var(--fg-primary);
  text-decoration: none;
}
.business-rules__table a:hover {
  color: var(--entity-business-rule-color);
  text-decoration: underline;
}
.business-rules__state {
  color: var(--fg-secondary);
}
.business-rules__state:where(:not(.marketplace-empty-panel)) {
  display: grid;
  min-height: var(--space-9);
  align-content: center;
  justify-items: center;
  gap: var(--space-3);
  padding-block: var(--space-7);
  text-align: center;
}
.business-rules__state :is(p, h3) {
  margin: 0;
}
.business-rules__state--error,
.business-rules__delete-error,
.business-rules__domain-error {
  color: var(--status-danger);
}
.business-rules__state button,
.business-rules__domain-error button {
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  cursor: pointer;
}
@media (max-width: 900px) {
  .business-rules :deep(.domains-hero__actions) {
    padding-left: 0;
    border-left: 0;
  }

  .business-rules__relationships {
    grid-column: 1 / -1;
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
@media (max-width: 540px) {
  .business-rules__relationships {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

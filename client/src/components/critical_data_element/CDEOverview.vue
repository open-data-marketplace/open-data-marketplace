<script setup lang="ts">
import MarketplaceFilterPanel from '../shared/MarketplaceFilterPanel.vue';
import MarketplacePage from '../shared/MarketplacePage.vue';
import { usePersistentViewState } from '../../composables/usePersistentViewState';
import { anonymousVisitor } from '../../services/accessState';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import ClassificationBadge from '../classification/ClassificationBadge.vue';
import { useClassifications } from '../../composables/useClassifications';
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { Landmark, Clock, ArrowRight } from '@lucide/vue';
import { entityVisual } from '../shared/entityVisuals';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import MarketplacePrimaryAction from '../shared/MarketplacePrimaryAction.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import AppSelect from '../shared/AppSelect.vue';
import DomainFilterDropdown from '../shared/DomainFilterDropdown.vue';
import UserSelect from '../shared/UserSelect.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import UserLink from '../shared/UserLink.vue';
import { getUserIdentities } from '../../services/auth';
import { listDomains, type Domain } from '../../services/domains';
import {
  listCDEs,
  getCDEOptions,
  getCDEStatistics,
  cdeLabel,
  cdeCriticalityTone,
  cdeStatusTone,
  type CDE,
  type CDEOptions,
  type CDEStatistics,
} from '../../services/criticalDataElements';
import CDEFormDialog from './CDEFormDialog.vue';
import { formatDate } from '../use_case/useCasePresentation';
import './cde.css';
const emit = defineEmits<{ navigate: [route: string] }>();
// Keep the established CDE URL field names while sharing the catalogue state contract.
const search = ref('');
const enterpriseOnly = ref('');
const scope = computed({
  get: () =>
    enterpriseOnly.value === 'true'
      ? 'enterprise'
      : enterpriseOnly.value === 'false'
        ? 'domain'
        : 'all',
  set: (value: string) => {
    enterpriseOnly.value = value === 'enterprise' ? 'true' : value === 'domain' ? 'false' : '';
  },
});
const domain = ref<string[]>([]);
const criticality = ref('');
const status = ref('');
const owner = ref<number | null>(null);
const steward = ref<number | null>(null);
const due = ref(false);
// A narrowed designation list should offer a way back to the full catalogue.
const hasFilters = computed(() =>
  [
    search.value.trim(),
    scope.value !== 'all',
    domain.value.length,
    criticality.value,
    status.value,
    owner.value,
    steward.value,
    due.value,
  ].some(Boolean),
);
const sort = ref('updated');
const offset = ref(0);
const rows = ref<CDE[]>([]);
// Only confidentiality is resolved here; the existing criticality and governance filters remain authoritative.
const classificationBatch = useClassifications(() =>
  rows.value.map((row) => ({ target_type: 'CRITICAL_DATA_ELEMENT' as const, target_id: row.id })),
);
const {
  items: classifications,
  loading: classificationsLoading,
  error: classificationsError,
} = classificationBatch;
const total = ref(0);
const stats = ref<CDEStatistics | null>(null);
const options = ref<CDEOptions>({ enterprise: false, domains: [] });
const domains = ref<Domain[]>([]);
const people = ref(new Map<number, string>());
const loading = ref(true);
const error = ref('');
const notice = ref('');
const formOpen = ref(false);
const ready = ref(false);
const pageSize = 10;
let generation = 0;
let controller: AbortController | undefined;
let timer: ReturnType<typeof setTimeout> | undefined;
const canCreate = computed(() => options.value.enterprise || options.value.domains.length > 0);
const domainOptions = computed(() => [
  ...domains.value.map((d) => ({
    value: String(d.id),
    label: d.name,
    parentValue: d.parent_domain_id == null ? null : String(d.parent_domain_id),
  })),
]);
const counts = computed(() => [
  { label: 'Total CDEs', value: stats.value?.total, entityType: 'critical_data_element' as const },
  { label: 'Enterprise CDEs', value: stats.value?.enterprise, icon: Landmark },
  // Domain totals retain their existing badge treatment and use the canonical Data Domain glyph.
  { label: 'Domain CDEs', value: stats.value?.domain, icon: entityVisual('data_domain').component },
  { label: 'Due for review', value: stats.value?.due_for_review, icon: Clock },
]);
function parameters() {
  // Optional filters never turn an omitted domain into an enterprise designation.
  const p = new URLSearchParams({
    offset: String(offset.value),
    limit: String(pageSize),
    sort: sort.value,
  });
  if (search.value.trim()) p.set('search', search.value.trim());
  if (scope.value !== 'all') p.set('enterprise_only', String(scope.value === 'enterprise'));
  if (scope.value !== 'enterprise') {
    for (const id of domain.value)
      p.append(domain.value.length === 1 ? 'data_domain_id' : 'data_domain_ids', id);
  }
  if (criticality.value) p.set('criticality', criticality.value);
  if (status.value) p.set('status', status.value);
  if (owner.value) p.set('owner_id', String(owner.value));
  if (steward.value) p.set('steward_id', String(steward.value));
  if (due.value) p.set('due_for_review', 'true');
  return p;
}
async function load() {
  // Abort obsolete requests so rapid filter changes cannot restore an older page.
  controller?.abort();
  controller = new AbortController();
  const signal = controller.signal;
  const current = ++generation;
  loading.value = true;
  error.value = '';
  const params = parameters();

  try {
    const page = await listCDEs(params, signal);
    const users = await getUserIdentities(page.items.map((r) => r.owner_id));
    if (current !== generation) return;
    if (offset.value > 0 && offset.value >= page.total) {
      offset.value = Math.max(0, Math.floor((page.total - 1) / pageSize) * pageSize);
      void load();
      return;
    }
    rows.value = page.items;
    total.value = page.total;
    people.value = new Map(
      users.map((u) => [u.id, `${u.firstname} ${u.lastname}`.trim() || u.username]),
    );
  } catch (caught) {
    if (current === generation && !signal.aborted)
      error.value = caught instanceof Error ? caught.message : 'Unable to load CDEs.';
  } finally {
    if (current === generation) loading.value = false;
  }
}
async function initialize() {
  // Statistics and scope authority are independent of the current filtered result page.
  error.value = '';
  const current = generation;
  try {
    const [s, o, d] = await Promise.all([getCDEStatistics(), getCDEOptions(), listDomains()]);
    if (current !== generation) return;
    stats.value = s;
    options.value = o;
    domains.value = d;
    ready.value = true;
    await load();
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'Unable to load CDEs.';
    loading.value = false;
  }
}
function clearFilters() {
  // Reset optional filters without changing the catalogue destination.
  const changed = !!(
    scope.value !== 'all' ||
    domain.value.length ||
    criticality.value ||
    status.value ||
    owner.value ||
    steward.value ||
    due.value
  );
  scope.value = 'all';
  domain.value = [];
  criticality.value = '';
  status.value = '';
  owner.value = null;
  steward.value = null;
  due.value = false;
  // Clear all also recovers an out-of-range page when no other filters changed.
  if (offset.value !== 0) {
    offset.value = 0;
    if (!changed) {
      clearTimeout(timer);
      void load();
    }
  }
}
function page(number: number) {
  /* The server applies the same filters before counting and pagination. */ offset.value =
    (number - 1) * pageSize;
  void load();
}
async function saved() {
  /* Refresh live totals after a confirmed designation. */ formOpen.value = false;
  notice.value = 'Critical Data Element designated as proposed.';
  offset.value = 0;
  await initialize();
}
usePersistentViewState(
  'critical-data-elements',
  {
    search,
    enterprise_only: enterpriseOnly,
    data_domain_id: domain,
    criticality,
    status,
    owner_id: owner,
    steward_id: steward,
    due_for_review: due,
    sort,
    offset,
  },
  {
    data_domain_id: { pattern: /^[1-9]\d*$/ },
    enterprise_only: { values: ['', 'true', 'false'] },
    criticality: { values: ['', 'MEDIUM', 'HIGH', 'CRITICAL'] },
    status: { values: ['', 'PROPOSED', 'APPROVED', 'RETIRED'] },
    sort: { values: ['updated', 'name-asc', 'name-desc', 'review'] },
    offset: { step: pageSize },
  },
);
watch([search, scope, domain, criticality, status, owner, steward, due, sort], () => {
  // Debounce text and selector changes while immediately invalidating stale responses.
  if (!ready.value) return;
  controller?.abort();
  ++generation;
  loading.value = true;
  offset.value = 0;
  clearTimeout(timer);
  timer = setTimeout(() => void load(), 250);
});
onMounted(initialize);
onBeforeUnmount(() => {
  /* Leave no work attached to a departed overview. */ ++generation;
  controller?.abort();
  clearTimeout(timer);
});
</script>
<template>
  <MarketplacePage
    as="section"
    class="cde-overview"
    hero-family="critical-data-element"
    background="image"
    title-id="cde-overview-title"
    hero-class="cde-overview__hero"
    breadcrumb-route="critical-data-elements"
    ><template #header
      ><MarketplacePageHeader
        hero-family="critical-data-element"
        embedded
        action-scope="page"
        variant="banner"
        title="Critical data elements"
        title-id="cde-overview-title"
        description="Manage enterprise and domain-critical business information."
        :show-brand-statement="true"
      >
        <template #action>
          <MarketplacePrimaryAction
            v-if="canCreate"
            label="Designate CDE"
            @click="formOpen = true"
          />
        </template>
      </MarketplacePageHeader>
    </template>
    <div class="cde-page">
      <p v-if="notice" class="tag-notice" role="status">{{ notice }}</p>
      <MarketplaceDetailLayout
        sidebar="filter"
        position="left"
        collapse="navigation"
        class="cde-layout"
      >
        <MarketplaceFilterPanel
          class="cde-filters"
          aria-label="CDE filters"
          :active-count="
            [enterpriseOnly, domain.length, criticality, status, owner, steward, due].filter(
              Boolean,
            ).length
          "
          @clear="clearFilters"
        >
          <template #search>
            <MarketplaceSearchField
              id="cde-search"
              v-model="search"
              class="cde-filter-search"
              label="Search by Business Term"
              placeholder="Search business terms..."
              compact
            />
          </template>
          <fieldset aria-describedby="cde-scope-help">
            <legend>Scope</legend>
            <label v-for="choice in ['all', 'enterprise', 'domain']" :key="choice"
              ><input v-model="scope" type="radio" name="scope" :value="choice" />{{
                cdeLabel(choice)
              }}</label
            >
            <p id="cde-scope-help" class="cde-filter-help">
              Enterprise CDEs are governed by administrators and apply across domains.
            </p>
          </fieldset>
          <DomainFilterDropdown
            id="filter-domain"
            v-model="domain"
            :options="domainOptions"
            :disabled="scope === 'enterprise'"
          />
          <AppSelect
            id="filter-criticality"
            v-model="criticality"
            label="Criticality"
            :options="[
              { value: '', label: 'All criticalities' },
              ...['CRITICAL', 'HIGH', 'MEDIUM'].map((value) => ({ value, label: cdeLabel(value) })),
            ]"
          />
          <AppSelect
            id="filter-status"
            v-model="status"
            label="Status"
            :options="[
              { value: '', label: 'All statuses' },
              ...['PROPOSED', 'APPROVED', 'RETIRED'].map((value) => ({
                value,
                label: cdeLabel(value),
              })),
            ]"
          />
          <UserSelect
            v-if="!anonymousVisitor"
            id="filter-owner"
            v-model="owner"
            label="Business owner"
            :options="[{ value: null, label: 'All owners' }]"
          />
          <UserSelect
            v-if="!anonymousVisitor"
            id="filter-steward"
            v-model="steward"
            label="Data steward"
            :options="[{ value: null, label: 'All stewards' }]"
          />
          <label class="marketplace-filter-panel__option"
            ><input v-model="due" type="checkbox" /> Due for review</label
          >
          <template #footer
            ><p v-if="!loading && !error">{{ total }} critical data elements in scope</p></template
          >
        </MarketplaceFilterPanel>
        <div class="cde-results">
          <p v-if="error" class="tag-error" role="alert">
            {{ error }} <button class="cde-link" @click="initialize">Retry</button>
          </p>
          <section class="cde-card cde-results-card" :aria-busy="loading">
            <div class="cde-toolbar">
              <h2>
                Critical data elements<span v-if="!loading && !error"> ({{ total }})</span>
              </h2>
              <div class="cde-results-actions">
                <a class="cde-link" href="#classifications"
                  >Explore confidentiality classifications →</a
                >
                <AppSelect
                  id="cde-sort"
                  v-model="sort"
                  label="Sort CDEs"
                  label-hidden
                  :options="[
                    { value: 'updated', label: 'Recently updated' },
                    { value: 'name-asc', label: 'Business term (A–Z)' },
                    { value: 'name-desc', label: 'Business term (Z–A)' },
                    { value: 'review', label: 'Review date (soonest)' },
                  ]"
                />
              </div>
            </div>
            <!-- Catalogue totals support discovery without a separate introductory card stack. -->
            <dl class="cde-statistics" aria-label="CDE catalogue totals">
              <div v-for="item in counts" :key="item.label" class="cde-stat">
                <dt>
                  <EntityIconBadge
                    v-if="item.entityType"
                    :entity-type="item.entityType"
                    size="small"
                  />
                  <EntityIconBadge v-else :icon="item.icon" size="small" />
                  {{ item.label }}
                </dt>
                <dd>
                  <strong
                    :class="{ 'cde-review-due': item.label === 'Due for review' && !!item.value }"
                    >{{ item.value ?? '—' }}</strong
                  >
                </dd>
              </div>
            </dl>
            <p v-if="loading" class="cde-state" role="status">Loading Critical data elements…</p>
            <div v-else-if="!error && !rows.length" class="cde-state marketplace-empty-row">
              <span class="marketplace-empty-message">{{
                hasFilters
                  ? 'No critical data elements match your filters.'
                  : 'No critical data elements yet. Business terms appear here once they receive a critical data element designation.'
              }}</span>
              <button
                v-if="hasFilters"
                class="text-link"
                type="button"
                @click="
                  search = '';
                  clearFilters();
                "
              >
                Clear filters
              </button>
            </div>
            <MarketplaceTableSurface v-else-if="!error" label="Critical data elements" compact
              ><thead>
                <tr>
                  <th>Business term</th>
                  <th>Scope</th>
                  <th>Data domain</th>
                  <th>Criticality</th>
                  <th>Classification</th>
                  <th>Status</th>
                  <th>Owner</th>
                  <th>Review date</th>
                  <th><span class="sr-only">Details</span></th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in rows" :key="row.id">
                  <td>
                    <a class="cde-term-link" :href="`#business-terms/${row.business_term_id}`"
                      ><EntityIconBadge entity-type="critical_data_element" size="small" />{{
                        row.business_term.name
                      }}</a
                    >
                  </td>
                  <td>
                    <MarketplaceStatusBadge
                      :label="row.is_enterprise ? 'Enterprise' : 'Domain'"
                      :tone="row.is_enterprise ? 'info' : 'success'"
                    />
                  </td>
                  <td>{{ row.data_domain?.name ?? 'All domains' }}</td>
                  <td>
                    <MarketplaceStatusBadge
                      :label="cdeLabel(row.criticality)"
                      :tone="cdeCriticalityTone(row.criticality)"
                    />
                  </td>
                  <td>
                    <ClassificationBadge
                      :result="classifications.get(`CRITICAL_DATA_ELEMENT:${row.id}`)"
                      linked
                      v-if="classifications.get(`CRITICAL_DATA_ELEMENT:${row.id}`)"
                      :code="
                        classifications.get(`CRITICAL_DATA_ELEMENT:${row.id}`)!
                          .effective_classification.code
                      "
                    /><span v-else>{{ classificationsLoading ? 'Loading…' : 'Unavailable' }}</span>
                  </td>
                  <td>
                    <MarketplaceStatusBadge
                      :label="cdeLabel(row.status)"
                      :tone="cdeStatusTone(row.status)"
                    />
                  </td>
                  <td>
                    <UserLink
                      :user-id="row.owner_id"
                      :display-name="people.get(row.owner_id ?? 0) ?? 'Not assigned'"
                    />
                  </td>
                  <td>
                    <time v-if="row.review_date" :datetime="row.review_date">{{
                      formatDate(row.review_date)
                    }}</time
                    ><span v-else>Not scheduled</span>
                  </td>
                  <td>
                    <a
                      class="cde-link cde-detail-link"
                      :href="`#critical-data-elements/${row.id}`"
                      :aria-label="`View CDE ${row.business_term.name}`"
                      @click.prevent="emit('navigate', `critical-data-elements/${row.id}`)"
                      >View CDE<ArrowRight aria-hidden="true"
                    /></a>
                  </td>
                </tr></tbody
            ></MarketplaceTableSurface>
            <p v-if="classificationsError" class="tag-error" role="alert">
              {{ classificationsError }}
              <button class="cde-link" @click="classificationBatch.reload">
                Retry classifications
              </button>
            </p>
            <TechnicalMetadataPagination
              v-if="!loading && !error"
              :offset="offset"
              :count="rows.length"
              :total="total"
              :page-size="pageSize"
              singular="CDE"
              plural="CDEs"
              :loading="loading"
              @page="page"
            />
          </section>
        </div>
      </MarketplaceDetailLayout>
      <CDEFormDialog
        v-if="formOpen"
        :options="options"
        @close="formOpen = false"
        @saved="saved"
      /></div
  ></MarketplacePage>
</template>

<style scoped>
.cde-filters .cde-filter-search:focus-within {
  border-color: var(--focus-ring);
  outline: none;
  box-shadow: none;
}
</style>

<script setup lang="ts">
import MarketplaceFilterPanel from '../shared/MarketplaceFilterPanel.vue';
import DomainFilterDropdown from '../shared/DomainFilterDropdown.vue';
import MarketplacePage from '../shared/MarketplacePage.vue';
import MarketplaceActionsMenu from '../shared/MarketplaceActionsMenu.vue';
import { Upload, FileText, ArrowRight } from '@lucide/vue';
import { getLogicalImportOptions } from '../../services/logicalModelImport';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { usePersistentViewState } from '../../composables/usePersistentViewState';
import { useConfirmedDeletion } from '../../composables/useConfirmedDeletion';
import { ApiError } from '../../services/auth';
import {
  listLogicalDataModels,
  deleteLogicalDataModel,
  type LogicalDataModelListOptions,
} from '../../services/logicalDataModels';
import type { LogicalDataModelBrowsePage } from '../../services/generated/logical_data_model_browse_page';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import MarketplaceIconAction from '../shared/MarketplaceIconAction.vue';
import type { AppSelectOption } from '../shared/AppSelect.vue';
import { listDomains, type Domain } from '../../services/domains';

const pageSize = 25;
const page = ref<LogicalDataModelBrowsePage | null>(null);
const searchText = ref('');
const search = ref('');
const domain = ref<string[]>([]);
const domainHierarchy = ref<Domain[]>([]);
const domainHierarchyError = ref('');
let domainHierarchyRequest = 0;
// Keep published-model choices and Unassigned, adding only the ancestors needed to group them.
const domainOptions = computed(() => {
  const byValue = new Map(domainHierarchy.value.map((item) => [String(item.id), item]));
  const options = new Map<string, AppSelectOption<string>>(
    (page.value?.filters.domains ?? []).map((item) => [
      item.value,
      {
        value: item.value,
        label: item.label,
        parentValue: byValue.get(item.value)?.parent_domain_id?.toString(),
      },
    ]),
  );
  for (const item of [...options.values()]) {
    let parentValue = item.parentValue;
    while (parentValue && !options.has(parentValue)) {
      const parent = byValue.get(parentValue);
      if (!parent) break;
      const nextParent = parent.parent_domain_id?.toString();
      // A Domain without published models provides context, not a new selectable model scope.
      options.set(parentValue, {
        value: parentValue,
        label: parent.name,
        parentValue: nextParent,
        disabled: true,
      });
      parentValue = nextParent;
    }
  }
  return [...options.values()];
});
// The server projects import availability from the signed-in person's governance scope.
const canImport = ref(false);
const deletableModelIds = ref(new Set<number>());
const actionsError = ref('');
const currentModels = computed({
  get: () => page.value?.items ?? [],
  set: (items) => {
    if (page.value) page.value.items = items;
  },
});
const { deletingId, deleteError, deleteSuccess, remove } = useConfirmedDeletion(
  currentModels,
  deleteLogicalDataModel,
  (model) => `Logical Data Model "${model.name}"`,
  (model) =>
    `Delete Logical Data Model "${model.name}" and all its Entities, Attributes, Data Types and owned Relationships? Linked business and physical records will not be deleted. Referenced models cannot be deleted. This cannot be undone.`,
);
const importOptionsAbort = new AbortController();
void getLogicalImportOptions(importOptionsAbort.signal)
  .then((options) => {
    canImport.value = options.can_import;
    deletableModelIds.value = new Set(
      options.models.filter((model) => model.can_delete).map((model) => model.id),
    );
  })
  .catch(() => {
    canImport.value = false;
    if (!importOptionsAbort.signal.aborted)
      actionsError.value = 'Logical Data Model actions could not be loaded. Reload to try again.';
  });
const status = ref<'' | 'published'>('');
// Only user-selected criteria can turn an empty model inventory into a filter outcome.
const hasFilters = computed(() => Boolean(search.value || domain.value.length || status.value));
const offset = ref(0);
const loading = ref(true);
const error = ref('');
let debounceTimer: ReturnType<typeof setTimeout> | undefined;
let requestNumber = 0;
let resettingFilters = false;

const total = computed(() => page.value?.total ?? 0);
const currentPage = computed(() => Math.floor(offset.value / pageSize) + 1);
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / pageSize)));
const visibleRange = computed(() =>
  total.value
    ? `Showing ${offset.value + 1}–${Math.min(offset.value + (page.value?.items.length ?? 0), total.value)} of ${total.value} models`
    : 'Showing 0 models',
);

usePersistentViewState(
  'logical-data-models',
  { q: searchText, domain, status, offset },
  {
    domain: { pattern: /^(unassigned|[1-9]\d*)$/ },
    status: { values: ['', 'published'] },
    offset: { step: pageSize },
  },
);

async function load() {
  const currentRequest = ++requestNumber;
  loading.value = true;
  error.value = '';
  const options: LogicalDataModelListOptions = {
    search: search.value || undefined,
    domain: domain.value.length === 1 ? domain.value[0] : undefined,
    ...(domain.value.length > 1 ? { domains: domain.value } : {}),
    status: status.value || undefined,
    offset: offset.value,
    limit: pageSize,
  };
  try {
    const result = await listLogicalDataModels(options);
    if (currentRequest !== requestNumber) return;
    if (offset.value > 0 && offset.value >= result.total) {
      offset.value = Math.max(0, Math.floor((result.total - 1) / pageSize) * pageSize);
      void load();
      return;
    }
    page.value = result;
  } catch (caught) {
    if (currentRequest !== requestNumber) return;
    error.value =
      caught instanceof ApiError && caught.status === 401
        ? 'Sign in to browse Logical Data Models.'
        : caught instanceof ApiError && caught.status === 403
          ? 'You do not have permission to browse Logical Data Models.'
          : 'Logical Data Models could not be loaded. Please try again.';
  } finally {
    if (currentRequest === requestNumber) loading.value = false;
  }
}

async function loadDomainHierarchy() {
  // Model browsing remains usable with flat choices if the independent Domain catalogue is unavailable.
  const currentRequest = ++domainHierarchyRequest;
  domainHierarchyError.value = '';
  try {
    const result = await listDomains();
    if (currentRequest === domainHierarchyRequest) domainHierarchy.value = result;
  } catch {
    if (currentRequest === domainHierarchyRequest)
      domainHierarchyError.value = 'Domain grouping could not be loaded.';
  }
}

async function removeModel(model: LogicalDataModelBrowsePage['items'][number]) {
  // Server totals keep filtering and pagination accurate after the confirmed deletion.
  await remove(model);
  if (deleteSuccess.value) await load();
}

function resetFilters(includeSearch = false) {
  // Sidebar resets keep the search; recovery from no matches clears it as well.
  resettingFilters = true;
  if (includeSearch) {
    clearTimeout(debounceTimer);
    searchText.value = search.value = '';
  }
  domain.value = [];
  status.value = '';
  offset.value = 0;
  resettingFilters = false;
  void load();
}

function changePage(nextPage: number) {
  offset.value = (nextPage - 1) * pageSize;
  void load();
}

watch(
  searchText,
  (value) => {
    if (resettingFilters) return;
    // Invalidate a pending response before the debounced search starts.
    requestNumber++;
    offset.value = 0;
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(() => {
      search.value = value.trim();
      void load();
    }, 250);
  },
  { flush: 'sync' },
);

watch(
  [domain, status],
  () => {
    if (resettingFilters) return;
    offset.value = 0;
    void load();
  },
  { flush: 'sync' },
);

search.value = searchText.value.trim();
void load();
void loadDomainHierarchy();
onBeforeUnmount(() => {
  domainHierarchyRequest++;
  requestNumber++;
  importOptionsAbort.abort();
  clearTimeout(debounceTimer);
});
</script>

<template>
  <MarketplacePage
    class="logical-models"
    hero-family="logical-data-model"
    background="image"
    title-id="logical-models-title"
    hero-class="logical-models__hero"
    breadcrumb-route="logical-data-models"
    title="Logical data models"
    description="Explore logical entities, attributes and their shared structure."
    show-brand-statement
    brand-message="Shared structure. Connected data."
    ><template v-if="canImport" #actions
      ><MarketplaceActionsMenu label="Import formats"
        ><template #icon><Upload aria-hidden="true" /></template><template #label>Import</template>
        <p class="logical-models__menu-heading">Import format</p>
        <a role="menuitem" class="action-item" href="#logical-data-models/import/dbml"
          ><FileText aria-hidden="true" /><span><strong>DBML</strong><small>.dbml file</small></span
          ><ArrowRight aria-hidden="true" /></a></MarketplaceActionsMenu
    ></template>
    <MarketplaceDetailLayout
      sidebar="filter"
      position="left"
      collapse="navigation"
      class="logical-models__layout"
    >
      <MarketplaceFilterPanel
        :active-count="[domain.length, status].filter(Boolean).length"
        class="logical-models__filters"
        aria-label="Filter models"
        :clear-disabled="!searchText && !domain.length && !status"
        @clear="resetFilters"
      >
        <template #search
          ><MarketplaceSearchField
            id="logical-models-search"
            v-model="searchText"
            label="Search models"
            placeholder="Search models"
            compact
        /></template>

        <DomainFilterDropdown
          id="logical-models-domain-filter"
          v-model="domain"
          :options="domainOptions"
        />
        <div v-if="domainHierarchyError" role="status">
          <p>{{ domainHierarchyError }}</p>
          <button class="logical-models__reset" type="button" @click="loadDomainHierarchy">
            Retry domain grouping
          </button>
        </div>

        <label class="logical-models__field marketplace-filter-panel__field">
          <span>Status</span>
          <select v-model="status">
            <option value="">All visible statuses</option>
            <option value="published">Published</option>
          </select>
        </label>
        <template #footer
          ><p class="logical-models__filter-note">
            Only published models are available to browse. Models without a Data Domain appear as
            Unassigned.
          </p></template
        >
      </MarketplaceFilterPanel>

      <section
        class="logical-models__results"
        aria-label="Logical Data Models"
        :aria-busy="loading"
      >
        <header class="logical-models__results-heading">
          <h2>Logical Data Models ({{ total.toLocaleString() }})</h2>
          <p>Discover published models and drill down into their entities and attributes.</p>
        </header>
        <p v-if="actionsError || deleteError" class="logical-models__state--error" role="alert">
          {{ deleteError || actionsError }}
        </p>
        <p v-if="deleteSuccess" role="status">{{ deleteSuccess }}</p>

        <div v-if="page && !error" class="logical-models__summary" aria-label="Browse totals">
          <span
            ><strong>{{ page.summary.model_count.toLocaleString() }}</strong> models</span
          >
          <span
            ><strong>{{ page.summary.entity_count.toLocaleString() }}</strong> entities</span
          >
          <span
            ><strong>{{ page.summary.attribute_count.toLocaleString() }}</strong> attributes</span
          >
        </div>

        <p v-if="loading" class="logical-models__state" role="status">
          Loading Logical Data Models…
        </p>
        <div
          v-else-if="error"
          class="logical-models__state logical-models__state--error"
          role="alert"
        >
          <p>{{ error }}</p>
          <button type="button" @click="load">Retry</button>
        </div>
        <div
          v-else-if="!page?.items.length"
          class="logical-models__state marketplace-empty-panel"
          role="status"
        >
          <h3 class="marketplace-empty-heading">
            {{
              hasFilters
                ? 'No logical data models match your filters'
                : 'No logical data models yet'
            }}
          </h3>
          <p class="marketplace-empty-description">
            {{
              hasFilters
                ? 'Try another search or clear your filters.'
                : 'Models appear here once they are imported and available to you.'
            }}
          </p>
          <button v-if="hasFilters" type="button" @click="resetFilters(true)">Clear filters</button>
          <a
            v-else-if="canImport"
            class="button button-secondary"
            href="#logical-data-models/import/dbml"
          >
            Import a DBML model
          </a>
        </div>
        <template v-else>
          <MarketplaceTableSurface class="logical-models__table" label="Logical Data Model results">
            <colgroup>
              <col />
              <col class="logical-models__col-domain" />
              <col class="logical-models__col-count" />
              <col class="logical-models__col-count" />
              <col class="logical-models__col-status" />
              <col class="logical-models__col-actions" />
            </colgroup>
            <thead>
              <tr>
                <th scope="col">Model</th>
                <th scope="col">Data Domain</th>
                <th scope="col">Entities</th>
                <th scope="col">Attributes</th>
                <th scope="col">Status</th>
                <th scope="col" class="logical-models__actions">
                  <span class="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="model in page.items" :key="model.id">
                <td>
                  <div class="logical-models__model">
                    <EntityIcon entity-type="logical_data_model" size="lg" variant="soft" />
                    <div>
                      <a :href="`#logical-data-models/${model.id}/entities`">{{ model.name }}</a>
                      <p>{{ model.description || model.code }}</p>
                    </div>
                  </div>
                </td>
                <td>{{ model.data_domain ?? 'Unassigned' }}</td>
                <td class="logical-models__count">{{ model.entity_count.toLocaleString() }}</td>
                <td class="logical-models__count">
                  {{ model.attribute_count.toLocaleString() }}
                </td>
                <td>
                  <MarketplaceStatusBadge label="Published" tone="success" with-indicator />
                </td>
                <td class="logical-models__actions">
                  <MarketplaceIconAction
                    v-if="deletableModelIds.has(model.id)"
                    name="trash"
                    :label="
                      deletingId === model.id ? `Deleting ${model.name}` : `Delete ${model.name}`
                    "
                    :disabled="deletingId !== null"
                    danger
                    @click="removeModel(model)"
                  />
                </td>
              </tr>
            </tbody>
          </MarketplaceTableSurface>

          <footer class="logical-models__pagination">
            <span>{{ visibleRange }}</span>
            <div>
              <button
                type="button"
                :disabled="currentPage <= 1"
                aria-label="Previous page"
                @click="changePage(currentPage - 1)"
              >
                ‹
              </button>
              <span>Page {{ currentPage }} of {{ pageCount }}</span>
              <button
                type="button"
                :disabled="currentPage >= pageCount"
                aria-label="Next page"
                @click="changePage(currentPage + 1)"
              >
                ›
              </button>
            </div>
          </footer>
        </template>
      </section>
    </MarketplaceDetailLayout>
    <section class="logical-models__hierarchy" aria-label="Logical model hierarchy">
      <EntityIcon entity-type="logical_data_model" size="md" />
      <strong>Logical Data Model</strong><span aria-hidden="true">›</span>
      <EntityIcon entity-type="logical_entity" size="md" />
      <strong>Logical Entity</strong><span aria-hidden="true">›</span>
      <EntityIcon entity-type="logical_attribute" size="md" />
      <strong>Logical Attribute</strong>
      <span class="logical-models__hierarchy-hint">Select a model to start exploring.</span>
    </section></MarketplacePage
  >
</template>

<style scoped>
.logical-models :deep(.domains-hero__actions) {
  align-self: start;
}
.logical-models :deep(.actions-trigger) {
  min-height: var(--form-control-height);
}

.logical-models__menu-heading {
  margin: 0;
  padding: var(--space-4) var(--space-4) var(--space-2);
  font-size: var(--font-size-caption);
  font-weight: 600;
  text-transform: uppercase;
}
.logical-models :deep(.action-item span) {
  flex: 1;
}
.logical-models :deep(.action-item small) {
  display: block;
  color: var(--fg-secondary);
}
.logical-models :deep(.action-item) {
  text-decoration: none;
}

.logical-models {
  min-height: 100%;
  padding-bottom: var(--space-7);
}
.logical-models__hero {
  border-bottom: var(--border-width) solid var(--hero-border);
}
.logical-models__layout {
  padding-top: var(--layout-section-gap);
}
.logical-models__results {
  min-width: 0;
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);

  display: grid;
  gap: var(--space-3);
}

.logical-models__pagination,
.logical-models__pagination > div {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}
.logical-models__results-heading h2 {
  margin: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-semibold);
  line-height: var(--line-height-heading);
}
.logical-models__reset {
  padding: var(--space-2);
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--fg-secondary);
  cursor: pointer;
}
.logical-models__reset:not(:disabled):hover {
  color: var(--fg-primary);
}
.logical-models__reset:disabled {
  cursor: default;
  opacity: var(--disabled-opacity);
}

.logical-models__results-heading p,
.logical-models__model p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}

.logical-models__results-heading {
  display: grid;
  gap: var(--space-1);
}
.logical-models__summary {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-5);
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  background: var(--entity-logical-data-model-background);
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
}
.logical-models__summary strong {
  margin-right: var(--space-1);
}
/* Model names take the remaining space after compact catalogue metadata columns. */
.logical-models__col-domain {
  width: 15%;
}
.logical-models__col-count {
  width: 6rem;
}
.logical-models__col-status {
  width: var(--table-state-width);
}
.logical-models__col-actions {
  width: var(--table-action-width);
}
.logical-models__table th {
  white-space: nowrap;
}
.logical-models__table td {
  font-size: var(--font-size-caption);
}
.logical-models__count {
  font-variant-numeric: tabular-nums;
}
.logical-models__model {
  display: flex;
  align-items: start;
  gap: var(--space-3);
}
.logical-models__model > div {
  min-width: 0;
  overflow-wrap: break-word;
}
.logical-models__model a {
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.logical-models__model p {
  margin-top: var(--space-1);
}
.logical-models__actions {
  text-align: right;
}
.logical-models__state {
  color: var(--fg-secondary);
}
.logical-models__state:where(:not(.marketplace-empty-panel)) {
  display: grid;
  min-height: 10rem;
  align-content: center;
  justify-items: center;
  gap: var(--space-2);
  text-align: center;
}
.logical-models__state h3,
.logical-models__state p {
  margin: 0;
}
.logical-models__state--error {
  color: var(--status-danger);
}
.logical-models__state button {
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  cursor: pointer;
}
.logical-models__pagination {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.logical-models__pagination button {
  width: var(--form-select-height);
  height: var(--form-select-height);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  cursor: pointer;
}
.logical-models__pagination button:disabled {
  cursor: default;
  /* Paging limits stay readable with the shared inactive-button palette. */
  opacity: var(--disabled-opacity);
}
.logical-models__hierarchy {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  margin-top: var(--layout-section-gap);
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.logical-models__hierarchy strong {
  color: var(--fg-primary);
  white-space: nowrap;
}
.logical-models__hierarchy-hint {
  padding-left: var(--space-4);
  border-left: var(--border-width) solid var(--border-default);
}
@media (max-width: 720px) {
  .logical-models__results {
    padding: var(--space-4);
  }
  .logical-models__hierarchy {
    flex-wrap: wrap;
  }
  .logical-models__hierarchy-hint {
    width: 100%;
    padding: var(--space-2) 0 0;
    border-left: 0;
  }
}
</style>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { AlertTriangle, BadgeCheck, CircleAlert, Clock3, Database, Search } from '@lucide/vue';
import { useDataQualityFilterOptions } from '../../composables/useDataQualityFilterOptions';
import { usePersistentViewState } from '../../composables/usePersistentViewState';
import {
  getQualityDatasets,
  getQualityDatasetOwners,
  type DataQualityDatasetPage,
  type DataQualityDatasetRead,
  type DataQualityCheckRead,
  type DatasetInventoryOptions,
} from '../../services/dataQuality';
import AppSelect, { type AppSelectOption } from '../shared/AppSelect.vue';
import InitialsAvatar from '../shared/InitialsAvatar.vue';
import AssetTypeIcon from '../asset/AssetTypeIcon.vue';
import MarketplaceActionsMenu from '../shared/MarketplaceActionsMenu.vue';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import MarketplaceFilterPanel from '../shared/MarketplaceFilterPanel.vue';
import DomainFilterDropdown from '../shared/DomainFilterDropdown.vue';
import { domainFilterOptions as buildDomainOptions } from '../data_domain/domainFilterOptions';
import MarketplaceLoadingRows from '../shared/MarketplaceLoadingRows.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import { lazyComponent } from '../shared/lazyComponent';
import DatasetChecksPopover from './DatasetChecksPopover.vue';
import { qualityDate, qualityTone } from './qualityPresentation';

const AssetQualityCheckDialog = lazyComponent(() => import('./AssetQualityCheckDialog.vue'));
const activeDatasetId = ref<number | null>(null);
const selectedCheck = ref<DataQualityCheckRead | null>(null);
const scanDateFormatter = new Intl.DateTimeFormat(undefined, {
  dateStyle: 'medium',
  timeZone: 'UTC',
});
const scanTimeFormatter = new Intl.DateTimeFormat(undefined, {
  timeStyle: 'short',
  timeZone: 'UTC',
});
const { domains, sourceSystems, optionsError, loadOptions } = useDataQualityFilterOptions();
const inventory = ref<DataQualityDatasetPage | null>(null);
const searchText = ref('');
const search = ref('');
const quality = ref<DataQualityDatasetRead['quality_status'] | ''>('');
const domain = ref<string[]>([]);
const source = ref('');
const owner = ref('');
const ownerOptions = ref<AppSelectOption<string>[]>([]);
const ownerError = ref('');
const sort = ref<NonNullable<DatasetInventoryOptions['sortBy']>>('last_scan_at');
const direction = ref<'asc' | 'desc'>('desc');
const pageSizes = [10, 25, 50, 100];
const pageSizeOptions = pageSizes.map((value) => ({ value, label: String(value) }));
const pageSize = ref(25);
const offset = ref(0);
const loading = ref(true);
const error = ref('');
let sequence = 0;
let ownerSequence = 0;
let timer: ReturnType<typeof setTimeout> | undefined;

usePersistentViewState(
  'data-quality/datasets',
  { q: searchText, quality, domain, source, owner, sort, direction, limit: pageSize, offset },
  {
    quality: { values: ['', 'healthy', 'needs_attention', 'critical', 'not_assessed'] },
    domain: { pattern: /^$|^[1-9]\d*$/ },
    source: { pattern: /^$|^[1-9]\d*$/ },
    owner: { pattern: /^$|^[1-9]\d*$/ },
    sort: { values: ['name', 'last_scan_at'] },
    direction: { values: ['asc', 'desc'] },
    limit: { values: pageSizeOptions.map(({ label }) => label), minimum: 1 },
  },
);
// Hydrated pagination is aligned to the restored row count, before installing reset watchers.
if (!pageSizes.includes(pageSize.value)) pageSize.value = 25;
offset.value = Math.floor(offset.value / pageSize.value) * pageSize.value;
search.value = searchText.value.trim();
const summary = computed(() => (error.value || loading.value ? null : inventory.value?.summary));
const statusOptions: AppSelectOption<DataQualityDatasetRead['quality_status'] | ''>[] = [
  { value: '', label: 'All statuses' },
  { value: 'healthy', label: 'Healthy' },
  { value: 'needs_attention', label: 'Needs attention' },
  { value: 'critical', label: 'Critical' },
  { value: 'not_assessed', label: 'Not assessed' },
];
const domainOptions = computed(() => buildDomainOptions(domains.value));
const sourceOptions = computed(() => [
  { value: '', label: 'All source systems' },
  ...sourceSystems.value.map((item) => ({ value: String(item.id), label: item.name })),
]);
const selectedOwnerOptions = computed(() => [
  { value: '', label: 'All owners' },
  ...ownerOptions.value,
]);
const metrics = computed(() => [
  {
    label: 'Datasets with checks',
    count: summary.value?.datasets_with_checks,
    note: 'Tables with configured checks',
    icon: Database,
    tone: '',
    filter: '' as const,
  },
  {
    label: 'Healthy',
    count: summary.value?.healthy,
    note: 'All checks passed',
    icon: BadgeCheck,
    tone: 'healthy',
    filter: 'healthy' as const,
  },
  {
    label: 'Needs attention',
    count: summary.value?.needs_attention,
    note: 'Warnings detected',
    icon: AlertTriangle,
    tone: 'attention',
    filter: 'needs_attention' as const,
  },
  {
    label: 'Critical',
    count: summary.value?.critical,
    note: 'Failed checks detected',
    icon: CircleAlert,
    tone: 'critical',
    filter: 'critical' as const,
  },
  {
    label: 'Not assessed',
    count: summary.value?.not_assessed,
    note: 'Tables not fully assessed',
    icon: Clock3,
    tone: 'neutral',
    filter: 'not_assessed' as const,
  },
]);
const filtered = computed(() =>
  [searchText.value, quality.value, domain.value.length, source.value, owner.value].some(Boolean),
);
const pages = computed(() =>
  Math.max(1, Math.ceil((inventory.value?.total ?? 0) / pageSize.value)),
);
const page = computed(() => offset.value / pageSize.value + 1);
const range = computed(() =>
  inventory.value?.total
    ? `${offset.value + 1}–${Math.min(offset.value + inventory.value.items.length, inventory.value.total)} of ${inventory.value.total} datasets`
    : '0 datasets',
);

async function searchOwners(
  query: string,
  signal?: AbortSignal,
): Promise<AppSelectOption<string>[]> {
  const result = await getQualityDatasetOwners(query, undefined, signal);
  return [
    { value: '', label: 'All owners' },
    ...result.items.map((item) => ({
      value: String(item.id),
      label: item.name,
      avatarName: item.name,
    })),
  ];
}
async function hydrateOwner() {
  const request = ++ownerSequence;
  ownerError.value = '';
  ownerOptions.value = [];
  if (!owner.value) return;
  try {
    const result = await getQualityDatasetOwners('', Number(owner.value));
    if (request === ownerSequence)
      ownerOptions.value = result.items.map((item) => ({
        value: String(item.id),
        label: item.name,
        avatarName: item.name,
      }));
  } catch {
    if (request === ownerSequence) ownerError.value = 'The selected owner could not be loaded.';
  }
}
async function load() {
  const request = ++sequence;
  activeDatasetId.value = null;
  loading.value = true;
  error.value = '';
  try {
    const result = await getQualityDatasets({
      search: search.value || undefined,
      qualityStatus: quality.value || undefined,
      dataDomainId: domain.value.length === 1 ? Number(domain.value[0]) : undefined,
      ...(domain.value.length > 1 ? { dataDomainIds: domain.value.map(Number) } : {}),
      sourceSystemId: source.value ? Number(source.value) : undefined,
      ownerId: owner.value ? Number(owner.value) : undefined,
      sortBy: sort.value,
      sortDirection: direction.value,
      offset: offset.value,
      limit: pageSize.value,
    });
    if (request !== sequence) return;
    inventory.value = result;
    if (offset.value > 0 && offset.value >= result.total)
      offset.value = Math.max(0, Math.floor((result.total - 1) / pageSize.value) * pageSize.value);
  } catch {
    if (request === sequence) error.value = 'Datasets with quality checks could not be loaded.';
  } finally {
    if (request === sequence) loading.value = false;
  }
}
function clearFilters() {
  // Clear sidebar choices while preserving the current search and table ordering.
  const changed = [
    search.value,
    quality.value,
    domain.value.length,
    source.value,
    owner.value,
    offset.value,
  ].some(Boolean);
  quality.value = source.value = owner.value = '';
  domain.value = [];
  offset.value = 0;
  if (!changed) void load();
}
function chooseSort(column: NonNullable<DatasetInventoryOptions['sortBy']>) {
  if (sort.value === column) direction.value = direction.value === 'asc' ? 'desc' : 'asc';
  else {
    sort.value = column;
    direction.value = column === 'last_scan_at' ? 'desc' : 'asc';
  }
}
function ariaSort(
  column: NonNullable<DatasetInventoryOptions['sortBy']>,
): 'none' | 'ascending' | 'descending' {
  return sort.value !== column ? 'none' : direction.value === 'asc' ? 'ascending' : 'descending';
}
function scanLabel(status: NonNullable<DataQualityDatasetRead['last_scan_status']>): string {
  return {
    completed: 'Completed',
    failed: 'Failed',
    cancelled: 'Cancelled',
    running: 'Running',
    partially_succeeded: 'Incomplete',
    queued: 'Queued',
  }[status];
}
function scanDate(value: string, time = false) {
  const timestamp = new Date(/(?:z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : `${value}Z`);
  return Number.isNaN(timestamp.getTime())
    ? 'Not available'
    : (time ? scanTimeFormatter : scanDateFormatter).format(timestamp);
}
function setPopover(id: number, open: boolean) {
  if (open) activeDatasetId.value = id;
  else if (activeDatasetId.value === id) activeDatasetId.value = null;
}
watch(searchText, () => {
  // Invalidate in-flight rows immediately; only the final typed query is sent after the shared delay.
  sequence++;
  clearTimeout(timer);
  timer = setTimeout(() => {
    const query = searchText.value.trim();
    if (query === search.value) void load();
    else search.value = query;
  }, 250);
});
watch([search, quality, domain, source, owner, sort, direction, pageSize], () => {
  if (offset.value) offset.value = 0;
  else void load();
});
watch(offset, () => void load());
watch(owner, () => void hydrateOwner());
void loadOptions();
void hydrateOwner();
void load();
onBeforeUnmount(() => {
  sequence++;
  ownerSequence++;
  clearTimeout(timer);
});
</script>

<template>
  <section class="data-quality__content quality-datasets" aria-label="Data Quality Datasets">
    <div class="data-quality__metrics" aria-label="Dataset quality summary" :aria-busy="loading">
      <button
        v-for="metric in metrics"
        :key="metric.label"
        type="button"
        class="data-quality__metric"
        :class="metric.tone && `data-quality__metric--${metric.tone}`"
        :disabled="!summary"
        :aria-pressed="metric.filter ? quality === metric.filter : undefined"
        @click="quality = quality === metric.filter ? '' : metric.filter"
      >
        <span class="data-quality__metric-icon" aria-hidden="true"
          ><component :is="metric.icon"
        /></span>
        <span
          ><span class="data-quality__metric-label">{{ metric.label }}</span>
          <strong>{{ metric.count ?? '—' }}</strong
          ><small>{{ metric.note }}</small></span
        >
      </button>
    </div>
    <p v-if="optionsError" class="data-quality__notice" role="alert">
      {{ optionsError }}
      <button type="button" class="text-link" @click="loadOptions">Retry filters</button>
    </p>
    <MarketplaceDetailLayout sidebar="filter" position="left" collapse="navigation">
      <MarketplaceFilterPanel
        class="data-quality__filters"
        aria-label="Dataset filters"
        :active-count="[searchText, quality, domain.length, source, owner].filter(Boolean).length"
        @clear="clearFilters"
      >
        <template #search>
          <label class="data-quality__search marketplace-filter-panel__field" for="datasets-search"
            >Search datasets
            <span class="data-quality__search-control marketplace-filter-panel__search-control"
              ><Search aria-hidden="true" />
              <input
                id="datasets-search"
                v-model="searchText"
                type="search"
                placeholder="Search datasets..."
              />
            </span>
          </label>
        </template>
        <AppSelect
          id="datasets-quality"
          v-model="quality"
          label="Quality status"
          :options="statusOptions"
          size="compact"
        />
        <DomainFilterDropdown id="datasets-domain" v-model="domain" :options="domainOptions" />
        <AppSelect
          id="datasets-source"
          v-model="source"
          label="Source System"
          :options="sourceOptions"
          searchable
          size="compact"
        />
        <AppSelect
          id="datasets-owner"
          v-model="owner"
          label="Owner"
          :options="selectedOwnerOptions"
          :remote-search="searchOwners"
          searchable
          size="compact"
        />
        <p v-if="ownerError" role="alert">
          {{ ownerError }}
          <button type="button" class="text-link" @click="hydrateOwner">Retry owner</button>
        </p>
        <template #footer
          ><p class="data-quality__scope">Only tables with configured checks</p></template
        >
      </MarketplaceFilterPanel>
      <section class="data-quality__inventory" aria-labelledby="datasets-heading">
        <header class="data-quality__inventory-heading">
          <div>
            <p class="data-quality__eyebrow">Dataset inventory</p>
            <h2 id="datasets-heading">Datasets with quality checks</h2>
            <p>Monitor check results and ownership across your tables.</p>
          </div>
          <div class="quality-datasets__header-meta">
            <span>{{ summary?.datasets_with_checks ?? '—' }} datasets</span>
            <div class="quality-datasets__legend" aria-label="Check outcome legend">
              <span><BadgeCheck aria-hidden="true" /> Passed</span>
              <span><AlertTriangle aria-hidden="true" /> Warning</span>
              <span><CircleAlert aria-hidden="true" /> Failed</span>
              <span><Clock3 aria-hidden="true" /> Not assessed</span>
            </div>
          </div>
        </header>
        <p v-if="error" class="data-quality__message" role="alert">
          {{ error }} <button type="button" class="text-link" @click="load">Retry</button>
        </p>
        <MarketplaceLoadingRows
          v-else-if="loading"
          label="Loading datasets with quality checks"
          :columns="5"
        />
        <div
          v-else-if="!inventory?.items.length"
          class="data-quality__message marketplace-empty-row"
          role="status"
        >
          <span class="marketplace-empty-message">
            {{
              filtered
                ? 'No datasets match your filters'
                : 'No datasets with quality checks yet. Datasets appear here once checks are configured.'
            }}
          </span>
          <button
            v-if="filtered"
            type="button"
            class="text-link"
            @click="
              searchText = '';
              clearFilters();
            "
          >
            Clear filters
          </button>
        </div>
        <div
          v-else
          class="data-quality__table-wrap quality-datasets__table-wrap"
          tabindex="0"
          role="region"
          aria-label="Dataset inventory table"
        >
          <table
            class="data-quality__table data-quality__inventory-table data-quality__asset-table quality-datasets__table"
          >
            <caption class="sr-only">
              Physical tables containing active data quality checks
            </caption>
            <colgroup>
              <col />
              <col class="quality-datasets__counts-column" />
              <col class="quality-datasets__owner-column" />
              <col class="quality-datasets__date-column" />
              <col class="quality-datasets__actions-column" />
            </colgroup>
            <thead>
              <tr>
                <th scope="col" :aria-sort="ariaSort('name')">
                  <button type="button" @click="chooseSort('name')">
                    Dataset
                    <span aria-hidden="true">{{
                      sort === 'name' ? (direction === 'asc' ? '↑' : '↓') : '↕'
                    }}</span>
                  </button>
                </th>
                <th scope="col">Checks</th>
                <th scope="col">Owner</th>
                <th scope="col" :aria-sort="ariaSort('last_scan_at')">
                  <button type="button" @click="chooseSort('last_scan_at')">
                    Last scan
                    <span aria-hidden="true">{{
                      sort === 'last_scan_at' ? (direction === 'asc' ? '↑' : '↓') : '↕'
                    }}</span>
                  </button>
                </th>
                <th scope="col"><span class="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in inventory.items" :key="item.id">
                <td>
                  <a
                    class="data-quality__asset-link"
                    :href="`#assets/${item.id}?tab=data-quality`"
                    :title="item.name"
                  >
                    <AssetTypeIcon code="table" size="sm" />
                    <span
                      ><strong>{{ item.name }}</strong>
                      <small :title="item.qualified_name ?? undefined">{{
                        item.qualified_name ?? item.source_system_name ?? 'Source unavailable'
                      }}</small>
                    </span>
                  </a>
                </td>
                <td>
                  <DatasetChecksPopover
                    :item="item"
                    :open="activeDatasetId === item.id"
                    @update:open="setPopover(item.id, $event)"
                    @select="selectedCheck = $event"
                  />
                </td>
                <td>
                  <span
                    v-if="item.owner_name"
                    class="quality-datasets__owner"
                    :title="item.owner_name"
                  >
                    <InitialsAvatar :name="item.owner_name" size="small" /><span>{{
                      item.owner_name
                    }}</span> </span
                  ><span v-else class="data-quality__muted">Not assigned</span>
                </td>
                <td>
                  <time
                    v-if="item.last_scan_at"
                    :datetime="item.last_scan_at"
                    :title="`${qualityDate(item.last_scan_at, 'UTC')} UTC (${item.last_scan_at})`"
                    ><span>{{ scanDate(item.last_scan_at) }}</span
                    ><small>{{ scanDate(item.last_scan_at, true) }} UTC</small></time
                  >
                  <span v-else class="data-quality__muted">Not available</span>
                  <MarketplaceStatusBadge
                    v-if="item.last_scan_status && item.last_scan_status !== 'completed'"
                    :label="scanLabel(item.last_scan_status)"
                    :tone="
                      qualityTone(
                        item.last_scan_status === 'failed'
                          ? 'fail'
                          : item.last_scan_status === 'partially_succeeded'
                            ? 'warn'
                            : null,
                      )
                    "
                  />
                </td>
                <td>
                  <MarketplaceActionsMenu compact :label="`Actions for ${item.name}`">
                    <a class="action-item" role="menuitem" :href="`#assets/${item.id}`"
                      >Open dataset details</a
                    >
                    <a
                      class="action-item"
                      role="menuitem"
                      :href="`#assets/${item.id}?tab=data-quality`"
                      >View quality details</a
                    >
                  </MarketplaceActionsMenu>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <footer v-if="!loading && !error && inventory" class="data-quality__pagination">
          <span aria-live="polite">Showing {{ range }}</span>
          <div class="quality-datasets__pagination-controls">
            <div class="quality-datasets__page-size">
              <span>Rows per page</span>
              <AppSelect
                id="datasets-page-size"
                v-model="pageSize"
                label="Rows per page"
                label-hidden
                size="compact"
                :options="pageSizeOptions"
              />
            </div>
            <button
              type="button"
              aria-label="Previous datasets page"
              :disabled="offset === 0"
              @click="offset -= pageSize"
            >
              ‹
            </button>
            <span>Page {{ page }} of {{ pages }}</span>
            <button
              type="button"
              aria-label="Next datasets page"
              :disabled="page >= pages"
              @click="offset += pageSize"
            >
              ›
            </button>
          </div>
        </footer>
      </section>
    </MarketplaceDetailLayout>
    <AssetQualityCheckDialog
      v-if="selectedCheck"
      :check="selectedCheck"
      @close="selectedCheck = null"
    />
  </section>
</template>

<style scoped>
/* Keep all Quality summary cards aligned with the shared sizing across inventory tabs. */
.quality-datasets .data-quality__metrics {
  grid-template-columns: repeat(5, minmax(0, 1fr));
}
.quality-datasets .data-quality__metric {
  min-height: calc(var(--space-6) * 3);
}
.quality-datasets .data-quality__metric--neutral .data-quality__metric-icon {
  background: var(--bg-subtle);
  color: var(--fg-muted);
}
.quality-datasets__header-meta {
  display: grid;
  flex: 0 0 auto;
  gap: var(--space-4);
  justify-items: end;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.quality-datasets__legend,
.quality-datasets__legend > span,
.quality-datasets__owner {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.quality-datasets__legend > span:first-child {
  color: var(--status-success);
}
.quality-datasets__legend > span:nth-child(2) {
  color: var(--status-warning);
}
.quality-datasets__legend > span:nth-child(3) {
  color: var(--status-danger);
}
.quality-datasets__legend > span:last-child {
  color: var(--fg-muted);
}
.quality-datasets__legend {
  flex-wrap: wrap;
  justify-content: flex-end;
}
.quality-datasets__legend svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.quality-datasets__table {
  table-layout: fixed;
}
.quality-datasets__counts-column {
  width: calc(var(--table-date-width) + var(--space-5));
}
.quality-datasets__owner-column {
  width: calc(var(--table-date-width) + var(--space-5));
}
.quality-datasets__date-column {
  width: var(--table-navigation-width);
}
.quality-datasets__actions-column {
  width: calc(var(--space-7) + var(--space-5));
}
.quality-datasets__table td {
  overflow-wrap: anywhere;
}
.quality-datasets__table .data-quality__asset-link {
  width: 100%;
}
.quality-datasets__table .data-quality__asset-link > span {
  overflow: hidden;
}
.quality-datasets__owner > span {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.quality-datasets__table-wrap {
  position: relative;
}
.quality-datasets__table time {
  display: grid;
}
.quality-datasets__table time small {
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.quality-datasets__page-size {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.quality-datasets__page-size .app-select {
  min-width: var(--space-10);
}
@media (max-width: 1024px) {
  .quality-datasets .data-quality__metrics {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  .quality-datasets__header-meta {
    max-width: 40%;
  }
}
@media (max-width: 720px) {
  .quality-datasets .data-quality__metrics {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .quality-datasets__header-meta {
    justify-items: start;
    max-width: none;
  }
  .quality-datasets__legend {
    justify-content: start;
  }
  .quality-datasets__pagination-controls {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) auto;
  }
  .quality-datasets__page-size {
    grid-column: 1 / -1;
  }
  .quality-datasets__pagination-controls > span {
    text-align: center;
  }
}
</style>

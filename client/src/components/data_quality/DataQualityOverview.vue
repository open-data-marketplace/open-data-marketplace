<script setup lang="ts">
import { branding } from '../../services/branding';
import MarketplaceFilterPanel from '../shared/MarketplaceFilterPanel.vue';
import DomainFilterDropdown from '../shared/DomainFilterDropdown.vue';
import { domainFilterOptions as buildDomainOptions } from '../data_domain/domainFilterOptions';
import MarketplacePage from '../shared/MarketplacePage.vue';
import { Activity, AlertTriangle, BadgeCheck, CircleAlert, Database, Search } from '@lucide/vue';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import AssetTypeIcon from '../asset/AssetTypeIcon.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import MarketplaceLoadingRows from '../shared/MarketplaceLoadingRows.vue';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import DataQualityScorePopover from './DataQualityScorePopover.vue';
import DataQualityChecksInventory from './DataQualityChecksInventory.vue';
import DataQualityViewNavigation from './DataQualityViewNavigation.vue';
import { lazyComponent } from '../shared/lazyComponent';
import { useDataQualityFilterOptions } from '../../composables/useDataQualityFilterOptions';
import { usePersistentViewState } from '../../composables/usePersistentViewState';
import { normalizeRoutePath } from '../../services/applicationAccess';
import {
  getDataQualityOverview,
  getDataQualityTrend,
  type DataQualityOverviewItem,
  type DataQualityOverviewSort,
  type DataQualityRagStatus,
  type DataQualityTrend,
} from '../../services/dataQuality';

const DataQualityDatasetsInventory = lazyComponent(
  () => import('./DataQualityDatasetsInventory.vue'),
);
const props = defineProps<{
  checks?: boolean;
  domainId?: number;
  pageSize?: number;
}>();
// The shell remounts this workspace for each URL, keeping inventory selection aligned with its filters.
const inventoryRoute =
  props.domainId === undefined
    ? normalizeRoutePath(window.location.hash.slice(1).split('?')[0])
    : '';
const checks = computed(() => props.checks || inventoryRoute === 'data-quality/checks');
const datasets = computed(() => !checks.value && inventoryRoute === 'data-quality/datasets');
const { assetTypes, domains, sourceSystems, optionsError, loadOptions } =
  useDataQualityFilterOptions();
const pageSize = props.pageSize ?? 25;
const items = ref<DataQualityOverviewItem[]>([]);
const openScoreAssetId = ref<number | null>(null);
const summary = ref<Awaited<ReturnType<typeof getDataQualityOverview>>['summary'] | null>(null);
const trend = ref<DataQualityTrend | null>(null);
const searchText = ref('');
const search = ref('');
const assetTypeId = ref('');
const domainFilterId = ref<string[]>([]);
const sourceSystemId = ref('');
const ragStatus = ref<DataQualityRagStatus | ''>('');
const monitoredOnly = ref(false);
// Keep the default inventory scope when identifying a user-filtered result.
const hasFilters = computed(() =>
  [
    search.value,
    assetTypeId.value,
    domainFilterId.value.length,
    sourceSystemId.value,
    ragStatus.value,
    monitoredOnly.value,
  ].some(Boolean),
);
const sortBy = ref<DataQualityOverviewSort>('name');
const sortDirection = ref<'asc' | 'desc'>('asc');
const offset = ref(0);
const total = ref(0);
const loading = ref(true);
const error = ref('');
const trendError = ref('');
let searchTimer: ReturnType<typeof setTimeout> | undefined;
let requestSequence = 0;

const page = computed(() => Math.floor(offset.value / pageSize) + 1);
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / pageSize)));
const typeById = computed(() => new Map(assetTypes.value.map((type) => [type.id, type])));
// Preserve exact Domain scope while showing subdomains beneath their governing Data Domain.
const domainFilterOptions = computed(() => buildDomainOptions(domains.value));
const trendPoints = computed(() => trend.value?.points ?? []);
const scoredTrendPoints = computed(() =>
  trendPoints.value.filter((point) => point.average_score !== null),
);
function trendY(score: number): number {
  const scores = scoredTrendPoints.value.map((point) => Number(point.average_score));
  const minimum = Math.min(...scores);
  const maximum = Math.max(...scores);
  return 44 - ((score - minimum) / (maximum - minimum || 1)) * 36;
}
const trendPath = computed(() => {
  const values = trendPoints.value;
  if (!scoredTrendPoints.value.length) return '';
  let penDown = false;
  return values
    .map((point, index) => {
      if (point.average_score === null) {
        penDown = false;
        return '';
      }
      const x = (index / Math.max(1, values.length - 1)) * 220;
      const y = trendY(Number(point.average_score));
      const command = penDown ? 'L' : 'M';
      penDown = true;
      return `${command}${x.toFixed(1)} ${y.toFixed(1)}`;
    })
    .filter(Boolean)
    .join(' ');
});
const trendChange = computed(() => {
  if (scoredTrendPoints.value.length < 2) return null;
  const first = Number(scoredTrendPoints.value[0]?.average_score);
  const latest = Number(scoredTrendPoints.value[scoredTrendPoints.value.length - 1]?.average_score);
  return latest - first;
});
const visibleRange = computed(() =>
  total.value
    ? `${offset.value + 1}–${Math.min(offset.value + items.value.length, total.value)} of ${total.value}`
    : '0 assets',
);

usePersistentViewState(
  'data-quality',
  {
    q: searchText,
    type: assetTypeId,
    domain: domainFilterId,
    source: sourceSystemId,
    quality: ragStatus,
    monitored: monitoredOnly,
    sort: sortBy,
    direction: sortDirection,
    offset,
  },
  {
    domain: { pattern: /^[1-9]\d*$/ },
    quality: { values: ['', 'green', 'amber', 'red', 'unknown'] },
    sort: { values: ['name', 'score', 'coverage', 'last_execution_at', 'active_checks'] },
    direction: { values: ['asc', 'desc'] },
    offset: { step: pageSize },
  },
);
search.value = searchText.value.trim();

function overviewFilters() {
  return {
    search: search.value || undefined,
    assetTypeId: assetTypeId.value ? Number(assetTypeId.value) : undefined,
    sourceSystemId: sourceSystemId.value ? Number(sourceSystemId.value) : undefined,
    // An embedded domain inventory cannot escape its owning page's scope.
    dataDomainId:
      props.domainId ??
      (domainFilterId.value.length === 1 ? Number(domainFilterId.value[0]) : undefined),
    ...(!props.domainId && domainFilterId.value.length > 1
      ? { dataDomainIds: domainFilterId.value.map(Number) }
      : {}),
  };
}

async function load() {
  openScoreAssetId.value = null;
  const currentRequest = ++requestSequence;
  loading.value = true;
  error.value = '';
  trendError.value = '';
  try {
    const filters = overviewFilters();
    const [result, trendResult] = await Promise.all([
      getDataQualityOverview({
        ...filters,
        ragStatus: ragStatus.value || undefined,
        monitoredOnly: monitoredOnly.value || undefined,
        sortBy: sortBy.value,
        sortDirection: sortDirection.value,
        offset: offset.value,
        limit: pageSize,
      }),
      props.domainId ? Promise.resolve(null) : getDataQualityTrend(filters).catch(() => null),
    ]);
    if (currentRequest !== requestSequence) return;
    items.value = result.items;
    summary.value = result.summary;
    total.value = result.total;
    trend.value = trendResult;
    trendError.value = trendResult ? '' : 'Trend history is unavailable.';
    if (offset.value >= result.total && offset.value > 0) {
      offset.value = Math.max(0, Math.floor((result.total - 1) / pageSize) * pageSize);
      return;
    }
  } catch {
    if (currentRequest !== requestSequence) return;
    error.value = 'Data Quality information could not be loaded.';
  } finally {
    if (currentRequest === requestSequence) loading.value = false;
  }
}

function chooseSort(column: DataQualityOverviewSort) {
  if (sortBy.value === column) sortDirection.value = sortDirection.value === 'asc' ? 'desc' : 'asc';
  else {
    sortBy.value = column;
    sortDirection.value = column === 'name' ? 'asc' : 'desc';
  }
}

function toggleQualityStatus(status: DataQualityRagStatus) {
  ragStatus.value = ragStatus.value === status ? '' : status;
}

function sortLabel(column: DataQualityOverviewSort): 'ascending' | 'descending' | 'none' {
  return sortBy.value === column
    ? sortDirection.value === 'asc'
      ? 'ascending'
      : 'descending'
    : 'none';
}

function formatScore(value: string | null): string {
  return value === null
    ? 'Not assessed'
    : `${new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(Number(value))}%`;
}

function formatTimestamp(value: string | null): string {
  if (!value) return 'Never';
  const timestamp = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`);
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(
    timestamp,
  );
}

function trendTitle(index: number): string {
  const point = trendPoints.value[index];
  if (!point) return '';
  return `${point.date}: ${formatScore(point.average_score)} · ${point.assessed_assets} of ${point.total_assets} Assets assessed · ${point.coverage}% coverage`;
}

function clearFilters() {
  // Clear sidebar choices while preserving the current search and table ordering.
  assetTypeId.value = '';
  domainFilterId.value = []; // The fixed domain prop continues to constrain cleared filters.
  sourceSystemId.value = '';
  ragStatus.value = '';
  monitoredOnly.value = false;
  offset.value = 0;
}

watch(searchText, (value) => {
  requestSequence++;
  offset.value = 0;
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    search.value = value.trim();
    void load();
  }, 250);
});
watch(
  [assetTypeId, domainFilterId, sourceSystemId, ragStatus, monitoredOnly, sortBy, sortDirection],
  () => {
    offset.value = 0;
    void load();
  },
);
watch(offset, () => void load());

if (!checks.value && !datasets.value) {
  void loadOptions();
  void load();
}
onBeforeUnmount(() => {
  requestSequence++;
  clearTimeout(searchTimer);
});
</script>

<template>
  <MarketplacePage
    class="data-quality"
    :aria-labelledby="props.domainId ? undefined : 'data-quality-title'"
    hero-family="data-quality"
    background="image"
    :hero-visible="!props.domainId"
    :embedded="Boolean(props.domainId)"
    title-id="data-quality-title"
    :breadcrumbs="
      checks
        ? [
            { label: 'Data Quality', to: 'data-quality', entityType: 'data-quality' },
            { label: 'Data quality checks', current: true, entityType: 'data-quality' },
          ]
        : undefined
    "
    :breadcrumb-route="checks ? undefined : 'data-quality'"
    ><template #header
      ><MarketplacePageHeader
        hero-family="data-quality"
        embedded
        variant="banner"
        :title="
          checks ? 'Data quality checks' : `Data quality at ${branding.organization_short_name}`
        "
        title-id="data-quality-title"
        :description="
          checks
            ? 'Explore validation rules, outcomes and trends across physical data assets.'
            : 'Monitor the health and reliability of your physical data assets.'
        "
        brand-message="Trusted data. Better decisions."
        :show-brand-statement="true"
    /></template>
    <template #navigation
      ><DataQualityViewNavigation :checks="!!checks" :datasets="!!datasets"
    /></template>
    <DataQualityChecksInventory v-if="checks" />
    <DataQualityDatasetsInventory v-else-if="datasets" />
    <section v-else class="data-quality__content" aria-label="Data Quality overview">
      <div class="data-quality__metrics" aria-label="Data Quality summary" :aria-busy="loading">
        <button
          type="button"
          class="data-quality__metric"
          :aria-pressed="monitoredOnly"
          :disabled="!summary"
          @click="monitoredOnly = !monitoredOnly"
        >
          <span class="data-quality__metric-icon" aria-hidden="true"><Database /></span>
          <span>
            <span class="data-quality__metric-label">Assets monitored</span>
            <strong>{{ summary?.monitored_assets ?? '—' }}</strong>
            <small>
              {{
                summary ? `${summary.unassessed_assets} not assessed` : 'Active checks configured'
              }}
            </small>
          </span>
        </button>
        <button
          type="button"
          class="data-quality__metric data-quality__metric--healthy"
          :aria-pressed="ragStatus === 'green'"
          :disabled="!summary"
          @click="toggleQualityStatus('green')"
        >
          <span class="data-quality__metric-icon" aria-hidden="true"><BadgeCheck /></span>
          <span>
            <span class="data-quality__metric-label">Healthy</span>
            <strong>{{ summary?.green_assets ?? '—' }}</strong>
            <small>Assets with a green assessment</small>
          </span>
        </button>
        <button
          type="button"
          class="data-quality__metric data-quality__metric--attention"
          :aria-pressed="ragStatus === 'amber'"
          :disabled="!summary"
          @click="toggleQualityStatus('amber')"
        >
          <span class="data-quality__metric-icon" aria-hidden="true"><AlertTriangle /></span>
          <span>
            <span class="data-quality__metric-label">Needs attention</span>
            <strong>{{ summary?.amber_assets ?? '—' }}</strong>
            <small>Assets with an amber assessment</small>
          </span>
        </button>
        <button
          type="button"
          class="data-quality__metric data-quality__metric--critical"
          :aria-pressed="ragStatus === 'red'"
          :disabled="!summary"
          @click="toggleQualityStatus('red')"
        >
          <span class="data-quality__metric-icon" aria-hidden="true"><CircleAlert /></span>
          <span>
            <span class="data-quality__metric-label">Critical</span>
            <strong>{{ summary?.red_assets ?? '—' }}</strong>
            <small>Assets with a red assessment</small>
          </span>
        </button>
      </div>

      <p v-if="optionsError" class="data-quality__notice" role="alert">
        {{ optionsError }}
        <button type="button" class="text-link" @click="loadOptions">Retry filters</button>
      </p>

      <MarketplaceDetailLayout sidebar="filter" position="left" collapse="navigation">
        <MarketplaceFilterPanel
          :active-count="
            [sourceSystemId, domainFilterId.length, ragStatus, monitoredOnly].filter(Boolean).length
          "
          class="data-quality__filters"
          aria-label="Data Quality filters"
          @clear="clearFilters"
        >
          <template #search
            ><label
              class="data-quality__search marketplace-filter-panel__field"
              for="data-quality-search"
            >
              <span :class="{ 'sr-only': props.domainId }">Search assets or checks</span>
              <span class="data-quality__search-control marketplace-filter-panel__search-control">
                <Search aria-hidden="true" />
                <input
                  id="data-quality-search"
                  v-model="searchText"
                  type="search"
                  placeholder="Search assets or checks..."
                />
              </span> </label
          ></template>
          <slot name="filters-leading" />

          <label
            class="data-quality__select-label marketplace-filter-panel__field"
            for="quality-status-filter"
          >
            <span :class="{ 'sr-only': props.domainId }">Quality status</span>
            <select id="quality-status-filter" v-model="ragStatus">
              <option value="">All statuses</option>
              <option value="green">Healthy</option>
              <option value="amber">Needs attention</option>
              <option value="red">Critical</option>
              <option value="unknown">Not assessed</option>
            </select>
          </label>
          <label class="marketplace-filter-panel__option data-quality__monitoring-filter">
            <input v-model="monitoredOnly" type="checkbox" />
            Assets with active checks
          </label>
          <DomainFilterDropdown
            v-if="!props.domainId"
            id="quality-domain-filter"
            v-model="domainFilterId"
            :options="domainFilterOptions"
            :disabled="!domains.length || !!optionsError"
          />
          <label
            class="data-quality__select-label marketplace-filter-panel__field"
            for="quality-type-filter"
          >
            <span :class="{ 'sr-only': props.domainId }">Asset Type</span>
            <select id="quality-type-filter" v-model="assetTypeId">
              <option value="">All asset types</option>
              <option v-for="type in assetTypes" :key="type.id" :value="String(type.id)">
                {{ type.name }}
              </option>
            </select>
          </label>
          <label
            class="data-quality__select-label marketplace-filter-panel__field"
            for="quality-source-filter"
          >
            <span :class="{ 'sr-only': props.domainId }">Source System</span>
            <select id="quality-source-filter" v-model="sourceSystemId">
              <option value="">All source systems</option>
              <option v-for="source in sourceSystems" :key="source.id" :value="String(source.id)">
                {{ source.name }}
              </option>
            </select>
          </label>
          <template #footer
            ><p v-if="summary" class="data-quality__scope">
              {{ summary.total_assets }} Assets in the current scope
            </p></template
          >
        </MarketplaceFilterPanel>

        <section class="data-quality__inventory" aria-label="Data Quality Asset inventory">
          <header class="data-quality__inventory-heading">
            <div>
              <p class="data-quality__eyebrow">Data Asset inventory</p>
              <h2>Quality across your data</h2>
              <p>Current assessments and check coverage for each Asset.</p>
            </div>
            <section class="data-quality__trend" aria-label="30-day average quality trend">
              <div class="data-quality__trend-heading">
                <span><Activity aria-hidden="true" /> 30-day trend</span>
                <strong v-if="trendChange !== null" :class="{ 'is-down': trendChange < 0 }">
                  {{ trendChange > 0 ? '+' : '' }}{{ trendChange.toFixed(2) }} pp
                </strong>
              </div>
              <svg
                v-if="trendPath"
                class="data-quality__sparkline"
                viewBox="0 0 220 50"
                role="img"
                aria-label="Daily average Data Quality scores for the last 30 days"
                preserveAspectRatio="none"
              >
                <path :d="trendPath" />
                <template v-for="(point, index) in trendPoints" :key="point.date">
                  <circle
                    v-if="point.average_score !== null"
                    :cx="(index / Math.max(1, trendPoints.length - 1)) * 220"
                    :cy="trendY(Number(point.average_score))"
                    r="2.5"
                  >
                    <title>{{ trendTitle(index) }}</title>
                  </circle>
                </template>
              </svg>
              <p v-else-if="trendError">{{ trendError }}</p>
              <p v-else>Not enough assessment history yet.</p>
            </section>
          </header>

          <p v-if="error" class="data-quality__message" role="alert">
            {{ error }}
            <button type="button" class="text-link" @click="load">Retry</button>
          </p>
          <MarketplaceLoadingRows
            v-else-if="loading"
            label="Loading Data Quality assessments…"
            :rows="5"
            compact
          />
          <p v-else-if="!items.length" class="data-quality__message marketplace-empty-row">
            <span class="marketplace-empty-message">{{
              hasFilters
                ? 'No data assets match your filters.'
                : 'No data assets to assess yet. Catalogued assets appear here when they are available in this scope.'
            }}</span>
            <button
              v-if="hasFilters"
              class="text-link"
              type="button"
              @click="
                searchText = '';
                clearFilters();
              "
            >
              Clear filters
            </button>
          </p>
          <div
            v-else
            class="data-quality__table-wrap"
            tabindex="0"
            role="region"
            aria-label="Asset inventory table"
          >
            <table
              class="data-quality__table data-quality__inventory-table data-quality__asset-table"
            >
              <caption class="sr-only">
                Data Quality status, check coverage, and latest execution by Data Asset
              </caption>
              <thead>
                <tr>
                  <th scope="col" :aria-sort="sortLabel('name')">
                    <button type="button" @click="chooseSort('name')">Asset</button>
                  </th>
                  <th v-if="!props.domainId" scope="col">Data Domain</th>
                  <th scope="col">{{ props.domainId ? 'Type' : 'Source System' }}</th>
                  <th scope="col" :aria-sort="sortLabel('active_checks')">
                    <button type="button" @click="chooseSort('active_checks')">
                      Checks <small>evaluated / active</small>
                    </button>
                  </th>
                  <th scope="col" :aria-sort="sortLabel('score')">
                    <button type="button" @click="chooseSort('score')">Quality</button>
                  </th>
                  <th scope="col" :aria-sort="sortLabel('coverage')">
                    <button type="button" @click="chooseSort('coverage')">Coverage</button>
                  </th>
                  <th
                    scope="col"
                    class="data-quality__execution-column"
                    :aria-sort="sortLabel('last_execution_at')"
                  >
                    <button type="button" @click="chooseSort('last_execution_at')">
                      Last checked
                    </button>
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="item in items" :key="item.asset.id">
                  <td>
                    <a
                      class="data-quality__asset-link"
                      :href="`#assets/${item.asset.id}?tab=data-quality`"
                    >
                      <AssetTypeIcon
                        :code="typeById.get(item.asset.asset_type_id)?.code ?? 'asset'"
                        size="sm"
                      />
                      <span>
                        <strong>{{ item.asset.name }}</strong>
                        <small v-if="item.asset_record.external_qualified_name">
                          {{ item.asset_record.external_qualified_name }}
                        </small>
                        <small v-else>{{ item.asset.asset_type_name }}</small>
                      </span>
                    </a>
                  </td>
                  <td v-if="!props.domainId">
                    <a
                      v-if="item.asset.data_domain_id"
                      class="data-quality__domain"
                      :href="`#domains/${item.asset.data_domain_id}`"
                    >
                      <EntityIcon entity-type="data_domain" size="xs" />
                      {{ item.asset.data_domain_name }}
                    </a>
                    <span v-else class="data-quality__muted">Not assigned</span>
                  </td>
                  <td>
                    {{
                      props.domainId
                        ? item.asset.asset_type_name
                        : (item.asset.source_system_name ?? 'Not assigned')
                    }}
                  </td>
                  <td>
                    <span class="data-quality__checks">
                      {{ item.evaluated_checks }} / {{ item.active_checks }}
                    </span>
                    <small v-if="item.error_checks" class="data-quality__error-count">
                      {{ item.error_checks }} error{{ item.error_checks === 1 ? '' : 's' }}
                    </small>
                  </td>
                  <td>
                    <DataQualityScorePopover
                      :item="item"
                      :open="openScoreAssetId === item.asset.id"
                      @update:open="
                        (open) => {
                          if (open) openScoreAssetId = item.asset.id;
                          else if (openScoreAssetId === item.asset.id) openScoreAssetId = null;
                        }
                      "
                    />
                  </td>
                  <td>
                    <div v-if="item.coverage !== null" class="data-quality__coverage">
                      <progress
                        :value="Number(item.coverage)"
                        max="100"
                        :aria-label="`${item.coverage}% check coverage for ${item.asset.name}`"
                      />
                      <span>{{ item.coverage }}%</span>
                    </div>
                    <span v-else class="data-quality__muted">—</span>
                  </td>
                  <td
                    :title="item.last_execution_at ? formatTimestamp(item.last_execution_at) : ''"
                  >
                    {{ formatTimestamp(item.last_execution_at) }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <footer class="data-quality__pagination" aria-label="Asset inventory pagination">
            <span>{{ visibleRange }}</span>
            <div>
              <button type="button" :disabled="page <= 1 || loading" @click="offset -= pageSize">
                Previous
              </button>
              <span>Page {{ page }} of {{ pageCount }}</span>
              <button
                type="button"
                :disabled="page >= pageCount || loading"
                @click="offset += pageSize"
              >
                Next
              </button>
            </div>
          </footer>
        </section>
      </MarketplaceDetailLayout>
    </section></MarketplacePage
  >
</template>

<style>
.data-quality {
  --data-quality-rag-green: var(--status-success);
  --data-quality-rag-amber: var(--status-warning);
  --data-quality-rag-red: var(--status-danger);
}
.data-quality__content {
  display: grid;
  gap: var(--layout-section-gap);
  /* Shared page navigation already supplies the gap above these results. */
  padding-bottom: var(--layout-section-gap);
}
.data-quality__metrics {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--layout-card-gap);
}
.data-quality__metric,
.data-quality__inventory {
  min-width: 0;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);
}
.data-quality__metric {
  display: flex;
  min-height: 7rem;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-4);
  color: var(--fg-primary);
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.data-quality__metric:hover:not(:disabled) {
  border-color: var(--fg-primary);
  background: var(--bg-hover);
}
.data-quality__metric[aria-pressed='true'] {
  border-color: var(--fg-primary);
  background: var(--bg-subtle);
}
.data-quality__metric:focus-visible,
.data-quality__monitoring-filter input:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.data-quality__metric:disabled {
  cursor: default;
}
.data-quality__metric-icon {
  display: grid;
  width: var(--space-7);
  height: var(--space-7);
  flex: 0 0 auto;
  place-items: center;
  border-radius: var(--radius-md);
  background: var(--entity-data-asset-background);
  color: var(--entity-data-asset-color);
}
.data-quality__metric-icon svg {
  width: var(--space-5);
  height: var(--space-5);
}
.data-quality__metric--healthy .data-quality__metric-icon {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.data-quality__metric--attention .data-quality__metric-icon {
  background: var(--status-warning-bg);
  color: var(--status-warning);
}
.data-quality__metric--critical .data-quality__metric-icon {
  background: var(--status-danger-bg);
  color: var(--status-danger);
}
.data-quality__metric-label,
.data-quality__metric small {
  display: block;
  margin: 0;
}
.data-quality__metric-label {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  font-weight: 600;
}
.data-quality__metric strong {
  display: block;
  margin-top: var(--space-1);
  color: var(--fg-primary);
  font-size: var(--font-size-section-heading);
  line-height: 1.2;
}
.data-quality__metric small {
  margin-top: var(--space-1);
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}

.data-quality__trend-heading,
.data-quality__pagination,
.data-quality__pagination > div {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}

.data-quality__monitoring-filter {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.data-quality__muted,
.data-quality__trend p {
  color: var(--fg-muted);
  font-size: var(--font-size-small);
}
.data-quality__inventory {
  overflow: hidden;
}
.data-quality__inventory-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-5);
  padding: var(--space-5);
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.data-quality__eyebrow {
  margin: 0 0 var(--space-1);
  color: var(--entity-data-asset-color);
  font-size: var(--font-size-caption);
  font-weight: 700;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}
.data-quality__inventory-heading h2 {
  margin: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-section-heading);
}
.data-quality__inventory-heading > div > p:last-child {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.data-quality__trend {
  width: min(16rem, 38%);
  flex: 0 0 auto;
}
.data-quality__trend-heading {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.data-quality__trend-heading > span {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
}
.data-quality__trend-heading svg {
  width: var(--space-4);
  height: var(--space-4);
}
.data-quality__trend-heading strong {
  color: var(--status-success);
}
.data-quality__trend-heading strong.is-down {
  color: var(--status-danger);
}
.data-quality__sparkline {
  display: block;
  width: 100%;
  height: 3rem;
  overflow: visible;
}
.data-quality__sparkline path {
  fill: none;
  stroke: var(--entity-data-asset-primary);
  stroke-linecap: round;
  stroke-linejoin: round;
  stroke-width: 2.5;
}
.data-quality__sparkline circle {
  fill: var(--entity-data-asset-primary);
  stroke: var(--bg-surface);
  stroke-width: 1;
}
.data-quality__table-wrap {
  overflow-x: auto;
}
.data-quality__table-wrap:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: calc(-1 * var(--focus-width));
}
.data-quality__table {
  width: 100%;
  border-collapse: collapse;
  text-align: left;
}
.data-quality__table th,
.data-quality__table td {
  padding: var(--space-3);
  border-bottom: var(--border-width) solid var(--border-subtle);
  vertical-align: middle;
  font-size: var(--font-size-caption);
}
.data-quality__table th {
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  white-space: nowrap;
  font-weight: var(--font-weight-semibold);
}
.data-quality__table th button {
  padding: 0;
  border: 0;
  background: none;
  color: inherit;
  font: inherit;
  font-weight: inherit;
  text-align: left;
  cursor: pointer;
}
.data-quality__table th button:focus-visible,
.data-quality__asset-link:focus-visible,
.data-quality__domain:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.data-quality__table th small {
  display: block;
  margin-top: var(--space-1);
  font-size: var(--font-size-caption);
  font-weight: 400;
}
.data-quality__table td {
  color: var(--fg-primary);
  font-size: var(--font-size-small);
}
.data-quality__asset-table {
  min-width: calc(var(--table-date-width) * 5);
}
.data-quality__asset-table th:first-child {
  min-width: calc(var(--table-date-width) + var(--space-9));
}
.data-quality__execution-column {
  min-width: var(--table-navigation-width);
}
.data-quality__inventory-table tr {
  height: calc(var(--form-select-height) + 2 * var(--space-3) + var(--border-width));
}
.data-quality__inventory-table td {
  line-height: var(--line-height-heading);
}
.data-quality__asset-link,
.data-quality__domain {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--link-color);
  text-decoration: none;
}
.data-quality__asset-link:hover,
.data-quality__domain:hover {
  text-decoration: underline;
}
.data-quality__asset-link > span {
  display: grid;
  min-width: 0;
}
.data-quality__asset-link strong,
.data-quality__asset-link small {
  overflow: hidden;
  max-width: 15rem;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.data-quality__asset-link small,
.data-quality__error-count {
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.data-quality__checks {
  white-space: nowrap;
}
.data-quality__error-count {
  display: block;
  color: var(--status-danger);
}
.data-quality__coverage {
  display: flex;
  min-width: 6rem;
  align-items: center;
  gap: var(--space-2);
  white-space: nowrap;
}
.data-quality__coverage progress {
  width: 3.5rem;
  height: var(--space-2);
  accent-color: var(--entity-data-asset-primary);
}
.data-quality__pagination {
  padding: var(--space-3) var(--space-4);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.data-quality__pagination > div {
  gap: var(--space-3);
}
.data-quality__pagination button {
  min-height: var(--form-control-height);
  padding-inline: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
}
.data-quality__pagination button:disabled {
  opacity: var(--disabled-opacity);
  cursor: not-allowed;
}
.data-quality__message,
.data-quality__notice {
  color: var(--fg-secondary);
}
.data-quality__message:where(:not(.marketplace-empty-row)),
.data-quality__notice {
  padding: var(--space-4);
}
.data-quality__message {
  margin: 0;
}
.data-quality__notice {
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
}
@media (max-width: 1100px) {
  .data-quality__metrics {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 720px) {
  .data-quality__metrics {
    grid-template-columns: minmax(0, 1fr);
  }
  .data-quality__inventory-heading {
    flex-direction: column;
  }
  .data-quality__trend {
    width: 100%;
  }
  .data-quality__pagination {
    align-items: flex-start;
    flex-direction: column;
  }
  .data-quality__pagination > div {
    width: 100%;
    justify-content: space-between;
  }
}
</style>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { ArrowLeft, ArrowRight, Filter, Search } from '@lucide/vue';
import MarketplaceLoadingRows from '../shared/MarketplaceLoadingRows.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import AppSelect from '../shared/AppSelect.vue';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import MarketplaceFilterPanel from '../shared/MarketplaceFilterPanel.vue';
import AssetTypeIcon from '../asset/AssetTypeIcon.vue';
import AssetQualityTrend from './AssetQualityTrend.vue';
import AssetQualityOutcomeHistory from './AssetQualityOutcomeHistory.vue';
import AssetQualityCheckTable from './AssetQualityCheckTable.vue';
import AssetQualityCheckDialog from './AssetQualityCheckDialog.vue';
import AssetQualityHierarchySummary from './AssetQualityHierarchySummary.vue';
import type { AssetDetail, AssetRelationship } from '../../services/assets';
import { viewReturnRoute } from '../../composables/usePersistentViewState';
import { anonymousVisitor } from '../../services/accessState';
import {
  getAssetQuality,
  getAssetQualityChecks,
  getAssetQualityTrend,
  getAssetQualityHistory,
  getAssetQualityExecutions,
  getAssetSodaEvidence,
  getCheckTrends,
  type CheckOutcome,
  type DataQualityCheckRead,
  type DataQualityAssetAggregate,
  type DataQualityResultRead,
  type CheckInventoryOptions,
  type DataQualityAssetSodaEvidenceRead,
} from '../../services/dataQuality';
import { qualityDate, qualityScore, qualityStatus, qualityTone } from './qualityPresentation';
import './assetQuality.css';

const props = defineProps<{
  assetId: number;
  asset?: AssetDetail;
  columns?: AssetRelationship[];
  columnsLoading?: boolean;
  columnsError?: string;
  relatedTotal?: number;
  relatedOffset?: number;
  relatedLimit?: number;
  aggregate?: DataQualityAssetAggregate | null;
  aggregateLoading?: boolean;
  aggregateError?: string;
}>();
defineEmits<{
  retryAggregate: [];
  aggregatePage: [offset: number];
  columnPage: [offset: number];
  retryColumns: [];
}>();
const isTable = computed(() => props.asset?.asset_type.code === 'table');
const isColumn = computed(() => props.asset?.asset_type.code === 'column');
const summary = ref<Awaited<ReturnType<typeof getAssetQuality>> | null>(null);
const trend = ref<Awaited<ReturnType<typeof getAssetQualityTrend>> | null>(null);
const checks = ref<Awaited<ReturnType<typeof getAssetQualityChecks>> | null>(null);
const executions = ref<Awaited<ReturnType<typeof getAssetQualityExecutions>> | null>(null);
const sodaEvidence = ref<DataQualityAssetSodaEvidenceRead | null>(null);
const history = ref<Awaited<ReturnType<typeof getAssetQualityHistory>> | null>(null);
const summaryLoading = ref(true),
  trendLoading = ref(true),
  checksLoading = ref(true),
  executionsLoading = ref(true),
  sodaEvidenceLoading = ref(true),
  historyLoading = ref(false);
const summaryError = ref(''),
  trendError = ref(''),
  checksError = ref(''),
  executionsError = ref(''),
  sodaEvidenceError = ref(''),
  historyError = ref('');
const days = ref<30 | 90>(30),
  checkOffset = ref(0),
  executionOffset = ref(0),
  historyOffset = ref(0);
const searchText = ref(''),
  search = ref(''),
  outcome = ref<CheckOutcome | ''>('');
const checkType = ref('');
const severity = ref<NonNullable<CheckInventoryOptions['severity']> | ''>('');
const checkLevel = ref<'direct' | 'column' | ''>('');
const onlyColumnsWithChecks = ref(false);
const recentResults = ref(new Map<number, DataQualityResultRead[]>());
const recentLoading = ref(false);
const recentError = ref('');
let recentRequest = 0;
const selectedCheck = ref<DataQualityCheckRead | null>(null);
// People can switch evidence views without losing their current filters or page.
const evidenceTab = ref('trend');
const evidenceTabs = computed(() =>
  [
    { id: 'trend', label: 'Quality history' },
    { id: 'executions', label: 'Recent executions' },
    { id: 'assessments', label: 'Assessment history' },
    { id: 'soda', label: 'Soda contracts and scans', count: sodaEvidence.value?.datasets.length },
  ].map((item) => ({
    ...item,
    controlId: `asset-quality-tab-${item.id}`,
    panelId: `asset-quality-panel-${item.id}`,
  })),
);
const assessmentPanel = ref<HTMLElement | null>(null);
const filtersOpen = ref(false);
const filtersTrigger = ref<HTMLButtonElement | null>(null);
const directChecks = computed(
  () =>
    checks.value?.items.filter((check) => !isTable.value || check.asset_id === props.assetId) ?? [],
);
// Repeat provenance only in individual check details when it differs across the group.
const sharedDatasetProvenance = computed(() => {
  const [first, ...others] = directChecks.value;
  if (!first || !others.length || !others.every((check) => check.provider === first.provider)) {
    return null;
  }
  return {
    provider: first.provider,
    description: others.every((check) => check.description === first.description)
      ? first.description
      : null,
  };
});
const columnGroups = computed(() => {
  const groups = new Map<
    number,
    { id: number; name: string; code: string; checks: DataQualityCheckRead[] }
  >();
  if (!isTable.value) return [];
  for (const check of checks.value?.items ?? []) {
    if (check.asset_id === props.assetId) continue;
    const group = groups.get(check.asset_id) ?? {
      id: check.asset_id,
      name: check.asset?.name ?? `Asset #${check.asset_id}`,
      code: check.asset?.asset_type_code ?? '',
      checks: [],
    };
    group.checks.push(check);
    groups.set(check.asset_id, group);
  }
  return [...groups.values()];
});
const filteredColumns = computed(() =>
  (props.columns ?? []).filter((column) => {
    const type = column.relationship_type;
    return (
      type.code === 'contains' &&
      type.is_active &&
      column.target_asset.asset_type?.code === 'column' &&
      (!type.constraints.length ||
        type.constraints.some(
          (constraint) =>
            constraint.source_asset_type_id === column.source_asset.asset_type_id &&
            constraint.target_asset_type_id === column.target_asset.asset_type_id,
        )) &&
      (!search.value ||
        (column.target_asset.display_name ?? column.target_asset.name)
          .toLocaleLowerCase()
          .includes(search.value.toLocaleLowerCase()))
    );
  }),
);
const otherColumns = computed(() => {
  const shown = new Set(columnGroups.value.map((group) => group.id));
  return filteredColumns.value.filter((column) => !shown.has(column.target_asset_id));
});
const completeContributors = computed(
  () =>
    props.aggregate?.offset === 0 &&
    props.aggregate.contributing_assets <= props.aggregate.assets.length,
);
function hasNoChecks(columnId: number) {
  // Absence on a paginated check page is not proof that a column has no checks.
  if (!props.aggregate) return false;
  if (props.aggregate.total_checks === props.aggregate.direct.total_checks) return true;
  return (
    completeContributors.value &&
    !props.aggregate.assets.some((asset) => asset.asset_id === columnId)
  );
}
const noCheckColumns = computed(() =>
  otherColumns.value.filter((column) => hasNoChecks(column.target_asset_id)),
);
const unlistedColumns = computed(() =>
  otherColumns.value.filter((column) => !hasNoChecks(column.target_asset_id)),
);
const activeFilters = computed(
  () =>
    [
      search.value,
      outcome.value,
      checkType.value,
      severity.value,
      checkLevel.value,
      onlyColumnsWithChecks.value,
    ].filter(Boolean).length,
);
const ownerName = computed(() => {
  const owner = props.asset?.ownership?.effective?.owner;
  return owner
    ? [owner.firstname, owner.lastname].filter(Boolean).join(' ') || owner.username
    : 'Not assigned';
});
const providers = computed(
  () => [...new Set(checks.value?.items.map((check) => check.provider) ?? [])].join(', ') || '—',
);
const typeOptions = computed(() => [
  { value: '', label: 'All dimensions / types' },
  ...(checks.value?.check_types ?? []).map((value) => ({ value, label: value })),
]);
const severityOptions = [
  { value: '', label: 'All severities' },
  ...(['low', 'medium', 'high', 'critical'] as const).map((value) => ({ value, label: value })),
];
function columnType(column: AssetRelationship) {
  const attribute = column.target_asset.attributes?.items.find((item) =>
    ['data_type', 'native_type'].includes(item.attribute_type.code),
  );
  return typeof attribute?.value === 'string' ? attribute.value : null;
}
function sodaDatasetChecksUrl(datasetCloudUrl: string | null): string | null {
  // Soda dataset pages expose the checks overview under a stable nested path.
  if (!datasetCloudUrl) return null;
  const base = datasetCloudUrl.replace(/\/+$/, '');
  return base.endsWith('/checks') ? base : `${base}/checks`;
}
const outcomeOptions: { value: CheckOutcome | ''; label: string }[] = [
  { value: '', label: 'All statuses' },
  { value: 'pass', label: 'Passed' },
  { value: 'warn', label: 'Warnings' },
  { value: 'fail', label: 'Failed' },
  { value: 'error', label: 'Errors' },
  { value: 'not_evaluated', label: 'Not evaluated' },
];
let summaryRequest = 0,
  trendRequest = 0,
  checkRequest = 0,
  executionRequest = 0,
  sodaEvidenceRequest = 0,
  historyRequest = 0;
let searchTimer: ReturnType<typeof setTimeout>;
async function loadSummary() {
  const request = ++summaryRequest;
  summaryLoading.value = true;
  summaryError.value = '';
  try {
    const result = await getAssetQuality(props.assetId);
    if (request === summaryRequest) summary.value = result;
  } catch {
    if (request === summaryRequest) summaryError.value = 'Current quality could not be loaded.';
  } finally {
    if (request === summaryRequest) summaryLoading.value = false;
  }
}
async function loadTrend() {
  const request = ++trendRequest;
  trendLoading.value = true;
  trendError.value = '';
  try {
    const result = await (isTable.value
      ? getAssetQualityTrend(props.assetId, days.value, true)
      : getAssetQualityTrend(props.assetId, days.value));
    if (request === trendRequest) trend.value = result;
  } catch {
    if (request === trendRequest) trendError.value = 'Quality trend could not be loaded.';
  } finally {
    if (request === trendRequest) trendLoading.value = false;
  }
}
async function loadChecks() {
  const request = ++checkRequest;
  checksLoading.value = true;
  checksError.value = '';
  try {
    const result = await getAssetQualityChecks(props.assetId, {
      search: search.value,
      outcome: outcome.value,
      offset: checkOffset.value,
      ...(isTable.value ? { includeDescendants: true } : {}),
      ...(checkLevel.value ? { checkLevel: checkLevel.value } : {}),
      ...(checkType.value ? { checkType: checkType.value } : {}),
      ...(severity.value ? { severity: severity.value } : {}),
    });
    if (request === checkRequest) {
      checks.value = result;
      void loadRecentResults();
    }
  } catch {
    if (request === checkRequest) checksError.value = 'Quality checks could not be loaded.';
  } finally {
    if (request === checkRequest) checksLoading.value = false;
  }
}
async function loadRecentResults() {
  const request = ++recentRequest;
  const ids = checks.value?.items.map((check) => check.id) ?? [];
  recentResults.value = new Map();
  recentError.value = '';
  if (!ids.length) {
    recentLoading.value = false;
    return;
  }
  recentLoading.value = true;
  try {
    const result = await getCheckTrends(ids, 90, 8);
    if (request === recentRequest)
      recentResults.value = new Map(result.items.map((item) => [item.check_id, item.points]));
  } catch {
    if (request === recentRequest) recentError.value = 'Recent check history could not be loaded.';
  } finally {
    if (request === recentRequest) recentLoading.value = false;
  }
}
async function loadExecutions() {
  const request = ++executionRequest;
  executionsLoading.value = true;
  executionsError.value = '';
  try {
    const result = await (isTable.value
      ? getAssetQualityExecutions(props.assetId, executionOffset.value, true)
      : getAssetQualityExecutions(props.assetId, executionOffset.value));
    if (request === executionRequest) executions.value = result;
  } catch {
    if (request === executionRequest)
      executionsError.value = 'Recent executions could not be loaded.';
  } finally {
    if (request === executionRequest) executionsLoading.value = false;
  }
}
async function loadSodaEvidence() {
  const request = ++sodaEvidenceRequest;
  sodaEvidenceLoading.value = true;
  sodaEvidenceError.value = '';
  if (anonymousVisitor.value) {
    // Public catalogue mode has no authenticated Soda credential context.
    sodaEvidence.value = {
      asset_id: props.assetId,
      asset_qualified_name: props.asset?.external_qualified_name ?? null,
      datasets: [],
    };
    sodaEvidenceLoading.value = false;
    return;
  }
  try {
    // Contract YAML and scan history are read from Soda for this exact asset scope.
    const result = await getAssetSodaEvidence(props.assetId);
    if (request === sodaEvidenceRequest) sodaEvidence.value = result;
  } catch (error) {
    if (request === sodaEvidenceRequest)
      sodaEvidenceError.value =
        error instanceof Error && error.message
          ? error.message
          : 'Soda evidence could not be loaded.';
  } finally {
    if (request === sodaEvidenceRequest) sodaEvidenceLoading.value = false;
  }
}
async function loadHistory() {
  const request = ++historyRequest;
  historyLoading.value = true;
  historyError.value = '';
  try {
    const result = await getAssetQualityHistory(props.assetId, historyOffset.value);
    if (request === historyRequest) history.value = result;
  } catch {
    if (request === historyRequest) historyError.value = 'Assessment history could not be loaded.';
  } finally {
    if (request === historyRequest) historyLoading.value = false;
  }
}
watch(searchText, (value) => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    search.value = value.trim();
  }, 300);
});
watch([search, outcome, checkType, severity, checkLevel, checkOffset], (values, previous) => {
  if (checkOffset.value && values.slice(0, -1).some((value, index) => value !== previous[index])) {
    checkOffset.value = 0;
    return;
  }
  void loadChecks();
});
watch(days, loadTrend);
watch(executionOffset, loadExecutions);
watch(historyOffset, () => {
  if (evidenceTab.value === 'assessments') void loadHistory();
});
watch(evidenceTab, (tab) => {
  // Persisted assessment evidence is only needed when the reader opens that view.
  if (tab === 'assessments' && !history.value && !historyLoading.value) void loadHistory();
});
watch(
  [() => props.assetId, isTable],
  () => {
    // Changing the selected Asset must never retain another Asset's evidence.
    summary.value = null;
    trend.value = null;
    checks.value = null;
    executions.value = null;
    sodaEvidence.value = null;
    historyRequest++;
    history.value = null;
    historyError.value = '';
    historyLoading.value = false;
    evidenceTab.value = 'trend';
    historyOffset.value = 0;
    selectedCheck.value = null;
    recentRequest++;
    recentResults.value = new Map();
    void loadSummary();
    void loadTrend();
    void loadChecks();
    void loadExecutions();
    void loadSodaEvidence();
  },
  { immediate: true },
);
onBeforeUnmount(() => {
  clearTimeout(searchTimer);
  summaryRequest++;
  trendRequest++;
  checkRequest++;
  executionRequest++;
  sodaEvidenceRequest++;
  historyRequest++;
  recentRequest++;
});
function clearFilters() {
  // Clear filter choices while preserving the current search and table ordering.
  outcome.value = '';
  checkType.value = '';
  severity.value = '';
  checkLevel.value = '';
  onlyColumnsWithChecks.value = false;
}
function closeFilters(event: KeyboardEvent) {
  // A select handles its own Escape before the surrounding filter controls close.
  if (event.defaultPrevented || !filtersOpen.value) return;
  event.preventDefault();
  filtersOpen.value = false;
  filtersTrigger.value?.focus();
}

async function viewHistory() {
  // The trend shortcut opens and focuses the persisted records it refers to.
  evidenceTab.value = 'assessments';
  await nextTick();
  assessmentPanel.value?.focus();
}
</script>
<template>
  <div class="asset-quality asset-quality-detail">
    <nav v-if="isTable" class="asset-quality-detail__return" aria-label="Data Quality context">
      <a :href="viewReturnRoute('#data-quality/datasets')"
        ><ArrowLeft aria-hidden="true" /> Back to datasets</a
      >
    </nav>
    <AssetQualityHierarchySummary
      :asset-id="assetId"
      :asset-type="asset?.asset_type.code"
      :assessment="aggregate ?? null"
      :direct-assessment="summary?.assessment"
      :latest-execution-at="summary?.latest_execution_at"
      :loading="aggregateLoading || summaryLoading"
      :error="aggregateError || summaryError"
      @retry="aggregateError ? $emit('retryAggregate') : loadSummary()"
      @page="$emit('aggregatePage', $event)"
    />
    <!-- Dataset context can be opened beside the checks without reserving a sidebar. -->
    <details class="asset-quality__card asset-quality-detail__context">
      <summary>{{ isTable ? 'Dataset details & scope' : 'Asset details & scope' }}</summary>
      <h2 class="sr-only">{{ isTable ? 'Dataset details' : 'Asset details' }}</h2>
      <dl class="asset-quality-detail__metadata">
        <div>
          <dt>Data domain</dt>
          <dd>{{ summary?.asset.data_domain_name ?? '—' }}</dd>
        </div>
        <div>
          <dt>Source system</dt>
          <dd>{{ asset?.source_system?.name ?? summary?.asset.source_system_name ?? '—' }}</dd>
        </div>
        <div>
          <dt>Owner</dt>
          <dd>{{ ownerName }}</dd>
        </div>
        <div>
          <dt>Providers shown</dt>
          <dd>{{ providers }}</dd>
        </div>
        <div>
          <dt>Last quality execution</dt>
          <dd>
            {{ qualityDate(aggregate?.latest_execution_at ?? summary?.latest_execution_at) }}
          </dd>
        </div>
      </dl>
      <a :href="`#assets/${assetId}`">View data asset <ArrowRight aria-hidden="true" /></a>
      <h3>Scope</h3>
      <p class="asset-quality__muted">
        {{
          isColumn
            ? 'Checks and outcomes for this column. Sibling columns are excluded.'
            : isTable
              ? 'This table and valid contained columns. Lineage and dependency relationships are excluded.'
              : 'Quality evidence for this physical asset.'
        }}
      </p>
    </details>
    <article class="asset-quality__card" aria-labelledby="asset-quality-checks-title">
      <header>
        <div>
          <h2 id="asset-quality-checks-title">Quality checks</h2>
          <p class="asset-quality__muted">
            {{
              isTable
                ? 'Latest results, grouped by table and contained asset.'
                : 'Latest results for this asset.'
            }}
          </p>
        </div>
        <div class="asset-quality-detail__toolbar">
          <div class="asset-quality-detail__search-field" @keydown.esc="closeFilters">
            <label class="sr-only" for="asset-quality-search">Search checks or columns</label>
            <div class="asset-quality-detail__search">
              <Search aria-hidden="true" />
              <input
                id="asset-quality-search"
                v-model="searchText"
                type="search"
                maxlength="255"
                placeholder="Search checks or columns…"
              />
            </div>
          </div>
          <button
            ref="filtersTrigger"
            type="button"
            class="button button-secondary"
            :aria-expanded="filtersOpen"
            aria-controls="asset-quality-filters"
            @click="filtersOpen = !filtersOpen"
            @keydown.esc="closeFilters"
          >
            <Filter aria-hidden="true" />
            Filters<span v-if="activeFilters"> ({{ activeFilters }})</span>
          </button>
          <span v-if="checks">{{ checks.total }} checks</span>
        </div>
      </header>
      <div
        :hidden="!filtersOpen"
        id="asset-quality-filters"
        class="asset-quality-detail__filters"
        @keydown.esc="closeFilters"
      >
        <MarketplaceFilterPanel
          :disclosure="false"
          :active-count="activeFilters"
          :clear-disabled="!activeFilters && !searchText"
          @clear="clearFilters"
        >
          <AppSelect
            id="asset-quality-outcome"
            v-model="outcome"
            label="Check status"
            size="compact"
            :options="outcomeOptions"
          />
          <AppSelect
            v-if="isTable"
            id="asset-quality-level"
            v-model="checkLevel"
            label="Check level"
            size="compact"
            :options="[
              { value: '', label: 'All levels' },
              { value: 'direct', label: 'Table checks' },
              { value: 'column', label: 'Column checks' },
            ]"
          />
          <AppSelect
            id="asset-quality-dimension"
            v-model="checkType"
            label="Dimension / type"
            size="compact"
            :options="typeOptions"
          />
          <AppSelect
            id="asset-quality-severity"
            v-model="severity"
            label="Severity"
            size="compact"
            :options="severityOptions"
          />
          <label
            v-if="isTable"
            class="marketplace-filter-panel__option asset-quality-detail__checkbox"
          >
            <input v-model="onlyColumnsWithChecks" type="checkbox" /> Only columns with checks
          </label>
        </MarketplaceFilterPanel>
      </div>
      <div v-if="recentError" role="alert">
        {{ recentError }}
        <button class="asset-quality__link" @click="loadRecentResults">
          Retry recent check history
        </button>
      </div>
      <MarketplaceLoadingRows
        v-if="checksLoading"
        label="Loading quality checks…"
        :rows="4"
        compact
      />
      <div v-else-if="checksError" role="alert">
        {{ checksError }}
        <button class="button button-secondary" @click="loadChecks">Retry quality checks</button>
      </div>
      <p v-else-if="!checks?.total">
        {{
          activeFilters
            ? 'No checks match these filters.'
            : 'No active quality checks are configured in this scope.'
        }}
      </p>
      <template v-else>
        <details v-if="isTable && checkLevel !== 'column'" class="asset-quality-detail__group" open>
          <summary>
            Dataset checks <span>{{ directChecks.length }} on this page</span>
            <span v-if="sharedDatasetProvenance">
              · Provider {{ sharedDatasetProvenance.provider }}
              <template v-if="sharedDatasetProvenance.description">
                · {{ sharedDatasetProvenance.description }}
              </template>
            </span>
          </summary>
          <p v-if="!directChecks.length" class="asset-quality__muted">
            No direct table checks on this page.
          </p>
          <AssetQualityCheckTable
            v-else
            :checks="directChecks"
            :histories="recentResults"
            :history-loading="recentLoading"
            :history-error="recentError"
            @select="selectedCheck = $event"
          />
        </details>
        <AssetQualityCheckTable
          v-else-if="!isTable"
          :checks="directChecks"
          :histories="recentResults"
          :history-loading="recentLoading"
          :history-error="recentError"
          @select="selectedCheck = $event"
        />
        <details v-for="group in columnGroups" :key="group.id" class="asset-quality-detail__group">
          <summary>
            <AssetTypeIcon :code="group.code" size="sm" /> {{ group.name }}
            <span>{{ group.checks.length }} checks on this page</span>
          </summary>
          <p class="asset-quality__muted">
            <a :href="`#assets/${group.id}?tab=data-quality`"
              >View {{ group.code === 'column' ? 'column' : 'asset' }} quality
              <ArrowRight aria-hidden="true"
            /></a>
          </p>
          <AssetQualityCheckTable
            :checks="group.checks"
            :histories="recentResults"
            :history-loading="recentLoading"
            :history-error="recentError"
            @select="selectedCheck = $event"
          />
        </details>
      </template>
      <template v-if="isTable">
        <MarketplaceLoadingRows
          v-if="columnsLoading"
          label="Loading contained columns…"
          :rows="2"
          compact
        />
        <div v-else-if="columnsError" role="alert">
          {{ columnsError }}
          <button class="asset-quality__link" @click="$emit('retryColumns')">Retry columns</button>
        </div>
        <template v-else-if="!onlyColumnsWithChecks && checkLevel !== 'direct'">
          <details v-if="noCheckColumns.length" class="asset-quality-detail__group">
            <summary>
              Show {{ noCheckColumns.length }} columns without checks on this metadata page
            </summary>
            <ul>
              <li v-for="column in noCheckColumns" :key="column.target_asset_id">
                <a :href="`#assets/${column.target_asset_id}?tab=data-quality`">{{
                  column.target_asset.display_name ?? column.target_asset.name
                }}</a
                ><span v-if="columnType(column)" class="asset-quality__muted">
                  · {{ columnType(column) }}</span
                >
              </li>
            </ul>
          </details>
          <details v-if="unlistedColumns.length" class="asset-quality-detail__group">
            <summary>
              Browse {{ unlistedColumns.length }} other contained columns on this metadata page
            </summary>
            <p class="asset-quality__muted">
              Their checks may be on another check page or excluded by the selected filters.
            </p>
            <ul>
              <li v-for="column in unlistedColumns" :key="column.target_asset_id">
                <a :href="`#assets/${column.target_asset_id}?tab=data-quality`">{{
                  column.target_asset.display_name ?? column.target_asset.name
                }}</a
                ><span v-if="columnType(column)" class="asset-quality__muted">
                  · {{ columnType(column) }}</span
                >
              </li>
            </ul>
          </details>
        </template>
        <nav
          v-if="relatedTotal && relatedTotal > (relatedLimit ?? 10)"
          class="asset-quality__pagination"
          aria-label="Column metadata pages"
        >
          <button
            class="button button-secondary"
            :disabled="columnsLoading || !relatedOffset"
            @click="$emit('columnPage', (relatedOffset ?? 0) - (relatedLimit ?? 10))"
          >
            Previous related assets
          </button>
          <span
            >Related asset page
            {{ Math.floor((relatedOffset ?? 0) / (relatedLimit ?? 10)) + 1 }}</span
          >
          <button
            class="button button-secondary"
            :disabled="
              columnsLoading || (relatedOffset ?? 0) + (relatedLimit ?? 10) >= relatedTotal
            "
            @click="$emit('columnPage', (relatedOffset ?? 0) + (relatedLimit ?? 10))"
          >
            Next related assets
          </button>
        </nav>
      </template>
      <nav
        v-if="checks && checks.total > 10"
        class="asset-quality__pagination"
        aria-label="Quality check pages"
      >
        <button
          class="button button-secondary"
          :disabled="checksLoading || checkOffset === 0"
          @click="checkOffset -= 10"
        >
          Previous checks
        </button>
        <span
          >{{ checkOffset + 1 }}–{{ Math.min(checkOffset + 10, checks.total) }} of
          {{ checks.total }}</span
        >
        <button
          class="button button-secondary"
          :disabled="checksLoading || checkOffset + 10 >= checks.total"
          @click="checkOffset += 10"
        >
          Next checks
        </button>
      </nav>
    </article>
    <!-- Secondary evidence shares one panel while each view retains its current page. -->
    <section class="asset-quality__card asset-quality-detail__evidence">
      <MarketplacePageNavigation
        as="div"
        scope="section"
        mode="tabs"
        wrap
        aria-label="Quality evidence"
        :items="evidenceTabs"
        :active-id="evidenceTab"
        @select="evidenceTab = $event"
      />
      <article
        :hidden="evidenceTab !== 'trend'"
        id="asset-quality-panel-trend"
        role="tabpanel"
        aria-labelledby="asset-quality-tab-trend"
        tabindex="0"
      >
        <header>
          <div>
            <h2 class="sr-only">Quality history</h2>
            <p class="asset-quality__muted">
              Persisted direct assessment scores.
              {{
                isTable
                  ? 'Outcomes include valid contained checks.'
                  : 'Outcomes belong to this asset only.'
              }}
            </p>
          </div>
          <AppSelect
            id="asset-quality-period"
            v-model="days"
            label="Trend period"
            label-hidden
            size="compact"
            :options="[
              { value: 30, label: 'Last 30 days' },
              { value: 90, label: 'Last 90 days' },
            ]"
          />
        </header>
        <MarketplaceLoadingRows
          v-if="trendLoading"
          label="Loading quality trend…"
          :rows="3"
          compact
        />
        <div v-else-if="trendError" role="alert">
          {{ trendError }}
          <button class="button button-secondary" @click="loadTrend">Retry quality trend</button>
        </div>
        <div v-else-if="trend" class="asset-quality-detail__charts">
          <section aria-label="Assessment score history">
            <h3>Assessment score</h3>
            <AssetQualityTrend :trend="trend" />
          </section>
          <section aria-label="Check outcome history">
            <h3>Check outcomes</h3>
            <AssetQualityOutcomeHistory :points="trend.outcomes ?? []" />
          </section>
        </div>
        <button class="asset-quality__link" @click="viewHistory">View history →</button>
      </article>
      <article
        :hidden="evidenceTab !== 'executions'"
        id="asset-quality-panel-executions"
        role="tabpanel"
        aria-labelledby="asset-quality-tab-executions"
        tabindex="0"
      >
        <header>
          <div>
            <h2 id="asset-quality-executions-title">Recent executions</h2>
            <p class="asset-quality__muted">
              {{
                isTable
                  ? 'Results for this table and valid contained assets.'
                  : 'Results for this asset only.'
              }}
              Run status is separate from check outcomes.
            </p>
          </div>
        </header>
        <MarketplaceLoadingRows
          v-if="executionsLoading"
          label="Loading recent executions…"
          :rows="3"
          compact
        />
        <div v-else-if="executionsError" role="alert">
          {{ executionsError }}
          <button class="button button-secondary" @click="loadExecutions">
            Retry recent executions
          </button>
        </div>
        <p v-else-if="!executions?.total">No quality executions recorded for this asset.</p>
        <div
          v-else
          class="asset-quality__table-wrap"
          role="region"
          aria-label="Execution results"
          tabindex="0"
        >
          <table>
            <caption class="sr-only">
              Quality executions with results for this asset
            </caption>
            <thead>
              <tr>
                <th>Execution</th>
                <th>Started (UTC)</th>
                <th>Run status</th>
                <th>Checks</th>
                <th>Passed</th>
                <th>Warnings</th>
                <th>Failed</th>
                <th>Errors</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="execution in executions.items" :key="execution.id">
                <td>
                  <span :title="execution.external_execution_id ?? `Execution #${execution.id}`"
                    >{{ execution.provider }} ·
                    {{ execution.execution_kind === 'observation' ? 'Observation' : 'Execution' }}
                    #{{ execution.id }}</span
                  >
                  <p v-if="execution.error_message" class="asset-quality__description">
                    Execution reported an error.
                  </p>
                </td>
                <td>{{ qualityDate(execution.started_at, 'UTC') }}</td>
                <td>
                  <MarketplaceStatusBadge
                    :label="execution.execution_status"
                    :tone="execution.execution_status === 'failed' ? 'danger' : 'neutral'"
                  />
                </td>
                <td>{{ execution.total_checks ?? '—' }}</td>
                <td>{{ execution.passed_checks ?? '—' }}</td>
                <td>{{ execution.warned_checks ?? '—' }}</td>
                <td>{{ execution.failed_checks ?? '—' }}</td>
                <td>{{ execution.error_checks ?? '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <nav
          v-if="executions && executions.total > 5"
          class="asset-quality__pagination"
          aria-label="Execution pages"
        >
          <button
            class="button button-secondary"
            :disabled="executionsLoading || executionOffset === 0"
            @click="executionOffset -= 5"
          >
            Newer executions
          </button>
          <span
            >{{ executionOffset + 1 }}–{{ Math.min(executionOffset + 5, executions.total) }} of
            {{ executions.total }}</span
          >
          <button
            class="button button-secondary"
            :disabled="executionsLoading || executionOffset + 5 >= executions.total"
            @click="executionOffset += 5"
          >
            Older executions
          </button>
        </nav>
      </article>
      <article
        :hidden="evidenceTab !== 'assessments'"
        id="asset-quality-panel-assessments"
        ref="assessmentPanel"
        role="tabpanel"
        aria-labelledby="asset-quality-tab-assessments"
        tabindex="0"
      >
        <h2>Assessment history</h2>
        <p class="asset-quality__muted">
          Persisted scores and policy versions. Execution scores are not reconstructed from current
          configuration.
        </p>
        <MarketplaceLoadingRows
          v-if="historyLoading"
          label="Loading assessment history…"
          :rows="3"
          compact
        />
        <div v-else-if="historyError" role="alert">
          {{ historyError }}
          <button class="button button-secondary" @click="loadHistory">
            Retry assessment history
          </button>
        </div>
        <p v-else-if="!history?.total">No historical assessments recorded.</p>
        <div
          v-else
          class="asset-quality__table-wrap"
          role="region"
          aria-label="Assessment records"
          tabindex="0"
        >
          <table>
            <caption class="sr-only">
              Persisted assessment history
            </caption>
            <thead>
              <tr>
                <th>Assessed</th>
                <th>Score</th>
                <th>Status</th>
                <th>Coverage</th>
                <th>Policy</th>
                <th>Record</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in history.items" :key="item.id">
                <td>{{ qualityDate(item.assessed_at) }}</td>
                <td>{{ qualityScore(item.score) }}</td>
                <td>
                  <MarketplaceStatusBadge
                    :label="qualityStatus(item.rag_status)"
                    :tone="qualityTone(item.rag_status)"
                    with-indicator
                  />
                </td>
                <td>{{ qualityScore(item.coverage) }}</td>
                <td>{{ item.policy_version }}</td>
                <td>{{ item.record_status }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <nav
          v-if="history && history.total > 10"
          class="asset-quality__pagination"
          aria-label="Assessment history pages"
        >
          <button
            class="button button-secondary"
            :disabled="historyLoading || historyOffset === 0"
            @click="historyOffset -= 10"
          >
            Newer assessments
          </button>
          <span
            >{{ historyOffset + 1 }}–{{ Math.min(historyOffset + 10, history.total) }} of
            {{ history.total }}</span
          >
          <button
            class="button button-secondary"
            :disabled="historyLoading || historyOffset + 10 >= history.total"
            @click="historyOffset += 10"
          >
            Older assessments
          </button>
        </nav>
      </article>
      <article
        :hidden="evidenceTab !== 'soda'"
        id="asset-quality-panel-soda"
        role="tabpanel"
        aria-labelledby="asset-quality-tab-soda"
        tabindex="0"
      >
        <header>
          <div>
            <h2 id="asset-quality-soda-title">Soda contracts and scans</h2>
            <p class="asset-quality__muted">
              Live Soda checks, contract YAML revisions, and recent scan history for mapped
              datasets.
            </p>
          </div>
          <span v-if="sodaEvidence">{{ sodaEvidence.datasets.length }} dataset mappings</span>
        </header>
        <MarketplaceLoadingRows
          v-if="sodaEvidenceLoading"
          label="Loading Soda evidence…"
          :rows="3"
          compact
        />
        <div v-else-if="sodaEvidenceError" role="alert">
          {{ sodaEvidenceError }}
          <button class="button button-secondary" @click="loadSodaEvidence">
            Retry Soda evidence
          </button>
        </div>
        <p v-else-if="!sodaEvidence?.datasets.length">
          {{
            anonymousVisitor
              ? 'Sign in as an administrator to view Soda contract and scan evidence.'
              : 'No mapped Soda dataset evidence is available for this asset.'
          }}
        </p>
        <div v-else>
          <details
            v-for="dataset in sodaEvidence.datasets"
            :key="`${dataset.datasource_id}-${dataset.dataset_id}`"
            class="asset-quality-detail__group"
            open
          >
            <summary>
              {{ dataset.dataset_qualified_name }}
              <span>{{ dataset.datasource_name }}</span>
            </summary>
            <p class="asset-quality__muted">
              Datasource {{ dataset.datasource_name }} · ID {{ dataset.dataset_id }}
              <template v-if="dataset.dataset_cloud_url">
                ·
                <a :href="dataset.dataset_cloud_url" target="_blank" rel="noreferrer noopener"
                  >Open dataset in Soda</a
                >
                ·
                <a
                  :href="sodaDatasetChecksUrl(dataset.dataset_cloud_url) ?? undefined"
                  target="_blank"
                  rel="noreferrer noopener"
                  >Open checks in Soda</a
                >
              </template>
            </p>
            <h3>Checks</h3>
            <p v-if="!dataset.checks.length" class="asset-quality__muted">
              No Soda checks are currently linked to this dataset.
            </p>
            <div
              v-else
              class="asset-quality__table-wrap"
              role="region"
              aria-label="Soda checks"
              tabindex="0"
            >
              <table>
                <caption class="sr-only">
                  Soda checks for
                  {{
                    dataset.dataset_qualified_name
                  }}
                </caption>
                <thead>
                  <tr>
                    <th>Name</th>
                    <th>Status</th>
                    <th>Type</th>
                    <th>Column</th>
                    <th>Last run (UTC)</th>
                    <th>Link</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="check in dataset.checks" :key="check.id">
                    <td>{{ check.name }}</td>
                    <td>{{ check.evaluation_status ?? '—' }}</td>
                    <td>{{ check.check_type ?? '—' }}</td>
                    <td>{{ check.column ?? '—' }}</td>
                    <td>{{ qualityDate(check.last_check_run_time, 'UTC') }}</td>
                    <td>
                      <a
                        v-if="check.cloud_url"
                        :href="check.cloud_url"
                        target="_blank"
                        rel="noreferrer noopener"
                        >Open</a
                      >
                      <span v-else>—</span>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <h3>Contract history</h3>
            <p v-if="!dataset.contracts.length" class="asset-quality__muted">
              No published contracts were returned for this dataset.
            </p>
            <details
              v-for="contract in dataset.contracts"
              :key="contract.id"
              class="asset-quality-detail__group"
            >
              <summary>
                Contract {{ contract.id }}
                <span>{{ qualityDate(contract.created, 'UTC') }}</span>
              </summary>
              <p class="asset-quality__muted">
                Updated {{ qualityDate(contract.last_updated, 'UTC') }}
                <template v-if="contract.cloud_url">
                  ·
                  <a :href="contract.cloud_url" target="_blank" rel="noreferrer noopener"
                    >Open in Soda</a
                  >
                </template>
              </p>
              <pre v-if="contract.contents" class="asset-quality__description">
                  {{ contract.contents }}
                </pre>
              <p v-else class="asset-quality__muted">No YAML content provided.</p>
            </details>
            <h3>Scan history</h3>
            <p v-if="!dataset.scans.length" class="asset-quality__muted">
              No scans were returned for this dataset.
            </p>
            <div v-else class="asset-quality__table-wrap">
              <table>
                <caption class="sr-only">
                  Soda scans for
                  {{
                    dataset.dataset_qualified_name
                  }}
                </caption>
                <thead>
                  <tr>
                    <th>Scan time (UTC)</th>
                    <th>State</th>
                    <th>Type</th>
                    <th>Reference</th>
                    <th>Link</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="scan in dataset.scans" :key="scan.id">
                    <td>{{ qualityDate(scan.scan_time, 'UTC') }}</td>
                    <td>{{ scan.state ?? '—' }}</td>
                    <td>{{ scan.scan_type ?? '—' }}</td>
                    <td>{{ scan.scan_reference ?? '—' }}</td>
                    <td>
                      <a
                        v-if="scan.cloud_url"
                        :href="scan.cloud_url"
                        target="_blank"
                        rel="noreferrer noopener"
                        >Open</a
                      >
                      <span v-else>—</span>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </details>
        </div>
      </article>
    </section>
    <AssetQualityCheckDialog
      v-if="selectedCheck"
      :key="selectedCheck.id"
      :check="selectedCheck"
      @close="selectedCheck = null"
    />
  </div>
</template>
<style scoped>
.asset-quality-detail {
  gap: var(--space-3);
}
.asset-quality-detail :deep(.asset-quality__card) {
  padding: var(--space-4);
}
.asset-quality-detail header,
.asset-quality-detail__toolbar {
  display: flex;
  max-width: 100%;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2) var(--space-3);
}
.asset-quality-detail header {
  margin-bottom: var(--space-2);
}
.asset-quality-detail header p {
  margin-bottom: 0;
}
.asset-quality-detail__toolbar .button svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.asset-quality-detail__search-field {
  min-width: 0;
  width: 18rem;
  max-width: 100%;
}
.asset-quality-detail__search {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-2);
  padding-inline: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  color: var(--fg-muted);
}
.asset-quality-detail__search:focus-within {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.asset-quality-detail__search svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  flex: none;
}
.asset-quality-detail__search input {
  width: 100%;
  min-width: 0;
  min-height: var(--space-8);
  padding: 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-small);
}
.asset-quality-detail__filters {
  margin-bottom: var(--space-3);
}
.asset-quality-detail__filters :deep(.marketplace-filter-panel__body) {
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 12rem), 1fr));
  align-items: end;
}
.asset-quality-detail__evidence :deep(.marketplace-page-navigation) {
  margin-bottom: var(--space-3);
}
.asset-quality-detail__evidence :deep([role='tab']) {
  min-height: var(--space-8);
  padding-block: var(--space-2);
}
.asset-quality-detail .asset-quality-detail__context {
  padding-block: var(--space-2);
}
.asset-quality-detail__context summary {
  overflow-wrap: anywhere;
}
.asset-quality-detail__context h3 {
  margin-block: var(--space-3) var(--space-1);
  font-size: var(--font-size-small);
}
.asset-quality-detail__return a,
.asset-quality-detail__context a {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  font-size: var(--font-size-caption);
}

.asset-quality-detail__checkbox {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--font-size-caption);
}
.asset-quality-detail__metadata {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 10rem), 1fr));
  gap: var(--space-3);
  margin-block: var(--space-3);
}
.asset-quality-detail__metadata > div {
  display: grid;
  gap: var(--space-1);
}
.asset-quality-detail__metadata dd {
  margin: 0;
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-medium);
}
.asset-quality-detail__charts {
  /* Stack when the evidence panel is too narrow for two readable charts. */
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, var(--chart-score-width)), 1fr));
  gap: var(--space-4);
}
.asset-quality-detail__charts > section {
  min-width: 0;
}
.asset-quality-detail__charts h3 {
  color: var(--fg-heading);
  font-size: var(--font-size-caption);
}
.asset-quality-detail__charts :deep(svg) {
  max-height: 12rem;
}
.asset-quality-detail__group {
  margin-block: var(--space-2);
  border: var(--border-width) solid var(--border-subtle);
  border-radius: var(--radius-md);
  overflow: hidden;
}
.asset-quality-detail__group > summary {
  padding: var(--space-2) var(--space-3);
  background: var(--bg-subtle);
  font-size: var(--font-size-caption);
}
.asset-quality-detail .asset-quality-detail__group[open] > summary {
  margin-bottom: 0;
}
.asset-quality-detail__group > summary span {
  margin-inline-start: var(--space-2);
  color: var(--fg-muted);
  font-weight: normal;
}
.asset-quality-detail__group > p,
.asset-quality-detail__group > ul {
  padding-inline: var(--space-3);
  font-size: var(--font-size-caption);
}
.asset-quality-detail :deep(th),
.asset-quality-detail :deep(td) {
  padding: var(--space-2);
  font-size: var(--font-size-caption);
}
.asset-quality-detail button:focus-visible,
.asset-quality-detail a:focus-visible,
.asset-quality-detail summary:focus-visible,
.asset-quality-detail input[type='checkbox']:focus-visible,
.asset-quality-detail [tabindex='0']:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.asset-quality-detail button:disabled {
  color: var(--fg-muted);
  cursor: not-allowed;
}
@media (max-width: 600px) {
  .asset-quality-detail__evidence :deep(.marketplace-page-navigation) {
    gap: var(--space-1) var(--space-3);
  }
  .asset-quality-detail__evidence :deep([role='tab']) {
    padding-inline: var(--space-1);
  }
  .asset-quality-detail__toolbar {
    width: 100%;
  }
  .asset-quality-detail__search-field {
    width: 100%;
  }
  .asset-quality-detail :deep(.asset-quality__pagination) {
    flex-wrap: wrap;
    justify-content: center;
  }
}
</style>

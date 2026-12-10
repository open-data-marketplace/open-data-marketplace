<script setup lang="ts">
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import MarketplacePage from '../shared/MarketplacePage.vue';
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { RefreshCw } from '@lucide/vue';
import { ApiError } from '../../services/auth';
import { listDomains, type Domain } from '../../services/domains';
import { getMaturityOverview, getCoverageOverview } from '../../services/dataManagementMaturity';
import type { CoverageOverview } from '../../services/generated/coverage_overview';
import type { CoverageMetric } from '../../services/generated/coverage_metric';
import type { Attribution } from '../../services/generated/attribution';
import type { Metric } from '../../services/generated/metric';
import type { Overview } from '../../services/generated/overview';
import type { DrilldownPage } from '../../services/generated/drilldown_page';
import type { EntityIdentity } from '../shared/entityVisuals';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import MaturityMetricCard from './MaturityMetricCard.vue';
import MaturityMetricCell from './MaturityMetricCell.vue';
import MaturityStatusIndicator from './MaturityStatusIndicator.vue';
import { maturityThresholdHelp } from './maturityStatus';
import MaturityRecordsDrawer from './MaturityRecordsDrawer.vue';
import MaturityCoverageSection from './MaturityCoverageSection.vue';
import { resolveMaturityStatus } from './maturityStatus';
import AgentPage from '../agent/AgentPage.vue';
import AssistantPanel from '../agent/AssistantPanel.vue';
import AskAIButton from '../agent/AskAIButton.vue';

const props = defineProps<{ routeQuery: string; publicMode?: boolean; currentUserId?: number }>();
const emit = defineEmits<{ navigate: [route: string] }>();

const KPI_PRESENTATION = [
  {
    key: 'use_cases_without_meaningful_business_value',
    title: 'Use Cases without meaningful value',
    icon: 'use_case',
  },
  {
    key: 'data_products_without_consuming_use_cases',
    title: 'Products without contracted Use Cases',
    icon: 'data_product',
  },
  {
    key: 'data_assets_without_description',
    title: 'Assets without description',
    icon: 'data_asset',
  },
  {
    key: 'data_assets_without_effective_data_owner',
    title: 'Assets without effective owner',
    icon: 'user',
  },
  {
    key: 'data_products_without_business_terms',
    title: 'Products without Business Terms',
    icon: 'business_term',
  },
  {
    key: 'approved_cdes',
    title: 'Approved CDEs',
    icon: 'critical_data_element',
  },
] as const satisfies readonly {
  key: DrilldownPage['definition']['key'];
  title: string;
  icon: EntityIdentity;
}[];

const numberFormat = new Intl.NumberFormat();
const overview = ref<Overview | null>(null);
const coverageOverview = ref<CoverageOverview | null>(null);
const coverageError = ref('');
const coverageSection = ref<InstanceType<typeof MaturityCoverageSection> | null>(null);
const coverageKeys = [
  'data_assets_without_active_checks',
  'approved_cdes_with_data_quality_coverage_gaps',
  'data_products_with_data_quality_coverage_gaps',
  'source_systems_with_data_quality_coverage_gaps',
] as const;
const coverageLabels = [
  'Assets without active checks',
  'Approved CDEs with gaps',
  'Products with gaps',
  'Source Systems with gaps',
] as const;
const columnGroup = computed<'governance' | 'quality'>(() =>
  routeParams.value.get('columns') === 'quality' ? 'quality' : 'governance',
);
function coverageMetricForRow(row: CoverageOverview['rows'][number], key: CoverageMetric['key']) {
  // Use the backend's direct attribution rows for each Data Quality table cell.
  return row.metrics.find((metric) => metric.key === key);
}
function coverageDisplay(metric: CoverageMetric | undefined) {
  // Counts and percentages use the same scoped measurement and applicability state.
  if (!metric || metric.percentage_status === 'not_applicable') return '—';
  return displayMode.value === 'percentages' ? `${metric.percentage}%` : String(metric.numerator);
}
function openCoverageDrill(key: CoverageMetric['key'], target?: Attribution) {
  // Reuse the coverage evidence dialog for summary and domain cells.
  coverageSection.value?.openDrill(key, null, target ?? null);
}
const domains = ref<Domain[]>([]);
const domainsLoading = ref(true);
const domainsError = ref('');
const overviewLoading = ref(true);
const overviewRefreshing = ref(false);
const overviewError = ref('');
const accessDenied = ref(false);
const assistantOpen = ref(false);
const assistantCreated = ref(false);
const assistantTrigger = ref<InstanceType<typeof AskAIButton> | null>(null);
const assistantScope = computed(() => ({
  domain_ids: (overview.value?.filters.requested_domain_ids ?? selectedDomainIds.value).length
    ? [...(overview.value?.filters.requested_domain_ids ?? selectedDomainIds.value)]
    : null,
  domain_scope: overview.value?.filters.domain_scope ?? domainScope.value,
  include_enterprise_shared: includeShared.value,
  include_unassigned: includeUnassigned.value,
}));
const assistantScopeLabel = computed(() => {
  const filters = overview.value?.filters;
  if (!filters) return scopeLabel.value;
  if (
    !filters.requested_domain_ids.length &&
    filters.include_enterprise_shared &&
    filters.include_unassigned
  )
    return 'All domains, including shared and unassigned';
  const names = filters.resolved_domain_ids.map(
    (id) => domains.value.find((domain) => domain.id === id)?.name ?? `Domain ${id}`,
  );
  return [
    names.length ? names.join(', ') : 'All Data Domains',
    ...(filters.include_enterprise_shared ? ['Enterprise / shared'] : []),
    ...(filters.include_unassigned ? ['Unassigned'] : []),
  ].join(' · ');
});
function openAssistant() {
  assistantCreated.value = true;
  assistantOpen.value = true;
}
function closeAssistant() {
  assistantOpen.value = false;
  void nextTick(() => assistantTrigger.value?.focus());
}
watch(accessDenied, (denied) => {
  if (denied) {
    assistantOpen.value = false;
    assistantCreated.value = false;
  }
});
const filtersOpen = ref(false);
const selectedDraftIds = ref<number[]>([]);
const draftDomainScope = ref<'direct' | 'descendants'>('direct');
const draftIncludeShared = ref(false);
const draftIncludeUnassigned = ref(false);
const filterButton = ref<HTMLButtonElement | null>(null);
const filterPanel = ref<HTMLDivElement | null>(null);
const drawerTrigger = ref<HTMLElement | null>(null);
let overviewController: AbortController | undefined;
let overviewRequest = 0;
let domainRequest = 0;

const routeParams = computed(() => new URLSearchParams(props.routeQuery));
const selectedDomainIds = computed(() => {
  const raw = routeParams.value.get('domains');
  if (!raw) return [];
  return [
    ...new Set(
      raw
        .split(',')
        .map(Number)
        .filter((id) => Number.isSafeInteger(id) && id > 0),
    ),
  ];
});
const domainScope = computed<'direct' | 'descendants'>(() =>
  routeParams.value.get('scope') === 'descendants' ? 'descendants' : 'direct',
);
const explicitIncludeShared = computed(() => readBoolean(routeParams.value.get('shared')));
const explicitIncludeUnassigned = computed(() => readBoolean(routeParams.value.get('unassigned')));
const includeShared = computed(
  () =>
    overview.value?.filters.include_enterprise_shared ??
    explicitIncludeShared.value ??
    selectedDomainIds.value.length === 0,
);
const includeUnassigned = computed(
  () =>
    overview.value?.filters.include_unassigned ??
    explicitIncludeUnassigned.value ??
    selectedDomainIds.value.length === 0,
);
const displayMode = computed<'counts' | 'percentages'>(() =>
  routeParams.value.get('display') === 'percentages' ? 'percentages' : 'counts',
);
const selectedTab = computed<'overview' | 'definitions'>(() =>
  routeParams.value.get('tab') === 'definitions' ? 'definitions' : 'overview',
);
// Report selection stays in the URL while the shared component owns tab interaction.
const reportTabs = [
  { id: 'maturity-overview-tab', label: 'Domain overview', panelId: 'maturity-overview-panel' },
  {
    id: 'maturity-definitions-tab',
    label: 'KPI definitions',
    panelId: 'maturity-definitions-panel',
  },
];
const activeKpi = computed(() => {
  const key = routeParams.value.get('drill');
  return KPI_PRESENTATION.find((presentation) => presentation.key === key)?.key;
});
const activePopulation = computed<'numerator' | 'denominator'>(() =>
  routeParams.value.get('population') === 'denominator' ? 'denominator' : 'numerator',
);
const activeDomainId = computed(() => {
  const value = Number(routeParams.value.get('drill_domain'));
  return Number.isSafeInteger(value) && value > 0 ? value : undefined;
});
const activeBucket = computed(() => {
  const value = routeParams.value.get('drill_bucket');
  return value === 'enterprise_shared' || value === 'unassigned' ? value : undefined;
});
const activeSourceSystemIds = computed(() => {
  const raw = routeParams.value.get('drill_source_system');
  if (!raw) return undefined;
  const ids = raw.split(',').map(Number);
  return ids.length <= 100 && ids.every((id) => Number.isSafeInteger(id) && id > 0)
    ? [...new Set(ids)]
    : undefined;
});
const activeSourceUnassigned = computed(() =>
  routeParams.value.get('drill_source_unassigned') === 'true' ? true : undefined,
);
const activePage = computed(() => {
  const value = Number(routeParams.value.get('page'));
  return Number.isSafeInteger(value) && value > 0 ? value : 1;
});
const scopeSignature = computed(() =>
  JSON.stringify([
    selectedDomainIds.value,
    domainScope.value,
    explicitIncludeShared.value,
    explicitIncludeUnassigned.value,
  ]),
);
const evaluationTime = computed(() => {
  const value = overview.value?.evaluation.evaluation_completed_at;
  if (!value) return '';
  return new Intl.DateTimeFormat(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZone: 'UTC',
    timeZoneName: 'short',
  }).format(new Date(value));
});
const scopeLabel = computed(() => {
  if (!overview.value) return selectedDomainIds.value.length ? 'Selected scope' : 'All domains';
  const filters = overview.value.filters;
  if (
    filters.requested_domain_ids.length === 0 &&
    filters.include_enterprise_shared &&
    filters.include_unassigned
  )
    return 'All domains';
  if (filters.requested_domain_ids.length === 0) return 'Data Domains only';
  const count = filters.requested_domain_ids.length;
  return `${numberFormat.format(count)} selected Data Domain${count === 1 ? '' : 's'}`;
});
const definitions = computed(() => overview.value?.definitions ?? []);
const summaryByKey = computed(
  () => new Map((overview.value?.summary ?? []).map((metric) => [metric.kpi_key, metric])),
);
const definitionsByKey = computed(
  () => new Map(definitions.value.map((definition) => [definition.key, definition])),
);
const cardPresentations = computed(() =>
  KPI_PRESENTATION.flatMap((item) => {
    const definition = definitionsByKey.value.get(item.key);
    const metric = summaryByKey.value.get(item.key);
    return definition ? [{ ...item, definition, metric }] : [];
  }),
);
const hasEmptyScope = computed(
  () =>
    overview.value !== null &&
    overview.value.summary.length === KPI_PRESENTATION.length &&
    overview.value.summary.every((metric) => metric.denominator === 0),
);
const drawerOverviewMetric = computed(() => {
  // Source-filtered pages have their own denominator, not the dashboard's domain totals.
  if (activeSourceSystemIds.value || activeSourceUnassigned.value) return undefined;
  if (!overview.value || !activeKpi.value) return undefined;
  if (activeDomainId.value !== undefined || activeBucket.value !== undefined) {
    const row = overview.value.rows.find((item) =>
      activeDomainId.value !== undefined
        ? item.attribution.kind === 'domain' && item.attribution.domain_id === activeDomainId.value
        : item.attribution.kind === activeBucket.value,
    );
    return row?.metrics.find((metric) => metric.kpi_key === activeKpi.value);
  }
  return summaryByKey.value.get(activeKpi.value);
});

function readBoolean(value: string | null): boolean | undefined {
  return value === 'true' ? true : value === 'false' ? false : undefined;
}

function metricForRow(row: { metrics: Metric[] }, key: Metric['kpi_key']): Metric | undefined {
  return row.metrics.find((metric) => metric.kpi_key === key);
}

function attributionLabel(attribution: Attribution): string {
  if (attribution.kind === 'enterprise_shared') return 'Enterprise / shared';
  if (attribution.kind === 'unassigned') return 'Unassigned';
  return attribution.domain_name ?? 'Data Domain';
}

function updateRoute(patch: Record<string, string | null>) {
  const params = new URLSearchParams(props.routeQuery);
  for (const [key, value] of Object.entries(patch)) {
    if (value === null) params.delete(key);
    else params.set(key, value);
  }
  emit('navigate', `data-management-maturity${params.size ? `?${params}` : ''}`);
}

function startOverviewRequestOptions() {
  return {
    domainIds: selectedDomainIds.value,
    domainScope: domainScope.value,
    ...(explicitIncludeShared.value === undefined
      ? {}
      : { includeEnterpriseShared: explicitIncludeShared.value }),
    ...(explicitIncludeUnassigned.value === undefined
      ? {}
      : { includeUnassigned: explicitIncludeUnassigned.value }),
  };
}

async function loadOverview(refresh = false) {
  overviewController?.abort();
  overviewController = new AbortController();
  const controller = overviewController;
  const requestId = ++overviewRequest;
  accessDenied.value = false;
  overviewError.value = '';
  coverageError.value = '';
  if (refresh && overview.value) overviewRefreshing.value = true;
  else {
    overview.value = null;
    coverageOverview.value = null;
    overviewLoading.value = true;
  }
  try {
    const [governanceResult, coverageResult] = await Promise.allSettled([
      getMaturityOverview(startOverviewRequestOptions(), controller.signal),
      getCoverageOverview(startOverviewRequestOptions(), controller.signal),
    ]);
    if (controller.signal.aborted || requestId !== overviewRequest) return;
    if (governanceResult.status === 'rejected') throw governanceResult.reason;
    overview.value = governanceResult.value;
    if (coverageResult.status === 'fulfilled') coverageOverview.value = coverageResult.value;
    else {
      coverageOverview.value = null;
      if (
        coverageResult.reason instanceof ApiError &&
        (coverageResult.reason.status === 401 || coverageResult.reason.status === 403)
      )
        throw coverageResult.reason;
      coverageError.value = 'Refresh to try again.';
    }
  } catch (caught) {
    if (controller.signal.aborted || requestId !== overviewRequest) return;
    overview.value = null;
    coverageOverview.value = null;
    if (caught instanceof ApiError && caught.status === 403) {
      accessDenied.value = true;
    } else if (caught instanceof ApiError && caught.status === 401) {
      overviewError.value = 'Your session has expired. The displayed metrics were cleared.';
      assistantCreated.value = false;
      assistantOpen.value = false;
    } else {
      overviewError.value =
        caught instanceof ApiError
          ? caught.message
          : 'The maturity overview could not be loaded. Please try again.';
    }
  } finally {
    if (requestId === overviewRequest) {
      overviewLoading.value = false;
      overviewRefreshing.value = false;
    }
  }
}

async function loadDomains() {
  const requestId = ++domainRequest;
  domainsLoading.value = true;
  domainsError.value = '';
  try {
    const result = await listDomains();
    if (requestId === domainRequest) domains.value = result;
  } catch (caught) {
    if (requestId !== domainRequest) return;
    if (caught instanceof ApiError && caught.status === 401) {
      domains.value = [];
      overview.value = null;
      overviewLoading.value = false;
      overviewError.value = 'Your session has expired. The displayed metrics were cleared.';
    } else if (caught instanceof ApiError && caught.status === 403) {
      domains.value = [];
      overview.value = null;
      overviewLoading.value = false;
      accessDenied.value = true;
    }
    domainsError.value =
      caught instanceof ApiError
        ? caught.message
        : 'Data Domains could not be loaded. Please try again.';
  } finally {
    if (requestId === domainRequest) domainsLoading.value = false;
  }
}

watch(scopeSignature, () => void loadOverview(), { immediate: true });
watch(
  () => props.routeQuery,
  () => {
    selectedDraftIds.value = [...selectedDomainIds.value];
    draftDomainScope.value = domainScope.value;
    draftIncludeShared.value = includeShared.value;
    draftIncludeUnassigned.value = includeUnassigned.value;
  },
  { immediate: true },
);
onMounted(() => void loadDomains());
onBeforeUnmount(() => {
  overviewRequest++;
  domainRequest++;
  overviewController?.abort();
});
function dismissFilters(event: PointerEvent) {
  if (filterPanel.value && !filterPanel.value.contains(event.target as Node)) {
    filtersOpen.value = false;
  }
}
function closeFilters() {
  filtersOpen.value = false;
  requestAnimationFrame(() => filterButton.value?.focus());
}
onMounted(() => {
  document.addEventListener('pointerdown', dismissFilters);
});
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', dismissFilters);
});

function openFilters() {
  selectedDraftIds.value = [...selectedDomainIds.value];
  draftDomainScope.value = domainScope.value;
  draftIncludeShared.value = includeShared.value;
  draftIncludeUnassigned.value = includeUnassigned.value;
  filtersOpen.value = !filtersOpen.value;
}
function resetBucketDefaultsForDomainSelection() {
  const allDomainsSelected = selectedDraftIds.value.length === 0;
  draftIncludeShared.value = allDomainsSelected;
  draftIncludeUnassigned.value = allDomainsSelected;
}
function applyFilters() {
  const uniqueIds = [...new Set(selectedDraftIds.value)].sort((a, b) => a - b);
  updateRoute({
    domains: uniqueIds.length ? uniqueIds.join(',') : null,
    scope: uniqueIds.length && draftDomainScope.value === 'descendants' ? 'descendants' : null,
    shared: String(draftIncludeShared.value),
    unassigned: String(draftIncludeUnassigned.value),
    drill: null,
    population: null,
    drill_domain: null,
    drill_bucket: null,
    drill_source_system: null,
    drill_source_unassigned: null,
    page: null,
  });
  filtersOpen.value = false;
  requestAnimationFrame(() => filterButton.value?.focus());
}
function changeDisplayMode(mode: 'counts' | 'percentages') {
  updateRoute({ display: mode === 'counts' ? null : mode });
}
function changeTab(tab: 'overview' | 'definitions') {
  updateRoute({ tab: tab === 'overview' ? null : tab });
}
function openDrilldown(key: DrilldownPage['definition']['key'], target?: Attribution) {
  drawerTrigger.value =
    document.activeElement instanceof HTMLElement ? document.activeElement : null;
  updateRoute({
    drill: key,
    population: 'numerator',
    drill_domain: target?.kind === 'domain' && target.domain_id ? String(target.domain_id) : null,
    drill_bucket:
      target?.kind === 'enterprise_shared' || target?.kind === 'unassigned' ? target.kind : null,
    drill_source_system: null,
    drill_source_unassigned: null,
    page: null,
  });
}
function closeDrilldown() {
  updateRoute({
    drill: null,
    population: null,
    drill_domain: null,
    drill_bucket: null,
    drill_source_system: null,
    drill_source_unassigned: null,
    page: null,
  });
  requestAnimationFrame(() => {
    if (drawerTrigger.value?.isConnected) drawerTrigger.value.focus();
  });
}
function changeDrawerState(state: { population?: 'numerator' | 'denominator'; page?: number }) {
  updateRoute({
    ...(state.population ? { population: state.population } : {}),
    ...(state.page !== undefined ? { page: state.page === 1 ? null : String(state.page) } : {}),
  });
}
function handleDrawerUnauthorized(status: 401 | 403) {
  assistantOpen.value = false;
  assistantCreated.value = false;
  overview.value = null;
  if (status === 403) accessDenied.value = true;
  else
    overviewError.value =
      'Your administrator session has expired. The displayed metrics were cleared.';
}
function navigateToEntity(route: string) {
  emit('navigate', route);
}
</script>

<template>
  <MarketplacePage
    class="maturity-page"
    aria-labelledby="maturity-title"
    hero-family="data-management-maturity"
    background="image"
    title-id="maturity-title"
    breadcrumb-route="data-management-maturity"
    ><template #header
      ><MarketplacePageHeader
        hero-family="data-management-maturity"
        embedded
        variant="banner"
        class="maturity-page__heading"
        title="Data management maturity"
        title-id="maturity-title"
        description="Business value, ownership and data quality coverage across your domains."
        :show-brand-statement="false"
        action-scope="page"
      >
        <template #metadata>
          <p v-if="scopeLabel !== 'All domains'" class="maturity-page__scope-note">
            Summary cards show {{ scopeLabel.toLocaleLowerCase() }}, not enterprise totals.
          </p>
        </template>
        <template #action>
          <div class="maturity-page__actions">
            <AskAIButton
              v-if="!accessDenied"
              ref="assistantTrigger"
              class="brand-accent"
              label="Ask AI about data management maturity"
              :disabled="!overview"
              @click="openAssistant"
            />
            <div class="maturity-filter">
              <button
                ref="filterButton"
                class="maturity-button maturity-filter__trigger"
                type="button"
                :aria-expanded="filtersOpen"
                aria-controls="maturity-filter-panel"
                @click="openFilters"
              >
                {{
                  selectedDomainIds.length === 1
                    ? '1 domain'
                    : selectedDomainIds.length
                      ? `${selectedDomainIds.length} domains`
                      : 'All domains'
                }}
                <MarketplaceIcon name="chevron" />
              </button>
              <div
                ref="filterPanel"
                v-if="filtersOpen"
                id="maturity-filter-panel"
                class="maturity-filter__panel"
                aria-label="Filter by Data Domain"
                @keydown.esc.prevent.stop="closeFilters"
              >
                <h2>Data Domains</h2>
                <div v-if="domainsLoading" role="status">Loading Data Domains…</div>
                <div v-else-if="domainsError" class="maturity-filter__error" role="alert">
                  {{ domainsError }}
                  <button type="button" class="maturity-text-button" @click="void loadDomains()">
                    Retry
                  </button>
                </div>
                <div v-else class="maturity-filter__domains">
                  <label v-for="domain in domains" :key="domain.id">
                    <input
                      v-model="selectedDraftIds"
                      type="checkbox"
                      :value="domain.id"
                      @change="resetBucketDefaultsForDomainSelection"
                    />
                    <span>{{ domain.name }}</span>
                  </label>
                  <p v-if="domains.length === 0">No Data Domains are available.</p>
                </div>
                <fieldset>
                  <legend>Domain scope</legend>
                  <label>
                    <input v-model="draftDomainScope" type="radio" value="direct" />
                    Selected domains only
                  </label>
                  <label>
                    <input v-model="draftDomainScope" type="radio" value="descendants" />
                    Include descendants as separate rows
                  </label>
                </fieldset>
                <fieldset>
                  <legend>Additional records</legend>
                  <label>
                    <input v-model="draftIncludeShared" type="checkbox" />
                    Enterprise / shared
                  </label>
                  <label>
                    <input v-model="draftIncludeUnassigned" type="checkbox" />
                    Unassigned
                  </label>
                </fieldset>
                <div class="maturity-filter__actions">
                  <button class="maturity-button" type="button" @click="openFilters">Cancel</button>
                  <button class="maturity-button" type="button" @click="applyFilters">Apply</button>
                </div>
              </div>
            </div>
            <button
              class="maturity-button maturity-page__refresh"
              type="button"
              :disabled="overviewLoading || overviewRefreshing || accessDenied"
              :aria-label="
                overviewRefreshing ? 'Refreshing maturity metrics' : 'Refresh maturity metrics'
              "
              @click="void loadOverview(true)"
            >
              <RefreshCw aria-hidden="true" />
            </button>
          </div>
        </template> </MarketplacePageHeader
    ></template>
    <div class="maturity-page__content">
      <header v-if="overview || overviewLoading" class="maturity-group-bar">
        <h2 class="maturity-group-heading">Governance foundations</h2>
        <p v-if="overview" class="maturity-page__evaluation">
          Current state <span aria-hidden="true">·</span> Evaluated {{ evaluationTime }}
          <span aria-hidden="true">·</span> Live data
          <span v-if="overviewRefreshing"> <span aria-hidden="true">·</span> Refreshing…</span>
        </p>
      </header>

      <template v-if="overviewLoading && !overview">
        <section
          class="maturity-cards maturity-cards--loading"
          aria-label="Loading Data Management Maturity metrics"
          aria-busy="true"
        >
          <div v-for="item in KPI_PRESENTATION" :key="item.key" class="maturity-skeleton-card">
            <span class="maturity-skeleton" />
            <span class="maturity-skeleton" />
            <span class="maturity-skeleton" />
          </div>
        </section>
        <h2 class="maturity-group-heading">Data Quality coverage</h2>
        <section
          class="maturity-coverage-loading"
          aria-label="Loading Data Quality coverage"
          aria-busy="true"
        >
          <div v-for="item in 3" :key="item" class="maturity-skeleton-card">
            <span class="maturity-skeleton" />
            <span class="maturity-skeleton" />
            <span class="maturity-skeleton" />
          </div>
        </section>
      </template>
      <div v-else-if="accessDenied" class="maturity-message" role="alert">
        <h2>Access denied</h2>
        <p>You do not have permission to view Data Management Maturity.</p>
      </div>
      <div v-else-if="overviewError" class="maturity-message" role="alert">
        <h2>Overview unavailable</h2>
        <p>{{ overviewError }}</p>
        <button class="maturity-button" type="button" @click="void loadOverview()">
          Retry overview
        </button>
      </div>
      <template v-else-if="overview">
        <section class="maturity-cards" aria-label="Data Management Maturity summary">
          <MaturityMetricCard
            v-for="item in cardPresentations"
            :key="item.key"
            :definition="item.definition"
            :metric="item.metric"
            :title="item.title"
            :icon="item.icon"
            @drilldown="openDrilldown(item.key)"
          />
        </section>

        <MaturityCoverageSection
          ref="coverageSection"
          :coverage="coverageOverview"
          :error="coverageError"
          :options="startOverviewRequestOptions()"
        />

        <p v-if="hasEmptyScope" class="maturity-empty-scope marketplace-empty-row" role="status">
          <span class="marketplace-empty-message"
            >No eligible records were found in this scope. Metrics are shown as not applicable where
            the denominator is zero.</span
          >
        </p>

        <MarketplacePageNavigation
          scope="section"
          mode="tabs"
          :items="reportTabs"
          :active-id="`maturity-${selectedTab}-tab`"
          aria-label="Maturity report sections"
          @select="
            (id) => changeTab(id === 'maturity-definitions-tab' ? 'definitions' : 'overview')
          "
        />

        <section
          v-if="selectedTab === 'overview'"
          id="maturity-overview-panel"
          class="maturity-panel"
          role="tabpanel"
          aria-labelledby="maturity-overview-tab"
        >
          <div class="maturity-panel__header">
            <div>
              <h2>Domain overview</h2>
              <p>Select a count to explore the underlying records.</p>
            </div>
            <div class="maturity-display-toggle" role="group" aria-label="Table display mode">
              <button
                type="button"
                :aria-pressed="displayMode === 'counts'"
                @click="changeDisplayMode('counts')"
              >
                Counts
              </button>
              <button
                type="button"
                :aria-pressed="displayMode === 'percentages'"
                @click="changeDisplayMode('percentages')"
              >
                Percentages
              </button>
            </div>
          </div>
          <div class="maturity-column-tabs" role="group" aria-label="Domain overview columns">
            <button
              type="button"
              :aria-pressed="columnGroup === 'governance'"
              @click="updateRoute({ columns: null })"
            >
              Governance
            </button>
            <button
              type="button"
              :aria-pressed="columnGroup === 'quality'"
              @click="updateRoute({ columns: 'quality' })"
            >
              Data Quality
            </button>
          </div>
          <div
            class="maturity-table-scroll"
            role="region"
            aria-label="Domain KPI measurements"
            tabindex="0"
          >
            <table class="maturity-table">
              <thead>
                <tr>
                  <th scope="col">Data Domain</th>
                  <th
                    v-for="item in columnGroup === 'governance' ? KPI_PRESENTATION : []"
                    :key="item.key"
                    scope="col"
                  >
                    {{ item.title }}
                  </th>
                  <th
                    v-for="(key, index) in columnGroup === 'quality' ? coverageKeys : []"
                    :key="key"
                    scope="col"
                  >
                    {{ coverageLabels[index] }}
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="row in overview.rows"
                  :key="`${row.attribution.kind}:${row.attribution.domain_id ?? ''}`"
                >
                  <th scope="row">
                    <span
                      class="maturity-domain-name"
                      :class="{
                        'maturity-domain-name--special': row.attribution.kind !== 'domain',
                      }"
                    >
                      <EntityIcon
                        v-if="row.attribution.kind === 'domain'"
                        entity-type="data_domain"
                        size="sm"
                      />
                      <MarketplaceIcon
                        v-else
                        :name="row.attribution.kind === 'enterprise_shared' ? 'network' : 'help'"
                      />
                      <span
                        :style="{
                          paddingInlineStart: row.attribution.parent_domain_id
                            ? 'var(--space-4)'
                            : undefined,
                        }"
                      >
                        {{ attributionLabel(row.attribution) }}
                      </span>
                    </span>
                  </th>
                  <td
                    v-for="item in columnGroup === 'governance' ? KPI_PRESENTATION : []"
                    :key="item.key"
                  >
                    <template
                      v-for="metric in [metricForRow(row, item.key)]"
                      :key="metric?.kpi_key ?? item.key"
                    >
                      <MaturityMetricCell
                        :metric="metric"
                        :kpi-key="item.key"
                        :label="item.title"
                        :scope="attributionLabel(row.attribution)"
                        :mode="displayMode"
                        @drilldown="openDrilldown(item.key, row.attribution)"
                      />
                    </template>
                  </td>
                  <td v-for="key in columnGroup === 'quality' ? coverageKeys : []" :key="key">
                    <template v-if="coverageOverview">
                      <template
                        v-for="coverageRow in coverageOverview.rows.filter(
                          (value) =>
                            value.attribution.kind === row.attribution.kind &&
                            value.attribution.domain_id === row.attribution.domain_id,
                        )"
                        :key="`${coverageRow.attribution.kind}:${coverageRow.attribution.domain_id}`"
                      >
                        <template
                          v-for="coverageMetric in [coverageMetricForRow(coverageRow, key)]"
                          :key="coverageMetric?.key ?? key"
                        >
                          <button
                            v-if="coverageMetric"
                            type="button"
                            class="maturity-coverage-cell"
                            :data-status="
                              resolveMaturityStatus({ ...coverageMetric, kpi_key: key }, key)
                            "
                            :disabled="!coverageMetric.numerator"
                            :aria-label="`${coverageLabels[coverageKeys.indexOf(key)]}: ${coverageMetric.numerator} of ${coverageMetric.denominator} in ${attributionLabel(row.attribution)}`"
                            @click="openCoverageDrill(key, row.attribution)"
                          >
                            {{ coverageDisplay(coverageMetric)
                            }}<small
                              v-if="displayMode === 'counts' && coverageMetric.percentage !== null"
                              >{{ coverageMetric.percentage }}%</small
                            >
                          </button>
                        </template>
                      </template>
                    </template>
                    <span v-else>Unavailable</span>
                  </td>
                </tr>
              </tbody>
              <tfoot>
                <tr>
                  <th scope="row">
                    {{ scopeLabel === 'All domains' ? 'All domains' : 'Selected scope' }}
                  </th>
                  <td
                    v-for="item in columnGroup === 'governance' ? KPI_PRESENTATION : []"
                    :key="item.key"
                  >
                    <template
                      v-for="metric in [summaryByKey.get(item.key)]"
                      :key="metric?.kpi_key ?? item.key"
                    >
                      <MaturityMetricCell
                        :metric="metric"
                        :kpi-key="item.key"
                        :label="item.title"
                        :scope="scopeLabel"
                        :mode="displayMode"
                        @drilldown="openDrilldown(item.key)"
                      />
                    </template>
                  </td>
                  <td v-for="key in columnGroup === 'quality' ? coverageKeys : []" :key="key">
                    <template v-if="coverageOverview">
                      <template
                        v-for="coverageMetric in [
                          coverageOverview.summary.find((value) => value.key === key),
                        ]"
                        :key="coverageMetric?.key ?? key"
                      >
                        <button
                          v-if="coverageMetric"
                          type="button"
                          class="maturity-coverage-cell"
                          :data-status="
                            resolveMaturityStatus({ ...coverageMetric, kpi_key: key }, key)
                          "
                          :disabled="!coverageMetric.numerator"
                          :aria-label="`${coverageLabels[coverageKeys.indexOf(key)]}: ${coverageMetric.numerator} of ${coverageMetric.denominator} in ${scopeLabel}`"
                          @click="openCoverageDrill(key)"
                        >
                          {{ coverageDisplay(coverageMetric)
                          }}<small
                            v-if="displayMode === 'counts' && coverageMetric.percentage !== null"
                            >{{ coverageMetric.percentage }}%</small
                          >
                        </button>
                      </template>
                    </template>
                    <span v-else>Unavailable</span>
                  </td>
                </tr>
              </tfoot>
            </table>
          </div>
        </section>

        <section
          v-else
          id="maturity-definitions-panel"
          class="maturity-definitions maturity-panel"
          role="tabpanel"
          aria-labelledby="maturity-definitions-tab"
        >
          <header class="maturity-panel__header">
            <div>
              <h2>KPI definitions</h2>
              <p>
                Versioned definitions describe current completeness and governance measurements.
              </p>
            </div>
          </header>
          <article
            v-for="definition in definitions"
            :key="definition.key"
            class="maturity-definition"
          >
            <div class="maturity-definition__heading">
              <EntityIcon
                :entity-type="
                  KPI_PRESENTATION.find((item) => item.key === definition.key)?.icon ?? 'data_asset'
                "
                size="md"
                variant="soft"
              />
              <div>
                <h3>{{ definition.label }}</h3>
                <p>{{ definition.description }}</p>
              </div>
              <span class="maturity-version">v{{ definition.definition_version }}</span>
            </div>
            <dl>
              <div>
                <dt>Initial attention thresholds</dt>
                <dd>
                  {{ maturityThresholdHelp(definition.key) }} These are presentation thresholds, not
                  an overall maturity score or a change to this definition.
                </dd>
              </div>
              <div>
                <dt>Eligible population</dt>
                <dd>{{ definition.denominator_explanation }}</dd>
              </div>
              <div>
                <dt>
                  {{ definition.classification === 'gap' ? 'Gap numerator' : 'Approved numerator' }}
                </dt>
                <dd>{{ definition.numerator_explanation }}</dd>
              </div>
              <div>
                <dt>Attribution</dt>
                <dd>{{ definition.domain_attribution }}</dd>
              </div>
              <div>
                <dt>Direction</dt>
                <dd>
                  {{
                    definition.desired_direction === 'lower_is_better'
                      ? 'Lower is better'
                      : 'Higher is better'
                  }}
                </dd>
              </div>
            </dl>
            <ul v-if="definition.caveats.length">
              <li v-for="caveat in definition.caveats" :key="caveat">{{ caveat }}</li>
            </ul>
          </article>
          <template v-if="coverageOverview">
            <h2>Configured Data Quality coverage definitions</h2>
            <article
              v-for="definition in coverageOverview.definitions"
              :key="definition.key"
              class="maturity-definition"
            >
              <div class="maturity-definition__heading">
                <EntityIcon
                  :entity-type="
                    definition.key === 'approved_cdes_with_data_quality_coverage_gaps'
                      ? 'critical_data_element'
                      : definition.key === 'data_products_with_data_quality_coverage_gaps'
                        ? 'data_product'
                        : definition.key === 'source_systems_with_data_quality_coverage_gaps'
                          ? 'source_system'
                          : 'data_asset'
                  "
                  size="md"
                  variant="soft"
                />
                <div>
                  <h3>{{ definition.label }}</h3>
                  <p>{{ definition.association_basis }}</p>
                </div>
                <span class="maturity-version">v{{ definition.version }}</span>
              </div>
              <dl>
                <div>
                  <dt>Eligible mapped population</dt>
                  <dd>{{ definition.denominator_explanation }}</dd>
                </div>
                <div>
                  <dt>Coverage rule</dt>
                  <dd>{{ definition.caveat }}</dd>
                </div>
                <div>
                  <dt>Initial attention thresholds</dt>
                  <dd>{{ maturityThresholdHelp(definition.key) }}</dd>
                </div>
              </dl>
            </article>
          </template>
        </section>

        <aside class="maturity-about" aria-labelledby="maturity-about-title">
          <h2 id="maturity-about-title"><MarketplaceIcon name="help" />About these indicators</h2>
          <div class="maturity-status-legend" aria-label="Indicator status legend">
            <MaturityStatusIndicator
              v-for="status in ['good', 'watch', 'attention', 'not-applicable'] as const"
              :key="status"
              :status="status"
            />
            <span
              >Status is based on the percentage of eligible records, including in Counts
              view.</span
            >
          </div>
          <div class="maturity-about__items">
            <p>
              <strong>Gaps: lower is better</strong>
              These indicators show where additional work is needed to improve completeness.
            </p>
            <p>
              <strong>Approved CDEs: higher is better</strong>
              CDE means Critical Data Element; approval is distinct from Business Term publication.
            </p>
            <p>
              <strong>Ownership includes valid inherited assignments</strong>
              Conflicting inherited owners count as lacking an effective owner.
            </p>
          </div>
          <p class="maturity-about__footnote">
            Contracted use cases reflect current approved contracts, not runtime usage.
            Enterprise/shared and unassigned records may contribute to totals.
          </p>
          <button class="maturity-about__link" type="button" @click="changeTab('definitions')">
            View KPI definitions <MarketplaceIcon name="arrow" />
          </button>
        </aside>
      </template>

      <MaturityRecordsDrawer
        v-if="overview && activeKpi && definitionsByKey.has(activeKpi)"
        :kpi-key="activeKpi"
        :population="activePopulation"
        :domain-ids="overview.filters.requested_domain_ids"
        :domain-scope="overview.filters.domain_scope"
        :include-enterprise-shared="overview.filters.include_enterprise_shared"
        :include-unassigned="overview.filters.include_unassigned"
        :domain-id="activeDomainId"
        :bucket="activeBucket"
        :source-system-ids="activeSourceSystemIds"
        :source-unassigned="activeSourceUnassigned"
        :page="activePage"
        :overview-metric="drawerOverviewMetric"
        @close="closeDrilldown"
        @navigate="navigateToEntity"
        @refresh="void loadOverview(true)"
        @state-change="changeDrawerState"
        @unauthorized="handleDrawerUnauthorized"
      />
      <AssistantPanel
        v-if="assistantCreated && !accessDenied"
        v-show="assistantOpen"
        layout="wide"
        labelled-by="agent-title"
        @close="closeAssistant"
      >
        <AgentPage
          compact
          compact-scope="maturity"
          :current-user-id="props.currentUserId ?? 0"
          :page-context="{ origin: 'maturity', scope: assistantScope }"
          :page-scope-label="assistantScopeLabel"
          @close="closeAssistant"
          @navigate="emit('navigate', $event)"
        />
      </AssistantPanel></div
  ></MarketplacePage>
</template>

<style scoped>
.maturity-page {
  padding-bottom: var(--space-6);
  color: var(--fg-primary);
}
.maturity-page__content {
  display: grid;
  min-width: 0;
  gap: var(--space-3);
  padding-top: var(--layout-section-gap);
}
.maturity-page__heading .maturity-page__scope-note {
  margin: var(--space-1) 0 0;
  color: var(--workspace-slate);
  font-size: var(--font-size-small);
}
.maturity-page__heading:has(.maturity-filter__panel) {
  /* Keep the domain selector above the dashboard's positioned status indicators. */
  z-index: 20;
}
.maturity-page__actions {
  display: flex;
  flex: 0 0 auto;
  gap: var(--space-2);
}
.maturity-button {
  display: inline-flex;
  min-width: 44px;
  min-height: 44px;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--workspace-control-border, var(--border-default));
  border-radius: var(--radius-md);
  background: var(--standard-action-background);
  color: var(--standard-action-text);
  font: inherit;
  font-size: var(--font-size-control);
}
.maturity-button:hover:not(:disabled) {
  background: var(--standard-action-hover-background);
}
.maturity-button:focus-visible,
.maturity-text-button:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.maturity-button:disabled {
  /* Disabled actions retain readable labels while interaction is blocked. */
  opacity: 1;
  cursor: not-allowed;
}
.maturity-filter {
  position: relative;
}
.maturity-filter__trigger :deep(.icon) {
  width: 16px;
  height: 16px;
}
.maturity-filter__panel {
  position: absolute;
  z-index: 20;
  top: calc(100% + var(--space-2));
  right: 0;
  display: grid;
  width: min(22rem, calc(100vw - var(--space-6)));
  max-height: min(75vh, 38rem);
  gap: var(--space-3);
  padding: var(--space-4);
  overflow: auto;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);
}
.maturity-filter__panel h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
.maturity-filter__domains {
  display: grid;
  max-height: 12rem;
  gap: var(--space-1);
  overflow: auto;
}
.maturity-filter__panel label {
  display: flex;
  min-height: 36px;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--font-size-small);
}
.maturity-filter__panel input {
  accent-color: var(--link-color);
}
.maturity-filter__panel fieldset {
  display: grid;
  gap: var(--space-1);
  margin: 0;
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-subtle);
  border-radius: var(--radius-md);
}
.maturity-filter__panel legend {
  padding-inline: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.maturity-filter__actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-2);
}
.maturity-filter__error {
  color: var(--status-danger);
}
.maturity-text-button {
  padding: 0;
  background: transparent;
  color: var(--link-color);
  text-decoration: underline;
}
/* The group title and evaluation context share one row, wrapping naturally on narrow screens. */
.maturity-group-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-2) var(--space-4);
  margin-bottom: var(--space-2);
}
.maturity-group-bar .maturity-group-heading {
  margin: 0;
}
.maturity-page__evaluation {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-2);
  margin: 0;
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
  font-variant-numeric: tabular-nums;
}
.maturity-cards {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: var(--space-2);
}
.maturity-group-heading {
  margin: 0 0 var(--space-2);
  font-size: var(--font-size-section-heading);
}
.maturity-coverage-loading {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-3);
}
@media (max-width: 56rem) {
  .maturity-coverage-loading {
    grid-template-columns: 1fr;
  }
}
.maturity-column-tabs {
  display: flex;
  gap: var(--space-3);
  border-bottom: var(--border-width) solid var(--border-default);
}
.maturity-column-tabs button {
  /* Tab labels remain readable before selection in either theme. */
  padding: var(--space-2);
  border: 0;
  border-bottom: calc(2 * var(--border-width)) solid transparent;
  background: transparent;
  color: var(--fg-secondary);
  font: inherit;
  cursor: pointer;
}
.maturity-column-tabs button[aria-pressed='true'] {
  border-bottom-color: var(--fg-primary);
  color: var(--fg-primary);
  font-weight: 700;
}
.maturity-column-tabs button:focus-visible,
.maturity-coverage-cell:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.maturity-coverage-cell {
  display: inline-flex;
  align-items: baseline;
  gap: var(--space-2);
  padding: var(--space-1) var(--space-2);
  border: 0;
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  color: var(--fg-primary);
  font: inherit;
  cursor: pointer;
}
.maturity-coverage-cell[data-status='attention'] {
  color: var(--status-danger);
  background: var(--status-danger-bg);
}
.maturity-coverage-cell[data-status='watch'] {
  color: var(--status-warning);
  background: var(--status-warning-bg);
}
.maturity-coverage-cell[data-status='good'] {
  color: var(--status-success);
  background: var(--status-success-bg);
}
.maturity-coverage-cell:disabled {
  cursor: default;
}
.maturity-coverage-cell small {
  font-size: var(--font-size-caption);
}
.maturity-skeleton-card {
  display: grid;
  min-height: 7.25rem;
  align-content: start;
  gap: var(--space-3);
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.maturity-skeleton {
  display: block;
  height: 0.75rem;
  border-radius: var(--radius-pill);
  background: var(--border-subtle);
  animation: maturity-pulse 1.4s ease-in-out infinite alternate;
}
.maturity-skeleton:nth-child(2) {
  width: 40%;
  height: 1.5rem;
}
.maturity-skeleton:nth-child(3) {
  width: 72%;
}
.maturity-message,
.maturity-empty-scope {
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.maturity-message {
  display: grid;
  gap: var(--space-2);
  padding: var(--space-4);
}
.maturity-message h2,
.maturity-message p,
.maturity-empty-scope {
  margin: 0;
}
.maturity-display-toggle button:focus-visible,
.maturity-about__link:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.maturity-panel,
.maturity-about {
  overflow: hidden;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.maturity-panel__header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
  padding: var(--space-3) var(--space-4);
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.maturity-panel__header h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
.maturity-panel__header p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.maturity-display-toggle {
  display: inline-flex;
  padding: 3px;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.maturity-display-toggle button {
  min-height: 36px;
  padding: var(--space-1) var(--space-3);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-secondary);
  font: inherit;
  font-size: var(--font-size-small);
}
.maturity-display-toggle button[aria-pressed='true'] {
  background: var(--bg-subtle);
  color: var(--fg-heading);
  font-weight: 600;
}
.maturity-table-scroll {
  max-width: 100%;
  overflow-x: auto;
  overscroll-behavior-inline: contain;
}
.maturity-table-scroll:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: calc(-1 * var(--focus-width));
}
.maturity-table {
  width: 100%;
  min-width: 68rem;
  border-collapse: collapse;
  table-layout: fixed;
}
.maturity-table th,
.maturity-table td {
  padding: var(--space-2) var(--space-3);
  border-bottom: var(--border-width) solid var(--border-subtle);
  text-align: left;
  vertical-align: middle;
}
.maturity-table thead th {
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-weight: 600;
  line-height: 1.3;
}
.maturity-table th:first-child {
  position: sticky;
  left: 0;
  z-index: 1;
  width: 13rem;
  background: var(--bg-surface);
}
.maturity-table thead th:first-child {
  z-index: 2;
  background: var(--bg-subtle);
}
.maturity-table td {
  font-variant-numeric: tabular-nums;
}
.maturity-table tbody tr:last-child th,
.maturity-table tbody tr:last-child td {
  border-bottom-color: var(--border-default);
}
.maturity-domain-name {
  display: inline-flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-2);
  color: var(--fg-primary);
  font-size: var(--font-size-small);
}
.maturity-domain-name--special {
  color: var(--fg-secondary);
}
.maturity-domain-name :deep(.icon) {
  width: 16px;
  height: 16px;
}
.maturity-status-legend {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.maturity-table tfoot th,
.maturity-table tfoot td {
  border-top: 2px solid var(--border-default);
  border-bottom: 0;
  background: var(--bg-subtle);
  color: var(--fg-heading);
  font-weight: 700;
}
.maturity-table tfoot th:first-child {
  background: var(--bg-subtle);
}
.maturity-definitions {
  padding-bottom: var(--space-2);
}
.maturity-definition {
  display: grid;
  gap: var(--space-3);
  padding: var(--space-4);
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.maturity-definition:last-child {
  border-bottom: 0;
}
.maturity-definition__heading {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: start;
  gap: var(--space-3);
}
.maturity-definition__heading h3 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
.maturity-definition__heading p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
}
.maturity-version {
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.maturity-definition dl {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3) var(--space-5);
  margin: 0;
}
.maturity-definition dl > div {
  min-width: 0;
}
.maturity-definition dt {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-weight: 600;
}
.maturity-definition dd {
  margin: var(--space-1) 0 0;
  line-height: 1.45;
}
.maturity-definition ul {
  margin: 0;
  padding-inline-start: var(--space-5);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.maturity-about {
  display: grid;
  gap: var(--space-3);
  padding: var(--space-4);
}
.maturity-about h2 {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-small);
}
.maturity-about h2 :deep(.icon) {
  width: 18px;
  height: 18px;
  color: var(--link-color);
}
.maturity-about__items {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
}
.maturity-about__items p {
  display: grid;
  gap: var(--space-1);
  margin: 0;
  padding-inline: var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: 1.4;
}
.maturity-about__items p + p {
  border-left: var(--border-width) solid var(--border-default);
}
.maturity-about__items strong {
  color: var(--fg-heading);
}
.maturity-about__footnote {
  margin: 0;
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.maturity-about__link {
  display: inline-flex;
  min-height: 40px;
  justify-self: end;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-1) 0;
  background: transparent;
  color: var(--link-color);
  font: inherit;
  font-size: var(--font-size-small);
  font-weight: 600;
}
.maturity-about__link :deep(.icon) {
  width: 16px;
  height: 16px;
}
@keyframes maturity-pulse {
  to {
    opacity: 0.45;
  }
}
@media (max-width: 1100px) {
  .maturity-cards {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
@media (max-width: 760px) {
  .maturity-page__actions {
    position: relative;
    align-self: stretch;
  }
  .maturity-filter {
    position: static;
    flex: 1;
  }
  .maturity-filter__panel {
    width: 100%;
  }
  .maturity-filter__trigger {
    width: 100%;
    justify-content: space-between;
  }
  .maturity-page__evaluation {
    justify-content: flex-start;
    flex-wrap: wrap;
    margin: 0;
  }
  .maturity-cards {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .maturity-panel__header {
    align-items: flex-start;
    flex-direction: column;
  }
  .maturity-about__items {
    grid-template-columns: 1fr;
    gap: var(--space-3);
  }
  .maturity-about__items p {
    padding-inline: 0;
  }
  .maturity-about__items p + p {
    padding-top: var(--space-3);
    border-top: var(--border-width) solid var(--border-default);
    border-left: 0;
  }
}
@media (max-width: 440px) {
  .maturity-cards {
    grid-template-columns: 1fr;
  }
  .maturity-definition dl {
    grid-template-columns: 1fr;
  }
}
@media (prefers-reduced-motion: reduce) {
  .maturity-skeleton {
    animation: none;
  }
}
</style>

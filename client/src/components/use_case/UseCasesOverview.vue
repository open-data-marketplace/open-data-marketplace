<script setup lang="ts">
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import MarketplacePage from '../shared/MarketplacePage.vue';
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import {
  Box,
  CircleDot,
  Layers,
  ChartNoAxesColumnIncreasing,
  CircleAlert,
  TriangleAlert,
  ClipboardList,
  LayoutGrid,
  List,
  Flag,
  ShieldCheck,
  Coins,
  Funnel,
  ChevronDown,
  SearchX,
  RotateCcw,
  X,
} from '@lucide/vue';
import { usePersistentViewState } from '../../composables/usePersistentViewState';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import AppSelect from '../shared/AppSelect.vue';
import MarketplaceFilterBar, { type MarketplaceFilter } from '../shared/MarketplaceFilterBar.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplacePrimaryAction from '../shared/MarketplacePrimaryAction.vue';
import AgentPage from '../agent/AgentPage.vue';
import AskAIButton from '../agent/AskAIButton.vue';
import type { User } from '../../services/auth';
import { getEffectiveCapabilities } from '../../services/authorization';
import { listDomains, type Domain } from '../../services/domains';
import {
  getUseCaseOverview,
  getStrategicDrivers,
  useCaseStatusLabels,
  useCaseTypeLabels,
  type UseCaseOverviewPage,
  type UseCaseOverviewSort,
} from '../../services/useCases';
import type { StrategicDriverResponse } from '../../services/generated/strategic_driver_response';
import UseCaseOverviewCard from './UseCaseOverviewCard.vue';
import UseCaseExposure from './UseCaseExposure.vue';
import { importanceLevels } from './strategyPresentation';
import { exposureLabels, businessValueText, businessValueContext } from './overviewPresentation';
import { formatBenefitEstimate } from './businessValuePresentation';

// One URL-backed selection governs both presentations, the server page and the full-scope KPIs.
const props = defineProps<{ currentUser?: User }>();
const emit = defineEmits<{ navigate: [route: string] }>();
const result = ref<UseCaseOverviewPage | null>(null);
const useCases = computed(() => result.value?.items ?? []);
const total = computed(() => result.value?.total ?? 0);
const searchQuery = ref('');
const sortBy = ref<UseCaseOverviewSort>('name-asc');
const view = ref('cards');
const pageSize = computed(() => (view.value === 'list' ? 50 : 6));
const currentPage = ref(1);
const selectedDomains = ref<string[]>([]);
const selectedStatuses = ref<string[]>([]);
const selectedTypes = ref<string[]>([]);
const selectedImportances = ref<string[]>([]);
const selectedDrivers = ref<string[]>([]);
const selectedQuality = ref<string[]>([]);
const selectedValues = ref<string[]>([]);
const domains = ref<Domain[]>([]);
const drivers = ref<StrategicDriverResponse[]>([]);
const metadataLoaded = ref(false);
const metadataError = ref('');
const canCreate = ref(false);
const authorizationError = ref('');
const loading = ref(true);
const error = ref('');
const hasFilters = computed(
  () =>
    !!searchQuery.value ||
    [
      selectedDomains,
      selectedStatuses,
      selectedTypes,
      selectedImportances,
      selectedDrivers,
      selectedQuality,
      selectedValues,
    ].some((field) => field.value.length),
);
const importanceOptions = [
  ...Object.entries(importanceLevels).map(([value, item]) => ({ value, label: item.label })),
  { value: 'unclassified', label: 'Not yet assessed' },
];
const filters = computed<MarketplaceFilter[]>(() => [
  {
    key: 'domain',
    mode: 'tree',
    label: 'Domain',
    icon: Box,
    values: selectedDomains.value,
    options: domains.value
      .map((domain) => ({
        value: String(domain.id),
        label: domain.name,
        parentValue: domain.parent_domain_id == null ? null : String(domain.parent_domain_id),
      }))
      .sort((a, b) => a.label.localeCompare(b.label)),
    searchPlaceholder: 'Search domains...',
  },
  {
    key: 'status',
    label: 'Status',
    icon: CircleDot,
    values: selectedStatuses.value,
    options: Object.entries(useCaseStatusLabels).map(([value, label]) => ({ value, label })),
  },
  {
    key: 'importance',
    label: 'Strategic importance',
    icon: ChartNoAxesColumnIncreasing,
    values: selectedImportances.value,
    options: importanceOptions,
  },
]);
const moreFilters = computed<MarketplaceFilter[]>(() => [
  {
    key: 'driver',
    label: 'Strategic drivers',
    icon: Flag,
    values: selectedDrivers.value,
    options: drivers.value.map((driver) => ({ value: driver.code, label: driver.name })),
  },
  {
    key: 'type',
    label: 'Type',
    icon: Layers,
    values: selectedTypes.value,
    options: Object.entries(useCaseTypeLabels).map(([value, label]) => ({ value, label })),
  },
  {
    key: 'quality',
    label: 'Data Quality exposure',
    icon: ShieldCheck,
    values: selectedQuality.value,
    options: Object.entries(exposureLabels).map(([value, label]) => ({ value, label })),
  },
  {
    key: 'value',
    label: 'Business-value availability',
    icon: Coins,
    values: selectedValues.value,
    options: [
      { value: 'quantitative', label: 'Quantitative' },
      { value: 'qualitative', label: 'Qualitative only' },
      { value: 'unregistered', label: 'Not registered' },
    ],
  },
]);
// Additional filter chips remain visible when the More filters menu is closed.
const activeMoreFilters = computed(() =>
  moreFilters.value.flatMap((filter) =>
    filter.values.map((value) => ({
      key: filter.key,
      value,
      label: `${filter.label}: ${filter.options.find((option) => option.value === value)?.label ?? value}`,
      remaining: filter.values.filter((item) => item !== value),
    })),
  ),
);
const sortOptions = [
  { value: 'name-asc' as const, label: 'Name (A-Z)' },
  { value: 'name-desc' as const, label: 'Name (Z-A)' },
  { value: 'recent' as const, label: 'Recently updated' },
  { value: 'importance' as const, label: 'Strategic importance' },
  { value: 'annual-value' as const, label: 'Annual value (EUR)' },
  { value: 'quality' as const, label: 'Data Quality exposure' },
];
const annualText = computed(() => {
  // Present the backend total only; exact-currency eligibility and completeness remain server decisions.
  const annual = result.value?.summary.expected_annual_value;
  if (!annual || annual.amount === null) return 'Unavailable';
  return formatBenefitEstimate(
    {
      value_type: 'QUANTITATIVE',
      estimated_value: annual.amount,
      unit: annual.currency,
      frequency: 'RECURRING',
      recurrence_period: 'YEARLY',
    },
    false,
  );
});
const assistantOpen = ref(false);
const askAIButton = ref<InstanceType<typeof AskAIButton> | null>(null);
let requestId = 0;
let controller: AbortController | undefined;
let searchTimer: ReturnType<typeof setTimeout> | undefined;
function closeAssistant() {
  // Returning focus retains the existing assistant interaction alongside the redesigned catalogue.
  assistantOpen.value = false;
  window.removeEventListener('keydown', handleAssistantKeydown);
  void nextTick(() => askAIButton.value?.focus());
}
function handleAssistantKeydown(event: KeyboardEvent) {
  // Escape closes the contextual assistant without changing portfolio state.
  if (event.key === 'Escape') {
    event.preventDefault();
    event.stopPropagation();
    closeAssistant();
  }
}
function openAssistant() {
  // Keep existing Ask AI authorization and compact scope.
  assistantOpen.value = true;
  window.addEventListener('keydown', handleAssistantKeydown);
}
async function loadMetadata() {
  // A reference-data failure remains retryable and must not replace successful portfolio facts with zeros.
  metadataError.value = '';
  try {
    const values = await Promise.all([listDomains(), getStrategicDrivers()]);
    domains.value = values[0];
    drivers.value = values[1];
    metadataLoaded.value = true;
  } catch {
    metadataError.value = 'Filter options could not be loaded.';
  }
}
async function loadUseCases() {
  // Cancel old work as well as guarding the commit, including rapid search/sort/filter changes.
  const current = ++requestId;
  controller?.abort();
  controller = new AbortController();
  if (searchTimer) clearTimeout(searchTimer);
  loading.value = true;
  error.value = '';
  try {
    const loaded = await getUseCaseOverview(
      {
        search: searchQuery.value.trim(),
        sort: sortBy.value,
        offset: (currentPage.value - 1) * pageSize.value,
        limit: pageSize.value,
        domainIds: selectedDomains.value,
        statuses: selectedStatuses.value,
        types: selectedTypes.value,
        strategicImportances: selectedImportances.value,
        strategicDrivers: selectedDrivers.value,
        qualityStatuses: selectedQuality.value,
        businessValues: selectedValues.value,
      },
      controller.signal,
    );
    if (current !== requestId) return;
    if (currentPage.value > 1 && (currentPage.value - 1) * pageSize.value >= loaded.total) {
      currentPage.value = Math.max(1, Math.ceil(loaded.total / pageSize.value));
      void loadUseCases();
      return;
    }
    result.value = loaded;
  } catch (caught) {
    if (current === requestId)
      error.value = caught instanceof Error ? caught.message : 'Unable to load use cases.';
  } finally {
    if (current === requestId) loading.value = false;
  }
}
function updateSearch(value: string) {
  // Debounce typing while immediately invalidating any previous response.
  searchQuery.value = value;
  currentPage.value = 1;
  requestId++;
  controller?.abort();
  loading.value = true;
  if (searchTimer) clearTimeout(searchTimer);
  searchTimer = setTimeout(() => void loadUseCases(), 250);
}
function updateSort(value: UseCaseOverviewSort) {
  // Sorting applies to the complete filtered population on the backend.
  sortBy.value = value;
  currentPage.value = 1;
  void loadUseCases();
}
function updateFilter(key: string, values: string[]) {
  // Each filter narrows the same API scope; changing dimensions returns to the first page.
  const fields = {
    domain: selectedDomains,
    status: selectedStatuses,
    type: selectedTypes,
    importance: selectedImportances,
    driver: selectedDrivers,
    quality: selectedQuality,
    value: selectedValues,
  };
  if (Object.prototype.hasOwnProperty.call(fields, key)) {
    fields[key as keyof typeof fields].value = values;
  }
  currentPage.value = 1;
  void loadUseCases();
}
function clearFilters() {
  // Clear search and all filter dimensions while preserving the chosen presentation and sort.
  searchQuery.value = '';
  for (const field of [
    selectedDomains,
    selectedStatuses,
    selectedTypes,
    selectedImportances,
    selectedDrivers,
    selectedQuality,
    selectedValues,
  ])
    field.value = [];
  currentPage.value = 1;
  void loadUseCases();
}
function changePage(page: number) {
  currentPage.value = page;
  void loadUseCases();
}
function changeView(value: 'cards' | 'list') {
  // Different page sizes require a fresh first page while retaining the portfolio selection.
  if (view.value === value) return;
  view.value = value;
  currentPage.value = 1;
  void loadUseCases();
}
usePersistentViewState(
  'use-cases',
  {
    q: searchQuery,
    domain: selectedDomains,
    status: selectedStatuses,
    type: selectedTypes,
    importance: selectedImportances,
    driver: selectedDrivers,
    quality: selectedQuality,
    value: selectedValues,
    sort: sortBy,
    page: currentPage,
    view,
  },
  {
    domain: { pattern: /^[1-9]\d*$/ },
    status: { values: Object.keys(useCaseStatusLabels) },
    type: { values: Object.keys(useCaseTypeLabels) },
    importance: { values: importanceOptions.map((option) => option.value) },
    quality: { values: Object.keys(exposureLabels) },
    value: { values: ['quantitative', 'qualitative', 'unregistered'] },
    sort: { values: sortOptions.map((option) => option.value) },
    page: { minimum: 1 },
    view: { values: ['cards', 'list'] },
  },
);
onMounted(() => {
  // Load option catalogues and permissions once; refreshes fetch only portfolio data.
  void loadUseCases();
  void loadMetadata();
  void getEffectiveCapabilities('use_case')
    .then((value) => {
      canCreate.value = value.create === true;
    })
    .catch(() => {
      authorizationError.value = 'Governance permissions could not be verified.';
    });
});
onBeforeUnmount(() => {
  // Detached screens cannot update state or leave search requests/listeners running.
  requestId++;
  controller?.abort();
  if (searchTimer) clearTimeout(searchTimer);
  window.removeEventListener('keydown', handleAssistantKeydown);
});
</script>

<template>
  <MarketplacePage
    class="use-cases-page"
    hero-family="use-case"
    background="image"
    title-id="use-cases-title"
    hero-class="use-cases-hero"
    breadcrumb-route="use-cases"
    ><template #header
      ><MarketplacePageHeader
        hero-family="use-case"
        embedded
        action-scope="page"
        variant="banner"
        title="Real value with data"
        title-id="use-cases-title"
        description="Connect strategic priorities to measurable business outcomes."
        brand-message="From data to business impact."
        :show-brand-statement="true"
      >
        <template v-if="props.currentUser || canCreate" #action>
          <AskAIButton
            v-if="props.currentUser"
            ref="askAIButton"
            class="brand-accent"
            label="Ask AI for use case inspiration"
            @click="openAssistant"
          />
          <MarketplacePrimaryAction
            v-if="canCreate"
            label="Create new use case"
            @click="emit('navigate', 'use-cases/create')"
          />
        </template>
      </MarketplacePageHeader>
      <section class="portfolio-kpis" aria-label="Use Case portfolio summary" :aria-busy="loading">
        <div class="portfolio-kpi">
          <span class="portfolio-kpi__icon"><ClipboardList aria-hidden="true" /></span>
          <div>
            <strong v-if="result && !error">{{ result.summary.total_use_cases }}</strong
            ><span v-else-if="loading" class="portfolio-number-skeleton" /><strong v-else
              >Unavailable</strong
            ><span>Use Cases</span>
          </div>
        </div>
        <div class="portfolio-kpi portfolio-kpi--critical">
          <span class="portfolio-kpi__icon"><CircleAlert aria-hidden="true" /></span>
          <div>
            <strong v-if="result && !error">{{ result.summary.critical_use_cases }}</strong
            ><span v-else-if="loading" class="portfolio-number-skeleton" /><strong v-else
              >Unavailable</strong
            ><span>Critical</span>
          </div>
        </div>
        <div class="portfolio-kpi portfolio-kpi--value">
          <span class="portfolio-kpi__icon"
            ><ChartNoAxesColumnIncreasing aria-hidden="true"
          /></span>
          <div>
            <strong
              v-if="result && !error"
              :title="
                result.summary.expected_annual_value.reason ??
                'Sum of eligible yearly financial estimates'
              "
              >{{ annualText }}</strong
            ><span v-else-if="loading" class="portfolio-number-skeleton" /><strong v-else
              >Unavailable</strong
            ><span
              >Expected annual value<small
                v-if="result && !error && !result.summary.expected_annual_value.complete"
                :title="result.summary.expected_annual_value.reason ?? undefined"
              >
                ·
                {{
                  result.summary.expected_annual_value.amount !== null ? 'Partial' : 'Unavailable'
                }}</small
              ></span
            >
          </div>
        </div>
        <div class="portfolio-kpi portfolio-kpi--risk">
          <span class="portfolio-kpi__icon"><TriangleAlert aria-hidden="true" /></span>
          <div>
            <strong v-if="result && !error">{{ result.summary.critical_with_dq_risks }}</strong
            ><span v-else-if="loading" class="portfolio-number-skeleton" /><strong v-else
              >Unavailable</strong
            ><span>Critical with DQ risks</span>
          </div>
        </div>
      </section></template
    >
    <div class="portfolio-content">
      <p v-if="authorizationError" role="alert">{{ authorizationError }}</p>
      <p v-if="metadataError" role="alert">
        {{ metadataError }}
        <button type="button" class="text-link" @click="loadMetadata">Retry filter options</button>
      </p>
      <MarketplaceFilterBar
        id="use-cases"
        :model-value="searchQuery"
        label="Search and filter use cases"
        search-label="Search use cases"
        placeholder="Search use cases, domains, owners or keywords..."
        :filters="filters"
        :additional-filters="moreFilters"
        :disabled="!metadataLoaded"
        @update:model-value="updateSearch"
        @update:filter="updateFilter"
        @clear="clearFilters"
      >
        <template #additional-trigger
          ><Funnel aria-hidden="true" /><span>More filters</span><ChevronDown aria-hidden="true"
        /></template>
      </MarketplaceFilterBar>
      <div
        v-if="activeMoreFilters.length"
        class="portfolio-active-filters"
        role="group"
        aria-label="Active additional filters"
      >
        <button
          v-for="choice in activeMoreFilters"
          :key="`${choice.key}-${choice.value}`"
          type="button"
          class="button button-secondary"
          :aria-label="`Remove ${choice.label}`"
          @click="updateFilter(choice.key, choice.remaining)"
        >
          {{ choice.label }}<X aria-hidden="true" />
        </button>
      </div>
      <section aria-labelledby="use-case-results-title" :aria-busy="loading">
        <header class="portfolio-toolbar">
          <h2 id="use-case-results-title" aria-live="polite">
            {{ total }} {{ total === 1 ? 'use case' : 'use cases' }}
          </h2>
          <div class="portfolio-toolbar__controls">
            <div class="portfolio-view" role="group" aria-label="Use Case presentation">
              <button type="button" :aria-pressed="view === 'cards'" @click="changeView('cards')">
                <LayoutGrid aria-hidden="true" />Cards</button
              ><button type="button" :aria-pressed="view === 'list'" @click="changeView('list')">
                <List aria-hidden="true" />List
              </button>
            </div>
            <div class="portfolio-sort">
              <span>Sort by</span
              ><AppSelect
                id="use-case-sort"
                label="Sort use cases"
                label-hidden
                size="compact"
                :model-value="sortBy"
                :options="sortOptions"
                @update:model-value="updateSort"
              />
            </div>
          </div>
        </header>
        <div
          v-if="loading && !result"
          :class="view === 'cards' ? 'use-case-grid' : 'portfolio-list-skeleton'"
          role="status"
          aria-label="Loading use cases"
        >
          <div v-for="index in 6" :key="index" class="portfolio-skeleton">
            <span /><span /><span />
          </div>
        </div>
        <div v-else-if="error" class="portfolio-state use-cases-state">
          <h2>Use cases could not be loaded</h2>
          <p role="alert">{{ error }}</p>
          <button class="button button-secondary" type="button" @click="loadUseCases">Retry</button>
        </div>
        <div
          v-else-if="!total"
          class="portfolio-state use-cases-state portfolio-empty marketplace-empty-panel"
        >
          <span class="portfolio-empty__icon" aria-hidden="true">
            <SearchX />
          </span>
          <h2 class="marketplace-empty-heading">
            {{ hasFilters ? 'No use cases match your filters' : 'No use cases yet' }}
          </h2>
          <p class="marketplace-empty-description">
            {{
              hasFilters
                ? 'Try another search or clear your filters.'
                : 'Use cases appear here once they are added to the Marketplace.'
            }}
          </p>
          <button
            class="button button-secondary"
            type="button"
            v-if="hasFilters"
            @click="clearFilters"
          >
            <RotateCcw aria-hidden="true" />
            Clear filters
          </button>
          <MarketplacePrimaryAction
            v-else-if="canCreate"
            label="Create new use case"
            @click="emit('navigate', 'use-cases/create')"
          />
        </div>
        <template v-else>
          <div
            v-if="view === 'cards'"
            class="use-case-grid"
            :class="{ 'portfolio-refreshing': loading }"
          >
            <UseCaseOverviewCard
              v-for="item in useCases"
              :key="item.id"
              :item="item"
              :drivers="drivers"
              @navigate="emit('navigate', $event)"
            />
          </div>
          <div v-else class="portfolio-table-shell" :class="{ 'portfolio-refreshing': loading }">
            <table>
              <caption class="sr-only">
                Use Cases, strategy, Business Value and potential Data Quality exposure
              </caption>
              <thead>
                <tr>
                  <th scope="col">Use Case</th>
                  <th scope="col">Data Domain</th>
                  <th scope="col">Strategic importance</th>
                  <th scope="col">Strategic drivers</th>
                  <th scope="col">Business value</th>
                  <th scope="col">Data Products</th>
                  <th scope="col">Data Quality</th>
                  <th scope="col">Status</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="item in useCases" :key="item.id">
                  <td>
                    <a
                      :href="`#use-cases/${item.id}`"
                      @click.prevent="emit('navigate', `use-cases/${item.id}`)"
                      >{{ item.name }}</a
                    ><small>{{ useCaseTypeLabels[item.type] }}</small>
                  </td>
                  <td>{{ item.domain_name }}</td>
                  <td>
                    <MarketplaceStatusBadge
                      :label="
                        item.strategic_importance
                          ? importanceLevels[item.strategic_importance].label
                          : 'Not yet assessed'
                      "
                      :tone="
                        item.strategic_importance
                          ? importanceLevels[item.strategic_importance].tone
                          : 'neutral'
                      "
                    />
                  </td>
                  <td>
                    {{
                      item.strategic_drivers
                        ?.map(
                          (code) => drivers.find((driver) => driver.code === code)?.name ?? code,
                        )
                        .join(', ') || 'No strategic drivers'
                    }}
                  </td>
                  <td>
                    <strong>{{ businessValueText(item.business_value_summary) }}</strong
                    ><small
                      >{{ businessValueContext(item.business_value_summary)
                      }}<span v-if="item.business_value_summary.additional_benefits">
                        · +{{ item.business_value_summary.additional_benefits }} more</span
                      ></small
                    >
                  </td>
                  <td>{{ item.linked_data_product_count }}</td>
                  <td><UseCaseExposure :item="item" /></td>
                  <td>
                    <MarketplaceStatusBadge
                      :label="useCaseStatusLabels[item.status]"
                      :tone="
                        item.status === 'active'
                          ? 'success'
                          : item.status === 'proposed'
                            ? 'warning'
                            : 'neutral'
                      "
                    />
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <TechnicalMetadataPagination
            :offset="(currentPage - 1) * pageSize"
            :count="useCases.length"
            :total="total"
            :page-size="pageSize"
            singular="use case"
            plural="use cases"
            :loading="loading"
            @page="changePage"
          />
        </template>
      </section></div
  ></MarketplacePage>
  <div v-if="assistantOpen" class="use-case-assistant-layer">
    <div class="use-case-assistant-backdrop" aria-hidden="true" />
    <section
      class="use-case-assistant-panel"
      role="dialog"
      aria-modal="false"
      aria-labelledby="agent-title"
    >
      <AgentPage
        compact
        compact-scope="use-case"
        :current-user-id="props.currentUser!.id"
        @close="closeAssistant"
        @navigate="emit('navigate', $event)"
      />
    </section>
  </div>
</template>

<style scoped>
/* The portfolio hero uses brighter orange without recoloring cards or metadata. */
.use-cases-page :deep(.marketplace-page-header__leading) {
  --entity-use-case-color: var(--entity-use-case-primary);
}

.use-case-assistant-layer {
  position: fixed;
  z-index: 40;
  inset: 0;
  pointer-events: none;
}
.use-case-assistant-backdrop {
  position: absolute;
  inset: 0;
  background: color-mix(in srgb, var(--bg-canvas) 52%, transparent);
}
.use-case-assistant-panel {
  position: fixed;
  z-index: 1;
  top: max(
    calc(var(--app-header-height) + var(--space-9) + var(--space-4)),
    env(safe-area-inset-top)
  );
  right: max(var(--space-4), env(safe-area-inset-right));
  display: flex;
  width: min(
    38rem,
    calc(
      100% - max(var(--space-3), env(safe-area-inset-left)) -
        max(var(--space-4), env(safe-area-inset-right))
    )
  );
  height: min(38rem, calc(100vh - var(--app-header-height) - var(--space-9) - 2 * var(--space-4)));
  height: min(38rem, calc(100dvh - var(--app-header-height) - var(--space-9) - 2 * var(--space-4)));
  min-height: min(
    30rem,
    calc(100vh - var(--app-header-height) - var(--space-9) - 2 * var(--space-4))
  );
  min-height: min(
    30rem,
    calc(100dvh - var(--app-header-height) - var(--space-9) - 2 * var(--space-4))
  );
  flex-direction: column;
  overflow: hidden;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  box-shadow: var(--navigation-panel-shadow);
  pointer-events: auto;
}
.use-case-assistant-panel :deep(.agent-page--compact) {
  flex: 1;
}
.use-case-assistant-panel :deep(.agent-message-region) {
  overscroll-behavior: contain;
}
.use-cases-page {
  background: light-dark(var(--workspace-surface), var(--bg-canvas));
  color: var(--fg-heading);
  min-height: 100%;
}
.portfolio-kpis {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  margin-top: var(--space-3);
  background: var(--bg-surface);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  overflow: hidden;
}
.portfolio-kpi {
  display: flex;
  align-items: center;
  gap: var(--space-5);
  margin-block: var(--space-2);
  padding-inline: var(--space-5);
  min-width: 0;
}
.portfolio-kpi + .portfolio-kpi {
  border-left: 1px solid var(--border-default);
}
.portfolio-kpi__icon {
  display: grid;
  place-items: center;
  flex: 0 0 var(--space-7);
  width: var(--space-7);
  height: var(--space-7);
  background: var(--entity-use-case-background);
  color: var(--entity-use-case-color);
  border-radius: var(--radius-card);
}
.portfolio-kpi--critical .portfolio-kpi__icon,
.portfolio-kpi--risk .portfolio-kpi__icon {
  background: var(--status-danger-bg);
  color: var(--status-danger);
}
.portfolio-kpi--value .portfolio-kpi__icon {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.portfolio-kpis .portfolio-kpi--risk strong {
  color: var(--status-danger);
}
.portfolio-kpi__icon svg {
  width: var(--space-5);
  height: var(--space-5);
}
.portfolio-kpi > div {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.portfolio-kpi strong {
  color: var(--fg-heading);
  font-size: var(--font-size-section-heading);
  line-height: var(--line-height-heading);
}
.portfolio-kpi > div > span {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.portfolio-kpi small {
  font-size: inherit;
}
.portfolio-content {
  padding-block: var(--space-3) var(--space-5);
}
.portfolio-content :deep(.marketplace-filter-bar) {
  border: 0;
  padding: 0;
  background: transparent;
}
.portfolio-content :deep(:where(.marketplace-filter-bar) .domain-search) {
  /* Preserve the rounded catalogue field while the shared filter bar owns its focus indicator. */
  border: 1px solid var(--border-default);
  background: var(--bg-surface);
  min-width: 15rem;
}
.portfolio-content :deep(.marketplace-filter-bar__additional > summary) {
  gap: var(--space-2);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
}
.portfolio-content :deep(.marketplace-filter-bar__clear-all:disabled) {
  display: none;
}
.portfolio-active-filters {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-top: var(--space-2);
}
.portfolio-active-filters svg,
.portfolio-content :deep(.marketplace-filter-bar__additional > summary svg) {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.portfolio-content :deep(.filter-dropdown__trigger) {
  padding-inline: var(--space-2);
}
.portfolio-active-filters button {
  font-size: var(--font-size-caption);
}
.portfolio-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
  margin-block: var(--space-3);
}
.portfolio-toolbar h2 {
  margin: 0;
  font-size: var(--font-size-body);
}
.portfolio-toolbar__controls,
.portfolio-sort {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}
.portfolio-sort {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.portfolio-sort :deep(.app-select) {
  min-width: 8rem;
}
.portfolio-view {
  display: flex;
  background: var(--bg-surface);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  overflow: hidden;
}
.portfolio-view button {
  min-height: var(--space-6);
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-4);
  border: 0;
  background: transparent;
  color: var(--fg-heading);
  font-size: var(--font-size-caption);
}
.portfolio-view button[aria-pressed='true'] {
  box-shadow: inset 0 0 0 1px var(--brand-orange);
  background: var(--bg-subtle);
}
.portfolio-view svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.use-case-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-3);
}
.portfolio-refreshing {
  opacity: var(--disabled-opacity);
}
.portfolio-state {
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.portfolio-state:where(:not(.marketplace-empty-panel)) {
  padding: var(--space-9) var(--space-5);
  text-align: center;
}

.portfolio-empty__icon {
  display: grid;
  place-items: center;
  width: var(--space-9);
  height: var(--space-9);
  border: 1px solid var(--border-default);
  border-radius: 50%;
  background: var(--bg-subtle);
  color: var(--fg-secondary);
}
.portfolio-empty__icon svg {
  width: var(--space-6);
  height: var(--space-6);
  stroke-width: 1.5;
}

.portfolio-empty > button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
}
.portfolio-empty > button svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.portfolio-table-shell {
  overflow: auto;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
}
.portfolio-table-shell table {
  width: 100%;
  min-width: 1100px;
  border-collapse: collapse;
  text-align: left;
  font-size: var(--font-size-small);
}
.portfolio-table-shell :is(th, td) {
  padding: var(--space-3);
  border-bottom: 1px solid var(--border-subtle);
  vertical-align: top;
}
.portfolio-table-shell th {
  background: var(--bg-canvas);
  color: var(--fg-secondary);
}
.portfolio-table-shell td:first-child {
  min-width: 14rem;
}
.portfolio-table-shell td small {
  display: block;
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.portfolio-table-shell a {
  color: var(--fg-heading);
  font-weight: var(--font-weight-semibold);
}
.portfolio-skeleton {
  display: grid;
  align-content: start;
  gap: var(--space-5);
  min-height: 235px;
  padding: var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
}
.portfolio-skeleton span,
.portfolio-number-skeleton {
  display: block;
  min-width: var(--space-8);
  min-height: var(--space-5);
  border-radius: var(--radius-sm);
  background: var(--border-subtle);
}
.portfolio-list-skeleton .portfolio-skeleton {
  min-height: var(--space-9);
}
@media (max-width: 1100px) {
  .use-case-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .portfolio-kpi {
    padding-inline: var(--space-3);
    gap: var(--space-3);
  }
}
@media (max-width: 720px) {
  .use-case-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .portfolio-toolbar {
    align-items: flex-start;
    flex-direction: column;
  }
  .portfolio-kpis {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .portfolio-kpi:nth-child(3) {
    border-left: 0;
  }
  .portfolio-kpi__icon {
    flex-basis: var(--space-6);
    width: var(--space-6);
    height: var(--space-6);
  }
  .portfolio-kpi strong {
    font-size: var(--font-size-card-title);
  }
  .portfolio-toolbar__controls {
    flex-wrap: wrap;
    width: 100%;
    justify-content: space-between;
  }
  .portfolio-sort {
    flex: 1;
    justify-content: flex-end;
  }
}
</style>

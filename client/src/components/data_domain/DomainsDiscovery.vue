<script setup lang="ts">
import { experienceEnabled } from '../../services/experienceState';
import MarketplacePage from '../shared/MarketplacePage.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import { usePersistentViewState } from '../../composables/usePersistentViewState';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import MarketplaceFilterBar from '../shared/MarketplaceFilterBar.vue';
import AppSelect from '../shared/AppSelect.vue';
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { listDomains, type Domain } from '../../services/domains';
import { queryDataProducts } from '../../services/dataProducts';
import { listAllUseCases } from '../../services/useCases';
import { getGlossaryTermCount, listGlossaries } from '../../services/glossaries';
import {
  getDataQualityDomainOverview,
  type DataQualityDomainOverviewItem,
  type DataQualityDomainOverviewSummary,
  type DataQualityRagStatus,
} from '../../services/dataQuality';
import DomainIconBadge from './DomainIconBadge.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';

defineEmits<{ navigate: [route: string] }>();
type DomainCard = Pick<Domain, 'id' | 'name' | 'description' | 'icon'>;
interface DomainCardResult {
  domain: DomainCard;
  quality: DataQualityDomainOverviewItem | null;
}
const domains = ref<Domain[]>([]);
const qualityItems = ref<DataQualityDomainOverviewItem[]>([]);
const qualitySummary = ref<DataQualityDomainOverviewSummary | null>(null);
const qualityOverviewLoaded = ref(false);
const qualityLoading = ref(true);
const qualityError = ref('');
const qualityTotal = ref(0);
const productCounts = ref<Map<number, number> | null>(null);
const useCaseCounts = ref<Map<number, number> | null>(null);
const businessTermCounts = ref<Map<number, number> | null>(null);
const loading = ref(true);
const error = ref('');
const countsError = ref(false);
const useCaseCountsError = ref(false);
const businessTermCountsError = ref(false);
const searchQuery = ref('');
const qualityFilter = ref<DataQualityRagStatus | ''>('');
type DomainSort = 'name-asc' | 'name-desc' | 'score-asc' | 'score-desc';
const sortBy = ref<DomainSort>('name-asc');
const sortOptions = [
  { value: 'name-asc', label: 'Name (A-Z)' },
  { value: 'name-desc', label: 'Name (Z-A)' },
  { value: 'score-desc', label: 'Quality (high to low)' },
  { value: 'score-asc', label: 'Quality (low to high)' },
];
const qualityFilterOptions = computed(() => [
  { value: '', label: 'All statuses' },
  { value: 'green', label: `Healthy (${qualitySummary.value?.green_domains ?? 0})` },
  { value: 'amber', label: `Attention (${qualitySummary.value?.amber_domains ?? 0})` },
  { value: 'red', label: `Critical (${qualitySummary.value?.red_domains ?? 0})` },
  { value: 'unknown', label: `Not assessed (${qualitySummary.value?.unknown_domains ?? 0})` },
]);
const qualityStatuses = ['green', 'amber', 'red', 'unknown'] as const;
const filteredDomains = computed<DomainCardResult[]>(() => {
  if (qualityOverviewLoaded.value) {
    return qualityItems.value.map((quality) => ({
      domain: {
        id: quality.domain_id,
        name: quality.domain_name,
        description: quality.description,
        icon: quality.icon,
      },
      quality,
    }));
  }
  const query = searchQuery.value.trim().toLocaleLowerCase();
  const fallback = domains.value
    .filter((domain) => `${domain.name} ${domain.description}`.toLocaleLowerCase().includes(query))
    .map((domain) => ({ domain, quality: null }));
  if (sortBy.value.startsWith('score')) return fallback;
  return fallback.sort(
    (first, second) =>
      first.domain.name.localeCompare(second.domain.name) * (sortBy.value === 'name-desc' ? -1 : 1),
  );
});
const qualityByStatus = computed(
  () =>
    ({
      green: qualitySummary.value?.green_domains ?? 0,
      amber: qualitySummary.value?.amber_domains ?? 0,
      red: qualitySummary.value?.red_domains ?? 0,
      unknown: qualitySummary.value?.unknown_domains ?? 0,
    }) satisfies Record<DataQualityRagStatus, number>,
);
const qualityFilterLabel = (status: DataQualityRagStatus) =>
  ({ green: 'Healthy', amber: 'Attention', red: 'Critical', unknown: 'Not assessed' })[status];
const qualityTones: Record<DataQualityRagStatus, 'success' | 'warning' | 'danger' | 'neutral'> = {
  green: 'success',
  amber: 'warning',
  red: 'danger',
  unknown: 'neutral',
};
const qualityTone = (status: DataQualityRagStatus) => qualityTones[status];
function formatQualityScore(item: DataQualityDomainOverviewItem): string {
  if (item.score === null || item.rag_status === 'unknown') return 'Not assessed';
  return `${new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(Number(item.score))}%`;
}
function resetFilters() {
  searchQuery.value = '';
  qualityFilter.value = '';
  sortBy.value = 'name-asc';
}

let qualitySearchTimer: ReturnType<typeof setTimeout> | undefined;
let qualityRequestSequence = 0;
async function loadQualityOverview() {
  if (!experienceEnabled('quality_remediation_enabled')) return;
  const requestId = ++qualityRequestSequence;
  qualityLoading.value = true;
  qualityError.value = '';
  qualityOverviewLoaded.value = false;
  try {
    const sortByQuality = sortBy.value.startsWith('score');
    const result = await getDataQualityDomainOverview({
      rootOnly: true,
      search: searchQuery.value.trim() || undefined,
      ragStatus: qualityFilter.value || undefined,
      sortBy: sortByQuality ? 'score' : 'name',
      sortDirection: sortBy.value.endsWith('desc') ? 'desc' : 'asc',
      limit: 1000,
    });
    if (requestId !== qualityRequestSequence) return;
    qualityItems.value = result.items;
    qualitySummary.value = result.summary;
    qualityTotal.value = result.total;
    qualityOverviewLoaded.value = true;
  } catch (caught) {
    if (requestId !== qualityRequestSequence) return;
    qualityError.value =
      caught instanceof Error ? caught.message : 'Data Quality information is unavailable.';
  } finally {
    if (requestId === qualityRequestSequence) qualityLoading.value = false;
  }
}

async function loadProductCounts() {
  countsError.value = false;
  try {
    // Catalogue aggregates avoid downloading every Data Product for domain counts.
    const result = await queryDataProducts({ limit: 1 });
    const counts = new Map(result.facets.domains.map((domain) => [domain.id, domain.count]));
    productCounts.value = counts;
  } catch {
    productCounts.value = null;
    countsError.value = true;
  }
}

async function loadUseCaseCounts() {
  useCaseCountsError.value = false;
  try {
    const useCases = await listAllUseCases();
    const counts = new Map<number, number>();
    for (const useCase of useCases)
      counts.set(useCase.domain_id, (counts.get(useCase.domain_id) ?? 0) + 1);
    useCaseCounts.value = counts;
  } catch {
    useCaseCounts.value = null;
    useCaseCountsError.value = true;
  }
}

async function loadDomains() {
  loading.value = true;
  error.value = '';
  try {
    domains.value = await listDomains({ rootOnly: true });
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'Unable to load domains.';
  } finally {
    loading.value = false;
  }
}

async function loadBusinessTermCounts() {
  businessTermCountsError.value = false;
  try {
    const glossaries = await listGlossaries();
    const totals = await Promise.all(
      glossaries.map((glossary) => getGlossaryTermCount(glossary.id)),
    );
    const counts = new Map<number, number>();
    glossaries.forEach((glossary, index) => {
      counts.set(glossary.domain_id, (counts.get(glossary.domain_id) ?? 0) + totals[index]);
    });
    businessTermCounts.value = counts;
  } catch {
    businessTermCounts.value = null;
    businessTermCountsError.value = true;
  }
}

// Restore this collection before request and pagination-reset watchers are installed.
usePersistentViewState(
  'domains',
  { q: searchQuery, sort: sortBy, quality: qualityFilter },
  {
    sort: { values: ['name-asc', 'name-desc', 'score-asc', 'score-desc'] },
    quality: { values: ['', 'green', 'amber', 'red', 'unknown'] },
  },
);

watch(searchQuery, () => {
  clearTimeout(qualitySearchTimer);
  qualityOverviewLoaded.value = false;
  qualitySummary.value = null;
  qualitySearchTimer = setTimeout(() => void loadQualityOverview(), 250);
});
watch([qualityFilter, sortBy], () => void loadQualityOverview());

onMounted(() => {
  void loadDomains();
  void loadProductCounts();
  void loadUseCaseCounts();
  void loadBusinessTermCounts();
  void loadQualityOverview();
});
onBeforeUnmount(() => {
  qualityRequestSequence++;
  clearTimeout(qualitySearchTimer);
});
</script>

<template>
  <MarketplacePage
    class="domains-discovery-page"
    hero-family="domain"
    background="image"
    title-id="domains-discovery-title"
    hero-class="domains-discovery-hero"
    hero-inner-class="domains-discovery-hero__inner"
    breadcrumb-route="domains"
    ><template #header
      ><MarketplacePageHeader
        hero-family="domain"
        embedded
        variant="banner"
        title="Data domains"
        description="Explore our data domains to find relevant data products, business terms and use cases."
        title-id="domains-discovery-title"
        :show-brand-statement="true"
        brand-message="Explore data by business domain."
      ></MarketplacePageHeader>
      <MarketplaceFilterBar
        id="domains-discovery"
        v-model="searchQuery"
        label="Search and filter data domains"
        search-label="Search domains"
        placeholder="Search domains, descriptions or related content..."
        :filters="[]"
        :disabled="loading"
        @clear="searchQuery = ''"
    /></template>
    <section
      class="domains-discovery-layout domain-results"
      aria-label="Domain results"
      :aria-busy="loading || qualityLoading"
    >
      <header class="domain-results__header">
        <div class="domain-quality-summary" aria-label="Data Quality status filters">
          <span v-if="!loading && !error" class="metadata" role="status"
            >{{ qualityOverviewLoaded ? qualityTotal : filteredDomains.length }}
            {{
              (qualityOverviewLoaded ? qualityTotal : filteredDomains.length) === 1
                ? 'domain'
                : 'domains'
            }}</span
          >
          <strong v-if="experienceEnabled('quality_remediation_enabled')">Data quality</strong>
          <AppSelect
            v-if="experienceEnabled('quality_remediation_enabled')"
            id="domains-discovery-quality"
            v-model="qualityFilter"
            label="Filter by Data Quality status"
            :options="qualityFilterOptions"
            size="compact"
            label-hidden
            :disabled="qualityLoading && !qualityOverviewLoaded"
          />
          <div v-if="qualitySummary" class="domain-quality-summary__badges" role="group">
            <MarketplaceStatusBadge
              v-for="status in qualityStatuses"
              :key="status"
              :label="`${qualityByStatus[status]} ${qualityFilterLabel(status)}`"
              :tone="qualityTone(status)"
              with-indicator
            />
          </div>
          <span v-else-if="qualityLoading" class="metadata" role="status">
            Loading quality status…
          </span>
        </div>
        <div class="domain-results__sort">
          <span aria-hidden="true">Sort by</span>
          <AppSelect
            id="domains-discovery-sort"
            v-model="sortBy"
            label="Sort by"
            :options="
              experienceEnabled('quality_remediation_enabled')
                ? sortOptions
                : sortOptions.filter((option) => !String(option.value).startsWith('score'))
            "
            size="compact"
            label-hidden
          />
        </div>
      </header>
      <p v-if="qualityError" class="metadata domain-quality-message" role="status">
        Data Quality information is unavailable; showing domains without quality filtering.
        <button class="text-link" type="button" @click="loadQualityOverview">Retry</button>
      </p>
      <p v-if="loading" role="status">Loading domains...</p>
      <div v-else-if="error" class="discovery-empty">
        <p role="alert">
          {{ error }}
        </p>
        <button class="button button-secondary" type="button" @click="loadDomains">Retry</button>
      </div>
      <div v-else-if="!domains.length" class="discovery-empty marketplace-empty-panel">
        <h2 class="marketplace-empty-heading">No data domains yet</h2>
        <p class="marketplace-empty-description">
          Data domains appear here once they are available to you in the Marketplace.
        </p>
      </div>
      <div v-else-if="!filteredDomains.length" class="discovery-empty marketplace-empty-panel">
        <h2 class="marketplace-empty-heading">No data domains match your filters</h2>
        <p class="marketplace-empty-description">
          Try another search term or remove one of the filters.
        </p>
        <button class="button button-secondary" type="button" @click="resetFilters">
          Clear filters
        </button>
      </div>
      <div v-else class="domain-discovery-grid">
        <a
          v-for="result in filteredDomains"
          :key="result.domain.id"
          class="domain-discovery-card"
          :href="`#domains/${result.domain.id}`"
          :aria-label="`Explore ${result.domain.name}`"
          @click.prevent="$emit('navigate', `domains/${result.domain.id}`)"
        >
          <div class="domain-discovery-card__header">
            <DomainIconBadge :icon="result.domain.icon" size="medium" />
            <div class="domain-discovery-card__identity">
              <h2>{{ result.domain.name }}</h2>
              <p>{{ result.domain.description }}</p>
            </div>
          </div>
          <div
            v-if="experienceEnabled('quality_remediation_enabled')"
            class="domain-quality-row"
            :class="[
              `domain-quality-row--${result.quality?.rag_status ?? 'unknown'}`,
              {
                'domain-quality-row--unscored':
                  result.quality?.score == null || result.quality.rag_status === 'unknown',
              },
            ]"
            :aria-label="
              result.quality
                ? `Data quality ${qualityFilterLabel(result.quality.rag_status)}`
                : 'Data quality unavailable'
            "
          >
            <span class="domain-quality-row__label">Data quality</span>
            <progress
              v-if="
                result.quality?.score !== null &&
                result.quality?.score !== undefined &&
                result.quality.rag_status !== 'unknown'
              "
              :value="Number(result.quality.score)"
              max="100"
              :aria-label="`${formatQualityScore(result.quality)} quality score for ${result.domain.name}`"
            />
            <span v-else class="domain-quality-row__track" aria-hidden="true" />
            <strong
              v-if="
                result.quality?.score !== null &&
                result.quality?.score !== undefined &&
                result.quality.rag_status !== 'unknown'
              "
              class="domain-quality-row__score"
            >
              {{ formatQualityScore(result.quality) }}
            </strong>
            <MarketplaceStatusBadge
              v-if="result.quality"
              class="domain-quality-row__status"
              :label="qualityFilterLabel(result.quality.rag_status)"
              :tone="qualityTone(result.quality.rag_status)"
            />
            <MarketplaceStatusBadge
              v-else
              class="domain-quality-row__status"
              label="Unavailable"
              tone="neutral"
            />
            <span v-if="result.quality?.total_assets" class="domain-quality-row__coverage">
              {{ result.quality.assessed_assets }}/{{ result.quality.total_assets }} assets assessed
            </span>
            <span v-else-if="result.quality" class="domain-quality-row__coverage">
              No Data Assets
            </span>
          </div>
          <div class="domain-discovery-card__metrics">
            <div v-if="productCounts !== null" class="domain-metric domain-metric--products">
              <div>
                <EntityIcon entity-type="data_product" size="sm" /><strong>{{
                  productCounts.get(result.domain.id) ?? 0
                }}</strong>
              </div>
              <span>Data products</span>
            </div>
            <div v-if="useCaseCounts !== null" class="domain-metric domain-metric--use-cases">
              <div>
                <EntityIcon entity-type="use_case" size="sm" /><strong>{{
                  useCaseCounts.get(result.domain.id) ?? 0
                }}</strong>
              </div>
              <span>Use cases</span>
            </div>
            <div v-if="businessTermCounts !== null" class="domain-metric domain-metric--terms">
              <div>
                <EntityIcon entity-type="glossary" size="sm" /><strong>{{
                  businessTermCounts.get(result.domain.id) ?? 0
                }}</strong>
              </div>
              <span>Business terms</span>
            </div>
            <MarketplaceIcon name="arrow" class="domain-discovery-card__arrow" />
          </div>
        </a>
      </div>
      <p v-if="countsError && !loading && !error && domains.length" class="metadata" role="status">
        Data product counts are unavailable.
        <button class="text-link" type="button" @click="loadProductCounts">Retry</button>
      </p>
      <p
        v-if="useCaseCountsError && !loading && !error && domains.length"
        class="metadata"
        role="status"
      >
        Use case counts are unavailable.
        <button class="text-link" type="button" @click="loadUseCaseCounts">Retry</button>
      </p>
      <p
        v-if="businessTermCountsError && !loading && !error && domains.length"
        class="metadata"
        role="status"
      >
        Business term counts are unavailable.
        <button class="text-link" type="button" @click="loadBusinessTermCounts">Retry</button>
      </p>
      <footer class="domain-discovery-footer">
        <span
          >Need help finding the right domain?
          <a class="text-link" href="#glossary" @click.prevent="$emit('navigate', 'glossary')"
            >Browse the glossary<MarketplaceIcon name="arrow" /></a
        ></span>
      </footer></section
  ></MarketplacePage>
</template>

<style scoped>
.domains-discovery-hero {
  border-bottom: var(--border-width) solid var(--border-default);
}
.domains-discovery-layout {
  /* The shared page frame supplies the space below the hero. */
  padding-block-end: var(--space-6);
}
.domain-results {
  min-width: 0;
}
.domain-results__header {
  display: flex;
  align-items: center;
  /* Counts, quality filters and sorting share one compact row and wrap together when needed. */
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-3);
  margin-bottom: var(--space-3);
}
.domain-results__sort {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.domain-quality-summary {
  display: flex;
  flex: 1 1 auto;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}
.domain-quality-summary > strong {
  color: var(--fg-primary);
  font-size: var(--font-size-small);
}
.domain-quality-summary__badges {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.domain-quality-message {
  margin: 0 0 var(--space-3);
}
.domain-discovery-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-4);
}
.domain-discovery-card {
  display: flex;
  flex-direction: column;
  container-type: inline-size;
  min-width: 0;
  min-height: 200px;
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
  text-decoration: none;
  transition:
    background-color var(--motion),
    border-color var(--motion);
}
.domain-discovery-card:hover {
  background: var(--bg-hover);
  border-color: var(--border-hover);
}
.domain-discovery-card__header {
  display: grid;
  flex: 1;
  grid-template-columns: auto minmax(0, 1fr);
  gap: var(--space-3);
  align-items: start;
}
.domain-discovery-card__header :deep(.domain-icon-badge) {
  width: var(--space-8);
  height: var(--space-8);
  border-radius: var(--radius-card);
}
.domain-discovery-card__header :deep(.domain-icon-badge .icon) {
  width: var(--feature-icon-glyph-size);
  height: var(--feature-icon-glyph-size);
}
.domain-discovery-card__identity {
  min-width: 0;
  overflow-wrap: anywhere;
}
.domain-discovery-card__identity h2 {
  margin: 0 0 var(--space-1);
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-semibold);
  line-height: var(--line-height-heading);
}
.domain-discovery-card__identity p {
  display: -webkit-box;
  overflow: hidden;
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  line-height: var(--line-height-body);
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
}
.domain-quality-row {
  display: grid;
  grid-template-columns: auto minmax(var(--space-8), 1fr) auto auto;
  grid-template-areas:
    'label bar score status'
    '. coverage coverage coverage';
  align-items: center;
  gap: var(--space-2);
  margin-top: var(--space-3);
  font-size: var(--font-size-badge);
  white-space: nowrap;
  --domain-quality-color: var(--fg-secondary);
}
.domain-quality-row--unscored {
  grid-template-columns: auto minmax(var(--space-8), 1fr) auto;
  grid-template-areas:
    'label bar status'
    '. coverage coverage';
}
.domain-quality-row--green {
  --domain-quality-color: var(--status-success);
}
.domain-quality-row--amber {
  --domain-quality-color: var(--status-warning);
}
.domain-quality-row--red {
  --domain-quality-color: var(--status-danger);
}
.domain-quality-row__label {
  grid-area: label;
  color: var(--fg-secondary);
}
.domain-quality-row__coverage {
  grid-area: coverage;
  color: var(--fg-secondary);
  font-size: 0.9em;
}
.domain-quality-row__score {
  grid-area: score;
  color: var(--fg-primary);
}
.domain-quality-row__status {
  grid-area: status;
  justify-content: center;
  min-height: calc(var(--space-5) - var(--space-1));
  padding-inline: var(--space-2);
  font-size: inherit;
  line-height: 1;
}
.domain-quality-row progress,
.domain-quality-row__track {
  grid-area: bar;
  width: 100%;
  height: calc(var(--space-1) * 1.5);
  min-width: 0;
  overflow: hidden;
  border: 0;
  border-radius: var(--radius-pill);
  background: var(--border-default);
  color: var(--domain-quality-color);
  appearance: none;
}
.domain-quality-row progress::-webkit-progress-bar {
  border-radius: var(--radius-pill);
  background: var(--border-default);
}
.domain-quality-row progress::-webkit-progress-value {
  border-radius: var(--radius-pill);
  background: var(--domain-quality-color);
}
.domain-quality-row progress::-moz-progress-bar {
  border-radius: var(--radius-pill);
  background: var(--domain-quality-color);
}
.domain-quality-row__track {
  background: color-mix(in srgb, var(--fg-secondary) 45%, var(--border-default));
}
.domain-discovery-card__metrics {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr)) auto;
  align-items: start;
  gap: var(--space-2);
  margin-top: var(--space-3);
  padding-top: var(--space-2);
  border-top: var(--border-width) solid var(--border-subtle);
}
.domain-metric {
  min-width: 0;
}
.domain-metric--products {
  grid-column: 1;
}
.domain-metric--use-cases {
  grid-column: 2;
}
.domain-metric--terms {
  grid-column: 3;
}
.domain-metric div {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.domain-metric strong {
  font-size: var(--font-size-small);
  font-weight: 700;
}
.domain-metric > span {
  display: block;
  margin-top: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.domain-discovery-card__arrow {
  grid-column: 4;
  align-self: end;
  margin-left: auto;
  color: var(--link-color);
  transition: transform var(--motion);
}
.domain-discovery-card:hover .domain-discovery-card__arrow {
  transform: translateX(var(--card-arrow-shift));
}
@container (min-width: 280px) {
  .domain-quality-row {
    grid-template-columns: auto minmax(var(--space-8), 1fr) auto auto auto;
    grid-template-areas: 'label bar score status coverage';
    column-gap: calc(var(--space-1) * 1.5);
    font-size: calc(var(--font-size-badge) * 5 / 6);
  }
  .domain-quality-row--unscored {
    grid-template-columns: auto minmax(var(--space-8), 1fr) auto auto;
    grid-template-areas: 'label bar status coverage';
  }
  .domain-metric > span {
    font-size: calc(var(--font-size-badge) * 5 / 6);
  }
}
@container (min-width: 380px) {
  .domain-quality-row {
    column-gap: var(--space-2);
    font-size: var(--font-size-badge);
  }
  .domain-metric > span {
    font-size: var(--font-size-badge);
  }
}
.discovery-empty:where(:not(.marketplace-empty-panel)) {
  padding-block: var(--space-6);
}

.discovery-empty p {
  color: var(--fg-secondary);
}
.domain-discovery-footer {
  margin-top: var(--space-6);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.domain-discovery-footer .text-link {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
.domain-discovery-footer .icon {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
@media (max-width: 900px) {
  .domain-discovery-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 650px) {
  .domain-discovery-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
.domains-discovery-hero :deep(.marketplace-page-header) {
  margin-bottom: var(--space-4);
}
.domains-discovery-hero :deep(.domains-hero h1) {
  color: var(--hero-heading);
}
.domains-discovery-hero :deep(.domains-hero__description) {
  color: var(--hero-text);
}
.domains-discovery-hero :deep(.marketplace-brand-statement) {
  color: var(--hero-brand);
}
</style>

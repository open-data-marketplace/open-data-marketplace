<script setup lang="ts">
import { experienceEnabled } from '../../services/experienceState';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import MarketplaceFilterPanel from '../shared/MarketplaceFilterPanel.vue';
import DomainFilterDropdown from '../shared/DomainFilterDropdown.vue';
import { domainFilterOptions as buildDomainOptions } from '../data_domain/domainFilterOptions';
import { listDomains, type Domain } from '../../services/domains';
import MarketplacePage from '../shared/MarketplacePage.vue';
import { usePersistentViewState } from '../../composables/usePersistentViewState';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import ClassificationBadge from '../classification/ClassificationBadge.vue';
import { useClassifications } from '../../composables/useClassifications';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { ApiError } from '../../services/auth';
import { anonymousVisitor } from '../../services/accessState';
import {
  assetStatusLabels,
  listAssetTypes,
  listAssetSourceTypes,
  listAssets,
  type Asset,
  type AssetPage,
  type AssetStatus,
} from '../../services/assets';
import {
  getDataQualityOverview,
  type DataQualityOverviewItem,
  type DataQualityOverviewSummary,
  type DataQualityRagStatus,
} from '../../services/dataQuality';
import type { SourceTypeOption } from '../../services/generated/source_type_option';
import type { AssetTypeListItem } from '../../services/generated/asset_type_list_item';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import AssetTypeIcon from './AssetTypeIcon.vue';
import MarketplaceActionsMenu from '../shared/MarketplaceActionsMenu.vue';
import AssetDomainMoveDialog from './AssetDomainMoveDialog.vue';
import DescriptionPreview from '../shared/DescriptionPreview.vue';

// Domain tabs reuse the catalogue controls while keeping their membership scope fixed.
const props = withDefaults(
  defineProps<{
    embedded?: boolean;
    domainIds?: number[];
    filterDomains?: Domain[];
    moveBranch?: Domain;
  }>(),
  {
    embedded: false,
  },
);
const pageSize = 25;
const assets = ref<Asset[]>([]);
const qualityItems = ref<DataQualityOverviewItem[]>([]);
const qualitySummary = ref<DataQualityOverviewSummary | null>(null);
// A single visible-page batch preserves server pagination and avoids per-row requests.
const classificationBatch = useClassifications(() =>
  assets.value.map((asset) => ({ target_type: 'DATA_ASSET' as const, target_id: asset.id })),
);
const {
  items: classifications,
  loading: classificationsLoading,
  error: classificationsError,
} = classificationBatch;
const assetTypes = ref<AssetTypeListItem[]>([]);
const total = ref(0);
const searchText = ref('');
const search = ref('');
const assetTypeId = ref('');
const sourceType = ref('');
const selectedDomains = ref<string[]>([]);
const domains = ref<Domain[]>([]);
const domainsLoading = ref(false);
const domainsError = ref('');
const sourceTypes = ref<SourceTypeOption[]>([]);
const sourceTypesLoading = ref(false);
const sourceTypesError = ref('');
const status = ref<AssetStatus | ''>('');
const qualityStatus = ref<DataQualityRagStatus | ''>('');
// Keep the default inventory scope when identifying a user-filtered result.
const hasFilters = computed(() =>
  [
    search.value,
    assetTypeId.value,
    sourceType.value,
    selectedDomains.value.length,
    status.value,
    qualityStatus.value,
  ].some(Boolean),
);
const sort = ref<'name-asc' | 'quality-asc' | 'quality-desc'>('name-asc');
const offset = ref(0);
const loading = ref(true);
const error = ref('');
const qualityError = ref('');
let timer: ReturnType<typeof setTimeout> | undefined;
let requestNumber = 0;

// Row actions are limited to the authorized domain workspace and Table-sized handovers.
const moveAsset = ref<Asset | null>(null);
const moveNotice = ref('');
const showMoveActions = computed(() => Boolean(props.moveBranch && props.filterDomains?.length));
function canMoveTable(asset: Asset) {
  const current = asset.data_domain_id ?? asset.effective_data_domain_id;
  return (
    typeNames.value.get(asset.asset_type_id)?.code === 'table' &&
    props.filterDomains?.some((domain) => domain.id !== current)
  );
}

// Refresh the scoped inventory and fall back a page if the move empties the current page.
async function finishMove(destination: string) {
  moveAsset.value = null;
  moveNotice.value = `Assets moved to ${destination}.`;
  await load();
  if (offset.value > 0 && !assets.value.length && !error.value) {
    offset.value = Math.max(0, Math.ceil(total.value / pageSize) * pageSize - pageSize);
    await load();
  }
}

const domainOptions = computed(() => {
  // Embedded lists offer only their subdomains; omitted parent context becomes a local tree root.
  const rows =
    props.domainIds === undefined
      ? domains.value
      : (props.filterDomains ?? []).filter((domain) => props.domainIds?.includes(domain.id));
  const options = buildDomainOptions(rows);
  if (props.domainIds === undefined)
    return [{ value: 'unassigned', label: 'No data domain' }, ...options];
  const visible = new Set(options.map((option) => option.value));
  return options.map((option) => ({
    ...option,
    parentValue: visible.has(option.parentValue ?? '') ? option.parentValue : null,
  }));
});
const showDomainFilter = computed(
  () => props.domainIds === undefined || domainOptions.value.length > 0,
);
const inventoryDomainIds = computed(() => {
  // Domain choices narrow an owning page's fixed scope and never allow a different branch into it.
  const selected = selectedDomains.value.filter((value) => value !== 'unassigned').map(Number);
  const scope = props.domainIds;
  if (scope === undefined) return selected.length ? selected : undefined;
  const visible = new Set(domainOptions.value.map((option) => Number(option.value)));
  const permitted = selected.filter((id) => scope.includes(id) && visible.has(id));
  return permitted.length ? permitted : scope;
});
const includeUnassignedDomains = computed(
  () => props.domainIds === undefined && selectedDomains.value.includes('unassigned'),
);

const typeNames = computed(() => new Map(assetTypes.value.map((type) => [type.id, type])));
// Asset browsing offers only types represented in the catalogue, while row labels retain all type metadata.
const availableAssetTypes = computed(() => {
  const types = assetTypes.value.filter((type) => type.asset_count > 0);
  // Show Catalog before Database without changing other configured type positions or counts.
  const databaseIndex = types.findIndex((type) => type.code === 'database');
  const catalogIndex = types.findIndex((type) => type.code === 'catalog');
  const database = types[databaseIndex];
  const catalog = types[catalogIndex];
  if (database && catalog && databaseIndex < catalogIndex) {
    types[databaseIndex] = catalog;
    types[catalogIndex] = database;
  }
  return types;
});
const qualityByAsset = computed(
  () => new Map(qualityItems.value.map((item) => [item.asset.id, item])),
);

const statuses = [
  { value: 'active', label: assetStatusLabels.active },
  { value: 'missing', label: assetStatusLabels.missing },
  { value: 'deprecated', label: assetStatusLabels.deprecated },
  { value: 'archived', label: assetStatusLabels.archived },
] as const;
const qualityStatuses = [
  { value: 'green', label: 'Healthy' },
  { value: 'amber', label: 'Attention' },
  { value: 'red', label: 'Critical' },
  { value: 'unknown', label: 'Not assessed' },
] as const;

function qualityLabel(item: DataQualityOverviewItem | undefined): string {
  if (qualityError.value) return 'Unavailable';
  if (!item || item.rag_status === 'unknown' || item.score === null) return 'Not assessed';
  return `${new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(Number(item.score))}%`;
}

function qualityStatusLabel(status: DataQualityRagStatus): string {
  return qualityStatuses.find((item) => item.value === status)?.label ?? 'Not assessed';
}

function toggleQualitySort() {
  sort.value = sort.value === 'quality-desc' ? 'quality-asc' : 'quality-desc';
}

function formatDate(value: string): string {
  const timestamp = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`);
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(timestamp);
}

async function loadSourceTypes() {
  // The catalogue offers only connector families represented by browsable Assets.
  sourceTypesLoading.value = true;
  sourceTypesError.value = '';
  try {
    sourceTypes.value = (await listAssetSourceTypes()).sort((a, b) => a.name.localeCompare(b.name));
  } catch {
    sourceTypesError.value = 'Source system types could not be loaded.';
  } finally {
    sourceTypesLoading.value = false;
  }
}

async function loadDomains() {
  // Domain pages already own their complete hierarchy; standalone browsing loads the same readable catalogue.
  if (props.domainIds !== undefined) return;
  domainsLoading.value = true;
  domainsError.value = '';
  try {
    domains.value = await listDomains();
  } catch {
    domainsError.value = 'Data domains could not be loaded.';
  } finally {
    domainsLoading.value = false;
  }
}

async function load() {
  const currentRequest = ++requestNumber;
  loading.value = true;
  error.value = '';
  qualityError.value = '';
  // An explicitly empty scope must never become an unfiltered catalogue request.
  if (props.domainIds?.length === 0) {
    assets.value = [];
    qualityItems.value = [];
    qualitySummary.value = null;
    total.value = 0;
    loading.value = false;
    return;
  }
  try {
    const assetTypeRequest = listAssetTypes();
    const showQuality = experienceEnabled('quality_remediation_enabled');
    const overviewRequest = showQuality
      ? getDataQualityOverview({
          dataDomainIds: inventoryDomainIds.value,
          includeUnassignedDomains: includeUnassignedDomains.value,
          search: search.value || undefined,
          assetTypeId: assetTypeId.value ? Number(assetTypeId.value) : undefined,
          sourceTypes: sourceType.value ? [sourceType.value] : undefined,
          statuses: status.value ? [status.value] : undefined,
          ragStatus: qualityStatus.value || undefined,
          searchCheckNames: false,
          sortBy: sort.value.startsWith('quality') ? 'score' : 'name',
          sortDirection: sort.value.endsWith('desc') ? 'desc' : 'asc',
          offset: offset.value,
          limit: pageSize,
        }).catch(() => null)
      : Promise.resolve(null);
    const [assetTypePage, overviewPage] = await Promise.all([assetTypeRequest, overviewRequest]);
    if (currentRequest !== requestNumber) return;
    assetTypes.value = assetTypePage.items;
    let assetPage: AssetPage;
    if (overviewPage) {
      qualityItems.value = overviewPage.items;
      qualitySummary.value = overviewPage.summary;
      assetPage = {
        items: overviewPage.items.map((item) => item.asset_record),
        total: overviewPage.total,
      };
    } else {
      qualityItems.value = [];
      qualitySummary.value = null;
      if (showQuality) qualityError.value = 'Data Quality could not be loaded.';
      // The legacy Asset fallback has no Domain filter; keep scoped failures recoverable in place.
      if (showQuality && (props.domainIds !== undefined || selectedDomains.value.length)) {
        error.value =
          props.domainIds !== undefined
            ? 'Data assets for this domain could not be loaded. Please retry.'
            : 'Data assets for the selected domains could not be loaded. Please retry.';
        return;
      }
      if (showQuality && (qualityStatus.value || sort.value !== 'name-asc')) {
        error.value = 'Data Quality filters could not be applied. Please retry.';
        return;
      }
      assetPage = await listAssets({
        ...(!showQuality
          ? {
              dataDomainIds: inventoryDomainIds.value,
              includeUnassignedDomains: includeUnassignedDomains.value,
            }
          : {}),
        search: search.value || undefined,
        assetTypeIds: assetTypeId.value ? [Number(assetTypeId.value)] : undefined,
        sourceTypes: sourceType.value ? [sourceType.value] : undefined,
        statuses: status.value ? [status.value] : undefined,
        offset: offset.value,
        limit: pageSize,
      });
    }
    if (offset.value > 0 && offset.value >= assetPage.total) {
      offset.value = Math.max(0, Math.floor((assetPage.total - 1) / pageSize) * pageSize);
      void load();
      return;
    }
    assets.value = assetPage.items;
    total.value = assetPage.total;
  } catch (caught) {
    if (currentRequest !== requestNumber) return;
    error.value =
      caught instanceof ApiError && caught.status === 403
        ? 'You do not have permission to browse data assets.'
        : 'Data assets could not be loaded. Please try again.';
  } finally {
    if (currentRequest === requestNumber) loading.value = false;
  }
}

function changePage(nextPage: number) {
  offset.value = (nextPage - 1) * pageSize;
  void load();
}

function clearFilters() {
  // Clear sidebar choices while preserving the current search and table ordering.
  assetTypeId.value = '';
  sourceType.value = '';
  selectedDomains.value = [];
  status.value = '';
  qualityStatus.value = '';
  offset.value = 0;
}

// Restore this collection before request and pagination-reset watchers are installed.
if (!props.embedded)
  usePersistentViewState(
    'assets',
    {
      q: searchText,
      type: assetTypeId,
      source_type: sourceType,
      domain: selectedDomains,
      status,
      quality: qualityStatus,
      sort,
      offset,
    },
    {
      status: { values: ['', 'active', 'missing', 'deprecated', 'archived'] },
      domain: { pattern: /^(unassigned|[1-9]\d*)$/ },
      quality: { values: ['', 'green', 'amber', 'red', 'unknown'] },
      sort: { values: ['name-asc', 'quality-asc', 'quality-desc'] },
      offset: { step: pageSize },
    },
  );

watch(searchText, (value) => {
  // A newer query invalidates the previous response before its debounce has elapsed.
  requestNumber++;
  offset.value = 0;
  clearTimeout(timer);
  timer = setTimeout(() => {
    search.value = value.trim();
    offset.value = 0;
    void load();
  }, 250);
});

watch([assetTypeId, sourceType, status, qualityStatus, sort, selectedDomains], () => {
  offset.value = 0;
  void load();
});
watch(
  () => props.domainIds,
  () => {
    // Switching the owning Domain invalidates old pages and pending searches before loading its scope.
    clearTimeout(timer);
    selectedDomains.value = [];
    search.value = searchText.value.trim();
    offset.value = 0;
    void load();
  },
  { deep: true },
);

search.value = searchText.value.trim();
void loadSourceTypes();
void loadDomains();
void load();
onBeforeUnmount(() => {
  requestNumber++;
  clearTimeout(timer);
});
</script>

<template>
  <MarketplacePage
    class="assets-browse"
    :embedded="embedded"
    hero-family="asset"
    background="image"
    title-id="data-assets-title"
    hero-class="assets-browse__hero"
    breadcrumb-route="assets"
    title="Browse data assets"
    description="Explore and find technical data assets from across the organization."
    show-brand-statement
  >
    <MarketplaceDetailLayout
      sidebar="filter"
      position="left"
      collapse="navigation"
      class="assets-browse__layout"
    >
      <MarketplaceFilterPanel
        :active-count="
          [assetTypeId, sourceType, status, qualityStatus].filter(Boolean).length +
          Number(selectedDomains.length > 0)
        "
        class="assets-browse__filters"
        aria-label="Data asset filters"
        :clear-disabled="
          !searchText &&
          !assetTypeId &&
          !sourceType &&
          !status &&
          !qualityStatus &&
          !selectedDomains.length
        "
        @clear="clearFilters"
      >
        <template #search>
          <MarketplaceSearchField
            id="data-assets-search"
            v-model="searchText"
            label="Search data assets"
            placeholder="Search assets..."
            compact
          />
        </template>
        <template v-if="showDomainFilter">
          <DomainFilterDropdown
            id="assets-domain-filter"
            v-model="selectedDomains"
            :options="domainOptions"
            :disabled="domainsLoading"
          />
          <p v-if="domainsError" role="alert">
            {{ domainsError }}
            <button type="button" class="assets-browse__retry" @click="loadDomains">
              Retry data domains
            </button>
          </p>
        </template>
        <fieldset>
          <legend>Source system type</legend>
          <p v-if="sourceTypesLoading" role="status">Loading source system types…</p>
          <p v-if="sourceTypesError" role="alert">
            {{ sourceTypesError }}
            <button type="button" class="assets-browse__retry" @click="loadSourceTypes">
              Retry source types
            </button>
          </p>
          <label class="marketplace-filter-panel__option assets-browse__option">
            <input v-model="sourceType" type="radio" name="asset-source-type" value="" />
            <span>All source system types</span>
          </label>
          <label
            v-for="type in sourceTypes"
            :key="type.code"
            class="marketplace-filter-panel__option assets-browse__option"
          >
            <input v-model="sourceType" type="radio" name="asset-source-type" :value="type.code" />
            <span>{{ type.name }}</span>
          </label>
        </fieldset>

        <fieldset>
          <legend>Asset type</legend>
          <label
            v-for="type in availableAssetTypes"
            :key="type.id"
            class="marketplace-filter-panel__option assets-browse__option"
          >
            <input v-model="assetTypeId" type="radio" name="asset-type" :value="String(type.id)" />
            <span>{{ type.name }}</span>
            <span v-if="domainIds === undefined" class="assets-browse__count">{{
              type.asset_count.toLocaleString()
            }}</span>
          </label>
        </fieldset>

        <fieldset>
          <legend>Status</legend>
          <label
            v-for="item in statuses"
            :key="item.value"
            class="marketplace-filter-panel__option assets-browse__option"
          >
            <input v-model="status" type="radio" name="asset-status" :value="item.value" />
            <span>{{ item.label }}</span>
          </label>
        </fieldset>

        <fieldset v-if="experienceEnabled('quality_remediation_enabled') && !qualityError">
          <legend>Data quality</legend>
          <label
            v-for="item in qualityStatuses"
            :key="item.value"
            class="marketplace-filter-panel__option assets-browse__option assets-browse__quality-option"
          >
            <input v-model="qualityStatus" type="radio" name="asset-quality" :value="item.value" />
            <span
              class="assets-browse__quality-dot"
              :class="`is-${item.value}`"
              aria-hidden="true"
            />
            <span>{{ item.label }}</span>
            <span class="assets-browse__count">
              {{
                qualitySummary
                  ? qualitySummary[
                      item.value === 'green'
                        ? 'green_assets'
                        : item.value === 'amber'
                          ? 'amber_assets'
                          : item.value === 'red'
                            ? 'red_assets'
                            : 'unknown_assets'
                    ].toLocaleString()
                  : '—'
              }}
            </span>
          </label>
        </fieldset>
        <template #footer
          ><p v-if="!loading && !error">{{ total }} data assets in scope</p></template
        >
      </MarketplaceFilterPanel>

      <section class="assets-browse__results" aria-label="Data assets" :aria-busy="loading">
        <p v-if="moveNotice" role="status">{{ moveNotice }}</p>
        <div class="assets-browse__summary" aria-live="polite">
          <strong v-if="!loading && !error">{{ total.toLocaleString() }} data assets</strong>
          <div
            v-if="!loading && !error && qualitySummary"
            class="assets-browse__quality-summary"
            aria-label="Data quality distribution"
          >
            <button
              v-for="item in qualityStatuses"
              :key="item.value"
              type="button"
              class="assets-browse__quality-count"
              :class="`is-${item.value}`"
              :aria-pressed="qualityStatus === item.value"
              @click="qualityStatus = qualityStatus === item.value ? '' : item.value"
            >
              <span class="assets-browse__quality-dot" aria-hidden="true" />
              <span>{{ item.label }}</span>
              <strong>
                {{
                  qualitySummary[
                    item.value === 'green'
                      ? 'green_assets'
                      : item.value === 'amber'
                        ? 'amber_assets'
                        : item.value === 'red'
                          ? 'red_assets'
                          : 'unknown_assets'
                  ].toLocaleString()
                }}
              </strong>
            </button>
          </div>
          <div
            v-else-if="!loading && !error && qualityError"
            class="assets-browse__quality-unavailable"
            role="status"
          >
            {{ qualityError }}
            <button
              v-if="!anonymousVisitor"
              type="button"
              class="assets-browse__retry"
              @click="load"
            >
              Retry Data Quality
            </button>
          </div>
        </div>

        <p v-if="error" class="assets-browse__message" role="alert">
          {{ error }}
          <button type="button" class="assets-browse__retry" @click="load">Retry</button>
        </p>
        <div v-else-if="loading" class="assets-browse__message" role="status">
          Loading data assets…
        </div>
        <div v-else-if="!assets.length" class="assets-browse__message marketplace-empty-row">
          <span class="marketplace-empty-message">{{
            hasFilters
              ? 'No data assets match your filters.'
              : 'No data assets yet. Assets appear here when they are catalogued and visible in this scope.'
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
        </div>
        <p v-if="classificationsError && assets.length" class="assets-browse__message" role="alert">
          Classifications could not be loaded.
          <button type="button" class="assets-browse__retry" @click="classificationBatch.reload">
            Retry classifications
          </button>
        </p>
        <div v-if="!loading && !error && assets.length" class="assets-browse__table-wrap">
          <table class="assets-browse__table">
            <colgroup>
              <col class="assets-browse__name-column" />
              <col class="assets-browse__type-column" />
              <col class="assets-browse__description-column" />
              <col class="assets-browse__classification-column" />
              <col class="assets-browse__quality-column" />
              <col class="assets-browse__status-column" />
              <col class="assets-browse__date-column" />
              <col v-if="showMoveActions" class="assets-browse__actions-column" />
            </colgroup>
            <caption class="sr-only">
              Browse data assets
            </caption>
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col">Type</th>
                <th scope="col">Description</th>
                <th scope="col">Classification</th>
                <th
                  scope="col"
                  :aria-sort="
                    sort.startsWith('quality')
                      ? sort.endsWith('asc')
                        ? 'ascending'
                        : 'descending'
                      : 'none'
                  "
                  v-if="experienceEnabled('quality_remediation_enabled')"
                >
                  <button
                    type="button"
                    class="assets-browse__sort-button"
                    :disabled="Boolean(qualityError)"
                    @click="toggleQualitySort"
                  >
                    Quality
                    <span v-if="sort.startsWith('quality')" aria-hidden="true">
                      {{ sort.endsWith('asc') ? '↑' : '↓' }}
                    </span>
                  </button>
                </th>
                <th scope="col">Status</th>
                <th scope="col">Last updated</th>
                <th v-if="showMoveActions" scope="col"><span class="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="asset in assets" :key="asset.id">
                <td>
                  <div class="assets-browse__identity">
                    <AssetTypeIcon :code="typeNames.get(asset.asset_type_id)?.code ?? ''" />
                    <div>
                      <a :href="`#assets/${asset.id}`" class="assets-browse__asset-link">
                        {{ asset.display_name || asset.name }}
                      </a>
                      <span
                        v-if="asset.external_qualified_name"
                        class="assets-browse__qualified-name"
                        :title="asset.external_qualified_name"
                      >
                        {{ asset.external_qualified_name }}
                      </span>
                    </div>
                  </div>
                </td>
                <td class="assets-browse__type">
                  {{ typeNames.get(asset.asset_type_id)?.name ?? 'Data asset' }}
                </td>
                <td class="assets-browse__description">
                  <DescriptionPreview :text="asset.description" />
                </td>
                <td>
                  <ClassificationBadge
                    :result="classifications.get(`DATA_ASSET:${asset.id}`)"
                    linked
                    v-if="classifications.get(`DATA_ASSET:${asset.id}`)"
                    :code="
                      classifications.get(`DATA_ASSET:${asset.id}`)!.effective_classification.code
                    "
                  /><span v-else>{{ classificationsLoading ? 'Loading…' : 'Unavailable' }}</span>
                </td>
                <td v-if="experienceEnabled('quality_remediation_enabled')">
                  <a
                    :href="`#assets/${asset.id}?tab=data-quality`"
                    class="assets-browse__quality-badge"
                    :class="`is-${qualityByAsset.get(asset.id)?.rag_status ?? 'unknown'}`"
                    :aria-label="`View Data Asset ${asset.display_name || asset.name}; Data Quality ${qualityError ? 'Unavailable' : qualityStatusLabel(qualityByAsset.get(asset.id)?.rag_status ?? 'unknown')}`"
                    :title="
                      qualityByAsset.get(asset.id)?.assessed_at
                        ? `Assessed ${formatDate(qualityByAsset.get(asset.id)!.assessed_at!)}`
                        : undefined
                    "
                  >
                    <span class="assets-browse__quality-dot" aria-hidden="true" />
                    {{ qualityLabel(qualityByAsset.get(asset.id)) }}
                  </a>
                </td>
                <td>
                  <MarketplaceStatusBadge
                    :label="assetStatusLabels[asset.status]"
                    :tone="
                      asset.status === 'active'
                        ? 'success'
                        : asset.status === 'missing' || asset.status === 'deprecated'
                          ? 'warning'
                          : 'neutral'
                    "
                  />
                </td>
                <td>{{ formatDate(asset.updated_at) }}</td>
                <td v-if="showMoveActions">
                  <MarketplaceActionsMenu
                    v-if="canMoveTable(asset)"
                    compact
                    :label="`Actions for ${asset.display_name || asset.name}`"
                  >
                    <button type="button" role="menuitem" @click="moveAsset = asset">
                      Move to subdomain
                    </button>
                  </MarketplaceActionsMenu>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <TechnicalMetadataPagination
          v-if="!loading && !error && total"
          :offset="offset"
          :count="assets.length"
          :total="total"
          :page-size="pageSize"
          singular="data asset"
          plural="data assets"
          :loading="loading"
          @page="changePage"
        />
        <AssetDomainMoveDialog
          v-if="moveAsset && moveBranch && filterDomains"
          :asset="moveAsset"
          :branch="moveBranch"
          :subdomains="filterDomains"
          @close="moveAsset = null"
          @moved="finishMove"
        />
      </section> </MarketplaceDetailLayout
  ></MarketplacePage>
</template>

<style scoped>
.assets-browse {
  min-height: 100%;
  padding-bottom: var(--space-7);
}
.assets-browse__hero {
  border-bottom: var(--border-width) solid var(--hero-border);
}
.assets-browse__results {
  min-width: 0;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-card);
  background: var(--bg-surface);

  padding: var(--space-3);
}

.assets-browse__summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);

  min-height: 56px;
  flex-wrap: wrap;
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
}

.assets-browse__retry {
  min-height: 32px;
  padding: var(--space-1);
  background: transparent;
  color: var(--link-color);
  font-size: var(--font-size-caption);
}

.assets-browse fieldset {
  display: grid;
  gap: var(--space-2);
  min-width: 0;

  border: 0;
}

.assets-browse__option {
  display: flex;
  align-items: center;
  gap: var(--space-2);

  line-height: var(--line-height-body);
}
.assets-browse__option input {
  flex: 0 0 1rem;
  width: 1rem;
  height: 1rem;
  margin: 0;
  accent-color: var(--link-color);
}
.assets-browse__count {
  margin-left: auto;
  color: var(--fg-muted);
}

.assets-browse__quality-summary {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}
.assets-browse__quality-count {
  display: inline-flex;
  min-height: 32px;
  align-items: center;
  gap: var(--space-1);
  padding: var(--space-1) var(--space-2);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-pill);
  background: var(--bg-canvas);
  color: var(--fg-secondary);
  cursor: pointer;
  font-size: var(--font-size-badge);
  white-space: nowrap;
}
.assets-browse__quality-count[aria-pressed='true'] {
  border-color: var(--link-color);
  box-shadow: inset 0 0 0 1px var(--link-color);
}
.assets-browse__quality-count.is-green .assets-browse__quality-dot,
.assets-browse__quality-badge.is-green .assets-browse__quality-dot {
  background: var(--status-success);
}
.assets-browse__quality-count.is-amber .assets-browse__quality-dot,
.assets-browse__quality-badge.is-amber .assets-browse__quality-dot {
  background: var(--status-warning);
}
.assets-browse__quality-count.is-red .assets-browse__quality-dot,
.assets-browse__quality-badge.is-red .assets-browse__quality-dot {
  background: var(--status-danger);
}
.assets-browse__quality-count strong {
  color: var(--fg-heading);
}
.assets-browse__quality-unavailable {
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.assets-browse__quality-dot {
  width: 8px;
  height: 8px;
  flex: 0 0 8px;
  border-radius: 50%;
  background: var(--fg-muted);
}
.assets-browse__quality-dot.is-green {
  background: var(--status-success);
}
.assets-browse__quality-dot.is-amber {
  background: var(--status-warning);
}
.assets-browse__quality-dot.is-red {
  background: var(--status-danger);
}
.assets-browse__quality-dot.is-unknown {
  background: var(--fg-muted);
}
.assets-browse__table-wrap {
  position: relative;
  overflow-x: auto;
}
.assets-browse__table {
  width: 100%;
  min-width: 920px;
  border-collapse: separate;
  border-spacing: 0;
  text-align: left;
  table-layout: auto;
}
.assets-browse__name-column {
  width: 24%;
}
.assets-browse__type-column {
  width: 8%;
}
.assets-browse__description-column {
  width: 27%;
}
.assets-browse__type {
  white-space: nowrap;
}
.assets-browse__classification-column {
  width: 14%;
}
.assets-browse__quality-column {
  width: 11%;
}
.assets-browse__status-column {
  width: 8%;
}
.assets-browse__date-column {
  width: 8%;
}
.assets-browse__actions-column {
  width: var(--space-8);
}
.assets-browse__table th {
  padding: var(--space-2) var(--space-3);
  border-block: 1px solid var(--border-subtle);
  background: var(--bg-canvas);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  font-weight: 600;
  white-space: nowrap;
}
.assets-browse__table td {
  overflow-wrap: anywhere;
  padding: var(--space-2) var(--space-3);
  border-bottom: 1px solid var(--border-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  vertical-align: middle;
}
.assets-browse__identity {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}
.assets-browse__identity > div {
  display: grid;
  min-width: 0;
  gap: 2px;
}
.assets-browse__asset-link {
  color: var(--fg-primary);
  font-weight: 600;
  text-decoration: none;
  overflow-wrap: anywhere;
}
.assets-browse__asset-link:hover {
  color: var(--link-color);
  text-decoration: underline;
}
.assets-browse__qualified-name {
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
  overflow-wrap: anywhere;
}
.assets-browse__description {
  max-width: 18rem;
}
.assets-browse__sort-button {
  display: inline-flex;
  min-height: 28px;
  align-items: center;
  gap: var(--space-1);
  padding: 0;
  border: 0;
  background: transparent;
  color: inherit;
  cursor: pointer;
  font: inherit;
  font-weight: inherit;
}
.assets-browse__sort-button:disabled {
  cursor: default;
}
.assets-browse__quality-badge {
  display: inline-flex;
  min-height: 28px;
  align-items: center;
  gap: var(--space-1);
  padding: 0 var(--space-2);
  border-radius: var(--radius-pill);
  font-size: var(--font-size-badge);
  font-weight: 600;
  text-decoration: none;
  white-space: nowrap;
}
.assets-browse__quality-badge.is-green {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.assets-browse__quality-badge.is-amber {
  background: var(--status-warning-bg);
  color: var(--status-warning);
}
.assets-browse__quality-badge.is-red {
  background: var(--status-danger-bg);
  color: var(--status-danger);
}
.assets-browse__quality-badge.is-unknown {
  background: var(--status-neutral-bg);
  color: var(--fg-secondary);
}
.assets-browse__quality-badge:hover {
  text-decoration: underline;
}
.assets-browse__message {
  color: var(--fg-secondary);
}
.assets-browse__message:where(:not(.marketplace-empty-row)) {
  padding: var(--space-6);
  text-align: center;
}
.assets-browse a:focus-visible,
.assets-browse button:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}

@media (max-width: 600px) {
  .assets-browse__hero-content {
    align-items: flex-start;
  }
  .assets-browse__hero-icon {
    width: 56px;
    height: 56px;
  }
  .assets-browse__hero-icon :deep(svg) {
    width: 26px;
    height: 26px;
  }
  .assets-browse h1 {
    font-size: var(--font-size-section-heading);
  }
}
</style>

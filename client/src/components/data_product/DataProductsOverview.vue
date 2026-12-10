<script setup lang="ts">
import { experienceEnabled } from '../../services/experienceState';
import MarketplacePage from '../shared/MarketplacePage.vue';
import MarketplaceLoadingRows from '../shared/MarketplaceLoadingRows.vue';
import RetryNotice from '../shared/RetryNotice.vue';
import { usePersistentViewState } from '../../composables/usePersistentViewState';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import DataProductCatalogRow from './DataProductCatalogRow.vue';
import DataProductYamlDialog from './DataProductYamlDialog.vue';
import DataProductPublicationDialog from './DataProductPublicationDialog.vue';
import {
  getProductPublicationDetail,
  type ProductPublicationDetail,
} from '../../services/dataProductPublications';
import { classificationLabels } from '../../services/classifications';
import { Columns3, ChevronDown } from '@lucide/vue';
// Classification labels retain the shared catalogue styling on first navigation.
import '../classification/classification.css';
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { Box, CircleDot, Layers, Package, UserRound, BadgeCheck } from '@lucide/vue';
import type { User } from '../../services/auth';
import AgentPage from '../agent/AgentPage.vue';
import AssistantPanel from '../agent/AssistantPanel.vue';
import AskAIButton from '../agent/AskAIButton.vue';
import {
  deleteDataProduct,
  queryDataProducts,
  type DataProductDiscoveryItem,
  type DataProductDiscoveryPage,
} from '../../services/dataProducts';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import { useConfirmedDeletion } from '../../composables/useConfirmedDeletion';
import { getEffectiveCapabilities } from '../../services/authorization';
import MarketplaceFilterBar from '../shared/MarketplaceFilterBar.vue';
import type { MarketplaceFilter } from '../shared/MarketplaceFilterBar.vue';
import AppSelect from '../shared/AppSelect.vue';
import MarketplacePrimaryAction from '../shared/MarketplacePrimaryAction.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import { dataProductStatusOptions } from './dataProductStatuses';
import { listDomains, type Domain } from '../../services/domains';
import { domainFilterOptions } from '../data_domain/domainFilterOptions';

const props = defineProps<{ currentUser?: User }>();
const emit = defineEmits<{ create: []; edit: [id: number]; navigate: [route: string] }>();
const assistantOpen = ref(false);
const askAIButton = ref<InstanceType<typeof AskAIButton> | null>(null);
const products = ref<DataProductDiscoveryItem[]>([]);
const canCreateProduct = ref(false);
const authorizationError = ref('');
const { deletingId, deleteError, deleteSuccess, remove } = useConfirmedDeletion(
  products,
  deleteDataProduct,
  (product) => `data product "${product.name}"`,
);
const total = ref(0);
const hasLoaded = ref(false);
const catalogueTotal = ref(0);
const domains = ref<Domain[]>([]);
let domainRequest: Promise<Domain[]> | undefined;
const page = ref(1);
const pageSize = 20;
const facets = ref<DataProductDiscoveryPage['facets']>({
  domains: [],
  statuses: {},
  types: {},
  certifications: {},
});
const qualityCounts = ref<NonNullable<DataProductDiscoveryPage['quality_counts']>>({
  green: 0,
  amber: 0,
  red: 0,
  unknown: 0,
});
let generation = 0;
let controller: AbortController | undefined;
let searchTimer: ReturnType<typeof setTimeout> | undefined;
const loading = ref(true);
const error = ref('');
const searchQuery = ref('');
const selectedDomains = ref<string[]>([]);
const selectedStatuses = ref<string[]>([]);
const selectedTypes = ref<string[]>([]);
const selectedCertifications = ref<string[]>([]);
const selectedQualityStatuses = ref<string[]>([]);
const mine = ref(false);
const sortBy = ref<'name-asc' | 'name-desc' | 'updated' | 'quality-high' | 'quality-low'>(
  'name-asc',
);
const sortOptions = [
  { value: 'name-asc', label: 'Name (A-Z)' },
  { value: 'name-desc', label: 'Name (Z-A)' },
  { value: 'updated', label: 'Recently updated' },
  { value: 'quality-high', label: 'Quality (highest first)' },
  { value: 'quality-low', label: 'Quality (lowest first)' },
];
// Presentation preferences never change the server's matching population.
const selectedMethods = ref<string[]>([]);
const selectedClassifications = ref<string[]>([]);
const versionScope = ref<'all' | 'latest_published'>('all');
const grouped = ref(false);
// Rows retain the last coherent presentation until the replacement response arrives.
const renderedGrouped = ref(false);
const familyCount = ref<number>();
const groups = ref<NonNullable<DataProductDiscoveryPage['groups']>>([]);
const paginationTotal = ref(0);
const summary = ref<DataProductDiscoveryPage['summary']>();
const collapsedFamilies = ref(new Set<string>());
const columnOptions = [
  { value: 'domain', label: 'Domain / owner' },
  { value: 'publication', label: 'Publication' },
  { value: 'status', label: 'Status / assurance' },
  { value: 'quality', label: 'Data quality' },
  { value: 'contract', label: 'Contract' },
  { value: 'type', label: 'Product type' },
  { value: 'frequency', label: 'Update frequency' },
];
const columns = ref(['domain', 'publication', 'status', 'quality', 'contract']);
const visibleColumns = computed(() => {
  // Keep the contract next to row actions even when optional columns are enabled.
  const metadata = columns.value.filter(
    (column) =>
      column !== 'contract' &&
      (column !== 'quality' || experienceEnabled('quality_remediation_enabled')),
  );
  if (columns.value.includes('contract')) metadata.push('contract');
  return metadata;
});
const columnsMenu = ref<HTMLDetailsElement | null>(null);
function closeColumns(event: KeyboardEvent) {
  // Escape returns keyboard users to the column chooser without changing preferences.
  if (!columnsMenu.value) return;
  event.preventDefault();
  columnsMenu.value.open = false;
  columnsMenu.value.querySelector('summary')?.focus();
}
function outsideColumns(event: PointerEvent) {
  // Choosing another catalogue control dismisses this supplementary preference panel.
  if (
    event.target instanceof Node &&
    columnsMenu.value &&
    !columnsMenu.value.contains(event.target)
  )
    columnsMenu.value.open = false;
}
try {
  const saved: unknown = JSON.parse(localStorage.getItem('marketplace.products.columns') ?? 'null');
  if (
    Array.isArray(saved) &&
    saved.every(
      (value) =>
        typeof value === 'string' && columnOptions.some((option) => option.value === value),
    )
  )
    columns.value = saved;
} catch {
  /* Unavailable browser storage leaves the standard catalogue columns usable. */
}
watch(columns, (value) => {
  // Only personal display preferences are kept locally; catalogue scope belongs in the URL.
  try {
    localStorage.setItem('marketplace.products.columns', JSON.stringify(value));
  } catch {
    /* Browsing remains usable without storage. */
  }
});
const selectedProduct = ref<DataProductDiscoveryItem>();
const publicationDetails = ref<ProductPublicationDetail>();
const declarationMode = ref<'yaml' | 'major'>('yaml');
const contractLoading = ref<number>();
const contractError = ref<{ id: number; message: string }>();
const majorError = ref<{ product: DataProductDiscoveryItem; message: string }>();
let declarationGeneration = 0;
async function openPublication(product: DataProductDiscoveryItem, mode: 'yaml' | 'major' = 'yaml') {
  // Load just the selected product's release context, clearing any previous declaration immediately.
  const current = ++declarationGeneration;
  selectedProduct.value = undefined;
  publicationDetails.value = undefined;
  contractError.value = undefined;
  majorError.value = undefined;
  contractLoading.value = product.id;
  declarationMode.value = mode;
  try {
    const details = await getProductPublicationDetail(product.id);
    if (current !== declarationGeneration) return;
    selectedProduct.value = product;
    publicationDetails.value = details;
  } catch (caught) {
    if (current !== declarationGeneration) return;
    const message =
      caught instanceof Error
        ? caught.message
        : 'Publication details could not be loaded. Try again.';
    if (mode === 'major') majorError.value = { product, message };
    else contractError.value = { id: product.id, message };
  } finally {
    if (current === declarationGeneration) contractLoading.value = undefined;
  }
}
function closePublication() {
  // Closing invalidates a pending selection as well as an open viewer.
  declarationGeneration += 1;
  selectedProduct.value = undefined;
  publicationDetails.value = undefined;
  contractLoading.value = undefined;
}
function toggleFamily(key: string) {
  // Expansion affects only presentation; the server always returns complete matching families.
  const next = new Set(collapsedFamilies.value);
  if (next.has(key)) next.delete(key);
  else next.add(key);
  collapsedFamilies.value = next;
}
const tableRows = computed(() =>
  renderedGrouped.value
    ? groups.value.map((group) => ({
        key: `${group.family_id}:${group.environment}`,
        group,
        items: products.value.filter(
          (product) =>
            product.family_id === group.family_id &&
            (product.environment ?? 'catalog') === group.environment,
        ),
      }))
    : [{ key: 'all', group: null, items: products.value }],
);
const versionOptions = [
  { value: 'all', label: 'All major versions' },
  { value: 'latest_published', label: 'Latest published major only' },
];
const summaryItems = computed(() => [
  { label: 'Data products', value: summary.value?.entries },
  { label: 'Published', value: summary.value?.published },
  { label: 'Steward-created', value: summary.value?.steward_created },
  { label: 'Programmatically created', value: summary.value?.programmatic_created },
]);

function closeAssistant() {
  assistantOpen.value = false;
  window.removeEventListener('keydown', handleAssistantKeydown);
  void nextTick(() => askAIButton.value?.focus());
}

function handleAssistantKeydown(event: KeyboardEvent) {
  if (event.key !== 'Escape') return;
  event.preventDefault();
  event.stopPropagation();
  closeAssistant();
}

function openAssistant() {
  assistantOpen.value = true;
  window.addEventListener('keydown', handleAssistantKeydown);
}

// Filter badges describe the catalogue, independently of the current result page.
const domainOptions = computed(() =>
  domainFilterOptions(
    domains.value,
    new Map(facets.value.domains.map((domain) => [domain.id, domain.count])),
  ),
);
const typeOptions = computed(() =>
  Object.entries(facets.value.types)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([value, count]) => ({ value, label: value, count })),
);
const certificationOptions = computed(() => [
  {
    value: 'true',
    label: 'Certified',
    tone: 'success' as const,
    count: facets.value.certifications.true ?? 0,
  },
  { value: 'false', label: 'Not certified', count: facets.value.certifications.false ?? 0 },
]);
const qualityOptions = computed(() => [
  {
    value: 'green',
    label: 'Healthy',
    count: qualityCounts.value.green,
    statusTone: 'green' as const,
  },
  {
    value: 'amber',
    label: 'Needs attention',
    count: qualityCounts.value.amber,
    statusTone: 'amber' as const,
  },
  {
    value: 'red',
    label: 'Critical',
    count: qualityCounts.value.red,
    statusTone: 'red' as const,
  },
  {
    value: 'unknown',
    label: 'Not assessed',
    count: qualityCounts.value.unknown,
    statusTone: 'unknown' as const,
  },
]);

const filters = computed<MarketplaceFilter[]>(() => [
  {
    key: 'domain',
    mode: 'tree',
    disabled: !hasLoaded.value,
    disabledReason: !hasLoaded.value ? 'Domain filters are available when the catalog loads.' : '',
    label: 'Domain',
    icon: Box,
    values: selectedDomains.value,
    options: domainOptions.value,
    searchPlaceholder: 'Search domains...',
  },
  {
    key: 'status',
    label: 'Status',
    icon: CircleDot,
    values: selectedStatuses.value,
    options: dataProductStatusOptions.map((option) => ({
      ...option,
      count: facets.value.statuses[option.value] ?? 0,
    })),
  },
  {
    key: 'method',
    label: 'Publication method',
    clearLabel: 'All methods',
    // Publication methods belong to Data Products and share their package identity.
    icon: Package,
    values: selectedMethods.value,
    options: [
      { value: 'steward_ui', label: 'Steward-published' },
      { value: 'programmatic', label: 'Engineering-published' },
    ],
  },
  ...(experienceEnabled('quality_remediation_enabled')
    ? [
        {
          key: 'quality',
          label: 'Data quality',
          icon: BadgeCheck,
          values: selectedQualityStatuses.value,
          options: qualityOptions.value,
        },
      ]
    : []),
]);
const additionalFilters = computed<MarketplaceFilter[]>(() => [
  {
    key: 'certification',
    label: 'Certification',
    icon: 'shield',
    values: selectedCertifications.value,
    options: certificationOptions.value,
  },
  ...(props.currentUser
    ? [
        {
          key: 'ownership',
          label: 'Ownership',
          icon: UserRound,
          values: mine.value ? ['mine'] : [],
          options: [{ value: 'mine', label: 'My data products' }],
        },
      ]
    : []),
  {
    key: 'classification',
    label: 'Classification',
    icon: 'shield',
    values: selectedClassifications.value,
    options: Object.entries(classificationLabels).map(([value, label]) => ({ value, label })),
  },

  {
    key: 'type',
    label: 'Product type',
    icon: Layers,
    values: selectedTypes.value,
    options: typeOptions.value,
  },
]);

function updateFilter(key: string, values: string[]) {
  // Shared dropdowns retain the backend's enum values behind readable labels.
  if (key === 'method') selectedMethods.value = values;
  if (key === 'classification') selectedClassifications.value = values;
  if (key === 'ownership') mine.value = values.includes('mine');
  if (key === 'domain') selectedDomains.value = values;
  if (key === 'status') selectedStatuses.value = values;
  if (key === 'type') selectedTypes.value = values;
  if (key === 'certification') selectedCertifications.value = values;
  if (key === 'quality') selectedQualityStatuses.value = values;
}

function clearFilters() {
  // Clear matching criteria without discarding personal column and grouping preferences.
  selectedMethods.value = [];
  selectedClassifications.value = [];
  page.value = 1;
  searchQuery.value = '';
  selectedDomains.value = [];
  selectedStatuses.value = [];
  selectedTypes.value = [];
  selectedCertifications.value = [];
  selectedQualityStatuses.value = [];
  mine.value = false;
}

async function loadProducts() {
  // Each result page owns its request lifetime and only requests capabilities for its rows.
  const current = ++generation;
  clearTimeout(searchTimer);
  controller?.abort();
  controller = new AbortController();
  loading.value = true;
  error.value = '';
  try {
    // Reference hierarchy is shared across refreshes; a failed read is retryable with the page.
    domainRequest ??= listDomains().catch((caught: unknown) => {
      domainRequest = undefined;
      throw caught;
    });
    const [result, hierarchy] = await Promise.all([
      queryDataProducts({
        search: searchQuery.value,
        sort:
          !experienceEnabled('quality_remediation_enabled') && sortBy.value.startsWith('quality-')
            ? 'name-asc'
            : sortBy.value,
        offset: (page.value - 1) * pageSize,
        limit: pageSize,
        domainIds: selectedDomains.value,
        statuses: selectedStatuses.value,
        types: selectedTypes.value,
        certifications: selectedCertifications.value,
        qualityStatuses: experienceEnabled('quality_remediation_enabled')
          ? selectedQualityStatuses.value
          : [],
        mine: mine.value,
        publicationMethods: selectedMethods.value,
        classifications: selectedClassifications.value,
        versionScope: versionScope.value,
        grouped: grouped.value,
        signal: controller.signal,
      }),
      domainRequest,
    ]);
    if (current !== generation) return;
    domains.value = hierarchy;
    if (
      page.value > 1 &&
      (page.value - 1) * pageSize >= (result.pagination_total ?? result.total)
    ) {
      page.value = Math.max(1, Math.ceil((result.pagination_total ?? result.total) / pageSize));
      void loadProducts();
      return;
    }
    products.value = result.items;
    hasLoaded.value = true;
    total.value = result.total;
    familyCount.value = result.family_count;
    summary.value = result.summary;
    groups.value = result.groups ?? [];
    renderedGrouped.value = result.pagination_unit
      ? result.pagination_unit === 'families'
      : grouped.value;
    paginationTotal.value = result.pagination_total ?? result.total;
    catalogueTotal.value = result.catalogue_total;
    facets.value = result.facets;
    qualityCounts.value = result.quality_counts ?? {
      green: 0,
      amber: 0,
      red: 0,
      unknown: result.total,
    };
    try {
      const creation = await getEffectiveCapabilities('data_product');
      if (current !== generation) return;
      canCreateProduct.value = creation.create === true;
      authorizationError.value = '';
    } catch {
      if (current !== generation) return;
      canCreateProduct.value = false;
      authorizationError.value = 'Governance permissions could not be verified.';
    }
  } catch (caught) {
    if (current === generation)
      error.value = caught instanceof Error ? caught.message : 'Unable to load data products.';
  } finally {
    if (current === generation) loading.value = false;
  }
}
function changePage(value: number) {
  // Page controls use server totals rather than the number of locally loaded records.
  page.value = value;
  void loadProducts();
}
async function removeProduct(product: DataProductDiscoveryItem) {
  // Refresh totals, filter counts and page boundaries after a confirmed deletion.
  await remove(product);
  if (!products.value.some((item) => item.id === product.id)) await loadProducts();
}
// Restore this collection before request and pagination-reset watchers are installed.
usePersistentViewState(
  'products',
  {
    q: searchQuery,
    domain: selectedDomains,
    status: selectedStatuses,
    type: selectedTypes,
    certification: selectedCertifications,
    quality: selectedQualityStatuses,
    mine,
    method: selectedMethods,
    classification: selectedClassifications,
    version: versionScope,
    grouped,
    sort: sortBy,
    page,
  },
  {
    domain: { pattern: /^[1-9]\d*$/ },
    status: { values: dataProductStatusOptions.map((option) => option.value) },
    certification: { values: ['true', 'false'] },
    quality: { values: ['green', 'amber', 'red', 'unknown'] },
    sort: {
      values: ['name-asc', 'name-desc', 'updated', 'quality-high', 'quality-low'],
    },
    page: { minimum: 1 },
    method: { values: ['steward_ui', 'programmatic'] },
    classification: { values: Object.keys(classificationLabels) },
    version: { values: ['all', 'latest_published'] },
  },
);

watch(searchQuery, () => {
  // Invalidate old results immediately while debouncing text entry.
  generation += 1;
  controller?.abort();
  clearTimeout(searchTimer);
  page.value = 1;
  loading.value = true;
  searchTimer = setTimeout(() => void loadProducts(), 250);
});
watch(
  [
    sortBy,
    selectedDomains,
    selectedStatuses,
    selectedTypes,
    selectedCertifications,
    selectedQualityStatuses,
    mine,
    selectedMethods,
    selectedClassifications,
    versionScope,
    grouped,
  ],
  () => {
    // A changed filter starts at the first server page.
    page.value = 1;
    void loadProducts();
  },
);
onMounted(() => {
  // Load the restored server scope and dismiss display preferences on outside interaction.
  void loadProducts();
  document.addEventListener('pointerdown', outsideColumns);
});
onBeforeUnmount(() => {
  // Discard pending results when leaving the catalogue.
  generation += 1;
  declarationGeneration += 1;
  controller?.abort();
  clearTimeout(searchTimer);
  window.removeEventListener('keydown', handleAssistantKeydown);
  document.removeEventListener('pointerdown', outsideColumns);
});
</script>

<template>
  <MarketplacePage
    class="data-products-page"
    hero-family="product"
    background="image"
    title-id="data-products-title"
    hero-class="data-products-hero"
    hero-inner-class="data-products-hero__inner"
    breadcrumb-route="products"
    ><template #header
      ><MarketplacePageHeader
        hero-family="product"
        embedded
        action-scope="page"
        variant="banner"
        title="Data products"
        description="Discover governed data products and their published contracts."
        title-id="data-products-title"
        :show-brand-statement="false"
      >
        <template #action>
          <AskAIButton
            v-if="currentUser"
            ref="askAIButton"
            class="brand-accent"
            label="Ask AI to find a data product"
            @click="openAssistant"
          />
          <MarketplacePrimaryAction
            v-if="canCreateProduct"
            label="Create data product"
            @click="emit('create')"
          />
        </template>
      </MarketplacePageHeader>
      <dl
        class="catalog-summary"
        aria-label="Catalog summary"
        aria-describedby="catalog-summary-help"
      >
        <div v-for="metric in summaryItems" :key="metric.label">
          <dd>{{ metric.value ?? '—' }}</dd>
          <dt>{{ metric.label }}</dt>
        </div>
      </dl>
      <p id="catalog-summary-help" class="sr-only">
        Data products counts major-version catalog entries, not immutable patch or minor releases.
        Creation-route counts include unpublished entries; unknown creation routes are omitted.
      </p></template
    >
    <section class="data-products" :aria-busy="loading" aria-label="Product catalog">
      <MarketplaceFilterBar
        id="data-products"
        v-model="searchQuery"
        label="Search and filter data products"
        search-label="Search data products"
        placeholder="Search products, domains, owners or keywords…"
        :filters="filters"
        :additional-filters="additionalFilters"
        :disabled="deletingId !== null"
        @update:filter="updateFilter"
        @clear="clearFilters"
      />
      <p v-if="deleteSuccess" role="status">{{ deleteSuccess }}</p>
      <p v-if="deleteError" class="catalog-error" role="alert">{{ deleteError }}</p>
      <p v-if="authorizationError" class="catalog-error" role="alert">{{ authorizationError }}</p>
      <p v-if="majorError" class="catalog-error" role="alert">
        {{ majorError.message }}
        <button
          type="button"
          class="text-link"
          @click="openPublication(majorError.product, 'major')"
        >
          Retry new major version
        </button>
      </p>
      <div class="catalog-toolbar">
        <p v-if="!hasLoaded && !loading" role="status">Catalog unavailable</p>
        <p v-else-if="hasLoaded" role="status" aria-live="polite">
          {{ total }} {{ total === 1 ? 'entry' : 'entries'
          }}<template v-if="familyCount !== undefined">
            across {{ familyCount }} product
            {{ familyCount === 1 ? 'family' : 'families' }}</template
          ><span v-if="loading && products.length"> · Updating…</span>
        </p>
        <div class="catalog-controls">
          <button
            type="button"
            class="catalog-group-switch"
            role="switch"
            :aria-checked="grouped"
            @click="grouped = !grouped"
          >
            Group by family <span aria-hidden="true" :class="{ 'is-on': grouped }" />
          </button>
          <AppSelect
            id="catalog-version-scope"
            v-model="versionScope"
            label="Version scope"
            label-hidden
            size="compact"
            :options="versionOptions"
          />
          <AppSelect
            id="data-products-sort"
            v-model="sortBy"
            label="Sort by"
            label-hidden
            size="compact"
            :options="
              experienceEnabled('quality_remediation_enabled')
                ? sortOptions
                : sortOptions.filter((option) => !String(option.value).startsWith('quality-'))
            "
          />
          <details ref="columnsMenu" class="catalog-columns" @keydown.esc="closeColumns">
            <summary><Columns3 aria-hidden="true" /> Columns</summary>
            <fieldset>
              <legend class="sr-only">Visible columns</legend>
              <label
                v-for="column in columnOptions.filter(
                  (option) =>
                    option.value !== 'quality' || experienceEnabled('quality_remediation_enabled'),
                )"
                :key="column.value"
                ><input v-model="columns" type="checkbox" :value="column.value" />{{
                  column.label
                }}</label
              >
            </fieldset>
          </details>
        </div>
      </div>
      <MarketplaceLoadingRows v-if="loading && !products.length" label="Loading data products..." />
      <RetryNotice
        v-else-if="error"
        message="Data products could not be loaded. Please try again."
        @retry="loadProducts"
      />
      <div v-else-if="!catalogueTotal" class="data-products-state marketplace-empty-panel">
        <h2 class="marketplace-empty-heading">No data products yet</h2>
        <p class="marketplace-empty-description">
          Data products appear here once they are available to you in the Marketplace.
        </p>
        <MarketplacePrimaryAction
          v-if="canCreateProduct"
          label="Create data product"
          @click="emit('create')"
        />
      </div>
      <div v-else-if="!total" class="data-products-state marketplace-empty-panel">
        <h2 class="marketplace-empty-heading">No data products match your filters</h2>
        <p class="marketplace-empty-description">Try another search or clear your filters.</p>
        <button
          class="button button-secondary"
          type="button"
          @click="
            versionScope = 'all';
            clearFilters();
          "
        >
          Clear filters
        </button>
      </div>
      <template v-else>
        <MarketplaceTableSurface
          class="data-products-table"
          :class="{ 'catalog-table--extended': visibleColumns.length > 5 }"
          label="Data products table"
        >
          <caption class="sr-only">
            Data products and their publication, quality, and contract information
          </caption>
          <colgroup>
            <col />
            <col v-for="column in visibleColumns" :key="column" :class="`catalog-col-${column}`" />
            <col class="catalog-col-actions" />
          </colgroup>
          <thead>
            <tr>
              <th scope="col">Data product</th>
              <th
                v-for="column in visibleColumns"
                :key="column"
                :class="{ 'catalog-contract-heading': column === 'contract' }"
                scope="col"
              >
                {{ columnOptions.find((option) => option.value === column)?.label }}
              </th>
              <th scope="col"><span class="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            <template v-for="family in tableRows" :key="family.key">
              <tr v-if="family.group" class="catalog-family">
                <th :colspan="visibleColumns.length + 2" scope="rowgroup">
                  <button
                    type="button"
                    :aria-expanded="!collapsedFamilies.has(family.key)"
                    @click="toggleFamily(family.key)"
                  >
                    <ChevronDown
                      aria-hidden="true"
                      :class="{ 'is-collapsed': collapsedFamilies.has(family.key) }"
                    />{{ family.group.label }}
                    <span
                      >{{ family.group.matching_entries }} matching
                      {{ family.group.matching_entries === 1 ? 'entry' : 'entries' }} ·
                      {{ family.group.environment }}</span
                    >
                  </button>
                </th>
              </tr>
              <template v-if="!family.group || !collapsedFamilies.has(family.key)">
                <DataProductCatalogRow
                  v-for="product in family.items"
                  :key="product.id"
                  :product="product"
                  :columns="visibleColumns"
                  :contract-loading="contractLoading === product.id"
                  :contract-error="contractError?.id === product.id ? contractError.message : ''"
                  :deleting="deletingId === product.id"
                  @edit="emit('edit', product.id)"
                  @delete="removeProduct(product)"
                  @yaml="openPublication(product)"
                  @major="openPublication(product, 'major')"
                />
              </template>
            </template>
          </tbody>
        </MarketplaceTableSurface>
        <div class="catalog-footer">
          <p>YAML opens the published ODPS product declaration.</p>
          <TechnicalMetadataPagination
            :offset="(page - 1) * pageSize"
            :count="renderedGrouped ? groups.length : products.length"
            :total="paginationTotal"
            :page-size="pageSize"
            :singular="renderedGrouped ? 'family' : 'data product'"
            :plural="renderedGrouped ? 'families' : 'data products'"
            :loading="loading"
            @page="changePage"
          />
        </div>
      </template>
    </section>
    <DataProductYamlDialog
      v-if="selectedProduct && publicationDetails && declarationMode === 'yaml'"
      :key="selectedProduct.id"
      :product="selectedProduct"
      :details="publicationDetails"
      @close="closePublication" />
    <DataProductPublicationDialog
      v-if="selectedProduct && publicationDetails && declarationMode === 'major'"
      :key="selectedProduct.id"
      :product="selectedProduct"
      :details="publicationDetails"
      new-major
      @close="closePublication"
      @published="
        closePublication();
        loadProducts();
      "
      @proposed="
        (id) => {
          closePublication();
          emit('navigate', `products/${id}`);
        }
      " />
    <AssistantPanel v-if="assistantOpen" labelled-by="agent-title" @close="closeAssistant">
      <AgentPage
        compact
        :current-user-id="currentUser!.id"
        @close="closeAssistant"
        @navigate="emit('navigate', $event)"
      /> </AssistantPanel
  ></MarketplacePage>
</template>

<style scoped>
.catalog-summary {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  margin: var(--space-3) 0 0;
  padding-block: var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: color-mix(in srgb, var(--bg-surface) 94%, transparent);
}
.catalog-summary > div {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  padding-inline: var(--space-5);
}
.catalog-summary > div + div {
  border-left: 1px solid var(--border-default);
}
.catalog-summary dd {
  margin: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-section-heading);
  line-height: 1.2;
  font-weight: var(--font-weight-semibold);
}
.catalog-summary dt {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.data-products {
  /* The page frame supplies top spacing; catalogue rows keep their internal and bottom gaps. */
  display: grid;
  gap: var(--space-4);
  min-width: 0;
  padding-bottom: var(--space-6);
}
.data-products :deep(.marketplace-filter-bar) {
  padding: var(--space-3) var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.data-products :deep(.domain-search) {
  flex-basis: 100%;
  min-height: var(--space-7);
  padding-inline: 0;
  border: 0;
  border-bottom: 1px solid var(--border-subtle);
  border-radius: 0;
}
.catalog-toolbar,
.catalog-controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
}
.catalog-toolbar {
  justify-content: space-between;
}
.catalog-controls {
  margin-inline-start: auto;
}
.catalog-toolbar p,
.catalog-footer p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.catalog-group-switch {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) 0;
  border: 0;
  background: transparent;
  color: var(--fg-secondary);
  font: inherit;
  font-size: var(--font-size-caption);
  cursor: pointer;
}
.catalog-group-switch > span {
  display: inline-flex;
  align-items: center;
  width: var(--space-7);
  height: var(--space-5);
  padding: var(--space-1);
  border-radius: var(--radius-pill);
  background: var(--border-default);
}
.catalog-group-switch > span::before {
  width: var(--space-4);
  height: var(--space-4);
  border-radius: var(--radius-pill);
  background: var(--bg-surface);
  content: '';
}
.catalog-group-switch > .is-on {
  justify-content: end;
  background: var(--link-color);
}
.catalog-columns {
  position: relative;
}
.catalog-columns summary {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  cursor: pointer;
  list-style: none;
}
.catalog-columns summary::-webkit-details-marker {
  display: none;
}
.catalog-columns svg,
.catalog-family svg {
  width: var(--entity-icon-sm);
  height: var(--entity-icon-sm);
}
.catalog-columns fieldset {
  position: absolute;
  z-index: 20;
  right: 0;
  display: grid;
  gap: var(--space-2);
  width: max-content;
  margin: var(--space-2) 0 0;
  padding: var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);
}
.catalog-columns label {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding-block: var(--space-1);
  font-size: var(--font-size-small);
}
.data-products-table :deep(.marketplace-table) {
  min-width: 1140px;
  table-layout: fixed;
}
.catalog-table--extended :deep(.marketplace-table) {
  min-width: 1400px;
}
.catalog-col-domain {
  width: 16%;
}
.catalog-col-publication {
  width: 17%;
}
.catalog-col-status {
  width: 14%;
}
.catalog-col-quality {
  width: 12%;
}
.catalog-col-contract {
  /* Fit the longest contract label and keep any surplus space in product information. */
  width: calc(2 * var(--space-9) + var(--space-2));
}
.catalog-col-actions {
  width: calc(var(--space-8) + 2 * var(--space-4));
}
.catalog-table--extended .catalog-col-domain,
.catalog-table--extended .catalog-col-status {
  width: 12%;
}
.catalog-table--extended .catalog-col-publication {
  width: 14%;
}
.catalog-table--extended .catalog-col-quality {
  width: 10%;
}
.catalog-table--extended .catalog-col-type,
.catalog-table--extended .catalog-col-frequency {
  width: 9%;
}
.data-products-table .catalog-contract-heading {
  padding-inline: var(--space-3);
  text-align: right;
}
.data-products-table :deep(th) {
  height: auto;
  padding-block: var(--space-3);
  font-size: var(--font-size-badge);
}
.catalog-family th {
  background: var(--bg-subtle);
}
.catalog-family button {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  width: 100%;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.catalog-family span {
  color: var(--fg-secondary);
  font-weight: normal;
}
.catalog-family .is-collapsed {
  transform: rotate(-90deg);
}
.catalog-footer {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.catalog-footer :deep(.metadata-pagination) {
  min-height: 0;
  padding-top: 0;
}
.catalog-error {
  color: var(--status-danger);
}
.data-products-state {
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
/* Desktop pointer controls keep the compact reference density; narrow screens retain touch sizing. */
@media (min-width: 1101px) {
  .data-products :deep(.marketplace-filter-bar) {
    padding-block: var(--space-2);
  }
  .data-products :deep(.domain-search input) {
    min-height: var(--space-6);
    padding-block: var(--space-1);
  }
  .data-products :deep(.domain-search),
  .data-products :deep(.filter-dropdown__trigger),
  .data-products :deep(.marketplace-filter-bar__clear-all),
  .data-products :deep(.marketplace-filter-bar__additional > summary) {
    min-height: var(--space-6);
    padding-block: var(--space-1);
  }
}
@media (max-width: 1100px) {
  .catalog-summary {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    row-gap: var(--space-3);
  }
  .catalog-summary > div:nth-child(3) {
    border-left: 0;
  }
  .catalog-controls {
    width: 100%;
  }
}
@media (max-width: 680px) {
  .catalog-summary > div {
    flex-direction: column;
    align-items: start;
    gap: var(--space-1);
    padding-inline: var(--space-3);
  }
  .catalog-summary dd {
    font-size: var(--font-size-section-heading);
  }
  .catalog-family button {
    flex-wrap: wrap;
  }
}
</style>

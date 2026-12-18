<script setup lang="ts">
import { usePageHistory } from '../../composables/usePageHistory';
import { tagDisplayName } from '../tags/tagPresentation';
import MarketplaceFilterPanel from '../shared/MarketplaceFilterPanel.vue';
import MarketplacePage from '../shared/MarketplacePage.vue';
import searchArtwork from '../../assets/hero-search-calm.svg?no-inline';
import EntityIcon from '../shared/EntityIcon.vue';
import AppSelect from '../shared/AppSelect.vue';
import DomainFilterDropdown from '../shared/DomainFilterDropdown.vue';
import type { FilterOption } from '../shared/FilterDropdown.vue';
import RetryNotice from '../shared/RetryNotice.vue';
import { listDomains, type Domain } from '../../services/domains';
import { searchMarketplace, searchScopedSuggestions } from '../../services/catalogueSearch';
import MarketplaceSearchTypeahead from './MarketplaceSearchTypeahead.vue';
import { useSearchSuggestions } from '../../composables/useSearchSuggestions';
import { rememberViewRoute } from '../../composables/usePersistentViewState';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import DescriptionPreview from '../shared/DescriptionPreview.vue';
import { computed, onMounted, onUnmounted, reactive, ref, useId, watch } from 'vue';
import ClassificationCard from '../classification/ClassificationCard.vue';
import ClassificationBadge from '../classification/ClassificationBadge.vue';
import { useClassifications } from '../../composables/useClassifications';
import {
  getPropagationSummary,
  getClassifications,
  searchClassifiedEntities,
  type ClassificationResponse,
  classificationEntityLabels,
  type TargetReference,
  type ClassificationPropagationSummary,
} from '../../services/classifications';
import { ApiError, type User } from '../../services/auth';
import { getTag, type Tag } from '../../services/tags';
import {
  searchCategory,
  supportsSearchFilter,
  searchTypes,
  searchRouteSlugs,
  searchResultRoute,
  type SearchEntityType as CatalogueSearchType,
  type SearchFilterOption,
  type SearchResponse as CatalogueSearchResponse,
  type SearchResultItem as CatalogueSearchItem,
} from '../../services/search';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';

import type { ClassifiedResultItem } from '../../services/generated/classified_result_item';
import type { ClassificationDiscoveryPage } from '../../services/generated/classification_discovery_page';
import { cdeLabel, cdeCriticalityTone } from '../../services/criticalDataElements';
// Classification discovery reuses the complete search screen without changing ordinary Search inputs.
type SearchResultItem = CatalogueSearchItem | ClassifiedResultItem;
type SearchEntityType = CatalogueSearchType | ClassifiedResultItem['entity_type'];
type SearchResponse = CatalogueSearchResponse | ClassificationDiscoveryPage;
const pageHistory = usePageHistory();
const routeSlugs = { ...searchRouteSlugs, tag: searchCategory('tag').slug };
const props = defineProps<{ currentUser?: User; tagId?: number; classificationCode?: string }>();
// Scoped Tag and Classification pages share one full-width detail hero presentation.
const detailHeroFamily = computed(() =>
  props.classificationCode ? 'classification' : props.tagId ? 'tag' : undefined,
);
const classificationDefinition = ref<ClassificationResponse | null>(null);
const classificationState = reactive<{
  mode: 'effective' | 'direct';
  origin: 'all' | 'direct' | 'inherited';
  assetTypes: string[];
  sort: 'updated' | 'name-asc' | 'name-desc';
}>({ mode: 'effective', origin: 'all', assetTypes: [], sort: 'updated' });
const scopePath = computed(() =>
  props.classificationCode
    ? `classifications/${props.classificationCode}`
    : props.tagId
      ? `tags/${props.tagId}`
      : 'search',
);
function resultCount(type: SearchEntityType): number {
  // Optional Tag counts exist only in classification discovery; older Search responses remain valid.
  const counts: Partial<ClassificationDiscoveryPage['counts'] & CatalogueSearchResponse['counts']> =
    response.value?.counts ?? {};
  return counts[searchCategory(type).count] ?? 0;
}
function effectiveCode(item: SearchResultItem): string | undefined {
  // Every displayed effective decision is a server result, never reconstructed from direct labels.
  return 'effective_classification' in item
    ? item.effective_classification
    : resultClassification(item)?.effective_classification.code;
}
function classifiedItem(item: SearchResultItem): ClassifiedResultItem | null {
  // Narrow the generated response union for classification-specific explanation and criticality fields.
  return 'effective_classification' in item ? item : null;
}

// Tag discovery composes the existing search screen instead of copying its filters or rows.
const tag = ref<Tag | null>(null);
const tagMissing = ref(false);
const emit = defineEmits<{ navigate: [route: string] }>();

type TabValue = 'all' | SearchEntityType;
type SearchFilters = {
  domainIds: number[];
  applicationDomainIds: number[];
  sourceSystemIds: number[];
  statuses: string[];
  ownerIds: number[];
};

const PAGE_SIZE = 20;
// Ordinary and Tag discovery share registered categories; Classification retains its narrower API scope.
const entityOrder = computed<SearchEntityType[]>(() =>
  props.classificationCode
    ? ['data_asset', 'data_product', 'critical_data_element', 'tag']
    : searchTypes.filter((type) => !props.tagId || searchCategory(type).taggable),
);
const slugEntities = Object.fromEntries(
  Object.entries(routeSlugs).map(([entityType, slug]) => [slug, entityType]),
) as Record<string, SearchEntityType>;
const emptyFilters = (): SearchFilters => ({
  domainIds: [],
  applicationDomainIds: [],
  sourceSystemIds: [],
  statuses: [],
  ownerIds: [],
});

const query = ref('');
const searchInput = ref('');
const filters = reactive<SearchFilters>(emptyFilters());
const activeTab = ref<TabValue>('all');
const searchForm = ref<HTMLFormElement | null>(null);
const suggestionListId = `navigation-search-${useId()}`;
const suggestionFocus = ref(false);
const activeSuggestion = ref(-1);
const suggestionType = computed(() =>
  activeTab.value === 'all' || activeTab.value === 'tag' ? undefined : activeTab.value,
);
const suggestionSearch = useSearchSuggestions(
  searchInput,
  suggestionType,
  computed(() => suggestionFocus.value && !props.tagId && !props.classificationCode),
  (query, kind, signal) =>
    searchScopedSuggestions(query, kind, signal, {
      domainIds: [...filters.domainIds],
      applicationDomainIds: [...filters.applicationDomainIds],
    }),
);
// A changed Domain scope cancels pending suggestions before requesting the new context.
watch(
  () => [filters.domainIds, filters.applicationDomainIds],
  () => suggestionSearch.refresh(),
  { deep: true },
);
const suggestionsOpen = computed(() => suggestionFocus.value && suggestionSearch.eligible.value);
const scopeOptions = computed(() => [
  { value: 'all' as TabValue, label: 'All' },
  ...searchTypes.map((type) => ({
    value: type,
    label: searchCategory(type).label,
    entityType: type,
  })),
]);
watch([searchInput, activeTab], () => {
  activeSuggestion.value = -1;
});
function closeSuggestions() {
  // Dismiss pending suggestions when the reader leaves or submits this search.
  suggestionFocus.value = false;
  activeSuggestion.value = -1;
}
function chooseSuggestion(item: CatalogueSearchItem) {
  // Exact concept links are shared with grouped results and Discover suggestions.
  closeSuggestions();
  emit('navigate', searchResultRoute(item));
}
function searchKeydown(event: KeyboardEvent) {
  // Composition input stays with the text editor until committed.
  if (event.isComposing) return;
  const items = suggestionSearch.items.value;
  if (
    (event.key === 'ArrowDown' || event.key === 'ArrowUp') &&
    suggestionsOpen.value &&
    items.length
  ) {
    event.preventDefault();
    activeSuggestion.value =
      event.key === 'ArrowDown'
        ? (activeSuggestion.value + 1) % items.length
        : activeSuggestion.value <= 0
          ? items.length - 1
          : activeSuggestion.value - 1;
  } else if (event.key === 'Escape') {
    event.preventDefault();
    closeSuggestions();
  } else if (event.key === 'Enter' && suggestionsOpen.value && activeSuggestion.value >= 0) {
    event.preventDefault();
    const item = items[activeSuggestion.value];
    if (item) chooseSuggestion(item);
  }
}
function leaveSearch(event: FocusEvent) {
  // The scope picker teleports its menu; choosing an option still belongs to this search.
  const target = event.relatedTarget;
  if (target instanceof Element && target.closest('.app-select__menu')) return;
  if (!(target instanceof Node) || !searchForm.value?.contains(target)) closeSuggestions();
}
function outsideSearch(event: PointerEvent) {
  // Clicking non-focusable content also dismisses the suggestion panel.
  if (event.target instanceof Element && event.target.closest('.app-select__menu')) return;
  if (event.target instanceof Node && !searchForm.value?.contains(event.target)) closeSuggestions();
}

const selectedContentTypes = ref<SearchEntityType[]>([]);
const page = ref(1);
const response = ref<SearchResponse | null>(null);
const loading = ref(false);
const error = ref('');
const domainHierarchy = ref<Domain[] | null>(null);
const domainHierarchyLoading = ref(false);
const domainHierarchyError = ref('');
const applicationDomainFilterQuery = ref('');
const sourceFilterQuery = ref('');
const ownerFilterQuery = ref('');
const expanded = reactive({
  domains: true,
  applications: true,
  sources: true,
  statuses: true,
  owners: true,
});
const showMore = reactive({
  applications: false,
  sources: false,
  owners: false,
});
let activeRequest: AbortController | undefined;

const tabs = computed(() => {
  // People are discoverable catalogue records for every signed-in reader.
  const entries: TabValue[] = ['all', ...entityOrder.value];
  return entries.map((value) => ({
    value,
    label: value === 'all' ? 'All' : searchCategory(value).label,
    count: value === 'all' ? tabsTotal.value : resultCount(value),
  }));
});
const tabsTotal = computed(() => {
  const counts = response.value?.counts;
  if (!counts) return 0;
  return entityOrder.value.reduce((total, type) => total + resultCount(type), 0);
});
// Asset results may arrive before the exact counts and filter options.
const earlyResults = ref<SearchResponse['results'] | null>(null);
const currentResults = computed(() => earlyResults.value ?? response.value?.results ?? []);
// Only supported Tag result categories request confidentiality; ordinary search behavior stays unchanged.
function classificationTarget(item: SearchResultItem): TargetReference | null {
  const types = {
    data_asset: 'DATA_ASSET',
    data_product: 'DATA_PRODUCT',
    critical_data_element: 'CRITICAL_DATA_ELEMENT',
    tag: 'TAG',
  } as const;
  return item.entity_type in types
    ? { target_type: types[item.entity_type as keyof typeof types], target_id: item.id }
    : null;
}
const classificationBatch = useClassifications(() =>
  !props.tagId || !tag.value || !response.value
    ? []
    : [
        { target_type: 'TAG' as const, target_id: props.tagId },
        ...currentResults.value.flatMap((item) => {
          const target = classificationTarget(item);
          return target ? [target] : [];
        }),
      ],
);
const {
  items: classifications,
  loading: classificationsLoading,
  error: classificationsError,
} = classificationBatch;
const classificationCard = ref<InstanceType<typeof ClassificationCard> | null>(null);
const propagation = ref<ClassificationPropagationSummary | null>(null);
const propagationError = ref('');
let propagationRequest: AbortController | undefined;
async function refreshPropagation() {
  // Administrator-only exact reachability counts stay independent of optional search filters.
  if (!props.tagId || props.currentUser?.role !== 'admin') return;
  propagationRequest?.abort();
  const controller = new AbortController();
  propagationRequest = controller;
  propagation.value = null;
  propagationError.value = '';
  try {
    const result = await getPropagationSummary(
      { target_type: 'TAG', target_id: props.tagId },
      controller.signal,
    );
    if (!controller.signal.aborted) propagation.value = result;
  } catch (caught) {
    if (!controller.signal.aborted)
      propagationError.value =
        caught instanceof Error ? caught.message : 'Propagation summary unavailable.';
  }
}
async function classificationSaved() {
  // One write refreshes the Tag card, visible result badges and deduplicated propagation totals.
  await Promise.all([classificationBatch.reload(), refreshPropagation()]);
}
function resultClassification(item: SearchResultItem) {
  // The batch map is display-only; the backend supplies every effective level.
  const target = classificationTarget(item);
  return target
    ? classifications.value.get(`${target.target_type}:${target.target_id}`)
    : undefined;
}
const propagationGroups = computed(() =>
  Object.entries(classificationEntityLabels).filter(
    ([kind]) => (propagation.value?.counts_by_type[kind] ?? 0) > 0,
  ),
);
// Separators keep count labels readable without changing server totals.
const propagationBreakdown = computed(() =>
  propagationGroups.value
    .map(([kind, label]) => `${label}: ${propagation.value?.counts_by_type[kind]}`)
    .join(' · '),
);
const allSections = computed(() =>
  entityOrder.value
    .filter(
      (type) => !selectedContentTypes.value.length || selectedContentTypes.value.includes(type),
    )
    .map((type) => ({
      type,
      label: searchCategory(type).label,
      count: resultCount(type),
      results: currentResults.value.filter((item) => item.entity_type === type),
    }))
    .filter((section) => section.count > 0),
);
// A required presentation choice prevents new registered types from disappearing from grouped results.
const compactSections = computed(() =>
  allSections.value.filter((section) => searchCategory(section.type).presentation === 'compact'),
);
const rowSections = computed(() =>
  allSections.value.filter((section) => searchCategory(section.type).presentation === 'rows'),
);
const activeStatusOptions = computed(() =>
  activeTab.value === 'all' ||
  !supportsSearchFilter(activeTab.value, 'status', !!props.tagId || !!props.classificationCode)
    ? []
    : (response.value?.facets.statuses ?? []),
);
const selectedDomains = computed({
  get: () => filters.domainIds.map(String),
  set: (values: string[]) => {
    filters.domainIds = values.map(Number);
  },
});
const domainOptions = computed<FilterOption[]>(() => {
  const facets = response.value?.facets.domains ?? [];
  const byId = new Map((domainHierarchy.value ?? []).map((domain) => [domain.id, domain]));
  const options = new Map<number, FilterOption>(
    facets.map((facet) => [
      facet.id,
      { value: String(facet.id), label: facet.label, count: facet.count },
    ]),
  );
  // Bounded search facets own the counts; missing ancestors are context, not zero-count scopes.
  for (const id of options.keys()) {
    const parentId = byId.get(id)?.parent_domain_id;
    if (parentId == null) continue;
    const parent = byId.get(parentId);
    if (!parent) continue;
    options.get(id)!.parentValue = String(parentId);
    if (!options.has(parentId))
      options.set(parentId, { value: String(parentId), label: parent.name, disabled: true });
  }
  return [...options.values()].sort((left, right) => left.label.localeCompare(right.label));
});
async function loadDomainHierarchy() {
  domainHierarchyLoading.value = true;
  domainHierarchyError.value = '';
  try {
    domainHierarchy.value = await listDomains();
  } catch (caught) {
    domainHierarchyError.value =
      caught instanceof Error ? caught.message : 'Data Domain hierarchy could not be loaded.';
  } finally {
    domainHierarchyLoading.value = false;
  }
}
const applicationDomainOptions = computed(() =>
  response.value && 'application_domains' in response.value.facets
    ? (response.value.facets.application_domains ?? [])
    : [],
);
const visibleApplicationDomains = computed(() =>
  visibleFilterOptions(
    'applications',
    applicationDomainOptions.value,
    applicationDomainFilterQuery.value,
  ),
);
const supportsApplicationDomain = computed(
  () =>
    !props.tagId &&
    !props.classificationCode &&
    (activeTab.value === 'all' || supportsSearchFilter(activeTab.value, 'applicationDomain')),
);
const visibleSources = computed(() =>
  visibleFilterOptions(
    'sources',
    response.value?.facets.source_systems ?? [],
    sourceFilterQuery.value,
  ),
);
const visibleOwners = computed(() =>
  visibleFilterOptions('owners', response.value?.facets.owners ?? [], ownerFilterQuery.value),
);
const activeFilters = computed(
  () =>
    selectedContentTypes.value.length > 0 ||
    filters.domainIds.length > 0 ||
    filters.applicationDomainIds.length > 0 ||
    filters.sourceSystemIds.length > 0 ||
    filters.statuses.length > 0 ||
    filters.ownerIds.length > 0 ||
    (props.classificationCode &&
      (classificationState.mode !== 'effective' ||
        classificationState.origin !== 'all' ||
        classificationState.assetTypes.length > 0)),
);
const pageCount = computed(() => Math.max(1, Math.ceil((response.value?.total ?? 0) / PAGE_SIZE)));
const firstResultNumber = computed(() =>
  response.value?.total ? (page.value - 1) * PAGE_SIZE + 1 : 0,
);
const lastResultNumber = computed(() =>
  Math.min(page.value * PAGE_SIZE, response.value?.total ?? 0),
);
const supportsOwner = computed(
  () => activeTab.value === 'all' || supportsSearchFilter(activeTab.value, 'owner'),
);
const supportsDomain = computed(
  () =>
    activeTab.value === 'all' ||
    supportsSearchFilter(activeTab.value, 'domain', !!props.tagId || !!props.classificationCode),
);
watch(
  () => supportsDomain.value && !!response.value?.facets.domains.length,
  (needed) => {
    if (
      needed &&
      domainHierarchy.value === null &&
      !domainHierarchyLoading.value &&
      !domainHierarchyError.value
    )
      void loadDomainHierarchy();
  },
);
const supportsSourceSystem = computed(
  () => activeTab.value === 'all' || supportsSearchFilter(activeTab.value, 'sourceSystem'),
);

function filterOptions(options: SearchFilterOption[], text: string) {
  const normalized = text.trim().toLocaleLowerCase();
  return normalized
    ? options.filter((option) => option.label.toLocaleLowerCase().includes(normalized))
    : options;
}

function visibleFilterOptions(
  group: 'applications' | 'sources' | 'owners',
  options: SearchFilterOption[],
  text: string,
) {
  const matchingOptions = filterOptions(options, text);
  return text.trim() || showMore[group] ? matchingOptions : matchingOptions.slice(0, 5);
}

function searchLink(item: SearchResultItem, label = item.title) {
  emit('navigate', searchResultRoute(item));
  return label;
}

function statusTone(status: string | null | undefined): 'neutral' | 'success' | 'warning' {
  if (status && ['active', 'published', 'approved'].includes(status.toLocaleLowerCase()))
    return 'success';
  if (
    status &&
    ['design', 'build', 'ideation', 'draft', 'proposed'].includes(status.toLocaleLowerCase())
  )
    return 'warning';
  return 'neutral';
}

function displayStatus(status: string | null | undefined): string {
  if (!status) return '';
  return status
    .toLocaleLowerCase()
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (letter: string) => letter.toLocaleUpperCase());
}

function formatDate(value: string | null | undefined): string {
  if (!value) return '';
  return new Intl.DateTimeFormat('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  }).format(new Date(value));
}

function currentHashState() {
  const [path, rawQuery = ''] = window.location.hash.slice(1).split('?');
  const params = new URLSearchParams(rawQuery);
  const slug = params.get('type');
  const type = slug ? slugEntities[slug] : undefined;
  return {
    path,
    query: params.get('q') ?? '',
    tab: type ?? ('all' as TabValue),
    page:
      /^[1-9]\d*$/.test(params.get('page') ?? '') &&
      Number.isSafeInteger(Number(params.get('page')))
        ? Number(params.get('page'))
        : 1,
    contentTypes: params
      .getAll('content_types')
      .filter((value) =>
        entityOrder.value.includes(value as SearchEntityType),
      ) as SearchEntityType[],
    classification: {
      mode: params.get('mode') === 'direct' ? ('direct' as const) : ('effective' as const),
      origin: ['direct', 'inherited'].includes(params.get('classification_origin') ?? '')
        ? (params.get('classification_origin') as 'direct' | 'inherited')
        : ('all' as const),
      assetTypes: params.getAll('asset_types'),
      sort: ['name-asc', 'name-desc'].includes(params.get('sort') ?? '')
        ? (params.get('sort') as 'name-asc' | 'name-desc')
        : ('updated' as const),
    },
    filters: {
      domainIds: params.getAll('domain_ids').map(Number).filter(Number.isFinite),
      applicationDomainIds:
        props.tagId || props.classificationCode
          ? []
          : params.getAll('application_domain_ids').map(Number).filter(Number.isFinite),
      sourceSystemIds: params.getAll('source_system_ids').map(Number).filter(Number.isFinite),
      statuses: params.getAll('statuses'),
      ownerIds: params.getAll('owner_ids').map(Number).filter(Number.isFinite),
    },
  };
}

function applyRouteState() {
  const state = currentHashState();
  if (state.path !== scopePath.value) return;
  query.value = state.query.trim();
  searchInput.value = query.value;
  activeTab.value =
    state.tab === 'all' || entityOrder.value.includes(state.tab) ? state.tab : 'all';
  page.value = state.page;
  selectedContentTypes.value = state.contentTypes;
  Object.assign(filters, state.filters);
  Object.assign(classificationState, state.classification);
  rememberViewRoute(scopePath.value, routeHash().split('?')[1] ?? '');
  void loadResults();
}

function routeHash(): string {
  const params = new URLSearchParams();
  if (query.value) params.set('q', query.value);
  if (activeTab.value !== 'all') params.set('type', routeSlugs[activeTab.value]);
  if (page.value > 1) params.set('page', String(page.value));
  for (const type of selectedContentTypes.value) params.append('content_types', type);
  for (const id of filters.domainIds) params.append('domain_ids', String(id));
  for (const id of filters.applicationDomainIds)
    params.append('application_domain_ids', String(id));
  for (const id of filters.sourceSystemIds) params.append('source_system_ids', String(id));
  for (const status of filters.statuses) params.append('statuses', status);
  for (const id of filters.ownerIds) params.append('owner_ids', String(id));
  if (props.classificationCode) {
    params.set('mode', classificationState.mode);
    params.set('classification_origin', classificationState.origin);
    params.set('sort', classificationState.sort);
    for (const kind of classificationState.assetTypes) params.append('asset_types', kind);
  }
  const serialized = params.toString();
  return `#${scopePath.value}${serialized ? `?${serialized}` : ''}`;
}

function saveRouteState() {
  // The existing search URL remains authoritative for ancestor returns.
  lastBrowserRoute = routeHash();
  pageHistory.push(lastBrowserRoute);
  rememberViewRoute(scopePath.value, lastBrowserRoute.split('?')[1] ?? '');
  void loadResults();
}

async function loadResults() {
  activeRequest?.abort();
  earlyResults.value = null;
  if (!query.value && !props.tagId && !props.classificationCode) {
    response.value = null;
    loading.value = false;
    error.value = '';
    return;
  }

  const controller = new AbortController();
  activeRequest = controller;
  loading.value = true;
  error.value = '';
  try {
    if (props.tagId && !tag.value) {
      const definition = await getTag(props.tagId, controller.signal);
      if (controller.signal.aborted) return;
      tag.value = definition;
      void refreshPropagation();
    }
    let result: SearchResponse;
    if (props.classificationCode) {
      if (!classificationDefinition.value) {
        const definitions = await getClassifications(controller.signal);
        const code = props.classificationCode.replace(/-/g, '_').toUpperCase();
        const found = definitions.find((item) => item.code === code);
        if (!found) throw new ApiError('Classification not found.', 404);
        if (controller.signal.aborted) return;
        classificationDefinition.value = found;
      }
      const params = new URLSearchParams({
        search: query.value,
        mode: classificationState.mode,
        classification_origin: classificationState.origin,
        sort: classificationState.sort,
        offset: String((page.value - 1) * PAGE_SIZE),
        limit: String(PAGE_SIZE),
      });
      if (activeTab.value !== 'all') params.set('entity_type', activeTab.value);
      else for (const type of selectedContentTypes.value) params.append('content_types', type);
      for (const id of filters.domainIds) params.append('domain_ids', String(id));
      for (const id of filters.sourceSystemIds) params.append('source_system_ids', String(id));
      for (const id of filters.ownerIds) params.append('owner_ids', String(id));
      for (const kind of classificationState.assetTypes) params.append('asset_types', kind);
      result = await searchClassifiedEntities(props.classificationCode, params, controller.signal);
    } else {
      result = await searchMarketplace(
        {
          query: query.value,
          tagId: props.tagId,
          entityType:
            activeTab.value === 'all' ? undefined : (activeTab.value as CatalogueSearchType),
          contentTypes:
            activeTab.value === 'all'
              ? (selectedContentTypes.value as CatalogueSearchType[])
              : undefined,
          domainIds: filters.domainIds,
          applicationDomainIds: filters.applicationDomainIds,
          sourceSystemIds: filters.sourceSystemIds,
          statuses: filters.statuses,
          ownerIds: filters.ownerIds,
          offset: activeTab.value === 'all' ? undefined : (page.value - 1) * PAGE_SIZE,
          limit: activeTab.value === 'all' ? undefined : PAGE_SIZE,
          signal: controller.signal,
        },
        (firstPage) => {
          if (controller.signal.aborted || !firstPage.results.length) return;
          // Clear stale totals and facets before revealing the newly ranked Asset page.
          response.value = null;
          earlyResults.value = firstPage.results;
        },
      );
    }
    if (!controller.signal.aborted) {
      response.value = result;
      earlyResults.value = null;
    }
  } catch (caught) {
    if (!controller.signal.aborted) {
      tagMissing.value = caught instanceof ApiError && caught.status === 404;
      error.value =
        caught instanceof Error ? caught.message : 'Search results could not be loaded.';
    }
  } finally {
    if (!controller.signal.aborted) {
      loading.value = false;
    }
  }
}

function submitSearch() {
  closeSuggestions();
  query.value = searchInput.value.trim();
  page.value = 1;
  saveRouteState();
}

function selectTab(value: TabValue) {
  if (activeTab.value === value) return;
  activeTab.value = value;
  page.value = 1;
  selectedContentTypes.value = [];
  filters.statuses = [];
  // Scope changes clear only refinements unsupported by the registered destination family.
  if (!supportsDomain.value) filters.domainIds = [];
  if (value === 'all' || !supportsSourceSystem.value) filters.sourceSystemIds = [];
  if (!supportsOwner.value) filters.ownerIds = [];
  if (!supportsApplicationDomain.value) filters.applicationDomainIds = [];
  saveRouteState();
}

function applyFilters() {
  page.value = 1;
  saveRouteState();
}

function clearFilters() {
  // Clear sidebar choices while preserving the current search and table ordering.
  selectedContentTypes.value = [];
  if (props.tagId || props.classificationCode) activeTab.value = 'all';
  if (props.classificationCode)
    Object.assign(classificationState, {
      mode: 'effective',
      origin: 'all',
      assetTypes: [],
    });
  Object.assign(filters, emptyFilters());
  page.value = 1;
  saveRouteState();
}

function selectPage(nextPage: number) {
  if (nextPage < 1 || nextPage > pageCount.value || nextPage === page.value) return;
  page.value = nextPage;
  saveRouteState();
}

let lastBrowserRoute = '';
function readBrowserRoute() {
  // Back can deliver both popstate and hashchange for the same destination.
  if (lastBrowserRoute === window.location.hash) return;
  lastBrowserRoute = window.location.hash;
  applyRouteState();
}

onMounted(() => {
  readBrowserRoute();
  document.addEventListener('pointerdown', outsideSearch);
  window.addEventListener('popstate', readBrowserRoute);
  window.addEventListener('hashchange', readBrowserRoute);
});
onUnmounted(() => {
  document.removeEventListener('pointerdown', outsideSearch);
  propagationRequest?.abort();
  activeRequest?.abort();
  window.removeEventListener('popstate', readBrowserRoute);
  window.removeEventListener('hashchange', readBrowserRoute);
});

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() =>
  tabs.value.map((item) => ({
    id: item.value,
    label: item.label,
    count: response.value ? item.count : null,
    controlId: `search-content-${item.value}-tab`,
    panelId: 'search-content-panel',
    class: 'search-content-tab',
  })),
);
</script>

<template>
  <MarketplacePage
    as="div"
    class="search-results-page"
    :class="{
      'tag-detail-page': props.tagId || props.classificationCode,
      'classification-detail-page': props.classificationCode,
      'entity-color-surface': !detailHeroFamily,
    }"
    :hero-family="detailHeroFamily"
    :background="detailHeroFamily ? 'gradient' : 'image'"
    :image="detailHeroFamily ? undefined : searchArtwork"
    :artwork="detailHeroFamily ? undefined : 'calm'"
    :hero-class="['search-results-hero', { 'search-results-hero--detail': !!detailHeroFamily }]"
    :breadcrumbs="
      props.classificationCode
        ? [
            { label: 'Home', href: '#discover' },
            { label: 'Classifications', href: '#classifications' },
            { label: classificationDefinition?.name ?? 'Classification' },
          ]
        : props.tagId
          ? [
              { label: 'Home', href: '#discover' },
              { label: 'Tags', href: '#tags' },
              { label: tag?.name ?? 'Tag' },
            ]
          : [{ label: 'Home', href: '#discover' }, { label: 'Search' }]
    "
    ><template #header
      ><MarketplacePageHeader
        :entity-emphasis="props.classificationCode || props.tagId ? 'detail' : 'overview'"
        :entity-type="
          !props.classificationCode && !props.tagId && activeTab !== 'all' ? activeTab : undefined
        "
        :hero-family="detailHeroFamily"
        :embedded="!!detailHeroFamily"
        variant="banner"
        :show-brand-statement="false"
        ><template #identity
          ><div class="search-results-hero__main">
            <div class="search-results-hero__identity">
              <EntityIcon
                v-if="props.classificationCode || props.tagId"
                class="entity-hero-icon"
                :entity-type="props.classificationCode ? 'classification' : 'tag'"
                size="xl"
                variant="soft"
              />
              <div v-else class="search-results-hero__icon">
                <MarketplaceIcon name="search" />
              </div>
              <div>
                <template v-if="props.classificationCode">
                  <div class="tag-detail-title">
                    <h1>
                      {{
                        tagMissing
                          ? 'Classification not found'
                          : (classificationDefinition?.name ?? 'Loading classification…')
                      }}
                    </h1>
                    <ClassificationBadge
                      v-if="classificationDefinition"
                      :code="classificationDefinition.code"
                    />
                  </div>
                  <p v-if="classificationDefinition?.description">
                    {{ classificationDefinition.description }}
                  </p>
                  <p v-if="response && !loading && !error" class="tag-detail-count">
                    {{ tabsTotal }}
                    {{
                      classificationState.mode === 'effective'
                        ? tabsTotal === 1
                          ? 'entity effectively classified as'
                          : 'entities effectively classified as'
                        : tabsTotal === 1
                          ? 'direct assignment for'
                          : 'direct assignments for'
                    }}
                    {{ classificationDefinition?.name }}
                  </p>
                </template>
                <template v-else-if="props.tagId">
                  <div class="tag-detail-title">
                    <h1>{{ tagMissing ? 'Tag not found' : (tag?.name ?? 'Loading tag…') }}</h1>
                    <MarketplaceStatusBadge
                      v-if="tag"
                      :label="tag.is_active ? 'Active' : 'Inactive'"
                      :tone="tag.is_active ? 'success' : 'neutral'"
                    />
                  </div>
                  <p v-if="tag?.description">{{ tag.description }}</p>
                  <p v-if="response && !loading && !error" class="tag-detail-count">
                    {{ tabsTotal }} tagged items across Marketplace
                  </p>
                </template>
                <h1 v-else>Search results</h1>
                <p v-if="!props.tagId && !props.classificationCode && query">
                  Showing results for <strong>“{{ query }}”</strong>
                </p>
                <p v-else-if="!props.tagId && !props.classificationCode">
                  Search across the Marketplace.
                </p>
              </div>
            </div>
            <ClassificationCard
              v-if="tag && props.tagId"
              ref="classificationCard"
              class="tag-detail-classification"
              compact
              :target="{ target_type: 'TAG', target_id: props.tagId }"
              :entity-name="tagDisplayName(tag.name)"
              :result="classifications.get(`TAG:${props.tagId}`)"
              :loading="classificationsLoading"
              :error="classificationsError"
              :can-manage="currentUser?.role === 'admin'"
              @retry="classificationBatch.reload"
              @saved="classificationSaved"
            />
            <a
              v-if="props.classificationCode"
              class="view-all-link tag-detail-back"
              href="#classifications"
              @click.prevent="emit('navigate', 'classifications')"
              >← Back to classifications</a
            >
            <a
              v-else-if="props.tagId"
              class="view-all-link tag-detail-back"
              href="#search"
              @click.prevent="emit('navigate', 'search')"
              >← Back to search</a
            >
            <form
              v-else-if="!props.classificationCode"
              ref="searchForm"
              class="search-results-hero__search"
              @focusout="leaveSearch"
              role="search"
              @submit.prevent="submitSearch"
            >
              <AppSelect
                @focusin="closeSuggestions"
                id="navigation-search-scope"
                class="search-results-scope"
                label="Search scope"
                label-hidden
                size="compact"
                :model-value="activeTab"
                :options="scopeOptions"
                @update:model-value="selectTab"
              />
              <div class="search-results-input">
                <MarketplaceIcon name="search" />
                <input
                  v-model="searchInput"
                  type="search"
                  aria-label="Search the Marketplace"
                  maxlength="255"
                  autocomplete="off"
                  role="combobox"
                  aria-autocomplete="list"
                  :aria-controls="suggestionListId"
                  :aria-expanded="suggestionsOpen"
                  :aria-activedescendant="
                    suggestionsOpen && activeSuggestion >= 0
                      ? `${suggestionListId}-${activeSuggestion}`
                      : undefined
                  "
                  @focus="suggestionFocus = true"
                  @input="suggestionFocus = true"
                  @keydown="searchKeydown"
                  placeholder="Search data"
                />
              </div>
              <button class="button" type="submit">Search</button>
              <MarketplaceSearchTypeahead
                v-if="suggestionsOpen"
                :list-id="suggestionListId"
                :anchor="searchForm"
                :items="suggestionSearch.items.value"
                :loading="suggestionSearch.loading.value"
                :error="suggestionSearch.error.value"
                :active-index="activeSuggestion"
                @choose="chooseSuggestion"
                @all="submitSearch"
              />
            </form></div></template></MarketplacePageHeader></template
    ><!-- Scoped catalogue identities keep their text and controls inside the shared detail hero. -->
    <div v-if="props.tagId && tag && currentUser?.role === 'admin'">
      <div class="tag-classification-impact" aria-label="Current classification propagation">
        <template v-if="propagation">
          <span
            >Classification can reach {{ propagation.total }} linked
            {{ propagation.total === 1 ? 'entity' : 'entities' }}. {{ propagationBreakdown }}.
            Highest applicable classification still wins.</span
          >
        </template>
        <span v-else-if="propagationError" role="alert"
          >{{ propagationError }}
          <button class="classification-link" @click="refreshPropagation">
            Retry summary
          </button></span
        >
        <span v-else role="status">Loading classification propagation…</span>
        <button
          v-if="classifications.has(`TAG:${props.tagId}`)"
          class="classification-link"
          @click="classificationCard?.openManagement()"
        >
          Preview impact
        </button>
      </div>
    </div>
    <div class="search-results-body">
      <MarketplaceDetailLayout
        sidebar="filter"
        position="left"
        collapse="navigation"
        class="search-results-layout"
      >
        <MarketplaceFilterPanel
          :active-count="
            selectedContentTypes.length +
            filters.domainIds.length +
            filters.applicationDomainIds.length +
            filters.sourceSystemIds.length +
            filters.ownerIds.length +
            filters.statuses.length
          "
          class="search-filters"
          aria-label="Search filters"
          :clear-disabled="!activeFilters"
          @clear="clearFilters"
        >
          <section
            v-if="props.classificationCode"
            class="search-filter-group classification-discovery-controls"
          >
            <form role="search" @submit.prevent="submitSearch">
              <label class="marketplace-filter-panel__field" for="classification-entity-search"
                >Search by entity name</label
              >
              <div class="filter-search-input marketplace-filter-panel__search-control">
                <MarketplaceIcon name="search" /><input
                  id="classification-entity-search"
                  v-model="searchInput"
                  type="search"
                  maxlength="255"
                  placeholder="Search classified content…"
                />
              </div>
              <button class="classification-link" type="submit">Search</button>
            </form>
            <label class="marketplace-filter-panel__field" for="classification-mode"
              >Classification view</label
            >
            <select
              id="classification-mode"
              v-model="classificationState.mode"
              @change="applyFilters"
            >
              <option value="effective">Effective classification</option>
              <option value="direct">Direct assignments</option>
            </select>
            <p class="classification-caption">
              {{
                classificationState.mode === 'effective'
                  ? 'Only the highest applicable level determines membership.'
                  : 'Direct labels are shown even when inheritance raises the effective level.'
              }}
            </p>
            <label class="marketplace-filter-panel__field" for="classification-origin"
              >Effective source</label
            >
            <select
              id="classification-origin"
              v-model="classificationState.origin"
              @change="applyFilters"
            >
              <option value="all">All sources</option>
              <option value="direct">Direct contributes</option>
              <option value="inherited">Inherited contributes</option>
            </select>
            <label class="marketplace-filter-panel__field" for="classification-sort"
              >Sort results</label
            >
            <select
              id="classification-sort"
              v-model="classificationState.sort"
              @change="applyFilters"
            >
              <option value="updated">Recently updated</option>
              <option value="name-asc">Name (A–Z)</option>
              <option value="name-desc">Name (Z–A)</option>
            </select>
          </section>
          <section
            v-if="
              props.classificationCode &&
              response &&
              'asset_types' in response.facets &&
              response.facets.asset_types.length
            "
            class="search-filter-group"
          >
            <h3>Data Asset type</h3>
            <label
              v-for="kind in response.facets.asset_types"
              :key="kind.value"
              class="marketplace-filter-panel__option filter-checkbox-row"
              ><input
                v-model="classificationState.assetTypes"
                type="checkbox"
                :value="kind.value"
                @change="applyFilters"
              /><span>{{ kind.value }}</span
              ><span class="filter-count">({{ kind.count }})</span></label
            >
          </section>
          <section v-if="activeTab === 'all'" class="search-filter-group search-content-types">
            <h3>Content type</h3>
            <label
              v-for="type in entityOrder"
              :key="type"
              class="marketplace-filter-panel__option filter-checkbox-row"
            >
              <input
                v-model="selectedContentTypes"
                type="checkbox"
                :value="type"
                @change="applyFilters"
              />
              <span>{{ searchCategory(type).label }}</span>
              <span v-if="response" class="filter-count">({{ resultCount(type) }})</span>
            </label>
          </section>

          <section
            v-if="supportsDomain && response?.facets.domains.length"
            aria-label="Data Domain filters"
            class="search-filter-group"
          >
            <DomainFilterDropdown
              id="search-domain"
              v-model="selectedDomains"
              :options="domainOptions"
              :disabled="domainHierarchyLoading"
              @update:model-value="applyFilters"
            />
            <RetryNotice
              v-if="domainHierarchyError"
              :message="domainHierarchyError"
              :pending="domainHierarchyLoading"
              @retry="loadDomainHierarchy"
            />
          </section>

          <section
            v-if="
              supportsApplicationDomain &&
              (applicationDomainOptions.length || filters.applicationDomainIds.length)
            "
            aria-label="Application Domain filters"
            class="search-filter-group"
          >
            <button
              type="button"
              class="search-filter-group__toggle"
              :aria-expanded="expanded.applications"
              @click="expanded.applications = !expanded.applications"
            >
              <span>Application Domain</span
              ><MarketplaceIcon
                name="chevron"
                :class="{ 'is-collapsed': !expanded.applications }"
              />
            </button>
            <template v-if="expanded.applications">
              <label class="filter-search-input marketplace-filter-panel__search-control">
                <MarketplaceIcon name="search" />
                <input
                  v-model="applicationDomainFilterQuery"
                  type="search"
                  aria-label="Search Application Domains"
                  placeholder="Search Application Domains..."
                />
              </label>
              <label
                v-for="domain in visibleApplicationDomains"
                :key="domain.id"
                class="marketplace-filter-panel__option filter-checkbox-row"
              >
                <input
                  v-model="filters.applicationDomainIds"
                  type="checkbox"
                  :value="domain.id"
                  @change="applyFilters"
                />
                <span>{{ domain.label }}</span
                ><span class="filter-count">({{ domain.count }})</span>
              </label>
              <p v-if="!visibleApplicationDomains.length" class="filter-empty">
                No matching Application Domains.
              </p>
              <button
                v-if="applicationDomainOptions.length > 5 && !applicationDomainFilterQuery"
                type="button"
                class="filter-show-more"
                @click="showMore.applications = !showMore.applications"
              >
                {{ showMore.applications ? 'Show fewer' : 'Show more' }}
              </button>
            </template>
          </section>

          <section
            v-if="supportsSourceSystem && response?.facets.source_systems.length"
            class="search-filter-group"
          >
            <button
              type="button"
              class="search-filter-group__toggle"
              :aria-expanded="expanded.sources"
              @click="expanded.sources = !expanded.sources"
            >
              <span>Source system</span
              ><MarketplaceIcon name="chevron" :class="{ 'is-collapsed': !expanded.sources }" />
            </button>
            <template v-if="expanded.sources">
              <label class="filter-search-input marketplace-filter-panel__search-control">
                <MarketplaceIcon name="search" />
                <input
                  v-model="sourceFilterQuery"
                  type="search"
                  aria-label="Search source systems"
                  placeholder="Search source systems..."
                />
              </label>
              <label
                v-for="source in visibleSources"
                :key="source.id"
                class="marketplace-filter-panel__option filter-checkbox-row"
              >
                <input
                  v-model="filters.sourceSystemIds"
                  type="checkbox"
                  :value="source.id"
                  @change="applyFilters"
                />
                <span>{{ source.label }}</span
                ><span class="filter-count">({{ source.count }})</span>
              </label>
              <p v-if="!visibleSources.length" class="filter-empty">No matching source systems.</p>
              <button
                v-if="response.facets.source_systems.length > 5 && !sourceFilterQuery"
                type="button"
                class="filter-show-more"
                @click="showMore.sources = !showMore.sources"
              >
                {{ showMore.sources ? 'Show fewer' : 'Show more' }}
              </button>
            </template>
          </section>

          <section v-if="activeStatusOptions.length" class="search-filter-group">
            <button
              type="button"
              class="search-filter-group__toggle"
              :aria-expanded="expanded.statuses"
              @click="expanded.statuses = !expanded.statuses"
            >
              <span>Status</span
              ><MarketplaceIcon name="chevron" :class="{ 'is-collapsed': !expanded.statuses }" />
            </button>
            <div v-if="expanded.statuses">
              <label
                v-for="option in activeStatusOptions"
                :key="option.value"
                class="marketplace-filter-panel__option filter-checkbox-row"
              >
                <input
                  v-model="filters.statuses"
                  type="checkbox"
                  :value="option.value"
                  @change="applyFilters"
                />
                <span>{{ displayStatus(option.value) }}</span
                ><span class="filter-count">({{ option.count }})</span>
              </label>
            </div>
          </section>

          <section
            v-if="supportsOwner && response?.facets.owners.length"
            class="search-filter-group"
          >
            <button
              type="button"
              class="search-filter-group__toggle"
              :aria-expanded="expanded.owners"
              @click="expanded.owners = !expanded.owners"
            >
              <span>Owner</span
              ><MarketplaceIcon name="chevron" :class="{ 'is-collapsed': !expanded.owners }" />
            </button>
            <template v-if="expanded.owners">
              <label class="filter-search-input marketplace-filter-panel__search-control">
                <MarketplaceIcon name="search" />
                <input
                  v-model="ownerFilterQuery"
                  type="search"
                  aria-label="Search owners"
                  placeholder="Search users..."
                />
              </label>
              <label
                v-for="owner in visibleOwners"
                :key="owner.id"
                class="marketplace-filter-panel__option filter-checkbox-row"
              >
                <input
                  v-model="filters.ownerIds"
                  type="checkbox"
                  :value="owner.id"
                  @change="applyFilters"
                />
                <span>{{ owner.label }}</span
                ><span class="filter-count">({{ owner.count }})</span>
              </label>
              <p v-if="!visibleOwners.length" class="filter-empty">No matching owners.</p>
              <button
                v-if="response.facets.owners.length > 5 && !ownerFilterQuery"
                type="button"
                class="filter-show-more"
                @click="showMore.owners = !showMore.owners"
              >
                {{ showMore.owners ? 'Show fewer' : 'Show more' }}
              </button>
            </template>
          </section>
          <template #footer
            ><p v-if="response && !loading && !error">
              {{ response.total }} results in scope
            </p></template
          >
        </MarketplaceFilterPanel>

        <section
          class="search-results-content"
          aria-label="Search results"
          :aria-busy="loading && !earlyResults"
        >
          <!-- Search uses sidebar content filters; Tag and Classification catalogues retain their scoped navigation. -->
          <MarketplacePageNavigation
            v-if="props.tagId || props.classificationCode"
            scope="main"
            class="search-content-tabs"
            aria-label="Search result types"
            :items="pageNavigationItems"
            :active-id="activeTab"
            mode="tabs"
            @select="(id) => selectTab(id as Parameters<typeof selectTab>[0])"
          />
          <div
            id="search-content-panel"
            :role="props.tagId || props.classificationCode ? 'tabpanel' : undefined"
            :aria-labelledby="
              props.tagId || props.classificationCode
                ? `search-content-${activeTab}-tab`
                : undefined
            "
          >
            <div
              v-if="!query && !props.tagId && !props.classificationCode"
              class="search-empty-state marketplace-empty-panel"
            >
              <MarketplaceIcon name="search" />
              <h2 class="marketplace-empty-heading">Search the Marketplace</h2>
              <p class="marketplace-empty-description">
                Find data assets, data products, business terms, logical models, entities,
                attributes, business rules, domains, use cases and glossaries.
              </p>
            </div>
            <div v-else-if="error && !earlyResults" class="search-error" role="alert">
              {{
                tagMissing
                  ? props.classificationCode
                    ? 'Classification not found.'
                    : 'Tag not found.'
                  : error
              }}
              <button
                v-if="!tagMissing"
                class="button button-secondary"
                type="button"
                @click="loadResults"
              >
                Retry
              </button>
              <a v-else href="#discover" @click.prevent="emit('navigate', 'discover')"
                >Back to Marketplace</a
              >
            </div>
            <p
              v-else-if="
                loading && !earlyResults && (!response || props.tagId || props.classificationCode)
              "
              class="search-loading"
              role="status"
            >
              Loading search results...
            </p>
            <p
              v-else-if="loading && !earlyResults && response?.query !== query"
              class="search-loading"
              role="status"
            >
              Loading search results...
            </p>
            <template v-else-if="response && response.total === 0">
              <div class="search-empty-state marketplace-empty-panel">
                <h2 class="marketplace-empty-heading" v-if="props.classificationCode">
                  {{
                    activeFilters || query || activeTab !== 'all'
                      ? 'No matching items. Try adjusting your filters.'
                      : 'No accessible entities have this classification.'
                  }}
                </h2>
                <h2 class="marketplace-empty-heading" v-else-if="props.tagId">
                  {{
                    activeFilters || activeTab !== 'all'
                      ? 'No matching items. Try adjusting your filters.'
                      : 'No accessible items are associated with this tag.'
                  }}
                </h2>
                <h2 class="marketplace-empty-heading" v-else>No results for “{{ query }}”</h2>
                <p class="marketplace-empty-description" v-if="!props.tagId">
                  Try a different search term or remove some filters.
                </p>
                <button
                  v-if="activeFilters"
                  type="button"
                  class="button button-secondary"
                  @click="clearFilters"
                >
                  Clear all
                </button>
              </div>
            </template>
            <template v-else-if="response || earlyResults">
              <div class="search-results__status" role="status">
                <template v-if="earlyResults">
                  <span>{{ error || 'Loading result counts and filters…' }}</span>
                  <button
                    v-if="error"
                    class="button button-secondary"
                    type="button"
                    @click="loadResults"
                  >
                    Retry
                  </button>
                </template>
                <span v-else-if="response && activeTab === 'all'"
                  >{{ response.total }}
                  {{
                    props.classificationCode
                      ? classificationState.mode === 'effective'
                        ? response.total === 1
                          ? 'effectively classified entity'
                          : 'effectively classified entities'
                        : response.total === 1
                          ? 'direct assignment'
                          : 'direct assignments'
                      : props.tagId
                        ? 'tagged items'
                        : 'matching results'
                  }}</span
                >
                <span v-else-if="response"
                  >Showing {{ firstResultNumber }}–{{ lastResultNumber }} of
                  {{ response.total }} results</span
                >
                <span v-if="loading && !earlyResults" class="search-refreshing"
                  >Updating results...</span
                >
              </div>

              <template v-if="activeTab === 'all'">
                <section
                  v-for="section in rowSections"
                  :key="section.type"
                  class="search-result-section"
                >
                  <header class="search-result-section__header">
                    <h2>
                      {{ section.label }} <span>({{ section.count }})</span>
                    </h2>
                    <button type="button" class="view-all-link" @click="selectTab(section.type)">
                      View all
                    </button>
                  </header>
                  <article
                    v-for="item in section.results"
                    :key="`${item.entity_type}-${item.id}`"
                    class="universal-result-row"
                    :data-entity-type="item.entity_type"
                  >
                    <EntityIcon
                      class="universal-result-icon"
                      :entity-type="item.entity_type"
                      :asset-type="item.entity_subtype"
                      size="md"
                      variant="soft"
                    />
                    <div class="universal-result-primary">
                      <a
                        :href="`#${searchResultRoute(item)}`"
                        class="universal-result-title"
                        @click.prevent="searchLink(item)"
                        >{{ item.title }}</a
                      >
                      <span
                        v-if="item.subtitle && item.entity_type !== 'business_term'"
                        class="universal-result-subtitle"
                        :title="item.subtitle"
                        >{{ item.subtitle }}</span
                      >
                    </div>
                    <div
                      v-if="item.entity_type === 'data_asset'"
                      class="universal-asset-description"
                    >
                      <DescriptionPreview :text="item.description" />
                    </div>
                    <p v-else class="universal-result-description">{{ item.description }}</p>
                    <span class="universal-result-context">{{
                      item.entity_type === 'business_term' && !props.tagId
                        ? item.subtitle
                        : (item.source_system_name ?? item.domain_name ?? '')
                    }}</span>
                    <span class="search-result-badges">
                      <ClassificationBadge
                        linked
                        v-if="(props.tagId || props.classificationCode) && effectiveCode(item)"
                        :code="effectiveCode(item)!"
                        :result="resultClassification(item)"
                        :target="classificationTarget(item)"
                      />
                      <span
                        v-else-if="props.tagId && classificationTarget(item)"
                        class="classification-caption"
                        >{{ classificationsLoading ? 'Loading…' : 'Unavailable' }}</span
                      >
                      <MarketplaceStatusBadge
                        v-if="props.classificationCode && classifiedItem(item)?.criticality"
                        class="classification-criticality"
                        :aria-label="`Criticality: ${cdeLabel(classifiedItem(item)!.criticality!)}`"
                        :label="cdeLabel(classifiedItem(item)!.criticality!)"
                        :tone="cdeCriticalityTone(classifiedItem(item)!.criticality!)"
                      />
                      <MarketplaceStatusBadge
                        v-if="item.status"
                        :label="displayStatus(item.status)"
                        :tone="statusTone(item.status)"
                      />
                    </span>
                    <span class="universal-result-date">{{ formatDate(item.updated_at) }}</span>
                    <a
                      :href="`#${searchResultRoute(item)}`"
                      class="universal-result-arrow"
                      :aria-label="`Open ${item.title}`"
                      @click.prevent="searchLink(item, '')"
                      ><MarketplaceIcon name="arrow"
                    /></a>
                  </article>
                </section>

                <div v-if="compactSections.length" class="compact-results-grid">
                  <section
                    v-for="section in compactSections"
                    :key="section.type"
                    class="compact-result-card"
                  >
                    <header class="compact-result-card__header">
                      <h2>{{ section.label }} ({{ section.count }})</h2>
                      <button type="button" class="view-all-link" @click="selectTab(section.type)">
                        View all
                      </button>
                    </header>
                    <a
                      v-for="item in section.results"
                      :key="`${item.entity_type}-${item.id}`"
                      :href="`#${searchResultRoute(item)}`"
                      class="compact-result-item"
                      @click.prevent="searchLink(item)"
                    >
                      <span class="compact-result-item__icon"
                        ><EntityIcon
                          :entity-type="item.entity_type"
                          :asset-type="item.entity_subtype"
                          size="sm"
                      /></span>
                      <span class="compact-result-item__content">
                        <strong>{{ item.title }}</strong>
                        <span>{{ item.description || item.domain_name || item.subtitle }}</span>
                        <small v-if="props.tagId" class="compact-result-item__metadata">
                          <span v-if="item.domain_name">{{ item.domain_name }}</span>
                          <MarketplaceStatusBadge
                            v-if="item.status"
                            :label="displayStatus(item.status)"
                            :tone="statusTone(item.status)"
                          />
                          <time v-if="item.updated_at" :datetime="item.updated_at">{{
                            formatDate(item.updated_at)
                          }}</time>
                        </small>
                      </span>
                      <MarketplaceIcon name="arrow" />
                    </a>
                    <p v-if="!section.results.length" class="compact-result-empty">
                      No matching results.
                    </p>
                  </section>
                </div>
              </template>

              <template v-else>
                <section class="search-result-section search-result-section--paged">
                  <h2 class="sr-only">{{ searchCategory(activeTab).label }}</h2>
                  <article
                    v-for="item in currentResults"
                    :key="`${item.entity_type}-${item.id}`"
                    class="universal-result-row"
                    :data-entity-type="item.entity_type"
                  >
                    <EntityIcon
                      class="universal-result-icon"
                      :entity-type="item.entity_type"
                      :asset-type="item.entity_subtype"
                      size="md"
                      variant="soft"
                    />
                    <div class="universal-result-primary">
                      <a
                        :href="`#${searchResultRoute(item)}`"
                        class="universal-result-title"
                        @click.prevent="searchLink(item)"
                        >{{ item.title }}</a
                      >
                      <span
                        v-if="item.subtitle && item.entity_type !== 'business_term'"
                        class="universal-result-subtitle"
                        :title="item.subtitle"
                        >{{ item.subtitle }}</span
                      >
                    </div>
                    <div
                      v-if="item.entity_type === 'data_asset'"
                      class="universal-asset-description"
                    >
                      <DescriptionPreview :text="item.description" />
                    </div>
                    <p v-else class="universal-result-description">{{ item.description }}</p>
                    <span class="universal-result-context">{{
                      item.entity_type === 'business_term' && !props.tagId
                        ? item.subtitle
                        : (item.source_system_name ?? item.domain_name ?? '')
                    }}</span>
                    <span class="search-result-badges">
                      <ClassificationBadge
                        linked
                        v-if="(props.tagId || props.classificationCode) && effectiveCode(item)"
                        :code="effectiveCode(item)!"
                        :result="resultClassification(item)"
                        :target="classificationTarget(item)"
                      />
                      <span
                        v-else-if="props.tagId && classificationTarget(item)"
                        class="classification-caption"
                        >{{ classificationsLoading ? 'Loading…' : 'Unavailable' }}</span
                      >
                      <MarketplaceStatusBadge
                        v-if="props.classificationCode && classifiedItem(item)?.criticality"
                        class="classification-criticality"
                        :aria-label="`Criticality: ${cdeLabel(classifiedItem(item)!.criticality!)}`"
                        :label="cdeLabel(classifiedItem(item)!.criticality!)"
                        :tone="cdeCriticalityTone(classifiedItem(item)!.criticality!)"
                      />
                      <MarketplaceStatusBadge
                        v-if="item.status"
                        :label="displayStatus(item.status)"
                        :tone="statusTone(item.status)"
                      />
                    </span>
                    <span class="universal-result-date">{{ formatDate(item.updated_at) }}</span>
                    <a
                      :href="`#${searchResultRoute(item)}`"
                      class="universal-result-arrow"
                      :aria-label="`Open ${item.title}`"
                      @click.prevent="searchLink(item, '')"
                      ><MarketplaceIcon name="arrow"
                    /></a>
                  </article>
                </section>
                <nav
                  v-if="pageCount > 1"
                  class="search-pagination"
                  aria-label="Search result pages"
                >
                  <button
                    type="button"
                    aria-label="Previous page"
                    :disabled="page === 1"
                    @click="selectPage(page - 1)"
                  >
                    ‹
                  </button>
                  <span>Page {{ page }} of {{ pageCount }}</span>
                  <button
                    type="button"
                    aria-label="Next page"
                    :disabled="page === pageCount"
                    @click="selectPage(page + 1)"
                  >
                    ›
                  </button>
                </nav>
              </template>
            </template>
          </div>
        </section>
      </MarketplaceDetailLayout>
    </div></MarketplacePage
  >
</template>

<style scoped>
.classification-discovery-controls {
  display: grid;
  gap: var(--space-2);
}
.classification-discovery-controls label {
  line-height: var(--line-height-heading);
}
.classification-discovery-controls form {
  display: grid;
  gap: var(--space-2);
}
.classification-discovery-controls select {
  width: 100%;
  min-height: var(--form-control-height);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  padding: var(--space-2);
  color: var(--fg-primary);
  background: var(--bg-surface);
  font: inherit;
}

.tag-detail-classification {
  flex: 0 1 auto;
  width: var(--tag-dialog-width);
  max-width: 100%;
  min-width: 0;
}
.tag-classification-impact {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
  padding: var(--space-3) var(--space-4);
  background: var(--bg-subtle);
  border-radius: var(--radius-md);
  font-size: var(--font-size-caption);
  color: var(--link-color);
}
.search-result-badges {
  display: flex;
  gap: var(--space-1);
  flex-wrap: wrap;
  align-items: center;
}

.search-results-page {
  min-width: 0;
  color: var(--fg-primary);
}
/* Cross-catalogue discovery uses the workspace accent with the shared overview gradient. */
.search-results-page:not(.tag-detail-page) {
  --entity-accent-color: var(--link-color);
}
/* Scoped identities reserve the same compact height as Asset and Product details. */
.search-results-hero--detail .search-results-hero__main {
  min-height: var(--entity-hero-compact-height);
}
/* Scoped metadata and return links stay inside the shared hero without a second frame. */
.search-results-hero--detail :deep(.marketplace-page-header) {
  padding-block: 0;
  margin-bottom: 0;
}
.search-results-hero__inner {
  padding-block: var(--space-3) var(--space-4);
}
.search-results-hero__main {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-6);
  min-height: 84px;
}
.search-results-hero__identity {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-4);
}
.search-results-hero__icon {
  display: grid;
  width: var(--entity-hero-icon-size);
  height: var(--entity-hero-icon-size);
  flex: 0 0 auto;
  place-items: center;
  border: 1px solid var(--hero-border);
  border-radius: var(--radius-card);
  background: var(--hero-selected);
  color: var(--link-color);
}
.search-results-hero__icon :deep(.icon) {
  width: var(--entity-icon-xl);
  height: var(--entity-icon-xl);
}
.search-results-page:not(.tag-detail-page) .search-results-hero__main {
  min-height: 0;
  align-items: flex-start;
}
.search-results-page:not(.tag-detail-page) .search-results-hero__identity {
  align-items: flex-start;
  gap: var(--layout-section-gap);
}
.search-results-hero h1 {
  margin: 0;
  color: var(--hero-heading);
  font-size: var(--font-size-page-title);
  line-height: var(--line-height-page-title);
}
.search-results-hero p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
}
.search-results-hero p strong {
  color: var(--link-color);
}
.search-results-hero__search {
  display: flex;
  position: relative;
  width: min(100%, var(--typeahead-width));
  flex: 0 1 var(--typeahead-width);
  align-items: center;
  gap: var(--space-2);
}
.search-results-scope {
  min-width: 0;
  flex: 0 1 35%;
}
.search-results-hero__search :deep(.marketplace-typeahead) {
  width: 100%;
  max-width: 100%;
}
.search-results-input {
  position: relative;
  display: flex;
  min-width: 0;
  flex: 1;
  align-items: center;
}
.search-results-input :deep(.icon) {
  position: absolute;
  left: var(--space-3);
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  color: var(--fg-secondary);
  pointer-events: none;
}
.search-results-input input {
  width: 100%;
  min-width: 0;
  min-height: 40px;
  /* Reserve space for the leading icon without wasting the same space after the query. */
  padding-block: var(--space-2);
  padding-inline: calc(var(--space-3) + var(--icon-size-control) + var(--space-2)) var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-control);
  text-overflow: ellipsis;
}
.search-results-input input::placeholder {
  color: var(--fg-secondary);
  opacity: 1;
}
.search-results-input input:focus {
  border-color: var(--focus-ring);
  outline: var(--focus-width) solid var(--focus-ring-soft);
  outline-offset: var(--focus-offset);
}
.search-results-hero__search > .button {
  min-height: 40px;
  padding: var(--space-2) var(--space-4);
}
.search-results-body {
  padding-bottom: var(--space-8);
}

.tag-detail-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-3);
}
.tag-detail-count {
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.tag-detail-back {
  flex: none;
}
.search-results-layout {
  padding-top: var(--space-3);
}

.view-all-link {
  min-height: 32px;
  padding: var(--space-1) 0;
  border: 0;
  background: transparent;
  color: var(--link-color);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
  cursor: pointer;
}

.search-filter-group h3 {
  margin: 0 0 var(--space-2);
}
.search-filter-group__toggle {
  display: flex;
  width: 100%;
  min-height: 24px;
  align-items: center;
  justify-content: space-between;
  padding: 0;
  border: 0;
  background: transparent;

  font: inherit;

  text-align: left;
  cursor: pointer;
}
.search-filter-group__toggle :deep(.icon) {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  transition: transform var(--motion) ease;
}
.search-filter-group__toggle :deep(.icon.is-collapsed) {
  transform: rotate(-90deg);
}

.filter-checkbox-row {
  display: grid;
  min-height: 25px;
  grid-template-columns: 16px minmax(0, 1fr) auto;
  gap: var(--space-2);
  align-items: center;

  cursor: pointer;
}
.filter-checkbox-row input {
  width: 15px;
  height: 15px;
  margin: 0;
  accent-color: var(--link-color);
}
.filter-count {
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
}
.filter-show-more {
  min-height: 28px;
  padding: var(--space-1) 0;
  border: 0;
  background: transparent;
  color: var(--link-color);
  font-size: var(--font-size-caption);
  text-align: left;
  cursor: pointer;
}
.filter-empty,
.compact-result-empty {
  margin: var(--space-2) 0 0;
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.search-results-content {
  min-width: 0;
}
.search-results__status {
  display: flex;
  min-height: 28px;
  align-items: center;
  justify-content: space-between;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.search-refreshing {
  color: var(--fg-muted);
}
.search-result-section {
  margin-bottom: var(--space-3);
  overflow: hidden;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.search-result-section__header {
  display: flex;
  min-height: 38px;
  align-items: center;
  justify-content: space-between;
  padding: 0 var(--space-4);
}
.search-result-section__header h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-control);
}
.search-result-section__header h2 span {
  font-weight: 600;
}
.universal-result-row {
  display: grid;
  min-height: 52px;
  grid-template-columns:
    42px minmax(120px, 1.15fr) minmax(130px, 1.6fr) minmax(75px, 0.7fr)
    auto minmax(70px, 0.65fr) 24px;
  gap: var(--space-2);
  align-items: center;
  padding: var(--space-1) var(--space-3);
  border-top: 1px solid var(--border-subtle);
}
.universal-result-row:hover {
  background: var(--bg-hover);
}
.universal-result-icon {
  display: grid;
  width: 36px;
  height: 36px;
  place-items: center;
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  color: var(--link-color);
}
.universal-result-icon :deep(.icon) {
  width: 19px;
  height: 19px;
}
.universal-result-primary,
.universal-result-description {
  min-width: 0;
}
.universal-asset-description {
  min-width: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  line-height: var(--line-height-body);
}
.universal-result-title {
  display: block;
  overflow: hidden;
  color: var(--fg-heading);
  font-size: var(--font-size-caption);
  font-weight: 700;
  text-decoration: none;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.universal-result-title:hover {
  color: var(--link-color);
  text-decoration: underline;
}
.universal-result-subtitle {
  display: block;
  margin-top: 2px;
  overflow: hidden;
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.universal-result-description {
  max-width: var(--layout-prose-measure);
  display: -webkit-box;
  overflow: hidden;
  margin: 0;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  line-height: 1.35;
}
/* Logical parent context and Rule versions must stay readable when names occupy several lines. */
.universal-result-row[data-entity-type^='logical_'] .universal-result-subtitle,
.universal-result-row[data-entity-type='business_rule'] .universal-result-subtitle {
  overflow-wrap: anywhere;
  white-space: normal;
}
.universal-result-context,
.universal-result-date {
  overflow: hidden;
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.universal-result-arrow {
  display: grid;
  min-height: 30px;
  place-items: center;
  color: var(--link-color);
}
.universal-result-arrow :deep(.icon) {
  width: 18px;
  height: 18px;
}
.tag-detail-page .compact-results-grid {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}
.compact-results-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-2);
}
.compact-result-card {
  min-width: 0;
  overflow: hidden;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.compact-result-card__header {
  display: flex;
  min-height: 38px;
  align-items: center;
  justify-content: space-between;
  padding: 0 var(--space-3);
}
.compact-result-card__header h2 {
  overflow: hidden;
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-control);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.compact-result-item {
  display: grid;
  min-height: 48px;
  grid-template-columns: 32px minmax(0, 1fr) 18px;
  gap: var(--space-2);
  align-items: center;
  padding: var(--space-2) var(--space-3);
  border-top: 1px solid var(--border-subtle);
  color: inherit;
  text-decoration: none;
}
.compact-result-item:hover {
  background: var(--bg-hover);
}
.compact-result-item__icon {
  display: grid;
  width: 32px;
  height: 32px;
  place-items: center;
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  color: var(--link-color);
}
.compact-result-item__icon :deep(.icon) {
  width: 18px;
  height: 18px;
}
.compact-result-item__content {
  min-width: 0;
}
.compact-result-item__content strong {
  display: block;
  overflow: hidden;
  color: var(--fg-heading);
  font-size: var(--font-size-caption);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.compact-result-item__content > span {
  display: -webkit-box;
  overflow: hidden;
  margin-top: 2px;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
.compact-result-item__metadata {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  margin-top: var(--space-1);
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.compact-result-item > :last-child {
  width: 16px;
  height: 16px;
  color: var(--link-color);
}

.search-empty-state > :deep(.icon) {
  width: 38px;
  height: 38px;
  color: var(--link-color);
}
.search-empty-state h2 {
  margin: 0;
}
.search-empty-state p {
  max-width: 560px;
  margin: 0;
  color: var(--fg-secondary);
}
.search-error {
  padding: var(--space-4);
  border: 1px solid var(--status-danger);
  border-radius: var(--radius-card);
  color: var(--status-danger);
}
.search-loading {
  padding: var(--space-4);
  color: var(--fg-secondary);
}
.search-pagination {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-3);
  margin: var(--space-4) 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.search-pagination button {
  display: grid;
  width: 36px;
  min-height: 36px;
  place-items: center;
  padding: 0;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-size: 22px;
}
.search-pagination button:disabled {
  color: var(--fg-secondary);
  cursor: default;
}

@media (max-width: 1100px) {
  .compact-results-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .universal-result-row {
    grid-template-columns:
      40px minmax(120px, 1.3fr) minmax(120px, 1.5fr) minmax(70px, 0.7fr)
      auto 24px;
  }
  .universal-result-date {
    display: none;
  }
}

@media (max-width: 900px) {
  .search-results-page:not(.tag-detail-page) .search-results-hero__main {
    padding-block: 0;
  }
  .search-results-page:not(.tag-detail-page) .search-results-hero__identity {
    gap: var(--space-4);
  }
  .search-results-hero__main {
    align-items: flex-start;
    flex-direction: column;
    gap: var(--space-3);
    padding-block: var(--space-3);
  }
  .search-results-hero__search {
    width: 100%;
    flex-basis: auto;
  }
}

@media (max-width: 720px) {
  /* The Search identity follows the same narrow-screen title scale as the other catalogue heroes. */
  .search-results-hero h1 {
    font-size: var(--font-size-section-heading);
  }
}

@media (max-width: 620px) {
  /* The scope remains usable without squeezing the query and submit button on phones. */
  .search-results-hero__search {
    flex-wrap: wrap;
  }
  .search-results-scope {
    flex-basis: 100%;
  }

  .tag-detail-page .compact-results-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .search-results-hero__identity {
    gap: var(--space-3);
  }
  .tag-detail-page .search-results-hero h1 {
    font-size: var(--font-size-section-title);
  }

  .compact-results-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .universal-result-row {
    grid-template-columns: 38px minmax(0, 1fr) 22px;
    gap: var(--space-2);
  }
  .universal-result-description,
  .universal-result-context,
  .universal-result-date,
  .universal-result-row :deep(.marketplace-status-badge) {
    display: none;
  }
  /* Rule lifecycle and governing Domain remain available while comparing results on a phone. */
  .universal-result-row[data-entity-type='business_rule'] .universal-result-context {
    display: block;
    grid-column: 2;
    grid-row: 2;
  }
  .universal-result-row[data-entity-type='business_rule'] .search-result-badges {
    grid-column: 2;
    grid-row: 3;
  }
  .universal-result-row[data-entity-type='business_rule'] :deep(.marketplace-status-badge) {
    display: inline-flex;
  }
  .universal-result-row[data-entity-type='business_rule'] .universal-result-arrow {
    grid-column: 3;
    grid-row: 1;
  }
  .classification-detail-page .universal-result-row :deep(.classification-criticality) {
    display: inline-flex;
  }
  .tag-detail-page .search-result-badges {
    grid-column: 2;
    grid-row: 2;
    min-width: 0;
  }
  .tag-detail-page .universal-result-arrow {
    grid-column: 3;
    grid-row: 1;
  }
  .search-result-section__header {
    padding-inline: var(--space-3);
  }
}
</style>

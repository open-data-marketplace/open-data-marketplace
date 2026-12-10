<script setup lang="ts">
import { tagDisplayName } from '../tags/tagPresentation';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import MarketplaceFilterPanel from '../shared/MarketplaceFilterPanel.vue';
import MarketplacePage from '../shared/MarketplacePage.vue';
import { listCDEs, type CDE } from '../../services/criticalDataElements';
import type { User } from '../../services/auth';
import GlossaryOverview from '../business_glossary/GlossaryOverview.vue';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import type { Domain } from '../../services/domains';
import { listDomains } from '../../services/domains';
import {
  listBusinessTerms,
  listBusinessTermsForGlossary,
  type BusinessTerm,
} from '../../services/businessTerms';
import { listGlossaries, type Glossary } from '../../services/glossaries';
import { listTags, type Tag } from '../../services/tags';
import { entityVisualTokens } from '../shared/entityVisuals';
import EntityIcon from '../shared/EntityIcon.vue';
import AppSelect from '../shared/AppSelect.vue';
import DomainFilterDropdown from '../shared/DomainFilterDropdown.vue';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import FilterDropdown, { type FilterOption } from '../shared/FilterDropdown.vue';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import MarketplacePrimaryAction from '../shared/MarketplacePrimaryAction.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import BusinessTermStatusBadge from './BusinessTermStatusBadge.vue';

const layerVisuals = entityVisualTokens('business_layer');
const props = defineProps<{
  businessLayer?: boolean;
  currentUser?: User;
  embedded?: boolean;
  domainId?: number;
}>();
// Collections are the Business layer's entry view; the Business Terms catalogue stays on its terms.
const collectionTab = ref(props.businessLayer === true);
const creatingCollection = ref(false);
// Keep the hero action connected to the mounted catalogue's existing creation workflow.
const collectionCatalogue = ref<InstanceType<typeof GlossaryOverview> | null>(null);
const selectedKind = ref('');
const cdes = ref<CDE[]>([]);
const designationsReady = ref(false);
const designationError = ref('');
const tagsError = ref('');
const tagsReady = ref(false);
let designationRead: AbortController | undefined;
let tagsRead: AbortController | undefined;
let termRead: AbortController | undefined;
let filteredTermRead: AbortController | undefined;
const selectedCDE = ref('');
const cdeOptions = [
  { value: '', label: 'All designations' },
  { value: 'yes', label: 'Has CDE designation' },
];
const termCDEs = computed(() => {
  const result = new Map<number, CDE[]>();
  for (const cde of cdes.value)
    result.set(cde.business_term_id, [...(result.get(cde.business_term_id) ?? []), cde]);
  return result;
});
async function loadDesignations(signal: AbortSignal): Promise<CDE[]> {
  // Only designations this reader may see contribute to filters and links.
  const items: CDE[] = [];
  for (let offset = 0; ; offset += 100) {
    signal.throwIfAborted();
    const page = await listCDEs(
      new URLSearchParams({ offset: String(offset), limit: '100' }),
      signal,
    );
    items.push(...page.items);
    if (items.length >= page.total) return items;
    if (!page.items.length)
      throw new Error('Critical Data Element relationships could not be loaded.');
  }
}
const title = computed(() => (props.businessLayer ? 'Business layer' : 'Business terms'));
const itemsLabel = computed(() =>
  props.businessLayer ? 'Objects & attributes' : 'Business terms',
);
const containerLabel = computed(() => (props.businessLayer ? 'Collection' : 'Glossary'));
const kinds = computed<NonNullable<BusinessTerm['kind']>[]>(() =>
  props.businessLayer
    ? ['business_object', 'business_attribute']
    : props.domainId !== undefined
      ? ['business_term', 'business_object', 'business_attribute']
      : ['business_term'],
);
const kindOptions = [
  { value: '', label: 'Objects & attributes' },
  { value: 'business_object', label: 'Business Objects' },
  { value: 'business_attribute', label: 'Business Attributes' },
];
const emit = defineEmits<{ navigate: [route: string] }>();

const domains = ref<Domain[]>([]);
const glossaries = ref<Glossary[]>([]);
const allTerms = ref<BusinessTerm[]>([]);
const terms = ref<BusinessTerm[]>([]);
const tags = ref<Tag[]>([]);
const loading = ref(true);
const tagFilterLoading = ref(false);
const error = ref('');
const tagFilterError = ref('');
const searchQuery = ref('');
const selectedDomainIds = ref<string[]>([]);
const selectedGlossaryId = ref<number | null>(null);
const selectedStatuses = ref<string[]>([]);
const selectedTagIds = ref<string[]>([]);
const openFilter = ref<'status' | 'tags' | null>(null);
const currentPage = ref(1);
const pageSize = 20;
let requestId = 0;
let tagFilterRequestId = 0;

const statusOptions: FilterOption[] = [
  { value: 'published', label: 'Published' },
  { value: 'draft', label: 'Draft' },
];
const tagOptions = computed<FilterOption[]>(() =>
  tags.value.map((tag) => ({ value: String(tag.id), label: tagDisplayName(tag.name) })),
);

const domainNames = computed(
  () => new Map(domains.value.map((domain) => [domain.id, domain.name])),
);
const visibleGlossaries = computed(() =>
  glossaries.value.filter((glossary) =>
    props.domainId === undefined
      ? glossary.status === 'public'
      : glossary.domain_id === props.domainId,
  ),
);
const visibleGlossaryById = computed(
  () => new Map(visibleGlossaries.value.map((glossary) => [glossary.id, glossary])),
);
const glossaryNames = computed(
  () => new Map(visibleGlossaries.value.map((glossary) => [glossary.id, glossary.name])),
);
const domainOptions = computed(() => {
  const eligible = new Set(visibleGlossaries.value.map((glossary) => glossary.domain_id));
  const included = new Set(eligible);
  const byId = new Map(domains.value.map((domain) => [domain.id, domain]));
  // Structural ancestors explain the hierarchy without adding empty or private-only scopes.
  for (const id of included) {
    const parentId = byId.get(id)?.parent_domain_id;
    if (parentId != null && byId.has(parentId)) included.add(parentId);
  }
  return [
    ...[...included]
      .map((id) => ({
        value: String(id),
        label: domainNames.value.get(id) ?? 'Unknown domain',
        parentValue:
          byId.get(id)?.parent_domain_id == null ? null : String(byId.get(id)!.parent_domain_id),
        disabled: !eligible.has(id),
      }))
      .sort((first, second) => first.label.localeCompare(second.label)),
  ];
});
const glossaryOptions = computed(() => [
  { value: null, label: props.businessLayer ? 'All Collections' : 'All glossaries' },
  ...visibleGlossaries.value
    .filter(
      (glossary) =>
        !selectedDomainIds.value.length ||
        selectedDomainIds.value.includes(String(glossary.domain_id)),
    )
    .map((glossary) => ({ value: glossary.id, label: glossary.name }))
    .sort((first, second) => first.label.localeCompare(second.label)),
]);
const visibleTerms = computed(() => {
  return terms.value.filter(
    (term) => !term.archived && visibleGlossaryById.value.has(term.glossary_id),
  );
});
const matchingTerms = computed(() => {
  const query = searchQuery.value.trim().toLocaleLowerCase();
  return visibleTerms.value
    .filter((term) => {
      const glossary = visibleGlossaryById.value.get(term.glossary_id);
      if (!glossary) return false;
      const domainName = domainNames.value.get(glossary.domain_id) ?? '';
      const matchesQuery =
        !query ||
        `${term.name} ${term.definition} ${glossary.name} ${domainName}`
          .toLocaleLowerCase()
          .includes(query);
      const matchesDomain =
        !selectedDomainIds.value.length ||
        selectedDomainIds.value.includes(String(glossary.domain_id));
      const matchesGlossary =
        selectedGlossaryId.value === null || glossary.id === selectedGlossaryId.value;
      const matchesStatus =
        !selectedStatuses.value.length || selectedStatuses.value.includes(term.status);
      const matchesKind = !selectedKind.value || term.kind === selectedKind.value;
      return (
        matchesQuery &&
        matchesDomain &&
        matchesGlossary &&
        matchesStatus &&
        matchesKind &&
        (!selectedCDE.value || (designationsReady.value && termCDEs.value.has(term.id)))
      );
    })
    .sort((first, second) => first.name.localeCompare(second.name));
});
const pageCount = computed(() => Math.max(1, Math.ceil(matchingTerms.value.length / pageSize)));
const pageTerms = computed(() =>
  matchingTerms.value.slice((currentPage.value - 1) * pageSize, currentPage.value * pageSize),
);

watch(selectedDomainIds, () => {
  selectedGlossaryId.value = null;
  currentPage.value = 1;
});
watch([searchQuery, selectedGlossaryId, selectedKind, selectedCDE], () => {
  currentPage.value = 1;
});
watch([selectedStatuses, selectedTagIds], () => {
  currentPage.value = 1;
});
watch(selectedTagIds, (tagIds) => {
  void loadTermsForTags(tagIds);
});
watch(pageCount, (count) => {
  if (currentPage.value > count) currentPage.value = count;
});

async function loadActiveTags(signal: AbortSignal): Promise<Tag[]> {
  const activeTags: Tag[] = [];
  const pageSize = 100;
  for (let offset = 0; ; offset += pageSize) {
    signal.throwIfAborted();
    const page = await listTags({ isActive: true, offset, limit: pageSize }, signal);
    activeTags.push(...page.items);
    if (!page.items.length || activeTags.length >= page.total) return activeTags;
  }
}

async function refreshDesignations() {
  // Designation outages must not hide readable Terms or imply that their designation is absent.
  designationRead?.abort();
  const request = new AbortController();
  designationRead = request;
  designationsReady.value = false;
  designationError.value = '';
  try {
    const result = await loadDesignations(request.signal);
    if (!request.signal.aborted) {
      cdes.value = result;
      designationsReady.value = true;
    }
  } catch {
    if (!request.signal.aborted) designationError.value = 'CDE designations are unavailable.';
  }
}
async function refreshTags() {
  // Optional label discovery can be retried independently of the primary catalogue.
  tagsRead?.abort();
  const request = new AbortController();
  tagsRead = request;
  tagsReady.value = false;
  tagsError.value = '';
  try {
    const result = await loadActiveTags(request.signal);
    if (!request.signal.aborted) {
      tags.value = result;
      tagsReady.value = true;
    }
  } catch {
    if (!request.signal.aborted) tagsError.value = 'Tag choices are unavailable.';
  }
}

async function loadTermsForTags(tagIds: string[]) {
  filteredTermRead?.abort();
  const request = new AbortController();
  filteredTermRead = request;
  const currentRequest = ++tagFilterRequestId;
  tagFilterError.value = '';
  if (!tagIds.length) {
    terms.value = allTerms.value;
    tagFilterLoading.value = false;
    return;
  }
  tagFilterLoading.value = true;
  try {
    const filteredTerms = await listBusinessTerms(
      {
        tagIds: tagIds.map(Number),
        kinds: kinds.value,
      },
      request.signal,
    );
    if (currentRequest === tagFilterRequestId) terms.value = filteredTerms;
  } catch {
    if (currentRequest === tagFilterRequestId) {
      terms.value = [];
      tagFilterError.value = 'Terms with the selected tags could not be loaded. Please try again.';
    }
  } finally {
    if (currentRequest === tagFilterRequestId) tagFilterLoading.value = false;
  }
}

async function loadOverview() {
  termRead?.abort();
  filteredTermRead?.abort();
  tagFilterRequestId++;
  tagFilterLoading.value = false;
  const request = new AbortController();
  termRead = request;
  void refreshDesignations();
  void refreshTags();
  const currentRequest = ++requestId;
  loading.value = true;
  error.value = '';
  try {
    // Domain tabs keep their existing readable glossary scope without loading other Domains' terms.
    const domainId = props.domainId;
    const glossaryRead = listGlossaries(
      domainId === undefined ? (props.businessLayer ? 'collections' : 'terms') : undefined,
    );
    const termsRead =
      domainId === undefined
        ? listBusinessTerms({ kinds: kinds.value }, request.signal)
        : glossaryRead.then(async (catalogue) =>
            (
              await Promise.all(
                catalogue
                  .filter((glossary) => glossary.domain_id === domainId)
                  .map((glossary) => listBusinessTermsForGlossary(glossary.id, request.signal)),
              )
            ).flat(),
          );
    const [loadedDomains, loadedGlossaries, loadedTerms] = await Promise.all([
      listDomains(),
      glossaryRead,
      termsRead,
    ]);
    if (currentRequest !== requestId) return;
    domains.value = loadedDomains;
    glossaries.value = loadedGlossaries.filter((glossary) =>
      domainId === undefined ? glossary.status === 'public' : glossary.domain_id === domainId,
    );
    // Server-authorized glossary reads remain the boundary for both public and Domain browsing.
    const visibleGlossaryIds = new Set(glossaries.value.map((glossary) => glossary.id));
    allTerms.value = loadedTerms.filter(
      (term) =>
        !term.archived &&
        visibleGlossaryIds.has(term.glossary_id) &&
        kinds.value.includes(term.kind ?? 'business_term'),
    );
    terms.value = allTerms.value;
    if (selectedTagIds.value.length) void loadTermsForTags(selectedTagIds.value);
  } catch {
    if (currentRequest === requestId) {
      error.value = props.businessLayer
        ? 'Objects and attributes could not be loaded. Please try again.'
        : 'Business terms could not be loaded. Please try again.';
    }
  } finally {
    if (currentRequest === requestId) loading.value = false;
  }
}

function clearFilters() {
  // Clear sidebar choices while preserving the current search and table ordering.
  selectedKind.value = '';
  selectedCDE.value = '';
  selectedDomainIds.value = [];
  selectedGlossaryId.value = null;
  selectedStatuses.value = [];
  selectedTagIds.value = [];
  currentPage.value = 1;
}

function changePage(page: number) {
  currentPage.value = Math.min(pageCount.value, Math.max(1, page));
}

watch(
  () => props.domainId,
  () => {
    // Changing Domains must not retain the previous scope's search, filters or page.
    searchQuery.value = '';
    clearFilters();
    void loadOverview();
  },
);

onMounted(() => void loadOverview());
onBeforeUnmount(() => {
  termRead?.abort();
  filteredTermRead?.abort();
  designationRead?.abort();
  tagsRead?.abort();
  requestId += 1;
  tagFilterRequestId += 1;
});

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() => [
  {
    id: 'business-layer-collections-tab',
    label: 'Collections',
    panelId: 'business-layer-collections',
  },
  {
    id: 'business-layer-items-tab',
    label: 'Objects & attributes',
    panelId: 'business-layer-items',
  },
]);
</script>

<template>
  <!-- The existing editor owns the full page while its catalogue remains mounted without a frame. -->
  <MarketplacePage
    as="section"
    :embedded="embedded || creatingCollection"
    class="business-terms-overview"
    :style="
      businessLayer
        ? {
            '--business-layer-color': layerVisuals.color,
            '--business-layer-background': layerVisuals.background,
          }
        : undefined
    "
    :aria-label="creatingCollection ? undefined : title"
    :aria-busy="creatingCollection ? undefined : loading"
    :hero-family="businessLayer ? 'business-layer' : 'business-term'"
    background="image"
    title-id="business-terms-overview-title"
    hero-class="business-terms-overview__hero"
    :breadcrumbs="[{ label: 'Home', href: '#discover' }, { label: title }]"
    :title="title"
    :description="
      businessLayer
        ? 'Discover the objects and attributes that describe your business.'
        : 'Find business definitions across public glossaries and Data Domains.'
    "
    show-brand-statement
    :brand-message="
      businessLayer ? 'Shared concepts. Connected business.' : 'One language. Shared understanding.'
    "
    ><template v-if="businessLayer && collectionTab && collectionCatalogue?.canCreate" #actions>
      <MarketplacePrimaryAction
        label="Create collection"
        :disabled="collectionCatalogue.createDisabled"
        @click="collectionCatalogue.startCreating()"
      />
    </template>
    <div class="business-terms-overview__container">
      <MarketplacePageNavigation
        v-if="businessLayer && !creatingCollection"
        scope="page"
        aria-label="Business layer views"
        :items="pageNavigationItems"
        :active-id="collectionTab ? 'business-layer-collections-tab' : 'business-layer-items-tab'"
        mode="tabs"
        @select="(id) => (collectionTab = id === 'business-layer-collections-tab')"
      />
      <section
        v-if="businessLayer && collectionTab"
        id="business-layer-collections"
        class="business-layer-collections"
        :role="creatingCollection ? undefined : 'tabpanel'"
        :aria-labelledby="creatingCollection ? undefined : 'business-layer-collections-tab'"
      >
        <GlossaryOverview
          ref="collectionCatalogue"
          @creation-change="creatingCollection = $event"
          :current-user="currentUser"
          collection-context
          embedded
          @view="emit('navigate', `business-layer/collections/${$event}`)"
          @edit="emit('navigate', `business-layer/collections/${$event}/edit`)"
        />
      </section>
      <section
        v-show="!collectionTab"
        id="business-layer-items"
        :role="businessLayer && !creatingCollection ? 'tabpanel' : undefined"
        :aria-labelledby="
          businessLayer && !creatingCollection ? 'business-layer-items-tab' : undefined
        "
      >
        <p v-if="loading" class="business-terms-overview__state" role="status">
          {{ businessLayer ? 'Loading objects and attributes...' : 'Loading business terms...' }}
        </p>
        <div v-else-if="error" class="business-terms-overview__state" role="alert">
          <p>{{ error }}</p>
          <button class="secondary-button" type="button" @click="loadOverview">Retry</button>
        </div>
        <MarketplaceDetailLayout
          v-else
          sidebar="filter"
          position="left"
          collapse="navigation"
          class="business-terms-overview__layout"
        >
          <MarketplaceFilterPanel
            :active-count="
              [selectedKind, selectedCDE, selectedDomainIds.length, selectedGlossaryId].filter(
                Boolean,
              ).length +
              selectedStatuses.length +
              selectedTagIds.length
            "
            class="business-terms-context-rail"
            aria-labelledby="business-terms-filters-title"
            heading-id="business-terms-filters-title"
            @clear="clearFilters"
            ><template #search
              ><MarketplaceSearchField
                id="business-terms-search"
                class="business-terms-filter-search"
                v-model="searchQuery"
                :label="businessLayer ? 'Search objects and attributes' : 'Search business terms'"
                :placeholder="
                  businessLayer
                    ? 'Search names or definitions...'
                    : 'Search terms or definitions...'
                "
                compact
            /></template>

            <AppSelect
              v-if="businessLayer"
              id="business-layer-kind-filter"
              v-model="selectedKind"
              label="Kind"
              :options="kindOptions"
              size="compact"
            />
            <DomainFilterDropdown
              v-if="domainId === undefined"
              id="business-terms-domain-filter"
              v-model="selectedDomainIds"
              :options="domainOptions"
            />
            <AppSelect
              id="business-terms-glossary-filter"
              v-model="selectedGlossaryId"
              :label="containerLabel"
              :options="glossaryOptions"
              size="compact"
              searchable
              search-placeholder="Search glossaries..."
            />
            <FilterDropdown
              id="business-terms-status-filter"
              label="Status"
              icon="check"
              :model-value="selectedStatuses"
              :options="statusOptions"
              :open="openFilter === 'status'"
              @update:model-value="selectedStatuses = $event"
              @update:open="openFilter = $event ? 'status' : null"
            />
            <FilterDropdown
              id="business-terms-tag-filter"
              label="Tags"
              :disabled="!tagsReady"
              icon="tag"
              :model-value="selectedTagIds"
              :options="tagOptions"
              :open="openFilter === 'tags'"
              search-placeholder="Search tags..."
              @update:model-value="selectedTagIds = $event"
              @update:open="openFilter = $event ? 'tags' : null"
            />
            <AppSelect
              :id="businessLayer ? 'business-layer-cde-filter' : 'business-terms-cde-filter'"
              :disabled="!designationsReady"
              v-model="selectedCDE"
              label="Critical Data Element"
              :options="cdeOptions"
              size="compact"
            />
            <template #footer
              ><p class="business-terms-context-rail__scope">
                {{
                  domainId !== undefined
                    ? 'Only terms from readable glossaries in this Data Domain are shown.'
                    : businessLayer
                      ? 'Objects and attributes from public Collections.'
                      : 'Only terms from public glossaries are shown.'
                }}
              </p></template
            >
          </MarketplaceFilterPanel>

          <section class="business-terms-card" aria-labelledby="business-terms-list-title">
            <header class="business-terms-card__heading">
              <div>
                <h2 id="business-terms-list-title">
                  {{ itemsLabel }} <span>({{ matchingTerms.length }})</span>
                </h2>
                <p>
                  {{
                    domainId !== undefined
                      ? 'Browse terms in this Data Domain. Select a term to read its details.'
                      : businessLayer
                        ? 'A shared view across your business Collections.'
                        : 'Browse terms across public glossaries. Select a term to read its details.'
                  }}
                </p>
              </div>
            </header>

            <p v-if="designationError" role="status" class="metadata">
              {{ designationError }}
              <button type="button" class="text-link" @click="refreshDesignations">
                Retry designations
              </button>
            </p>
            <p v-if="tagsError" role="status" class="metadata">
              {{ tagsError }}
              <button type="button" class="text-link" @click="refreshTags">Retry tags</button>
            </p>
            <p v-if="tagFilterLoading" class="business-terms-card__state" role="status">
              Filtering business terms...
            </p>
            <p v-else-if="selectedCDE && !designationsReady" role="status">
              The designation filter is unavailable until CDE relationships load. Retry designations
              to view matching items.
            </p>
            <div v-else-if="tagFilterError" class="business-terms-card__empty" role="alert">
              <p>{{ tagFilterError }}</p>
              <button
                class="secondary-button"
                type="button"
                @click="loadTermsForTags(selectedTagIds)"
              >
                Retry
              </button>
            </div>
            <template v-else-if="matchingTerms.length">
              <MarketplaceTableSurface
                :class="{ 'business-layer-table': businessLayer }"
                :label="
                  domainId !== undefined
                    ? 'Business terms in this Data Domain'
                    : businessLayer
                      ? 'Objects and attributes across public Collections'
                      : 'Business terms across public glossaries'
                "
                compact
              >
                <caption class="sr-only">
                  Business terms, definitions, Data Domains, glossaries and publication status.
                </caption>
                <thead>
                  <tr>
                    <th scope="col">
                      {{ businessLayer ? 'Name & definition' : 'Business term' }}
                    </th>
                    <th v-if="businessLayer" scope="col">Kind</th>
                    <th v-if="!businessLayer" scope="col">Definition</th>
                    <th v-if="!businessLayer" scope="col">Data Domain</th>
                    <th scope="col">{{ containerLabel }}</th>
                    <th scope="col">Status</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="term in pageTerms" :key="term.id">
                    <td class="business-terms-card__term">
                      <a
                        :href="`#business-terms/${term.id}`"
                        @click.prevent="emit('navigate', `business-terms/${term.id}`)"
                      >
                        <EntityIconBadge
                          :entity-type="
                            termCDEs.has(term.id)
                              ? 'critical_data_element'
                              : (term.kind ?? 'business_term')
                          "
                          size="small"
                          :title="
                            termCDEs.has(term.id)
                              ? 'Linked to a Critical Data Element'
                              : businessLayer
                                ? term.kind === 'business_object'
                                  ? 'Business Object'
                                  : 'Business Attribute'
                                : 'Business Term'
                          "
                        />
                        {{ term.name }}
                      </a>
                      <p
                        v-if="businessLayer"
                        class="business-terms-card__definition business-layer-definition"
                      >
                        {{ term.definition }}
                      </p>
                      <div v-if="businessLayer" class="business-layer-mobile-metadata">
                        <BusinessTermStatusBadge :status="term.status" />
                        <span>{{ glossaryNames.get(term.glossary_id) }}</span>
                      </div>
                      <div
                        v-if="businessLayer && designationsReady && termCDEs.has(term.id)"
                        class="business-layer-designations"
                      >
                        <a
                          v-for="cde in termCDEs.get(term.id)"
                          :key="cde.id"
                          :href="`#critical-data-elements/${cde.id}`"
                          >CDE · {{ cde.is_enterprise ? 'Enterprise' : cde.data_domain?.name }}</a
                        >
                      </div>
                    </td>
                    <td v-if="businessLayer">
                      <span class="business-layer-kind"
                        ><EntityIcon :entity-type="term.kind ?? 'business_term'" size="xs" />{{
                          term.kind === 'business_object' ? 'Object' : 'Attribute'
                        }}</span
                      >
                    </td>
                    <td v-if="!businessLayer">
                      <p class="business-terms-card__definition" :title="term.definition">
                        {{ term.definition }}
                      </p>
                    </td>
                    <td v-if="!businessLayer" class="business-terms-card__metadata">
                      {{
                        domainNames.get(
                          visibleGlossaryById.get(term.glossary_id)?.domain_id ?? -1,
                        ) ?? 'Unknown domain'
                      }}
                    </td>
                    <td class="business-terms-card__metadata">
                      {{ glossaryNames.get(term.glossary_id) }}
                      <p v-if="businessLayer">
                        {{
                          domainNames.get(
                            visibleGlossaryById.get(term.glossary_id)?.domain_id ?? -1,
                          )
                        }}
                      </p>
                    </td>
                    <td><BusinessTermStatusBadge :status="term.status" /></td>
                  </tr>
                </tbody>
              </MarketplaceTableSurface>
              <TechnicalMetadataPagination
                hide-single-page
                :offset="(currentPage - 1) * pageSize"
                :count="pageTerms.length"
                :total="matchingTerms.length"
                :page-size="pageSize"
                :singular="businessLayer ? 'item' : 'term'"
                :plural="businessLayer ? 'items' : 'terms'"
                :loading="loading || tagFilterLoading"
                @page="changePage"
              />
            </template>
            <div
              v-else-if="!visibleGlossaries.length"
              class="business-terms-card__empty marketplace-empty-panel"
            >
              <h3 class="marketplace-empty-heading">
                {{
                  domainId !== undefined
                    ? 'No glossaries available in this Data Domain'
                    : businessLayer
                      ? 'No public Collections available'
                      : 'No public glossaries available'
                }}
              </h3>
              <p class="marketplace-empty-description">
                {{
                  domainId !== undefined
                    ? 'Terms from readable glossaries in this Data Domain will appear here.'
                    : businessLayer
                      ? 'Objects and attributes from public collections appear here when available.'
                      : 'Business terms from public glossaries will appear here.'
                }}
              </p>
            </div>
            <div
              v-else-if="!visibleTerms.length"
              class="business-terms-card__empty marketplace-empty-panel"
            >
              <h3 class="marketplace-empty-heading">
                {{
                  businessLayer
                    ? 'No objects or attributes available'
                    : 'No business terms available'
                }}
              </h3>
              <p class="marketplace-empty-description">
                {{
                  domainId !== undefined
                    ? 'This Data Domain does not contain any active business terms yet.'
                    : businessLayer
                      ? 'Public Collections do not contain any active objects or attributes yet.'
                      : 'Public glossaries do not contain any active business terms yet.'
                }}
              </p>
            </div>
            <div
              v-else-if="!matchingTerms.length"
              class="business-terms-card__empty marketplace-empty-panel"
            >
              <h3 class="marketplace-empty-heading">
                {{
                  businessLayer
                    ? 'No objects or attributes match your filters'
                    : 'No business terms match your filters'
                }}
              </h3>
              <p class="marketplace-empty-description">
                {{
                  domainId === undefined
                    ? 'Try another search or choose a different Data Domain, glossary, status or tag.'
                    : 'Try another search or choose a different glossary, status or tag.'
                }}
              </p>
              <button
                class="secondary-button"
                type="button"
                @click="
                  searchQuery = '';
                  clearFilters();
                "
              >
                Clear filters
              </button>
            </div>
          </section>
        </MarketplaceDetailLayout>
      </section>
    </div></MarketplacePage
  >
</template>

<style scoped>
.business-layer-mobile-metadata {
  display: none;
}
.business-layer-table :deep(table) {
  min-width: 0;
}
/* Reserve compact metadata columns so names and definitions receive the remaining space. */
.business-layer-table :deep(th:nth-child(2)) {
  width: 7rem;
}
.business-layer-table :deep(th:nth-child(3)) {
  width: 25%;
}
.business-layer-table :deep(th:nth-child(4)) {
  width: 8rem;
}
@media (max-width: 600px) {
  /* Keep Kind readable beside the name; Collection and status remain in the record's metadata. */
  .business-layer-table :deep(th:nth-child(n + 3)),
  .business-layer-table :deep(td:nth-child(n + 3)) {
    display: none;
  }
  .business-layer-table :deep(th),
  .business-layer-table :deep(td) {
    padding-inline: var(--space-2);
  }
  .business-layer-mobile-metadata {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    margin-top: var(--space-2);
    color: var(--fg-secondary);
    font-size: var(--font-size-caption);
    font-weight: normal;
  }
}

.business-layer-designations {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-top: var(--space-2);
  font-size: var(--font-size-small);
}

.business-layer-definition {
  margin-top: var(--space-2);
  font-weight: normal;
}
.business-layer-kind {
  gap: var(--space-1);
  display: inline-flex;
  align-items: center;
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-sm);
  background: var(--business-layer-background);
  color: var(--business-layer-color);
  font-size: var(--font-size-small);
  white-space: nowrap;
}
.business-terms-filter-search:focus-within {
  border-color: var(--focus-ring);
  outline: none;
  box-shadow: none;
}

/* Only the active page frame supplies outer spacing, including when creation owns the page. */
.business-terms-overview {
  min-width: 0;
}
.business-terms-overview__hero {
  border-bottom: var(--border-width) solid var(--hero-border);
}
.business-terms-overview__hero :deep(.marketplace-page-header) {
  margin-bottom: 0;
}
/* The page frame owns the hero-to-body gap, including Business layer navigation. */
.business-terms-overview__layout {
  align-items: start;
}
.business-terms-card {
  min-width: 0;
  padding: var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}

.business-terms-card__heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);

  margin-bottom: var(--space-4);
}

.business-terms-card h2 {
  margin: 0;
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-semibold);
}
.business-terms-card__heading p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}

.business-terms-card__term {
  color: var(--link-hover);
  font-size: var(--font-size-caption);
  font-weight: 600;
}
.business-terms-card__term a {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  color: inherit;
  text-decoration: none;
}
.business-terms-card__term a:hover {
  text-decoration: underline;
}
.business-terms-card__metadata {
  font-size: var(--font-size-caption);
  line-height: 1.45;
}
.business-terms-card__definition {
  display: -webkit-box;
  overflow: hidden;
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: 1.45;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
}
.business-terms-card__empty,
.business-terms-overview__state {
  border: 1px dashed var(--border-default);
  border-radius: var(--radius-card);
  color: var(--fg-secondary);
}
.business-terms-card__empty:where(:not(.marketplace-empty-panel)),
.business-terms-overview__state {
  padding: var(--space-7);
  text-align: center;
}
.business-terms-card__empty:where(:not(.marketplace-empty-panel)) p,
.business-terms-overview__state p {
  margin: 0 0 var(--space-3);
}
.business-terms-overview__state {
  border-style: solid;
}
</style>

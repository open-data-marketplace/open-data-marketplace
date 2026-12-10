<script setup lang="ts">
import { branding } from '../../services/branding';
import MarketplaceFilterPanel from '../shared/MarketplaceFilterPanel.vue';
import MarketplacePage from '../shared/MarketplacePage.vue';
import { usePersistentViewState } from '../../composables/usePersistentViewState';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import { computed, onMounted, ref, watch } from 'vue';
import CreateGlossaryPage from './CreateGlossaryPage.vue';
import DomainIconBadge from '../data_domain/DomainIconBadge.vue';
import UserLink from '../shared/UserLink.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import MarketplaceIconAction from '../shared/MarketplaceIconAction.vue';
import MarketplacePrimaryAction from '../shared/MarketplacePrimaryAction.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import AppSelect from '../shared/AppSelect.vue';
import DomainFilterDropdown from '../shared/DomainFilterDropdown.vue';
import { domainFilterOptions as buildDomainOptions } from '../data_domain/domainFilterOptions';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import { useConfirmedDeletion } from '../../composables/useConfirmedDeletion';
import { getUserIdentities, type User } from '../../services/auth';
import {
  getEffectiveCapabilities,
  getEffectiveCapabilitiesForResources,
} from '../../services/authorization';
import type { EffectiveCapabilities } from '../../services/generated/effective_capabilities';
import { listDomains, type Domain } from '../../services/domains';
import {
  deleteGlossary,
  getGlossaryTermCount,
  listGlossaries,
  type Glossary,
} from '../../services/glossaries';

const props = defineProps<{
  currentUser?: User;
  collectionContext?: boolean;
  embedded?: boolean;
}>();
const singular = computed(() => (props.collectionContext ? 'Collection' : 'Glossary'));
const plural = computed(() => (props.collectionContext ? 'Collections' : 'Glossaries'));
const emit = defineEmits<{
  creationChange: [active: boolean];
  edit: [glossaryId: number];
  view: [glossaryId: number];
}>();
const creating = ref(false);
const brandMessage = 'One language. Shared understanding.';
const glossaries = ref<Glossary[]>([]);
const { deletingId, deleteError, deleteSuccess, remove } = useConfirmedDeletion(
  glossaries,
  deleteGlossary,
  (glossary) => `glossary "${glossary.name}"`,
);
const domainNames = ref(new Map<number, string>());
const domainIcons = ref(new Map<number, string | null>());
const ownerNames = ref(new Map<number, string>());
const termCounts = ref(new Map<number, number>());
const glossaryCapabilities = ref(new Map<number, EffectiveCapabilities>());
const canCreateGlossary = ref(false);
const authorizationError = ref('');
let capabilityRequestId = 0;
const pendingTermCounts = ref(new Set<number>());
const termCountError = ref('');
const loading = ref(true);
const error = ref('');
const searchQuery = ref('');
const selectedDomainIds = ref<number[]>([]);
// Reuse the catalogue's searchable multi-select while retaining exact Domain filtering.
const domainHierarchy = ref<Domain[]>([]);
const selectedOwner = ref('all');
const selectedLetter = ref<string | null>(null);
const currentPage = ref(1);
const sortAscending = ref(true);
const pageSize = 10;
const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'.split('');

// Only offer Domains represented in this Glossary or Collection catalogue.
const domainFilterOptions = computed(() => {
  const eligible = new Set(glossaries.value.map((item) => String(item.domain_id)));
  const options = buildDomainOptions(domainHierarchy.value);
  const byId = new Map(options.map((option) => [option.value, option]));
  const included = new Set(eligible);
  // Ancestors explain the tree without adding new selectable catalogue scopes.
  for (const id of included) {
    const parent = byId.get(id)?.parentValue;
    if (parent) included.add(parent);
  }
  for (const value of eligible) {
    if (!byId.has(value))
      options.push({
        value,
        label: domainNames.value.get(Number(value)) ?? 'Unknown domain',
        parentValue: null,
        count: undefined,
      });
  }
  return options
    .filter((option) => included.has(option.value))
    .map((option) => ({ ...option, disabled: !eligible.has(option.value) }));
});

const availableOwners = computed(() =>
  [...new Set(glossaries.value.map((glossary) => glossary.glossary_owner_id))]
    .map((id) => ({ id, name: ownerNames.value.get(id) ?? 'Unknown user' }))
    .sort((first, second) => first.name.localeCompare(second.name)),
);
// Owners represented in this catalogue can be found by name in the shared searchable picker.
const ownerFilterOptions = computed(() => [
  { value: 'all', label: 'All owners' },
  ...availableOwners.value.map((owner) => ({ value: String(owner.id), label: owner.name })),
]);

const matchingGlossaries = computed(() => {
  const query = searchQuery.value.trim().toLocaleLowerCase();
  return glossaries.value.filter((glossary) => {
    const domainName = domainNames.value.get(glossary.domain_id) ?? 'Unknown domain';
    const ownerName = ownerNames.value.get(glossary.glossary_owner_id) ?? 'Unknown user';
    const matchesQuery =
      !query ||
      `${glossary.name} ${glossary.description} ${domainName} ${ownerName}`
        .toLocaleLowerCase()
        .includes(query);
    const matchesDomain =
      !selectedDomainIds.value.length || selectedDomainIds.value.includes(glossary.domain_id);
    const matchesOwner =
      selectedOwner.value === 'all' || glossary.glossary_owner_id === Number(selectedOwner.value);
    return matchesQuery && matchesDomain && matchesOwner;
  });
});

const availableLetters = computed(
  () =>
    new Set(
      matchingGlossaries.value.map((glossary) =>
        glossary.name.trim().charAt(0).toLocaleUpperCase(),
      ),
    ),
);

const filteredGlossaries = computed(() =>
  matchingGlossaries.value
    .filter(
      (glossary) =>
        !selectedLetter.value ||
        glossary.name.trim().toLocaleUpperCase().startsWith(selectedLetter.value),
    )
    .sort(
      (first, second) => first.name.localeCompare(second.name) * (sortAscending.value ? 1 : -1),
    ),
);

const pageCount = computed(() =>
  Math.max(1, Math.ceil(filteredGlossaries.value.length / pageSize)),
);
const pageGlossaries = computed(() =>
  filteredGlossaries.value.slice((currentPage.value - 1) * pageSize, currentPage.value * pageSize),
);
const resultStart = computed(() =>
  filteredGlossaries.value.length ? (currentPage.value - 1) * pageSize + 1 : 0,
);
const resultEnd = computed(() =>
  Math.min(currentPage.value * pageSize, filteredGlossaries.value.length),
);
const activeFilterCount = computed(
  () =>
    Number(!!searchQuery.value.trim()) +
    selectedDomainIds.value.length +
    Number(selectedOwner.value !== 'all') +
    Number(selectedLetter.value !== null),
);

const paginationItems = computed<Array<number | 'ellipsis'>>(() => {
  if (pageCount.value <= 7) return Array.from({ length: pageCount.value }, (_, index) => index + 1);
  const pages = [
    ...new Set([
      1,
      currentPage.value - 1,
      currentPage.value,
      currentPage.value + 1,
      pageCount.value,
    ]),
  ]
    .filter((page) => page >= 1 && page <= pageCount.value)
    .sort((first, second) => first - second);
  return pages.flatMap((page, index) =>
    index && page - pages[index - 1] > 1
      ? (['ellipsis', page] as Array<number | 'ellipsis'>)
      : [page],
  );
});

// Restore this collection before request and pagination-reset watchers are installed.
usePersistentViewState(
  'glossary',
  {
    q: searchQuery,
    domain: selectedDomainIds,
    owner: selectedOwner,
    letter: selectedLetter,
    page: currentPage,
    ascending: sortAscending,
  },
  {
    domain: { numericArray: true },
    letter: { nullableText: true, values: alphabet },
    page: { minimum: 1 },
  },
);

// Loaded result counts, rather than a temporary empty loading state, bound restored pagination.
watch([loading, pageCount], () => {
  if (!loading.value && currentPage.value > pageCount.value) currentPage.value = pageCount.value;
});

watch(
  [searchQuery, selectedDomainIds, selectedOwner],
  () => {
    currentPage.value = 1;
  },
  { deep: true },
);
watch(selectedLetter, () => {
  currentPage.value = 1;
});
watch(pageGlossaries, (glossariesOnPage) => {
  void loadTermCounts(glossariesOnPage);
  void loadCapabilities(glossariesOnPage);
});

async function loadCapabilities(glossariesToCheck: Glossary[]) {
  const requestId = ++capabilityRequestId;
  if (!glossariesToCheck.length) {
    glossaryCapabilities.value = new Map();
    return;
  }
  try {
    const result = await getEffectiveCapabilitiesForResources(
      'glossary',
      glossariesToCheck.map((glossary) => glossary.id),
    );
    if (requestId !== capabilityRequestId) return;
    glossaryCapabilities.value = new Map(
      result.items.map((item) => [item.resource_id, item.capabilities]),
    );
    authorizationError.value = '';
  } catch {
    if (requestId !== capabilityRequestId) return;
    glossaryCapabilities.value = new Map();
    authorizationError.value = 'Governance permissions could not be verified.';
  }
}

async function loadTermCounts(glossariesToLoad: Glossary[]) {
  const missing = glossariesToLoad.filter(
    (glossary) => !termCounts.value.has(glossary.id) && !pendingTermCounts.value.has(glossary.id),
  );
  if (!missing.length) {
    termCountError.value = '';
    return;
  }

  termCountError.value = '';
  pendingTermCounts.value = new Set([
    ...pendingTermCounts.value,
    ...missing.map((glossary) => glossary.id),
  ]);
  try {
    const counts = await Promise.all(
      missing.map(
        async (glossary) =>
          [glossary.id, await getGlossaryTermCount(glossary.id, props.collectionContext)] as const,
      ),
    );
    termCounts.value = new Map([...termCounts.value, ...counts]);
  } catch {
    termCountError.value = 'Business term counts could not be loaded.';
  } finally {
    const remaining = new Set(pendingTermCounts.value);
    missing.forEach((glossary) => remaining.delete(glossary.id));
    pendingTermCounts.value = remaining;
  }
}

async function loadGlossaries() {
  loading.value = true;
  error.value = '';
  try {
    const [loadedGlossaries, creationCapabilities] = await Promise.all([
      listGlossaries(props.collectionContext ? 'collection_management' : 'terms'),
      getEffectiveCapabilities(props.collectionContext ? 'collection' : 'glossary'),
    ]);
    canCreateGlossary.value = creationCapabilities.create === true;
    if (loadedGlossaries.length) {
      const [domains, users] = await Promise.all([
        listDomains(),
        getUserIdentities(loadedGlossaries.map((glossary) => glossary.glossary_owner_id)),
      ]);
      domainHierarchy.value = domains;
      domainNames.value = new Map(domains.map((domain) => [domain.id, domain.name]));
      domainIcons.value = new Map(domains.map((domain) => [domain.id, domain.icon]));
      ownerNames.value = new Map(
        users.map((user) => [
          user.id,
          [user.firstname, user.lastname].filter(Boolean).join(' ') || user.username,
        ]),
      );
    } else {
      termCounts.value = new Map();
    }
    glossaries.value = loadedGlossaries;
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'Unable to load glossaries.';
  } finally {
    loading.value = false;
  }
}

onMounted(loadGlossaries);

function clearFilters() {
  // Clear sidebar choices while preserving the current search and table ordering.
  selectedDomainIds.value = [];
  selectedOwner.value = 'all';
  selectedLetter.value = null;
  currentPage.value = 1;
}

function changePage(page: number) {
  currentPage.value = Math.min(pageCount.value, Math.max(1, page));
}

// Let an embedded catalogue's parent remove its own frame while this guarded editor owns the page.
watch(
  () => creating.value && !!props.currentUser,
  (active) => emit('creationChange', active),
);

// Toolbar and empty-state actions open the same guarded creation workflow.
function startCreating() {
  if (!canCreateGlossary.value || loading.value || deletingId.value !== null) return;
  creating.value = true;
}

function finishCreating() {
  creating.value = false;
  void loadGlossaries();
}

// The Business layer hero hosts the action while this catalogue owns its authority and editor.
defineExpose({
  canCreate: canCreateGlossary,
  createDisabled: computed(() => loading.value || deletingId.value !== null),
  startCreating,
});
</script>

<template>
  <div v-if="creating && currentUser" class="glossary-create">
    <CreateGlossaryPage
      :current-user="currentUser"
      :collection-context="collectionContext"
      @created="finishCreating"
      @cancel="creating = false"
    />
  </div>
  <MarketplacePage
    :embedded="embedded"
    as="section"
    v-else
    class="glossaries"
    :aria-labelledby="embedded ? undefined : 'glossary-title'"
    :aria-label="embedded ? plural : undefined"
    :aria-busy="loading"
    hero-family="glossary"
    background="image"
    :hero-visible="!embedded"
    title-id="glossary-title"
    hero-class="glossaries-hero"
    hero-inner-class="glossaries-hero__inner"
    breadcrumb-route="glossary"
    ><template #header
      ><MarketplacePageHeader
        hero-family="glossary"
        embedded
        action-scope="page"
        variant="banner"
        :title="`Business glossaries at ${branding.organization_short_name}`"
        :description="`Explore the glossaries that bring shared business language to data across ${branding.organization_short_name}.`"
        title-id="glossary-title"
        :show-brand-statement="true"
        :brand-message="brandMessage"
        ><template #action
          ><MarketplacePrimaryAction
            v-if="canCreateGlossary"
            class="glossaries-create-action"
            :label="`Create ${singular}`"
            :disabled="loading || deletingId !== null"
            @click="startCreating" /></template></MarketplacePageHeader
    ></template>
    <!-- The parent navigation supplies the shared content gap for embedded Collections. -->
    <div class="glossary-page">
      <MarketplaceDetailLayout
        sidebar="filter"
        position="left"
        collapse="navigation"
        class="glossary-layout"
      >
        <MarketplaceFilterPanel
          id="glossary-filters"
          class="glossary-filters"
          :active-count="activeFilterCount"
          :clear-disabled="!activeFilterCount"
          aria-label="Filters"
          @clear="clearFilters"
        >
          <template #search>
            <MarketplaceSearchField
              id="glossary-search"
              class="glossary-filter-search"
              v-model="searchQuery"
              :label="`Search ${plural.toLowerCase()}`"
              :placeholder="`Search ${plural.toLowerCase()}...`"
              :disabled="loading"
              compact
            />
          </template>

          <div class="filter-group glossary-domain-filter">
            <DomainFilterDropdown
              id="glossary-domains"
              :model-value="selectedDomainIds.map(String)"
              :options="domainFilterOptions"
              :disabled="loading || !domainFilterOptions.length"
              @update:model-value="selectedDomainIds = $event.map(Number)"
            />
          </div>

          <AppSelect
            id="filter-by-glossary-owner"
            class="owner-filter"
            v-model="selectedOwner"
            label="Owner"
            :options="ownerFilterOptions"
            :disabled="loading || !availableOwners.length"
            search-placeholder="Search owners..."
            searchable
            size="compact"
          />
          <template #footer
            ><p v-if="!loading && !error">
              {{ filteredGlossaries.length }}
              {{ filteredGlossaries.length === 1 ? singular.toLowerCase() : plural.toLowerCase() }}
              in scope
            </p></template
          >
        </MarketplaceFilterPanel>

        <section class="glossary-results" :aria-label="`${singular} results`" :aria-busy="loading">
          <div class="results-heading">
            <p v-if="!loading && !error" class="results-count" aria-live="polite">
              {{ filteredGlossaries.length }}
              {{ filteredGlossaries.length === 1 ? singular.toLowerCase() : plural.toLowerCase() }}
            </p>
            <span v-if="deleteError" class="delete-error" role="alert">{{ deleteError }}</span>
            <span v-if="deleteSuccess" role="status">{{ deleteSuccess }}</span>
          </div>

          <div v-if="loading" class="overview-state loading-state" role="status">
            <span class="loading-state__bar"></span>
            <span>Loading {{ plural.toLowerCase() }}...</span>
          </div>
          <div v-else-if="error" class="overview-state message-state">
            <p role="alert">{{ plural }} could not be loaded. Please try again.</p>
            <button
              class="secondary-button"
              type="button"
              aria-label="Retry loading glossaries"
              @click="loadGlossaries"
            >
              Retry
            </button>
          </div>
          <div
            v-else-if="!glossaries.length"
            class="overview-state empty-state marketplace-empty-panel"
          >
            <h2 class="marketplace-empty-heading">
              No {{ plural.toLowerCase() }} have been created
            </h2>
            <p class="marketplace-empty-description">
              {{ plural }} appear here once they are added and visible to you.
            </p>
            <MarketplacePrimaryAction
              v-if="canCreateGlossary"
              :label="`Create ${singular}`"
              @click="startCreating"
            />
          </div>
          <div
            v-else-if="!filteredGlossaries.length"
            class="overview-state empty-state marketplace-empty-panel"
          >
            <h2 class="marketplace-empty-heading">
              No {{ plural.toLowerCase() }} match your filters
            </h2>
            <p class="marketplace-empty-description">
              Try another search term, choose a different letter or remove one of the filters.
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
          <template v-else>
            <p v-if="authorizationError" role="alert">{{ authorizationError }}</p>
            <div v-if="termCountError" class="term-count-error" role="alert">
              <span>{{ termCountError }}</span>
              <button
                class="secondary-button"
                type="button"
                @click="loadTermCounts(pageGlossaries)"
              >
                Retry {{ collectionContext ? 'object and attribute' : 'business term' }} counts
              </button>
            </div>
            <MarketplaceTableSurface :label="`${plural} table`" compact>
              <caption class="sr-only">
                Business glossaries with descriptions, domains, owners, business term counts and
                available actions.
              </caption>
              <colgroup>
                <col class="glossary-name-column" />
                <col class="glossary-description-column" />
                <col class="glossary-domain-column" />
                <col class="glossary-owner-column" />
                <col class="glossary-term-count-column" />
                <col class="glossary-actions-column" />
              </colgroup>
              <thead>
                <tr>
                  <th scope="col" :aria-sort="sortAscending ? 'ascending' : 'descending'">
                    <button
                      class="sort-button"
                      type="button"
                      :aria-label="`Sort glossary names ${sortAscending ? 'descending' : 'ascending'}`"
                      @click="sortAscending = !sortAscending"
                    >
                      {{ singular }}
                      <MarketplaceIcon
                        name="chevron"
                        :class="{ 'sort-button__icon--descending': !sortAscending }"
                      />
                    </button>
                  </th>
                  <th scope="col">Description</th>
                  <th scope="col">Domain</th>
                  <th scope="col">Owner</th>
                  <th scope="col" class="glossary-term-count-heading">
                    {{ collectionContext ? 'Objects & attributes' : 'Business terms' }}
                  </th>
                  <th scope="col" class="glossary-actions-heading">
                    <span class="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="glossary in pageGlossaries" :key="glossary.id">
                  <td class="glossary-name">
                    <a
                      :href="`#glossary/${glossary.id}`"
                      @click.prevent="emit('view', glossary.id)"
                    >
                      {{ glossary.name }}
                    </a>
                  </td>
                  <td>
                    <p class="glossary-description">
                      {{ glossary.description || 'No description available' }}
                    </p>
                  </td>
                  <td>
                    <div class="glossary-domain">
                      <DomainIconBadge :icon="domainIcons.get(glossary.domain_id)" size="small" />
                      <span>{{ domainNames.get(glossary.domain_id) ?? 'Unknown domain' }}</span>
                    </div>
                  </td>
                  <td>
                    <UserLink
                      :user-id="glossary.glossary_owner_id"
                      :display-name="ownerNames.get(glossary.glossary_owner_id) ?? 'Unknown user'"
                      show-avatar
                    />
                  </td>
                  <td class="glossary-term-count" :aria-busy="pendingTermCounts.has(glossary.id)">
                    {{
                      (collectionContext && termCounts.get(glossary.id) === 0
                        ? 'Empty Collection'
                        : termCounts.get(glossary.id)) ??
                      (pendingTermCounts.has(glossary.id) ? 'Loading...' : 'Unavailable')
                    }}
                  </td>
                  <td class="glossary-actions-cell">
                    <div class="glossary-row-actions">
                      <MarketplaceIconAction
                        v-if="glossaryCapabilities.get(glossary.id)?.edit"
                        name="pencil"
                        :label="`Edit ${glossary.name}`"
                        @click="emit('edit', glossary.id)"
                      />
                      <MarketplaceIconAction
                        v-if="glossaryCapabilities.get(glossary.id)?.delete"
                        name="trash"
                        :label="
                          deletingId === glossary.id
                            ? `Deleting ${glossary.name}`
                            : `Delete ${glossary.name}`
                        "
                        :title="
                          deletingId === glossary.id ? 'Deleting...' : `Delete ${glossary.name}`
                        "
                        :disabled="deletingId !== null"
                        danger
                        @click="remove(glossary)"
                      />
                    </div>
                  </td>
                </tr>
              </tbody>
            </MarketplaceTableSurface>

            <nav class="alphabet-navigation" aria-label="Browse glossaries by first letter">
              <span class="alphabet-navigation__label"
                >Browse {{ plural.toLowerCase() }} by first letter</span
              >
              <div class="alphabet-navigation__letters">
                <button
                  type="button"
                  :aria-pressed="selectedLetter === null"
                  @click="selectedLetter = null"
                >
                  All
                </button>
                <button
                  v-for="letter in alphabet"
                  :key="letter"
                  type="button"
                  :aria-label="`Filter glossaries by ${letter}`"
                  :aria-pressed="selectedLetter === letter"
                  :disabled="!availableLetters.has(letter)"
                  @click="selectedLetter = letter"
                >
                  {{ letter }}
                </button>
              </div>
            </nav>

            <footer class="glossary-results__footer">
              <p>
                Showing {{ resultStart }}–{{ resultEnd }} of {{ filteredGlossaries.length }}
                {{
                  filteredGlossaries.length === 1 ? singular.toLowerCase() : plural.toLowerCase()
                }}
              </p>
              <nav v-if="pageCount > 1" class="pagination" aria-label="Glossary pages">
                <button
                  type="button"
                  aria-label="Previous page"
                  :disabled="currentPage === 1"
                  @click="changePage(currentPage - 1)"
                >
                  ‹
                </button>
                <template v-for="(item, index) in paginationItems" :key="`${item}-${index}`">
                  <span v-if="item === 'ellipsis'" class="pagination-ellipsis" aria-hidden="true"
                    >…</span
                  >
                  <button
                    v-else
                    type="button"
                    :aria-label="`Page ${item}`"
                    :aria-current="currentPage === item ? 'page' : undefined"
                    @click="changePage(item)"
                  >
                    {{ item }}
                  </button>
                </template>
                <button
                  type="button"
                  aria-label="Next page"
                  :disabled="currentPage === pageCount"
                  @click="changePage(currentPage + 1)"
                >
                  ›
                </button>
              </nav>
            </footer>
          </template>
        </section>
      </MarketplaceDetailLayout>
    </div></MarketplacePage
  >
</template>

<style scoped>
.glossary-filter-search:focus-within {
  border-color: var(--focus-ring);
  outline: none;
  box-shadow: none;
}

.glossaries {
  min-width: 0;
  padding-bottom: var(--space-9);
}

.glossaries-hero {
  border-bottom: var(--border-width) solid var(--hero-border);
}
.glossary-page {
  overflow-x: clip;
}
.results-heading,
.glossary-results__footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}
.secondary-button {
  min-height: 42px;
  padding: var(--space-2) var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: 600;
}
.secondary-button:hover:not(:disabled) {
  border-color: var(--focus-ring);
  background: var(--bg-subtle);
}
.glossary-results {
  min-width: 0;
}
.results-heading {
  min-height: 42px;
  margin-bottom: var(--space-2);
}
.results-count {
  color: var(--fg-primary);
  font-size: var(--font-size-body);
  font-weight: 600;
}
.delete-error {
  color: var(--status-danger);
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
}
.glossary-name-column {
  width: 16%;
}
.glossary-description-column {
  width: 27%;
}
.glossary-domain-column {
  width: 16%;
}
.glossary-owner-column {
  width: 16%;
}
.glossary-term-count-column {
  width: 10%;
}
.glossary-actions-column {
  width: 72px;
}
.glossary-name {
  color: var(--link-hover);
  font-size: var(--font-size-small);
  font-weight: 600;
}
/* Ownership is supporting metadata, so names stay quieter than glossary titles. */
.glossary-results :deep(.user-link) {
  font-size: var(--font-size-caption);
  font-weight: normal;
}
.glossary-description {
  display: -webkit-box;
  overflow: hidden;
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: 1.45;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
}
.glossary-domain,
.glossary-owner {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-2);
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
}
.glossary-domain > span:last-child,
.glossary-owner > span:last-child {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.glossary-term-count-heading,
.glossary-term-count {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.term-count-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-2);
  color: var(--status-danger);
  font-size: var(--font-size-caption);
}
.glossary-actions-heading,
.glossary-actions-cell {
  text-align: right;
}
.glossary-row-actions {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
}
.sort-button {
  display: inline-flex;
  min-height: 36px;
  align-items: center;
  gap: var(--space-1);
  padding: 0;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
}
.sort-button:hover {
  color: var(--link-color);
}
.sort-button :deep(.icon) {
  width: 16px;
  height: 16px;
  transform: rotate(180deg);
}
.sort-button :deep(.sort-button__icon--descending) {
  transform: none;
}
.alphabet-navigation {
  display: grid;
  gap: var(--space-2);
  padding-block: var(--space-4);
  border-bottom: 1px solid var(--border-subtle);
}
.alphabet-navigation__label {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-weight: 600;
}
.alphabet-navigation__letters {
  display: flex;
  gap: var(--space-1);
  overflow-x: auto;
  padding: 2px;
  scrollbar-color: var(--border-default) transparent;
}
.alphabet-navigation__letters button,
.pagination button {
  min-width: 36px;
  min-height: 36px;
  padding: 0 var(--space-2);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.alphabet-navigation__letters button[aria-pressed='true'],
.pagination button[aria-current='page'] {
  border-color: var(--link-color);
  background: var(--bg-subtle);
  color: var(--link-hover);
}
.alphabet-navigation__letters button:disabled {
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  opacity: 1;
  cursor: not-allowed;
}
.glossary-results__footer {
  min-height: 56px;
  margin-top: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-variant-numeric: tabular-nums;
}
.pagination {
  display: flex;
  align-items: center;
  gap: var(--space-1);
}
.pagination button:disabled {
  opacity: var(--disabled-opacity);
  cursor: not-allowed;
}
.pagination-ellipsis {
  padding-inline: var(--space-1);
}
.overview-state {
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.overview-state:where(:not(.marketplace-empty-panel)) {
  display: flex;
  min-height: 15rem;
  flex-direction: column;
  align-items: flex-start;
  justify-content: center;
  gap: var(--space-3);
  padding: var(--space-6);
}

.overview-state > p {
  max-width: 42rem;
  color: var(--fg-secondary);
}
.loading-state {
  min-height: 10rem;
  align-items: center;
  color: var(--fg-secondary);
}
.loading-state__bar {
  width: min(100%, 32rem);
  height: 8px;
  overflow: hidden;
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
}
.loading-state__bar::after {
  display: block;
  width: 40%;
  height: 100%;
  border-radius: inherit;
  background: var(--bg-subtle);
  content: '';
  animation: loading 1.4s ease-in-out infinite alternate;
}
.empty-state .create-button {
  align-self: flex-start;
}
.message-state {
  align-items: center;
}
.message-state > p {
  font-size: var(--font-size-small);
  color: var(--status-danger);
}
.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}

@keyframes loading {
  from {
    transform: translateX(0);
  }
  to {
    transform: translateX(150%);
  }
}

@media (max-width: 1023px) {
  .glossary-table {
    min-width: 820px;
  }
}

@media (max-width: 720px) {
  .glossaries {
    padding-bottom: var(--space-7);
  }
  .results-heading {
    min-height: 36px;
  }
  .glossary-table {
    min-width: 820px;
  }
  .glossary-results__footer {
    align-items: flex-start;
    flex-direction: column;
    padding-top: var(--space-3);
  }
  .pagination {
    max-width: 100%;
    overflow-x: auto;
  }
  .overview-state:where(:not(.marketplace-empty-panel)) {
    min-height: 13rem;
    padding: var(--space-5);
  }
}

@media (prefers-reduced-motion: reduce) {
  .loading-state__bar::after {
    animation-duration: 0.01ms;
  }
}
.glossaries-hero :deep(.marketplace-page-header) {
  margin-bottom: var(--space-4);
}
.glossaries-hero :deep(.domains-hero h1) {
  color: var(--hero-heading);
}
.glossaries-hero :deep(.domains-hero__description) {
  color: var(--hero-text);
}
.glossaries-hero :deep(.marketplace-brand-statement) {
  color: var(--hero-brand);
}
</style>

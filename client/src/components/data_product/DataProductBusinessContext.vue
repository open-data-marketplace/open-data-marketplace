<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import EntityIcon from '../shared/EntityIcon.vue';
import { computed, ref, watch } from 'vue';
import { getUserIdentities, type User, type UserIdentity } from '../../services/auth';
import type { BusinessTerm } from '../../services/businessTerms';
import { listGlossaries, type Glossary } from '../../services/glossaries';
import { getEffectiveCapabilitiesForResources } from '../../services/authorization';
import type { EffectiveCapabilities } from '../../services/generated/effective_capabilities';
import {
  linkDataProductBusinessTerm,
  listAvailableDataProductBusinessTerms,
  listDataProductBusinessTerms,
  restoreDataProductBusinessTerm,
  unlinkDataProductBusinessTerm,
  type DataProductBusinessTerm,
} from '../../services/dataProductBusinessTerms';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';

const props = defineProps<{
  productId: number;
  currentUser: User;
  users: UserIdentity[];
}>();

const links = ref<DataProductBusinessTerm[]>([]);
const terms = ref<BusinessTerm[]>([]);
const termCapabilities = ref(new Map<number, EffectiveCapabilities>());
const glossaries = ref<Glossary[]>([]);
const search = ref('');
const selectedGlossary = ref('');
const selectedStatus = ref('');
const selectedOwner = ref('');
const sortBy = ref<'relevance' | 'name'>('relevance');
const page = ref(1);
const loading = ref(true);
const pending = ref(false);
const error = ref('');
const pageSize = 5;

const linkableTerms = computed(() =>
  terms.value.filter(
    (term) =>
      contributions.allowed.value &&
      !term.archived &&
      term.published_revision_id !== null &&
      termCapabilities.value.get(term.id)?.manage_relationships === true,
  ),
);
const activeLinks = computed(() => links.value.filter((link) => link.state !== 'retired'));
const unlinkedTerms = computed(() =>
  linkableTerms.value.filter(
    (term) => !activeLinks.value.some((link) => link.business_term_id === term.id),
  ),
);
const availableTerms = computed(() => {
  const query = search.value.trim().toLocaleLowerCase();
  const matches = unlinkedTerms.value.filter(
    (term) =>
      (!selectedGlossary.value || term.glossary_id === Number(selectedGlossary.value)) &&
      (!selectedStatus.value || term.status === selectedStatus.value) &&
      (!selectedOwner.value || term.business_term_owner_id === Number(selectedOwner.value)) &&
      (!query || `${term.name} ${term.definition}`.toLocaleLowerCase().includes(query)),
  );
  return matches.sort((left, right) => {
    if (sortBy.value === 'relevance' && query) {
      const leftRank = left.name.toLocaleLowerCase().startsWith(query) ? 0 : 1;
      const rightRank = right.name.toLocaleLowerCase().startsWith(query) ? 0 : 1;
      if (leftRank !== rightRank) return leftRank - rightRank;
    }
    return left.name.localeCompare(right.name) || left.id - right.id;
  });
});
const pageCount = computed(() => Math.ceil(availableTerms.value.length / pageSize));
const pageTerms = computed(() =>
  availableTerms.value.slice((page.value - 1) * pageSize, page.value * pageSize),
);
const paginationItems = computed<(number | 'ellipsis')[]>(() => {
  const count = pageCount.value;
  if (count <= 7) return Array.from({ length: count }, (_, index) => index + 1);
  if (page.value <= 4) return [1, 2, 3, 4, 5, 'ellipsis', count];
  if (page.value >= count - 3)
    return [1, 'ellipsis', count - 4, count - 3, count - 2, count - 1, count];
  return [1, 'ellipsis', page.value - 1, page.value, page.value + 1, 'ellipsis', count];
});
const firstResult = computed(() =>
  availableTerms.value.length ? (page.value - 1) * pageSize + 1 : 0,
);
const lastResult = computed(() => Math.min(page.value * pageSize, availableTerms.value.length));
const glossaryCounts = computed(() => {
  const counts = new Map<number, number>();
  for (const term of unlinkedTerms.value) {
    counts.set(term.glossary_id, (counts.get(term.glossary_id) ?? 0) + 1);
  }
  return counts;
});
const termOwners = ref<UserIdentity[]>([]);
const owners = computed(() => {
  const ownerIds = new Set(linkableTerms.value.map((term) => term.business_term_owner_id));
  return termOwners.value
    .filter((user) => ownerIds.has(user.id))
    .sort((left, right) => displayName(left).localeCompare(displayName(right)));
});

function displayName(user: UserIdentity | undefined): string {
  return user ? `${user.firstname} ${user.lastname}`.trim() : 'Unknown owner';
}

function glossaryName(glossaryId: number): string {
  return glossaries.value.find((glossary) => glossary.id === glossaryId)?.name ?? 'Glossary';
}

function ownerName(ownerId: number): string {
  return displayName(termOwners.value.find((user) => user.id === ownerId));
}

function formatDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }).format(
        date,
      );
}

function canManageTerm(termId: number): boolean {
  const term = terms.value.find((item) => item.id === termId);
  return Boolean(
    contributions.allowed.value &&
    term &&
    !term.archived &&
    termCapabilities.value.get(term.id)?.manage_relationships === true,
  );
}

const canUnlinkAll = computed(
  () =>
    activeLinks.value.length > 0 &&
    !loading.value &&
    !error.value &&
    activeLinks.value.every(
      (link) => !link.pending_retirement && canManageTerm(link.business_term_id),
    ),
);

async function load() {
  loading.value = true;
  error.value = '';
  try {
    const [loadedLinks, loadedTerms, loadedGlossaries] = await Promise.all([
      listDataProductBusinessTerms(props.productId, true),
      // A Product can only offer Business Terms from its own Data Domain.
      listAvailableDataProductBusinessTerms(props.productId),
      listGlossaries(),
    ]);
    const capabilities = await getEffectiveCapabilitiesForResources(
      'business_term',
      loadedTerms.map((term) => term.id),
    );
    links.value = loadedLinks;
    terms.value = loadedTerms;
    // The term filters need only owners of this loaded catalogue selection.
    termOwners.value = [...props.users];
    const missingOwners = loadedTerms
      .map((term) => term.business_term_owner_id)
      .filter((id) => !termOwners.value.some((user) => user.id === id));
    if (missingOwners.length) termOwners.value.push(...(await getUserIdentities(missingOwners)));
    termCapabilities.value = new Map(
      capabilities.items.map((item) => [item.resource_id, item.capabilities]),
    );
    // Keep the Glossary filter within the same eligible catalogue selection.
    glossaries.value = loadedGlossaries.filter((glossary) =>
      loadedTerms.some((term) => term.glossary_id === glossary.id),
    );
  } catch (caught) {
    links.value = [];
    terms.value = [];
    glossaries.value = [];
    error.value =
      caught instanceof Error ? caught.message : 'Business context could not be loaded.';
  } finally {
    loading.value = false;
  }
}

async function linkTerm(termId: number) {
  if (!(await contributions.check())) return;
  if (pending.value) return;
  pending.value = true;
  error.value = '';
  try {
    await linkDataProductBusinessTerm(props.productId, termId);
    await load();
  } catch (caught) {
    const message =
      caught instanceof Error ? caught.message : 'The Business Term could not be linked.';
    await load();
    error.value = message;
  } finally {
    pending.value = false;
  }
}

async function unlinkTerm(link: DataProductBusinessTerm) {
  if (!(await contributions.check())) return;
  if (pending.value) return;
  pending.value = true;
  error.value = '';
  try {
    await unlinkDataProductBusinessTerm(props.productId, link);
    await load();
  } catch (caught) {
    const message =
      caught instanceof Error ? caught.message : 'The Business Term could not be unlinked.';
    await load();
    error.value = message;
  } finally {
    pending.value = false;
  }
}

async function unlinkAll() {
  if (!(await contributions.check())) return;
  if (pending.value || !canUnlinkAll.value) return;
  pending.value = true;
  error.value = '';
  let failureMessage = '';
  try {
    for (const link of activeLinks.value) {
      await unlinkDataProductBusinessTerm(props.productId, link);
    }
  } catch (caught) {
    failureMessage =
      caught instanceof Error ? caught.message : 'Some Business Terms could not be unlinked.';
  }
  await load();
  if (failureMessage) error.value = failureMessage;
  pending.value = false;
}

async function cancelUnlink(link: DataProductBusinessTerm) {
  if (!(await contributions.check())) return;
  if (pending.value) return;
  pending.value = true;
  error.value = '';
  try {
    await restoreDataProductBusinessTerm(props.productId, link);
    await load();
  } catch (caught) {
    const message =
      caught instanceof Error ? caught.message : 'The unlink proposal could not be cancelled.';
    await load();
    error.value = message;
  } finally {
    pending.value = false;
  }
}

watch(
  () => [
    search.value,
    selectedGlossary.value,
    selectedStatus.value,
    selectedOwner.value,
    sortBy.value,
  ],
  () => {
    page.value = 1;
  },
);
watch(() => props.productId, load, { immediate: true });
const contributions = useContributionAccess(
  'data_product',
  () => ({ resourceId: props.productId }),
  'contribute',
);
</script>

<template>
  <div class="business-context">
    <section
      class="business-context__finder"
      aria-labelledby="business-context-finder-title"
      :aria-busy="loading"
    >
      <header class="business-context__section-header">
        <h2 id="business-context-finder-title">Find and link business terms</h2>
        <p>
          Search for business terms and link them to this data product. Linked terms provide
          business context and a consistent understanding of key concepts across the organization.
        </p>
      </header>

      <label class="business-context__search">
        <MarketplaceIcon name="search" />
        <span class="visually-hidden">Search business terms</span>
        <input v-model="search" type="search" placeholder="Search business terms..." />
      </label>

      <div class="business-context__glossary-chips" aria-label="Filter by glossary">
        <button
          class="business-context__glossary-chip"
          :class="{ 'business-context__glossary-chip--selected': selectedGlossary === '' }"
          type="button"
          :aria-pressed="selectedGlossary === ''"
          @click="selectedGlossary = ''"
        >
          All ({{ loading || error ? '—' : unlinkedTerms.length }})
        </button>
        <button
          v-for="glossary in glossaries.filter((item) => glossaryCounts.has(item.id))"
          :key="glossary.id"
          class="business-context__glossary-chip"
          :class="{
            'business-context__glossary-chip--selected': selectedGlossary === String(glossary.id),
          }"
          type="button"
          :aria-pressed="selectedGlossary === String(glossary.id)"
          @click="
            selectedGlossary = selectedGlossary === String(glossary.id) ? '' : String(glossary.id)
          "
        >
          <EntityIcon entity-type="business_term" size="sm" />{{ glossary.name }} ({{
            glossaryCounts.get(glossary.id)
          }})
        </button>
      </div>

      <div class="business-context__filters">
        <label>
          <span class="visually-hidden">Filter by glossary</span>
          <select v-model="selectedGlossary" aria-label="Filter by glossary">
            <option value="">Glossary</option>
            <option
              v-for="glossary in glossaries.filter((item) => glossaryCounts.has(item.id))"
              :key="glossary.id"
              :value="String(glossary.id)"
            >
              {{ glossary.name }}
            </option>
          </select>
          <MarketplaceIcon name="chevron" />
        </label>
        <label>
          <span class="visually-hidden">Filter by status</span>
          <select v-model="selectedStatus" aria-label="Filter by status">
            <option value="">Status</option>
            <option value="published">Published</option>
            <option value="draft">Working draft</option>
          </select>
          <MarketplaceIcon name="chevron" />
        </label>
        <label>
          <span class="visually-hidden">Filter by owner</span>
          <select v-model="selectedOwner" aria-label="Filter by owner">
            <option value="">Owner</option>
            <option v-for="owner in owners" :key="owner.id" :value="String(owner.id)">
              {{ displayName(owner) }}
            </option>
          </select>
          <MarketplaceIcon name="chevron" />
        </label>
      </div>

      <div v-if="error" class="business-context__error" role="alert">
        <span>{{ error }}</span>
        <button type="button" @click="load">Retry</button>
      </div>
      <p v-else-if="loading" class="business-context__state" role="status">
        Loading business terms...
      </p>
      <template v-else>
        <div class="business-context__result-summary">
          <span
            >{{ availableTerms.length }}
            {{ availableTerms.length === 1 ? 'result' : 'results' }}</span
          >
          <label
            >Sort by:
            <select v-model="sortBy" aria-label="Sort business terms">
              <option value="relevance">Relevance</option>
              <option value="name">Name</option>
            </select>
            <MarketplaceIcon name="chevron" />
          </label>
        </div>

        <ul v-if="pageTerms.length" class="business-context__results">
          <li v-for="term in pageTerms" :key="term.id" class="business-context__result">
            <EntityIcon
              class="business-context__term-icon"
              entity-type="business_term"
              size="lg"
              variant="soft"
            />
            <div class="business-context__term-copy">
              <a :href="`#business-terms/${term.id}`">{{ term.name }}</a>
              <p>{{ term.definition }}</p>
            </div>
            <div class="business-context__term-badges">
              <span class="business-context__badge">{{ glossaryName(term.glossary_id) }}</span>
              <span class="business-context__badge business-context__badge--published"
                >Published</span
              >
            </div>
            <button
              class="business-context__link-button"
              type="button"
              :disabled="pending || loading || Boolean(error)"
              @click="linkTerm(term.id)"
            >
              <MarketplaceIcon name="plus" />Link
            </button>
          </li>
        </ul>
        <p v-else class="business-context__state">No business terms match these filters.</p>

        <footer v-if="pageCount > 0" class="business-context__pagination">
          <span>{{ firstResult }}–{{ lastResult }} of {{ availableTerms.length }} results</span>
          <nav aria-label="Business term search pages">
            <button type="button" aria-label="Previous page" :disabled="page === 1" @click="page--">
              ‹
            </button>
            <template v-for="(item, index) in paginationItems" :key="index">
              <span v-if="item === 'ellipsis'" aria-hidden="true">…</span>
              <button
                v-else
                type="button"
                :aria-label="`Page ${item}`"
                :aria-current="page === item ? 'page' : undefined"
                :class="{ 'business-context__page--current': page === item }"
                @click="page = item"
              >
                {{ item }}
              </button>
            </template>
            <button
              type="button"
              aria-label="Next page"
              :disabled="page === pageCount"
              @click="page++"
            >
              ›
            </button>
          </nav>
        </footer>
      </template>
    </section>

    <aside
      class="business-context__linked"
      aria-labelledby="business-context-linked-title"
      :aria-busy="loading"
    >
      <header class="business-context__linked-header">
        <div class="business-context__section-header">
          <h2 id="business-context-linked-title">
            Linked business terms ({{ loading ? '…' : error ? '—' : activeLinks.length }})
          </h2>
          <p>
            Business terms linked to this data product. These terms help define the business context
            and meaning of the data product.
          </p>
        </div>
        <button
          v-if="canUnlinkAll"
          class="business-context__remove-all"
          type="button"
          :disabled="pending"
          @click="unlinkAll"
        >
          Remove all
        </button>
      </header>

      <p v-if="error" class="business-context__state" role="alert">
        Linked Business Terms are unavailable until the relationship request succeeds.
      </p>
      <p v-else-if="loading" class="business-context__state" role="status">
        Loading linked Business Terms...
      </p>
      <p v-else-if="!activeLinks.length" class="business-context__state">
        No business terms are linked to this data product yet.
      </p>
      <ul v-else class="business-context__linked-list">
        <li v-for="link in activeLinks" :key="link.id" class="business-context__linked-item">
          <EntityIcon
            class="business-context__term-icon"
            entity-type="business_term"
            size="lg"
            variant="soft"
          />
          <div class="business-context__linked-copy">
            <a :href="`#business-terms/${link.business_term_id}`">{{ link.business_term_name }}</a>
            <p>{{ link.business_term_definition }}</p>
            <span v-if="link.state === 'draft'" class="business-context__link-state"
              >Link proposed — publish the Business Term’s working revision to activate it.</span
            >
            <span v-else-if="link.pending_retirement" class="business-context__link-state"
              >Unlink proposed — publish the Business Term’s working revision to remove it.</span
            >
            <div class="business-context__linked-meta">
              <span class="business-context__badge">{{ glossaryName(link.glossary_id) }}</span>
              <span
                v-if="link.state === 'published'"
                class="business-context__badge business-context__badge--published"
                >Published</span
              >
              <span class="business-context__added"
                >Added on {{ formatDate(link.created_at) }} <span aria-hidden="true">·</span> by
                {{ ownerName(link.created_by_user_id) }}</span
              >
            </div>
          </div>
          <div v-if="contributions.allowed.value" class="business-context__unlink-action">
            <button
              v-if="link.pending_retirement"
              class="business-context__icon-button"
              type="button"
              :disabled="
                pending || loading || Boolean(error) || !canManageTerm(link.business_term_id)
              "
              :aria-label="`Cancel unlink proposal for ${link.business_term_name}`"
              @click="cancelUnlink(link)"
            >
              <MarketplaceIcon name="arrow" />
            </button>
            <button
              v-else
              class="business-context__icon-button"
              type="button"
              :disabled="
                pending || loading || Boolean(error) || !canManageTerm(link.business_term_id)
              "
              :aria-label="`Unlink ${link.business_term_name}`"
              :title="
                canManageTerm(link.business_term_id)
                  ? 'Unlink business term'
                  : 'Only the Business Term owner or an admin can unlink this term.'
              "
              @click="unlinkTerm(link)"
            >
              <MarketplaceIcon name="trash" />
            </button>
          </div>
        </li>
      </ul>

      <div class="business-context__reuse-note">
        <span class="business-context__info-icon" aria-hidden="true">i</span>
        <div>
          <p>
            Business terms can be linked to multiple data products and reused across the
            organization.
          </p>
          <a href="#glossary">Go to glossary <MarketplaceIcon name="arrow" /></a>
        </div>
      </div>
    </aside>
  </div>
</template>

<style scoped>
.business-context {
  display: grid;
  grid-template-columns: minmax(0, 1.8fr) minmax(340px, 1.15fr);
  align-items: stretch;
  gap: var(--space-4);
}
.business-context__finder,
.business-context__linked {
  min-width: 0;
  padding: var(--space-4) var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.business-context__finder {
  display: flex;
  flex-direction: column;
}
.business-context__section-header h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
  line-height: var(--line-height-heading);
}
.business-context__section-header p {
  margin: var(--space-1) 0 var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.business-context__linked-header {
  display: flex;
  justify-content: space-between;
  align-items: start;
  gap: var(--space-2);
}
.business-context__remove-all {
  flex: 0 0 auto;
  padding: var(--space-1) var(--space-2);
  border: 0;
  background: transparent;
  color: var(--link-color);
  font: inherit;
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
  cursor: pointer;
}
.business-context__remove-all:hover:not(:disabled) {
  color: var(--link-hover);
  text-decoration: underline;
}
.business-context__remove-all:disabled {
  cursor: not-allowed;
  opacity: var(--disabled-opacity);
}
.business-context__search {
  display: flex;
  min-height: 42px;
  align-items: center;
  gap: var(--space-2);
  padding: 0 var(--space-2);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-primary);
}
.business-context__search:focus-within {
  outline: var(--border-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.business-context__search :deep(.icon) {
  width: 18px;
  height: 18px;
  flex: 0 0 18px;
}
.business-context__search input {
  width: 100%;
  min-width: 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-small);
}
.business-context__search input::placeholder {
  color: var(--fg-muted);
}
.business-context__glossary-chips {
  display: flex;
  gap: var(--space-2);
  margin-top: var(--space-2);
  padding-bottom: var(--space-1);
  overflow-x: auto;
  scrollbar-width: thin;
}
.business-context__glossary-chip {
  display: inline-flex;
  min-height: 32px;
  flex: 0 0 auto;
  align-items: center;
  gap: var(--space-1);
  padding: 0 var(--space-2);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  cursor: pointer;
}
.business-context__glossary-chip :deep(.icon) {
  width: 13px;
  height: 13px;
}
/* Selected terms keep a theme-aware foreground on their tinted surface. */
.business-context__glossary-chip--selected {
  border-color: var(--link-color);
  background: var(--status-success-bg);
  color: var(--link-color);
  font-weight: var(--font-weight-semibold);
}
.business-context__filters {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-top: var(--space-2);
}
.business-context__filters label,
.business-context__result-summary label {
  position: relative;
  display: inline-flex;
  align-items: center;
}
.business-context__filters select {
  min-width: 7.5rem;
  min-height: 32px;
  appearance: none;
  padding: 0 2rem 0 var(--space-2);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-secondary);
  font: inherit;
  font-size: var(--font-size-badge);
  cursor: pointer;
}
.business-context__filters label :deep(.icon),
.business-context__result-summary label :deep(.icon) {
  position: absolute;
  right: var(--space-2);
  width: 14px;
  height: 14px;
  pointer-events: none;
}
.business-context__result-summary {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-2);
  margin-top: var(--space-3);
  padding-bottom: var(--space-2);
  border-bottom: 1px solid var(--border-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.business-context__result-summary label {
  gap: var(--space-1);
  color: var(--fg-secondary);
  white-space: nowrap;
}
.business-context__result-summary select {
  min-height: 30px;
  appearance: none;
  padding: 0 1.5rem 0 var(--space-1);
  border: 0;
  background: transparent;
  color: var(--link-color);
  font: inherit;
  font-weight: var(--font-weight-semibold);
  cursor: pointer;
}
.business-context__results,
.business-context__linked-list {
  display: grid;
  gap: 0;
  margin: 0;
  padding: 0;
  list-style: none;
}
.business-context__result {
  display: grid;
  grid-template-columns: 42px minmax(0, 1fr) auto auto;
  align-items: center;
  gap: var(--space-2);
  min-height: 68px;
  padding: var(--space-2) var(--space-1);
  border-bottom: 1px solid var(--border-subtle);
}
.business-context__term-icon {
  display: grid;
  width: 40px;
  height: 40px;
  place-items: center;
  border-radius: var(--radius-md);
  background: var(--status-success-bg);
  color: var(--action-bg);
}
.business-context__term-icon :deep(.icon) {
  width: 22px;
  height: 22px;
}
.business-context__term-copy,
.business-context__linked-copy {
  min-width: 0;
}
.business-context__term-copy a,
.business-context__linked-copy > a {
  color: var(--fg-heading);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
  text-decoration: none;
}
.business-context__term-copy a:hover,
.business-context__linked-copy > a:hover {
  color: var(--link-hover);
  text-decoration: underline;
}
.business-context__term-copy p,
.business-context__linked-copy > p {
  display: -webkit-box;
  overflow: hidden;
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}
.business-context__term-badges {
  display: flex;
  flex-wrap: wrap;
  justify-content: end;
  gap: var(--space-1);
}
.business-context__badge {
  display: inline-flex;
  min-height: 24px;
  align-items: center;
  padding: 0 var(--space-2);
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  white-space: nowrap;
}
.business-context__badge--published {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.business-context__link-button {
  display: inline-flex;
  min-width: 90px;
  min-height: 38px;
  align-items: center;
  justify-content: center;
  gap: var(--space-1);
  padding: 0 var(--space-2);
  border: 1px solid var(--link-color);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--link-color);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
  cursor: pointer;
}
.business-context__link-button :deep(.icon) {
  width: 17px;
  height: 17px;
}
.business-context__link-button:hover:not(:disabled),
.business-context__icon-button:hover:not(:disabled) {
  background: var(--status-success-bg);
}
.business-context__link-button:disabled,
.business-context__icon-button:disabled {
  cursor: not-allowed;
  opacity: var(--disabled-opacity);
}
.business-context__pagination {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-2);
  margin-top: auto;
  padding-top: var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.business-context__pagination nav {
  display: flex;
  align-items: center;
  gap: var(--space-1);
}
.business-context__pagination button {
  display: grid;
  min-width: 30px;
  height: 30px;
  place-items: center;
  padding: 0 var(--space-1);
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  cursor: pointer;
}
.business-context__pagination button:disabled {
  color: var(--fg-secondary);
  cursor: not-allowed;
  opacity: var(--disabled-opacity);
}
.business-context__pagination .business-context__page--current {
  border-color: var(--link-color);
  background: var(--status-success-bg);
  color: var(--link-color);
  font-weight: var(--font-weight-semibold);
}
.business-context__linked-list {
  gap: var(--space-2);
}
.business-context__linked-item {
  display: grid;
  grid-template-columns: 42px minmax(0, 1fr) auto;
  align-items: start;
  gap: var(--space-2);
  padding: var(--space-2);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
}
.business-context__linked-item .business-context__term-icon {
  margin-top: 1px;
}
.business-context__linked-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1);
  margin-top: var(--space-2);
}
.business-context__added {
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
}
.business-context__link-state {
  display: block;
  margin-top: var(--space-1);
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
  line-height: var(--line-height-body);
}
.business-context__unlink-action {
  display: flex;
}
.business-context__icon-button {
  display: grid;
  width: 38px;
  height: 38px;
  place-items: center;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-primary);
  cursor: pointer;
}
.business-context__icon-button :deep(.icon) {
  width: 17px;
  height: 17px;
}
.business-context__reuse-note {
  display: flex;
  gap: var(--space-2);
  margin-top: var(--space-3);
  padding: var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
}
.business-context__info-icon {
  display: grid;
  width: 26px;
  height: 26px;
  flex: 0 0 26px;
  place-items: center;
  border-radius: var(--radius-pill);
  background: var(--action-bg);
  color: var(--action-text);
  font-weight: var(--font-weight-semibold);
}
.business-context__reuse-note p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
.business-context__reuse-note a {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  margin-top: var(--space-2);
  color: var(--link-color);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
  text-decoration: none;
}
.business-context__reuse-note a:hover {
  text-decoration: underline;
}
.business-context__reuse-note a :deep(.icon) {
  width: 15px;
  height: 15px;
}
.business-context__state,
.business-context__error {
  padding: var(--space-3) 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.business-context__error {
  color: var(--status-danger);
}
.business-context__error button {
  margin-left: var(--space-2);
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--link-color);
  font: inherit;
  font-weight: var(--font-weight-semibold);
  text-decoration: underline;
  cursor: pointer;
}
.visually-hidden {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}

@media (max-width: 900px) {
  .business-context {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 600px) {
  .business-context__finder,
  .business-context__linked {
    padding: var(--space-3);
  }
  .business-context__linked-header {
    flex-direction: column;
  }
  .business-context__result {
    grid-template-columns: 40px minmax(0, 1fr) auto;
  }
  .business-context__term-badges {
    grid-column: 2;
    justify-content: start;
  }
  .business-context__link-button {
    grid-column: 3;
    grid-row: 1 / span 2;
    min-width: 72px;
  }
  .business-context__linked-item {
    grid-template-columns: 36px minmax(0, 1fr) auto;
    gap: var(--space-1);
    padding: var(--space-2) var(--space-1);
  }
  .business-context__linked-item .business-context__term-icon {
    width: 34px;
    height: 34px;
  }
  .business-context__linked-meta {
    align-items: start;
  }
  .business-context__added {
    flex-basis: 100%;
  }
}
</style>

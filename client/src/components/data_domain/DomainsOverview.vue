<script setup lang="ts">
import { branding } from '../../services/branding';
import MarketplacePage from '../shared/MarketplacePage.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import { usePersistentViewState } from '../../composables/usePersistentViewState';
import { lazyComponent } from '../shared/lazyComponent';
const ManageTagsDialog = lazyComponent(() => import('../tags/ManageTagsDialog.vue'));
const managingTags = ref(false);
import { computed, nextTick, onMounted, ref } from 'vue';
import CreateDomainPage from './CreateDomainPage.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import DomainIconBadge from './DomainIconBadge.vue';
import UserLink from '../shared/UserLink.vue';
import MarketplaceIconAction from '../shared/MarketplaceIconAction.vue';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import MarketplacePrimaryAction from '../shared/MarketplacePrimaryAction.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import MarketplaceSelectFilter from '../shared/MarketplaceSelectFilter.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import { useConfirmedDeletion } from '../../composables/useConfirmedDeletion';
import { getUserIdentities, type User } from '../../services/auth';
import { deleteDomain, listDomains, listManagedDomains, type Domain } from '../../services/domains';

const props = defineProps<{ currentUser: User | null; parentDomain?: Domain }>();
const emit = defineEmits<{ changed: [] }>();
const canManageCollection = computed(
  () =>
    !!props.currentUser &&
    (props.currentUser.role === 'admin' ||
      props.parentDomain?.functional_owner_id === props.currentUser.id),
);
const creating = ref(false);
const editingDomain = ref<Domain | null>(null);
const domains = ref<Domain[]>([]);
const deleteDialog = ref<HTMLDialogElement | null>(null);
const { deletingId, deleteError, pendingRecord, confirmationMessage, request, cancel, confirm } =
  useConfirmedDeletion(
    domains,
    deleteDomain,
    (domain) => `domain "${domain.name}"`,
    (domain) =>
      `Delete domain "${domain.name}" and all its child domains, glossaries, business terms, data products and use cases? Linked users will be kept and their domain assignments cleared. This cannot be undone.`,
  );
const ownerNames = ref(new Map<number, string>());
const loading = ref(true);
const error = ref('');
const searchQuery = ref('');
const selectedOwner = ref('all');

const owners = computed(() => {
  const ownerIds = new Set(domains.value.map((domain) => domain.functional_owner_id));
  return [...ownerIds]
    .map((id) => ({ id, name: ownerNames.value.get(id) ?? 'Unknown user' }))
    .sort((first, second) => first.name.localeCompare(second.name));
});
const ownerFilterOptions = computed(() => [
  { value: 'all', label: 'All owners' },
  ...owners.value.map((owner) => ({ value: String(owner.id), label: owner.name })),
]);

const filteredDomains = computed(() => {
  const query = searchQuery.value.trim().toLocaleLowerCase();
  return domains.value.filter((domain) => {
    const ownerName = ownerNames.value.get(domain.functional_owner_id) ?? 'Unknown user';
    const matchesSearch =
      !query ||
      `${domain.name} ${domain.description} ${ownerName}`.toLocaleLowerCase().includes(query);
    const matchesOwner =
      selectedOwner.value === 'all' || domain.functional_owner_id === Number(selectedOwner.value);
    return matchesSearch && matchesOwner;
  });
});

function clearFilters() {
  searchQuery.value = '';
  selectedOwner.value = 'all';
}

async function loadDomains() {
  loading.value = true;
  error.value = '';
  try {
    // The detail tab includes direct children only, never siblings or grandchildren.
    const loadedDomains = props.parentDomain
      ? (await listDomains()).filter((domain) => domain.parent_domain_id === props.parentDomain?.id)
      : await listManagedDomains();
    const users = loadedDomains.length
      ? await getUserIdentities(loadedDomains.map((domain) => domain.functional_owner_id))
      : [];
    ownerNames.value = new Map(
      users.map((user) => [
        user.id,
        [user.firstname, user.lastname].filter(Boolean).join(' ') || user.username,
      ]),
    );
    domains.value = loadedDomains;
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'Unable to load domains.';
  } finally {
    loading.value = false;
  }
}

// Restore this collection before request and pagination-reset watchers are installed.
usePersistentViewState(
  props.parentDomain ? `domains/${props.parentDomain.id}/subdomains` : 'admin/domains',
  { q: searchQuery, owner: selectedOwner },
  {},
);

onMounted(loadDomains);

function finishCreating() {
  creating.value = false;
  emit('changed');
  void loadDomains();
}

function finishEditing() {
  editingDomain.value = null;
  emit('changed');
  void loadDomains();
}

async function removeDomain(domain: Domain) {
  request(domain);
  await nextTick();
  deleteDialog.value?.showModal();
}

function closeDeleteDialog() {
  if (deletingId.value !== null) return;
  deleteDialog.value?.close();
  cancel();
}

async function confirmDeleteDomain() {
  if (await confirm()) {
    closeDeleteDialog();
    emit('changed');
    await loadDomains();
  }
}
</script>

<template>
  <CreateDomainPage
    v-if="creating && currentUser && canManageCollection"
    :current-user="currentUser"
    :parent-domain="parentDomain"
    @created="finishCreating"
    @cancel="creating = false"
  />
  <CreateDomainPage
    v-else-if="editingDomain && currentUser && canManageCollection"
    :current-user="currentUser"
    :domain="editingDomain"
    :parent-domain="parentDomain"
    @updated="finishEditing"
    @cancel="editingDomain = null"
  />
  <MarketplacePage
    as="section"
    v-else
    class="domains"
    aria-labelledby="domains-title"
    :aria-busy="loading"
    hero-family="domain"
    :embedded="!!parentDomain"
    breadcrumb-route="admin/domains"
    ><template #header
      ><MarketplacePageHeader
        embedded
        hero-family="domain"
        action-scope="page"
        eyebrow="Domains"
        :title="`Business domains at ${branding.organization_short_name}`"
        description="Explore the domains that organise our data products, business terms and use cases."
        title-id="domains-title"
      >
        <template #action>
          <MarketplacePrimaryAction
            label="Create new domain"
            :disabled="loading || deletingId !== null"
            @click="creating = true"
          />
          <button
            v-if="currentUser?.role === 'admin'"
            type="button"
            class="button button-secondary"
            @click="managingTags = true"
          >
            Manage tags
          </button>
        </template>
      </MarketplacePageHeader></template
    >
    <div class="domains-page">
      <header v-if="parentDomain" class="domains-subdomains-header">
        <div>
          <h2 id="domains-title">Sub domains</h2>
          <p>Domains directly within {{ parentDomain.name }}.</p>
        </div>
        <MarketplacePrimaryAction
          v-if="canManageCollection"
          label="Add new subdomain"
          :disabled="loading || deletingId !== null"
          @click="creating = true"
        />
      </header>
      <section class="domains-toolbar" aria-label="Search and filter domains">
        <MarketplaceSearchField
          id="domain-search"
          v-model="searchQuery"
          label="Search domains"
          placeholder="Search domains, descriptions or owners..."
          :disabled="loading"
        />
        <div class="domains-toolbar__secondary">
          <MarketplaceSelectFilter
            v-model="selectedOwner"
            label="Filter by owner"
            :options="ownerFilterOptions"
            :disabled="loading || owners.length === 0"
          />
          <span v-if="!loading && !error" class="domains-count" aria-live="polite">
            {{ filteredDomains.length }} {{ filteredDomains.length === 1 ? 'domain' : 'domains' }}
          </span>
        </div>
      </section>

      <div v-if="loading" class="loading-state" role="status">
        <span class="loading-state__bar"></span>
        <span>Loading domains...</span>
      </div>
      <div v-else-if="error" class="message-state">
        <p role="alert">Domains could not be loaded. Please try again.</p>
        <button
          type="button"
          class="secondary-button"
          aria-label="Retry loading domains"
          @click="loadDomains"
        >
          Retry
        </button>
      </div>
      <section
        v-else-if="domains.length === 0"
        class="empty-state marketplace-empty-panel"
        aria-labelledby="empty-domains-title"
      >
        <div class="empty-state__icon"><EntityIcon entity-type="data_domain" size="sm" /></div>
        <h2 class="marketplace-empty-heading" id="empty-domains-title">
          {{ parentDomain ? 'No subdomains have been created' : 'No domains have been created' }}
        </h2>
        <p class="marketplace-empty-description">
          {{
            parentDomain
              ? 'No domains are directly within this domain yet.'
              : 'Create the first business domain to start organising data products, business terms and use cases.'
          }}
        </p>
        <MarketplacePrimaryAction
          v-if="canManageCollection"
          :label="parentDomain ? 'Add new subdomain' : 'Create new domain'"
          :disabled="deletingId !== null"
          @click="creating = true"
        />
      </section>
      <section
        v-else-if="filteredDomains.length === 0"
        class="empty-state marketplace-empty-panel"
        aria-labelledby="empty-results-title"
      >
        <div class="empty-state__icon"><MarketplaceIcon name="search" /></div>
        <h2 class="marketplace-empty-heading" id="empty-results-title">
          No domains match your filters
        </h2>
        <p class="marketplace-empty-description">
          Try a broader search term or remove one of the filters.
        </p>
        <button class="secondary-button" type="button" @click="clearFilters">Clear filters</button>
      </section>

      <section v-else class="domains-results" aria-label="Domain results">
        <MarketplaceTableSurface label="Domains table">
          <caption class="sr-only">
            Domains, their descriptions, functional owners and available actions.
          </caption>
          <colgroup>
            <col class="number-column" />
            <col class="domain-column" />
            <col class="description-column" />
            <col class="owner-column" />
            <col v-if="canManageCollection" class="actions-column" />
          </colgroup>
          <thead>
            <tr>
              <th scope="col">#</th>
              <th scope="col">Domain</th>
              <th scope="col">Description</th>
              <th scope="col">Functional owner</th>
              <th v-if="canManageCollection" scope="col" class="actions-heading">
                <span class="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(domain, index) in filteredDomains" :key="domain.id">
              <td class="row-number">{{ index + 1 }}</td>
              <td>
                <div class="domain-identity">
                  <DomainIconBadge :icon="domain.icon" size="medium" />
                  <a
                    v-if="parentDomain"
                    class="domain-identity__name"
                    :href="`#domains/${domain.id}`"
                    >{{ domain.name }}</a
                  >
                  <span v-else class="domain-identity__name">{{ domain.name }}</span>
                </div>
              </td>
              <td>
                <p class="domain-description">
                  {{ domain.description || 'No description available' }}
                </p>
              </td>
              <td>
                <UserLink
                  :user-id="domain.functional_owner_id"
                  :display-name="ownerNames.get(domain.functional_owner_id) ?? 'Unknown user'"
                  show-avatar
                />
              </td>
              <td v-if="canManageCollection" class="actions-cell">
                <div class="row-actions">
                  <MarketplaceIconAction
                    name="pencil"
                    :label="`Edit ${domain.name}`"
                    :disabled="deletingId !== null"
                    @click="editingDomain = domain"
                  />
                  <MarketplaceIconAction
                    name="trash"
                    :label="
                      deletingId === domain.id ? `Deleting ${domain.name}` : `Delete ${domain.name}`
                    "
                    :title="deletingId === domain.id ? 'Deleting...' : `Delete ${domain.name}`"
                    :disabled="deletingId !== null"
                    danger
                    @click="removeDomain(domain)"
                  />
                </div>
              </td>
            </tr>
          </tbody>
        </MarketplaceTableSurface>
        <footer class="domains-results__footer">
          Showing {{ filteredDomains.length ? '1' : '0' }}–{{ filteredDomains.length }} of
          {{ filteredDomains.length }} {{ filteredDomains.length === 1 ? 'domain' : 'domains' }}
        </footer>
      </section>
      <dialog
        ref="deleteDialog"
        class="domain-delete-dialog"
        aria-labelledby="delete-domain-title"
        aria-describedby="delete-domain-description"
        :aria-busy="deletingId !== null"
        @cancel.prevent="closeDeleteDialog"
        @close="cancel"
      >
        <h2 id="delete-domain-title">
          Delete domain<span v-if="pendingRecord"> "{{ pendingRecord.name }}"</span>?
        </h2>
        <p id="delete-domain-description">{{ confirmationMessage }}</p>
        <p v-if="deleteError" class="delete-error" role="alert">{{ deleteError }}</p>
        <div class="dialog-actions">
          <button
            class="button button-secondary"
            type="button"
            autofocus
            :disabled="deletingId !== null"
            @click="closeDeleteDialog"
          >
            Cancel
          </button>
          <button
            class="button button-danger domain-delete-dialog__confirm"
            type="button"
            :disabled="deletingId !== null"
            @click="confirmDeleteDomain"
          >
            {{ deletingId !== null ? 'Deleting...' : 'Delete domain' }}
          </button>
        </div>
      </dialog>
    </div>
  </MarketplacePage>
  <ManageTagsDialog v-if="managingTags" @close="managingTags = false" />
</template>

<style scoped>
.domains {
  min-width: 0;
  padding-bottom: var(--space-9);
}

.domains-page {
  overflow-x: clip;
}

.domains-subdomains-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
  margin-bottom: var(--space-5);
}

.domains-subdomains-header p {
  color: var(--fg-secondary);
}

.secondary-button {
  display: inline-flex;
  min-height: 42px;
  align-items: center;
  justify-content: center;
  padding: var(--space-2) var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: 600;
}

.domains-toolbar {
  margin-bottom: var(--space-4);
}

.domains-toolbar__secondary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
  margin-top: var(--space-4);
}

.domains-count {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  font-variant-numeric: tabular-nums;
}

.domains-results {
  min-width: 0;
}

.number-column {
  width: 56px;
}
.domain-column {
  width: 22%;
}
.description-column {
  width: auto;
}
.owner-column {
  width: 21%;
}
.actions-column {
  width: 128px;
}

.row-number {
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
  font-variant-numeric: tabular-nums;
}

.domain-identity,
.owner-cell {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-3);
}

.domain-identity__name {
  color: var(--fg-primary);
  font-size: var(--font-size-control);
  font-weight: 600;
}

.domain-description {
  display: -webkit-box;
  overflow: hidden;
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: 1.45;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
}

.owner-cell__name {
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: 600;
}

.actions-heading,
.actions-cell {
  text-align: right;
  white-space: nowrap;
}

.row-actions {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
}

.domains-results__footer {
  padding-top: var(--space-4);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  font-variant-numeric: tabular-nums;
}

.empty-state,
.message-state,
.loading-state {
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.message-state,
.loading-state {
  display: flex;
  min-height: 15rem;
  flex-direction: column;
  align-items: flex-start;
  justify-content: center;
  gap: var(--space-3);
  padding: var(--space-7);
}

.empty-state > p,
.message-state > p {
  max-width: 42rem;
  color: var(--fg-secondary);
}

.message-state > p {
  font-size: var(--font-size-small);
}

.empty-state__icon {
  display: grid;
  width: 48px;
  height: 48px;
  place-items: center;
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  color: var(--link-color);
}

.secondary-button:hover:not(:disabled) {
  border-color: var(--focus-ring);
  background: var(--bg-subtle);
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

.domain-delete-dialog {
  max-height: calc(100dvh - var(--space-6));
  overflow-y: auto;
  overflow-wrap: anywhere;
}

.domain-delete-dialog .dialog-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-2);
}

.domain-delete-dialog__confirm {
  /* Confirm destructive changes with the dedicated filled-action palette. */
  border-color: var(--action-danger-bg);
  background: var(--action-danger-bg);
  color: var(--action-text);
}

.domain-delete-dialog__confirm:hover:not(:disabled) {
  background: var(--action-danger-bg-hover);
}

.domain-delete-dialog .delete-error {
  margin-top: var(--space-3);
  margin-bottom: var(--space-3);
  color: var(--status-danger);
  overflow-wrap: anywhere;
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

@media (max-width: 720px) {
  .domains {
    padding-bottom: var(--space-7);
  }
  .domains-toolbar__secondary {
    align-items: stretch;
    flex-direction: column;
  }
  .domains-toolbar__secondary :deep(.owner-filter) {
    width: min(100%, 18rem);
  }
  .domains-count {
    align-self: flex-end;
    white-space: nowrap;
  }
  .message-state {
    min-height: 13rem;
    padding: var(--space-5);
  }
}

@media (prefers-reduced-motion: reduce) {
  *,
  *::before,
  *::after {
    scroll-behavior: auto !important;
    animation-duration: 0.01ms !important;
    transition-duration: 0.01ms !important;
  }
}
</style>

<script setup lang="ts">
import { branding } from '../../services/branding';
import MarketplacePage from '../shared/MarketplacePage.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import { usePersistentViewState } from '../../composables/usePersistentViewState';
import { computed, nextTick, onMounted, ref } from 'vue';
import CreateApplicationDomainPage from './CreateApplicationDomainPage.vue';
import ApplicationDomainExplorer from './ApplicationDomainExplorer.vue';
import type { ApplicationDomainNodeAction, SourceSystemNodeAction } from './applicationDomainNode';
import type { SourceSystem, ExplorerSource } from '../../services/sourceSystems';
import {
  listSourceSystems,
  listPublicExplorerSources,
  getSourceSystem,
  updateSourceSystem,
} from '../../services/sourceSystems';
import { getEffectiveCapabilitiesForResources } from '../../services/authorization';
import { confirmAction } from '../../composables/useActionConfirmation';
import { requestUnsavedAction } from '../../composables/useUnsavedChanges';
import SourceSystemForm from '../source_system/SourceSystemForm.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import UserLink from '../shared/UserLink.vue';
import MarketplaceIconAction from '../shared/MarketplaceIconAction.vue';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import MarketplacePrimaryAction from '../shared/MarketplacePrimaryAction.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import MarketplaceSelectFilter from '../shared/MarketplaceSelectFilter.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import { useConfirmedDeletion } from '../../composables/useConfirmedDeletion';
import { getUserIdentities, type User } from '../../services/auth';
import {
  deleteApplicationDomain as deleteDomain,
  listApplicationDomains,
  type ApplicationDomain as Domain,
} from '../../services/applicationDomains';

const props = defineProps<{ currentUser?: User; managed?: boolean }>();
const emit = defineEmits<{ navigate: [route: string] }>();
// Keep the overview's search, ownership filter and editing state local to this visit.
const creating = ref(false);
const creatingParentId = ref<number | null>(null);
const editingDomain = ref<Domain | null>(null);
const domains = ref<Domain[]>([]);
const sourceSystems = ref<ExplorerSource[]>([]);
const editableSourceIds = ref(new Set<number>());
const sourceActionError = ref('');
const sourceActionBusy = ref(false);
const editingSource = ref<SourceSystem | null>(null);
const sourceDialog = ref<HTMLDialogElement | null>(null);
const sourcesUnavailable = ref(false);
const sourceSystemCounts = computed(() => {
  // List rows use public aggregates when supplied, otherwise count the loaded direct associations.
  const counts = new Map<number, number>();
  for (const source of sourceSystems.value) {
    if (source.application_domain_id == null) continue;
    counts.set(source.application_domain_id, (counts.get(source.application_domain_id) ?? 0) + 1);
  }
  return new Map(
    domains.value.map((domain) => [
      domain.id,
      domain.source_system_count ??
        (sourcesUnavailable.value ? null : (counts.get(domain.id) ?? 0)),
    ]),
  );
});
const selectedDomainId = ref<number | null>(null);
const explorer = ref<InstanceType<typeof ApplicationDomainExplorer> | null>(null);
const hasExpandableDomains = computed(() => {
  return domains.value.length > 0;
});
const expandedAll = computed(
  () =>
    hasExpandableDomains.value && (explorer.value?.areAllExpanded() ?? domains.value.length <= 24),
);
type DomainsView = 'map' | 'list';
const viewPreferenceKey = 'marketplace.application-domains.view';
function preferredView(): DomainsView {
  // Blocked preferences must not prevent browsing Application Domains.
  try {
    return window.localStorage.getItem(viewPreferenceKey) === 'list' ? 'list' : 'map';
  } catch {
    return 'map';
  }
}
const viewMode = ref<DomainsView>(preferredView());
const mapView = computed(() => viewMode.value === 'map');
const parentNames = computed(
  () => new Map(domains.value.map((domain) => [domain.id, domain.name])),
);
const deleteDialog = ref<HTMLDialogElement | null>(null);
const { deletingId, deleteError, pendingRecord, confirmationMessage, request, cancel, confirm } =
  useConfirmedDeletion(
    domains,
    deleteDomain,
    (domain) => `application domain "${domain.name}"`,
    (domain) =>
      `Delete application domain "${domain.name}" and all its child application domains? Users and data domains will be kept. This cannot be undone.`,
  );
const ownerNames = ref(new Map<number, string>());
const loading = ref(true);
const error = ref('');
const searchQuery = ref('');
const selectedOwner = ref('all');

// Resolve owner filters from the people actually assigned to application domains.
const owners = computed(() => {
  const ownerIds = new Set(domains.value.map((domain) => domain.application_domain_owner_id));
  return [...ownerIds]
    .map((id) => ({ id, name: ownerNames.value.get(id) ?? 'Unknown user' }))
    .sort((first, second) => first.name.localeCompare(second.name));
});
const ownerFilterOptions = computed(() => [
  { value: 'all', label: 'All owners' },
  ...owners.value.map((owner) => ({ value: String(owner.id), label: owner.name })),
]);

// Search domain metadata and owner names without changing the stored catalogue.
const filteredDomains = computed(() => {
  const query = searchQuery.value.trim().toLocaleLowerCase();
  return domains.value.filter((domain) => {
    const ownerName = ownerNames.value.get(domain.application_domain_owner_id) ?? 'Unknown user';
    const matchesSearch =
      !query ||
      `${domain.name} ${domain.description} ${ownerName}`.toLocaleLowerCase().includes(query) ||
      (mapView.value &&
        sourceSystems.value.some(
          (source) =>
            source.application_domain_id === domain.id &&
            `${source.name} ${source.source_type} ${source.description ?? ''}`
              .toLocaleLowerCase()
              .includes(query),
        ));
    const matchesOwner =
      selectedOwner.value === 'all' ||
      domain.application_domain_owner_id === Number(selectedOwner.value);
    return matchesSearch && matchesOwner;
  });
});

function clearFilters() {
  // Restore the full application-domain inventory.
  searchQuery.value = '';
  selectedOwner.value = 'all';
}

async function loadDomains() {
  // Refresh domain metadata and accountable people before rebuilding the explorer.
  loading.value = true;
  error.value = '';
  try {
    const loadedDomains = await listApplicationDomains(props.managed);
    const users = loadedDomains.length
      ? await getUserIdentities(loadedDomains.map((domain) => domain.application_domain_owner_id))
      : [];
    ownerNames.value = new Map(
      users.map((user) => [
        user.id,
        [user.firstname, user.lastname].filter(Boolean).join(' ') || user.username,
      ]),
    );
    domains.value = loadedDomains;
    if (!loadedDomains.some((domain) => domain.id === selectedDomainId.value)) {
      selectedDomainId.value =
        loadedDomains.find((domain) => domain.parent_application_domain_id == null)?.id ??
        loadedDomains[0]?.id ??
        null;
    }
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'Unable to load domains.';
  } finally {
    loading.value = false;
  }
  // One bounded, paginated catalogue read supplies source-system associations for every node.
  try {
    const loadedSources: ExplorerSource[] = [];
    const pageSize = 100;
    let offset = 0;
    let total = 0;
    do {
      const page = props.currentUser
        ? await listSourceSystems({ offset, limit: pageSize })
        : await listPublicExplorerSources(offset, pageSize);
      loadedSources.push(...page.items);
      total = page.total;
      offset += page.items.length;
      if (page.items.length === 0 && offset < total) {
        throw new Error('Source-system results could not be fully loaded.');
      }
    } while (offset < total);
    sourceSystems.value = loadedSources;
    sourcesUnavailable.value = false;
  } catch {
    sourceSystems.value = [];
    sourcesUnavailable.value = true;
  }
  const missingOwners = [
    ...new Set(
      sourceSystems.value.flatMap((source) =>
        source.application_owner_id != null && !ownerNames.value.has(source.application_owner_id)
          ? [source.application_owner_id]
          : [],
      ),
    ),
  ];
  if (missingOwners.length) {
    try {
      const identities = await getUserIdentities(missingOwners);
      ownerNames.value = new Map([
        ...ownerNames.value,
        ...identities.map(
          (identity) =>
            [
              identity.id,
              [identity.firstname, identity.lastname].filter(Boolean).join(' ') ||
                identity.username,
            ] as const,
        ),
      ]);
    } catch {
      sourceActionError.value = 'Source-system owner names could not be loaded. Reload to retry.';
    }
  }
  // Resolve scoped editing once per catalogue load; custodians retain their separate Asset permissions.
  editableSourceIds.value = new Set();
  if (props.currentUser?.role === 'admin') {
    editableSourceIds.value = new Set(sourceSystems.value.map((source) => source.id));
  } else if (props.currentUser && sourceSystems.value.length) {
    try {
      const page = await getEffectiveCapabilitiesForResources(
        'source_system',
        sourceSystems.value.map((source) => source.id),
      );
      editableSourceIds.value = new Set(
        page.items.filter((item) => item.capabilities.edit).map((item) => item.resource_id),
      );
    } catch {
      sourceActionError.value =
        'Source-system editing permissions could not be loaded. Reload to retry.';
    }
  }
}

async function handleSourceAction(action: SourceSystemNodeAction, source: ExplorerSource) {
  // Read-only source details use the catalogue route; mutations reuse the canonical form and API.
  if (action === 'details') {
    emit('navigate', `source-systems/${source.id}`);
    return;
  }
  if (sourceActionBusy.value) return;
  sourceActionError.value = '';
  if (
    action === 'detach' &&
    !(await confirmAction(
      `Remove ${source.name} from its application domain? The source system and its assets will be kept.`,
      'Remove association',
    ))
  )
    return;
  sourceActionBusy.value = true;
  try {
    if (action === 'detach') {
      const saved = await updateSourceSystem(source.id, { application_domain_id: null });
      applySourceUpdate(saved);
    } else {
      editingSource.value = await getSourceSystem(source.id);
      await nextTick();
      sourceDialog.value?.showModal();
    }
  } catch (error) {
    sourceActionError.value =
      error instanceof Error ? error.message : 'The source-system action could not be completed.';
  } finally {
    sourceActionBusy.value = false;
  }
}
function finishSourceEditing(source: SourceSystem) {
  // Replace only the saved source so its association and selected details update without a page reload.
  applySourceUpdate(source);
  sourceDialog.value?.close();
  editingSource.value = null;
}
function applySourceUpdate(source: SourceSystem) {
  // Keep both affected domains' direct counts consistent with a saved reassignment or detach.
  const previous = sourceSystems.value.find((item) => item.id === source.id);
  const affected = new Set([previous?.application_domain_id, source.application_domain_id]);
  sourceSystems.value = sourceSystems.value.map((item) => (item.id === source.id ? source : item));
  domains.value = domains.value.map((domain) =>
    affected.has(domain.id) && domain.source_system_count != null
      ? {
          ...domain,
          source_system_count: sourceSystems.value.filter(
            (item) => item.application_domain_id === domain.id,
          ).length,
        }
      : domain,
  );
}
function closeSourceEditing() {
  sourceDialog.value?.close();
  editingSource.value = null;
}

// Restore this collection before request and pagination-reset watchers are installed.
usePersistentViewState(
  ['application-domains', 'admin/application-domains'],
  { q: searchQuery, owner: selectedOwner },
  {},
);

onMounted(loadDomains);

function finishCreating(domain: Domain) {
  // Focus and reveal a new domain immediately after the server creates it.
  creating.value = false;
  creatingParentId.value = null;
  selectedDomainId.value = domain.id;
  void loadDomains();
}

function finishEditing() {
  // Replace the overview's stale metadata after saving an edit.
  editingDomain.value = null;
  void loadDomains();
}

function setViewMode(mode: DomainsView) {
  // Keep the map/list choice across visits without changing the route.
  viewMode.value = mode;
  try {
    window.localStorage.setItem(viewPreferenceKey, mode);
  } catch {
    // The chosen view remains usable for this visit.
  }
}

function startCreating(parentId: number | null = null) {
  // Reuse the existing create form while optionally attaching a new child domain.
  creatingParentId.value = parentId;
  creating.value = true;
}

function handleExplorerAction(action: ApplicationDomainNodeAction, domain: Domain) {
  // The map delegates every mutation to existing forms and server-authorized workflows.
  if (action === 'details') {
    emit('navigate', `application-domains/${domain.id}`);
  } else if (action === 'edit') {
    editingDomain.value = domain;
  } else if (action === 'add-child') {
    startCreating(domain.id);
  } else if (action === 'delete') {
    void removeDomain(domain);
  }
}

function toggleAllBranches() {
  // A single toolbar control expands or collapses the authoritative hierarchy.
  if (!hasExpandableDomains.value) return;
  if (expandedAll.value) explorer.value?.collapseAll();
  else explorer.value?.expandAll();
}

async function removeDomain(domain: Domain) {
  // Ask for explicit confirmation before removing this complete branch.
  request(domain);
  await nextTick();
  deleteDialog.value?.showModal();
}

function closeDeleteDialog() {
  // Keep confirmation visible until any pending deletion has finished.
  if (deletingId.value !== null) return;
  deleteDialog.value?.close();
  cancel();
}

async function confirmDeleteDomain() {
  // Reload descendants as well as the selected row after successful branch deletion.
  if (await confirm()) {
    closeDeleteDialog();
    await loadDomains();
  }
}
</script>

<template>
  <CreateApplicationDomainPage
    v-if="creating && currentUser"
    :current-user="currentUser"
    :initial-parent-id="creatingParentId"
    @created="finishCreating"
    @cancel="
      creating = false;
      creatingParentId = null;
    "
  />
  <CreateApplicationDomainPage
    v-else-if="editingDomain && currentUser"
    :current-user="currentUser"
    :domain="editingDomain"
    @updated="finishEditing"
    @cancel="editingDomain = null"
  />
  <MarketplacePage
    as="section"
    v-else
    class="domains"
    aria-labelledby="domains-title"
    :aria-busy="loading"
    hero-family="application-domain"
    background="image"
    title-id="domains-title"
    hero-class="application-domains-hero"
    hero-inner-class="application-domains-header"
    breadcrumb-route="application-domains"
    ><template #header
      ><MarketplacePageHeader
        hero-family="application-domain"
        embedded
        action-scope="page"
        variant="banner"
        :title="`Application domains at ${branding.organization_short_name}`"
        description="Explore the fields, industries and areas of activity our software serves."
        title-id="domains-title"
        :show-brand-statement="true"
      >
        <template #action>
          <MarketplacePrimaryAction
            v-if="currentUser?.role === 'admin'"
            label="Create application domain"
            :disabled="loading || deletingId !== null"
            @click="startCreating()"
          />
        </template> </MarketplacePageHeader
    ></template>
    <div class="domains-page">
      <p v-if="sourceActionError" class="delete-error" role="alert">{{ sourceActionError }}</p>
      <p v-if="sourceActionBusy" role="status">Updating source system...</p>
      <p v-if="sourcesUnavailable" class="delete-error" role="alert">
        Source systems could not be loaded.
        <button type="button" class="secondary-button" @click="loadDomains">
          Retry source systems
        </button>
      </p>
      <dialog
        v-if="editingSource"
        ref="sourceDialog"
        class="source-edit-dialog"
        aria-labelledby="explorer-source-edit-title"
        @cancel.prevent="requestUnsavedAction(closeSourceEditing)"
      >
        <template v-if="editingSource">
          <h2 id="explorer-source-edit-title">Edit source system</h2>
          <SourceSystemForm
            :system="editingSource"
            :source-types="[]"
            @saved="finishSourceEditing"
            @cancel="closeSourceEditing"
          />
        </template>
      </dialog>
      <section class="domains-toolbar" aria-label="Search and filter application domains">
        <MarketplaceSearchField
          id="domain-search"
          v-model="searchQuery"
          label="Search application domains"
          placeholder="Search application domains, descriptions or owners..."
          :disabled="loading"
        />
        <div class="domains-toolbar__views" role="group" aria-label="Application domain view">
          <button
            type="button"
            :aria-pressed="mapView"
            :class="{ 'is-active': mapView }"
            @click="setViewMode('map')"
          >
            Map view
          </button>
          <button
            type="button"
            :aria-pressed="!mapView"
            :class="{ 'is-active': !mapView }"
            @click="setViewMode('list')"
          >
            List view
          </button>
        </div>
        <div class="domains-toolbar__owner">
          <MarketplaceSelectFilter
            v-model="selectedOwner"
            label="Filter by owner"
            :options="ownerFilterOptions"
            :disabled="loading || owners.length === 0"
          />
        </div>
        <div v-if="mapView" class="domains-toolbar__actions">
          <button
            type="button"
            class="domains-toolbar__expand"
            :disabled="loading || !hasExpandableDomains"
            @click="toggleAllBranches"
          >
            {{ expandedAll ? 'Collapse all' : 'Expand all' }}
          </button>
        </div>
        <div v-if="!mapView" class="domains-toolbar__secondary">
          <span v-if="!loading && !error" class="domains-count" aria-live="polite">
            {{ filteredDomains.length }}
            {{ filteredDomains.length === 1 ? 'application domain' : 'application domains' }}
          </span>
        </div>
      </section>
      <div v-if="loading" class="loading-state" role="status">
        <span class="loading-state__bar"></span>
        <span>Loading application domains...</span>
      </div>
      <div v-else-if="error" class="message-state">
        <p role="alert">Application domains could not be loaded. Please try again.</p>
        <button
          type="button"
          class="secondary-button"
          aria-label="Retry loading application domains"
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
        <div class="empty-state__icon">
          <EntityIcon entity-type="application_domain" size="sm" />
        </div>
        <h2 class="marketplace-empty-heading" id="empty-domains-title">
          No application domains have been created
        </h2>
        <p class="marketplace-empty-description">
          Create the first application domain to describe an area of activity our software serves.
        </p>
        <MarketplacePrimaryAction
          v-if="currentUser?.role === 'admin'"
          label="Create application domain"
          :disabled="deletingId !== null"
          @click="creating = true"
        />
      </section>
      <section
        v-else-if="!mapView && filteredDomains.length === 0"
        class="empty-state marketplace-empty-panel"
        aria-labelledby="empty-results-title"
      >
        <div class="empty-state__icon"><MarketplaceIcon name="search" /></div>
        <h2 class="marketplace-empty-heading" id="empty-results-title">
          No application domains match your filters
        </h2>
        <p class="marketplace-empty-description">
          Try a broader search term or remove one of the filters.
        </p>
        <button class="secondary-button" type="button" @click="clearFilters">Clear filters</button>
      </section>

      <section v-else-if="mapView" class="domains-map" aria-label="Application domain map view">
        <ApplicationDomainExplorer
          ref="explorer"
          :domains="domains"
          :owner-names="ownerNames"
          :source-systems="sourceSystems"
          :sources-unavailable="sourcesUnavailable"
          :current-user="currentUser"
          :selected-domain-id="selectedDomainId"
          :search="searchQuery"
          :owner-filter="selectedOwner"
          :deleting-id="deletingId"
          :editable-source-ids="editableSourceIds"
          @select-domain="selectedDomainId = $event"
          @action="handleExplorerAction"
          @source-action="handleSourceAction"
          @navigate="emit('navigate', $event)"
        />
      </section>
      <section v-else class="domains-results" aria-label="Application domain results">
        <MarketplaceTableSurface class="application-domain-table" label="Application domains table">
          <caption class="sr-only">
            Application domains, their descriptions, owners, parents, source-system counts and
            available actions.
          </caption>
          <colgroup>
            <col class="number-column" />
            <col class="domain-column" />
            <col class="description-column" />
            <col class="owner-column" />
            <col class="parent-column" />
            <col class="source-count-column" />
            <col class="actions-column" />
          </colgroup>
          <thead>
            <tr>
              <th scope="col">#</th>
              <th scope="col">Application domain</th>
              <th scope="col">Description</th>
              <th scope="col">Application domain owner</th>
              <th scope="col">Parent application domain</th>
              <th scope="col">Source systems</th>
              <th scope="col" class="actions-heading"><span class="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(domain, index) in filteredDomains" :key="domain.id">
              <td class="row-number">{{ index + 1 }}</td>
              <td>
                <div class="domain-identity">
                  <EntityIconBadge entity-type="application_domain" size="medium" />
                  <a
                    class="domain-identity__name"
                    :href="`#application-domains/${domain.id}`"
                    @click.prevent="emit('navigate', `application-domains/${domain.id}`)"
                    >{{ domain.name }}</a
                  >
                </div>
              </td>
              <td>
                <p class="domain-description">
                  {{ domain.description || 'No description available' }}
                </p>
              </td>
              <td>
                <UserLink
                  :user-id="domain.application_domain_owner_id"
                  :display-name="
                    ownerNames.get(domain.application_domain_owner_id) ?? 'Unknown user'
                  "
                  show-avatar
                />
              </td>
              <td>
                {{
                  domain.parent_application_domain_id == null
                    ? 'Top-level'
                    : (parentNames.get(domain.parent_application_domain_id) ?? 'Unknown parent')
                }}
              </td>
              <td class="source-system-count">
                <span v-if="sourceSystemCounts.get(domain.id) == null">Unavailable</span>
                <span v-else>{{ sourceSystemCounts.get(domain.id) }}</span>
              </td>
              <td class="actions-cell">
                <div class="row-actions">
                  <MarketplaceIconAction
                    name="users"
                    :label="`View responsibilities for ${domain.name}`"
                    @click="emit('navigate', `application-domains/${domain.id}/custodians`)"
                  />
                  <MarketplaceIconAction
                    name="pencil"
                    :label="`Edit ${domain.name}`"
                    :disabled="
                      deletingId !== null ||
                      (currentUser?.role !== 'admin' &&
                        domain.application_domain_owner_id !== currentUser?.id)
                    "
                    @click="editingDomain = domain"
                  />
                  <MarketplaceIconAction
                    name="trash"
                    :label="
                      deletingId === domain.id ? `Deleting ${domain.name}` : `Delete ${domain.name}`
                    "
                    :title="deletingId === domain.id ? 'Deleting...' : `Delete ${domain.name}`"
                    :disabled="
                      deletingId !== null ||
                      (currentUser?.role !== 'admin' &&
                        domain.application_domain_owner_id !== currentUser?.id)
                    "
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
          {{ filteredDomains.length }}
          {{ filteredDomains.length === 1 ? 'application domain' : 'application domains' }}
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
          Delete application domain<span v-if="pendingRecord"> "{{ pendingRecord.name }}"</span>?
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
            {{ deletingId !== null ? 'Deleting...' : 'Delete application domain' }}
          </button>
        </div>
      </dialog>
    </div></MarketplacePage
  >
</template>

<style scoped>
.domains {
  min-width: 0;
  padding-bottom: var(--space-9);
}
.source-edit-dialog {
  width: min(900px, calc(100vw - var(--space-6)));
  max-height: calc(100dvh - var(--space-6));
  overflow: auto;
}
.source-edit-dialog h2 {
  margin-bottom: var(--space-5);
}
.domains-page {
  overflow-x: clip;
}
.domains-map {
  padding-block-end: var(--space-4);
}
.domains-toolbar {
  display: grid;
  grid-template-columns: minmax(220px, 1.3fr) auto minmax(170px, 0.6fr) auto;
  align-items: center;
  gap: var(--space-3);
  /* The shared page frame sets the hero gap. Keep the toolbar clear of either results view. */
  margin-block-end: var(--layout-section-gap);
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.domains-toolbar__views {
  display: inline-flex;
  padding: 2px;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-canvas);
}
.domains-toolbar__views button,
.domains-toolbar__expand {
  display: inline-flex;
  min-height: 40px;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid transparent;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  white-space: nowrap;
  cursor: pointer;
}
.domains-toolbar__views button.is-active {
  background: var(--status-success);
  color: var(--bg-surface);
}
.domains-toolbar__views button:focus-visible,
.domains-toolbar__expand:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: 2px;
}
.domains-toolbar__actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--space-2);
}
.domains-toolbar__expand {
  border-color: var(--border-default);
  background: var(--bg-surface);
}
.domains-toolbar__expand:hover:not(:disabled) {
  background: var(--bg-subtle);
}
.domains-toolbar__expand:disabled {
  /* Disabled labels remain readable on their supporting surface. */
  color: var(--fg-secondary);
  cursor: not-allowed;
}
.domains-toolbar__owner {
  min-width: 0;
}
.domains-toolbar__secondary {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
  margin-top: var(--space-4);
}
.domains-count,
.row-number,
.domains-results__footer {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  font-variant-numeric: tabular-nums;
}
.number-column {
  width: var(--space-8);
}
.domain-column {
  width: 18%;
}
.description-column {
  /* Give narrative context the remaining space after compact identity and metadata columns. */
  width: auto;
}
.owner-column {
  width: 13%;
}
.parent-column {
  width: 12%;
}
.source-count-column {
  width: var(--table-state-width);
}
.actions-column {
  width: calc(var(--space-10) * 2);
}
.domain-identity,
.row-actions {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}
.domain-identity__name {
  color: var(--fg-primary);
  font-size: var(--font-size-control);
  font-weight: var(--font-weight-semibold);
}
.domain-description {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.actions-cell,
.actions-heading {
  text-align: right;
}
.row-actions {
  justify-content: flex-end;
  gap: var(--space-1);
}
/* Keep hidden table labels inside the horizontally scrollable inventory. */
.application-domain-table {
  position: relative;
}
.domains-results__footer {
  padding-top: var(--space-4);
}
.empty-state,
.message-state,
.loading-state {
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.message-state,
.loading-state {
  display: grid;
  justify-items: start;
  gap: var(--space-3);
  padding: var(--space-7);
}

.empty-state__icon {
  color: var(--link-color);
}
.secondary-button {
  border: var(--border-width) solid var(--border-default);
  background: var(--bg-surface);
  color: var(--fg-primary);
}
.secondary-button:hover:not(:disabled) {
  background: var(--bg-subtle);
}
.domain-delete-dialog {
  max-height: calc(100dvh - var(--space-6));
  overflow-y: auto;
  overflow-wrap: anywhere;
}
.dialog-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-2);
}
.domain-delete-dialog__confirm {
  border-color: var(--status-danger);
  background: var(--status-danger-bg);
  color: var(--status-danger);
}
.delete-error {
  margin-block: var(--space-3);
  color: var(--status-danger);
}
@media (max-width: 900px) {
  .domains-toolbar {
    grid-template-columns: minmax(0, 1fr) auto;
  }
  .domains-toolbar__owner,
  .domains-toolbar__actions {
    grid-column: 1 / -1;
  }
  .domains-toolbar__actions {
    justify-content: stretch;
  }
  .domains-toolbar__views {
    justify-self: end;
  }
  .message-state,
  .loading-state {
    padding: var(--space-5);
  }
}
@media (max-width: 600px) {
  .domains-toolbar {
    grid-template-columns: minmax(0, 1fr);
  }
  .domains-toolbar__views {
    justify-self: start;
  }
  .domains-toolbar__actions {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
  }
  .domains-toolbar__expand {
    width: 100%;
  }
}
</style>

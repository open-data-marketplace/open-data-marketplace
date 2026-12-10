<script setup lang="ts">
import { confirmAction } from '../../composables/useActionConfirmation';
import { usePersistentViewState } from '../../composables/usePersistentViewState';
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { ArrowDown, ArrowUp, ArrowUpDown } from '@lucide/vue';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import MarketplaceConfirmationDialog from '../shared/MarketplaceConfirmationDialog.vue';
import MarketplaceIconAction from '../shared/MarketplaceIconAction.vue';
import MarketplaceActionsMenu from '../shared/MarketplaceActionsMenu.vue';
import MarketplacePrimaryAction from '../shared/MarketplacePrimaryAction.vue';
import MarketplaceSelectFilter from '../shared/MarketplaceSelectFilter.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import TechnicalMetadataToolbar from '../technical_metadata/TechnicalMetadataToolbar.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import SourceSystemSetup from './SourceSystemSetup.vue';
import { listDomains, type Domain } from '../../services/domains';
import {
  deactivateSourceSystem,
  sourceTypeChoices,
  deleteSourceSystem,
  getSourceSystemFilterOptions,
  listSourceSystems,
  sourceTypeLabel,
  updateSourceSystem,
  type SourceSystem,
  type SourceSystemFilterOptions,
  type SourceSystemSortKey,
} from '../../services/sourceSystems';

const PAGE_SIZE = 12;
const props = defineProps<{ canDelete?: boolean; creating?: boolean; managedSources?: boolean }>();
const emit = defineEmits<{
  navigate: [route: string];
  connectionChange: [connector: string | null];
}>();
const systems = ref<SourceSystem[]>([]);
const total = ref(0);
const offset = ref(0);
const filterOptions = ref<SourceSystemFilterOptions>({ source_types: [], environments: [] });
const loading = ref(true);
const error = ref('');
const optionsError = ref('');
const optionsLoading = ref(true);
const actionError = ref('');
const busyId = ref<number | null>(null);
const deletingSystem = ref<SourceSystem | null>(null);
const retainAssets = ref(true);
let resolveDeletion: ((accepted: boolean) => void) | null = null;
const deletionMessage = computed(() => {
  // Explain the selected outcome before the Administrator confirms permanent Source removal.
  const system = deletingSystem.value;
  if (!system) return '';
  return retainAssets.value
    ? `Are you sure you want to delete ${system.name}? All ${system.asset_count.toLocaleString()} related data assets, their history, lineage and catalogue links will be retained. The assets will no longer be linked to this source system or refreshed by its scans. Connection settings and scan history will be permanently removed. This cannot be undone.`
    : `Are you sure you want to delete ${system.name}? All ${system.asset_count.toLocaleString()} related data assets and their lineage will be permanently removed. Links to data products, logical data models, business terms, tags, classifications and data issues will be removed; those records will be kept. This cannot be undone.`;
});
function decideDeletion(accepted: boolean) {
  // Close the decision before its single reserved deletion request can proceed.
  deletingSystem.value = null;
  resolveDeletion?.(accepted);
  resolveDeletion = null;
}
const searchQuery = ref('');
const selectedType = ref('all');
const selectedEnvironment = ref('all');
const selectedStatus = ref('all');
const selectedDomain = ref('all');
const domains = ref<Domain[]>([]);
// Sharing is derived solely from the nullable data-domain association.
const domainOptions = computed(() => {
  const parents = new Map(domains.value.map((domain) => [domain.id, domain.parent_domain_id]));
  return [
    { value: 'all', label: 'Data Domain (All)' },
    { value: 'null', label: 'Enterprise Shared Capability' },
    ...(filterOptions.value.data_domains ?? []).map((domain) => ({
      value: String(domain.id),
      label: domain.name,
      parentValue: parents.get(domain.id) == null ? undefined : String(parents.get(domain.id)),
    })),
  ];
});
const sortBy = ref<SourceSystemSortKey>('name');
const sortDirection = ref<'asc' | 'desc'>('asc');
const editing = computed(() => !!props.creating);
// Restore this collection before request and pagination-reset watchers are installed.
usePersistentViewState(
  ['admin/technical-metadata/source-systems', 'admin/source-systems'],
  {
    q: searchQuery,
    type: selectedType,
    environment: selectedEnvironment,
    status: selectedStatus,
    domain: selectedDomain,
    sort: sortBy,
    direction: sortDirection,
    offset,
  },
  {
    status: { values: ['all', 'active', 'inactive'] },
    sort: {
      values: ['name', 'source_type', 'environment', 'asset_count', 'is_active', 'updated_at'],
    },
    direction: { values: ['asc', 'desc'] },
    offset: { step: PAGE_SIZE },
  },
);

let searchTimer: ReturnType<typeof setTimeout> | undefined;
let requestId = 0;
let optionsRequestId = 0;

const typeOptions = computed(() => [
  { value: 'all', label: 'Type (All)' },
  ...sourceTypeChoices(filterOptions.value.connector_configurations).map((option) => ({
    value: option.code,
    label: option.name,
  })),
]);
const environmentOptions = computed(() => [
  { value: 'all', label: 'Environment (All)' },
  ...filterOptions.value.environments.map((value) => ({ value, label: value })),
]);
const statusOptions = [
  { value: 'all', label: 'Status (All)' },
  { value: 'active', label: 'Active' },
  { value: 'inactive', label: 'Inactive' },
];
const columns: Array<{ key: SourceSystemSortKey; label: string }> = [
  { key: 'name', label: 'Name' },
  { key: 'source_type', label: 'Type' },
  { key: 'environment', label: 'Environment' },
  { key: 'asset_count', label: 'Assets' },
  { key: 'is_active', label: 'Active' },
  { key: 'updated_at', label: 'Last updated' },
];
const hasFilters = computed(
  () =>
    !!searchQuery.value.trim() ||
    selectedType.value !== 'all' ||
    selectedEnvironment.value !== 'all' ||
    selectedStatus.value !== 'all' ||
    selectedDomain.value !== 'all',
);

async function load() {
  const current = ++requestId;
  loading.value = true;
  error.value = '';
  try {
    const page = await listSourceSystems({
      managed: props.managedSources === true,
      search: searchQuery.value.trim(),
      // Source aliases belong to the adapter profile, not to the overview's filtering logic.
      sourceTypes:
        selectedType.value === 'all'
          ? []
          : (filterOptions.value.connector_configurations?.find(
              (profile) => profile.code === selectedType.value,
            )?.source_types ?? [selectedType.value]),
      environments: selectedEnvironment.value === 'all' ? [] : [selectedEnvironment.value],
      active: selectedStatus.value === 'all' ? undefined : selectedStatus.value === 'active',
      dataDomainId:
        selectedDomain.value === 'all'
          ? undefined
          : selectedDomain.value === 'null'
            ? null
            : Number(selectedDomain.value),
      sortBy: sortBy.value,
      sortDirection: sortDirection.value,
      offset: offset.value,
      limit: PAGE_SIZE,
    });
    if (current !== requestId) return;
    if (offset.value > 0 && offset.value >= page.total) {
      offset.value = Math.max(0, Math.floor((page.total - 1) / PAGE_SIZE) * PAGE_SIZE);
      void load();
      return;
    }
    systems.value = page.items;
    total.value = page.total;
  } catch (caught) {
    if (current === requestId)
      error.value = caught instanceof Error ? caught.message : 'Unable to load source systems.';
  } finally {
    if (current === requestId) loading.value = false;
  }
}

async function loadFilterOptions() {
  const current = ++optionsRequestId;
  optionsLoading.value = true;
  optionsError.value = '';
  try {
    // The existing option projection omits hierarchy; reuse canonical Domain metadata.
    const [options, domainHierarchy] = await Promise.all([
      getSourceSystemFilterOptions(),
      listDomains(),
    ]);
    if (current === optionsRequestId) {
      filterOptions.value = options;
      domains.value = domainHierarchy;
      if (
        selectedType.value !== 'all' &&
        !sourceTypeChoices(options.connector_configurations).some(
          (type) => type.code === selectedType.value,
        )
      )
        selectedType.value = 'all';
    }
  } catch (caught) {
    if (current === optionsRequestId)
      optionsError.value =
        caught instanceof Error ? caught.message : 'Unable to load source system options.';
  } finally {
    if (current === optionsRequestId) optionsLoading.value = false;
  }
}

function resetAndLoad() {
  clearTimeout(searchTimer);
  offset.value = 0;
  void load();
}
watch(searchQuery, () => {
  offset.value = 0;
  clearTimeout(searchTimer);
  requestId += 1;
  searchTimer = setTimeout(resetAndLoad, 300);
});
watch([selectedType, selectedEnvironment, selectedStatus, selectedDomain], resetAndLoad);
// Delegated managers keep their scoped list once the account's permissions resolve.
watch(() => props.managedSources, resetAndLoad);
onBeforeUnmount(() => {
  decideDeletion(false);
  clearTimeout(searchTimer);
  requestId += 1;
  optionsRequestId += 1;
});
onMounted(() => {
  void load();
  void loadFilterOptions();
});

function clearFilters() {
  searchQuery.value = '';
  selectedType.value = 'all';
  selectedEnvironment.value = 'all';
  selectedStatus.value = 'all';
  selectedDomain.value = 'all';
}
function goToPage(page: number) {
  if (page < 1 || page > Math.ceil(total.value / PAGE_SIZE)) return;
  clearTimeout(searchTimer);
  offset.value = (page - 1) * PAGE_SIZE;
  void load();
}
function changeSort(key: SourceSystemSortKey) {
  sortDirection.value = sortBy.value === key && sortDirection.value === 'asc' ? 'desc' : 'asc';
  sortBy.value = key;
  resetAndLoad();
}
function ariaSort(key: SourceSystemSortKey): 'none' | 'ascending' | 'descending' {
  return sortBy.value !== key ? 'none' : sortDirection.value === 'asc' ? 'ascending' : 'descending';
}
function sortIcon(key: SourceSystemSortKey) {
  return sortBy.value !== key ? ArrowUpDown : sortDirection.value === 'asc' ? ArrowUp : ArrowDown;
}
function finishEditing(system: SourceSystem) {
  emit('navigate', `admin/technical-metadata/source-systems/${system.id}`);
}
function cancelEditing() {
  emit('navigate', 'admin/technical-metadata/source-systems');
}
async function toggleActive(system: SourceSystem) {
  // Deactivation retains catalogue records and requires its own explicit decision.
  if (busyId.value !== null) return;
  if (
    system.is_active &&
    !(await confirmAction(
      `Deactivate ${system.name}? Its ${system.asset_count} assets are kept.`,
      'Deactivate source system',
    ))
  )
    return;

  busyId.value = system.id;
  actionError.value = '';
  try {
    if (system.is_active) await deactivateSourceSystem(system.id);
    else await updateSourceSystem(system.id, { is_active: true });
    offset.value = 0;
    await load();
  } catch (caught) {
    actionError.value =
      caught instanceof Error ? caught.message : 'Unable to update this source system.';
  } finally {
    busyId.value = null;
  }
}

async function removeSystem(system: SourceSystem) {
  // Reserve this decision so repeated clicks cannot start competing destructive requests.
  if (busyId.value !== null) return;
  const trigger = document.activeElement;
  busyId.value = system.id;
  actionError.value = '';
  try {
    retainAssets.value = true;
    deletingSystem.value = system;
    const accepted = await new Promise<boolean>((resolve) => {
      resolveDeletion = resolve;
    });
    if (!accepted) return;
    await deleteSourceSystem(system.id, retainAssets.value);
    // Reload the current filters and let pagination move back if its last row disappeared.
    await load();
    void loadFilterOptions();
  } catch (caught) {
    actionError.value =
      caught instanceof Error ? caught.message : 'Unable to delete this source system.';
  } finally {
    busyId.value = null;
    // A cancelled or failed deletion returns keyboard focus after the menu trigger is enabled again.
    await nextTick();
    if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus();
  }
}
</script>

<template>
  <section
    class="source-systems metadata-management"
    :aria-labelledby="editing ? undefined : 'source-systems-title'"
    :aria-busy="loading"
  >
    <MarketplaceConfirmationDialog
      v-if="deletingSystem"
      :open="true"
      title="Delete source system?"
      :message="deletionMessage"
      confirm-label="Delete source system"
      danger
      @decide="decideDeletion"
    >
      <label class="source-systems__retain-assets">
        <input v-model="retainAssets" type="checkbox" />
        Retain all data assets
      </label>
    </MarketplaceConfirmationDialog>
    <header v-if="!editing" class="metadata-management__header">
      <div>
        <h2 id="source-systems-title">
          {{ props.managedSources === false ? 'Source inventory' : 'Source Systems' }}
        </h2>
        <p v-if="props.managedSources !== false">
          Manage the platforms that technical metadata originates from.
        </p>
      </div>
      <MarketplacePrimaryAction
        v-if="!editing && props.canDelete"
        label="New source system"
        :disabled="busyId !== null || optionsLoading || !!optionsError"
        @click="emit('navigate', 'admin/technical-metadata/source-systems/create')"
      />
    </header>
    <p v-if="optionsError" class="metadata-error" role="alert">
      Source system options could not be loaded. {{ optionsError }}
      <button class="secondary-button" type="button" @click="loadFilterOptions">
        Retry options
      </button>
    </p>
    <section v-if="editing" class="metadata-editor metadata-editor--create">
      <p v-if="optionsLoading" class="metadata-state" role="status">
        Loading source system options…
      </p>
      <SourceSystemSetup
        v-else-if="!optionsError"
        :system="null"
        :source-types="filterOptions.source_types"
        :connector-configurations="filterOptions.connector_configurations ?? []"
        @saved="finishEditing"
        @cancel="cancelEditing"
        @connection-change="emit('connectionChange', $event)"
      />
    </section>
    <template v-else>
      <TechnicalMetadataToolbar
        v-model="searchQuery"
        label="Source systems"
        placeholder="Search source systems by name, code or description..."
        :has-filters="hasFilters"
        extra-filter
        @clear="clearFilters"
      >
        <MarketplaceSelectFilter
          v-model="selectedType"
          class="source-type-filter"
          label="Type filter"
          :options="typeOptions"
          :disabled="optionsLoading || !!optionsError"
        />
        <MarketplaceSelectFilter
          v-model="selectedEnvironment"
          label="Environment filter"
          :options="environmentOptions"
          :disabled="optionsLoading || !!optionsError"
        />
        <MarketplaceSelectFilter
          v-model="selectedDomain"
          label="Data Domain filter"
          mode="tree"
          :options="domainOptions"
          :disabled="optionsLoading || !!optionsError"
        />
        <MarketplaceSelectFilter
          v-model="selectedStatus"
          label="Status filter"
          :options="statusOptions"
        />
      </TechnicalMetadataToolbar>
      <p v-if="actionError" class="metadata-error" role="alert">
        {{ actionError }}
      </p>
      <div
        v-if="loading && !systems.length"
        class="metadata-state"
        role="status"
        aria-live="polite"
      >
        <span class="loading-state__bar" />
        <span>Loading source systems...</span>
      </div>
      <div v-else-if="error" class="metadata-state">
        <p role="alert">Source systems could not be loaded. {{ error }}</p>
        <button
          class="secondary-button"
          type="button"
          aria-label="Retry loading source systems"
          @click="load"
        >
          Retry
        </button>
      </div>
      <div v-else-if="!systems.length" class="metadata-state marketplace-empty-panel">
        <template v-if="hasFilters">
          <h3 class="marketplace-empty-heading">No source systems match your filters</h3>
          <button class="secondary-button" type="button" @click="clearFilters">
            Clear filters
          </button>
        </template>
        <template v-else>
          <h3 class="marketplace-empty-heading">No source systems yet</h3>
          <p class="marketplace-empty-description">
            Source systems appear here once they are registered and visible to you.
          </p>
          <MarketplacePrimaryAction
            v-if="props.canDelete"
            label="New source system"
            :disabled="optionsLoading || !!optionsError"
            @click="emit('navigate', 'admin/technical-metadata/source-systems/create')"
          />
        </template>
      </div>
      <section v-else class="metadata-results" aria-label="Source system results">
        <MarketplaceTableSurface label="Source systems table" compact>
          <caption class="sr-only">
            Source systems with types, environments, asset counts, active status, last updated dates
            and actions.
          </caption>
          <colgroup>
            <col class="source-name-column" />
            <col class="source-type-column" />
            <col class="source-environment-column" />
            <col class="source-assets-column" />
            <col class="source-active-column" />
            <col class="source-updated-column" />
            <col class="source-actions-column" />
          </colgroup>
          <thead>
            <tr>
              <th
                v-for="column in columns"
                :key="column.key"
                scope="col"
                :aria-sort="ariaSort(column.key)"
              >
                <button class="metadata-sort" type="button" @click="changeSort(column.key)">
                  {{ column.label }} <component :is="sortIcon(column.key)" aria-hidden="true" />
                </button>
              </th>
              <th scope="col" class="metadata-actions-cell">Actions</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="system in systems" :key="system.id">
              <td>
                <span class="metadata-name"
                  ><EntityIconBadge entity-type="source_system" size="small" /><a
                    :href="`#admin/technical-metadata/source-systems/${system.id}`"
                    :title="system.name"
                    @click.prevent="
                      emit('navigate', `admin/technical-metadata/source-systems/${system.id}`)
                    "
                    >{{ system.name }}</a
                  ></span
                >
              </td>
              <td>{{ sourceTypeLabel(system.source_type, filterOptions.source_types) }}</td>
              <td>{{ system.environment || '—' }}</td>
              <td class="metadata-numeric">
                {{ system.asset_count.toLocaleString() }}
              </td>
              <td>
                <MarketplaceStatusBadge
                  :label="system.is_active ? 'Yes' : 'No'"
                  :tone="system.is_active ? 'success' : 'neutral'"
                />
              </td>
              <td>
                <time :datetime="system.updated_at">{{
                  new Date(system.updated_at).toLocaleDateString('en-GB', {
                    day: '2-digit',
                    month: 'short',
                    year: 'numeric',
                  })
                }}</time>
              </td>
              <td class="metadata-actions-cell">
                <div class="metadata-row-actions">
                  <MarketplaceIconAction
                    v-if="props.canDelete"
                    name="pencil"
                    :label="`Edit ${system.name}`"
                    :disabled="busyId !== null || optionsLoading || !!optionsError"
                    @click="
                      emit('navigate', `admin/technical-metadata/source-systems/${system.id}/edit`)
                    "
                  />
                  <MarketplaceActionsMenu
                    v-if="props.canDelete"
                    :label="`More actions for ${system.name}`"
                    compact
                    :disabled="busyId !== null"
                  >
                    <button
                      class="action-item"
                      role="menuitem"
                      type="button"
                      :aria-label="`${system.is_active ? 'Deactivate' : 'Activate'} ${system.name}`"
                      :disabled="busyId !== null"
                      @click="toggleActive(system)"
                    >
                      {{ system.is_active ? 'Deactivate' : 'Activate' }}
                    </button>
                    <button
                      v-if="props.canDelete"
                      class="action-item"
                      role="menuitem"
                      type="button"
                      :aria-label="`Delete ${system.name}`"
                      :disabled="busyId !== null"
                      @click="removeSystem(system)"
                    >
                      Delete
                    </button>
                  </MarketplaceActionsMenu>
                </div>
              </td>
            </tr>
          </tbody>
        </MarketplaceTableSurface>
        <TechnicalMetadataPagination
          :offset="offset"
          :count="systems.length"
          :total="total"
          :page-size="PAGE_SIZE"
          :loading="loading"
          singular="source system"
          plural="source systems"
          @page="goToPage"
        />
      </section>
    </template>
  </section>
</template>

<style scoped src="../technical_metadata/technical-metadata-management.css"></style>
<style scoped>
/* Keep the retention decision readable and operable across dialog widths. */
.source-systems__retain-assets {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  margin-top: var(--space-4);
}
/* Keep the longest supported connector label readable in both the filter and its menu. */
.source-systems .source-type-filter {
  min-width: calc(24ch + var(--space-8));
}
.metadata-editor--create {
  margin: 0;
  padding: 0;
  border: 0;
  background: transparent;
}
.source-name-column {
  width: 25%;
}
.source-type-column {
  width: 22%;
}
.source-environment-column {
  width: 14%;
}
.source-assets-column {
  width: 8%;
}
.source-active-column {
  width: 8%;
}
.source-updated-column {
  width: 14%;
}
.source-actions-column {
  width: 9%;
}
</style>

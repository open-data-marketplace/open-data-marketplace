<script setup lang="ts">
import { confirmAction } from '../../composables/useActionConfirmation';
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { ArrowDown, ArrowUp, ArrowUpDown, MoreHorizontal } from '@lucide/vue';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import MarketplaceIconAction from '../shared/MarketplaceIconAction.vue';
import MarketplacePrimaryAction from '../shared/MarketplacePrimaryAction.vue';
import MarketplaceSelectFilter from '../shared/MarketplaceSelectFilter.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import AssetTypeForm from './AssetTypeForm.vue';
import TechnicalMetadataToolbar from './TechnicalMetadataToolbar.vue';
import TechnicalMetadataPagination from './TechnicalMetadataPagination.vue';
import { getDataProductIcon } from '../data_product/dataProductIcons';
import {
  deactivateAssetType,
  listAssetTypes,
  updateAssetType,
  type AssetType,
  type AssetTypeListEntry,
  type AssetTypeSortKey,
} from '../../services/assetTypes';

const PAGE_SIZE = 12;
const assetTypes = ref<AssetTypeListEntry[]>([]);
const total = ref(0);
const offset = ref(0);
const loading = ref(true);
const error = ref(false);
const actionError = ref(false);
const busyId = ref<number | null>(null);
const searchQuery = ref('');
const selectedActive = ref('all');
const selectedSystemDefault = ref('all');
const sortBy = ref<AssetTypeSortKey>('sort_order');
const sortDirection = ref<'asc' | 'desc'>('asc');
const editing = ref<AssetType | 'new' | null>(null);
let searchTimer: ReturnType<typeof setTimeout> | undefined;
let requestId = 0;

const activeOptions = [
  { value: 'all', label: 'Active (All)' },
  { value: 'active', label: 'Active' },
  { value: 'inactive', label: 'Inactive' },
];
const systemDefaultOptions = [
  { value: 'all', label: 'System default (All)' },
  { value: 'system-default', label: 'System default' },
  { value: 'custom', label: 'Custom' },
];
const hasFilters = computed(
  () =>
    !!searchQuery.value.trim() ||
    selectedActive.value !== 'all' ||
    selectedSystemDefault.value !== 'all',
);
const currentPage = computed(() => Math.floor(offset.value / PAGE_SIZE) + 1);
const totalPages = computed(() => Math.ceil(total.value / PAGE_SIZE));

function iconFor(assetType: AssetTypeListEntry) {
  return getDataProductIcon(assetType.icon);
}

async function load() {
  const current = ++requestId;
  loading.value = true;
  error.value = false;
  try {
    const page = await listAssetTypes({
      search: searchQuery.value.trim(),
      active: selectedActive.value === 'all' ? undefined : selectedActive.value === 'active',
      systemDefault:
        selectedSystemDefault.value === 'all'
          ? undefined
          : selectedSystemDefault.value === 'system-default',
      sortBy: sortBy.value,
      sortDirection: sortDirection.value,
      offset: offset.value,
      limit: PAGE_SIZE,
    });
    if (current !== requestId) return;
    assetTypes.value = page.items;
    total.value = page.total;
  } catch {
    if (current !== requestId) return;
    error.value = true;
  } finally {
    if (current === requestId) loading.value = false;
  }
}

function resetAndLoad() {
  offset.value = 0;
  void load();
}

watch(searchQuery, () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(resetAndLoad, 300);
});
watch([selectedActive, selectedSystemDefault], resetAndLoad);
onBeforeUnmount(() => {
  clearTimeout(searchTimer);
  requestId += 1;
});
onMounted(() => {
  void load();
});

function clearFilters() {
  searchQuery.value = '';
  selectedActive.value = 'all';
  selectedSystemDefault.value = 'all';
}

function goToPage(page: number) {
  if (page < 1 || page > totalPages.value || page === currentPage.value) return;
  offset.value = (page - 1) * PAGE_SIZE;
  void load();
}

function changeSort(key: AssetTypeSortKey) {
  if (sortBy.value === key) sortDirection.value = sortDirection.value === 'asc' ? 'desc' : 'asc';
  else {
    sortBy.value = key;
    sortDirection.value = 'asc';
  }
  resetAndLoad();
}

function ariaSort(key: AssetTypeSortKey): 'ascending' | 'descending' | 'none' {
  if (sortBy.value !== key) return 'none';
  return sortDirection.value === 'asc' ? 'ascending' : 'descending';
}

function sortIcon(key: AssetTypeSortKey) {
  if (sortBy.value !== key) return ArrowUpDown;
  return sortDirection.value === 'asc' ? ArrowUp : ArrowDown;
}

function finishEditing() {
  editing.value = null;
  offset.value = 0;
  void load();
}

async function toggleActive(assetType: AssetTypeListEntry, event: MouseEvent) {
  // Retain the opening menu before the asynchronous confirmation releases the browser event.
  const details = (event.currentTarget as HTMLElement).closest('details');
  if (busyId.value !== null || assetType.is_system_default) return;
  const nextActive = !assetType.is_active;
  if (
    !nextActive &&
    !(await confirmAction(
      `Deactivate ${assetType.name}? Its assets will be kept.`,
      'Deactivate asset type',
    ))
  )
    return;

  busyId.value = assetType.id;
  actionError.value = false;

  if (details) details.open = false;
  try {
    if (nextActive) await updateAssetType(assetType.id, { is_active: true });
    else await deactivateAssetType(assetType.id);
    offset.value = 0;
    await load();
  } catch {
    actionError.value = true;
  } finally {
    busyId.value = null;
  }
}
</script>

<template>
  <section class="metadata-management" :aria-busy="loading" aria-labelledby="asset-types-title">
    <header class="metadata-management__header">
      <div>
        <h2 id="asset-types-title">Asset Types</h2>
        <p>Manage the technical object types available in the marketplace.</p>
      </div>
      <MarketplacePrimaryAction
        v-if="!editing"
        label="New asset type"
        :disabled="busyId !== null"
        @click="editing = 'new'"
      />
    </header>

    <section v-if="editing" class="metadata-editor" aria-labelledby="asset-type-editor-title">
      <header class="metadata-editor__header">
        <h3 id="asset-type-editor-title">
          {{ editing === 'new' ? 'New asset type' : `Edit ${editing.name}` }}
        </h3>
        <p>Asset type codes are stable identifiers and cannot be changed after creation.</p>
      </header>
      <AssetTypeForm
        :asset-type="editing === 'new' ? null : editing"
        @saved="finishEditing"
        @cancel="editing = null"
      />
    </section>

    <template v-else>
      <TechnicalMetadataToolbar
        v-model="searchQuery"
        label="Asset types"
        placeholder="Search asset types by name, code or description..."
        :has-filters="hasFilters"
        @clear="clearFilters"
      >
        <MarketplaceSelectFilter
          v-model="selectedActive"
          label="Active filter"
          :options="activeOptions"
        />
        <MarketplaceSelectFilter
          v-model="selectedSystemDefault"
          label="System default filter"
          :options="systemDefaultOptions"
        />
      </TechnicalMetadataToolbar>

      <p v-if="actionError" class="metadata-error" role="alert">
        The asset type could not be updated. Please try again.
      </p>
      <div
        v-if="loading && !assetTypes.length"
        class="metadata-state"
        role="status"
        aria-live="polite"
      >
        <span class="loading-state__bar" />
        <span>Loading asset types...</span>
      </div>
      <div v-else-if="error" class="metadata-state">
        <p role="alert">Asset types could not be loaded. Please try again.</p>
        <button
          class="secondary-button"
          type="button"
          aria-label="Retry loading asset types"
          @click="load"
        >
          Retry
        </button>
      </div>
      <div v-else-if="!assetTypes.length" class="metadata-state marketplace-empty-panel">
        <template v-if="hasFilters">
          <h3 class="marketplace-empty-heading">No asset types match your search or filters.</h3>
          <button class="secondary-button" type="button" @click="clearFilters">Clear all</button>
        </template>
        <template v-else>
          <h3 class="marketplace-empty-heading">No asset types found.</h3>
          <p class="marketplace-empty-description">
            Create an asset type to classify technical metadata objects.
          </p>
          <MarketplacePrimaryAction label="New asset type" @click="editing = 'new'" />
        </template>
      </div>
      <section v-else class="metadata-results" aria-label="Asset type results">
        <MarketplaceTableSurface label="Asset types table" compact>
          <caption class="sr-only">
            Asset types with codes, descriptions, asset counts, status, default setting, sort order
            and actions.
          </caption>
          <colgroup>
            <col class="asset-type-name-column" />
            <col class="asset-type-code-column" />
            <col class="asset-type-description-column" />
            <col class="asset-type-assets-column" />
            <col class="asset-type-flag-column" />
            <col class="asset-type-flag-column" />
            <col class="asset-type-sort-column" />
            <col class="asset-type-actions-column" />
          </colgroup>
          <thead>
            <tr>
              <th scope="col" :aria-sort="ariaSort('name')">
                <button class="metadata-sort" type="button" @click="changeSort('name')">
                  Name <component :is="sortIcon('name')" aria-hidden="true" />
                </button>
              </th>
              <th scope="col" :aria-sort="ariaSort('code')">
                <button class="metadata-sort" type="button" @click="changeSort('code')">
                  Code <component :is="sortIcon('code')" aria-hidden="true" />
                </button>
              </th>
              <th scope="col">Description</th>
              <th scope="col" :aria-sort="ariaSort('asset_count')">
                <button class="metadata-sort" type="button" @click="changeSort('asset_count')">
                  Assets <component :is="sortIcon('asset_count')" aria-hidden="true" />
                </button>
              </th>
              <th scope="col" :aria-sort="ariaSort('is_active')">
                <button class="metadata-sort" type="button" @click="changeSort('is_active')">
                  Active <component :is="sortIcon('is_active')" aria-hidden="true" />
                </button>
              </th>
              <th scope="col" :aria-sort="ariaSort('is_system_default')">
                <button
                  class="metadata-sort"
                  type="button"
                  @click="changeSort('is_system_default')"
                >
                  System default
                  <component :is="sortIcon('is_system_default')" aria-hidden="true" />
                </button>
              </th>
              <th scope="col" :aria-sort="ariaSort('sort_order')">
                <button class="metadata-sort" type="button" @click="changeSort('sort_order')">
                  Sort order <component :is="sortIcon('sort_order')" aria-hidden="true" />
                </button>
              </th>
              <th scope="col" class="metadata-actions-cell">Actions</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="assetType in assetTypes" :key="assetType.id">
              <td>
                <span class="metadata-name">
                  <EntityIconBadge :icon="iconFor(assetType)" size="small" />
                  <span>{{ assetType.name }}</span>
                </span>
              </td>
              <td class="asset-type-code">
                {{ assetType.code }}
              </td>
              <td>
                <span class="asset-type-description" :title="assetType.description ?? undefined">
                  {{ assetType.description || '—' }}
                </span>
              </td>
              <td class="metadata-numeric">
                {{ assetType.asset_count.toLocaleString() }}
              </td>
              <td>
                <MarketplaceStatusBadge
                  :label="assetType.is_active ? 'Yes' : 'No'"
                  :tone="assetType.is_active ? 'success' : 'neutral'"
                />
              </td>
              <td>
                <MarketplaceStatusBadge
                  :label="assetType.is_system_default ? 'Yes' : 'No'"
                  :tone="assetType.is_system_default ? 'success' : 'neutral'"
                />
              </td>
              <td class="metadata-numeric">
                {{ assetType.sort_order }}
              </td>
              <td class="metadata-actions-cell">
                <div class="metadata-row-actions">
                  <MarketplaceIconAction
                    name="pencil"
                    :label="`Edit ${assetType.name}`"
                    :disabled="busyId !== null"
                    @click="editing = assetType"
                  />
                  <details class="metadata-overflow">
                    <summary
                      :aria-label="`More actions for ${assetType.name}`"
                      :title="`More actions for ${assetType.name}`"
                    >
                      <MoreHorizontal aria-hidden="true" />
                    </summary>
                    <div class="metadata-overflow__menu">
                      <button
                        v-if="!assetType.is_system_default"
                        type="button"
                        :disabled="busyId !== null"
                        @click="toggleActive(assetType, $event)"
                      >
                        {{ assetType.is_active ? 'Deactivate' : 'Activate' }}
                      </button>
                      <span v-else>System defaults cannot be deactivated</span>
                    </div>
                  </details>
                </div>
              </td>
            </tr>
          </tbody>
        </MarketplaceTableSurface>
        <TechnicalMetadataPagination
          :offset="offset"
          :count="assetTypes.length"
          :total="total"
          :page-size="PAGE_SIZE"
          :loading="loading"
          singular="asset type"
          plural="asset types"
          @page="goToPage"
        />
      </section>
    </template>
  </section>
</template>

<style scoped src="./technical-metadata-management.css"></style>
<style scoped>
.asset-type-name-column {
  width: 16%;
}
.asset-type-code-column {
  width: 12%;
}
.asset-type-description-column {
  width: 27%;
}
.asset-type-assets-column {
  width: 8%;
}
.asset-type-flag-column {
  width: 11%;
}
.asset-type-sort-column {
  width: 9%;
}
.asset-type-actions-column {
  width: 9%;
}
.asset-type-code {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.asset-type-description {
  display: block;
  overflow: hidden;
  color: var(--fg-secondary);
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>

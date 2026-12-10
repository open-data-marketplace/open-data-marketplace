<script setup lang="ts">
import { confirmAction } from '../../composables/useActionConfirmation';
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { GitBranch } from '@lucide/vue';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import MarketplaceIconAction from '../shared/MarketplaceIconAction.vue';
import MarketplacePrimaryAction from '../shared/MarketplacePrimaryAction.vue';
import MarketplaceSelectFilter from '../shared/MarketplaceSelectFilter.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import TechnicalMetadataToolbar from './TechnicalMetadataToolbar.vue';
import TechnicalMetadataPagination from './TechnicalMetadataPagination.vue';
import AssetRelationshipTypeForm from './AssetRelationshipTypeForm.vue';
import AssetTypeCombinations from './AssetTypeCombinations.vue';
import TechnicalMetadataActions from './TechnicalMetadataActions.vue';
import { listAllAssetTypes, type AssetType } from '../../services/assetTypes';
import {
  listAssetRelationshipTypes,
  deactivateAssetRelationshipType,
  updateAssetRelationshipType,
  type AssetRelationshipType,
} from '../../services/assetRelationshipTypes';

const PAGE_SIZE = 12;
const types = ref<AssetRelationshipType[]>([]);
const assetTypes = ref<AssetType[]>([]);
const total = ref(0);
const offset = ref(0);
const loading = ref(true);
const optionsLoading = ref(true);
const error = ref('');
const optionsError = ref('');
const actionError = ref('');
const busyId = ref<number | null>(null);
const searchQuery = ref('');
const selectedStatus = ref('all');
const editing = ref<AssetRelationshipType | 'new' | null>(null);
const viewing = ref<AssetRelationshipType | null>(null);
let searchTimer: ReturnType<typeof setTimeout> | undefined;
let requestId = 0;
let optionsRequestId = 0;
const hasFilters = computed(() => !!searchQuery.value.trim() || selectedStatus.value !== 'all');
const optionsUnavailable = computed(() => optionsLoading.value || !!optionsError.value);
const statusOptions = [
  { value: 'all', label: 'Status (All)' },
  { value: 'active', label: 'Active' },
  { value: 'inactive', label: 'Inactive' },
];

async function load() {
  const current = ++requestId;
  loading.value = true;
  error.value = '';
  try {
    const page = await listAssetRelationshipTypes({
      search: searchQuery.value.trim(),
      active: selectedStatus.value === 'all' ? undefined : selectedStatus.value === 'active',
      offset: offset.value,
      limit: PAGE_SIZE,
    });
    if (current !== requestId) return;
    types.value = page.items;
    total.value = page.total;
  } catch (caught) {
    if (current === requestId)
      error.value = caught instanceof Error ? caught.message : 'Unable to load relationship types.';
  } finally {
    if (current === requestId) loading.value = false;
  }
}
async function loadAssetTypes() {
  const current = ++optionsRequestId;
  optionsLoading.value = true;
  optionsError.value = '';
  try {
    const items = await listAllAssetTypes();
    if (current === optionsRequestId) assetTypes.value = items;
  } catch (caught) {
    if (current === optionsRequestId)
      optionsError.value = caught instanceof Error ? caught.message : 'Unable to load Asset Types.';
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
  clearTimeout(searchTimer);
  requestId += 1;
  searchTimer = setTimeout(resetAndLoad, 300);
});
watch(selectedStatus, resetAndLoad);
onMounted(() => {
  void load();
  void loadAssetTypes();
});
onBeforeUnmount(() => {
  clearTimeout(searchTimer);
  requestId += 1;
  optionsRequestId += 1;
});
function clearFilters() {
  searchQuery.value = '';
  selectedStatus.value = 'all';
}
function goToPage(page: number) {
  if (page < 1 || page > Math.ceil(total.value / PAGE_SIZE)) return;
  clearTimeout(searchTimer);
  offset.value = (page - 1) * PAGE_SIZE;
  void load();
}
function closeMenu(event?: MouseEvent) {
  const details = (event?.currentTarget as HTMLElement | undefined)?.closest('details');
  if (details) details.open = false;
}
function edit(type: AssetRelationshipType | 'new', event?: MouseEvent) {
  closeMenu(event);
  viewing.value = null;
  editing.value = type;
}
function view(type: AssetRelationshipType, event?: MouseEvent) {
  closeMenu(event);
  viewing.value = viewing.value?.id === type.id ? null : type;
}
function finishEditing() {
  editing.value = null;
  resetAndLoad();
}
async function toggleActive(type: AssetRelationshipType, event: MouseEvent) {
  if (busyId.value !== null) return;
  // Keep the owning menu before confirmation yields control to the shared dialog.
  const menu = (event.currentTarget as HTMLElement).closest('details');
  if (
    type.is_active &&
    !(await confirmAction(
      `Deactivate ${type.name}? Existing relationships are kept.`,
      'Deactivate relationship type',
    ))
  )
    return;
  menu?.removeAttribute('open');
  busyId.value = type.id;
  actionError.value = '';
  try {
    if (type.is_active) await deactivateAssetRelationshipType(type.id);
    else await updateAssetRelationshipType(type.id, { is_active: true });
    viewing.value = null;
    offset.value = 0;
    await load();
  } catch (caught) {
    actionError.value =
      caught instanceof Error ? caught.message : 'Unable to update this relationship type.';
  } finally {
    busyId.value = null;
  }
}
</script>

<template>
  <section
    class="relationship-types metadata-management"
    aria-labelledby="relationship-types-title"
    :aria-busy="loading"
  >
    <header class="metadata-management__header">
      <div>
        <h2 id="relationship-types-title">Relationship Types</h2>
        <p>Define how technical assets can relate to each other.</p>
      </div>
      <MarketplacePrimaryAction
        v-if="!editing"
        label="Add relationship type"
        :disabled="busyId !== null || optionsUnavailable"
        @click="edit('new')"
      />
    </header>
    <p v-if="optionsError" class="metadata-error" role="alert">
      Asset Types could not be loaded. {{ optionsError }}
      <button class="secondary-button" type="button" @click="loadAssetTypes">
        Retry Asset Types
      </button>
    </p>
    <section v-if="editing" class="metadata-editor" aria-labelledby="relationship-type-form-title">
      <header class="metadata-editor__header">
        <h3 id="relationship-type-form-title">
          {{ editing === 'new' ? 'Add relationship type' : `Edit ${editing.name}` }}
        </h3>
        <p>One relationship type can support multiple source and target Asset Type combinations.</p>
      </header>
      <AssetRelationshipTypeForm
        :relationship-type="editing === 'new' ? null : editing"
        :asset-types="assetTypes"
        @saved="finishEditing"
        @cancel="editing = null"
      />
    </section>
    <template v-else>
      <TechnicalMetadataToolbar
        v-model="searchQuery"
        label="Relationship types"
        placeholder="Search relationship types by name, code or description..."
        :has-filters="hasFilters"
        @clear="clearFilters"
      >
        <MarketplaceSelectFilter
          v-model="selectedStatus"
          label="Status filter"
          :options="statusOptions"
        />
      </TechnicalMetadataToolbar>
      <section
        v-if="viewing"
        class="metadata-editor relationship-combinations-detail"
        aria-labelledby="relationship-combinations-title"
      >
        <header class="metadata-editor__header relationship-combinations-detail__header">
          <h3 id="relationship-combinations-title">
            {{ viewing.name }}
          </h3>
          <button class="secondary-button" type="button" @click="viewing = null">
            Close combinations
          </button>
        </header>
        <div class="relationship-combinations-detail__body">
          <p v-if="viewing.description">
            {{ viewing.description }}
          </p>
          <AssetTypeCombinations
            :model-value="viewing.constraints"
            :asset-types="assetTypes"
            readonly
          />
        </div>
      </section>
      <p v-if="actionError" class="metadata-error" role="alert">
        {{ actionError }}
      </p>
      <div v-if="loading && !types.length" class="metadata-state" role="status">
        <span class="loading-state__bar" /><span>Loading relationship types...</span>
      </div>
      <div v-else-if="error" class="metadata-state">
        <p role="alert">Relationship types could not be loaded. {{ error }}</p>
        <button class="secondary-button" type="button" @click="load">Retry</button>
      </div>
      <div v-else-if="!types.length" class="metadata-state marketplace-empty-panel">
        <template v-if="hasFilters">
          <h3 class="marketplace-empty-heading">No relationship types match your search.</h3>
          <button class="secondary-button" type="button" @click="clearFilters">
            Clear filters
          </button>
        </template>
        <template v-else>
          <h3 class="marketplace-empty-heading">No relationship types defined</h3>
          <p class="marketplace-empty-description">
            Relationship Types describe how technical assets can relate to each other.
          </p>
          <MarketplacePrimaryAction
            label="Add relationship type"
            :disabled="optionsUnavailable"
            @click="edit('new')"
          />
        </template>
      </div>
      <section v-else class="metadata-results" aria-label="Relationship type results">
        <MarketplaceTableSurface label="Relationship types table" compact>
          <caption class="sr-only">
            Relationship types, allowed directional combinations, self relationship permissions,
            status and actions.
          </caption>
          <colgroup>
            <col class="relationship-name-column" />
            <col class="relationship-code-column" />
            <col class="relationship-description-column" />
            <col class="relationship-combinations-column" />
            <col class="relationship-self-column" />
            <col class="relationship-status-column" />
            <col class="relationship-actions-column" />
          </colgroup>
          <thead>
            <tr>
              <th scope="col">
                <span class="metadata-sort">Relationship</span>
              </th>
              <th scope="col">
                <span class="metadata-sort">Code</span>
              </th>
              <th scope="col">
                <span class="metadata-sort">Description</span>
              </th>
              <th scope="col">
                <span class="metadata-sort">Allowed combinations</span>
              </th>
              <th scope="col">
                <span class="metadata-sort">Self relationship</span>
              </th>
              <th scope="col">
                <span class="metadata-sort">Status</span>
              </th>
              <th scope="col" class="metadata-actions-cell">
                <span class="metadata-sort">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="type in types" :key="type.id">
              <td>
                <span class="metadata-name"
                  ><EntityIconBadge :icon="GitBranch" size="small" /><span :title="type.name">{{
                    type.name
                  }}</span></span
                >
              </td>
              <td class="relationship-code" :title="type.code">
                {{ type.code }}
              </td>
              <td>
                <span class="relationship-description" :title="type.description ?? undefined">{{
                  type.description || '—'
                }}</span>
              </td>
              <td>
                <button
                  class="relationship-combinations-link"
                  type="button"
                  :aria-label="`View combinations for ${type.name}`"
                  :disabled="optionsUnavailable"
                  :aria-expanded="viewing?.id === type.id"
                  @click="view(type)"
                >
                  {{
                    type.constraints.length
                      ? `${type.constraints.length} ${type.constraints.length === 1 ? 'combination' : 'combinations'}`
                      : '0 (Unrestricted)'
                  }}
                </button>
              </td>
              <td>{{ type.allow_self ? 'Allowed' : 'Not allowed' }}</td>
              <td>
                <MarketplaceStatusBadge
                  :label="type.is_active ? 'Active' : 'Inactive'"
                  :tone="type.is_active ? 'success' : 'neutral'"
                />
              </td>
              <td class="metadata-actions-cell">
                <div class="metadata-row-actions">
                  <MarketplaceIconAction
                    name="pencil"
                    :label="`Edit ${type.name}`"
                    :disabled="busyId !== null || optionsUnavailable"
                    @click="edit(type)"
                  />
                  <TechnicalMetadataActions :label="`More actions for ${type.name}`">
                    <button
                      type="button"
                      :disabled="busyId !== null || optionsUnavailable"
                      @click="edit(type, $event)"
                    >
                      Edit
                    </button>
                    <button
                      type="button"
                      :disabled="optionsUnavailable"
                      @click="view(type, $event)"
                    >
                      View combinations
                    </button>
                    <button
                      type="button"
                      :aria-label="`${type.is_active ? 'Deactivate' : 'Activate'} ${type.name}`"
                      :disabled="busyId !== null || (type.is_active && type.is_system_default)"
                      @click="toggleActive(type, $event)"
                    >
                      {{ type.is_active ? 'Deactivate' : 'Activate' }}
                    </button>
                    <span v-if="type.is_system_default"
                      >System default types must remain active.</span
                    >
                  </TechnicalMetadataActions>
                </div>
              </td>
            </tr>
          </tbody>
        </MarketplaceTableSurface>
        <TechnicalMetadataPagination
          :offset="offset"
          :count="types.length"
          :total="total"
          :page-size="PAGE_SIZE"
          :loading="loading"
          singular="relationship type"
          plural="relationship types"
          @page="goToPage"
        />
      </section>
    </template>
  </section>
</template>

<style scoped src="../shared/editor-form.css"></style>
<style scoped src="./technical-metadata-management.css"></style>
<style scoped>
.relationship-name-column {
  width: 19%;
}
.relationship-code-column {
  width: 12%;
}
.relationship-description-column {
  width: 23%;
}
.relationship-combinations-column {
  width: 17%;
}
.relationship-self-column {
  width: 12%;
}
.relationship-status-column {
  width: 8%;
}
.relationship-actions-column {
  width: 9%;
}
.relationship-code {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.relationship-description {
  display: block;
  overflow: hidden;
  color: var(--fg-secondary);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.relationship-combinations-link {
  min-height: var(--space-7);
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--link-color);
  font: inherit;
  cursor: pointer;
  text-align: left;
}
.relationship-combinations-link:hover {
  text-decoration: underline;
}
.relationship-combinations-link:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.relationship-combinations-link:disabled {
  opacity: var(--disabled-opacity);
  cursor: not-allowed;
}
.relationship-combinations-detail__header {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-3);
}
.relationship-combinations-detail__body {
  padding: 0 var(--space-5) var(--space-5);
}
.relationship-combinations-detail__body > p {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
@media (max-width: 700px) {
  .relationship-combinations-detail__body {
    padding-inline: var(--space-4);
  }
}
</style>

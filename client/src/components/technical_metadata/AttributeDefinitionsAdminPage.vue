<script setup lang="ts">
import { confirmAction } from '../../composables/useActionConfirmation';
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { ListChecks } from '@lucide/vue';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import MarketplaceIconAction from '../shared/MarketplaceIconAction.vue';
import MarketplacePrimaryAction from '../shared/MarketplacePrimaryAction.vue';
import MarketplaceSelectFilter from '../shared/MarketplaceSelectFilter.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import TechnicalMetadataToolbar from './TechnicalMetadataToolbar.vue';
import TechnicalMetadataPagination from './TechnicalMetadataPagination.vue';
import TechnicalMetadataActions from './TechnicalMetadataActions.vue';
import AttributeDefinitionForm from './AttributeDefinitionForm.vue';
import { listAllAssetTypes, type AssetType } from '../../services/assetTypes';
import {
  listAttributeDefinitions,
  getAttributeTypeOptions,
  attributeDataTypeLabel,
  deactivateAttributeDefinition,
  updateAttributeDefinition,
  type AttributeDefinition,
  type AttributeDataType,
} from '../../services/assetAttributeTypes';
import { formatAttributeDefault } from '../../services/attributeDefaults';

const PAGE_SIZE = 12;
const definitions = ref<AttributeDefinition[]>([]);
const assetTypes = ref<AssetType[]>([]);
const dataTypes = ref<AttributeDataType[]>([]);
const total = ref(0);
const offset = ref(0);
const loading = ref(true);
const optionsLoading = ref(true);
const error = ref('');
const optionsError = ref('');
const actionError = ref('');
const busyId = ref<number | null>(null);
const searchQuery = ref('');
const selectedDataType = ref('all');
const selectedAssetType = ref('all');
const selectedStatus = ref('all');
const editing = ref<AttributeDefinition | 'new' | null>(null);
const viewing = ref<AttributeDefinition | null>(null);
let searchTimer: ReturnType<typeof setTimeout> | undefined;
let requestId = 0;
let optionsRequestId = 0;
const hasFilters = computed(
  () =>
    !!searchQuery.value.trim() ||
    selectedDataType.value !== 'all' ||
    selectedStatus.value !== 'all' ||
    selectedAssetType.value !== 'all',
);
const optionsUnavailable = computed(() => optionsLoading.value || !!optionsError.value);
const dataTypeOptions = computed(() => [
  { value: 'all', label: 'Data type (All)' },
  ...dataTypes.value.map((value) => ({ value, label: attributeDataTypeLabel(value) })),
]);
const assetTypeOptions = computed(() => [
  { value: 'all', label: 'Asset Type (All)' },
  ...assetTypes.value.map((type) => ({ value: String(type.id), label: type.name })),
]);
const statusOptions = [
  { value: 'all', label: 'Status (All)' },
  { value: 'active', label: 'Active' },
  { value: 'inactive', label: 'Inactive' },
];
const columns = [
  'Attribute',
  'Code',
  'Data type',
  'Applicable Asset Type',
  'Required',
  'Status',
  'Actions',
];

async function load() {
  const current = ++requestId;
  loading.value = true;
  error.value = '';
  try {
    const page = await listAttributeDefinitions({
      search: searchQuery.value.trim(),
      dataType: selectedDataType.value === 'all' ? undefined : selectedDataType.value,
      active: selectedStatus.value === 'all' ? undefined : selectedStatus.value === 'active',
      assetTypeId: selectedAssetType.value === 'all' ? undefined : Number(selectedAssetType.value),
      offset: offset.value,
      limit: PAGE_SIZE,
    });
    if (current !== requestId) return;
    definitions.value = page.items;
    total.value = page.total;
  } catch (caught) {
    if (current === requestId)
      error.value =
        caught instanceof Error ? caught.message : 'Unable to load attribute definitions.';
  } finally {
    if (current === requestId) loading.value = false;
  }
}
async function loadOptions() {
  const current = ++optionsRequestId;
  optionsLoading.value = true;
  optionsError.value = '';
  try {
    const [types, options] = await Promise.all([listAllAssetTypes(), getAttributeTypeOptions()]);
    if (current !== optionsRequestId) return;
    assetTypes.value = types;
    dataTypes.value = options.data_types;
  } catch (caught) {
    if (current === optionsRequestId)
      optionsError.value =
        caught instanceof Error ? caught.message : 'Unable to load attribute options.';
  } finally {
    if (current === optionsRequestId) optionsLoading.value = false;
  }
}
function resetAndLoad() {
  clearTimeout(searchTimer);
  offset.value = 0;
  viewing.value = null;
  void load();
}
watch(searchQuery, () => {
  clearTimeout(searchTimer);
  requestId += 1;
  searchTimer = setTimeout(resetAndLoad, 300);
});
watch([selectedDataType, selectedStatus, selectedAssetType], resetAndLoad);
onMounted(() => {
  void load();
  void loadOptions();
});
onBeforeUnmount(() => {
  clearTimeout(searchTimer);
  requestId += 1;
  optionsRequestId += 1;
});
function clearFilters() {
  searchQuery.value = '';
  selectedDataType.value = 'all';
  selectedAssetType.value = 'all';
  selectedStatus.value = 'all';
}
function goToPage(page: number) {
  if (page < 1 || page > Math.ceil(total.value / PAGE_SIZE)) return;
  clearTimeout(searchTimer);
  offset.value = (page - 1) * PAGE_SIZE;
  viewing.value = null;
  void load();
}
function edit(definition: AttributeDefinition | 'new') {
  viewing.value = null;
  editing.value = definition;
}
function finishEditing() {
  editing.value = null;
  resetAndLoad();
}
async function toggleActive(definition: AttributeDefinition) {
  if (busyId.value !== null) return;
  if (
    definition.is_active &&
    !(await confirmAction(
      `Deactivate ${definition.name} for ${definition.asset_type.name}? Stored Asset values are kept.`,
      'Deactivate attribute',
    ))
  )
    return;
  busyId.value = definition.id;
  actionError.value = '';
  try {
    if (definition.is_active) await deactivateAttributeDefinition(definition.id);
    else await updateAttributeDefinition(definition.id, { is_active: true });
    viewing.value = null;
    offset.value = 0;
    await load();
  } catch (caught) {
    actionError.value =
      caught instanceof Error ? caught.message : 'Unable to update this attribute definition.';
  } finally {
    busyId.value = null;
  }
}
function defaultLabel(definition: AttributeDefinition) {
  return definition.default_value === null
    ? 'No default'
    : formatAttributeDefault(
        definition.default_value,
        definition.data_type,
        definition.is_multi_value,
      ) || 'Empty string';
}
</script>

<template>
  <section
    class="attribute-definitions metadata-management"
    aria-labelledby="attribute-definitions-title"
    :aria-busy="loading"
  >
    <header class="metadata-management__header">
      <div>
        <h2 id="attribute-definitions-title">Attribute Definitions</h2>
        <p>Define reusable metadata properties for technical assets.</p>
      </div>
      <MarketplacePrimaryAction
        v-if="!editing"
        label="Add attribute"
        :disabled="busyId !== null || optionsUnavailable || !assetTypes.length"
        @click="edit('new')"
      />
    </header>
    <p v-if="optionsError" class="metadata-error" role="alert">
      Attribute options could not be loaded. {{ optionsError }}
      <button class="secondary-button" type="button" @click="loadOptions">Retry options</button>
    </p>
    <p v-else-if="!optionsLoading && !assetTypes.length" class="metadata-error">
      Create an Asset Type in the Asset Types tab before adding an attribute definition.
    </p>
    <section v-if="editing" class="metadata-editor" aria-labelledby="attribute-form-title">
      <header class="metadata-editor__header">
        <h3 id="attribute-form-title">
          {{ editing === 'new' ? 'Add attribute' : `Edit ${editing.name}` }}
        </h3>
        <p>Configure a definition for one Asset Type, not the values of an individual Asset.</p>
      </header>
      <AttributeDefinitionForm
        :definition="editing === 'new' ? null : editing"
        :asset-types="assetTypes"
        :data-types="dataTypes"
        @saved="finishEditing"
        @cancel="editing = null"
      />
    </section>
    <template v-else>
      <TechnicalMetadataToolbar
        v-model="searchQuery"
        label="Attributes"
        placeholder="Search attributes by name, code or description..."
        :has-filters="hasFilters"
        extra-filter
        @clear="clearFilters"
      >
        <MarketplaceSelectFilter
          v-model="selectedDataType"
          label="Data type filter"
          :options="dataTypeOptions"
          :disabled="optionsUnavailable"
        />
        <MarketplaceSelectFilter
          v-model="selectedAssetType"
          label="Asset Type filter"
          :options="assetTypeOptions"
          :disabled="optionsUnavailable"
        />
        <MarketplaceSelectFilter
          v-model="selectedStatus"
          label="Status filter"
          :options="statusOptions"
        />
      </TechnicalMetadataToolbar>
      <section
        v-if="viewing"
        class="metadata-editor attribute-assignments"
        aria-labelledby="attribute-assignments-title"
      >
        <header class="metadata-editor__header attribute-assignments__header">
          <h3 id="attribute-assignments-title">{{ viewing.name }} assignments</h3>
          <button class="secondary-button" type="button" @click="viewing = null">
            Close assignments
          </button>
        </header>
        <div class="attribute-assignments__body">
          <p>{{ viewing.description || 'No description provided.' }}</p>
          <p>
            {{ attributeDataTypeLabel(viewing.data_type) }} definition. Each definition belongs to
            one Asset Type; codes may be reused in separate definitions for other types.
          </p>
          <MarketplaceTableSurface label="Attribute assignments" compact>
            <thead>
              <tr>
                <th scope="col">Asset Type</th>
                <th scope="col">Required</th>
                <th scope="col">Default value</th>
                <th scope="col">Multiple values</th>
                <th scope="col">Status</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>{{ viewing.asset_type.name }}</td>
                <td>{{ viewing.is_required ? 'Required' : 'Optional' }}</td>
                <td class="attribute-default-preview">
                  {{ defaultLabel(viewing) }}
                </td>
                <td>{{ viewing.is_multi_value ? 'Yes' : 'No' }}</td>
                <td>
                  <MarketplaceStatusBadge
                    :label="viewing.is_active ? 'Active' : 'Inactive'"
                    :tone="viewing.is_active ? 'success' : 'neutral'"
                  />
                </td>
              </tr>
            </tbody>
          </MarketplaceTableSurface>
          <p>
            Defaults apply only to newly created Assets. Deactivating this definition preserves
            stored Asset values.
          </p>
        </div>
      </section>
      <p v-if="actionError" class="metadata-error" role="alert">
        {{ actionError }}
      </p>
      <div v-if="loading && !definitions.length" class="metadata-state" role="status">
        <span class="loading-state__bar" /><span>Loading attribute definitions...</span>
      </div>
      <div v-else-if="error" class="metadata-state">
        <p role="alert">Attribute definitions could not be loaded. {{ error }}</p>
        <button class="secondary-button" type="button" @click="load">Retry</button>
      </div>
      <div v-else-if="!definitions.length" class="metadata-state marketplace-empty-panel">
        <template v-if="hasFilters">
          <h3 class="marketplace-empty-heading">No attribute definitions match your search.</h3>
          <button class="secondary-button" type="button" @click="clearFilters">
            Clear filters
          </button>
        </template>
        <template v-else>
          <h3 class="marketplace-empty-heading">No attribute definitions</h3>
          <p class="marketplace-empty-description">
            Attribute Definitions describe reusable metadata properties that can be captured for
            technical assets.
          </p>
          <MarketplacePrimaryAction
            label="Add attribute"
            :disabled="optionsUnavailable || !assetTypes.length"
            @click="edit('new')"
          />
        </template>
      </div>
      <section v-else class="metadata-results" aria-label="Attribute definition results">
        <MarketplaceTableSurface label="Attribute definitions table" compact>
          <caption class="sr-only">
            Technical attribute definitions, data types, owning Asset Types, required settings,
            status and actions. Not individual Asset values.
          </caption>
          <colgroup>
            <col class="attribute-name-column" />
            <col class="attribute-code-column" />
            <col class="attribute-data-column" />
            <col class="attribute-owner-column" />
            <col class="attribute-required-column" />
            <col class="attribute-status-column" />
            <col class="attribute-actions-column" />
          </colgroup>
          <thead>
            <tr>
              <th
                v-for="column in columns"
                :key="column"
                scope="col"
                :class="{ 'metadata-actions-cell': column === 'Actions' }"
              >
                <span class="metadata-sort">{{ column }}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="definition in definitions" :key="definition.id">
              <td>
                <span class="metadata-name"
                  ><EntityIconBadge :icon="ListChecks" size="small" /><span
                    :title="definition.description || definition.name"
                    >{{ definition.name }}</span
                  ></span
                >
              </td>
              <td class="attribute-code" :title="definition.code">
                {{ definition.code }}
              </td>
              <td>{{ attributeDataTypeLabel(definition.data_type) }}</td>
              <td>
                <button
                  class="attribute-assignment-link"
                  type="button"
                  :aria-label="`View assignments for ${definition.name} (${definition.asset_type.name})`"
                  :aria-expanded="viewing?.id === definition.id"
                  @click="viewing = viewing?.id === definition.id ? null : definition"
                >
                  {{ definition.asset_type.name }}
                </button>
              </td>
              <td>
                <MarketplaceStatusBadge
                  :label="definition.is_required ? 'Required' : 'Optional'"
                  :tone="definition.is_required ? 'success' : 'neutral'"
                />
              </td>
              <td>
                <MarketplaceStatusBadge
                  :label="definition.is_active ? 'Active' : 'Inactive'"
                  :tone="definition.is_active ? 'success' : 'neutral'"
                />
              </td>
              <td class="metadata-actions-cell">
                <div class="metadata-row-actions">
                  <MarketplaceIconAction
                    name="pencil"
                    :label="`Edit ${definition.name} (${definition.asset_type.name})`"
                    :disabled="busyId !== null || optionsUnavailable"
                    @click="edit(definition)"
                  />
                  <TechnicalMetadataActions
                    v-slot="{ close }"
                    :label="`More actions for ${definition.name} (${definition.asset_type.name})`"
                  >
                    <button
                      type="button"
                      :disabled="busyId !== null || optionsUnavailable"
                      @click="
                        close();
                        edit(definition);
                      "
                    >
                      Edit
                    </button>
                    <button
                      type="button"
                      @click="
                        close();
                        viewing = definition;
                      "
                    >
                      View assignments
                    </button>
                    <button
                      type="button"
                      :aria-label="`${definition.is_active ? 'Deactivate' : 'Activate'} ${definition.name} (${definition.asset_type.name})`"
                      :disabled="busyId !== null"
                      @click="
                        close();
                        toggleActive(definition);
                      "
                    >
                      {{ definition.is_active ? 'Deactivate' : 'Activate' }}
                    </button>
                  </TechnicalMetadataActions>
                </div>
              </td>
            </tr>
          </tbody>
        </MarketplaceTableSurface>
        <TechnicalMetadataPagination
          :offset="offset"
          :count="definitions.length"
          :total="total"
          :page-size="PAGE_SIZE"
          :loading="loading"
          singular="attribute definition"
          plural="attribute definitions"
          @page="goToPage"
        />
      </section>
    </template>
  </section>
</template>

<style scoped src="../shared/editor-form.css"></style>
<style scoped src="./technical-metadata-management.css"></style>
<style scoped>
.attribute-name-column {
  width: 23%;
}
.attribute-code-column {
  width: 15%;
}
.attribute-data-column {
  width: 11%;
}
.attribute-owner-column {
  width: 20%;
}
.attribute-required-column {
  width: 11%;
}
.attribute-status-column {
  width: 10%;
}
.attribute-actions-column {
  width: 10%;
}
.attribute-code {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.attribute-assignment-link {
  min-height: var(--space-7);
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--link-color);
  font: inherit;
  cursor: pointer;
  text-align: left;
}
.attribute-assignment-link:hover {
  text-decoration: underline;
}
.attribute-assignment-link:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.attribute-assignments__header {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-3);
}
.attribute-assignments__body {
  padding: 0 var(--space-5) var(--space-5);
}
.attribute-assignments__body p {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.attribute-default-preview {
  white-space: pre-wrap;
}
@media (max-width: 700px) {
  .attribute-assignments__body {
    padding-inline: var(--space-4);
  }
}
</style>

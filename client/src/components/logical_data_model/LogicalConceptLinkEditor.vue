<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import ContributionNotice from '../shared/ContributionNotice.vue';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { ApiError } from '../../services/auth';
import {
  getLogicalLinkEditor,
  searchLogicalLinkOptions,
  updateLogicalLinks,
} from '../../services/logicalDataModels';
import type { LogicalLinkEditor } from '../../services/generated/logical_link_editor';
import type { LogicalLinkOption } from '../../services/generated/logical_link_option';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import MarketplaceInformationCard from '../shared/MarketplaceInformationCard.vue';
import AppSelect, { type AppSelectOption } from '../shared/AppSelect.vue';
import '../shared/editor-form.css';

const props = defineProps<{
  modelId: number;
  conceptId: number;
  kind: 'entities' | 'attributes';
}>();
const state = ref<LogicalLinkEditor | null>(null);
const businessId = ref<number | null>(null);
const physicalId = ref<number | null>(null);
const collectionId = ref<number | null>(null);
const collectionChanged = ref(false);
const databaseId = ref<number | null>(null);
const schemaId = ref<number | null>(null);
const scopeChanged = ref(false);
const businessReviewed = ref(false);
const physicalReviewed = ref(false);
const loading = ref(true);
const error = ref('');
const saving = ref(false);
const saveError = ref('');
const conflict = ref(false);
let sequence = 0;
let controller: AbortController | undefined;
let alive = true;
const detailRoute = computed(
  () => `logical-data-models/${props.modelId}/${props.kind}/${props.conceptId}`,
);
const guard = useUnsavedChanges(
  () => ({
    businessId: businessId.value,
    physicalId: physicalId.value,
    businessReviewed: businessReviewed.value,
    physicalReviewed: physicalReviewed.value,
  }),
  { ready: () => !!state.value && !loading.value, busy: () => saving.value },
);
const businessLabel = computed(() =>
  props.kind === 'attributes' ? 'Business Attribute' : 'Business Object',
);
const physicalLabel = computed(() =>
  props.kind === 'attributes' ? 'Column Asset' : 'Table Asset',
);
const canSave = computed(
  () =>
    guard.dirty.value &&
    businessReviewed.value &&
    physicalReviewed.value &&
    !saving.value &&
    !conflict.value,
);
function option(item: LogicalLinkOption): AppSelectOption<number | null> {
  // Picker context distinguishes identical names across Collections, Source systems and physical containers.
  return {
    value: item.id,
    label: item.name,
    description: [item.context, item.qualified_name].filter(Boolean).join(' · '),
    entityType: ['database', 'schema', 'table', 'view', 'column'].includes(item.kind)
      ? 'data_asset'
      : item.kind === 'collection'
        ? 'glossary'
        : item.kind === 'business_object'
          ? 'business_object'
          : 'business_attribute',
  };
}
const emptyOption: AppSelectOption<number | null> = { value: null, label: 'No link' };
const businessOptions = computed(() => [
  ...(businessReviewed.value && businessId.value == null ? [emptyOption] : []),
  ...(state.value?.business && state.value.business.id === businessId.value
    ? [option(state.value.business)]
    : []),
]);
const physicalOptions = computed(() => [
  ...(physicalReviewed.value && physicalId.value == null ? [emptyOption] : []),
  ...(state.value?.physical && state.value.physical.id === physicalId.value
    ? [option(state.value.physical)]
    : []),
]);
const allCollections: AppSelectOption<number | null> = { value: null, label: 'All collections' };
const collectionOptions = computed(() => [
  allCollections,
  ...(state.value?.collection ? [option(state.value.collection)] : []),
]);
const businessError = computed(() => {
  // Changing the search boundary requires an explicit replacement or removal of the existing link.
  if (businessReviewed.value) return '';
  return collectionChanged.value
    ? `Scope changed. Choose a ${businessLabel.value} or No link to continue.`
    : `${state.value?.business_count ?? 0} current links. Choose one or No link to continue.`;
});
function changeCollection(value: number | null) {
  // A Collection filters candidate Business Objects or Attributes without becoming a mapping.
  if (collectionId.value === value) return;
  collectionId.value = value;
  if (businessId.value != null || !businessReviewed.value) businessReviewed.value = false;
  businessId.value = null;
  collectionChanged.value = true;
}
async function collectionSearch(query: string, signal?: AbortSignal) {
  // Only readable Collections appear in the scope selector.
  return (
    await searchLogicalLinkOptions(
      props.modelId,
      props.kind,
      props.conceptId,
      'collection',
      query,
      signal,
    )
  ).map(option);
}
const allDatabases: AppSelectOption<number | null> = { value: null, label: 'All databases' };
const allSchemas: AppSelectOption<number | null> = { value: null, label: 'All schemas' };
const databaseOptions = computed(() => [
  allDatabases,
  ...(state.value?.database ? [option(state.value.database)] : []),
]);
const schemaOptions = computed(() => [
  allSchemas,
  ...(state.value?.schema_scope && state.value.schema_scope.id === schemaId.value
    ? [option(state.value.schema_scope)]
    : []),
]);
const physicalError = computed(() => {
  // Scope filters never silently turn a previously selected implementation into a saved removal.
  if (physicalReviewed.value) return '';
  if (scopeChanged.value)
    return `Scope changed. Choose a ${props.kind === 'attributes' ? 'Column' : 'Table'} or No link to continue.`;
  if (state.value?.physical?.kind === 'view')
    return 'Views cannot be linked to Logical Entities. Choose a Table or No link.';
  return `${state.value?.physical_count ?? 0} current links. Choose one or No link to continue.`;
});
function changeScope(layer: 'database' | 'schema', value: number | null) {
  // A new Database clears its dependent Schema and aborts stale results through keyed pickers.
  if ((layer === 'database' ? databaseId.value : schemaId.value) === value) return;
  if (layer === 'database') {
    databaseId.value = value;
    schemaId.value = null;
  } else schemaId.value = value;
  if (physicalId.value != null || !physicalReviewed.value) physicalReviewed.value = false;
  physicalId.value = null;
  scopeChanged.value = true;
}
async function databaseSearch(query: string, signal?: AbortSignal) {
  // Databases set the search boundary without becoming a physical implementation themselves.
  return (
    await searchLogicalLinkOptions(
      props.modelId,
      props.kind,
      props.conceptId,
      'database',
      query,
      signal,
    )
  ).map(option);
}
async function schemaSearch(query: string, signal?: AbortSignal) {
  // A Schema can be selected independently or narrowed to the selected Database's containment.
  return (
    await searchLogicalLinkOptions(
      props.modelId,
      props.kind,
      props.conceptId,
      'schema',
      query,
      signal,
      { databaseId: databaseId.value },
    )
  ).map(option);
}
async function businessSearch(query: string, signal?: AbortSignal) {
  // Search the business layer at exactly the logical concept's level.
  return (
    await searchLogicalLinkOptions(
      props.modelId,
      props.kind,
      props.conceptId,
      'business',
      query,
      signal,
      { collectionId: collectionId.value },
    )
  ).map(option);
}
async function physicalSearch(query: string, signal?: AbortSignal) {
  // Entity and Attribute pickers cannot select each other's physical Asset types.
  return (
    await searchLogicalLinkOptions(
      props.modelId,
      props.kind,
      props.conceptId,
      'physical',
      query,
      signal,
      { databaseId: databaseId.value, schemaId: schemaId.value },
    )
  ).map(option);
}
async function load() {
  // A refreshed version replaces the draft only after the visitor explicitly chooses to reload it.
  controller?.abort();
  controller = new AbortController();
  const active = controller;
  const current = ++sequence;
  loading.value = true;
  error.value = '';
  try {
    const result = await getLogicalLinkEditor(
      props.modelId,
      props.kind,
      props.conceptId,
      active.signal,
    );
    if (!alive || active.signal.aborted || current !== sequence) return;
    state.value = result;
    businessId.value = result.business?.id ?? null;
    collectionId.value = result.collection?.id ?? null;
    collectionChanged.value = false;
    physicalId.value = result.physical?.id ?? null;
    databaseId.value = result.database?.id ?? null;
    schemaId.value = result.schema_scope?.id ?? null;
    scopeChanged.value = false;
    businessReviewed.value = result.business_count <= 1;
    physicalReviewed.value = result.physical_count <= 1 && result.physical?.kind !== 'view';
    saveError.value = '';
    conflict.value = false;
  } catch (caught) {
    if (alive && !active.signal.aborted)
      error.value =
        caught instanceof ApiError && caught.status === 403
          ? caught.message
          : 'The current links could not be loaded. Please try again.';
  } finally {
    if (alive && !active.signal.aborted && current === sequence) {
      loading.value = false;
      guard.markSaved();
    }
  }
}
function cancel() {
  // Existing unsaved-change handling protects both Cancel and catalogue navigation.
  void guard.run(() => {
    window.location.hash = detailRoute.value;
  });
}
function reload() {
  // Re-review imported information and link selections together after a concurrent change.
  void guard.run(() => {
    window.location.reload();
  });
}
async function save() {
  if (!(await contributions.check())) return;
  // The mutation contains no imported properties and returns to the saved read-only detail page.
  if (!state.value || !canSave.value) return;
  const current = sequence;
  const destination = detailRoute.value;
  saving.value = true;
  saveError.value = '';
  try {
    await updateLogicalLinks(props.modelId, props.kind, props.conceptId, {
      row_version: state.value.row_version,
      business_term_id: businessId.value,
      asset_id: physicalId.value,
      ...(collectionId.value != null ? { collection_id: collectionId.value } : {}),
      ...(databaseId.value != null ? { database_id: databaseId.value } : {}),
      ...(schemaId.value != null ? { schema_id: schemaId.value } : {}),
    });
    if (!alive || current !== sequence) return;
    guard.markSaved();
    window.location.hash = destination;
  } catch (caught) {
    if (!alive || current !== sequence) return;
    conflict.value = caught instanceof ApiError && caught.status === 409;
    saveError.value =
      caught instanceof Error
        ? caught.message
        : 'The links could not be saved. Your selections are kept.';
  } finally {
    if (alive && current === sequence) saving.value = false;
  }
}
watch(
  () => [props.modelId, props.kind, props.conceptId],
  () => {
    state.value = null;
    void load();
  },
  { immediate: true },
);
onBeforeUnmount(() => {
  // A completed request from a closed editor must not navigate away from the next page.
  alive = false;
  sequence++;
  controller?.abort();
});
const contributions = useContributionAccess(
  'logical_data_model',
  () => ({ resourceId: props.modelId }),
  'contribute',
);
</script>

<template>
  <MarketplaceInformationCard title="Layer links">
    <ContributionNotice :message="contributions.message.value" />
    <p v-if="loading" role="status">Loading current links…</p>
    <template v-else-if="error"
      ><p role="alert">{{ error }}</p>
      <button type="button" class="secondary-button" @click="load">Retry links</button></template
    >
    <form
      v-else-if="state"
      aria-label="Edit layer links"
      :aria-busy="saving"
      @submit.prevent="save"
    >
      <div class="glossary-edit-card__header">
        <div class="metadata">
          Select up to one link from each layer. All other information is supplied by the import and
          is read-only.
        </div>
      </div>
      <div class="glossary-form-grid">
        <div class="glossary-form-field glossary-form-field--full">
          <h3>Business scope</h3>
          <div class="metadata">
            Choose a collection to narrow business-layer items. This selection is a search filter.
          </div>
        </div>
        <AppSelect
          id="logical-business-collection"
          class="glossary-form-field--full"
          label="Collection scope"
          :model-value="collectionId"
          :options="collectionOptions"
          :pinned-options="[allCollections]"
          :remote-search="collectionSearch"
          searchable
          :disabled="saving"
          empty-text="No matching collections."
          search-placeholder="Search collections..."
          @update:model-value="changeCollection"
        />
        <AppSelect
          :key="`business-${collectionId}`"
          id="logical-business-link"
          class="glossary-form-field--full"
          :label="businessLabel"
          :model-value="businessId"
          :options="businessOptions"
          :pinned-options="[emptyOption]"
          :remote-search="businessSearch"
          searchable
          :disabled="saving"
          placeholder="Choose a business-layer link"
          empty-text="No matching business-layer items."
          helper-text="Maximum one selection. Search to narrow the first 25 matches."
          :error="businessError"
          @update:model-value="
            businessId = $event;
            businessReviewed = true;
          "
        />
        <div class="glossary-form-field glossary-form-field--full">
          <h3>Physical scope</h3>
          <div class="metadata">
            Choose a database, a schema, or both to narrow physical assets. These selections are
            search filters.
          </div>
        </div>
        <AppSelect
          id="logical-physical-database"
          label="Database scope"
          :model-value="databaseId"
          :options="databaseOptions"
          :pinned-options="[allDatabases]"
          :remote-search="databaseSearch"
          searchable
          :disabled="saving"
          empty-text="No matching databases."
          search-placeholder="Search databases..."
          @update:model-value="changeScope('database', $event)"
        />
        <AppSelect
          :key="`schema-${databaseId}`"
          id="logical-physical-schema"
          label="Schema scope"
          :model-value="schemaId"
          :options="schemaOptions"
          :pinned-options="[allSchemas]"
          :remote-search="schemaSearch"
          searchable
          :disabled="saving"
          empty-text="No matching schemas."
          search-placeholder="Search schemas..."
          @update:model-value="changeScope('schema', $event)"
        />
        <div class="glossary-form-field glossary-form-field--full">
          <AppSelect
            :key="`physical-${databaseId}-${schemaId}`"
            id="logical-physical-link"
            :label="physicalLabel"
            :model-value="physicalId"
            :options="physicalOptions"
            :pinned-options="[emptyOption]"
            :remote-search="physicalSearch"
            searchable
            :disabled="saving"
            placeholder="Choose a physical-layer link"
            empty-text="No matching physical-layer items."
            helper-text="Maximum one selection within the database/schema scope."
            :error="physicalError"
            @update:model-value="
              physicalId = $event;
              physicalReviewed = true;
            "
          />
        </div>
      </div>
      <p v-if="saveError" class="glossary-form-message--error" role="alert">{{ saveError }}</p>
      <div class="glossary-form-actions">
        <button v-if="conflict" type="button" class="secondary-button" @click="reload">
          Reload page
        </button>
        <button type="button" class="secondary-button" :disabled="saving" @click="cancel">
          Cancel
        </button>
        <button
          type="submit"
          class="save-button"
          :disabled="!canSave || !contributions.allowed.value"
        >
          {{ saving ? 'Saving…' : 'Save links' }}
        </button>
      </div>
    </form>
  </MarketplaceInformationCard>
</template>

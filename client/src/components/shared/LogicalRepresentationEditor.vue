<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import ContributionNotice from './ContributionNotice.vue';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { ApiError } from '../../services/auth';
import type { LogicalRepresentationApi } from '../../services/logicalRepresentations';
import type { LogicalRepresentationEditor } from '../../services/generated/logical_representation_editor';
import type { LogicalRepresentationOption } from '../../services/generated/logical_representation_option';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import MarketplaceInformationCard from './MarketplaceInformationCard.vue';
import AppSelect, { type AppSelectOption } from './AppSelect.vue';
import './editor-form.css';

const props = defineProps<{
  contributionResource?: 'data_asset' | 'business_term';
  identity: number;
  attribute: boolean;
  api: LogicalRepresentationApi;
  detailsLabel: string;
  idPrefix: string;
  disabled?: boolean;
}>();
const emit = defineEmits<{ busy: [value: boolean] }>();
const state = ref<LogicalRepresentationEditor | null>(null);
const modelId = ref<number | null>(null);
const logicalId = ref<number | null>(null);
const reviewed = ref(false);
const scopeChanged = ref(false);
const loading = ref(true);
const error = ref('');
const saveError = ref('');
const notice = ref('');
const saving = ref(false);
const conflict = ref(false);
let sequence = 0;
let controller: AbortController | undefined;
let alive = true;
const label = computed(() => (props.attribute ? 'Logical Attribute' : 'Logical Entity'));
const guard = useUnsavedChanges(() => ({ logicalId: logicalId.value, reviewed: reviewed.value }), {
  ready: () => !!state.value && !loading.value,
  busy: () => saving.value,
});
const canSave = computed(
  () => guard.dirty.value && reviewed.value && !saving.value && !props.disabled && !conflict.value,
);
const noLink: AppSelectOption<number | null> = { value: null, label: 'No link' };
const allModels: AppSelectOption<number | null> = { value: null, label: 'All logical data models' };

function option(item: LogicalRepresentationOption): AppSelectOption<number | null> {
  // Model and parent context distinguish similarly named logical concepts.
  return {
    value: item.id,
    label: item.name,
    description: item.context ?? undefined,
    entityType: item.kind,
  };
}
const models = computed(() => [
  allModels,
  ...(state.value?.model ? [option(state.value.model)] : []),
]);
const logicalOptions = computed(() => [
  ...(reviewed.value && logicalId.value == null ? [noLink] : []),
  ...(state.value?.logical && state.value.logical.id === logicalId.value
    ? [option(state.value.logical)]
    : []),
]);
const selectionError = computed(() => {
  // Scope changes require a deliberate new representation or explicit removal of the current link.
  if (reviewed.value) return '';
  return scopeChanged.value
    ? `Scope changed. Choose a ${label.value} or No link to continue.`
    : `${state.value?.logical_count ?? 0} current links. Choose one or No link to continue.`;
});
function changeModel(value: number | null) {
  // The scope itself is not saved; clearing a prior target must never silently remove its relationship.
  if (modelId.value === value) return;
  modelId.value = value;
  if (logicalId.value != null || !reviewed.value) reviewed.value = false;
  logicalId.value = null;
  scopeChanged.value = true;
  notice.value = '';
}
async function modelSearch(query: string, signal?: AbortSignal) {
  // Only published models appear as searchable scope choices.
  return (await props.api.search(props.identity, 'model', query, signal)).map(option);
}
async function logicalSearch(query: string, signal?: AbortSignal) {
  // Tables and Business Objects select Entities; Columns and Business Attributes select Attributes within the chosen model.
  return (await props.api.search(props.identity, 'logical', query, signal, modelId.value)).map(
    option,
  );
}
function accept(result: LogicalRepresentationEditor) {
  // A successful read or save restores the exact canonical relationship and its containing model.
  state.value = result;
  modelId.value = result.model?.id ?? null;
  logicalId.value = result.logical?.id ?? null;
  reviewed.value = result.logical_count <= 1;
  scopeChanged.value = false;
  conflict.value = false;
  guard.markSaved();
}
async function load() {
  // Stale responses from a previous catalogue item cannot replace the current editor.
  controller?.abort();
  controller = new AbortController();
  const active = controller;
  const current = ++sequence;
  loading.value = true;
  error.value = '';
  saveError.value = '';
  notice.value = '';
  try {
    const result = await props.api.read(props.identity, active.signal);
    if (alive && !active.signal.aborted && current === sequence) accept(result);
  } catch (caught) {
    if (alive && !active.signal.aborted)
      error.value =
        caught instanceof ApiError
          ? caught.message
          : 'The logical representation could not be loaded. Please try again.';
  } finally {
    if (alive && !active.signal.aborted && current === sequence) {
      loading.value = false;
      guard.markSaved();
    }
  }
}
async function save() {
  // Representation changes save independently from business or Asset metadata, like other relationship controls.
  if (!state.value || !canSave.value) return;
  const current = sequence;
  saving.value = true;
  emit('busy', true);
  saveError.value = '';
  notice.value = '';
  try {
    if (!(await contributions.check()) || !(await targetContributions.check())) return;
    const result = await props.api.save(props.identity, {
      version: state.value.version,
      logical_concept_id: logicalId.value,
      ...(modelId.value != null ? { logical_model_id: modelId.value } : {}),
    });
    if (!alive || current !== sequence) return;
    accept(result);
    notice.value = 'Logical representation saved. The same link is shown on the logical concept.';
  } catch (caught) {
    if (!alive || current !== sequence) return;
    conflict.value = caught instanceof ApiError && caught.status === 409;
    saveError.value =
      caught instanceof Error
        ? caught.message
        : 'The logical representation could not be saved. Your selection is kept.';
  } finally {
    if (alive && current === sequence) {
      saving.value = false;
      emit('busy', false);
    }
  }
}
// Changing business kind must explicitly discard an incompatible unsaved representation before publication.
defineExpose({
  confirmKindChange: () =>
    guard.run(() => {
      if (state.value) accept(state.value);
    }),
});
watch(
  () => [props.identity, props.attribute],
  () => {
    state.value = null;
    void load();
  },
  { immediate: true },
);
onBeforeUnmount(() => {
  // A late read or save after navigation cannot alter another reverse editor.
  alive = false;
  sequence++;
  controller?.abort();
});
const targetContributions = useContributionAccess(
  'logical_data_model',
  () => ({ resourceId: modelId.value || undefined }),
  'contribute',
);
// Physical-side mapping permission is independent from Asset metadata permission.
const contributions = useContributionAccess(
  () => props.contributionResource ?? 'logical_data_model',
  () => ({ resourceId: props.contributionResource ? props.identity : modelId.value || undefined }),
  () =>
    props.contributionResource === 'data_asset'
      ? 'manage_logical_mappings'
      : props.contributionResource === 'business_term'
        ? 'manage_relationships'
        : 'contribute',
);
</script>

<template>
  <MarketplaceInformationCard title="Logical representation">
    <ContributionNotice
      :message="contributions.message.value || targetContributions.message.value"
    />
    <p v-if="loading" role="status">Loading logical representation…</p>
    <template v-else-if="error">
      <p role="alert">{{ error }}</p>
      <button type="button" class="secondary-button" :disabled="disabled" @click="load">
        Retry logical links
      </button>
    </template>
    <form
      v-else-if="state"
      aria-label="Edit logical representation"
      :aria-busy="saving"
      @submit.prevent="save"
    >
      <div class="glossary-edit-card__header">
        <div class="metadata">
          Select up to one logical representation. Save this relationship separately from the
          {{ detailsLabel }}.
        </div>
      </div>
      <div class="glossary-form-grid">
        <AppSelect
          :id="`${idPrefix}-model`"
          class="glossary-form-field--full"
          label="Logical Data Model scope"
          :model-value="modelId"
          :options="models"
          :pinned-options="[allModels]"
          :remote-search="modelSearch"
          searchable
          :disabled="saving || disabled"
          search-placeholder="Search logical data models..."
          empty-text="No matching logical data models."
          helper-text="Choose a model to narrow the logical concepts. This selection is a search filter."
          @update:model-value="changeModel"
        />
        <AppSelect
          :key="`logical-${modelId}`"
          :id="`${idPrefix}-concept`"
          class="glossary-form-field--full"
          :label="label"
          :model-value="logicalId"
          :options="logicalOptions"
          :pinned-options="[noLink]"
          :remote-search="logicalSearch"
          searchable
          :disabled="saving || disabled"
          placeholder="Choose a logical representation"
          empty-text="No matching available logical concepts."
          helper-text="Maximum one selection. Search to narrow the first 25 matches."
          :error="selectionError"
          @update:model-value="
            logicalId = $event;
            reviewed = true;
            notice = '';
          "
        />
      </div>
      <p v-if="saveError" class="glossary-form-message--error" role="alert">{{ saveError }}</p>
      <p v-if="notice" class="glossary-form-message" role="status">{{ notice }}</p>
      <div class="glossary-form-actions">
        <button
          v-if="conflict"
          type="button"
          class="secondary-button"
          :disabled="saving || disabled"
          @click="guard.confirm(load)"
        >
          Reload logical links
        </button>
        <button
          type="submit"
          class="save-button"
          :disabled="!canSave || !contributions.allowed.value || !targetContributions.allowed.value"
        >
          {{ saving ? 'Saving…' : 'Save logical link' }}
        </button>
      </div>
    </form>
  </MarketplaceInformationCard>
</template>

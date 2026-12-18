<script setup lang="ts">
import ContributionNotice from '../shared/ContributionNotice.vue';
import { useContributionAccess } from '../../composables/useContributionAccess';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import { onBeforeUnmount, onMounted, ref, shallowRef } from 'vue';
import { Shield } from '@lucide/vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import ClassificationBadge from './ClassificationBadge.vue';
import ClassificationInheritanceSources from './ClassificationInheritanceSources.vue';
import ClassificationImpactPreview from './ClassificationImpactPreview.vue';
import { ApiError } from '../../services/auth';
import {
  createClassification,
  getClassifications,
  getDirectClassification,
  getEffectiveClassification,
  previewClassification,
  removeClassification,
  updateClassification,
  type AssignmentResponse,
  type ClassificationResponse,
  type EffectiveClassification,
  type ImpactResponse,
  type TargetReference,
} from '../../services/classifications';
import './classification.css';
const props = defineProps<{ target: TargetReference; entityName: string; entityLabel: string }>();
const emit = defineEmits<{ close: []; saved: [] }>();
const levels = ref<ClassificationResponse[]>([]);
const direct = shallowRef<AssignmentResponse | null>(null);
const effective = shallowRef<EffectiveClassification | null>(null);
const selected = ref<number | null>(null);
const loading = ref(true);
const saving = ref(false);
const error = ref('');
const conflict = ref(false);
const denied = ref(false);
const removing = ref(false);
const preview = shallowRef<ImpactResponse | null>(null);
const previewLoading = ref(false);
const previewError = ref('');
let controller: AbortController | undefined;
let previewController: AbortController | undefined;
let previewSequence = 0;
let loadSequence = 0;
let active = true;
async function load() {
  // Reloading is explicit after conflicts so a stale choice never silently replaces a newer decision.
  const current = ++loadSequence;
  controller?.abort();
  controller = new AbortController();
  loading.value = true;
  effective.value = null;
  direct.value = null;
  selected.value = null;
  preview.value = null;
  previewController?.abort();
  ++previewSequence;
  error.value = '';
  conflict.value = false;
  removing.value = false;
  try {
    const [definitions, assignment, resolved] = await Promise.all([
      getClassifications(controller.signal),
      getDirectClassification(props.target, controller.signal),
      getEffectiveClassification(props.target, controller.signal),
    ]);
    if (!active || current !== loadSequence) return;
    levels.value = definitions;
    direct.value = assignment;
    selected.value = assignment?.classification_id ?? null;
    effective.value = resolved;
    loading.value = false;
    void requestPreview();
  } catch (caught) {
    if (active && current === loadSequence)
      error.value =
        caught instanceof Error ? caught.message : 'Classification could not be loaded.';
  } finally {
    if (active && current === loadSequence) loading.value = false;
  }
}
async function requestPreview() {
  // New proposals cancel stale previews; only the server calculates impact and effective levels.
  previewController?.abort();
  const current = ++previewSequence;
  preview.value = null;
  previewError.value = '';
  previewLoading.value = removing.value || selected.value !== null;
  if (!removing.value && selected.value === null) return;
  previewController = new AbortController();
  try {
    const result = await previewClassification(
      {
        ...props.target,
        classification_id: removing.value ? null : selected.value,
        sample_limit: 10,
      },
      previewController.signal,
    );
    if (active && current === previewSequence) preview.value = result;
  } catch (caught) {
    if (active && current === previewSequence)
      previewError.value =
        caught instanceof Error ? caught.message : 'Impact preview could not be loaded.';
  } finally {
    if (active && current === previewSequence) previewLoading.value = false;
  }
}
function choose(id: number) {
  // Radio selection is the only draft state; it does not mutate the current classification.
  selected.value = id;
  removing.value = false;
  void requestPreview();
}
function toggleRemoval() {
  // Removal has its own impact; a preview of the selected replacement must never stand in for it.
  removing.value = !removing.value;
  void requestPreview();
}
async function persist(remove = false) {
  // Keep the current draft open on errors, and let If-Match protect reviewed assignments.
  if (saving.value || denied.value || conflict.value) return;
  saving.value = true;
  error.value = '';
  try {
    if (props.target.target_type !== 'TAG' && !(await contributions.check())) return;
    if (remove && direct.value) await removeClassification(direct.value);
    else if (selected.value !== null) {
      if (direct.value)
        await updateClassification(direct.value, { classification_id: selected.value });
      else await createClassification({ ...props.target, classification_id: selected.value });
    } else return;
    if (active) {
      draftGuard.markSaved();
      emit('saved');
    }
  } catch (caught) {
    if (!active) return;
    conflict.value = caught instanceof ApiError && [409, 412, 428].includes(caught.status);
    denied.value = caught instanceof ApiError && caught.status === 403;
    error.value = conflict.value
      ? 'The assignment changed. Reload the latest classification before saving again.'
      : caught instanceof Error
        ? caught.message
        : 'Classification could not be saved. Your selection is preserved.';
  } finally {
    if (active) saving.value = false;
  }
}
function reload() {
  // A recovery read must not silently replace the author's unsaved classification choice.
  void draftGuard.confirm(() => {
    void load();
  });
}
onMounted(load);
onBeforeUnmount(() => {
  active = false;
  controller?.abort();
  previewController?.abort();
});
// Only confirmed saves or explicit discards advance the clean baseline.
const draftGuard = useUnsavedChanges(
  () => ({ selected: selected.value, removing: removing.value }),
  { ready: () => !loading.value, busy: () => saving.value },
);
// Shared Tag definitions remain global; record assignments follow Catalog foundation in their accountable domain.
const contributions = useContributionAccess(
  () =>
    props.target.target_type === 'CRITICAL_DATA_ELEMENT'
      ? 'critical_data_element'
      : props.target.target_type === 'DATA_PRODUCT'
        ? 'data_product'
        : 'data_asset',
  () => ({ resourceId: props.target.target_id }),
  'manage_classification',
  () => props.target.target_type !== 'TAG',
);
</script>
<template>
  <MarketplaceDialog
    entity-type="classification"
    title="Manage classification"
    :description="`${entityName} · ${entityLabel}`"
    :busy="saving"
    @close="draftGuard.run(() => emit('close'))"
  >
    <p v-if="loading" role="status" class="tag-message">Loading classification…</p>
    <ContributionNotice :message="contributions.message.value" />
    <p v-if="error" class="tag-error" role="alert">
      {{ error }}
      <button v-if="!saving && !denied" type="button" class="classification-link" @click="reload">
        Reload classification
      </button>
    </p>
    <template v-if="!loading && effective">
      <section class="classification-effective">
        <Shield aria-hidden="true" />
        <div>
          <h3>Effective classification</h3>
          <ClassificationBadge
            :code="effective.effective_classification.code"
            :result="effective"
            prominent
          />
          <p>Highest applicable classification is used.</p>
        </div>
      </section>
      <fieldset class="classification-options" :disabled="saving || denied || conflict">
        <legend>Direct classification</legend>
        <p class="classification-caption">
          Current direct assignment: {{ direct?.classification.name || 'Not assigned' }}
        </p>
        <label
          v-for="level in levels"
          :key="level.id"
          :class="{ 'classification-options__selected': selected === level.id }"
        >
          <input
            type="radio"
            name="direct-classification"
            :value="level.id"
            :checked="selected === level.id"
            @change="choose(level.id)"
          />
          <span
            ><span class="classification-options__name"
              >{{ level.name }} <ClassificationBadge :code="level.code" /></span
            ><span class="classification-caption">{{ level.description }}</span></span
          >
        </label>
      </fieldset>
      <p class="tag-notice">
        Changing the direct classification will not override a higher inherited classification.
        These labels do not grant or revoke data access.
      </p>
      <details v-if="effective.is_inherited">
        <summary class="classification-link">View current inheritance</summary>
        <ClassificationInheritanceSources :result="effective" />
      </details>
      <ClassificationImpactPreview
        :preview="preview"
        :loading="previewLoading"
        :error="previewError"
        @retry="requestPreview"
      />
      <div v-if="removing" class="tag-notice" role="alert">
        <p>
          Remove only this direct assignment? Any remaining inherited classification will still
          apply.
        </p>
        <button
          class="tag-button"
          type="button"
          :disabled="saving || denied || conflict || previewLoading || !!previewError || !preview"
          @click="persist(true)"
        >
          Confirm removal
        </button>
      </div>
    </template>
    <template #footer>
      <button
        v-if="direct && !denied"
        class="classification-link classification-remove"
        type="button"
        :disabled="
          saving ||
          loading ||
          conflict ||
          (target.target_type !== 'TAG' && !contributions.allowed.value)
        "
        @click="toggleRemoval"
      >
        {{ removing ? 'Cancel removal' : 'Remove direct classification' }}
      </button>
      <button
        class="tag-button"
        type="button"
        :disabled="saving"
        @click="draftGuard.run(() => emit('close'))"
      >
        Cancel
      </button>
      <button
        v-if="!denied"
        class="tag-button tag-button--primary"
        type="button"
        :disabled="
          (target.target_type !== 'TAG' && !contributions.allowed.value) ||
          loading ||
          saving ||
          removing ||
          conflict ||
          selected === null ||
          selected === direct?.classification_id ||
          previewLoading ||
          !!previewError ||
          !preview
        "
        @click="persist()"
      >
        {{ saving ? 'Saving…' : 'Save classification' }}
      </button>
    </template>
  </MarketplaceDialog>
</template>
<style scoped>
.classification-options {
  display: grid;
  gap: var(--space-2);
  margin: 0;
  padding: 0;
  border: 0;
  min-width: 0;
}
.classification-options legend {
  margin-bottom: var(--space-3);
  font-weight: 600;
}
.classification-options label {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  cursor: pointer;
}
.classification-options label.classification-options__selected {
  border-color: var(--link-color);
  background: var(--bg-subtle);
}
.classification-options input {
  margin-top: var(--space-1);
  accent-color: var(--action-bg);
}
.classification-options__name {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-bottom: var(--space-1);
  font-weight: 600;
  font-size: var(--font-size-small);
}
.classification-remove {
  margin-right: auto;
}
</style>

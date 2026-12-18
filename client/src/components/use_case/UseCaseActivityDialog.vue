<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { X } from '@lucide/vue';
import {
  createUseCaseActivity,
  updateUseCaseActivity,
  type UseCaseActivityResponse,
} from '../../services/useCaseActivities';
import type { UseCaseDetailResponse } from '../../services/useCases';
import AppSelect, { type AppSelectOption } from '../shared/AppSelect.vue';
import UserSelect from '../shared/UserSelect.vue';
import { activityTypes, type ActivityType } from './activityTypes';
import { userName } from '../../utils/presentation';

const props = defineProps<{
  useCase: UseCaseDetailResponse;
  activities: readonly UseCaseActivityResponse[];
  activity?: UseCaseActivityResponse;
}>();
const emit = defineEmits<{ close: []; saved: [activity: UseCaseActivityResponse] }>();
const dialog = ref<HTMLDialogElement>();
const nameInput = ref<HTMLInputElement>();
// Initialize the shared form from the selected row, including its existing ownership mode.
const name = ref(props.activity?.name ?? '');
const description = ref(props.activity?.description ?? '');
const activityType = ref<ActivityType | null>(props.activity?.activity_type ?? null);
const owner = ref<number | null>(
  props.activity && !props.activity.inherits_owner ? props.activity.owner.id : null,
);
const title = props.activity ? 'Edit activity' : 'Add activity';
const saving = ref(false);
const error = ref('');
const duplicateName = computed(() => {
  const normalized = name.value.trim().toLowerCase();
  return props.activities.some(
    (item) => item.id !== props.activity?.id && item.name.trim().toLowerCase() === normalized,
  );
});
const canSave = computed(
  () => !!name.value.trim() && !!description.value.trim() && !duplicateName.value,
);
const typeOptions: AppSelectOption<ActivityType | null>[] = [
  { value: null, label: 'Not specified' },
  ...Object.entries(activityTypes).map(([value, option]) => ({
    value: value as ActivityType,
    ...option,
  })),
];
const ownerOptions: AppSelectOption<number | null>[] = [
  { value: null, label: 'Inherit from Use Case' },
];
if (props.activity && !props.activity.inherits_owner) {
  // Keep the saved Owner's label visible before the picker performs its first search.
  const savedOwner = props.activity.owner;
  ownerOptions.push({ value: savedOwner.id, label: userName(savedOwner) });
}

onMounted(() => {
  // Use the browser's modal focus containment and start with the Activity name.
  dialog.value?.showModal();
  nameInput.value?.focus();
});

function close() {
  // Keep the form open while the server decides whether the Activity was saved.
  if (!saving.value) emit('close');
}

async function save() {
  // Keep the entered details available if the server rejects the save.
  if (saving.value || !canSave.value) return;
  saving.value = true;
  error.value = '';
  try {
    const data = {
      name: name.value.trim(),
      description: description.value.trim(),
      activity_type: activityType.value,
      owner_override_id: owner.value,
    };
    const saved = props.activity
      ? await updateUseCaseActivity(props.useCase.id, props.activity.id, data)
      : await createUseCaseActivity(props.useCase.id, data);
    emit('saved', saved);
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'Unable to save the Activity.';
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <dialog
    ref="dialog"
    class="activity-dialog"
    aria-labelledby="activity-dialog-title"
    @cancel.prevent="close"
  >
    <header class="activity-dialog__header">
      <div>
        <h2 id="activity-dialog-title">{{ title }}</h2>
        <p>{{ useCase.name }}</p>
      </div>
      <button
        type="button"
        class="icon-button"
        :aria-label="`Close ${title}`"
        :disabled="saving"
        @click="close"
      >
        <X aria-hidden="true" />
      </button>
    </header>
    <form :aria-busy="saving" @submit.prevent="save">
      <div class="activity-dialog__body">
        <div class="activity-dialog__field">
          <label for="activity-name">Name <span aria-hidden="true">*</span></label>
          <input
            id="activity-name"
            ref="nameInput"
            v-model="name"
            maxlength="255"
            required
            :disabled="saving"
            :aria-invalid="duplicateName || undefined"
            :aria-describedby="duplicateName ? 'activity-name-error' : undefined"
          />
          <p
            v-if="duplicateName"
            id="activity-name-error"
            class="activity-dialog__error"
            role="alert"
          >
            An Activity with this name already exists in this Use Case.
          </p>
        </div>
        <div class="activity-dialog__field">
          <label for="activity-description">Description <span aria-hidden="true">*</span></label>
          <textarea
            id="activity-description"
            v-model="description"
            rows="3"
            required
            :disabled="saving"
          />
        </div>
        <div class="activity-dialog__selects">
          <AppSelect
            id="activity-type"
            v-model="activityType"
            label="Activity Type"
            :options="typeOptions"
            :helper-text="activityType ? activityTypes[activityType].description : ''"
            :disabled="saving"
          />
          <UserSelect
            id="activity-owner"
            v-model="owner"
            label="Owner"
            :options="ownerOptions"
            :helper-text="owner === null ? `Current owner: ${userName(useCase.owner)}` : ''"
            :disabled="saving"
          />
        </div>
        <p v-if="error" class="activity-dialog__error" role="alert">{{ error }}</p>
      </div>
      <footer class="activity-dialog__footer">
        <button type="button" class="button button-secondary" :disabled="saving" @click="close">
          Cancel
        </button>
        <button type="submit" class="button button-primary" :disabled="saving || !canSave">
          {{ saving ? 'Saving activity…' : activity ? 'Save changes' : 'Add activity' }}
        </button>
      </footer>
    </form>
  </dialog>
</template>

<style scoped>
.activity-dialog {
  width: calc(100% - var(--space-6));
  max-width: 46rem;
  max-height: calc(100dvh - var(--space-6));
  padding: 0;
  overflow-y: auto;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
}
.activity-dialog__header,
.activity-dialog__body,
.activity-dialog__footer {
  padding: var(--space-5);
}
.activity-dialog__header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-4);
  border-bottom: var(--border-width) solid var(--border-default);
}
.activity-dialog h2 {
  margin: 0 0 var(--space-2);
  font-size: var(--font-size-section-title);
}
.activity-dialog p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.activity-dialog__body,
.activity-dialog__selects,
.activity-dialog__field {
  display: grid;
  gap: var(--space-4);
}
.activity-dialog__selects {
  grid-template-columns: repeat(2, minmax(0, 1fr));
  /* Helper text must not stretch the adjacent field and shift its dropdown. */
  align-items: start;
}
.activity-dialog__field {
  gap: var(--space-2);
}
.activity-dialog__field label {
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
}
.activity-dialog__field input,
.activity-dialog__field textarea {
  min-width: 0;
  min-height: var(--form-control-height);
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-small);
}
.activity-dialog__field textarea {
  resize: vertical;
  line-height: var(--line-height-body);
}
.activity-dialog__footer {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-3);
  border-top: var(--border-width) solid var(--border-default);
}
.activity-dialog .activity-dialog__error {
  color: var(--status-danger);
}
@media (max-width: 540px) {
  .activity-dialog__selects {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import '../shared/editor-form.css';

// The proposed owner states why they accept responsibility before ownership is confirmed.
const props = defineProps<{
  productName: string;
  submitting: boolean;
  restricted?: boolean;
  error: string;
}>();
const emit = defineEmits<{
  cancel: [];
  confirm: [motivation: string];
}>();
const maxLength = 2000;
const dialog = ref<HTMLDialogElement | null>(null);
const field = ref<HTMLTextAreaElement | null>(null);
const motivation = ref('');

onMounted(async () => {
  // Open as a modal and move focus straight to the motivation the owner must write.
  dialog.value?.showModal();
  await nextTick();
  field.value?.focus();
});
onBeforeUnmount(() => dialog.value?.close());

function submit() {
  // Only a non-blank motivation can confirm ownership; the server validates it again.
  if (props.restricted) return;
  const text = motivation.value.trim();
  if (!text || props.submitting) return;
  emit('confirm', text);
}

function cancel(event?: Event) {
  // Escape and Cancel leave the request pending, except while the decision is being saved.
  event?.preventDefault();
  if (props.submitting) return;
  emit('cancel');
}
</script>

<template>
  <dialog
    ref="dialog"
    class="ownership-dialog"
    aria-labelledby="ownership-dialog-title"
    aria-describedby="ownership-dialog-description"
    :aria-busy="submitting"
    @cancel="cancel"
  >
    <form @submit.prevent="submit">
      <header>
        <h2 id="ownership-dialog-title">Acknowledge ownership?</h2>
        <p id="ownership-dialog-description">
          You are confirming that you are the Data Product Owner of {{ productName }}.
        </p>
      </header>
      <div class="glossary-form-field">
        <label for="ownership-dialog-motivation">Motivation <span>*</span></label>
        <textarea
          id="ownership-dialog-motivation"
          ref="field"
          v-model="motivation"
          class="glossary-form-control glossary-form-control--textarea"
          required
          :maxlength="maxLength"
          :disabled="submitting"
          rows="4"
          placeholder="Explain why you accept responsibility for this Data Product."
        />
      </div>
      <p v-if="error" role="alert" class="ownership-dialog__error">{{ error }}</p>
      <footer>
        <button
          class="button button-secondary"
          type="button"
          :disabled="submitting"
          @click="cancel()"
        >
          Cancel
        </button>
        <button
          class="button button-primary"
          type="submit"
          :disabled="submitting || restricted || !motivation.trim()"
        >
          {{ submitting ? 'Acknowledging...' : 'Acknowledge' }}
        </button>
      </footer>
    </form>
  </dialog>
</template>

<style scoped>
.ownership-dialog {
  width: min(calc(100% - var(--space-6)), 32rem);
  max-height: 90dvh;
  padding: 0;
  overflow-y: auto;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--shadow-xs);
}
.ownership-dialog form {
  display: grid;
  gap: var(--space-4);
  padding: var(--space-5);
}
.ownership-dialog h2 {
  margin: 0;
  font-size: var(--font-size-section-title);
}
.ownership-dialog header p {
  margin: var(--space-2) 0 0;
  overflow-wrap: anywhere;
}
.ownership-dialog textarea:focus-visible {
  /* A quieter focus treatment suits the single field in this small dialog. */
  border-color: var(--focus-ring);
  outline: none;
  box-shadow: 0 0 0 var(--focus-width) var(--focus-ring-soft);
}
.ownership-dialog__error {
  margin: 0;
  color: var(--status-danger);
}
.ownership-dialog footer {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-2);
}
</style>

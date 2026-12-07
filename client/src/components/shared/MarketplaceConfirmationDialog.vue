<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, useId, watch } from 'vue';
const props = defineProps<{
  open: boolean;
  title: string;
  message: string;
  confirmLabel: string;
  cancelLabel?: string;
  danger?: boolean;
  dialogClass?: string;
  confirmDisabled?: boolean;
  wide?: boolean;
}>();
const emit = defineEmits<{ decide: [accepted: boolean] }>();
const dialog = ref<HTMLDialogElement | null>(null);
const cancel = ref<HTMLButtonElement | null>(null);
const confirm = ref<HTMLButtonElement | null>(null);
const titleId = useId();
function cycleFocus(event: KeyboardEvent) {
  // Rich confirmations may include review links and pagination as well as their decision buttons.
  const controls = [
    ...(dialog.value?.querySelectorAll<HTMLElement>(
      'button:not(:disabled), a[href], input:not(:disabled), select:not(:disabled), [tabindex="0"]',
    ) ?? []),
  ];
  if (event.shiftKey && document.activeElement === controls[0]) {
    event.preventDefault();
    controls[controls.length - 1]?.focus();
  } else if (!event.shiftKey && document.activeElement === controls[controls.length - 1]) {
    event.preventDefault();
    controls[0]?.focus();
  }
}
function decide(accepted: boolean) {
  // Release native inertness before the owner restores keyboard focus or closes its editor.
  dialog.value?.close();
  emit('decide', accepted);
}
watch(
  () => [props.open, props.title],
  async () => {
    // Native modal focus trapping and an explicit safe default are shared by discard and destructive decisions.
    await nextTick();
    if (props.open) {
      if (!dialog.value?.open) dialog.value?.showModal();
      cancel.value?.focus();
    } else dialog.value?.close();
  },
  { immediate: true },
);
onBeforeUnmount(() => dialog.value?.close());
</script>
<template>
  <Teleport to="body">
    <dialog
      ref="dialog"
      class="marketplace-confirmation-dialog"
      :class="[dialogClass, { 'marketplace-confirmation-dialog--wide': wide }]"
      :aria-labelledby="titleId"
      :aria-describedby="`${titleId}-description`"
      @cancel.prevent="decide(false)"
      @keydown.tab="cycleFocus"
    >
      <h2 :id="titleId">{{ title }}</h2>
      <p :id="`${titleId}-description`">{{ message }}</p>
      <slot />
      <div class="marketplace-confirmation-dialog__actions">
        <button
          ref="cancel"
          class="button button-secondary"
          type="button"
          autofocus
          @click="decide(false)"
        >
          {{ cancelLabel ?? 'Cancel' }}
        </button>
        <!-- Workflow-specific checks can precede confirmation without changing other dialogs. -->
        <slot name="actions" />
        <button
          ref="confirm"
          class="button button-primary"
          :class="{ 'marketplace-confirmation-dialog__danger': danger }"
          :disabled="confirmDisabled"
          type="button"
          @click="decide(true)"
        >
          {{ confirmLabel }}
        </button>
      </div>
    </dialog>
  </Teleport>
</template>
<style scoped>
.marketplace-confirmation-dialog {
  width: min(calc(100vw - var(--space-8)), var(--tag-dialog-width));
  max-height: calc(100dvh - var(--space-8));
  padding: var(--space-6);
  overflow-y: auto;
  overflow-wrap: anywhere;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--shadow-xs);
}
.marketplace-confirmation-dialog__actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-3);
  margin-top: var(--space-5);
}
.marketplace-confirmation-dialog--wide {
  max-width: var(--editor-form-max-width);
  width: min(calc(100vw - var(--space-8)), var(--editor-form-max-width));
}
.marketplace-confirmation-dialog__danger {
  border-color: var(--action-danger-bg);
  background: var(--action-danger-bg);
  color: var(--action-text);
}
.marketplace-confirmation-dialog__danger:hover:not(:disabled) {
  background: var(--action-danger-bg-hover);
}
</style>

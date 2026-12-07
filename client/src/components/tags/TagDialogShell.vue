<script setup lang="ts">
import EntityIcon from '../shared/EntityIcon.vue';
import {
  entityVisualTokens,
  externalEntityType,
  type EntityIdentity,
} from '../shared/entityVisuals';
import { requestUnsavedAction } from '../../composables/useUnsavedChanges';
import { onMounted, onBeforeUnmount, ref, useId } from 'vue';
import { X } from '@lucide/vue';
import './tags.css';
const props = defineProps<{
  title: string;
  entityType?: EntityIdentity;
  description?: string;
  busy?: boolean;
  hideCloseButton?: boolean;
  wide?: boolean;
  widescreen?: boolean;
  bodyTestId?: string;
}>();
const emit = defineEmits<{ close: [] }>();
const titleId = useId();
const dialog = ref<HTMLDialogElement | null>(null);
const trigger = document.activeElement;
const previousOverflow = document.body.style.overflow;
function close() {
  // Saving must finish before Escape, backdrop or close can discard the current dialog session.
  if (!props.busy) void requestUnsavedAction(() => emit('close'), dialog.value ?? undefined);
}
function keepFocusInside(event: KeyboardEvent) {
  // Wrap the boundary explicitly so Tab never hands a reporting draft's focus to browser chrome.
  if (event.key !== 'Tab' || !dialog.value) return;
  const controls = [
    ...dialog.value.querySelectorAll<HTMLElement>(
      'button:not(:disabled), a[href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])',
    ),
  ].filter((control) => control.tabIndex >= 0 && control.getClientRects().length);
  const first = controls[0];
  const last = controls[controls.length - 1];
  if (!first || !last) return;
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}
onMounted(() => {
  // Native dialogs provide keyboard trapping and inert background content, including nested forms.
  dialog.value?.showModal();
  document.body.style.overflow = 'hidden';
  dialog.value?.querySelector<HTMLElement>('[autofocus], input:not([disabled])')?.focus();
});
onBeforeUnmount(() => {
  // Return keyboard users to the action that opened this dialog.
  dialog.value?.close();
  document.body.style.overflow = previousOverflow;
  if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus();
});
</script>
<template>
  <dialog
    ref="dialog"
    class="tag-dialog"
    :class="{ 'tag-dialog--wide': wide, 'tag-dialog--widescreen': widescreen }"
    :aria-labelledby="titleId"
    :aria-describedby="description ? `${titleId}-description` : undefined"
    :aria-busy="busy"
    @cancel.prevent="close"
    @keydown="keepFocusInside"
    @click="$event.target === dialog && close()"
  >
    <!-- Entity identity accents the heading while forms and dialog content stay neutral. -->
    <header
      class="tag-dialog__heading"
      :class="{ 'entity-color-surface': !!entityType }"
      :data-entity-theme="entityType ? externalEntityType(entityType) : undefined"
      data-entity-emphasis="overview"
      :style="
        entityType ? { '--entity-accent-color': entityVisualTokens(entityType).color } : undefined
      "
    >
      <slot name="heading" :title-id="titleId">
        <div>
          <h2 :id="titleId">
            <EntityIcon v-if="entityType" :entity-type="entityType" size="lg" variant="soft" />{{
              title
            }}
          </h2>
          <p v-if="description" :id="`${titleId}-description`">{{ description }}</p>
        </div>
      </slot>
      <button
        v-if="!hideCloseButton"
        type="button"
        class="tag-icon-button"
        :aria-label="`Close ${title}`"
        :disabled="busy"
        @click="close"
      >
        <X aria-hidden="true" />
      </button>
    </header>
    <div class="tag-dialog__body" :data-testid="bodyTestId"><slot /></div>
    <footer v-if="$slots.footer" class="tag-dialog__footer"><slot name="footer" /></footer>
  </dialog>
</template>

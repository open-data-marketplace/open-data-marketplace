<script setup lang="ts">
import { ref } from 'vue';
import { ArrowUp } from '@lucide/vue';
defineProps<{ label: string; placeholder: string; submitting: boolean }>();
const value = defineModel<string>({ required: true });
const emit = defineEmits<{ send: [] }>();
const input = ref<HTMLTextAreaElement | null>(null);
defineExpose({ focus: () => input.value?.focus() });
function submit(event?: KeyboardEvent) {
  // IME confirmation must never send a partially composed question.
  if (event?.isComposing) return;
  if (event) event.preventDefault();
  emit('send');
}
</script>
<template>
  <form class="agent-composer" :aria-label="label" @submit.prevent="submit()">
    <textarea
      ref="input"
      v-model="value"
      :aria-label="label"
      :placeholder="placeholder"
      rows="1"
      maxlength="4000"
      :disabled="submitting"
      @keydown.enter.exact="submit"
    />
    <button
      class="agent-send"
      type="submit"
      aria-label="Send question"
      :disabled="!value.trim() || submitting"
    >
      <ArrowUp aria-hidden="true" />
    </button>
  </form>
</template>
<style scoped>
.agent-composer {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-pill);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);
}
.agent-composer:focus-within {
  border-color: var(--focus-ring);
  box-shadow: 0 0 0 var(--focus-width) var(--focus-ring-soft);
}
.agent-composer textarea {
  width: 100%;
  min-width: 0;
  min-height: calc(var(--space-6) + var(--space-1));
  max-height: 120px;
  padding: var(--space-2) var(--space-3);
  border: 0;
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  line-height: var(--line-height-body);
  resize: vertical;
}
.agent-composer textarea:focus {
  outline: none;
}
.agent-composer textarea::placeholder {
  color: var(--fg-muted);
}
.agent-send {
  width: var(--space-7);
  height: var(--space-7);
  min-height: var(--space-7);
  flex: 0 0 auto;
  padding: var(--space-2);
  border-radius: 50%;
}
.agent-send svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.agent-send:hover:not(:disabled) {
  border-color: var(--focus-ring);
  background: var(--standard-action-hover-background);
  color: var(--standard-action-text);
}
.agent-send:disabled {
  cursor: not-allowed;
  border-color: var(--standard-action-border);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  opacity: 1;
}
</style>

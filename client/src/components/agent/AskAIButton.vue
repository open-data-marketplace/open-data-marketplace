<script setup lang="ts">
import { Sparkles } from '@lucide/vue';
import { ref } from 'vue';
defineProps<{ label: string; disabled?: boolean }>();
const button = ref<HTMLButtonElement | null>(null);
defineExpose({ focus: () => button.value?.focus() });
</script>
<template>
  <button ref="button" class="ask-ai-action" type="button" :aria-label="label" :disabled="disabled">
    <Sparkles aria-hidden="true" />Ask AI
  </button>
</template>
<style scoped>
.ask-ai-action {
  display: inline-flex;
  min-height: var(--form-control-height);
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-4);
  border: var(--border-width) solid var(--link-color);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--link-color);
  font-size: var(--font-size-small);
  font-weight: 600;
  white-space: nowrap;
}
/* Use the active brand palette in both appearance modes. */
.ask-ai-action.brand-accent {
  --link-color: light-dark(var(--brand-text), var(--brand-text-dark));
}
.ask-ai-action:hover:not(:disabled) {
  background: var(--bg-subtle);
}
.ask-ai-action:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.ask-ai-action svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
</style>

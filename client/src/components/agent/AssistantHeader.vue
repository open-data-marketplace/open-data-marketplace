<script setup lang="ts">
import { assistantDisplayName } from '../../services/branding';
import { Sparkles, X } from '@lucide/vue';
defineProps<{ id: string; purpose: string; closeLabel: string }>();
defineEmits<{ close: [] }>();
</script>
<template>
  <header class="assistant-header">
    <Sparkles class="assistant-header__icon" aria-hidden="true" />
    <div class="assistant-header__title">
      <h2 :id="id">{{ assistantDisplayName }}</h2>
      <p>{{ purpose }}</p>
    </div>
    <slot />
    <button
      class="agent-compact-close"
      type="button"
      :aria-label="closeLabel"
      @click="$emit('close')"
    >
      <X aria-hidden="true" />
    </button>
  </header>
</template>
<style scoped>
.assistant-header {
  display: flex;
  flex: 0 0 auto;
  align-items: flex-start;
  gap: var(--space-3);
  padding-bottom: var(--space-3);
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.assistant-header__icon {
  width: calc(var(--space-6) - var(--space-1) / 2);
  height: calc(var(--space-6) - var(--space-1) / 2);
  flex: 0 0 auto;
  color: var(--link-color);
}
.assistant-header__title {
  min-width: 0;
  flex: 1;
}
.assistant-header h2 {
  margin: 0;
  font-size: var(--font-size-section-heading);
}
.assistant-header p {
  margin: var(--space-1) 0 0;
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.agent-compact-close {
  display: inline-grid;
  width: var(--space-7);
  min-height: var(--space-7);
  flex: 0 0 auto;
  place-items: center;
  padding: var(--space-2);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-secondary);
}
.agent-compact-close:hover {
  background: var(--bg-subtle);
  color: var(--fg-primary);
}
.agent-compact-close svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
@media (max-height: 600px) {
  .assistant-header p {
    display: none;
  }
}
</style>

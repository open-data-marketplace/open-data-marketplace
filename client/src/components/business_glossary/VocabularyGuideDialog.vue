<script setup lang="ts">
import type { Component } from 'vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';

defineProps<{
  title: string;
  subtitle: string;
  icon: Component;
  tone?: 'info' | 'success' | 'relationships' | 'consistency' | 'glossary';
  wide?: boolean;
}>();
const emit = defineEmits<{ close: [] }>();
</script>

<template>
  <!-- Native modal rendering retains the workspace colors and shared focus/scroll behavior. -->
  <MarketplaceDialog
    class="vocabulary-guide-dialog"
    :class="[
      `vocabulary-guide-dialog--${tone ?? 'info'}`,
      { 'vocabulary-guide-dialog--wide': wide },
    ]"
    :title="title"
    :description="subtitle"
    aria-modal="true"
    wide
    @close="emit('close')"
  >
    <template #heading="{ titleId }">
      <div class="vocabulary-guide-heading">
        <span class="vocabulary-guide-heading__icon" aria-hidden="true">
          <component :is="icon" />
        </span>
        <div>
          <h2 :id="titleId">{{ title }}</h2>
          <p :id="`${titleId}-description`">{{ subtitle }}</p>
        </div>
      </div>
    </template>
    <slot />
    <template #footer>
      <button type="button" class="tag-button tag-button--primary" @click="emit('close')">
        Got it
      </button>
    </template>
  </MarketplaceDialog>
</template>

<style scoped>
.vocabulary-guide-dialog {
  --guide-color: var(--status-info);
  --guide-background: var(--status-info-bg);
  --action-bg: var(--link-color);
  --action-bg-hover: var(--link-hover);
  --action-text: var(--bg-surface);

  max-width: var(--tag-table-width);
  box-shadow: var(--shadow-xs);
}
.vocabulary-guide-dialog--wide {
  max-width: var(--tag-management-width);
}
.vocabulary-guide-dialog--success {
  --guide-color: var(--status-success);
  --guide-background: var(--status-success-bg);
}
.vocabulary-guide-dialog--relationships,
.vocabulary-guide-dialog--glossary {
  --guide-color: var(--entity-glossary-color);
  --guide-background: var(--entity-glossary-background);
}
.vocabulary-guide-dialog--consistency {
  --guide-color: var(--brand-orange);
  --guide-background: color-mix(in srgb, var(--brand-orange) 12%, var(--bg-surface));
}
.vocabulary-guide-heading {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-4);
}
.vocabulary-guide-heading__icon {
  display: grid;
  width: var(--feature-icon-size);
  height: var(--feature-icon-size);
  flex-shrink: 0;
  place-items: center;
  border-radius: var(--radius-md);
  background: var(--guide-background);
  color: var(--guide-color);
}
.vocabulary-guide-heading__icon :deep(svg) {
  width: var(--space-6);
  height: var(--space-6);
}
@media (max-width: 600px) {
  .vocabulary-guide-heading {
    align-items: flex-start;
    gap: var(--space-3);
  }
  .vocabulary-guide-heading__icon {
    width: var(--space-7);
    height: var(--space-7);
  }
}
</style>

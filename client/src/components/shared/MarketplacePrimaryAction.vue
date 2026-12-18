<script setup lang="ts">
import MarketplaceIcon from './MarketplaceIcon.vue';

// Create entry points stay neutral unless a flow explicitly needs a final primary action.
withDefaults(
  defineProps<{ label: string; disabled?: boolean; variant?: 'standard' | 'primary' }>(),
  { variant: 'standard' },
);
defineEmits<{ click: [] }>();
</script>

<template>
  <button
    class="create-button"
    :class="{ 'create-button--primary': variant === 'primary' }"
    :data-button-variant="variant"
    type="button"
    :disabled="disabled"
    @click="$emit('click')"
  >
    <MarketplaceIcon name="plus" />
    {{ label }}
  </button>
</template>

<style scoped>
.create-button {
  display: inline-flex;
  min-height: 46px;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-4);
  border: var(--border-width) solid var(--standard-action-border);
  border-radius: var(--radius-md);
  background: var(--standard-action-background);
  color: var(--standard-action-text);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
  white-space: nowrap;
  transition: background-color var(--motion);
}

.create-button:hover:not(:disabled) {
  border-color: var(--focus-ring);
  background: var(--standard-action-hover-background);
}
.create-button:active:not(:disabled) {
  background: var(--bg-hover);
}
/* Final confirmation actions keep their deliberate high-emphasis treatment. */
.create-button--primary {
  border-color: transparent;
  background: var(--brand-action);
  color: var(--neutral-000);
}
.create-button--primary:hover:not(:disabled) {
  background: var(--brand-action-hover);
}
.create-button--primary:active:not(:disabled) {
  background: var(--brand-action-active);
}
.create-button--primary:disabled {
  background: var(--bg-subtle);
  color: var(--fg-secondary);
}
.create-button--primary:focus-visible {
  outline: var(--focus-width) solid var(--brand-navigation-text);
  outline-offset: var(--focus-width);
}
.create-button:disabled {
  background: var(--bg-subtle);
  color: var(--fg-secondary);
}
.create-button:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.create-button :deep(.icon) {
  width: 20px;
  height: 20px;
}
</style>

<script setup lang="ts">
// Both contract viewers use the same accessible, keyboard-operable mode selection.
defineProps<{ modelValue: 'yaml' | 'changes' }>();
defineEmits<{ 'update:modelValue': [value: 'yaml' | 'changes'] }>();
</script>
<template>
  <div class="contract-modes" role="group" aria-label="Contract view">
    <button
      v-for="mode in ['yaml', 'changes'] as const"
      :key="mode"
      type="button"
      class="button button-secondary"
      :aria-pressed="modelValue === mode"
      @click="$emit('update:modelValue', mode)"
    >
      {{ mode === 'yaml' ? 'YAML' : 'Changes' }}
    </button>
  </div>
</template>
<style scoped>
.contract-modes {
  display: flex;
  gap: var(--space-1);
  padding: var(--space-2) var(--space-5);
  border-bottom: var(--border-width) solid var(--border-default);
}
.contract-modes .button {
  min-width: var(--space-10);
  min-height: var(--space-7);
  padding: var(--space-2) var(--space-4);
  font-size: var(--font-size-caption);
}
.contract-modes button[aria-pressed='true'] {
  background: var(--bg-subtle);
  color: var(--link-color);
  border-color: var(--border-strong);
}
</style>

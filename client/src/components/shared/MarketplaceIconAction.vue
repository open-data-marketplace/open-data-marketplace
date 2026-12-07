<script setup lang="ts">
import MarketplaceIcon from './MarketplaceIcon.vue';

withDefaults(
  defineProps<{
    name: string;
    label: string;
    title?: string;
    disabled?: boolean;
    danger?: boolean;
  }>(),
  { title: undefined, disabled: false, danger: false },
);

defineEmits<{ click: [] }>();
</script>

<template>
  <button
    class="row-icon-button"
    :class="{ 'row-icon-button--danger': danger }"
    type="button"
    :aria-label="label"
    :title="title ?? label"
    :disabled="disabled"
    @click="$emit('click')"
  >
    <MarketplaceIcon :name="name" />
  </button>
</template>

<style scoped>
.row-icon-button {
  box-sizing: border-box;
  display: inline-grid;
  width: 40px;
  height: 40px;
  min-width: 40px;
  min-height: 40px;
  flex: 0 0 40px;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--fg-secondary);
}
.row-icon-button:hover:not(:disabled) {
  background: var(--bg-subtle);
  color: var(--link-hover);
}
.row-icon-button--danger:hover:not(:disabled) {
  background: var(--status-danger-bg);
  color: var(--status-danger);
}
.row-icon-button :deep(.icon) {
  width: 19px;
  height: 19px;
}
</style>

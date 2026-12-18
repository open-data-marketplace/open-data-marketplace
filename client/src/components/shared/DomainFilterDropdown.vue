<script setup lang="ts">
import { computed, ref } from 'vue';
import FilterDropdown, { type FilterOption } from './FilterDropdown.vue';
import { entityVisual } from './entityVisuals';

// Catalogue filters share checkbox presentation without changing exact-ID or whole-branch meaning.
const props = withDefaults(
  defineProps<{
    id: string;
    modelValue: string[];
    options: FilterOption[];
    label?: string;
    labelHidden?: boolean;
    immediate?: boolean;
    compact?: boolean;
    disabled?: boolean;
    disabledReason?: string;
    selectionMode?: 'multiple' | 'independent';
  }>(),
  {
    label: 'Data Domain',
    labelHidden: false,
    immediate: true,
    compact: true,
    disabled: false,
    disabledReason: '',
    selectionMode: 'independent',
  },
);
const emit = defineEmits<{ 'update:modelValue': [values: string[]] }>();
const open = ref(false);
// Empty choices represent the catalogue's unrestricted Domain scope.
const displayLabel = computed(() => (props.modelValue.length ? 'Selected domains' : 'All domains'));
</script>
<template>
  <div
    class="domain-filter"
    :class="{ 'marketplace-filter-panel__field': !labelHidden, 'domain-filter--sidebar': compact }"
  >
    <label v-if="!labelHidden" :for="`${id}-trigger`">{{ label }}</label>
    <FilterDropdown
      :id="id"
      :label="label"
      :model-value="modelValue"
      :options="options"
      :icon="entityVisual('data_domain').component"
      :display-label="displayLabel"
      :open="open"
      mode="tree"
      :selection-mode="selectionMode"
      :immediate="immediate"
      :compact="compact"
      :disabled="disabled"
      :disabled-reason="disabledReason"
      search-placeholder="Search domains..."
      clear-label="All domains"
      @update:model-value="emit('update:modelValue', $event)"
      @update:open="open = $event"
    />
  </div>
</template>
<style scoped>
/* The label stays readable in custom catalogue rails as well as the shared filter panel. */
.domain-filter {
  display: grid;
  min-width: 0;
  gap: var(--space-2);
}
.domain-filter > label {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.domain-filter :deep(.marketplace-filter-control) {
  width: 100%;
  color: var(--fg-primary);
  font-size: var(--font-size-control);
  font-weight: normal;
}
/* Custom sidebars retain the same field height as MarketplaceFilterPanel. */
.domain-filter--sidebar :deep(.marketplace-filter-control) {
  min-height: var(--form-control-height);
}
</style>

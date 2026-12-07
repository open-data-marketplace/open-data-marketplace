<script setup lang="ts" generic="Value extends string | number | null">
import { computed, onMounted, ref } from 'vue';
import type { AppSelectOption } from './AppSelect.vue';
import FilterTree from './FilterTree.vue';
import MarketplaceSearchField from './MarketplaceSearchField.vue';

const props = defineProps<{
  id: string;
  label: string;
  modelValue: Value;
  options: AppSelectOption<Value>[];
  searchPlaceholder: string;
}>();
const emit = defineEmits<{
  select: [option: AppSelectOption<Value>];
  close: [];
}>();
const query = ref('');
// Typed keys retain exact numeric, string and null choices without changing Domain scope.
const treeOptions = computed(() =>
  props.options.map((option) => ({
    value: JSON.stringify(option.value),
    label: option.label,
    parentValue: option.parentValue == null ? null : JSON.stringify(option.parentValue),
    disabled: option.disabled,
  })),
);
function select(values: string[]) {
  const option = props.options.find((item) => JSON.stringify(item.value) === values[0]);
  if (option) emit('select', option);
}
onMounted(() => document.getElementById(`${props.id}-search`)?.focus());
</script>

<template>
  <div class="app-select-tree" @keydown.stop @keydown.esc.prevent="emit('close')">
    <MarketplaceSearchField
      :id="`${id}-search`"
      v-model="query"
      :label="searchPlaceholder"
      :placeholder="searchPlaceholder"
      compact
    />
    <FilterTree
      :id="`${id}-tree`"
      :label="label"
      :options="treeOptions"
      :model-value="[JSON.stringify(modelValue)]"
      :query="query"
      selection-mode="single"
      @update:model-value="select"
    />
  </div>
</template>

<style scoped>
.app-select-tree {
  display: flex;
  min-height: 0;
  flex-direction: column;
  gap: var(--space-1);
}
</style>

<script setup lang="ts">
import { computed } from 'vue';
import AppSelect from './AppSelect.vue';
import type { AppSelectOption } from './AppSelect.vue';

const props = defineProps<{
  label: string;
  modelValue: string;
  options: AppSelectOption<string>[];
  mode?: 'flat' | 'tree';
  menuWidth?: 'trigger' | 'content';
  wrapLabels?: boolean;
  disabled?: boolean;
}>();

const emit = defineEmits<{ 'update:modelValue': [value: string] }>();
const selectId = computed(() => props.label.toLocaleLowerCase().replace(/[^a-z0-9]+/g, '-'));

function updateValue(value: string | number | null) {
  emit('update:modelValue', value === null ? '' : String(value));
}
</script>

<template>
  <div class="owner-filter">
    <AppSelect
      :id="selectId"
      :label="label"
      :model-value="modelValue"
      :options="options"
      :disabled="disabled"
      :mode="mode"
      :menu-width="menuWidth"
      :wrap-labels="wrapLabels"
      :search-placeholder="mode === 'tree' ? 'Search domains...' : undefined"
      size="compact"
      label-hidden
      @update:model-value="updateValue"
    />
  </div>
</template>

<style scoped>
.owner-filter {
  display: inline-flex;
  min-width: 10rem;
}
.owner-filter :deep(.app-select) {
  width: 100%;
  min-width: 10rem;
}
</style>

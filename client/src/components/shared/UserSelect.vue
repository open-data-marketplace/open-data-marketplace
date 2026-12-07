<script setup lang="ts" generic="Value extends number | null">
import { searchUserOwnerOptions } from '../../services/auth';
import AppSelect, { type AppSelectOption } from './AppSelect.vue';

defineOptions({ inheritAttrs: false });
const props = defineProps<{
  id: string;
  label: string;
  modelValue: Value;
  options: AppSelectOption<Value>[];
}>();
const emit = defineEmits<{ 'update:modelValue': [value: Value] }>();

async function searchOwners(
  query: string,
  signal?: AbortSignal,
): Promise<AppSelectOption<Value>[]> {
  // Search enabled people on demand, retaining the form's explicit inheritance/None choice.
  const result = await searchUserOwnerOptions(query, signal);
  return [
    ...props.options.filter((option) => option.value === null),
    ...result.items.map((person) => ({
      // Preserve required forms' non-null model type as well as optional owner fields.
      // eslint-disable-next-line @typescript-eslint/no-unnecessary-type-assertion
      value: person.id as Value,
      label: person.display_name || person.email,
      description: person.email,
      avatarName: person.display_name || person.email,
    })),
  ];
}
</script>

<template>
  <AppSelect
    v-bind="$attrs"
    :id="id"
    :label="label"
    :model-value="modelValue"
    :options="options"
    :remote-search="searchOwners"
    searchable
    @update:model-value="emit('update:modelValue', $event)"
  />
</template>

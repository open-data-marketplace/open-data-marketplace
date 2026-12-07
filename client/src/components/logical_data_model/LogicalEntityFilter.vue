<script setup lang="ts">
import { computed, ref } from 'vue';
import AppSelect from '../shared/AppSelect.vue';
import type { AppSelectOption } from '../shared/AppSelect.vue';
import type { LogicalEntityBrowseReference } from '../../services/generated/logical_entity_browse_reference';
import { listLogicalEntities } from '../../services/logicalDataModels';

const props = withDefaults(
  defineProps<{
    modelId: number;
    modelValue: string;
    selected: LogicalEntityBrowseReference | null;
    allowAll?: boolean;
  }>(),
  { allowAll: true },
);
const emit = defineEmits<{ 'update:modelValue': [value: string] }>();
const offset = ref(0);
const total = ref(0);
const pageSize = 25;
let query = '';
let generation = 0;
const allEntities: AppSelectOption<string> = { value: '', label: 'Entity: All entities' };
const selectedOptions = computed<AppSelectOption<string>[]>(() => [
  ...(props.allowAll ? [allEntities] : []),
  ...(props.modelValue
    ? [
        {
          value: props.modelValue,
          label: props.selected
            ? `Entity: ${props.selected.name}${props.selected.code ? ` (${props.selected.code})` : ''}`
            : `Entity: ${props.modelValue}`,
        },
      ]
    : []),
]);
async function searchEntities(value: string, signal?: AbortSignal) {
  // Search and page over the whole model, never just Entities appearing in Attribute rows.
  const request = ++generation;
  if (value !== query) offset.value = 0;
  query = value;
  const result = await listLogicalEntities(
    props.modelId,
    {
      search: value || undefined,
      offset: offset.value,
      limit: pageSize,
    },
    signal,
  );
  if (signal?.aborted || request !== generation) return [];
  total.value = result.total;
  return result.items.map((entity) => ({
    value: String(entity.id),
    label: `Entity: ${entity.name} (${entity.code || `#${entity.id}`})`,
    description: entity.code || `Entity #${entity.id}`,
  }));
}
</script>

<template>
  <AppSelect
    id="logical-attribute-entity"
    label="Entity"
    :model-value="modelValue"
    :options="selectedOptions"
    :pinned-options="allowAll ? [allEntities] : []"
    :remote-search="searchEntities"
    searchable
    size="compact"
    label-hidden
    search-placeholder="Search entities"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <template #footer="{ refresh, pending }">
      <nav
        v-if="total > pageSize"
        class="logical-entity-filter__pages"
        aria-label="Entity option pages"
      >
        <button
          type="button"
          class="secondary-button"
          :disabled="pending || offset === 0"
          @click="
            offset -= pageSize;
            refresh();
          "
        >
          Previous entities
        </button>
        <span>{{ offset + 1 }}–{{ Math.min(offset + pageSize, total) }} of {{ total }}</span>
        <button
          type="button"
          class="secondary-button"
          :disabled="pending || offset + pageSize >= total"
          @click="
            offset += pageSize;
            refresh();
          "
        >
          Next entities
        </button>
      </nav>
    </template>
  </AppSelect>
</template>

<style scoped>
.logical-entity-filter__pages {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--font-size-caption);
}
.logical-entity-filter__pages button {
  min-height: var(--space-6);
  padding: var(--space-1);
  font-size: var(--font-size-caption);
}
</style>

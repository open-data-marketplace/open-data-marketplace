<script setup lang="ts">
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';

defineProps<{
  modelValue: string;
  label: string;
  placeholder: string;
  hasFilters: boolean;
  extraFilter?: boolean;
}>();
const emit = defineEmits<{ 'update:modelValue': [value: string]; clear: [] }>();
</script>

<template>
  <section
    class="metadata-toolbar"
    :class="{ 'metadata-toolbar--extra-filter': extraFilter }"
    :aria-label="`Search and filter ${label.toLowerCase()}`"
  >
    <MarketplaceSearchField
      :id="`${label.toLowerCase().replace(/ /g, '-')}-search`"
      :model-value="modelValue"
      :label="`Search ${label.toLowerCase()}`"
      :placeholder="placeholder"
      compact
      @update:model-value="emit('update:modelValue', $event)"
    />
    <div class="metadata-toolbar__filters">
      <slot />
      <button class="metadata-clear" type="button" :disabled="!hasFilters" @click="emit('clear')">
        Clear all
      </button>
    </div>
  </section>
</template>

<style scoped>
.metadata-toolbar {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: 0 var(--space-5) var(--space-4);
}
.metadata-toolbar > :deep(.domain-search) {
  flex: 1 1 auto;
  min-width: 12rem;
  width: auto;
}
.metadata-toolbar__filters {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: var(--space-2);
}
.metadata-toolbar__filters > :deep(.owner-filter) {
  min-width: 10rem;
}
.metadata-clear {
  min-height: 40px;
  padding-inline: var(--space-2);
  border: 0;
  background: transparent;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-weight: 500;
  white-space: nowrap;
}
.metadata-clear:hover:not(:disabled) {
  color: var(--link-color);
  text-decoration: underline;
}
.metadata-clear:disabled {
  opacity: var(--disabled-opacity);
  cursor: not-allowed;
}
@media (max-width: 1100px) {
  .metadata-toolbar--extra-filter {
    flex-wrap: wrap;
  }
  .metadata-toolbar--extra-filter > :deep(.domain-search) {
    flex-basis: 100%;
  }
}
@media (max-width: 900px) {
  .metadata-toolbar {
    flex-wrap: wrap;
  }
  .metadata-toolbar > :deep(.domain-search) {
    flex-basis: 100%;
  }
  .metadata-toolbar__filters {
    flex-wrap: wrap;
  }
}
@media (max-width: 700px) {
  .metadata-toolbar {
    padding-inline: var(--space-4);
  }
  .metadata-toolbar__filters {
    width: 100%;
  }
  .metadata-toolbar__filters > :deep(.owner-filter) {
    flex: 1 1 9rem;
  }
  .metadata-clear {
    margin-left: auto;
  }
}
</style>

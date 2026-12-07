<script setup lang="ts">
import { computed, ref } from 'vue';
import type { Component } from 'vue';
import { X } from '@lucide/vue';
import FilterDropdown from './FilterDropdown.vue';
import type { FilterOption } from './FilterDropdown.vue';
import MarketplaceSearchField from './MarketplaceSearchField.vue';

export interface MarketplaceFilter {
  key: string;
  label: string;
  icon: string | Component;
  values: string[];
  options: FilterOption[];
  searchPlaceholder?: string;
  clearLabel?: string;
  disabled?: boolean;
  disabledReason?: string;
  mode?: 'flat' | 'tree';
}

const props = withDefaults(
  defineProps<{
    id: string;
    label: string;
    searchLabel: string;
    placeholder: string;
    modelValue: string;
    filters: MarketplaceFilter[];
    additionalFilters?: MarketplaceFilter[];
    disabled?: boolean;
  }>(),
  { additionalFilters: () => [], disabled: false },
);
const emit = defineEmits<{
  'update:modelValue': [value: string];
  'update:filter': [key: string, values: string[]];
  clear: [];
}>();
const openFilter = ref<string | null>(null);
const hasFilters = computed(() =>
  Boolean(
    props.modelValue ||
    [...props.filters, ...props.additionalFilters].some((filter) => filter.values.length),
  ),
);

function setOpenFilter(key: string, open: boolean) {
  openFilter.value = open ? key : openFilter.value === key ? null : openFilter.value;
}

function clear() {
  openFilter.value = null;
  emit('clear');
}
</script>

<template>
  <div class="marketplace-filter-bar" role="group" :aria-label="label">
    <MarketplaceSearchField
      :id="`${id}-search`"
      :model-value="modelValue"
      :label="searchLabel"
      :placeholder="placeholder"
      compact
      :disabled="disabled"
      @update:model-value="emit('update:modelValue', $event)"
    >
      <button
        v-if="modelValue"
        class="icon-button marketplace-filter-bar__clear-search"
        type="button"
        aria-label="Clear search"
        :disabled="disabled"
        @click="emit('update:modelValue', '')"
      >
        <X class="icon" aria-hidden="true" />
      </button>
    </MarketplaceSearchField>
    <FilterDropdown
      v-for="filter in filters"
      :id="`${id}-${filter.key}`"
      :key="filter.key"
      :model-value="filter.values"
      :label="filter.label"
      :display-label="
        filter.mode === 'tree'
          ? filter.values.length
            ? 'Selected domains'
            : 'All domains'
          : undefined
      "
      :icon="filter.icon"
      :options="filter.options"
      :mode="filter.mode"
      :open="openFilter === filter.key"
      :disabled="disabled || filter.disabled"
      :disabled-reason="filter.disabledReason"
      :search-placeholder="filter.searchPlaceholder"
      :clear-label="filter.mode === 'tree' ? 'All domains' : filter.clearLabel"
      @update:model-value="emit('update:filter', filter.key, $event)"
      @update:open="setOpenFilter(filter.key, $event)"
    />
    <details v-if="additionalFilters.length" class="marketplace-filter-bar__additional">
      <summary><slot name="additional-trigger">More filters</slot></summary>
      <FilterDropdown
        v-for="filter in additionalFilters"
        :id="`${id}-${filter.key}`"
        :key="filter.key"
        :model-value="filter.values"
        :label="filter.label"
        :display-label="
          filter.mode === 'tree'
            ? filter.values.length
              ? 'Selected domains'
              : 'All domains'
            : undefined
        "
        :icon="filter.icon"
        :options="filter.options"
        :mode="filter.mode"
        :open="openFilter === filter.key"
        :disabled="disabled || filter.disabled"
        :disabled-reason="filter.disabledReason"
        :search-placeholder="filter.searchPlaceholder"
        :clear-label="filter.mode === 'tree' ? 'All domains' : filter.clearLabel"
        @update:model-value="emit('update:filter', filter.key, $event)"
        @update:open="setOpenFilter(filter.key, $event)"
      />
    </details>
    <button
      class="text-link marketplace-filter-bar__clear-all"
      type="button"
      :disabled="disabled || !hasFilters"
      @click="clear"
    >
      Clear all
    </button>
  </div>
</template>

<style scoped>
.marketplace-filter-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
}
.marketplace-filter-bar :deep(.domain-search) {
  /* Keep catalogue search beside the filters while it can still be used comfortably. */
  flex: 1 1 12rem;
  width: auto;
  min-width: 12rem;
  border-color: transparent;
  background: transparent;
}
.marketplace-filter-bar :deep(.domain-search:focus-within) {
  border-color: var(--focus-ring);
  outline: none;
  box-shadow: none;
}
.marketplace-filter-bar__clear-search {
  width: var(--space-6);
  height: var(--space-6);
}
.marketplace-filter-bar__clear-all {
  margin-left: auto;
  min-height: var(--form-select-height);
  padding-inline: var(--space-2);
  white-space: nowrap;
}
.marketplace-filter-bar__additional {
  position: relative;
}
.marketplace-filter-bar__additional summary {
  display: flex;
  min-height: var(--form-select-height);
  align-items: center;
  padding-inline: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  cursor: pointer;
  list-style-position: inside;
  white-space: nowrap;
}
.marketplace-filter-bar__additional summary:hover {
  color: var(--fg-primary);
}
.marketplace-filter-bar__clear-all:disabled {
  color: var(--fg-secondary);
  opacity: var(--disabled-opacity);
  cursor: not-allowed;
  text-decoration: none;
}

@media (max-width: 720px) {
  .marketplace-filter-bar :deep(.domain-search) {
    flex-basis: 100%;
  }
}
</style>

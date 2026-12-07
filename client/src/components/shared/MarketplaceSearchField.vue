<script setup lang="ts">
import MarketplaceIcon from './MarketplaceIcon.vue';

withDefaults(
  defineProps<{
    id: string;
    label: string;
    placeholder: string;
    modelValue: string;
    disabled?: boolean;
    // Match the receiving directory or catalogue endpoint’s maximum search length.
    maxLength?: number;
    compact?: boolean;
  }>(),
  { disabled: false, compact: false },
);

defineEmits<{ 'update:modelValue': [value: string] }>();
</script>

<template>
  <form
    class="domain-search"
    :class="{ 'domain-search--compact': compact }"
    role="search"
    @submit.prevent
  >
    <MarketplaceIcon name="search" />
    <label class="sr-only" :for="id">{{ label }}</label>
    <input
      :id="id"
      type="search"
      :value="modelValue"
      :placeholder="placeholder"
      :disabled="disabled"
      :maxlength="maxLength"
      @input="$emit('update:modelValue', ($event.target as HTMLInputElement).value)"
    />
    <slot />
  </form>
</template>

<style scoped>
.domain-search {
  display: flex;
  width: min(100%, 65rem);
  min-height: 56px;
  align-items: center;
  gap: var(--space-4);
  padding-inline: var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: 10px;
  background: var(--bg-surface);
  color: var(--fg-secondary);
}

.domain-search:focus-within {
  border-color: var(--focus-ring);
  outline: var(--border-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.domain-search input {
  width: 100%;
  min-width: 0;
  min-height: var(--form-control-height);
  padding: var(--space-3) 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-control);
}
.domain-search input::placeholder {
  /* Search hints must remain readable on the field surface in both themes. */
  color: var(--fg-secondary);
  opacity: 1;
}
.domain-search--compact {
  width: 100%;
  min-height: 42px;
  gap: var(--space-2);
  padding-inline: var(--space-3);
  border-radius: var(--radius-md);
}
.domain-search--compact input {
  min-height: 40px;
  padding-block: var(--space-2);
  font-size: var(--font-size-small);
}
.domain-search--compact :deep(.icon) {
  width: 18px;
  height: 18px;
}
</style>

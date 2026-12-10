<script setup lang="ts">
import { useId } from 'vue';
import type { ApplicationApiPermission } from '../../services/generated/application_api_permission';

defineProps<{ permission: ApplicationApiPermission; selected: boolean; disabled: boolean }>();
const emit = defineEmits<{ toggle: [code: string, selected: boolean] }>();
const descriptionId = useId();
// Checkbox labels stay concise; full explanations are available to assistive technology and API details.
</script>

<template>
  <label
    class="capability-option"
    :class="{ 'capability-option--unavailable': !permission.available }"
    :title="permission.description"
  >
    <input
      type="checkbox"
      name="api_permissions"
      :value="permission.code"
      :checked="selected"
      :disabled="disabled || !permission.available"
      :aria-describedby="descriptionId"
      @change="emit('toggle', permission.code, ($event.target as HTMLInputElement).checked)"
    />
    <span>{{ permission.label }}<small v-if="!permission.available">Not available yet</small></span>
  </label>
  <span :id="descriptionId" class="sr-only">{{ permission.description }}</span>
</template>

<style scoped>
.capability-option {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  min-block-size: calc(var(--space-5) + var(--space-1));
  padding-block: var(--space-1);
  font-size: var(--font-size-caption);
  font-weight: normal;
  line-height: var(--line-height-heading);
  cursor: pointer;
}
.capability-option input {
  inline-size: var(--icon-size-small);
  block-size: var(--icon-size-small);
  flex: none;
  margin: 0;
  margin-block-start: var(--border-width);
  accent-color: var(--action-bg);
}
.capability-option span {
  min-inline-size: 0;
  overflow-wrap: anywhere;
}
.capability-option small {
  display: block;
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
}
.capability-option--unavailable {
  color: var(--fg-muted);
  cursor: not-allowed;
}
.capability-option input:disabled {
  cursor: not-allowed;
}
.capability-option input:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
</style>

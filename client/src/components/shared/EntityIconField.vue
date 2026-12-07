<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import EntityIconBadge from './EntityIconBadge.vue';
import IconPicker from './IconPicker.vue';
import MarketplaceIcon from './MarketplaceIcon.vue';
import type { EntityIconOption } from './entityIcons';

const props = defineProps<{
  icons: readonly EntityIconOption[];
  label: string;
  title: string;
  helperText: string;
  defaultIcon: string;
  disabled?: boolean;
  changeIcon?: string;
  labelledBy?: string;
}>();
const lastTrigger = ref<HTMLButtonElement | null>(null);
const iconKey = defineModel<string>({ required: true });
const pickerOpen = ref(false);
const pendingIcon = ref(props.defaultIcon);
const previewIcon = computed(
  () =>
    props.icons.find((option) => option.key === iconKey.value) ??
    props.icons.find((option) => option.key === props.defaultIcon) ??
    props.icons[0],
);

function openPicker(event: MouseEvent) {
  lastTrigger.value = event.currentTarget as HTMLButtonElement;
  pendingIcon.value = iconKey.value;
  pickerOpen.value = true;
}

function confirmSelection() {
  if (props.icons.some((option) => option.key === pendingIcon.value))
    iconKey.value = pendingIcon.value;
  pickerOpen.value = false;
}

watch(pickerOpen, async (open) => {
  if (!open) {
    await nextTick();
    if (!props.disabled) lastTrigger.value?.focus();
  }
});
</script>

<template>
  <div class="entity-icon-field">
    <button
      class="entity-icon-field__preview-button"
      type="button"
      :disabled="disabled"
      :aria-label="`Change ${label}`"
      :aria-labelledby="labelledBy"
      aria-describedby="entity-icon-helper"
      @click="openPicker"
    >
      <EntityIconBadge v-if="previewIcon" :icon="previewIcon.icon" size="preview" />
    </button>
    <div class="entity-icon-field__copy">
      <button class="secondary-button" type="button" :disabled="disabled" @click="openPicker">
        <MarketplaceIcon v-if="changeIcon" :name="changeIcon" />
        Change icon
      </button>
      <p id="entity-icon-helper">{{ helperText }}</p>
    </div>
    <IconPicker
      v-model:open="pickerOpen"
      v-model:selected="pendingIcon"
      :icons="icons"
      :title="title"
      search-placeholder="Search icons..."
      @confirm="confirmSelection"
    />
  </div>
</template>

<style scoped>
.entity-icon-field {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-4);
}
.entity-icon-field__preview-button {
  display: inline-grid;
  flex: 0 0 auto;
  padding: 0;
  border: 0;
  border-radius: 12px;
  background: transparent;
  cursor: pointer;
}
.entity-icon-field__preview-button:focus-visible {
  outline: var(--focus-width) solid var(--link-color);
  outline-offset: var(--focus-offset);
}
.entity-icon-field__preview-button:disabled {
  cursor: not-allowed;
  opacity: var(--disabled-opacity);
}
.entity-icon-field__copy {
  display: grid;
  justify-items: start;
  gap: var(--space-2);
}
.entity-icon-field__copy .secondary-button {
  display: inline-flex;
  min-height: var(--form-control-height);
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding-inline: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
  transition:
    background var(--motion),
    border-color var(--motion);
}
.entity-icon-field__copy .secondary-button:hover:not(:disabled) {
  border-color: var(--focus-ring);
  background: var(--bg-subtle);
}
.entity-icon-field__copy .secondary-button:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.entity-icon-field__copy p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
</style>

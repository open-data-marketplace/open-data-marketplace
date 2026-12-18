<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import type { Component } from 'vue';
import MarketplaceIcon from './MarketplaceIcon.vue';
import MarketplaceSearchField from './MarketplaceSearchField.vue';

import FilterTree from './FilterTree.vue';

export interface FilterOption {
  value: string;
  label: string;
  count?: number;
  tone?: 'success';
  statusTone?: 'green' | 'amber' | 'red' | 'unknown';
  parentValue?: string | null;
  disabled?: boolean;
}

const props = withDefaults(
  defineProps<{
    id: string;
    label: string;
    displayLabel?: string;
    // Some catalog filters name their unfiltered scope explicitly.
    clearLabel?: string;
    icon: string | Component;
    modelValue: string[];
    options: FilterOption[];
    open: boolean;
    searchPlaceholder?: string;
    immediate?: boolean;
    disabled?: boolean;
    disabledReason?: string;
    mode?: 'flat' | 'tree';
    selectionMode?: 'multiple' | 'independent';
    compact?: boolean;
  }>(),
  {
    disabled: false,
    disabledReason: '',
    searchPlaceholder: '',
    displayLabel: '',
    clearLabel: 'Clear',
    immediate: false,
    mode: 'flat',
    selectionMode: 'multiple',
    compact: false,
  },
);
const emit = defineEmits<{
  'update:modelValue': [value: string[]];
  'update:open': [value: boolean];
}>();
const root = ref<HTMLElement | null>(null);
const trigger = ref<HTMLButtonElement | null>(null);
const panel = ref<HTMLElement | null>(null);
const query = ref('');
const draft = ref<string[]>([]);
const visibleOptions = computed(() =>
  props.options.filter((option) =>
    option.label.toLocaleLowerCase().includes(query.value.trim().toLocaleLowerCase()),
  ),
);
let observer: ResizeObserver | undefined;

function positionPanel() {
  // Keep catalogue choices beside their filter and inside the available viewport.
  if (!trigger.value || !panel.value) return;
  const rect = trigger.value.getBoundingClientRect();
  const padding = 12;
  const gap = 8;
  const treeMode = props.mode === 'tree';
  const width = Math.min(treeMode && !props.compact ? 440 : 300, window.innerWidth - 2 * padding);
  const maxHeight = treeMode && !props.compact ? 672 : 360;
  const spaceBelow = window.innerHeight - rect.bottom - gap - padding;
  const spaceAbove = rect.top - gap - padding;
  // Reserve room for an expanded Domain branch rather than measuring an already clipped tree.
  const preferredHeight = treeMode ? maxHeight : Math.min(panel.value.scrollHeight, maxHeight);
  const openUp = spaceBelow < preferredHeight && spaceAbove > spaceBelow;
  panel.value.style.width = `${width}px`;
  panel.value.style.maxHeight = `${Math.max(0, Math.min(maxHeight, openUp ? spaceAbove : spaceBelow))}px`;
  panel.value.style.left = `${Math.max(padding, Math.min(rect.left, window.innerWidth - width - padding))}px`;
  panel.value.style.top = `${openUp ? rect.top - panel.value.getBoundingClientRect().height - gap : rect.bottom + gap}px`;
}

function close(restoreFocus = false) {
  emit('update:open', false);
  if (restoreFocus) trigger.value?.focus();
}

function apply() {
  emit('update:modelValue', [...draft.value]);
  close(true);
}

function updateSelection() {
  // Immediate catalogue filters refresh results as choices change; staged filters retain a draft.
  if (props.immediate) emit('update:modelValue', [...draft.value]);
}

function clearSelection() {
  // Clearing choices follows the catalogue's existing immediate or explicit Apply boundary.
  draft.value = [];
  updateSelection();
}

function isInside(target: EventTarget | null) {
  return target instanceof Node && (root.value?.contains(target) || panel.value?.contains(target));
}

function outside(event: Event) {
  if (props.open && !isInside(event.target)) close();
}

function escape(event: KeyboardEvent) {
  if (props.open && event.key === 'Escape') {
    event.preventDefault();
    close(true);
  }
}

watch(
  () => props.open,
  async (open) => {
    observer?.disconnect();
    if (!open) return;
    draft.value = [...props.modelValue];
    query.value = '';
    await nextTick();
    positionPanel();
    // Move keyboard input into the positioned picker without shifting the catalogue underneath it.
    panel.value?.querySelector<HTMLInputElement>('input')?.focus({ preventScroll: true });
    if (typeof ResizeObserver !== 'undefined' && panel.value && trigger.value) {
      observer = new ResizeObserver(positionPanel);
      observer.observe(panel.value);
      observer.observe(trigger.value);
    }
  },
);

onMounted(() => {
  document.addEventListener('pointerdown', outside);
  document.addEventListener('focusin', outside);
  document.addEventListener('keydown', escape);
  window.addEventListener('resize', positionPanel);
  window.addEventListener('scroll', positionPanel, true);
});
onBeforeUnmount(() => {
  observer?.disconnect();
  document.removeEventListener('pointerdown', outside);
  document.removeEventListener('focusin', outside);
  document.removeEventListener('keydown', escape);
  window.removeEventListener('resize', positionPanel);
  window.removeEventListener('scroll', positionPanel, true);
});
</script>

<template>
  <div ref="root" class="filter-dropdown">
    <button
      :id="`${id}-trigger`"
      ref="trigger"
      class="filter-dropdown__trigger marketplace-filter-control"
      :class="{ 'filter-dropdown__trigger--active': modelValue.length }"
      type="button"
      :aria-label="
        mode === 'tree'
          ? `${label}: ${displayLabel || label}${modelValue.length ? ` · ${modelValue.length}` : ''}`
          : undefined
      "
      :aria-expanded="open"
      aria-haspopup="dialog"
      :aria-controls="open ? `${id}-panel` : undefined"
      :aria-describedby="disabledReason ? `${id}-reason` : undefined"
      :disabled="disabled"
      :title="disabledReason || undefined"
      @click="emit('update:open', !open)"
      @keydown.down.prevent="emit('update:open', true)"
    >
      <MarketplaceIcon v-if="typeof icon === 'string'" :name="icon" />
      <component :is="icon" v-else class="icon" aria-hidden="true" />
      <span class="filter-dropdown__label"
        >{{ displayLabel || label
        }}<template v-if="modelValue.length"> · {{ modelValue.length }}</template></span
      >
      <MarketplaceIcon name="chevron" />
    </button>
    <span v-if="disabledReason" :id="`${id}-reason`" class="sr-only">{{ disabledReason }}</span>
    <Teleport to="body">
      <div
        v-if="open"
        :id="`${id}-panel`"
        ref="panel"
        class="filter-dropdown__panel"
        :class="{
          'filter-dropdown__panel--tree': mode === 'tree',
          'filter-dropdown__panel--compact': compact,
        }"
        role="dialog"
        :aria-label="`Filter by ${label.toLocaleLowerCase()}`"
      >
        <MarketplaceSearchField
          v-if="searchPlaceholder"
          :id="`${id}-search`"
          v-model="query"
          :label="searchPlaceholder"
          :placeholder="searchPlaceholder"
          compact
        />
        <p v-if="mode === 'tree'" :id="`${id}-scope`" class="filter-dropdown__scope-hint">
          {{
            selectionMode === 'multiple'
              ? 'Selecting a parent includes its subdomains.'
              : 'Selections apply only to the chosen domains.'
          }}
        </p>
        <FilterTree
          v-if="mode === 'tree'"
          :id="id"
          v-model="draft"
          :label="label"
          :options="options"
          :query="query"
          :selection-mode="selectionMode"
          :aria-describedby="`${id}-scope`"
          @change="updateSelection"
        />
        <div v-else class="filter-dropdown__options" role="group" :aria-label="label">
          <p v-if="!visibleOptions.length" class="filter-dropdown__empty" role="status">
            No options found
          </p>
          <label
            v-for="option in visibleOptions"
            :key="option.value"
            class="filter-dropdown__option"
            :class="{ 'filter-dropdown__option--selected': draft.includes(option.value) }"
          >
            <input
              v-model="draft"
              type="checkbox"
              :value="option.value"
              :disabled="option.disabled"
              @change="updateSelection"
            />
            <span
              v-if="option.statusTone"
              class="filter-dropdown__status-dot"
              :class="`is-${option.statusTone}`"
              aria-hidden="true"
            />
            <span :class="{ 'filter-dropdown__success': option.tone === 'success' }">{{
              option.label
            }}</span>
            <span v-if="option.count !== undefined" class="filter-dropdown__count">{{
              option.count
            }}</span>
          </label>
        </div>
        <footer class="filter-dropdown__footer">
          <button class="text-link" type="button" @click="clearSelection">{{ clearLabel }}</button>
          <button v-if="!immediate" class="button" type="button" @click="apply">Apply</button>
        </footer>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.filter-dropdown {
  min-width: 0;
}
.marketplace-filter-panel .filter-dropdown {
  width: 100%;
}
.marketplace-filter-panel .filter-dropdown__label {
  min-width: 0;
  flex: 1;
  overflow: hidden;
  text-align: start;
  text-overflow: ellipsis;
}
.filter-dropdown__trigger {
  display: flex;
  min-height: var(--form-select-height);
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-secondary);
  font: inherit;
  font-size: var(--font-size-small);
  white-space: nowrap;
}
.filter-dropdown__trigger:hover:not(:disabled) {
  background: var(--bg-hover);
  border-color: var(--border-hover);
}
.filter-dropdown__trigger--active {
  background: var(--bg-subtle);
  border-color: var(--border-hover);
  color: var(--link-color);
}
.filter-dropdown__trigger:disabled {
  opacity: var(--disabled-opacity);
  cursor: not-allowed;
}
.filter-dropdown__trigger .icon {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.filter-dropdown__panel {
  position: fixed;
  z-index: 1000;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-3);
  overflow: auto;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--shadow-xs);
}
.filter-dropdown__panel > :deep(.domain-search) {
  flex-shrink: 0;
}
.filter-dropdown__panel--tree {
  overflow: hidden;
  padding: var(--space-4);
  gap: var(--space-3);
}
/* Sidebar pickers retain the catalogue tree at a narrower, quieter density. */
.filter-dropdown__panel--compact {
  padding: var(--space-3);
  gap: var(--space-2);
}
.filter-dropdown__panel--tree > :deep(.filter-tree) {
  flex: 1 1 auto;
}
.filter-dropdown__panel > :deep(.domain-search:focus-within) {
  border-color: var(--focus-ring);
  outline: none;
  box-shadow: none;
}
/* The shared checkboxes explain whether this catalogue selects a branch or individual Domains. */
.filter-dropdown__scope-hint {
  flex-shrink: 0;
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.filter-dropdown__options {
  min-height: 0;
  overflow-y: auto;
}
.filter-dropdown__option {
  display: flex;
  min-height: var(--form-select-height);
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2);
  border-radius: var(--radius-sm);
  font-size: var(--font-size-small);
  cursor: pointer;
}
.filter-dropdown__option:hover,
.filter-dropdown__option--selected {
  background: var(--bg-subtle);
}
.filter-dropdown__option input {
  flex-shrink: 0;
  accent-color: var(--action-bg);
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.filter-dropdown__option > span {
  overflow-wrap: anywhere;
}
.filter-dropdown__count {
  margin-left: auto;
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.filter-dropdown__success {
  color: var(--status-success);
}
.filter-dropdown__status-dot {
  width: var(--space-2);
  height: var(--space-2);
  flex: 0 0 auto;
  border-radius: 50%;
}
.filter-dropdown__status-dot.is-green {
  background: var(--status-success);
}
.filter-dropdown__status-dot.is-amber {
  background: var(--status-warning);
}
.filter-dropdown__status-dot.is-red {
  background: var(--status-danger);
}
.filter-dropdown__status-dot.is-unknown {
  background: var(--fg-muted);
}
.filter-dropdown__empty {
  padding: var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.filter-dropdown__footer {
  display: flex;
  flex-shrink: 0;
  align-items: center;
  justify-content: space-between;
  padding-top: var(--space-2);
  border-top: var(--border-width) solid var(--border-subtle);
}
.filter-dropdown__footer .button {
  min-height: var(--form-select-height);
  padding: var(--space-2) var(--space-4);
  font-size: var(--font-size-small);
}
</style>

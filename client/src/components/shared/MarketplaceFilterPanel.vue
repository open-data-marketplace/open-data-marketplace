<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, useId } from 'vue';
import { Filter, ChevronDown } from '@lucide/vue';
// Catalogue pages supply filter choices and reset behavior; the panel owns their presentation.
const props = withDefaults(
  defineProps<{
    activeCount?: number;
    title?: string;
    headingId?: string;
    clearDisabled?: boolean;
    disclosure?: boolean;
  }>(),
  { activeCount: 0, title: 'Filters', clearDisabled: false, disclosure: true },
);
defineEmits<{ clear: [] }>();
// One filter body serves desktop and mobile; only its disclosure changes with available space.
const media = window.matchMedia?.('(max-width: 900px)');
const narrow = ref(props.disclosure && (media?.matches ?? false));
const open = ref(false);
const trigger = ref<HTMLButtonElement | null>(null);
const body = ref<HTMLElement | null>(null);
const footer = ref<HTMLElement | null>(null);
const panelId = useId();
function syncViewport() {
  // Keep keyboard users on a visible control when the catalogue changes layout.
  const wasTrigger = document.activeElement === trigger.value;
  narrow.value = props.disclosure && (media?.matches ?? false);
  if (
    narrow.value &&
    !open.value &&
    [body.value, footer.value].some((section) => section?.contains(document.activeElement))
  )
    void nextTick(() => trigger.value?.focus());
  else if (!narrow.value && wasTrigger)
    void nextTick(() => body.value?.querySelector<HTMLElement>('input,button,select')?.focus());
}
function escape(event: KeyboardEvent) {
  // Nested widgets consume their own Escape before the surrounding filter surface closes.
  if (event.defaultPrevented || !open.value || !narrow.value) return;
  event.preventDefault();
  open.value = false;
  void nextTick(() => trigger.value?.focus());
}
onMounted(() => media?.addEventListener('change', syncViewport));
onBeforeUnmount(() => media?.removeEventListener('change', syncViewport));
</script>
<template>
  <aside class="marketplace-filter-panel" @keydown.esc="escape">
    <!-- Filter recovery stays visible even when the narrow-screen choices are collapsed. -->
    <div class="marketplace-filter-panel__heading">
      <slot name="heading">
        <h2 :id="headingId">
          <button
            v-if="narrow"
            ref="trigger"
            type="button"
            class="marketplace-filter-panel__trigger"
            :aria-expanded="open"
            :aria-controls="panelId"
            @click="open = !open"
          >
            <Filter aria-hidden="true" /> {{ title }}
            <span v-if="activeCount">({{ activeCount }})</span>
            <ChevronDown aria-hidden="true" />
          </button>
          <template v-else>{{ title }}</template>
        </h2>
        <button
          class="marketplace-filter-panel__clear"
          type="button"
          :disabled="clearDisabled"
          @click="$emit('clear')"
        >
          Clear all
        </button>
      </slot>
    </div>
    <div v-if="$slots.search" class="marketplace-filter-panel__search"><slot name="search" /></div>
    <div ref="body" :id="panelId" v-show="!narrow || open" class="marketplace-filter-panel__body">
      <slot />
    </div>
    <div
      v-if="$slots.footer"
      ref="footer"
      v-show="!narrow || open"
      class="marketplace-filter-panel__footer"
    >
      <slot name="footer" />
    </div>
  </aside>
</template>
<style scoped>
/* One calm filter surface keeps catalogue choices aligned across pages and themes. */
.marketplace-filter-panel {
  min-width: 0;
  align-self: start;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--shadow-xs);
}
.marketplace-filter-panel__heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  margin-bottom: var(--space-4);
}
.marketplace-filter-panel__heading :deep(h2) {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-control);
  font-weight: var(--font-weight-semibold);
  line-height: var(--line-height-heading);
}
.marketplace-filter-panel__heading :deep(button) {
  flex-shrink: 0;
  padding: var(--space-1) 0;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--link-color);
  font: inherit;
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
  cursor: pointer;
}
.marketplace-filter-panel__heading
  :deep(button:hover:not(:disabled):not(.marketplace-filter-panel__trigger)) {
  color: var(--link-hover);
  text-decoration: underline;
}
.marketplace-filter-panel__heading :deep(button:disabled) {
  color: var(--fg-muted);
  cursor: default;
}
.marketplace-filter-panel__heading :deep(button:focus-visible) {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.marketplace-filter-panel__search {
  margin-bottom: var(--space-4);
}
.marketplace-filter-panel__body {
  display: grid;
  align-content: start;
  gap: var(--space-4);
}
.marketplace-filter-panel__footer {
  margin-top: var(--space-4);
  color: var(--fg-muted);
  font-size: var(--font-size-small);
  font-weight: normal;
}
.marketplace-filter-panel__footer :deep(p) {
  margin: 0;
  color: inherit;
  font: inherit;
}
/* Field labels describe the choice; selected values retain the same regular emphasis. */
.marketplace-filter-panel :deep(.marketplace-filter-panel__field) {
  display: grid;
  min-width: 0;
  gap: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.marketplace-filter-panel :deep(.app-select__label),
.marketplace-filter-panel :deep(.marketplace-date-field__label),
.marketplace-filter-panel :deep(legend),
.marketplace-filter-panel :deep(h3),
.marketplace-filter-panel :deep(.search-filter-group__toggle) {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.marketplace-filter-panel :deep(.app-select),
.marketplace-filter-panel :deep(.filter-dropdown) {
  width: 100%;
  min-width: 0;
}
.marketplace-filter-panel :deep(select),
.marketplace-filter-panel :deep(.marketplace-date-field__trigger),
.marketplace-filter-panel :deep(.app-select__trigger),
.marketplace-filter-panel :deep(.filter-dropdown__trigger) {
  box-sizing: border-box;
  width: 100%;
  min-width: 0;
  min-height: var(--form-control-height);
  padding: 0 var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-control);
  font-weight: normal;
}
.marketplace-filter-panel :deep(.app-select__value) {
  color: inherit;
}
.marketplace-filter-panel :deep(.filter-dropdown__trigger) {
  justify-content: flex-start;
}
.marketplace-filter-panel :deep(.filter-dropdown__trigger > span) {
  flex: 1;
  text-align: start;
}
.marketplace-filter-panel :deep(select:hover:not(:disabled)) {
  border-color: var(--border-hover);
  background: var(--bg-hover);
}
.marketplace-filter-panel :deep(select:focus-visible) {
  border-color: var(--focus-ring);
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
/* Group headings and individual choices share the same left edge as standalone fields. */
.marketplace-filter-panel :deep(fieldset) {
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
}
.marketplace-filter-panel :deep(legend) {
  margin-bottom: var(--space-2);
  padding: 0;
}
.marketplace-filter-panel :deep(.search-filter-group) {
  display: grid;
  gap: var(--space-2);
}
.marketplace-filter-panel :deep(h3) {
  margin: 0;
}
.marketplace-filter-panel :deep(select:disabled),
.marketplace-filter-panel :deep(.app-select__trigger:disabled),
.marketplace-filter-panel :deep(.filter-dropdown__trigger:disabled) {
  background: var(--bg-canvas);
  color: var(--fg-muted);
}
/* Search remains available when narrow-screen filter choices are collapsed. */
.marketplace-filter-panel :deep(.domain-search),
.marketplace-filter-panel :deep(.marketplace-filter-panel__search-control) {
  --focus-width: var(--border-width);

  display: flex;
  box-sizing: border-box;
  width: 100%;
  min-width: 0;
  min-height: var(--form-control-height);
  align-items: center;
  gap: var(--space-2);
  margin: 0;
  padding: 0 var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-secondary);
}
.marketplace-filter-panel :deep(input[type='search']) {
  box-sizing: border-box;
  width: 100%;
  min-width: 0;
  min-height: calc(var(--form-control-height) - 2 * var(--border-width));
  padding: 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-control);
  font-weight: normal;
}
.marketplace-filter-panel :deep(input[type='search']::placeholder) {
  color: var(--fg-secondary);
  opacity: 1;
}
.marketplace-filter-panel :deep(.domain-search:focus-within),
.marketplace-filter-panel :deep(.marketplace-filter-panel__search-control:focus-within) {
  border-color: var(--focus-ring);
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.marketplace-filter-panel :deep(.domain-search .icon),
.marketplace-filter-panel :deep(.marketplace-filter-panel__search-control svg) {
  position: static;
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  flex: 0 0 var(--icon-size-control);
  color: var(--fg-secondary);
}
.marketplace-filter-panel :deep(.marketplace-filter-panel__option) {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--fg-primary);
  font-size: var(--font-size-control);
  font-weight: normal;
}
/* Collapsible groups retain the same label hierarchy and left edge as named fields. */
.marketplace-filter-panel :deep(.marketplace-filter-panel__group > summary) {
  display: flex;
  min-height: var(--space-6);
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
  cursor: pointer;
  list-style: none;
}
.marketplace-filter-panel
  :deep(.marketplace-filter-panel__group > summary::-webkit-details-marker) {
  display: none;
}
.marketplace-filter-panel :deep(.marketplace-filter-panel__group > summary:focus-visible) {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.marketplace-filter-panel :deep(.marketplace-filter-panel__group > summary .icon) {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  transform: rotate(-90deg);
}
.marketplace-filter-panel :deep(.marketplace-filter-panel__group[open] > summary .icon) {
  transform: rotate(0deg);
}
.marketplace-filter-panel :deep(.marketplace-filter-panel__group > summary + *) {
  margin-top: var(--space-2);
}
h2 .marketplace-filter-panel__trigger {
  display: inline-flex;
  min-height: var(--form-control-height);
  align-items: center;
  gap: var(--space-2);
  margin: 0;
  padding: 0;
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: inherit;
  font: inherit;
}
.marketplace-filter-panel__trigger:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.marketplace-filter-panel__trigger svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.marketplace-filter-panel__trigger svg:last-child {
  margin-inline-start: auto;
}
</style>

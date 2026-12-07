<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { handleTabKeydown } from './tabNavigation';

// Pages supply their permitted destinations and keep ownership of routes and panel content.
export interface MarketplaceNavigationItem {
  // Keep selection keys independent from stable, document-unique panel control IDs.
  id: string;
  controlId?: string;
  class?: string;
  label: string;
  ariaLabel?: string;
  // Link mode requires a destination; tab mode uses the ID of the page-owned tabpanel instead.
  href?: string;
  panelId?: string;
  count?: number | string | null;
  countTone?: 'neutral' | 'attention';
  disabled?: boolean;
}

// Result navigation can keep its selected category visible without scrolling the document.
const element = ref<HTMLElement | null>(null);
defineExpose({ element });
const props = withDefaults(
  defineProps<{
    scope: 'page' | 'main' | 'section';
    as?: 'nav' | 'div';
    wrap?: boolean;
    items?: readonly MarketplaceNavigationItem[];
    mode?: 'links' | 'tabs' | 'sections';
    activeId?: string;
    current?: 'page' | 'location';
  }>(),
  {
    as: 'nav',
    mode: 'links',
    current: 'page',
  },
);
const emit = defineEmits<{ select: [id: string, event: MouseEvent] }>();

// Local panels expose a single tab stop, including when the selected section becomes unavailable.
const focusableId = computed(() => {
  const available = props.items?.filter((item) => !item.disabled) ?? [];
  return available.find((item) => item.id === props.activeId)?.id ?? available[0]?.id;
});

function select(item: MarketplaceNavigationItem, event: MouseEvent) {
  // Disabled links must not navigate, even when activated outside ordinary pointer interaction.
  if (item.disabled) {
    event.preventDefault();
    return;
  }
  // Callers can prevent link navigation while coordinating guards or their existing router.
  emit('select', item.id, event);
}

function revealSelected() {
  // Keep the accepted destination visible without moving the document, hero or graph canvas.
  const list = element.value;
  const selected = list?.querySelector<HTMLElement>('[aria-selected="true"], [aria-current]');
  if (!list || !selected || props.wrap || list.scrollWidth <= list.clientWidth) return;
  const bounds = list.getBoundingClientRect();
  const target = selected.getBoundingClientRect();
  if (target.right > bounds.right) list.scrollLeft += target.right - bounds.right;
  else if (target.left < bounds.left) list.scrollLeft += target.left - bounds.left;
}
watch([() => props.activeId, () => props.items], revealSelected, { flush: 'post' });
onMounted(() => {
  // Resizing can hide the selected section even when its business selection has not changed.
  revealSelected();
  window.addEventListener('resize', revealSelected);
});
onBeforeUnmount(() => window.removeEventListener('resize', revealSelected));
</script>

<template>
  <!-- Existing slot callers remain supported while item-based callers share complete controls. -->
  <component
    :is="as"
    ref="element"
    class="marketplace-page-navigation"
    :class="{ 'marketplace-page-navigation--wrap': wrap }"
    :data-navigation-scope="scope"
    :role="items && mode === 'tabs' ? 'tablist' : undefined"
  >
    <template v-if="items">
      <component
        :is="mode === 'links' ? 'a' : 'button'"
        v-for="item in items"
        :id="item.controlId ?? item.id"
        :key="item.id"
        :class="[item.class, { 'is-active': item.id === activeId }]"
        :type="mode !== 'links' ? 'button' : undefined"
        :href="mode === 'links' && !item.disabled ? item.href : undefined"
        :role="mode === 'tabs' ? 'tab' : mode === 'links' && item.disabled ? 'link' : undefined"
        :aria-current="mode !== 'tabs' && item.id === activeId ? current : undefined"
        :aria-label="item.ariaLabel"
        :aria-selected="mode === 'tabs' ? item.id === activeId : undefined"
        :aria-controls="mode === 'tabs' ? item.panelId : undefined"
        :aria-disabled="item.disabled || undefined"
        :disabled="mode !== 'links' ? item.disabled : undefined"
        :tabindex="
          mode === 'tabs' ? (item.id === focusableId ? 0 : -1) : item.disabled ? -1 : undefined
        "
        @click="select(item, $event)"
        @keydown="mode === 'tabs' && handleTabKeydown($event)"
      >
        <span class="marketplace-page-navigation__label"
          ><slot name="label" :item="item">{{ item.label }}</slot></span
        >
        {{ item.count != null ? ' ' : '' }}
        <span
          v-if="item.count != null"
          class="marketplace-page-navigation__count"
          :class="{
            'marketplace-page-navigation__count--attention': item.countTone === 'attention',
          }"
          :aria-hidden="item.ariaLabel ? true : undefined"
          >{{ item.count }}</span
        >
      </component>
    </template>
    <slot v-else />
  </component>
</template>

<style scoped>
.marketplace-page-navigation {
  display: flex;
  min-width: 0;
  flex-shrink: 0;
  align-items: stretch;
  gap: var(--space-5);
  overflow-x: auto;
  padding: 0;
  margin: 0 0 var(--layout-section-gap);
  border-bottom: var(--border-width) solid var(--border-default);
  scrollbar-width: thin;
}
.marketplace-page-navigation--wrap {
  /* A short administration menu keeps every destination visible on narrow screens. */
  flex-wrap: wrap;
  overflow: visible;
}
.marketplace-page-navigation > :deep(button),
.marketplace-page-navigation > :deep(a) {
  display: inline-flex;
  min-height: var(--upper-navigation-height);
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-2);
  border: 0;
  border-bottom: var(--focus-width) solid transparent;
  border-radius: 0;
  margin: 0;
  background: transparent;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  font-weight: 500;
  line-height: var(--line-height-body);
  text-decoration: none;
  white-space: nowrap;
  cursor: pointer;
}
.marketplace-page-navigation
  > :deep(:is(button, a):hover:not(:disabled):not([aria-disabled='true'])),
.marketplace-page-navigation > :deep([aria-selected='true']),
.marketplace-page-navigation > :deep([aria-pressed='true']),
.marketplace-page-navigation > :deep([aria-current]),
.marketplace-page-navigation > :deep(.is-active) {
  color: var(--link-color);
}
.marketplace-page-navigation > :deep([aria-selected='true']),
.marketplace-page-navigation > :deep([aria-pressed='true']),
.marketplace-page-navigation > :deep([aria-current]),
.marketplace-page-navigation > :deep(.is-active) {
  border-bottom-color: var(--link-color);
  font-weight: var(--font-weight-semibold);
}
.marketplace-page-navigation
  > :deep(:is(button, a):hover:not(:disabled):not([aria-disabled='true'])) {
  background: var(--bg-subtle);
}
.marketplace-page-navigation > :deep(:focus-visible) {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: calc(-1 * var(--focus-width));
}
.marketplace-page-navigation > :deep(:disabled),
.marketplace-page-navigation > :deep([aria-disabled='true']) {
  opacity: var(--disabled-opacity);
  cursor: not-allowed;
}

/* Counts describe the destination without competing with its label or selected underline. */
.marketplace-page-navigation__label {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
.marketplace-page-navigation__label :deep(svg) {
  width: var(--space-4);
  height: var(--space-4);
}
.marketplace-page-navigation__count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
  line-height: 1;
}
.marketplace-page-navigation
  > :is([aria-current], [aria-selected='true'])
  .marketplace-page-navigation__count {
  color: var(--link-color);
}
/* Attention counts retain their business meaning independently of the selected section. */
.marketplace-page-navigation
  .marketplace-page-navigation__count.marketplace-page-navigation__count--attention {
  color: var(--status-danger);
}
</style>

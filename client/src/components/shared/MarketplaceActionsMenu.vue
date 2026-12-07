<script setup lang="ts">
import { ChevronDown, Ellipsis } from '@lucide/vue';
import { nextTick, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue';

const props = defineProps<{
  label: string;
  compact?: boolean;
  mobileAlign?: 'left' | 'right';
  disabled?: boolean;
}>();
const open = ref(false);
const root = ref<HTMLElement | null>(null);
const trigger = ref<HTMLButtonElement | null>(null);
const menuId = useId();
const panel = ref<HTMLElement | null>(null);

function close(restoreFocus = false) {
  // Return focus to the persistent action trigger when a menu choice or Escape dismisses it.
  if (props.compact) panel.value?.hidePopover?.();
  open.value = false;
  if (restoreFocus) trigger.value?.focus({ preventScroll: true });
}
async function toggle() {
  if (props.disabled) return;
  // Keep the first available action ready for mouse and keyboard visitors.
  if (open.value) {
    close(true);
    return;
  }
  open.value = true;
  await nextTick();
  // Compact table menus use the top layer so the contained table scroller cannot clip actions.
  if (props.compact && panel.value && trigger.value) {
    panel.value.showPopover?.();
    const anchor = trigger.value.getBoundingClientRect();
    const bounds = panel.value.getBoundingClientRect();
    const gap = parseFloat(getComputedStyle(panel.value).getPropertyValue('--space-2'));
    panel.value.style.left = `${Math.max(gap, Math.min(anchor.right - bounds.width, innerWidth - bounds.width - gap))}px`;
    panel.value.style.top = `${anchor.bottom + bounds.height < innerHeight ? anchor.bottom : Math.max(gap, anchor.top - bounds.height)}px`;
  }
  root.value
    ?.querySelector<HTMLElement>('[role^="menuitem"]:not(:disabled):not([aria-disabled="true"])')
    ?.focus();
}
function keyboard(event: KeyboardEvent) {
  // Arrow keys navigate enabled actions, while Tab continues into the page.
  if (event.key === 'Escape') {
    event.preventDefault();
    close(true);
    return;
  }
  if (event.key === 'Tab') {
    close();
    return;
  }
  if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return;
  event.preventDefault();
  const items = [
    ...(root.value?.querySelectorAll<HTMLElement>(
      '[role^="menuitem"]:not(:disabled):not([aria-disabled="true"])',
    ) ?? []),
  ];
  const index = items.indexOf(document.activeElement as HTMLElement);
  const next =
    event.key === 'Home'
      ? 0
      : event.key === 'End'
        ? items.length - 1
        : (index + (event.key === 'ArrowUp' ? -1 : 1) + items.length) % items.length;
  items[next]?.focus();
}
function outside(event: PointerEvent) {
  // Pointer selection elsewhere dismisses the menu and lets that destination receive focus.
  if (event.target instanceof Node && !root.value?.contains(event.target)) close();
}
function select(event: MouseEvent) {
  // A nested action group can expand in place; choosing a final action dismisses the menu.
  if (event.target instanceof Element && event.target.closest('[data-actions-keep-open]')) return;
  close(true);
}
onMounted(() => document.addEventListener('pointerdown', outside));
onBeforeUnmount(() => document.removeEventListener('pointerdown', outside));
watch(open, (visible, _previous, cleanup) => {
  // A compact menu belongs to its current row; dismiss it before viewport movement can detach that anchor.
  if (!visible || !props.compact) return;
  const anchor = trigger.value?.getBoundingClientRect();
  const dismiss = (event: Event) => {
    if (
      event.type === 'scroll' &&
      event.target instanceof Node &&
      panel.value?.contains(event.target)
    )
      return;
    // Opening after keyboard or pointer scrolling can deliver a queued scroll at the same position.
    const current = trigger.value?.getBoundingClientRect();
    if (
      event.type === 'scroll' &&
      anchor &&
      current &&
      current.top === anchor.top &&
      current.left === anchor.left
    )
      return;
    close(!!panel.value?.contains(document.activeElement));
  };
  document.addEventListener('scroll', dismiss, true);
  window.addEventListener('resize', dismiss);
  window.visualViewport?.addEventListener('resize', dismiss);
  window.visualViewport?.addEventListener('scroll', dismiss);
  cleanup(() => {
    document.removeEventListener('scroll', dismiss, true);
    window.removeEventListener('resize', dismiss);
    window.visualViewport?.removeEventListener('resize', dismiss);
    window.visualViewport?.removeEventListener('scroll', dismiss);
  });
});
watch(
  () => props.disabled,
  (disabled) => {
    if (disabled) close();
  },
);
</script>

<template>
  <div ref="root" class="actions-menu">
    <button
      ref="trigger"
      class="actions-trigger"
      :class="{ 'actions-trigger--compact': compact }"
      :aria-label="compact ? label : undefined"
      type="button"
      aria-haspopup="menu"
      :aria-expanded="open"
      :aria-controls="menuId"
      :disabled="disabled"
      @click="toggle"
      @keydown.down.prevent="!open && toggle()"
    >
      <slot name="icon"><Ellipsis aria-hidden="true" /></slot>
      <span v-if="!compact"><slot name="label">Actions</slot></span>
      <ChevronDown
        v-if="!compact"
        class="actions-chevron"
        :class="{ 'is-open': open }"
        aria-hidden="true"
      />
    </button>
    <div
      v-if="open"
      :id="menuId"
      ref="panel"
      :popover="compact ? 'manual' : undefined"
      class="actions-dropdown"
      :class="{
        'actions-dropdown--mobile-left': mobileAlign === 'left',
        'actions-dropdown--compact': compact,
      }"
      role="menu"
      :aria-label="label"
      @click.capture="select"
      @keydown="keyboard"
    >
      <slot />
    </div>
  </div>
</template>

<style scoped>
.actions-menu {
  position: relative;
  display: inline-block;
}
.actions-trigger {
  display: inline-flex;
  min-height: 44px;
  align-items: center;
  gap: var(--space-2);
  padding: 0 var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-size: var(--font-size-control);
  font-weight: 600;
  cursor: pointer;
}
.actions-trigger--compact {
  padding-inline: var(--space-2);
  border-color: transparent;
  background: transparent;
}
.actions-trigger:hover,
.actions-trigger:focus-visible {
  background: var(--bg-subtle);
}
.actions-trigger svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  flex-shrink: 0;
}
.actions-chevron {
  transition: transform var(--motion);
}
.actions-chevron.is-open {
  transform: rotate(180deg);
}
.actions-dropdown {
  position: absolute;
  z-index: 100;
  top: calc(100% + var(--space-2));
  right: 0;
  min-width: 260px;
  max-width: calc(100vw - var(--space-6));
  overflow: hidden;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);
}
.actions-dropdown--compact {
  position: fixed;
  margin: 0;
  right: auto;
  bottom: auto;
}
.actions-dropdown :deep(.action-item) {
  display: flex;
  width: 100%;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  border: 0;
  border-bottom: var(--border-width) solid var(--border-default);
  background: transparent;
  color: var(--fg-primary);
  text-align: left;
  cursor: pointer;
}
.actions-dropdown :deep(.action-item:last-child) {
  border-bottom: 0;
}
.actions-dropdown :deep(.action-item:hover:not(:disabled)),
.actions-dropdown :deep(.action-item:focus-visible) {
  background: var(--bg-subtle);
}
.actions-dropdown :deep(.action-item:disabled) {
  cursor: not-allowed;
  opacity: var(--disabled-opacity);
}
.actions-dropdown :deep(.action-item svg),
.actions-dropdown :deep(.action-item .icon) {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  flex-shrink: 0;
}
@media (max-width: 960px) {
  .actions-dropdown--mobile-left {
    right: auto;
    left: 0;
  }
}
</style>

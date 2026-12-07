<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import { MoreHorizontal } from '@lucide/vue';

defineProps<{ label: string }>();
const open = ref(false);
const element = ref<HTMLElement | null>(null);
const trigger = ref<HTMLButtonElement | null>(null);
const menu = ref<HTMLElement | null>(null);

async function toggle() {
  // Move keyboard users into the opened node menu without selecting or moving the card.
  open.value = !open.value;
  if (open.value) {
    await nextTick();
    menu.value?.querySelector<HTMLButtonElement>('[role="menuitem"]')?.focus();
  }
}
function close(restore = false) {
  open.value = false;
  if (restore) void nextTick(() => trigger.value?.focus());
}
function keydown(event: KeyboardEvent) {
  // Match native menu navigation and return focus to the trigger on Escape.
  if (event.key === 'Escape') {
    event.preventDefault();
    close(true);
    return;
  }
  const items = [
    ...(menu.value?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]:not(:disabled)') ?? []),
  ];
  const current = items.findIndex((item) => item === document.activeElement);
  const index =
    event.key === 'Home'
      ? 0
      : event.key === 'End'
        ? items.length - 1
        : event.key === 'ArrowDown'
          ? (current + 1) % items.length
          : event.key === 'ArrowUp'
            ? (current - 1 + items.length) % items.length
            : -1;
  if (index >= 0) {
    event.preventDefault();
    items[index]?.focus();
  }
}
function outside(event: PointerEvent) {
  if (event.target instanceof Node && !element.value?.contains(event.target)) close();
}
onMounted(() => document.addEventListener('pointerdown', outside));
onBeforeUnmount(() => document.removeEventListener('pointerdown', outside));
</script>

<template>
  <div ref="element" class="explorer-node-menu nodrag nopan">
    <button
      ref="trigger"
      type="button"
      class="explorer-node-menu__trigger"
      :aria-label="label"
      :aria-expanded="open"
      aria-haspopup="menu"
      @click.stop="toggle"
      @keydown.esc.stop="close(true)"
    >
      <MoreHorizontal :size="18" aria-hidden="true" />
    </button>
    <div
      v-if="open"
      ref="menu"
      class="explorer-node-menu__items"
      role="menu"
      @keydown.stop="keydown"
      @click.stop="close(true)"
    >
      <slot />
    </div>
  </div>
</template>

<style scoped>
.explorer-node-menu {
  position: absolute;
  top: var(--space-2);
  right: var(--space-2);
}
.explorer-node-menu__trigger {
  display: grid;
  width: 40px;
  height: 40px;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-secondary);
  cursor: pointer;
}
.explorer-node-menu__items {
  position: absolute;
  z-index: 10;
  top: var(--space-8);
  right: 0;
  display: grid;
  min-width: 220px;
  padding: var(--space-1);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  box-shadow: var(--shadow-md);
}
.explorer-node-menu__items :deep(button) {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.explorer-node-menu__trigger:hover,
.explorer-node-menu__items :deep(button:hover:not(:disabled)) {
  background: var(--bg-subtle);
}
.explorer-node-menu__items :deep(button:disabled) {
  color: var(--fg-muted);
  cursor: not-allowed;
}
.explorer-node-menu__items :deep(button[data-danger]) {
  color: var(--status-danger);
}
.explorer-node-menu__trigger:focus-visible,
.explorer-node-menu__items :deep(button:focus-visible) {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: 2px;
}
</style>

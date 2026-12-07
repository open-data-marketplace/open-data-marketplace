<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, useId } from 'vue';
import { ArrowDownUp, ChevronDown, Download, FileSpreadsheet, Network } from '@lucide/vue';
const props = defineProps<{ canManage: boolean; exporting?: boolean; embedded?: boolean }>();
const emit = defineEmits<{ taxonomy: []; excel: []; export: [] }>();
const open = ref(false);
const root = ref<HTMLElement | null>(null);
const trigger = ref<HTMLButtonElement | null>(null);
const menuId = useId();
function close(restore = true) {
  // Escape and selection return focus to the toolbar; pointer dismissal leaves the new target focused.
  open.value = false;
  if (restore) trigger.value?.focus();
}
async function toggle() {
  // A menu opens at its first available action for both pointer and keyboard users.
  if (open.value) {
    close();
    return;
  }
  open.value = true;
  await nextTick();
  root.value?.querySelector<HTMLElement>('[role="menuitem"]:not(:disabled)')?.focus();
}
function keyboard(event: KeyboardEvent) {
  // Keep arrow-key movement within enabled menu items without trapping Tab outside the menu.
  if (event.key === 'Escape') {
    event.preventDefault();
    close();
    return;
  }
  if (event.key === 'Tab') {
    close(false);
    return;
  }
  if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return;
  event.preventDefault();
  const items = [
    ...(root.value?.querySelectorAll<HTMLElement>('[role="menuitem"]:not(:disabled)') ?? []),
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
  // Dismiss only this toolbar popover when another page control is selected.
  if (event.target instanceof Node && !root.value?.contains(event.target)) close(false);
}
function select(action: 'taxonomy' | 'excel' | 'export') {
  // Close before opening either dialog so native focus restoration targets the persistent toolbar trigger.
  close();
  if (action === 'taxonomy') emit('taxonomy');
  else if (action === 'excel') emit('excel');
  else emit('export');
}
onMounted(() => document.addEventListener('pointerdown', outside));
onBeforeUnmount(() => document.removeEventListener('pointerdown', outside));
</script>
<template>
  <div
    ref="root"
    class="glossary-transfer-menu"
    :class="{ 'glossary-transfer-menu--embedded': embedded }"
  >
    <button
      ref="trigger"
      type="button"
      class="glossary-transfer-menu__trigger"
      :class="embedded ? 'action-item' : 'tag-button'"
      :role="embedded ? 'menuitem' : undefined"
      :data-actions-keep-open="embedded ? '' : undefined"
      aria-haspopup="menu"
      :aria-expanded="open"
      :aria-controls="menuId"
      :disabled="props.exporting"
      @click="toggle"
      @keydown.down.stop.prevent="!open && toggle()"
    >
      <ArrowDownUp aria-hidden="true" />{{ props.exporting ? 'Exporting…' : 'Import / Export'
      }}<ChevronDown aria-hidden="true" />
    </button>
    <div
      v-if="open"
      :id="menuId"
      class="glossary-transfer-menu__items"
      role="menu"
      aria-label="Glossary import and export"
      @keydown.stop="keyboard"
    >
      <button v-if="props.canManage" role="menuitem" type="button" @click="select('taxonomy')">
        <Network aria-hidden="true" />Import taxonomy
      </button>
      <button role="menuitem" type="button" @click="select('export')">
        <Download aria-hidden="true" />Export glossary to Excel
      </button>
      <button v-if="props.canManage" role="menuitem" type="button" @click="select('excel')">
        <FileSpreadsheet aria-hidden="true" />Import Excel glossary
      </button>
    </div>
  </div>
</template>
<style scoped>
.glossary-transfer-menu {
  position: relative;
}
.glossary-transfer-menu--embedded {
  width: 100%;
}
.glossary-transfer-menu__trigger {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
}
.glossary-transfer-menu--embedded .glossary-transfer-menu__trigger {
  justify-content: flex-start;
}
.glossary-transfer-menu svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  flex-shrink: 0;
}
.glossary-transfer-menu__items {
  position: absolute;
  z-index: 10;
  inset-inline-end: 0;
  top: calc(100% + var(--space-2));
  width: max-content;
  max-width: calc(100vw - var(--space-6));
  padding: var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);
}
.glossary-transfer-menu__items button {
  display: flex;
  width: 100%;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-primary);
  text-align: start;
}
.glossary-transfer-menu__items button:hover,
.glossary-transfer-menu__items button:focus-visible {
  background: var(--bg-subtle);
  color: var(--link-color);
}
.glossary-transfer-menu--embedded .glossary-transfer-menu__items {
  position: static;
  width: 100%;
  max-width: none;
  padding: 0;
  border: 0;
  border-radius: 0;
  box-shadow: none;
}
.glossary-transfer-menu--embedded .glossary-transfer-menu__items button {
  padding-inline-start: var(--space-6);
}
</style>

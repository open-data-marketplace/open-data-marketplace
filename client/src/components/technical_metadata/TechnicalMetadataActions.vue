<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue';
import { MoreHorizontal } from '@lucide/vue';

defineProps<{ label: string }>();
const details = ref<HTMLDetailsElement | null>(null);
const menu = ref<HTMLDivElement | null>(null);
function close() {
  if (details.value) details.value.open = false;
}
function toggleMenu() {
  if (!details.value || !menu.value) return;
  if (!details.value.open) {
    menu.value.hidePopover();
    return;
  }
  menu.value.showPopover();
  const anchor = details.value.getBoundingClientRect();
  const bounds = menu.value.getBoundingClientRect();
  const style = getComputedStyle(details.value);
  const gap = parseFloat(style.getPropertyValue('--space-1'));
  const padding = parseFloat(style.getPropertyValue('--space-3'));
  menu.value.style.left = `${Math.max(padding, Math.min(anchor.right - bounds.width, window.innerWidth - bounds.width - padding))}px`;
  menu.value.style.top = `${
    anchor.bottom + gap + bounds.height <= window.innerHeight - padding
      ? anchor.bottom + gap
      : Math.max(padding, anchor.top - bounds.height - gap)
  }px`;
}
function syncMenu() {
  if (menu.value && !menu.value.matches(':popover-open')) close();
}
onMounted(() => {
  window.addEventListener('resize', close);
  window.addEventListener('scroll', close, true);
});
onBeforeUnmount(() => {
  window.removeEventListener('resize', close);
  window.removeEventListener('scroll', close, true);
});
</script>

<template>
  <details ref="details" class="metadata-overflow" @toggle="toggleMenu">
    <summary :aria-label="label">
      <MoreHorizontal aria-hidden="true" />
    </summary>
    <div ref="menu" class="metadata-overflow__menu" popover="auto" @toggle="syncMenu">
      <slot :close="close" />
    </div>
  </details>
</template>

<style scoped src="./technical-metadata-management.css"></style>
<style scoped>
.metadata-overflow__menu {
  position: fixed;
  inset: auto;
  margin: 0;
}
.metadata-overflow__menu :slotted(button),
.metadata-overflow__menu :slotted(span) {
  display: flex;
  width: 100%;
  min-height: 38px;
  align-items: center;
  padding: var(--space-2) var(--space-3);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-caption);
  text-align: left;
}
.metadata-overflow__menu :slotted(button:hover:not(:disabled)) {
  background: var(--bg-subtle);
}
.metadata-overflow__menu :slotted(button:disabled) {
  opacity: var(--disabled-opacity);
  cursor: not-allowed;
}
.metadata-overflow__menu :slotted(span) {
  color: var(--fg-secondary);
  white-space: normal;
}
</style>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, useId, watch } from 'vue';
import { anchoredPanel } from './anchoredPanel';

defineOptions({ inheritAttrs: false });
defineProps<{ label: string; dialogLabel: string; panelClass?: string }>();
const open = ref(false);
const trigger = ref<HTMLButtonElement | null>(null);
const panel = ref<HTMLElement | null>(null);
const style = ref<Record<string, string>>({});
const placement = ref('below');
const id = useId();
let timer: ReturnType<typeof setTimeout> | undefined;
let restoring = false;
let observer: ResizeObserver | undefined;

function inside(target: EventTarget | null) {
  return (
    target instanceof Node && (trigger.value?.contains(target) || panel.value?.contains(target))
  );
}
function close(restore = false) {
  clearTimeout(timer);
  open.value = false;
  if (restore) {
    restoring = true;
    trigger.value?.focus();
    restoring = false;
  }
}
function position() {
  const anchor = trigger.value?.getBoundingClientRect();
  const element = panel.value;
  if (!anchor || !element) return;
  if (anchor.bottom < 0 || anchor.top > innerHeight || anchor.right < 0 || anchor.left > innerWidth)
    return close();
  const tokens = getComputedStyle(element);
  const positioned = anchoredPanel(
    anchor,
    element.getBoundingClientRect().width,
    element.scrollHeight,
    parseFloat(tokens.getPropertyValue('--space-4')),
    parseFloat(tokens.getPropertyValue('--space-2')),
    true,
  );
  style.value = positioned.style;
  placement.value = positioned.placement;
}
async function show() {
  if (restoring) return;
  clearTimeout(timer);
  open.value = true;
  await nextTick();
  if (open.value) position();
}
function leave() {
  clearTimeout(timer);
  timer = setTimeout(() => {
    if (!inside(document.activeElement)) close();
  }, 150);
}
function keepOpen() {
  clearTimeout(timer);
}
function focusOut(event: FocusEvent) {
  if (!inside(event.relatedTarget)) close();
}
function outside(event: Event) {
  if (!inside(event.target)) close();
}
function escape(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    event.preventDefault();
    event.stopPropagation();
    close(true);
  }
}
async function activate() {
  await show();
  panel.value?.focus();
}
function tabInto(event: KeyboardEvent) {
  if (open.value && !event.shiftKey) {
    event.preventDefault();
    panel.value?.querySelector<HTMLElement>('a, [tabindex]')?.focus();
  }
}
function stopListening() {
  observer?.disconnect();
  document.removeEventListener('pointerdown', outside);
  document.removeEventListener('keydown', escape);
  window.removeEventListener('resize', position);
  window.removeEventListener('scroll', position, true);
}
watch(open, async (visible) => {
  stopListening();
  if (!visible) return;
  await nextTick();
  if (!open.value) return;
  document.addEventListener('pointerdown', outside);
  document.addEventListener('keydown', escape);
  window.addEventListener('resize', position);
  window.addEventListener('scroll', position, true);
  if (typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(position);
    if (panel.value) observer.observe(panel.value);
  }
});
onBeforeUnmount(() => {
  clearTimeout(timer);
  stopListening();
});
</script>

<template>
  <button
    v-bind="$attrs"
    ref="trigger"
    class="marketplace-hover-card-trigger"
    type="button"
    :aria-label="label"
    :aria-expanded="open"
    :aria-controls="open ? id : undefined"
    aria-haspopup="dialog"
    @pointerenter="show"
    @pointerleave="leave"
    @focus="show"
    @focusout="focusOut"
    @keydown.tab="tabInto"
    @click.stop="activate"
  >
    <slot name="trigger" />
  </button>
  <Teleport to="body">
    <section
      v-if="open"
      :id="id"
      ref="panel"
      class="marketplace-hover-card"
      :class="panelClass"
      role="dialog"
      :aria-label="dialogLabel"
      tabindex="-1"
      :style="style"
      :data-placement="placement"
      @pointerenter="keepOpen"
      @pointerleave="leave"
      @focusout="focusOut"
      @click.stop
    >
      <slot />
    </section>
  </Teleport>
</template>

<style scoped>
.marketplace-hover-card-trigger {
  display: inline-flex;
  align-items: center;
  min-height: 0;
  padding: 0;
  border: 0;
  border-radius: var(--radius-pill);
  background: transparent;
  color: var(--status-info);
  font: inherit;
  cursor: pointer;
  white-space: nowrap;
}
.marketplace-hover-card-trigger:hover {
  text-decoration: underline;
}
.marketplace-hover-card {
  position: fixed;
  z-index: var(--breadcrumb-menu-layer);
  width: min(20rem, calc(100vw - var(--space-6)));
  overflow: auto;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--shadow-xs);
  font-size: var(--font-size-caption);
}
.marketplace-hover-card :deep(h3) {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: 0 0 var(--space-4);
  font-size: var(--font-size-small);
}
</style>

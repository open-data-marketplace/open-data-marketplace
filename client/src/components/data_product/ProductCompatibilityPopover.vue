<script setup lang="ts">
import { AlertTriangle, Info, X } from '@lucide/vue';
import { nextTick, onBeforeUnmount, ref, useId, watch } from 'vue';
import type { AssetCompatibilityIssue } from '../../services/dataProductCompatibility';
import { anchoredPanel } from '../shared/anchoredPanel';

const props = defineProps<{
  assetName: string;
  version: string;
  issues: AssetCompatibilityIssue[];
}>();
const panelId = useId();
const trigger = ref<HTMLButtonElement | null>(null);
const panel = ref<HTMLElement | null>(null);
const open = ref(false);
const pinned = ref(false);
const placement = ref('above');
const panelStyle = ref<Record<string, string>>({});
const arrowStyle = ref<Record<string, string>>({});
let closeTimer: ReturnType<typeof setTimeout> | undefined;
let restoringFocus = false;

function inside(target: EventTarget | null) {
  // The floating explanation belongs to its trigger even though it is outside the table's scroll area.
  return (
    target instanceof Node && (trigger.value?.contains(target) || panel.value?.contains(target))
  );
}
function close(restoreFocus = false) {
  // Escape and explicit dismissal return the user to the same Asset remark.
  clearTimeout(closeTimer);
  pinned.value = false;
  open.value = false;
  if (restoreFocus) {
    restoringFocus = true;
    trigger.value?.focus();
    restoringFocus = false;
  }
}
function position() {
  // Keep explanations inside the viewport and flip them when a row has little room above it.
  const anchor = trigger.value?.getBoundingClientRect();
  const element = panel.value;
  if (!anchor || !element) return;
  if (anchor.bottom < 0 || anchor.top > innerHeight || anchor.right < 0 || anchor.left > innerWidth)
    return close();
  const styles = getComputedStyle(element);
  const margin = Number.parseFloat(styles.getPropertyValue('--space-4'));
  const gap = Number.parseFloat(styles.getPropertyValue('--space-2'));
  const width = element.getBoundingClientRect().width;
  const height = element.scrollHeight;
  const positioned = anchoredPanel(anchor, width, height, margin, gap);
  placement.value = positioned.placement;
  panelStyle.value = positioned.style;
  arrowStyle.value = positioned.arrow;
}
async function show() {
  // Hover and keyboard focus reveal the same explanation; no hover-only information is required.
  if (restoringFocus) return;
  clearTimeout(closeTimer);
  open.value = true;
  await nextTick();
  if (open.value) position();
}
function keepOpen() {
  // Reading inside the explanation cancels a pending pointer-leave dismissal.
  clearTimeout(closeTimer);
}
async function toggle() {
  // Clicking or tapping pins the explanation so it remains readable without a pointer hover.
  if (pinned.value) return close();
  pinned.value = true;
  await show();
  panel.value?.focus();
}
function leave() {
  // Allow the pointer to cross the small gap between the remark and its explanation.
  clearTimeout(closeTimer);
  closeTimer = setTimeout(() => {
    if (!pinned.value && !inside(document.activeElement)) close();
  }, 150);
}
function focusOut(event: FocusEvent) {
  // Moving to another control dismisses this non-modal explanation.
  if (event.relatedTarget && !inside(event.relatedTarget)) close();
}
function outside(event: Event) {
  // A second click elsewhere ends a pinned or keyboard-open explanation.
  if (!inside(event.target)) close();
}
function escape(event: KeyboardEvent) {
  // Dismiss the explanation before a parent menu or dialog consumes Escape.
  if (event.key === 'Escape') {
    event.preventDefault();
    event.stopPropagation();
    close(true);
  }
}
function stopListening() {
  // Closed or removed table rows must not retain document-wide listeners.
  document.removeEventListener('pointerdown', outside);
  document.removeEventListener('keydown', escape);
  window.removeEventListener('scroll', position, true);
  window.removeEventListener('resize', position);
}
watch(open, (visible) => {
  stopListening();
  if (!visible) return;
  document.addEventListener('pointerdown', outside);
  document.addEventListener('keydown', escape);
  window.addEventListener('scroll', position, true);
  window.addEventListener('resize', position);
});
onBeforeUnmount(() => {
  // Navigating away clears pending hover work as well as floating panel listeners.
  clearTimeout(closeTimer);
  stopListening();
});
</script>

<template>
  <button
    ref="trigger"
    type="button"
    class="product-compatibility-info"
    :aria-label="`Explain schema issues for ${assetName}`"
    :aria-expanded="open"
    :aria-controls="open ? panelId : undefined"
    aria-haspopup="dialog"
    @pointerenter="show"
    @pointerleave="leave"
    @focus="show"
    @focusout="focusOut"
    @click="toggle"
  >
    <Info aria-hidden="true" />
  </button>
  <Teleport to="body">
    <section
      v-if="open"
      :id="panelId"
      ref="panel"
      class="product-compatibility-popover"
      :style="panelStyle"
      :data-placement="placement"
      role="dialog"
      :aria-label="`Schema issues for ${assetName}`"
      tabindex="-1"
      @pointerenter="keepOpen"
      @pointerleave="leave"
      @focusout="focusOut"
    >
      <span class="product-compatibility-popover__arrow" :style="arrowStyle" aria-hidden="true" />
      <div class="product-compatibility-popover__body" tabindex="0">
        <article v-for="(issue, index) in props.issues" :key="index">
          <header>
            <h3><AlertTriangle aria-hidden="true" />{{ issue.title }}</h3>
            <button
              v-if="index === 0"
              type="button"
              class="product-compatibility-info"
              aria-label="Close schema issues"
              @click="close(true)"
            >
              <X aria-hidden="true" />
            </button>
          </header>
          <p class="product-compatibility-popover__subject">{{ issue.subject }}</p>
          <dl>
            <div>
              <dt>Expected:</dt>
              <dd>{{ issue.expected }}</dd>
            </div>
            <div>
              <dt>Observed:</dt>
              <dd>{{ issue.observed }}</dd>
            </div>
          </dl>
          <p v-if="issue.evidenceNote" class="product-compatibility-popover__baseline">
            {{ issue.evidenceNote }}
          </p>
        </article>
        <p class="product-compatibility-popover__baseline">
          Published baseline: <strong>v{{ version }}</strong>
        </p>
      </div>
    </section>
  </Teleport>
</template>

<style scoped>
.product-compatibility-info {
  display: inline-flex;
  min-width: 0;
  min-height: 0;
  width: var(--space-5);
  height: var(--space-5);
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--status-danger);
  cursor: pointer;
}
.product-compatibility-info:hover {
  background: var(--status-danger-bg);
}
.product-compatibility-info svg,
.product-compatibility-popover h3 svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  flex: 0 0 auto;
}
.product-compatibility-popover {
  position: fixed;
  z-index: var(--breadcrumb-menu-layer);
  box-sizing: border-box;
  width: min(var(--layout-sidebar-compact), calc(100vw - var(--space-4) * 2));
  border: var(--border-width) solid var(--status-danger);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--navigation-panel-shadow);
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
}
.product-compatibility-popover__body {
  max-height: inherit;
  overflow: auto;
  padding: var(--space-4);
  border-radius: inherit;
}
.product-compatibility-popover header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-2);
}
.product-compatibility-popover h3 {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-small);
}
.product-compatibility-popover h3 svg {
  color: var(--status-danger);
}
.product-compatibility-popover article + article {
  margin-top: var(--space-3);
  padding-top: var(--space-3);
  border-top: var(--border-width) solid var(--border-subtle);
}
.product-compatibility-popover p,
.product-compatibility-popover dl {
  margin: var(--space-2) 0 0;
}
.product-compatibility-popover dl > div {
  display: flex;
  gap: var(--space-1);
}
.product-compatibility-popover dd {
  margin: 0;
  min-width: 0;
}
.product-compatibility-popover__baseline {
  color: var(--fg-secondary);
}
.product-compatibility-popover__arrow {
  position: absolute;
  bottom: calc(-1 * var(--space-1));
  width: var(--space-2);
  height: var(--space-2);
  border-right: var(--border-width) solid var(--status-danger);
  border-bottom: var(--border-width) solid var(--status-danger);
  background: var(--bg-surface);
  transform: translateX(-50%) rotate(45deg);
}
.product-compatibility-popover[data-placement='below'] .product-compatibility-popover__arrow {
  top: calc(-1 * var(--space-1));
  bottom: auto;
  transform: translateX(-50%) rotate(225deg);
}
@media (pointer: coarse) {
  .product-compatibility-info {
    width: var(--form-select-height);
    height: var(--form-select-height);
  }
}
</style>

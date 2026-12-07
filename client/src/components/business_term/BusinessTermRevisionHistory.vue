<script setup lang="ts">
// Revision history: lists a Business Term's revisions and lets readers preview or
// pin what changed between a revision and the revision that followed it.
import { computed, nextTick, onBeforeUnmount, ref, useId, watch } from 'vue';
import {
  getTermRevisionComparison,
  type RevisionComparisonResponse,
  type TermRevisionSummary,
} from '../../services/businessTerms';
import BusinessTermRevisionComparison from './BusinessTermRevisionComparison.vue';

const props = defineProps<{ termId: number; revisions: TermRevisionSummary[] }>();

// A short hover delay avoids opening comparisons while the pointer passes by.
const HOVER_DELAY = 300;
const LEAVE_GRACE = 200;
const VIEWPORT_GAP = 16;
const POINTER_SIZE = 10;
const PANEL_WIDTH = 1000;
const NARROW_VIEWPORT = 720;

const panelId = useId();
const headingId = useId();
const activeId = ref<number | null>(null);
const pinned = ref(false);
const comparison = ref<RevisionComparisonResponse | null>(null);
const loading = ref(false);
const retrying = ref(false);
const error = ref('');
const placement = ref<'below' | 'above' | 'sheet'>('below');
const panel = ref<HTMLElement | null>(null);
const scroller = ref<HTMLElement | null>(null);
const triggers = new Map<number, HTMLButtonElement>();
let openTimer: ReturnType<typeof setTimeout> | undefined;
let closeTimer: ReturnType<typeof setTimeout> | undefined;
let requestToken = 0;
let restoringFocus = false;

const formatDate = (value: string | null) => (value ? new Date(value).toLocaleDateString() : '');
const open = computed(() => activeId.value !== null);

function registerTrigger(id: number, element: unknown) {
  // Each version button anchors its own comparison.
  if (element instanceof HTMLButtonElement) triggers.set(id, element);
  else triggers.delete(id);
}

function clearTimers() {
  clearTimeout(openTimer);
  clearTimeout(closeTimer);
}

async function load(revisionId: number) {
  // Only the latest requested revision may fill the panel; older answers are ignored.
  const token = ++requestToken;
  loading.value = !retrying.value;
  error.value = '';
  comparison.value = null;
  try {
    const result = await getTermRevisionComparison(props.termId, revisionId);
    if (token !== requestToken) return;
    comparison.value = result;
  } catch {
    if (token !== requestToken) return;
    error.value = 'Revision changes could not be loaded.';
  } finally {
    if (token === requestToken) {
      loading.value = false;
      retrying.value = false;
      await nextTick();
      position();
    }
  }
}

async function show(revisionId: number, pin: boolean) {
  // Opening for a new revision fetches its comparison; pinning an open preview keeps it.
  clearTimers();
  const changed = activeId.value !== revisionId;
  activeId.value = revisionId;
  pinned.value = pin;
  if (changed) void load(revisionId);
  await nextTick();
  if (activeId.value !== revisionId) return;
  if (!panel.value?.matches?.(':popover-open')) panel.value?.showPopover?.();
  position();
  window.addEventListener('scroll', position, true);
  window.addEventListener('resize', position);
  window.addEventListener('keydown', onKeydown, true);
  document.addEventListener('pointerdown', onOutsidePointer, true);
  // Pinned comparisons receive focus so keyboard users can scroll and close them.
  if (pin) scroller.value?.focus({ preventScroll: true });
}

function close() {
  // Dismissal cancels pending comparisons and returns focus to the version that owned it.
  const owner = activeId.value === null ? undefined : triggers.get(activeId.value);
  const focusInside = !!panel.value?.contains(document.activeElement);
  clearTimers();
  requestToken += 1;
  activeId.value = null;
  pinned.value = false;
  comparison.value = null;
  error.value = '';
  loading.value = false;
  retrying.value = false;
  panel.value?.hidePopover?.();
  window.removeEventListener('scroll', position, true);
  window.removeEventListener('resize', position);
  window.removeEventListener('keydown', onKeydown, true);
  document.removeEventListener('pointerdown', onOutsidePointer, true);
  if (focusInside) restoreFocus(owner);
}

function restoreFocus(owner: HTMLButtonElement | undefined) {
  // Returning focus to the version must not immediately reopen its preview.
  restoringFocus = true;
  owner?.focus();
  restoringFocus = false;
}

function previewSoon(revisionId: number) {
  // Hovering previews after a short delay unless a comparison is pinned open.
  if (pinned.value) return;
  clearTimers();
  if (activeId.value === revisionId) return;
  openTimer = setTimeout(() => void show(revisionId, false), HOVER_DELAY);
}

function previewNow(revisionId: number) {
  // Keyboard focus previews immediately without moving focus away from the version.
  if (restoringFocus || pinned.value || activeId.value === revisionId) return;
  void show(revisionId, false);
}

function leave() {
  // A short grace period lets the pointer travel from the row into the comparison.
  clearTimeout(openTimer);
  if (pinned.value || !open.value) return;
  clearTimeout(closeTimer);
  closeTimer = setTimeout(() => {
    // Keyboard previews stay while their version keeps focus or the pointer rests on the card.
    const owner = activeId.value === null ? undefined : triggers.get(activeId.value);
    if (document.activeElement === owner || panel.value?.matches?.(':hover')) return;
    close();
  }, LEAVE_GRACE);
}

function pinCurrent() {
  // Interacting inside a preview keeps it open, just like clicking its version.
  if (open.value) pinned.value = true;
}

function keepOpen() {
  clearTimeout(closeTimer);
}

function toggle(revisionId: number) {
  // Clicking (or tapping, Enter, Space) pins a comparison; the pinned version closes it.
  if (pinned.value && activeId.value === revisionId) close();
  else void show(revisionId, true);
}

function retry() {
  if (activeId.value === null) return;
  retrying.value = true;
  void load(activeId.value);
}

function onKeydown(event: KeyboardEvent) {
  // Escape always dismisses the comparison, previewed or pinned.
  if (event.key !== 'Escape' || !open.value) return;
  event.preventDefault();
  event.stopImmediatePropagation();
  const owner = activeId.value === null ? undefined : triggers.get(activeId.value);
  const restore = pinned.value || !!panel.value?.contains(document.activeElement);
  close();
  if (restore) restoreFocus(owner);
}

function onOutsidePointer(event: PointerEvent) {
  // Clicking elsewhere dismisses a pinned comparison; version buttons switch instead.
  const target = event.target as Node | null;
  if (!pinned.value || !target) return;
  if (panel.value?.contains(target)) return;
  if ([...triggers.values()].some((trigger) => trigger.contains(target))) return;
  close();
}

function position() {
  // Anchor the card to its history row, flipping above or below and staying in view.
  const element = panel.value;
  const scroll = scroller.value;
  const trigger = activeId.value === null ? undefined : triggers.get(activeId.value);
  const row = trigger?.closest('li');
  if (!element || !scroll || !trigger || !row) return;
  const viewportWidth = document.documentElement.clientWidth || innerWidth;
  const viewportHeight = innerHeight;
  if (viewportWidth < NARROW_VIEWPORT) {
    // Narrow screens show the same content as a viewport-safe bottom panel.
    placement.value = 'sheet';
    Object.assign(element.style, { left: '', top: '', width: '' });
    scroll.style.maxHeight = '';
    return;
  }
  const rowBounds = row.getBoundingClientRect();
  const triggerBounds = trigger.getBoundingClientRect();
  const width = Math.min(PANEL_WIDTH, viewportWidth - VIEWPORT_GAP * 2);
  const left = Math.max(
    VIEWPORT_GAP,
    Math.min(rowBounds.left - VIEWPORT_GAP, viewportWidth - width - VIEWPORT_GAP),
  );
  const below = viewportHeight - rowBounds.bottom - POINTER_SIZE - VIEWPORT_GAP;
  const above = rowBounds.top - POINTER_SIZE - VIEWPORT_GAP;
  const natural = scroll.scrollHeight;
  const placeBelow = natural <= below || below >= above;
  const maxHeight = Math.max(160, placeBelow ? below : above);
  const height = Math.min(natural, maxHeight);
  placement.value = placeBelow ? 'below' : 'above';
  scroll.style.maxHeight = `${maxHeight}px`;
  element.style.width = `${width}px`;
  element.style.left = `${left}px`;
  element.style.top = `${
    placeBelow
      ? rowBounds.bottom + POINTER_SIZE
      : Math.max(VIEWPORT_GAP, rowBounds.top - POINTER_SIZE - height)
  }px`;
  const pointer = triggerBounds.left + triggerBounds.width / 2 - left;
  element.style.setProperty(
    '--revision-pointer-left',
    `${Math.max(POINTER_SIZE * 3, Math.min(pointer, width - POINTER_SIZE * 3))}px`,
  );
}

// A different term or reloaded history invalidates any open comparison.
watch(
  () => [props.termId, props.revisions],
  () => {
    if (open.value) close();
  },
);
onBeforeUnmount(close);
</script>

<template>
  <ol class="business-term-history">
    <li
      v-for="revision in revisions"
      :key="revision.id"
      :class="{ 'business-term-history__row--active': activeId === revision.id }"
      @mouseenter="previewSoon(revision.id)"
      @mouseleave="leave"
    >
      <button
        :ref="(element) => registerTrigger(revision.id, element)"
        type="button"
        class="business-term-history__version"
        aria-haspopup="dialog"
        :aria-expanded="activeId === revision.id"
        :aria-controls="panelId"
        @focus="previewNow(revision.id)"
        @blur="leave"
        @click="toggle(revision.id)"
      >
        Version {{ revision.revision_number }}<span class="sr-only">, show revision changes</span>
      </button>
      <span>{{ revision.name }}</span>
      <span class="business-term-history__state">{{ revision.state }}</span>
      <time :datetime="revision.published_at ?? revision.created_at">{{
        formatDate(revision.published_at ?? revision.created_at)
      }}</time>
      <span v-if="revision.change_reason">{{ revision.change_reason }}</span>
    </li>
  </ol>
  <div
    :id="panelId"
    ref="panel"
    popover="manual"
    role="dialog"
    :aria-labelledby="headingId"
    :aria-modal="false"
    class="revision-comparison-popover"
    :class="`revision-comparison-popover--${placement}`"
    :data-pinned="pinned || undefined"
    @mouseenter="keepOpen"
    @mouseleave="leave"
    @pointerdown="pinCurrent"
  >
    <div ref="scroller" class="revision-comparison-popover__scroll" tabindex="-1">
      <BusinessTermRevisionComparison
        v-if="open"
        :comparison="comparison"
        :loading="loading"
        :error="error"
        :retrying="retrying"
        :pinned="pinned"
        :heading-id="headingId"
        @close="close"
        @retry="retry"
      />
    </div>
  </div>
</template>

<style scoped>
.business-term-history {
  display: grid;
  gap: var(--space-1);
  margin: 0;
  padding: 0;
  list-style: none;
}
.business-term-history li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
  margin: 0 calc(var(--space-3) * -1);
  padding: var(--space-1) var(--space-3);
  border-radius: var(--radius-md);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.business-term-history li.business-term-history__row--active {
  background: var(--entity-glossary-background);
}
.business-term-history__version {
  /* A compact inline target that still meets the minimum touch target size. */
  min-height: var(--space-6);
  padding: 0;
  border: 0;
  border-radius: var(--radius-sm);
  background: none;
  color: var(--fg-primary);
  font: inherit;
  font-weight: var(--font-weight-semibold);
  cursor: pointer;
}
.business-term-history__version:hover,
.business-term-history__version[aria-expanded='true'] {
  color: var(--entity-glossary-color);
  text-decoration: underline;
  text-underline-offset: 3px;
}
.business-term-history__version:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.business-term-history__state {
  text-transform: capitalize;
}

/* The card floats in the top layer so overflowing page containers never clip it. */
.revision-comparison-popover {
  position: fixed;
  inset: auto;
  margin: 0;
  padding: 0;
  overflow: visible;
  border: var(--border-width) solid
    color-mix(in srgb, var(--entity-glossary-color) 28%, var(--border-default));
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--typeahead-shadow);
}
.revision-comparison-popover::before {
  position: absolute;
  left: var(--revision-pointer-left, var(--space-7));
  width: calc(var(--space-3) + var(--space-1) / 2);
  height: calc(var(--space-3) + var(--space-1) / 2);
  border: inherit;
  background: inherit;
  content: '';
  transform: translateX(-50%) rotate(45deg);
}
.revision-comparison-popover--below::before {
  top: calc(var(--space-2) * -0.9);
  border-right: 0;
  border-bottom: 0;
}
.revision-comparison-popover--above::before {
  bottom: calc(var(--space-2) * -0.9);
  border-top: 0;
  border-left: 0;
}
.revision-comparison-popover--sheet {
  inset: auto var(--space-3) var(--space-3);
  width: auto;
}
.revision-comparison-popover--sheet::before {
  display: none;
}
.revision-comparison-popover__scroll {
  position: relative;
  max-height: calc(100vh - var(--space-6));
  padding: var(--space-6) var(--space-7) var(--space-5);
  overflow: auto;
  overscroll-behavior: contain;
  border-radius: inherit;
}
.revision-comparison-popover__scroll:focus {
  outline: none;
}
.revision-comparison-popover__scroll:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: calc(var(--focus-width) * -1);
}
.revision-comparison-popover--sheet .revision-comparison-popover__scroll {
  max-height: calc(100dvh - var(--space-9));
  padding: var(--space-5);
}
</style>

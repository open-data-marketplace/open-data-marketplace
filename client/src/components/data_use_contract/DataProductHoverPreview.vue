<script setup lang="ts">
import { ArrowRight, X } from '@lucide/vue';
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import type { DataUseContractOverviewDataProduct } from '../../services/generated/data_use_contract_overview_data_product';
import EntityIcon from '../shared/EntityIcon.vue';
import DataProductAssetOverview from './DataProductAssetOverview.vue';
import {
  activeDataProductPreviewId,
  createDataProductPreviewId,
} from './dataProductPreviewCoordinator';
import { DEFAULT_DESCRIPTION_WORD_LIMIT, truncateWords } from '../../utils/truncateWords';

const props = withDefaults(
  defineProps<{
    product: DataUseContractOverviewDataProduct;
    descriptionWordLimit?: number;
  }>(),
  { descriptionWordLimit: DEFAULT_DESCRIPTION_WORD_LIMIT },
);

const instanceId = createDataProductPreviewId();
const open = ref(false);
const trigger = ref<HTMLAnchorElement | null>(null);
const panel = ref<HTMLElement | null>(null);
const arrow = ref<HTMLElement | null>(null);
const above = ref(false);
const description = computed(() =>
  truncateWords(props.product.description, props.descriptionWordLimit),
);
let hoverTimer: ReturnType<typeof setTimeout> | undefined;
let closeTimer: ReturnType<typeof setTimeout> | undefined;
let resizeObserver: ResizeObserver | undefined;
let lastPointerType: string | null = null;
let suppressFocusOpen = false;

const detailsRoute = computed(() => `#products/${props.product.id}`);

function isInside(target: EventTarget | null): boolean {
  return (
    target instanceof Node &&
    (trigger.value?.contains(target) === true || panel.value?.contains(target) === true)
  );
}

function clearTimers() {
  clearTimeout(hoverTimer);
  clearTimeout(closeTimer);
}

function scheduleClose() {
  clearTimeout(closeTimer);
  closeTimer = setTimeout(() => closePreview(), 150);
}

function openPreview() {
  clearTimeout(closeTimer);
  activeDataProductPreviewId.value = instanceId;
  open.value = true;
}

function closePreview(restoreFocus = false) {
  clearTimers();
  open.value = false;
  if (activeDataProductPreviewId.value === instanceId) activeDataProductPreviewId.value = null;
  if (restoreFocus) {
    suppressFocusOpen = true;
    void nextTick(() => trigger.value?.focus());
  }
}

function triggerVisible(): boolean {
  const element = trigger.value;
  if (!element) return false;
  const rect = element.getBoundingClientRect();
  if (
    rect.bottom <= 0 ||
    rect.top >= window.innerHeight ||
    rect.right <= 0 ||
    rect.left >= window.innerWidth
  )
    return false;

  for (let ancestor = element.parentElement; ancestor; ancestor = ancestor.parentElement) {
    const style = window.getComputedStyle(ancestor);
    const box = ancestor.getBoundingClientRect();
    if (
      ['auto', 'scroll', 'hidden', 'clip'].includes(style.overflowX) &&
      (rect.right <= box.left || rect.left >= box.right)
    )
      return false;
    if (
      ['auto', 'scroll', 'hidden', 'clip'].includes(style.overflowY) &&
      (rect.bottom <= box.top || rect.top >= box.bottom)
    )
      return false;
  }
  return true;
}

function positionPanel() {
  const reference = trigger.value;
  const floating = panel.value;
  if (!open.value || !reference || !floating) return;
  if (!triggerVisible()) {
    closePreview();
    return;
  }

  const rect = reference.getBoundingClientRect();
  const gutter = 12;
  const gap = 10;
  const width = Math.min(360, window.innerWidth - gutter * 2);
  floating.style.width = `${width}px`;
  floating.style.maxHeight = `${Math.max(0, window.innerHeight - gutter * 2)}px`;

  const height = floating.getBoundingClientRect().height;
  const availableBelow = window.innerHeight - rect.bottom - gap - gutter;
  const availableAbove = rect.top - gap - gutter;
  above.value = availableBelow < height && availableAbove > availableBelow;
  const top = above.value
    ? Math.max(gutter, rect.top - height - gap)
    : Math.min(window.innerHeight - height - gutter, rect.bottom + gap);
  const left = Math.max(
    gutter,
    Math.min(rect.left + rect.width / 2 - width / 2, window.innerWidth - width - gutter),
  );
  floating.style.top = `${top}px`;
  floating.style.left = `${left}px`;
  if (arrow.value) {
    const arrowLeft = Math.max(16, Math.min(rect.left + rect.width / 2 - left, width - 16));
    arrow.value.style.left = `${arrowLeft}px`;
  }
}

function onTriggerPointerEnter(event: PointerEvent) {
  if (event.pointerType !== 'mouse') return;
  clearTimers();
  hoverTimer = setTimeout(openPreview, 250);
}

function onPointerLeave(event: PointerEvent) {
  clearTimeout(hoverTimer);
  if (isInside(event.relatedTarget)) return;
  scheduleClose();
}

function onPanelPointerEnter() {
  clearTimeout(closeTimer);
}

function onTriggerPointerDown(event: PointerEvent) {
  lastPointerType = event.pointerType;
}

function onTriggerClick(event: MouseEvent) {
  if (lastPointerType !== 'touch') return;
  event.preventDefault();
  openPreview();
}

function onTriggerFocus() {
  if (suppressFocusOpen) {
    suppressFocusOpen = false;
    return;
  }
  openPreview();
}

function onFocusOut(event: FocusEvent) {
  if (!isInside(event.relatedTarget)) closePreview();
}

function onPointerDownOutside(event: PointerEvent) {
  if (!isInside(event.target)) closePreview();
}

function onFocusOutside(event: FocusEvent) {
  if (!isInside(event.target)) closePreview();
}

function onKeydown(event: KeyboardEvent) {
  if (event.key !== 'Escape' || !open.value) return;
  event.preventDefault();
  closePreview(true);
}

watch(activeDataProductPreviewId, (activeId) => {
  if (activeId && activeId !== instanceId) closePreview();
});

watch(open, async (isOpen) => {
  resizeObserver?.disconnect();
  if (!isOpen) {
    document.removeEventListener('pointerdown', onPointerDownOutside);
    document.removeEventListener('focusin', onFocusOutside);
    document.removeEventListener('keydown', onKeydown);
    window.removeEventListener('resize', positionPanel);
    window.removeEventListener('scroll', positionPanel, true);
    return;
  }

  document.addEventListener('pointerdown', onPointerDownOutside);
  document.addEventListener('focusin', onFocusOutside);
  document.addEventListener('keydown', onKeydown);
  window.addEventListener('resize', positionPanel);
  window.addEventListener('scroll', positionPanel, true);
  await nextTick();
  positionPanel();
  if (typeof ResizeObserver !== 'undefined' && trigger.value && panel.value) {
    resizeObserver = new ResizeObserver(positionPanel);
    resizeObserver.observe(trigger.value);
    resizeObserver.observe(panel.value);
  }
});

onBeforeUnmount(() => {
  clearTimers();
  resizeObserver?.disconnect();
  document.removeEventListener('pointerdown', onPointerDownOutside);
  document.removeEventListener('focusin', onFocusOutside);
  document.removeEventListener('keydown', onKeydown);
  window.removeEventListener('resize', positionPanel);
  window.removeEventListener('scroll', positionPanel, true);
  if (activeDataProductPreviewId.value === instanceId) activeDataProductPreviewId.value = null;
});
</script>

<template>
  <span
    class="data-product-preview"
    :class="{ 'data-product-preview--open': open }"
    @pointerenter="onTriggerPointerEnter"
    @pointerleave="onPointerLeave"
    @focusout="onFocusOut"
  >
    <a
      ref="trigger"
      class="data-product-preview__trigger"
      :href="detailsRoute"
      :aria-expanded="open"
      aria-haspopup="dialog"
      :aria-controls="open ? instanceId : undefined"
      @focus="onTriggerFocus"
      @pointerdown="onTriggerPointerDown"
      @click="onTriggerClick"
    >
      {{ product.name }}
    </a>
    <Teleport to="body">
      <section
        v-if="open"
        :id="instanceId"
        ref="panel"
        class="data-product-preview__panel"
        :class="{ 'data-product-preview__panel--above': above }"
        role="dialog"
        :aria-label="`${product.name} preview`"
        @pointerenter="onPanelPointerEnter"
        @pointerleave="onPointerLeave"
      >
        <span ref="arrow" class="data-product-preview__arrow" aria-hidden="true"></span>
        <div class="data-product-preview__content">
          <header class="data-product-preview__header">
            <EntityIcon entity-type="data_product" size="md" variant="soft" />
            <h3 class="data-product-preview__title">{{ product.name }}</h3>
            <button
              class="data-product-preview__close"
              type="button"
              aria-label="Close data product preview"
              @click="closePreview(true)"
            >
              <X aria-hidden="true" />
            </button>
          </header>
          <p class="data-product-preview__description">
            {{ description || 'No description available.' }}
          </p>
          <DataProductAssetOverview :items="product.asset_overview" />
          <footer class="data-product-preview__footer">
            <a class="data-product-preview__link" :href="detailsRoute">
              View data product
              <ArrowRight aria-hidden="true" />
            </a>
          </footer>
        </div>
      </section>
    </Teleport>
  </span>
</template>

<style scoped>
.data-product-preview {
  position: relative;
  display: inline-flex;
  max-width: 100%;
  vertical-align: middle;
}
.data-product-preview.duc-chip {
  align-items: center;
}
.data-product-preview--open,
.data-product-preview:hover {
  /* Keep the product chip distinct from the table row in either theme. */
  border-color: var(--border-hover);
  background: var(--border-default);
  color: var(--link-color);
}
.data-product-preview__trigger {
  display: block;
  min-width: 0;
  max-width: 100%;
  overflow: hidden;
  color: inherit;
  cursor: pointer;
  text-decoration: none;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.data-product-preview__trigger:focus-visible,
.data-product-preview__close:focus-visible,
.data-product-preview__link:focus-visible {
  border-radius: var(--radius-sm);
  outline: 3px solid var(--focus-ring-soft);
  outline-offset: 2px;
}
.data-product-preview__panel {
  position: fixed;
  z-index: 60;
  color: var(--fg-primary);
}
/* Keep the placement arrow outside the content's scrollable area. */
.data-product-preview__content {
  box-sizing: border-box;
  max-height: inherit;
  overflow-y: auto;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);
}
.data-product-preview__arrow {
  position: absolute;
  z-index: 1;
  top: -7px;
  width: 12px;
  height: 12px;
  border-top: var(--border-width) solid var(--border-default);
  border-left: var(--border-width) solid var(--border-default);
  background: var(--bg-surface);
  transform: translateX(-50%) rotate(45deg);
}
.data-product-preview__panel--above .data-product-preview__arrow {
  top: auto;
  bottom: -7px;
  border-top: 0;
  border-right: var(--border-width) solid var(--border-default);
  border-bottom: var(--border-width) solid var(--border-default);
  border-left: 0;
}
.data-product-preview__header {
  display: grid;
  grid-template-columns: 32px minmax(0, 1fr) 28px;
  gap: var(--space-2);
  align-items: center;
}
.data-product-preview__header :deep(.entity-icon) {
  width: 32px;
  height: 32px;
  padding: 0;
  border-radius: var(--radius-sm);
}
.data-product-preview__title {
  min-width: 0;
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-small);
  font-weight: 700;
  line-height: 1.35;
  overflow-wrap: anywhere;
}
.data-product-preview__close {
  display: inline-grid;
  width: 28px;
  height: 28px;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-secondary);
  font: inherit;
  font-size: 1.25rem;
  cursor: pointer;
}
.data-product-preview__close:hover {
  background: var(--bg-subtle);
  color: var(--fg-primary);
}
.data-product-preview__close :deep(svg) {
  width: 17px;
  height: 17px;
}
.data-product-preview__description {
  margin: var(--space-3) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: 1.5;
  overflow-wrap: anywhere;
}
.data-product-preview__footer {
  padding-top: var(--space-3);
  margin-top: var(--space-2);
  border-top: 1px solid var(--border-subtle);
}
.data-product-preview__link {
  display: inline-flex;
  min-height: 32px;
  gap: var(--space-2);
  align-items: center;
  color: var(--link-color);
  font-size: var(--font-size-small);
  font-weight: 600;
  text-decoration: none;
}
.data-product-preview__link:hover {
  color: var(--link-hover);
  text-decoration: underline;
  text-underline-offset: 3px;
}
.data-product-preview__link :deep(svg) {
  width: 16px;
  height: 16px;
}
@media (max-width: 640px) {
  .data-product-preview__content {
    padding: var(--space-3);
  }
}
@media (prefers-reduced-motion: reduce) {
  .data-product-preview__trigger {
    transition: none;
  }
}
</style>

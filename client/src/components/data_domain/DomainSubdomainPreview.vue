<script setup lang="ts">
import { experienceEnabled } from '../../services/experienceState';
import {
  computed,
  nextTick,
  onBeforeUnmount,
  ref,
  useId,
  watch,
  type ComponentPublicInstance,
} from 'vue';
import type { Domain } from '../../services/domains';
import {
  getDataQualityDomainOverview,
  type DataQualityDomainOverviewItem,
} from '../../services/dataQuality';
import { listUseCases } from '../../services/useCases';
import { qualityScore, qualityStatus, qualityTone } from '../data_quality/qualityPresentation';
import DomainIconBadge from './DomainIconBadge.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import MarketplaceLoadingRows from '../shared/MarketplaceLoadingRows.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';

const props = defineProps<{
  domain: Domain;
  activeId: number | null;
  productCount?: number;
  termCount?: number;
}>();
const emit = defineEmits<{ open: []; close: [] }>();
const open = computed(() => props.activeId === props.domain.id);
const id = `domain-preview-${useId()}`;
const trigger = ref<HTMLAnchorElement | null>(null);
const panel = ref<HTMLElement | null>(null);
const teleportTarget = computed(
  () => trigger.value?.closest('.marketplace-app--workspace') ?? 'body',
);
const above = ref(true);
const panelStyle = ref<Record<string, string>>({});
const arrowStyle = ref<Record<string, string>>({});
const quality = ref<DataQualityDomainOverviewItem | null>(null);
const useCaseCount = ref<number>();
const loading = ref(false);
const error = ref('');
const scored = computed(
  () => quality.value?.score != null && quality.value.rag_status !== 'unknown',
);
const metrics = computed(() => [
  { icon: 'data_product' as const, count: props.productCount, noun: 'Data product' },
  { icon: 'use_case' as const, count: useCaseCount.value, noun: 'Use case' },
  { icon: 'business_term' as const, count: props.termCount, noun: 'Business term' },
]);
let openTimer: ReturnType<typeof setTimeout> | undefined;
let closeTimer: ReturnType<typeof setTimeout> | undefined;
let observer: ResizeObserver | undefined;
let suppressFocus = false;
let disposed = false;
let loaded = false;

function setTrigger(element: Element | ComponentPublicInstance | null) {
  trigger.value = element instanceof HTMLAnchorElement ? element : null;
}
function inside(target: EventTarget | null) {
  return (
    target instanceof Node && (trigger.value?.contains(target) || panel.value?.contains(target))
  );
}
function clearTimers() {
  clearTimeout(openTimer);
  clearTimeout(closeTimer);
}
function close(restoreFocus = false) {
  clearTimers();
  stopListening();
  if (open.value) emit('close');
  if (restoreFocus && trigger.value && document.activeElement !== trigger.value) {
    suppressFocus = true;
    trigger.value.focus();
  }
}
function show() {
  clearTimers();
  emit('open');
}
function enter(event: PointerEvent) {
  // Touch navigation must remain a single tap, even on hybrid devices.
  if (
    event.pointerType !== 'mouse' ||
    window.matchMedia?.('(hover: none), (pointer: coarse)').matches
  )
    return;
  clearTimers();
  openTimer = setTimeout(show, 150);
}
function leave(event: PointerEvent) {
  clearTimeout(openTimer);
  if (inside(event.relatedTarget)) return;
  clearTimeout(closeTimer);
  closeTimer = setTimeout(() => {
    if (!inside(document.activeElement)) close();
  }, 200);
}
function keepOpen() {
  clearTimeout(closeTimer);
}
function focus() {
  if (suppressFocus) {
    suppressFocus = false;
    return;
  }
  show();
}
function pointerDown(event: PointerEvent) {
  if (event.pointerType === 'touch') {
    close();
    suppressFocus = true;
  } else suppressFocus = false;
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
    close(true);
  }
}
function tabInto(event: KeyboardEvent) {
  // Teleport must not move the supplementary action out of the tile's keyboard sequence.
  if (open.value && event.key === 'Tab' && !event.shiftKey) {
    event.preventDefault();
    panel.value?.querySelector<HTMLElement>('button, a')?.focus();
  }
}
function tabOut(event: KeyboardEvent) {
  if (event.key !== 'Tab') return;
  if (event.shiftKey) {
    if (event.target === panel.value?.querySelector('button, a')) {
      event.preventDefault();
      trigger.value?.focus();
    }
    return;
  }
  if (event.target !== panel.value?.querySelector('a')) return;
  const links = [
    ...(trigger.value
      ?.closest('.domain-subdomains__grid')
      ?.querySelectorAll<HTMLAnchorElement>('a') ?? []),
  ];
  const next = links[links.findIndex((link) => link === trigger.value) + 1];
  if (next) {
    event.preventDefault();
    close();
    next.focus();
  }
}
const triggerProps = computed(() => ({
  ref: setTrigger,
  'aria-expanded': open.value,
  'aria-haspopup': 'dialog' as const,
  'aria-controls': open.value ? id : undefined,
  'aria-describedby': open.value ? `${id}-description` : undefined,
  onPointerenter: enter,
  onPointerleave: leave,
  onPointerdown: pointerDown,
  onFocus: focus,
  onFocusout: focusOut,
  onKeydown: tabInto,
}));

async function load() {
  // Only the active child loads richer data; successful and in-flight reads survive reopening.
  if (loaded || loading.value) return;
  if (panel.value?.contains(document.activeElement)) {
    panel.value.querySelector<HTMLAnchorElement>('a')?.focus();
  }
  loading.value = true;
  error.value = '';
  try {
    const [cases, rollup] = await Promise.all([
      listUseCases({
        search: '',
        sort: 'recent',
        offset: 0,
        limit: 1,
        domainIds: [String(props.domain.id)],
      }),
      experienceEnabled('quality_remediation_enabled') ? loadQuality() : Promise.resolve(null),
    ]);
    if (disposed) return;
    useCaseCount.value = cases.total;
    quality.value = rollup;
    loaded = true;
  } catch {
    if (!disposed) error.value = 'Preview information could not be loaded.';
  } finally {
    if (!disposed) loading.value = false;
  }
}
async function loadQuality() {
  // Match by identity, not a possibly shared name; retain the existing Domain quality rollup.
  for (let offset = 0; ; offset += 1000) {
    const page = await getDataQualityDomainOverview({
      search: props.domain.name,
      offset,
      limit: 1000,
    });
    const match = page.items.find((item) => item.domain_id === props.domain.id);
    if (match) return match;
    if (offset + page.items.length >= page.total) throw new Error('Domain quality unavailable');
  }
}
function position() {
  const element = panel.value;
  const anchor = trigger.value?.getBoundingClientRect();
  if (!element || !anchor || !open.value) return;
  if (
    anchor.bottom <= 0 ||
    anchor.top >= window.innerHeight ||
    anchor.right <= 0 ||
    anchor.left >= window.innerWidth
  ) {
    close();
    return;
  }
  // Follow the application's fixed, teleported preview pattern; keep the sidebar unobstructed.
  const styles = getComputedStyle(element);
  const gutter = parseFloat(styles.getPropertyValue('--space-4'));
  const gap = parseFloat(styles.getPropertyValue('--space-3'));
  const width = element.getBoundingClientRect().width;
  const bounds = trigger.value?.closest('.domain-subdomains')?.getBoundingClientRect();
  const withinPanel = bounds && bounds.width >= width;
  const leftEdge = Math.max(gutter, withinPanel ? bounds.left : gutter);
  const rightEdge = Math.min(
    window.innerWidth - gutter,
    withinPanel ? bounds.right : window.innerWidth - gutter,
  );
  const left = Math.max(
    leftEdge,
    Math.min(anchor.left + anchor.width / 2 - width / 2, rightEdge - width),
  );
  const height = (element.firstElementChild?.scrollHeight ?? 0) + 2;
  const spaceAbove = Math.max(0, anchor.top - gutter - gap);
  const spaceBelow = Math.max(0, window.innerHeight - anchor.bottom - gutter - gap);
  above.value = height <= spaceAbove || spaceAbove >= spaceBelow;
  const maxHeight = above.value ? spaceAbove : spaceBelow;
  panelStyle.value = {
    left: `${left}px`,
    top: `${above.value ? anchor.top - gap - Math.min(height, maxHeight) : anchor.bottom + gap}px`,
    maxHeight: `${maxHeight}px`,
  };
  arrowStyle.value = {
    left: `${Math.max(gutter, Math.min(width - gutter, anchor.left + anchor.width / 2 - left))}px`,
  };
}
function stopListening() {
  observer?.disconnect();
  document.removeEventListener('pointerdown', outside);
  document.removeEventListener('focusin', outside);
  document.removeEventListener('keydown', escape);
  window.removeEventListener('resize', position);
  window.removeEventListener('scroll', position, true);
}
watch(
  () => props.activeId,
  (active) => {
    if (active !== props.domain.id) clearTimers();
  },
);
watch(open, async (value) => {
  clearTimers();
  stopListening();
  if (!value) return;
  void load();
  await nextTick();
  if (!open.value || disposed) return;
  position();
  document.addEventListener('pointerdown', outside);
  document.addEventListener('focusin', outside);
  document.addEventListener('keydown', escape);
  window.addEventListener('resize', position);
  window.addEventListener('scroll', position, true);
  if (typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(position);
    if (panel.value) observer.observe(panel.value);
    if (trigger.value) observer.observe(trigger.value);
  }
});
onBeforeUnmount(() => {
  disposed = true;
  clearTimers();
  stopListening();
});
</script>

<template>
  <slot :trigger-props="triggerProps" :open="open" />
  <Teleport :to="teleportTarget">
    <section
      v-if="open"
      :id="id"
      ref="panel"
      class="domain-preview"
      :class="{ 'domain-preview--above': above }"
      :style="panelStyle"
      role="dialog"
      :aria-label="`${domain.name} domain preview`"
      @pointerenter="keepOpen"
      @pointerleave="leave"
      @focusout="focusOut"
      @keydown="tabOut"
    >
      <div class="domain-preview__body">
        <header class="domain-preview__header">
          <DomainIconBadge size="medium" />
          <div>
            <h3>{{ domain.name }}</h3>
            <p :id="`${id}-description`">
              {{ domain.description.trim() || 'No description available.' }}
            </p>
          </div>
        </header>
        <MarketplaceLoadingRows
          v-if="loading"
          class="domain-preview__loading"
          label="Loading domain preview..."
          :rows="2"
          compact
        />
        <template v-else>
          <p v-if="error" class="domain-preview__error" role="alert">
            {{ error }} <button type="button" class="text-link" @click="load">Retry</button>
          </p>
          <section
            v-if="experienceEnabled('quality_remediation_enabled')"
            class="domain-preview__quality"
            :class="`domain-preview__quality--${quality?.rag_status ?? 'unknown'}`"
            aria-label="Data quality summary"
          >
            <span>Data quality</span>
            <progress
              v-if="scored"
              :value="Number(quality?.score)"
              max="100"
              :aria-label="`Data quality: ${qualityScore(quality?.score)}`"
            />
            <span v-else class="domain-preview__track" aria-hidden="true" />
            <strong v-if="scored">{{ qualityScore(quality?.score) }}</strong>
            <MarketplaceStatusBadge
              :label="error ? 'Unavailable' : qualityStatus(quality?.rag_status)"
              :tone="qualityTone(quality?.rag_status)"
            />
            <small v-if="quality"
              >{{ quality.assessed_assets }}/{{ quality.total_assets }} assets assessed</small
            >
          </section>
          <dl class="domain-preview__metrics">
            <div v-for="metric in metrics" :key="metric.icon">
              <dd>
                <EntityIcon :entity-type="metric.icon" size="sm" /><strong>{{
                  metric.count?.toLocaleString() ?? '—'
                }}</strong>
              </dd>
              <dt>{{ metric.noun }}{{ metric.count === 1 ? '' : 's' }}</dt>
            </div>
          </dl>
        </template>
        <footer class="domain-preview__footer">
          <a :href="`#domains/${domain.id}`" @click="close()">
            View details <MarketplaceIcon name="arrow" aria-hidden="true" />
          </a>
        </footer>
      </div>
      <span class="domain-preview__caret" :style="arrowStyle" aria-hidden="true" />
    </section>
  </Teleport>
</template>

<style scoped>
.domain-preview {
  position: fixed;
  z-index: 60;
  width: min(24rem, calc(100vw - var(--space-6)));
  color: var(--fg-primary);
  animation: domain-preview-in 100ms ease;
}
.domain-preview__body {
  max-height: inherit;
  overflow-y: auto;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  box-shadow: var(--navigation-panel-shadow);
}
.domain-preview__header {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: var(--space-3);
  padding: var(--space-4);
}
.domain-preview__header h3 {
  margin: 0 0 var(--space-2);
  color: var(--fg-heading);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
  overflow-wrap: anywhere;
}
.domain-preview__header p {
  display: -webkit-box;
  min-height: calc(3 * var(--font-size-caption) * var(--line-height-body));
  overflow: hidden;
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
  overflow-wrap: anywhere;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
}
.domain-preview__quality {
  display: grid;
  grid-template-columns: auto minmax(var(--space-8), 1fr) auto;
  align-items: center;
  gap: var(--space-2);
  min-height: var(--space-9);
  padding: var(--space-3) var(--space-4);
  border-block: var(--border-width) solid var(--border-default);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  --preview-quality-color: var(--fg-secondary);
}
.domain-preview__quality:has(progress) {
  grid-template-columns: auto minmax(var(--space-8), 1fr) auto auto;
}
.domain-preview__quality--green {
  --preview-quality-color: var(--status-success);
}
.domain-preview__quality--amber {
  --preview-quality-color: var(--status-warning);
}
.domain-preview__quality--red {
  --preview-quality-color: var(--status-danger);
}
.domain-preview__quality progress,
.domain-preview__track {
  width: 100%;
  height: var(--space-2);
  overflow: hidden;
  border: 0;
  border-radius: var(--radius-pill);
  background: var(--border-default);
  appearance: none;
}
.domain-preview__quality progress::-webkit-progress-bar {
  background: var(--border-default);
}
.domain-preview__quality progress::-webkit-progress-value {
  border-radius: var(--radius-pill);
  background: var(--preview-quality-color);
}
.domain-preview__quality progress::-moz-progress-bar {
  border-radius: var(--radius-pill);
  background: var(--preview-quality-color);
}
.domain-preview__quality strong {
  color: var(--fg-heading);
}
.domain-preview__quality small {
  grid-column: 2 / -1;
  text-align: right;
}
.domain-preview__metrics {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-3);
  margin: 0;
  padding: var(--space-4);
}
.domain-preview__metrics dd {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: 0 0 var(--space-2);
  color: var(--fg-heading);
}
.domain-preview__metrics dt {
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.domain-preview__footer {
  display: flex;
  justify-content: flex-end;
  padding: var(--space-3) var(--space-4);
  border-top: var(--border-width) solid var(--border-default);
}
.domain-preview__footer a {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--link-color);
  font-size: var(--font-size-small);
  text-decoration: none;
}
.domain-preview__footer a:hover {
  text-decoration: underline;
}
.domain-preview__footer svg {
  width: var(--entity-icon-sm);
  height: var(--entity-icon-sm);
}
.domain-preview__loading {
  min-height: calc(var(--space-9) + var(--space-10));
  padding: var(--space-3) var(--space-4);
  font-size: var(--font-size-small);
}
.domain-preview__error {
  margin: 0;
  padding: var(--space-3) var(--space-4);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.domain-preview__caret {
  position: absolute;
  top: calc(var(--space-2) / -2);
  width: var(--space-2);
  height: var(--space-2);
  border-top: var(--border-width) solid var(--border-default);
  border-left: var(--border-width) solid var(--border-default);
  background: var(--bg-surface);
  transform: translateX(-50%) rotate(45deg);
}
.domain-preview--above .domain-preview__caret {
  top: auto;
  bottom: calc(var(--space-2) / -2);
  transform: translateX(-50%) rotate(225deg);
}
@keyframes domain-preview-in {
  from {
    opacity: 0;
  }
}
@media (prefers-reduced-motion: reduce) {
  .domain-preview {
    animation: none;
  }
}
</style>

<script setup lang="ts">
import { AlertTriangle, BadgeCheck, CircleAlert } from '@lucide/vue';
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue';
import {
  getDataQualityScoreDetails,
  type DataQualityOverviewItem,
  type DataQualityScoreDetails,
} from '../../services/dataQuality';
import MarketplaceLoadingRows from '../shared/MarketplaceLoadingRows.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import {
  qualityDate,
  qualityMeasurement,
  qualityThreshold,
  qualityStructuredValue,
  qualityScore,
  qualityStatus,
  qualityTone,
} from './qualityPresentation';

const props = defineProps<{ item: DataQualityOverviewItem; open: boolean }>();
const emit = defineEmits<{ 'update:open': [value: boolean] }>();
const trigger = ref<HTMLButtonElement | null>(null);
const panel = ref<HTMLElement | null>(null);
// Score snapshots are replaced as a whole. Leave nested measurement JSON untouched.
const details = shallowRef<DataQualityScoreDetails | null>(null);
const loading = ref(false);
const error = ref('');
const placement = ref('above');
const panelStyle = ref<Record<string, string>>({});
const arrowStyle = ref<Record<string, string>>({});
const panelId = computed(() => `quality-score-${props.item.asset.id}`);
const summary = computed(
  () =>
    details.value ?? {
      ...props.item,
      total_checks: props.item.active_checks,
      latest_execution_at: props.item.last_execution_at,
    },
);
const evaluated = computed(
  () => summary.value.passed_checks + summary.value.warned_checks + summary.value.failed_checks,
);
let openTimer: ReturnType<typeof setTimeout> | undefined;
let closeTimer: ReturnType<typeof setTimeout> | undefined;
let observer: ResizeObserver | undefined;
let sequence = 0;
let loadedAt = 0;
let disposed = false;
let loadingAssetId: number | null = null;

function cancelTimers() {
  clearTimeout(openTimer);
  clearTimeout(closeTimer);
}
function close(restoreFocus = false) {
  cancelTimers();
  emit('update:open', false);
  if (restoreFocus) trigger.value?.focus();
}
function enter(event: PointerEvent) {
  clearTimeout(closeTimer);
  if (event.pointerType === 'touch' || props.open) return;
  clearTimeout(openTimer);
  openTimer = setTimeout(() => emit('update:open', true), 200);
}
function keepOpen() {
  clearTimeout(closeTimer);
}
function leave() {
  clearTimeout(openTimer);
  clearTimeout(closeTimer);
  if (!props.open) return;
  closeTimer = setTimeout(() => {
    if (!inside(document.activeElement)) close();
  }, 150);
}
function inside(target: EventTarget | null) {
  return (
    target instanceof Node && (trigger.value?.contains(target) || panel.value?.contains(target))
  );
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
function focusOut(event: FocusEvent) {
  if (event.relatedTarget && !inside(event.relatedTarget)) close();
}
async function toggle() {
  cancelTimers();
  if (props.open) close();
  else {
    emit('update:open', true);
    await nextTick();
    panel.value?.focus();
  }
}
function tabInto(event: KeyboardEvent) {
  if (props.open && !event.shiftKey) {
    event.preventDefault();
    panel.value?.querySelector<HTMLAnchorElement>('a')?.focus();
  }
}
function position() {
  const badge = trigger.value?.getBoundingClientRect();
  const element = panel.value;
  if (!badge || !element || !props.open) return;
  if (
    badge.bottom < 0 ||
    badge.top > window.innerHeight ||
    badge.right < 0 ||
    badge.left > window.innerWidth
  ) {
    close();
    return;
  }
  // Follow the existing teleported dropdown pattern; clamp and flip without moving the table.
  const padding = 16;
  const gap = 10;
  const width = Math.min(460, window.innerWidth - padding * 2);
  element.style.width = `${width}px`;
  const above = Math.max(0, badge.top - padding - gap);
  const below = Math.max(0, window.innerHeight - badge.bottom - padding - gap);
  const height =
    (element.querySelector('.dq-score-popover__body')?.scrollHeight ?? element.scrollHeight) + 2;
  const up = height <= above || (height > below && above > below);
  const maxHeight = up ? above : below;
  const actualHeight = Math.min(height, maxHeight);
  const left = Math.max(
    padding,
    Math.min(badge.left + badge.width / 2 - width / 2, window.innerWidth - width - padding),
  );
  placement.value = up ? 'above' : 'below';
  panelStyle.value = {
    width: `${width}px`,
    maxHeight: `${maxHeight}px`,
    left: `${left}px`,
    top: `${Math.max(padding, up ? badge.top - gap - actualHeight : badge.bottom + gap)}px`,
  };
  arrowStyle.value = {
    left: `${Math.max(16, Math.min(width - 16, badge.left + badge.width / 2 - left))}px`,
  };
}
async function load(force = false) {
  if (!force && details.value && Date.now() - loadedAt < 30_000) return;
  if (!force && loading.value && loadingAssetId === props.item.asset.id) return;
  const request = ++sequence;
  const assetId = props.item.asset.id;
  // Retry replaces its button with a skeleton; keep keyboard focus inside the non-modal panel.
  if (force && panel.value?.contains(document.activeElement)) panel.value.focus();
  loading.value = true;
  loadingAssetId = assetId;
  error.value = '';
  try {
    const result = await getDataQualityScoreDetails(assetId);
    if (!disposed && request === sequence && assetId === props.item.asset.id) {
      details.value = result;
      loadedAt = Date.now();
    }
  } catch {
    if (!disposed && request === sequence) error.value = 'Check details could not be loaded.';
  } finally {
    if (!disposed && request === sequence) {
      loading.value = false;
      await nextTick();
      position();
    }
  }
}
function stopListening() {
  observer?.disconnect();
  document.removeEventListener('pointerdown', outside);
  document.removeEventListener('keydown', escape);
  window.removeEventListener('resize', position);
  window.removeEventListener('scroll', position, true);
}
watch(
  () => props.open,
  async (open) => {
    cancelTimers();
    stopListening();
    if (!open) return;
    void load();
    await nextTick();
    if (!props.open || disposed) return;
    position();
    document.addEventListener('pointerdown', outside);
    document.addEventListener('keydown', escape);
    window.addEventListener('resize', position);
    window.addEventListener('scroll', position, true);
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(position);
      if (panel.value) observer.observe(panel.value);
      if (trigger.value) observer.observe(trigger.value);
    }
  },
  { immediate: true },
);
watch(
  () => props.item,
  () => {
    // Replacing an inventory row invalidates its short-lived, component-local evidence cache.
    sequence += 1;
    details.value = null;
    loadedAt = 0;
    loadingAssetId = null;
    if (props.open) void load();
  },
);
onBeforeUnmount(() => {
  disposed = true;
  sequence += 1;
  cancelTimers();
  stopListening();
});
</script>
<template>
  <button
    ref="trigger"
    type="button"
    class="dq-score-trigger"
    :aria-label="`Explain data quality for ${item.asset.name}: ${qualityScore(item.score)}`"
    :aria-expanded="open"
    :aria-controls="open ? panelId : undefined"
    aria-haspopup="dialog"
    @pointerenter="enter"
    @pointerleave="leave"
    @click="toggle"
    @keydown.tab="tabInto"
    @focusout="focusOut"
  >
    <MarketplaceStatusBadge
      :label="
        item.score === null || item.rag_status === 'unknown'
          ? 'Not assessed'
          : qualityScore(item.score)
      "
      :tone="qualityTone(item.rag_status)"
      with-indicator
    />
  </button>
  <Teleport to="body">
    <section
      v-if="open"
      :id="panelId"
      ref="panel"
      class="dq-score-popover"
      :data-placement="placement"
      :style="panelStyle"
      role="dialog"
      :aria-labelledby="`${panelId}-title`"
      :aria-describedby="`${panelId}-summary`"
      tabindex="-1"
      @pointerenter="keepOpen"
      @pointerleave="leave"
      @focusout="focusOut"
    >
      <span class="dq-score-popover__arrow" :style="arrowStyle" aria-hidden="true" />
      <div class="dq-score-popover__body">
        <header class="dq-score-popover__header">
          <div>
            <h3 :id="`${panelId}-title`">Data quality · {{ item.asset.name }}</h3>
            <p :id="`${panelId}-summary`">
              {{ evaluated }} of {{ summary.total_checks }} checks evaluated ·
              {{ qualityScore(summary.coverage) }} coverage
            </p>
          </div>
          <MarketplaceStatusBadge
            :label="
              summary.score === null
                ? 'Not assessed'
                : `${qualityScore(summary.score)} · ${qualityStatus(summary.rag_status)}`
            "
            :tone="qualityTone(summary.rag_status)"
            with-indicator
          />
        </header>
        <div
          v-if="summary.score !== null"
          class="dq-score-popover__progress"
          :data-rag="summary.rag_status"
          role="progressbar"
          aria-label="Data quality score"
          aria-valuemin="0"
          aria-valuemax="100"
          :aria-valuenow="Number(summary.score)"
        >
          <span :style="{ width: `${Number(summary.score)}%` }" />
        </div>
        <div class="dq-score-popover__metrics">
          <span
            ><BadgeCheck class="dq-score-popover__pass" aria-hidden="true" /><strong>{{
              summary.passed_checks
            }}</strong>
            Passed</span
          >
          <span
            ><AlertTriangle class="dq-score-popover__warn" aria-hidden="true" /><strong>{{
              summary.warned_checks
            }}</strong>
            Warnings</span
          >
          <span
            ><CircleAlert class="dq-score-popover__fail" aria-hidden="true" /><strong>{{
              summary.failed_checks
            }}</strong>
            Failed</span
          >
        </div>
        <p v-if="summary.error_checks" class="dq-score-popover__muted">
          {{ summary.error_checks }} technical execution errors, separate from failed checks.
        </p>
        <h4>Checks behind this score</h4>
        <MarketplaceLoadingRows
          v-if="loading"
          label="Loading current check results…"
          :rows="3"
          compact
        />
        <div v-else-if="error" role="alert" class="dq-score-popover__feedback">
          {{ error }} <button class="text-link" type="button" @click="load(true)">Retry</button>
        </div>
        <template v-else-if="details">
          <p v-if="!details.total_checks">No Data Quality Checks configured.</p>
          <template v-else>
            <p v-if="details.score === null" class="dq-score-popover__muted">
              No current Data Quality assessment available.
            </p>
            <ul class="dq-score-popover__checks" aria-label="Checks behind this score">
              <li v-for="check in details.checks" :key="check.id">
                <MarketplaceStatusBadge
                  :label="qualityStatus(check.outcome)"
                  :tone="qualityTone(check.outcome)"
                  with-indicator
                />
                <span
                  class="dq-score-popover__name"
                  :title="`Weight ${check.weight} · ${check.severity} severity${check.result?.message ? ` · ${check.result.message}` : ''}`"
                  >{{ check.name }}</span
                >
                <span
                  class="dq-score-popover__measurement"
                  :title="check.result?.message ?? undefined"
                >
                  {{ qualityMeasurement(check.result) }}
                  <small v-if="check.result?.threshold_json != null">{{
                    qualityThreshold(check.result.threshold_json)
                  }}</small>
                  <small
                    v-if="
                      check.result?.measured_value == null &&
                      check.result?.measured_value_json != null
                    "
                    >{{ qualityStructuredValue(check.result.measured_value_json) }}</small
                  >
                </span>
              </li>
            </ul>
            <p v-if="details.total_checks > details.checks.length" class="dq-score-popover__muted">
              + {{ details.total_checks - details.checks.length }} more checks
            </p>
          </template>
        </template>
        <footer>
          <span>Last checked {{ qualityDate(summary.latest_execution_at) }}</span>
          <a :href="`#assets/${item.asset.id}?tab=data-quality`" @click="close()"
            >View all checks →</a
          >
        </footer>
      </div>
    </section>
  </Teleport>
</template>
<style scoped>
.dq-score-trigger {
  display: inline-flex;
  min-height: 0;
  min-width: 0;
  align-items: center;
  padding: 0;
  border: 0;
  border-radius: var(--radius-pill);
  background: none;
  color: inherit;
  cursor: pointer;
  font: inherit;
}
.dq-score-trigger:hover {
  box-shadow: var(--shadow-xs);
}
.dq-score-popover {
  position: fixed;
  z-index: var(--breadcrumb-menu-layer);
  box-sizing: border-box;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  box-shadow: var(--navigation-panel-shadow);
  color: var(--fg-primary);
}
.dq-score-popover__body {
  max-height: inherit;
  overflow: auto;
  padding: var(--space-4);
  border-radius: inherit;
}
.dq-score-popover__arrow {
  position: absolute;
  bottom: calc(-1 * var(--space-1));
  width: var(--space-2);
  height: var(--space-2);
  border-right: var(--border-width) solid var(--border-default);
  border-bottom: var(--border-width) solid var(--border-default);
  background: var(--bg-surface);
  transform: translateX(-50%) rotate(45deg);
}
.dq-score-popover[data-placement='below'] .dq-score-popover__arrow {
  top: calc(-1 * var(--space-1));
  bottom: auto;
  transform: translateX(-50%) rotate(225deg);
}
.dq-score-popover__header {
  display: flex;
  align-items: start;
  justify-content: space-between;
  gap: var(--space-3);
}
.dq-score-popover h3 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-small);
  font-weight: 700;
  overflow-wrap: anywhere;
}
.dq-score-popover p,
.dq-score-popover footer {
  margin: var(--space-1) 0 0;
  font-size: var(--font-size-badge);
}
.dq-score-popover__header p,
.dq-score-popover__muted,
.dq-score-popover footer {
  color: var(--fg-secondary);
}
.dq-score-popover__progress {
  height: var(--space-2);
  overflow: hidden;
  margin-block: var(--space-4);
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
}
.dq-score-popover__progress span {
  display: block;
  height: 100%;
  background: var(--fg-muted);
}
.dq-score-popover__progress[data-rag='green'] span {
  background: var(--status-success);
}
.dq-score-popover__progress[data-rag='amber'] span {
  background: var(--status-warning);
}
.dq-score-popover__progress[data-rag='red'] span {
  background: var(--status-danger);
}
.dq-score-popover__metrics {
  display: flex;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-block: var(--space-3);
}
.dq-score-popover__metrics > span {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.dq-score-popover__metrics strong {
  color: var(--fg-heading);
}
.dq-score-popover__metrics svg {
  box-sizing: content-box;
  width: var(--space-4);
  height: var(--space-4);
  padding: var(--space-1);
  border-radius: var(--radius-sm);
}
.dq-score-popover__pass {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.dq-score-popover__warn {
  background: var(--status-warning-bg);
  color: var(--status-warning);
}
.dq-score-popover__fail {
  background: var(--status-danger-bg);
  color: var(--status-danger);
}
.dq-score-popover h4 {
  margin: var(--space-4) 0 var(--space-2);
  color: var(--fg-heading);
  font-size: var(--font-size-caption);
}
.dq-score-popover__checks {
  padding: 0;
  margin: 0;
  overflow: hidden;
  border: var(--border-width) solid var(--border-subtle);
  border-radius: var(--radius-md);
  list-style: none;
}
.dq-score-popover__checks li {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) minmax(0, 1fr);
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2);
  font-size: var(--font-size-badge);
}
.dq-score-popover__checks li + li {
  border-top: var(--border-width) solid var(--border-subtle);
}
.dq-score-popover__name {
  overflow-wrap: anywhere;
}
.dq-score-popover__measurement {
  display: -webkit-box;
  overflow: hidden;
  color: var(--fg-secondary);
  text-align: right;
  overflow-wrap: anywhere;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
}
.dq-score-popover__measurement small {
  display: block;
  font-size: inherit;
}
.dq-score-popover footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-top: var(--space-4);
}
.dq-score-popover footer a {
  color: var(--link-color);
  font-weight: 600;
  text-decoration: none;
  white-space: nowrap;
}
.dq-score-popover footer a:hover {
  text-decoration: underline;
}
.dq-score-popover__feedback {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
@media (max-width: 480px) {
  .dq-score-popover__header {
    flex-wrap: wrap;
  }
}
</style>

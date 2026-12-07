<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, useId, watch } from 'vue';
import { AlertTriangle, ArrowRight, BadgeCheck, Clock3, X } from '@lucide/vue';
import {
  getAssetQualityChecks,
  type DataQualityCheckRead,
  type DataQualityDatasetRead,
} from '../../services/dataQuality';
import MarketplaceLoadingRows from '../shared/MarketplaceLoadingRows.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import { anchoredPanel } from '../shared/anchoredPanel';
import { qualityDate } from './qualityPresentation';

const props = defineProps<{ item: DataQualityDatasetRead; open: boolean }>();
const emit = defineEmits<{
  'update:open': [open: boolean];
  select: [check: DataQualityCheckRead];
}>();
type Status = 'pass' | 'warn' | 'fail' | 'not_assessed';
const root = ref<HTMLElement | null>(null);
const trigger = ref<HTMLButtonElement | null>(null);
const panel = ref<HTMLElement | null>(null);
const panelId = useId();
const selected = ref<Status>('pass');
const pinned = ref(false);
const loading = ref(false);
const error = ref('');
const items = ref<DataQualityCheckRead[]>([]);
const panelStyle = ref<Record<string, string>>({ visibility: 'hidden' });
const arrowStyle = ref<Record<string, string>>({});
const placement = ref('below');
const statuses = computed(() => [
  {
    key: 'pass' as const,
    label: 'passed',
    heading: 'Passed checks',
    count: props.item.passed_checks,
    icon: BadgeCheck,
    tone: 'success' as const,
  },
  {
    key: 'warn' as const,
    label: 'warning',
    heading: 'Warning checks',
    count: props.item.warned_checks,
    icon: AlertTriangle,
    tone: 'warning' as const,
  },
  {
    key: 'fail' as const,
    label: 'failed',
    heading: 'Failed checks',
    count: props.item.failed_checks,
    icon: X,
    tone: 'danger' as const,
  },
  {
    key: 'not_assessed' as const,
    label: 'not assessed',
    heading: 'Not assessed checks',
    count: props.item.error_checks + props.item.missing_checks,
    icon: Clock3,
    tone: 'neutral' as const,
  },
]);
const current = computed(() => statuses.value.find((status) => status.key === selected.value)!);
const cache = new Map<Status, { items: DataQualityCheckRead[]; at: number }>();
let openTimer: ReturnType<typeof setTimeout> | undefined;
let closeTimer: ReturnType<typeof setTimeout> | undefined;
let observer: ResizeObserver | undefined;
let sequence = 0;
let loadingStatus: Status | null = null;
let restoringFocus = false;
let suppressDetailReturn = false;
let disposed = false;

function inside(target: EventTarget | null) {
  return target instanceof Node && (root.value?.contains(target) || panel.value?.contains(target));
}
function cancelTimers() {
  clearTimeout(openTimer);
  clearTimeout(closeTimer);
}
function close(restore = false) {
  cancelTimers();
  pinned.value = false;
  emit('update:open', false);
  if (restore) {
    restoringFocus = true;
    trigger.value?.focus();
    restoringFocus = false;
  }
}
function openAt(status: Status, element: HTMLButtonElement) {
  if (selected.value !== status) pinned.value = false;
  trigger.value = element;
  selected.value = status;
  emit('update:open', true);
}
function show(status: Status, event: Event) {
  if (restoringFocus || !(event.currentTarget instanceof HTMLButtonElement)) return;
  if (event instanceof FocusEvent && suppressDetailReturn) {
    suppressDetailReturn = false;
    return;
  }
  cancelTimers();
  openAt(status, event.currentTarget);
}
function enter(status: Status, event: PointerEvent) {
  suppressDetailReturn = false;
  clearTimeout(closeTimer);
  if (event.pointerType === 'touch') return;
  const element = event.currentTarget;
  clearTimeout(openTimer);
  // A short intent delay avoids opening panels while the pointer crosses inventory rows.
  openTimer = setTimeout(() => {
    if (!(element instanceof HTMLButtonElement)) return;
    openAt(status, element);
  }, 180);
}
function keepOpen() {
  clearTimeout(closeTimer);
}
function leave() {
  clearTimeout(openTimer);
  clearTimeout(closeTimer);
  // The badge and teleported panel remain one interaction across their small gap.
  closeTimer = setTimeout(() => {
    if (!pinned.value && !inside(document.activeElement)) close();
  }, 200);
}
async function toggle(status: Status, event: MouseEvent) {
  if (props.open && pinned.value && selected.value === status) return close(true);
  show(status, event);
  pinned.value = true;
  await nextTick();
  panel.value?.focus();
}
function focusOut(event: FocusEvent) {
  if (!inside(event.relatedTarget)) close();
}
function outside(event: Event) {
  if (!inside(event.target)) close();
}
function escape(event: KeyboardEvent) {
  if (event.key !== 'Escape') return;
  event.preventDefault();
  event.stopPropagation();
  close(true);
}
function tabInto(event: KeyboardEvent) {
  if (!props.open || event.shiftKey) return;
  event.preventDefault();
  (panel.value?.querySelector<HTMLElement>('button, a') ?? panel.value)?.focus();
}
function tabOut(event: KeyboardEvent) {
  if (!trigger.value) return;
  const controls = panel.value?.querySelectorAll<HTMLElement>('button, a');
  if (!controls?.length) return;
  // Teleport changes DOM order; retain the Dataset row's logical keyboard path.
  if (event.shiftKey && document.activeElement === controls[0]) {
    event.preventDefault();
    trigger.value?.focus();
  } else if (!event.shiftKey && document.activeElement === controls[controls.length - 1]) {
    event.preventDefault();
    const badges = Array.from(root.value?.querySelectorAll<HTMLButtonElement>('button') ?? []);
    const next =
      badges[badges.indexOf(trigger.value) + 1] ??
      root.value?.closest('tr')?.querySelector<HTMLButtonElement>('td:last-child button');
    close(!next);
    next?.focus();
  }
}
function position() {
  const anchor = trigger.value?.getBoundingClientRect();
  const element = panel.value;
  if (!anchor || !element || !props.open) return;
  if (anchor.bottom < 0 || anchor.top > innerHeight || anchor.right < 0 || anchor.left > innerWidth)
    return close();
  const styles = getComputedStyle(element);
  const margin = parseFloat(styles.getPropertyValue('--space-4'));
  const gap = parseFloat(styles.getPropertyValue('--space-2'));
  const width = Math.min(460, innerWidth - margin * 2);
  element.style.width = `${width}px`;
  const header = element.querySelector('header')?.getBoundingClientRect().height ?? 0;
  const footer = element.querySelector('footer')?.getBoundingClientRect().height ?? 0;
  const body = element.querySelector('.dataset-check-popover__list')?.scrollHeight ?? 0;
  const placed = anchoredPanel(
    anchor,
    width,
    Math.min(560, header + body + footer + 2),
    margin,
    gap,
    true,
  );
  placement.value = placed.placement;
  panelStyle.value = {
    ...placed.style,
    width: `${width}px`,
    maxHeight: `${Math.min(560, parseFloat(placed.style.maxHeight))}px`,
  };
  arrowStyle.value = placed.arrow;
}
async function load(force = false) {
  const status = selected.value;
  const known = cache.get(status);
  if (!force && known && Date.now() - known.at < 30_000) {
    sequence++;
    loadingStatus = status;
    items.value = known.items;
    error.value = '';
    loading.value = false;
    return;
  }
  if (!force && loading.value && loadingStatus === status) return;
  const request = ++sequence;
  loadingStatus = status;
  loading.value = true;
  error.value = '';
  items.value = [];
  if (force && panel.value?.contains(document.activeElement)) panel.value.focus();
  try {
    // Not assessed includes technical errors as well as missing/stale evidence.
    const outcomes: NonNullable<DataQualityCheckRead['current_outcome']>[] =
      status === 'not_assessed' ? ['error', 'not_evaluated'] : [status];
    const pages = await Promise.all(
      outcomes.map((outcome) =>
        getAssetQualityChecks(props.item.id, { offset: 0, includeDescendants: true, outcome }),
      ),
    );
    if (disposed || request !== sequence) return;
    const results = [
      ...new Map(
        pages
          .flatMap((page) => page.items)
          .filter((check) => outcomes.includes(check.current_outcome ?? 'not_evaluated'))
          .map((check) => [check.id, check]),
      ).values(),
    ]
      .sort((a, b) => a.name.localeCompare(b.name) || a.id - b.id)
      .slice(0, 10);
    items.value = results;
    cache.set(status, { items: results, at: Date.now() });
    if (!results.length && current.value.count)
      console.warn('Dataset Check count has no matching details', {
        assetId: props.item.id,
        status,
        expected: current.value.count,
      });
  } catch {
    if (!disposed && request === sequence) error.value = "Checks couldn't be loaded.";
  } finally {
    if (!disposed && request === sequence) {
      loading.value = false;
      await nextTick();
      position();
    }
  }
}
function select(check: DataQualityCheckRead) {
  close(true);
  // Returning from Check details restores the badge, not another overlay.
  suppressDetailReturn = true;
  emit('select', check);
}
function context(check: DataQualityCheckRead) {
  const type = check.check_type
    ?.replace(/_/g, ' ')
    .replace(/^./, (value) => value.toLocaleUpperCase());
  return `${check.asset_id === props.item.id ? 'Table check' : (check.asset?.name ?? 'Physical asset')}${type ? ` · ${type}` : ''}`;
}
function stopListening() {
  observer?.disconnect();
  document.removeEventListener('pointerdown', outside);
  document.removeEventListener('keydown', escape);
  window.removeEventListener('resize', position);
  window.removeEventListener('scroll', position, true);
}
watch([() => props.open, selected], async ([visible]) => {
  cancelTimers();
  stopListening();
  if (!visible) return;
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
});
watch(
  () => props.item,
  () => {
    sequence++;
    cache.clear();
    loading.value = false;
    close();
  },
);
onBeforeUnmount(() => {
  disposed = true;
  sequence++;
  cancelTimers();
  stopListening();
});
</script>

<template>
  <div
    ref="root"
    class="dataset-check-pills"
    :aria-label="`${item.total_checks} configured checks`"
  >
    <template v-for="status in statuses" :key="status.key">
      <button
        v-if="status.count"
        type="button"
        :data-check-status="status.key"
        :aria-label="`${status.count} ${status.label} checks for ${item.name}`"
        :aria-expanded="open && selected === status.key"
        :aria-controls="open && selected === status.key ? panelId : undefined"
        aria-haspopup="dialog"
        @pointerenter="enter(status.key, $event)"
        @pointerleave="leave"
        @focus="show(status.key, $event)"
        @focusout="focusOut"
        @click="toggle(status.key, $event)"
        @keydown.tab="tabInto"
      >
        <MarketplaceStatusBadge :label="String(status.count)" :tone="status.tone">
          <template #leading><component :is="status.icon" aria-hidden="true" /></template>
        </MarketplaceStatusBadge>
      </button>
    </template>
  </div>
  <Teleport to="body">
    <section
      v-if="open"
      :id="panelId"
      ref="panel"
      class="dataset-check-popover"
      :style="panelStyle"
      :data-placement="placement"
      role="dialog"
      :aria-label="`${current.heading} for ${item.name}`"
      tabindex="-1"
      @pointerenter="keepOpen"
      @pointerleave="leave"
      @focusout="focusOut"
      @keydown.tab="tabOut"
    >
      <span class="dataset-check-popover__arrow" :style="arrowStyle" aria-hidden="true" />
      <header>
        <div class="dataset-check-popover__title">
          <component
            :is="current.icon"
            :class="`dataset-check-popover__icon--${current.tone}`"
            aria-hidden="true"
          />
          <h3>{{ current.heading }}</h3>
          <MarketplaceStatusBadge :label="String(current.count)" :tone="current.tone" />
        </div>
        <strong :title="item.name">{{ item.name }}</strong>
        <p v-if="item.last_scan_at">
          Latest scan · {{ qualityDate(item.last_scan_at, 'UTC') }} UTC
        </p>
      </header>
      <div class="dataset-check-popover__list">
        <MarketplaceLoadingRows v-if="loading" label="Loading check details…" :rows="4" compact />
        <div v-else-if="error" class="dataset-check-popover__message" role="alert">
          {{ error }} <button type="button" class="text-link" @click="load(true)">Retry</button>
        </div>
        <p v-else-if="!items.length" class="dataset-check-popover__message" role="status">
          No check details available
        </p>
        <nav v-else aria-label="Checks">
          <button
            v-for="check in items"
            :key="check.id"
            type="button"
            class="dataset-check-popover__row"
            @click="select(check)"
          >
            <component
              :is="current.icon"
              :class="`dataset-check-popover__icon--${current.tone}`"
              aria-hidden="true"
            />
            <span
              ><strong>{{ check.name }}</strong
              ><small>{{ context(check) }}</small></span
            >
            <ArrowRight aria-hidden="true" />
          </button>
        </nav>
      </div>
      <footer>
        <a :href="`#assets/${item.id}?tab=data-quality`" @click="close()"
          >View all {{ item.total_checks }} checks <ArrowRight aria-hidden="true"
        /></a>
        <span v-if="item.error_checks + item.missing_checks"
          ><Clock3 aria-hidden="true" /> {{ item.error_checks + item.missing_checks }} not
          assessed</span
        >
      </footer>
    </section>
  </Teleport>
</template>

<style scoped>
.dataset-check-pills {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}
.dataset-check-pills button {
  padding: 0;
  border: 0;
  border-radius: var(--radius-pill);
  background: transparent;
  font: inherit;
  cursor: pointer;
}
.dataset-check-pills button:hover {
  box-shadow: 0 0 0 var(--border-width) currentColor;
}
.dataset-check-pills button:focus-visible,
.dataset-check-popover:focus-visible,
.dataset-check-popover button:focus-visible,
.dataset-check-popover a:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.dataset-check-pills :deep(.marketplace-status-badge--neutral),
.dataset-check-popover :deep(.marketplace-status-badge--neutral) {
  background: var(--bg-canvas);
  color: var(--fg-muted);
}
.dataset-check-pills :deep(svg),
.dataset-check-popover svg {
  width: var(--space-4);
  height: var(--space-4);
  flex: 0 0 auto;
}
.dataset-check-popover {
  position: fixed;
  z-index: var(--breadcrumb-menu-layer);
  display: flex;
  flex-direction: column;
  min-height: 0;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  box-shadow: var(--typeahead-shadow);
  color: var(--fg-primary);
}
.dataset-check-popover__arrow {
  position: absolute;
  top: calc(-1 * var(--space-1));
  width: var(--space-2);
  height: var(--space-2);
  border-top: var(--border-width) solid var(--border-default);
  border-left: var(--border-width) solid var(--border-default);
  background: var(--bg-surface);
  transform: translateX(-50%) rotate(45deg);
}
.dataset-check-popover[data-placement='above'] .dataset-check-popover__arrow {
  top: auto;
  bottom: calc(-1 * var(--space-1));
  transform: translateX(-50%) rotate(225deg);
}
.dataset-check-popover header {
  flex: 0 0 auto;
  padding: var(--space-4);
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.dataset-check-popover__title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin-bottom: var(--space-1);
}
.dataset-check-popover h3 {
  margin: 0;
  font-size: var(--font-size-small);
  color: var(--fg-heading);
}
.dataset-check-popover header > strong {
  display: block;
  font-size: var(--font-size-caption);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dataset-check-popover header p {
  margin: var(--space-1) 0 0;
  font-size: var(--font-size-caption);
  color: var(--fg-muted);
}
.dataset-check-popover__list {
  min-height: 0;
  overflow-y: auto;
}
.dataset-check-popover__message {
  padding: var(--space-4);
  font-size: var(--font-size-caption);
}
.dataset-check-popover__row {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  width: 100%;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-4);
  border: 0;
  border-radius: 0;
  border-bottom: var(--border-width) solid var(--border-subtle);
  background: transparent;
  color: var(--entity-data-asset-color);
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.dataset-check-popover__row:hover,
.dataset-check-popover__row:focus-visible {
  background: var(--entity-data-asset-background);
}
.dataset-check-popover .dataset-check-popover__row:focus-visible {
  outline-offset: calc(-1 * var(--focus-width));
}
.dataset-check-popover__row > span {
  display: grid;
  min-width: 0;
  gap: 0;
}
.dataset-check-popover__row strong,
.dataset-check-popover__row small {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-heading);
}
.dataset-check-popover__row small {
  color: var(--fg-muted);
  font-weight: normal;
}
.dataset-check-popover__icon--success {
  color: var(--status-success);
}
.dataset-check-popover__icon--warning {
  color: var(--status-warning);
}
.dataset-check-popover__icon--danger {
  color: var(--status-danger);
}
.dataset-check-popover__icon--neutral {
  color: var(--fg-muted);
}
.dataset-check-popover footer {
  display: flex;
  flex: 0 0 auto;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-4);
  border-top: var(--border-width) solid var(--border-subtle);
  border-radius: 0 0 var(--radius-card) var(--radius-card);
  background: var(--bg-canvas);
  font-size: var(--font-size-caption);
}
.dataset-check-popover footer a,
.dataset-check-popover footer span {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
}
.dataset-check-popover footer a {
  color: var(--entity-data-asset-color);
}
.dataset-check-popover footer span {
  color: var(--fg-muted);
}
</style>

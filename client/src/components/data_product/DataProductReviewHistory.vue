<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, useId, watch } from 'vue';
import {
  formatReviewDate,
  REVIEW_DIMENSIONS,
  REVIEW_HISTORY_PAGE_SIZE,
  reviewStatus,
} from '../../services/dataProductReviews';
import type { ProductReviewHistoryRow } from '../../services/generated/product_review_history_row';

const props = defineProps<{
  rows: ProductReviewHistoryRow[];
  selectedId: number;
  total: number;
  offset: number;
  loading: boolean;
}>();
const emit = defineEmits<{ select: [id: number]; paginate: [offset: number] }>();

const tooltipId = useId();
const tooltip = ref<HTMLElement | null>(null);
const active = ref<{
  key: string;
  label: string;
  score: number;
  motivation: string;
  provisional: boolean;
} | null>(null);
let anchor: HTMLElement | null = null;
let dismissal: number | undefined;

const columns = [{ id: 'overall', label: 'Overall' }, ...REVIEW_DIMENSIONS];
const displayedRows = computed(() =>
  props.rows.map((row) => ({
    row,
    cells: columns.map((column) => ({
      ...column,
      score: column.id === 'overall' ? row.average_score : (row.scores?.[column.id]?.score ?? null),
    })),
  })),
);

// Published versions may have multiple submitted revisions; retain timestamps for identification.
function revisionName(row: ProductReviewHistoryRow) {
  return row.published_version ? `v${row.published_version}` : row.product_status;
}

function explanation(row: ProductReviewHistoryRow, dimension: string) {
  // Overall scores are averages; use the weakest recorded finding to explain a material driver.
  if (dimension === 'overall') {
    const weakest = REVIEW_DIMENSIONS.map(({ id, label }) => ({ ...row.scores?.[id], label }))
      .filter((result) => result.score !== undefined)
      .sort((a, b) => a.score - b.score)[0];
    return `Average of five dimensions.${weakest ? ` Lowest score: ${weakest.label}. ${weakest.motivation}` : ''}`;
  }
  return row.scores?.[dimension]?.motivation ?? '';
}

async function show(
  event: Event,
  row: ProductReviewHistoryRow,
  label: string,
  key: string,
  score: number,
) {
  // Open on hover, keyboard focus, or tap and anchor the explanation to the exact score.
  window.clearTimeout(dismissal);
  const element = event.currentTarget;
  if (!(element instanceof HTMLElement)) return;
  anchor = element;
  active.value = {
    key: `${row.id}:${key}`,
    label,
    score,
    motivation: explanation(row, key),
    provisional: key === 'overall' ? row.provisional : Boolean(row.scores?.[key]?.provisional),
  };
  await nextTick();
  if (anchor !== element || !tooltip.value) return;
  const panel = tooltip.value;
  if (!panel.matches(':popover-open')) panel.showPopover?.();
  positionTooltip();
}

function positionTooltip() {
  // Horizontal table scroll and viewport changes preserve the association with the score.
  const panel = tooltip.value;
  if (!anchor || !panel || !active.value) return;
  const bounds = anchor.getBoundingClientRect();
  const width = panel.offsetWidth;
  const height = panel.offsetHeight;
  const gap = parseFloat(getComputedStyle(panel).getPropertyValue('--space-2'));
  const midpoint = bounds.left + bounds.width / 2;
  const left = Math.max(gap, Math.min(midpoint - width / 2, innerWidth - width - gap));
  const below = bounds.bottom + gap;
  const fitsBelow = below + height <= innerHeight - gap;
  panel.style.left = `${left}px`;
  panel.style.top = `${fitsBelow ? below : Math.max(gap, bounds.top - height - gap)}px`;
  panel.style.setProperty(
    '--history-arrow-offset',
    `${Math.max(gap, Math.min(midpoint - left, width - gap))}px`,
  );
  panel.dataset.placement = fitsBelow ? 'below' : 'above';
}

function close() {
  // A dismissed explanation never changes the selected revision.
  window.clearTimeout(dismissal);
  tooltip.value?.hidePopover?.();
  active.value = null;
  anchor = null;
}

function retain() {
  // Keep a hovered tooltip open long enough to read its explanation.
  window.clearTimeout(dismissal);
}

function pointerLeave() {
  // Allow the pointer to cross the gap into the explanation without dismissing it.
  if (document.activeElement !== anchor) dismissal = window.setTimeout(close, 180);
}

function keydown(event: KeyboardEvent) {
  // Escape closes the explanation while leaving focus on the historical score.
  if (event.key === 'Escape' && active.value) close();
}

function outside(event: PointerEvent) {
  // On touch, another tap outside the score or card dismisses the explanation.
  if (
    event.target instanceof Node &&
    !anchor?.contains(event.target) &&
    !tooltip.value?.contains(event.target)
  )
    close();
}

onMounted(() => {
  window.addEventListener('pointerdown', outside);
  window.addEventListener('keydown', keydown);
  window.addEventListener('resize', positionTooltip);
  window.addEventListener('scroll', positionTooltip, { passive: true });
});
onUnmounted(() => {
  close();
  window.removeEventListener('pointerdown', outside);
  window.removeEventListener('keydown', keydown);
  window.removeEventListener('resize', positionTooltip);
  window.removeEventListener('scroll', positionTooltip);
});
watch(() => props.offset, close);
</script>

<template>
  <section class="history-panel" aria-labelledby="review-history-title">
    <div class="history-heading">
      <h2 id="review-history-title">Review history</h2>
      <span>Scores out of 10</span>
    </div>
    <div class="history-scroll" @scroll="positionTooltip">
      <table aria-labelledby="review-history-title">
        <thead>
          <tr>
            <th scope="col">Revision</th>
            <th scope="col">Reviewed</th>
            <th scope="col">Overall</th>
            <th v-for="dimension in REVIEW_DIMENSIONS" :key="dimension.id" scope="col">
              {{ dimension.label }}
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="{ row, cells } in displayedRows" :key="row.id">
            <th scope="row">
              <button
                class="history-revision"
                type="button"
                :aria-label="`${revisionName(row)}, submitted ${formatReviewDate(row.product_revision, true)}`"
                :aria-current="selectedId === row.id ? 'true' : undefined"
                :disabled="loading"
                @click="emit('select', row.id)"
              >
                {{ revisionName(row) }}
              </button>
            </th>
            <td>{{ row.completed_at ? formatReviewDate(row.completed_at) : '—' }}</td>
            <td v-for="cell in cells" :key="cell.id">
              <button
                v-if="cell.score !== null"
                class="history-score"
                :class="{ 'history-score--overall': cell.id === 'overall' }"
                type="button"
                :aria-label="`${revisionName(row)} · ${cell.label} · ${cell.score.toFixed(1)} out of 10`"
                :aria-describedby="active?.key === `${row.id}:${cell.id}` ? tooltipId : undefined"
                @pointerenter="
                  (event) => {
                    if (event.pointerType === 'mouse' && cell.score !== null)
                      void show(event, row, cell.label, cell.id, cell.score);
                  }
                "
                @pointerleave="pointerLeave"
                @focus="show($event, row, cell.label, cell.id, cell.score)"
                @blur="close"
                @click="show($event, row, cell.label, cell.id, cell.score)"
              >
                {{ cell.score.toFixed(1) }}
              </button>
              <span v-else-if="cell.id === 'overall'" class="history-status">{{
                reviewStatus(row)
              }}</span>
              <span v-else aria-label="No score">—</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-if="total > REVIEW_HISTORY_PAGE_SIZE" class="history-pagination">
      <button
        class="button button-secondary"
        type="button"
        :disabled="loading || offset === 0"
        @click="emit('paginate', offset - REVIEW_HISTORY_PAGE_SIZE)"
      >
        Newer
      </button>
      <button
        class="button button-secondary"
        type="button"
        :disabled="loading || offset + REVIEW_HISTORY_PAGE_SIZE >= total"
        @click="emit('paginate', offset + REVIEW_HISTORY_PAGE_SIZE)"
      >
        Older
      </button>
    </div>
    <div
      :id="tooltipId"
      ref="tooltip"
      popover="manual"
      class="history-tooltip"
      role="tooltip"
      :hidden="!active"
      @pointerenter="retain"
      @pointerleave="pointerLeave"
    >
      <template v-if="active">
        <strong>{{ active.label }} · {{ active.score.toFixed(1) }} / 10</strong>
        <p>{{ active.motivation }}</p>
        <p v-if="active.provisional">Provisional score</p>
      </template>
    </div>
  </section>
</template>

<style scoped>
.history-panel {
  min-width: 0;
  padding: var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.history-heading,
.history-pagination {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: var(--space-2) var(--space-3);
}
.history-heading {
  justify-content: space-between;
  margin-bottom: var(--space-3);
}
.history-heading h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
.history-heading span,
.history-status {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.history-scroll {
  overflow-x: auto;
  border-radius: var(--radius-md);
}
.history-scroll table {
  width: 100%;
  min-width: 54rem;
  border-collapse: collapse;
  font-size: var(--font-size-small);
}
.history-scroll th,
.history-scroll td {
  padding: var(--space-2);
  border-bottom: 1px solid var(--border-default);
  text-align: center;
}
.history-scroll thead {
  background: var(--bg-subtle);
  color: var(--fg-heading);
}
.history-scroll th:first-child,
.history-scroll th:nth-child(2),
.history-scroll td:first-of-type {
  text-align: start;
}
.history-scroll tr:has(.history-score[aria-describedby]) {
  background: var(--status-info-bg);
}
.history-score,
.history-revision {
  padding: var(--space-1) var(--space-2);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-heading);
  font: inherit;
  cursor: pointer;
}
.history-score--overall,
.history-revision[aria-current='true'] {
  font-weight: 700;
}
.history-revision {
  color: var(--link-color);
}
.history-score[aria-describedby],
.history-revision:hover {
  background: var(--bg-surface);
  color: var(--status-info);
}
.history-pagination {
  justify-content: flex-end;
  margin-top: var(--space-3);
}
.history-tooltip {
  position: fixed;
  inset: auto;
  width: max-content;
  max-width: min(24rem, calc(100vw - var(--space-5)));
  overflow: visible;
  padding: var(--space-3);
  margin: 0;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-heading);
  box-shadow: var(--typeahead-shadow);
  font-size: var(--font-size-small);
  overflow-wrap: anywhere;
}
.history-tooltip::before {
  position: absolute;
  left: var(--history-arrow-offset);
  width: var(--space-2);
  height: var(--space-2);
  border: 1px solid var(--border-default);
  background: var(--bg-surface);
  content: '';
  transform: translateX(-50%) rotate(45deg);
}
.history-tooltip[data-placement='below']::before {
  top: calc(-1 * var(--space-1));
  border-right: 0;
  border-bottom: 0;
}
.history-tooltip[data-placement='above']::before {
  bottom: calc(-1 * var(--space-1));
  border-top: 0;
  border-left: 0;
}
.history-tooltip p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
}
</style>

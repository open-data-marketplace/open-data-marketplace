<script setup lang="ts">
import { computed, ref } from 'vue';
import type { DataQualityOutcomePoint } from '../../services/generated/data_quality_outcome_point';

const props = defineProps<{ points: DataQualityOutcomePoint[] }>();
const selected = ref<number | null>(null);
const categories = [
  { key: 'passed_checks', label: 'Passed', tone: 'pass' },
  { key: 'warned_checks', label: 'Warning', tone: 'warn' },
  { key: 'failed_checks', label: 'Failed', tone: 'fail' },
  { key: 'error_checks', label: 'Technical error', tone: 'error' },
  { key: 'missing_checks', label: 'Not evaluated', tone: 'missing' },
] as const;
const total = (point: DataQualityOutcomePoint) =>
  categories.reduce((sum, category) => sum + (point[category.key] ?? 0), 0);
const maximum = computed(() => Math.max(1, ...props.points.map(total)));
const observed = computed(() => props.points.some((point) => total(point) > 0));
const selectedTitle = computed(() => {
  const point = selected.value === null ? undefined : props.points[selected.value];
  return point ? title(point) : '';
});
function title(point: DataQualityOutcomePoint) {
  return `${point.date}: ${total(point) ? categories.map((category) => `${point[category.key] ?? 0} ${category.label}`).join(' · ') : 'No scan / result observed'}`;
}
function segments(point: DataQualityOutcomePoint) {
  // Daily bars describe actual latest observations, not carried-forward assessment snapshots.
  let y = 125;
  return categories.map((category) => {
    const height = ((point[category.key] ?? 0) * 100) / maximum.value;
    y -= height;
    return { ...category, y, height };
  });
}
</script>

<template>
  <div class="quality-outcome-history">
    <p v-if="!observed" class="asset-quality__muted">No quality results observed in this period.</p>
    <svg
      v-else
      viewBox="0 0 550 165"
      role="img"
      aria-label="Daily observed check outcomes; gaps are not successful scans"
    >
      <line x1="35" x2="530" y1="125" y2="125" />
      <text x="30" y="28" text-anchor="end">{{ maximum }}</text>
      <text x="30" y="129" text-anchor="end">0</text>
      <g
        v-for="(point, index) in points"
        :key="point.date"
        tabindex="0"
        :aria-label="title(point)"
        @mouseenter="selected = index"
        @mouseleave="selected = null"
        @focus="selected = index"
        @blur="selected = null"
      >
        <title>{{ title(point) }}</title>
        <rect
          :x="35 + (index * 495) / points.length"
          y="25"
          :width="Math.max(1, 495 / points.length - 2)"
          height="100"
          class="quality-outcome-history__background"
        />
        <rect
          v-if="!total(point)"
          :x="35 + (index * 495) / points.length"
          y="120"
          :width="Math.max(1, 495 / points.length - 2)"
          height="5"
          class="quality-outcome-history__no-scan"
        />
        <rect
          v-for="segment in segments(point)"
          :key="segment.key"
          :x="35 + (index * 495) / points.length"
          :y="segment.y"
          :width="Math.max(1, 495 / points.length - 2)"
          :height="segment.height"
          :class="`quality-outcome-history__${segment.tone}`"
        />
      </g>
      <text x="35" y="156">{{ points[0]?.date }}</text>
      <text x="530" y="156" text-anchor="end">{{ points[points.length - 1]?.date }}</text>
    </svg>
    <p v-if="selectedTitle" class="asset-quality__muted" role="status">{{ selectedTitle }}</p>
    <div class="quality-outcome-history__legend" aria-label="Check outcome legend">
      <span v-for="category in categories" :key="category.key"
        ><i :class="`quality-outcome-history__${category.tone}`" aria-hidden="true" />{{
          category.label
        }}</span
      >
      <span><i class="quality-outcome-history__no-scan" aria-hidden="true" />No scan</span>
    </div>
    <p class="asset-quality__muted">
      Latest observed result per check per UTC day. No scan means no observation, not a pass.
    </p>
  </div>
</template>

<style scoped>
.quality-outcome-history {
  min-width: 0;
  overflow-x: auto;
}
.quality-outcome-history svg {
  display: block;
  width: 100%;
  min-width: var(--chart-score-width);
}
.quality-outcome-history text {
  fill: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.quality-outcome-history line {
  stroke: var(--border-subtle);
}
.quality-outcome-history__background {
  fill: var(--bg-subtle);
}
.quality-outcome-history__pass {
  fill: var(--status-success);
  background: var(--status-success);
}
.quality-outcome-history__warn {
  fill: var(--status-warning);
  background: var(--status-warning);
}
.quality-outcome-history__fail {
  fill: var(--status-danger);
  background: var(--status-danger);
}
.quality-outcome-history__error {
  fill: var(--status-info);
  background: var(--status-info);
}
.quality-outcome-history__missing {
  fill: var(--fg-muted);
  background: var(--fg-muted);
}
.quality-outcome-history__no-scan {
  fill: var(--border-subtle);
  background: var(--border-subtle);
}
.quality-outcome-history g:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
}
.quality-outcome-history__legend {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-block: var(--space-2);
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.quality-outcome-history__legend span {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
}
.quality-outcome-history__legend i {
  width: var(--space-2);
  height: var(--space-2);
  border-radius: var(--radius-pill);
}
</style>

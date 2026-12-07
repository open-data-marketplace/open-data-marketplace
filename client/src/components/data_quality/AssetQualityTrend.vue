<script setup lang="ts">
import { computed, ref } from 'vue';
import type { DataQualityTrend } from '../../services/dataQuality';
import { qualityDate, qualityScore, qualityStatus } from './qualityPresentation';

const props = defineProps<{ trend: DataQualityTrend; compact?: boolean }>();
const activePoint = ref<number | null>(null);
const points = computed(() => props.trend.points);
const hasScores = computed(() => points.value.some((point) => point.average_score !== null));
const x = (index: number) => 40 + (index * 480) / Math.max(1, points.value.length - 1);
const y = (score: string) => 130 - Number(score);
const path = computed(() => {
  let penDown = false;
  return points.value
    .map((point, index) => {
      if (point.average_score === null) {
        penDown = false;
        return '';
      }
      const command = penDown ? 'L' : 'M';
      penDown = true;
      return `${command}${x(index)} ${y(point.average_score)}`;
    })
    .join(' ');
});
function pointTitle(index: number) {
  const point = points.value[index];
  if (!point) return '';
  return `${point.date}: ${qualityScore(point.average_score)} · ${qualityStatus(point.rag_status)} · ${qualityScore(point.coverage)} coverage · Last assessment ${qualityDate(point.assessed_at)}`;
}
</script>
<template>
  <div class="asset-quality-trend" :class="{ 'asset-quality-trend--compact': compact }">
    <p v-if="!hasScores">No scored historical assessments in this period.</p>
    <svg
      v-else
      :viewBox="compact ? '35 15 490 120' : '0 0 550 165'"
      role="img"
      aria-label="Historical Asset quality scores from 0 to 100 percent"
    >
      <g v-for="score in compact ? [] : [0, 50, 100]" :key="score">
        <line x1="40" x2="520" :y1="130 - score" :y2="130 - score" />
        <text x="32" :y="134 - score" text-anchor="end">{{ score }}</text>
      </g>
      <path :d="path" />
      <template v-for="(point, index) in points" :key="point.date">
        <circle
          v-if="point.average_score !== null"
          :cx="x(index)"
          :cy="y(point.average_score)"
          r="3"
          tabindex="0"
          :aria-label="pointTitle(index)"
          @mouseenter="activePoint = index"
          @mouseleave="activePoint = null"
          @focus="activePoint = index"
          @blur="activePoint = null"
        >
          <title>{{ pointTitle(index) }}</title>
        </circle>
      </template>
      <text v-if="!compact" x="40" y="156">{{ points[0]?.date }}</text>
      <text v-if="!compact" x="520" y="156" text-anchor="end">
        {{ points[points.length - 1]?.date }}
      </text>
    </svg>
    <p v-if="activePoint !== null" class="asset-quality-trend__note" role="status">
      {{ pointTitle(activePoint) }}
    </p>
    <p v-if="hasScores && !compact" class="asset-quality-trend__note">
      Latest persisted assessment effective each day; gaps mean no observation. Hover or focus a
      point for its assessment date, status and coverage.
    </p>
  </div>
</template>
<style scoped>
.asset-quality-trend {
  /* Keep dates and scores readable on narrow screens while the surrounding panel still wraps. */
  overflow-x: auto;
}
.asset-quality-trend:not(.asset-quality-trend--compact) svg {
  min-width: var(--chart-score-width);
}
.asset-quality-trend svg {
  display: block;
  width: 100%;
}
.asset-quality-trend--compact svg {
  height: var(--space-7);
}
.asset-quality-trend line {
  stroke: var(--border-subtle);
}
.asset-quality-trend text {
  fill: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.asset-quality-trend path {
  fill: none;
  stroke: var(--entity-data-asset-color);
  stroke-width: 2;
}
.asset-quality-trend circle {
  fill: var(--entity-data-asset-color);
}
.asset-quality-trend circle:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
}
.asset-quality-trend__note {
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
</style>

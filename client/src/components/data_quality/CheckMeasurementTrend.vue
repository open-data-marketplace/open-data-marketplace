<script setup lang="ts">
import { computed } from 'vue';
import type { DataQualityResultRead } from '../../services/dataQuality';
import { qualityDate, qualityMeasurement, qualityStatus } from './qualityPresentation';
const props = defineProps<{ points: DataQualityResultRead[]; expanded?: boolean }>();
const numeric = computed(() =>
  props.points.filter(
    (point) =>
      point.measured_value != null &&
      point.execution_status !== 'failed' &&
      point.execution_status !== 'cancelled' &&
      point.outcome !== 'error',
  ),
);
const unit = (point: DataQualityResultRead) => {
  const metadata = point.measured_value_json;
  return (
    point.measured_unit ??
    (metadata && typeof metadata === 'object' && !Array.isArray(metadata)
      ? (metadata.unit ?? null)
      : null)
  );
};
const compatible = computed(
  () => new Set(numeric.value.map((point) => JSON.stringify(unit(point)))).size <= 1,
);
const timestamp = (value: string) =>
  Date.parse(/[zZ]|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`);
const plot = { left: 48, right: 700, top: 16, bottom: 120 };
const firstTime = computed(() => timestamp(numeric.value[0]?.executed_at ?? ''));
const lastTime = computed(() =>
  timestamp(numeric.value[numeric.value.length - 1]?.executed_at ?? ''),
);
const thresholdLines = computed(() => {
  if (!props.expanded || !compatible.value || numeric.value.length < 2) return [];
  const firstThreshold = numeric.value[0]?.threshold_json;
  if (!isJsonObject(firstThreshold)) return [];
  if ((firstThreshold.unit ?? null) !== unit(numeric.value[0])) return [];
  if (new Set(numeric.value.map((point) => JSON.stringify(point.threshold_json))).size !== 1)
    return [];
  return [
    { label: 'Pass', value: firstThreshold.pass_at_least, tone: 'pass' },
    { label: 'Pass', value: firstThreshold.pass_at_most, tone: 'pass' },
    { label: 'Warn', value: firstThreshold.warn_at_least, tone: 'warn' },
    { label: 'Warn', value: firstThreshold.warn_at_most, tone: 'warn' },
    { label: 'Threshold', value: firstThreshold.minimum, tone: 'neutral' },
    { label: 'Threshold', value: firstThreshold.maximum, tone: 'neutral' },
  ].filter(
    (
      line,
    ): line is {
      label: string;
      value: number;
      tone: 'pass' | 'warn' | 'neutral';
    } => typeof line.value === 'number',
  );
});
const bounds = computed(() => {
  const values = [
    ...numeric.value.map((point) => Number(point.measured_value)),
    ...thresholdLines.value.map((line) => line.value),
  ];
  if (!values.length) return { min: 0, max: 1 };
  let min = Math.min(...values);
  let max = Math.max(...values);
  const padding = max === min ? Math.max(Math.abs(min) * 0.02, 1) : (max - min) * 0.08;
  min -= padding;
  max += padding;
  return { min, max };
});
const observedRange = computed(() => {
  const values = numeric.value.map((point) => Number(point.measured_value));
  return values.length ? { min: Math.min(...values), max: Math.max(...values) } : null;
});
const ticks = computed(() =>
  Array.from({ length: 5 }, (_, index) => {
    const value = bounds.value.max - ((bounds.value.max - bounds.value.min) * index) / 4;
    return { value, y: plot.top + ((plot.bottom - plot.top) * index) / 4 };
  }),
);
const dateTicks = computed(() => {
  const last = numeric.value.length - 1;
  return [...new Set([0, Math.floor(last / 2), last])].map((index) => ({
    point: numeric.value[index],
    x: x(numeric.value[index]),
  }));
});
const formatTick = (value: number) =>
  new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(value);
const formatShortDate = (value: string) =>
  new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' }).format(
    new Date(timestamp(value)),
  );
function x(point: DataQualityResultRead) {
  const time = timestamp(point.executed_at);
  return (
    plot.left +
    ((time - firstTime.value) / (lastTime.value - firstTime.value || 1)) * (plot.right - plot.left)
  );
}
const y = (value: number) =>
  plot.bottom -
  ((value - bounds.value.min) / (bounds.value.max - bounds.value.min || 1)) *
    (plot.bottom - plot.top);
const path = computed(() => {
  let penDown = false;
  return props.points
    .map((point) => {
      if (!numeric.value.includes(point)) {
        penDown = false;
        return '';
      }
      const command = penDown ? 'L' : 'M';
      penDown = true;
      return `${command}${x(point)} ${y(Number(point.measured_value))}`;
    })
    .join(' ');
});
function isJsonObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}
</script>
<template>
  <div class="check-trend" :class="{ 'check-trend--expanded': expanded }">
    <p v-if="points.length < 2">Insufficient history</p>
    <template v-else-if="numeric.length < 2 || !compatible">
      <span class="check-trend__timeline" aria-label="Historical outcome timeline">
        <span
          v-for="point in points"
          :key="point.id"
          :data-outcome="point.outcome"
          :title="`${qualityDate(point.executed_at)}: ${qualityStatus(point.outcome)}`"
          >{{ qualityStatus(point.outcome) }}</span
        >
      </span>
      <small>{{
        !compatible
          ? 'Measurement units changed'
          : numeric.length
            ? 'Insufficient numeric history'
            : 'Non-numeric outcome history'
      }}</small>
    </template>
    <template v-else>
      <svg
        viewBox="0 0 720 168"
        role="img"
        aria-label="Historical measurements; direction does not imply quality improvement"
      >
        <g class="check-trend__grid">
          <line
            v-for="tick in ticks"
            :key="tick.value"
            :x1="plot.left"
            :x2="plot.right"
            :y1="tick.y"
            :y2="tick.y"
          />
          <text v-for="tick in ticks" :key="`label-${tick.value}`" x="38" :y="tick.y + 4">
            {{ formatTick(tick.value) }}
          </text>
        </g>
        <g class="check-trend__thresholds">
          <line
            v-for="(threshold, index) in thresholdLines"
            :key="`${threshold.label}-${threshold.value}-${index}`"
            :class="`check-trend__threshold--${threshold.tone}`"
            :x1="plot.left"
            :x2="plot.right"
            :y1="y(threshold.value)"
            :y2="y(threshold.value)"
          />
        </g>
        <path class="check-trend__line" :d="path" />
        <circle
          v-for="point in numeric"
          :key="point.id"
          :cx="x(point)"
          :cy="y(Number(point.measured_value))"
          :r="expanded ? 3 : 2"
          :tabindex="expanded ? 0 : undefined"
        >
          <title>
            {{ qualityDate(point.executed_at) }}: {{ qualityMeasurement(point) }} ·
            {{ qualityStatus(point.outcome) }}
          </title>
        </circle>
        <g class="check-trend__dates">
          <text
            v-for="(tick, index) in dateTicks"
            :key="`${tick.point?.id}-${index}`"
            :x="tick.x"
            y="145"
            :text-anchor="index === 0 ? 'start' : index === dateTicks.length - 1 ? 'end' : 'middle'"
          >
            {{ tick.point ? formatShortDate(tick.point.executed_at) : '' }}
          </text>
        </g>
      </svg>
      <ul v-if="expanded" class="check-trend__legend" aria-label="Chart legend">
        <li><span class="check-trend__legend-line" />Measurement</li>
        <li v-if="thresholdLines.some((line) => line.tone === 'pass')">
          <span class="check-trend__legend-line check-trend__legend-line--pass" />
          Pass threshold
        </li>
        <li v-if="thresholdLines.some((line) => line.tone === 'warn')">
          <span class="check-trend__legend-line check-trend__legend-line--warn" />
          Warn threshold
        </li>
        <li v-if="thresholdLines.some((line) => line.tone === 'neutral')">
          <span class="check-trend__legend-line check-trend__legend-line--neutral" />
          Threshold
        </li>
      </ul>
      <p v-if="expanded" class="check-trend__note">
        Daily observations, not a quality score; higher is not always better. Range:
        {{
          observedRange ? `${formatTick(observedRange.min)}–${formatTick(observedRange.max)}` : '—'
        }}.
      </p>
    </template>
  </div>
</template>
<style scoped>
.check-trend {
  width: 100%;
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.check-trend p {
  margin: 0;
}
.check-trend svg {
  display: block;
  width: 100%;
  height: auto;
}
.check-trend path {
  fill: none;
  stroke: var(--entity-data-asset-color);
  stroke-width: 2.5;
  vector-effect: non-scaling-stroke;
}
.check-trend circle {
  fill: var(--bg-surface);
  stroke: var(--entity-data-asset-color);
  stroke-width: 2;
  vector-effect: non-scaling-stroke;
}
.check-trend line {
  vector-effect: non-scaling-stroke;
}
.check-trend__grid line {
  stroke: var(--border-subtle);
}
.check-trend__grid text,
.check-trend__dates text {
  fill: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.check-trend__grid text {
  text-anchor: end;
}
.check-trend__thresholds line {
  stroke-dasharray: 5 4;
  stroke-width: 1.5;
}
.check-trend__threshold--pass {
  stroke: var(--status-success);
}
.check-trend__threshold--warn {
  stroke: var(--status-warning);
}
.check-trend__threshold--neutral {
  stroke: var(--fg-muted);
}
.check-trend__legend {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: var(--space-3);
  margin: var(--space-1) 0;
  padding: 0;
  list-style: none;
}
.check-trend__legend li {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
}
.check-trend__legend-line {
  width: var(--space-4);
  border-top: 2px solid var(--entity-data-asset-color);
}
.check-trend__legend-line--pass {
  border-color: var(--status-success);
  border-top-style: dashed;
}
.check-trend__legend-line--warn {
  border-color: var(--status-warning);
  border-top-style: dashed;
}
.check-trend__legend-line--neutral {
  border-color: var(--fg-muted);
  border-top-style: dashed;
}
.check-trend .check-trend__note {
  margin-top: var(--space-2);
  line-height: var(--line-height-body);
}
.check-trend--expanded {
  width: 100%;
  /* Preserve caption size inside the history dialog without widening the page or its controls. */
  overflow-x: auto;
}
.check-trend--expanded svg {
  min-width: var(--chart-measurement-width);
}
.check-trend:not(.check-trend--expanded) svg {
  max-height: 3rem;
}
.check-trend:not(.check-trend--expanded) .check-trend__grid text,
.check-trend:not(.check-trend--expanded) .check-trend__dates {
  display: none;
}
.check-trend__timeline {
  display: flex;
  gap: var(--space-1);
  overflow-x: auto;
}
.check-trend__timeline > span {
  flex: 0 0 auto;
  padding: var(--space-1);
  border-radius: var(--radius-sm);
  background: var(--status-neutral-bg);
}
.check-trend__timeline [data-outcome='pass'] {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.check-trend__timeline [data-outcome='warn'] {
  background: var(--status-warning-bg);
  color: var(--status-warning);
}
.check-trend__timeline [data-outcome='fail'] {
  background: var(--status-danger-bg);
  color: var(--status-danger);
}
</style>

<script setup lang="ts">
import { computed } from 'vue';
import type { Metric } from '../../services/generated/metric';
import MaturityStatusIndicator from './MaturityStatusIndicator.vue';
import MaturityProgress from './MaturityProgress.vue';
import { resolveMaturityStatus, maturityPercentage, maturityMetricHelp } from './maturityStatus';
import './maturityStatus.css';
const props = defineProps<{
  metric?: Metric;
  kpiKey: Metric['kpi_key'];
  label: string;
  scope: string;
  mode: 'counts' | 'percentages';
}>();
defineEmits<{ drilldown: [] }>();
const status = computed(() => resolveMaturityStatus(props.metric, props.kpiKey));
const available = computed(() => ['good', 'watch', 'attention'].includes(status.value));
const help = computed(() =>
  maturityMetricHelp(props.metric, props.kpiKey, `${props.scope} ${props.label}`),
);
const value = computed(() => {
  if (!available.value) return '—';
  if (props.mode === 'percentages') return maturityPercentage(props.metric);
  return props.kpiKey === 'approved_cdes'
    ? `${props.metric!.numerator} / ${props.metric!.denominator}`
    : String(props.metric!.numerator);
});
</script>
<template>
  <div
    class="maturity-status maturity-cell"
    :class="`maturity-status--${status}`"
    :data-status="status"
  >
    <button
      class="maturity-cell-action"
      type="button"
      :disabled="!available || !metric?.numerator"
      :aria-label="help"
      :title="help"
      @click="$emit('drilldown')"
    >
      <MaturityStatusIndicator :status="status" icon-only />
      <span :class="{ 'sr-only': !available }">{{ value }}</span>
    </button>
    <template v-if="kpiKey === 'approved_cdes' && metric && available">
      <small v-if="mode === 'counts'">{{ maturityPercentage(metric) }}</small>
      <MaturityProgress :metric="metric" :label="help" />
    </template>
  </div>
</template>
<style scoped>
.maturity-cell-action {
  position: relative;
  display: inline-flex;
  min-height: calc(var(--space-6) + var(--space-1));
  align-items: center;
  gap: var(--space-1);
  padding: var(--space-1);
  border: 0;
  border-radius: var(--radius-md);
  background: var(--maturity-status-surface);
  color: var(--maturity-status-color);
  font: inherit;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.maturity-cell-action :deep(.maturity-status-indicator) {
  padding: 0;
  background: transparent;
}
.maturity-cell-action:hover:not(:disabled) {
  color: var(--maturity-status-color);
  background: var(--maturity-status-surface);
  text-decoration: underline;
}
.maturity-cell-action:disabled {
  cursor: default;
  opacity: 1;
}
.maturity-cell-action:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.maturity-cell small {
  display: block;
  color: var(--maturity-status-color);
  font-size: var(--font-size-badge);
}
.maturity-cell :deep(.maturity-progress) {
  width: min(5rem, 80%);
  margin-top: var(--space-1);
}
</style>

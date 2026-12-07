<script setup lang="ts">
import { computed } from 'vue';
import type { StatusMetric } from './maturityStatus';
import { resolveMaturityStatus, maturityMetricHelp } from './maturityStatus';
import './maturityStatus.css';
const props = defineProps<{ metric: StatusMetric & { kpi_key: string }; label: string }>();
const status = computed(() => resolveMaturityStatus(props.metric));
const available = computed(() => ['good', 'watch', 'attention'].includes(status.value));
</script>
<template>
  <span
    v-if="available"
    class="maturity-status maturity-progress"
    :class="`maturity-status--${status}`"
    role="progressbar"
    :aria-label="label"
    :aria-valuemin="0"
    :aria-valuemax="100"
    :aria-valuenow="metric.percentage ?? undefined"
    :aria-valuetext="maturityMetricHelp(metric, metric.kpi_key, label)"
  >
    <span :style="{ width: `${metric.percentage}%` }" />
  </span>
</template>
<style scoped>
.maturity-progress {
  display: block;
  height: calc(var(--space-1) + var(--border-width));
  overflow: hidden;
  border-radius: var(--radius-pill);
  background: var(--border-subtle);
}
.maturity-progress > span {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--maturity-status-color);
}
</style>

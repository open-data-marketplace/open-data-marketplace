<script setup lang="ts">
import { Layers, Ban, Clock3, CircleCheck } from '@lucide/vue';
import type { DecisionSummary } from '../../services/generated/decision_summary';
defineProps<{ summary?: DecisionSummary }>();
const metrics = [
  { key: 'included', label: 'Containers included', icon: Layers },
  { key: 'excluded', label: 'Containers excluded', icon: Ban },
  { key: 'pending', label: 'Pending review', icon: Clock3 },
  { key: 'conflicting', label: 'Conflicts', icon: CircleCheck },
] as const;
</script>
<template>
  <!-- Inventory totals never pretend that name discovery knows the number of future Assets. -->
  <div class="scan-summary" aria-label="Container decision summary">
    <div
      v-for="metric in metrics"
      :key="metric.key"
      class="scan-metric"
      :class="`scan-metric--${metric.key}`"
    >
      <component :is="metric.icon" aria-hidden="true" :size="24" />
      <div>
        <strong>{{ summary ? (summary[metric.key] || 0).toLocaleString() : '—' }}</strong
        ><span>{{ metric.label }}</span>
      </div>
    </div>
  </div>
</template>
<style scoped>
.scan-summary {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-4);
}
.scan-metric {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-canvas);
}
.scan-metric svg {
  color: var(--fg-secondary);
  flex-shrink: 0;
}
.scan-metric strong {
  display: block;
  font-size: var(--font-size-section-heading);
  line-height: var(--line-height-heading);
}
.scan-metric span {
  font-size: var(--font-size-small);
  color: var(--fg-secondary);
}
.scan-metric--pending svg {
  color: var(--status-warning);
}
.scan-metric--conflicting svg {
  color: var(--status-success);
}
@media (max-width: 900px) {
  .scan-summary {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 480px) {
  .scan-summary {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

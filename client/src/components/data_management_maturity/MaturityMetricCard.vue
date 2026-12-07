<script setup lang="ts">
import { computed } from 'vue';
import EntityIcon from '../shared/EntityIcon.vue';
import type { EntityIdentity } from '../shared/entityVisuals';
import type { KPIDefinition } from '../../services/generated/kpidefinition';
import type { Metric } from '../../services/generated/metric';
import MaturityStatusIndicator from './MaturityStatusIndicator.vue';
import MaturityProgress from './MaturityProgress.vue';
import { resolveMaturityStatus, maturityPercentage, maturityMetricHelp } from './maturityStatus';
import './maturityStatus.css';

const props = defineProps<{
  definition: KPIDefinition;
  metric?: Metric;
  title: string;
  icon: EntityIdentity;
}>();
const emit = defineEmits<{ drilldown: [] }>();
const status = computed(() => resolveMaturityStatus(props.metric, props.definition.key));
const available = computed(() => ['good', 'watch', 'attention'].includes(status.value));
const percentage = computed(() => maturityPercentage(props.metric));
const help = computed(() => maturityMetricHelp(props.metric, props.definition.key, props.title));
const eligible = computed(() =>
  props.metric ? new Intl.NumberFormat().format(props.metric.denominator) : '—',
);
const count = computed(() =>
  props.metric ? new Intl.NumberFormat().format(props.metric.numerator) : '—',
);
const disabled = computed(
  () => !available.value || !props.definition.drilldown_supported || props.metric?.numerator === 0,
);
</script>

<template>
  <button
    class="maturity-metric maturity-status"
    :class="`maturity-status--${status}`"
    :data-status="status"
    type="button"
    :disabled="disabled"
    :aria-label="help"
    :title="help"
    @click="emit('drilldown')"
  >
    <span class="maturity-metric__top">
      <EntityIcon :entity-type="icon" size="md" variant="soft" />
      <span class="maturity-metric__title">{{ title }}</span>
    </span>
    <template v-if="definition.classification === 'gap'">
      <strong class="maturity-metric__value">{{ available ? count : '—' }}</strong>
      <span class="maturity-metric__detail"> of {{ eligible }} eligible · {{ percentage }} </span>
    </template>
    <template v-else>
      <strong class="maturity-metric__value">
        {{ available ? count : '—' }} <span>/ {{ eligible }}</span>
      </strong>
      <span class="maturity-metric__progress-label"> {{ percentage }} approved </span>
      <MaturityProgress v-if="available && metric" :metric="metric" :label="`${title} approved`" />
      <span v-else class="maturity-metric__detail">{{
        metric?.denominator === 0 ? 'No eligible designations' : 'Percentage unavailable'
      }}</span>
    </template>
    <MaturityStatusIndicator class="maturity-metric__badge" :status="status" />
  </button>
</template>

<style scoped>
.maturity-metric {
  display: flex;
  min-width: 0;
  min-height: 7.25rem;
  flex-direction: column;
  align-items: stretch;
  gap: var(--space-2);
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-top: calc(var(--border-width) * 3) solid var(--maturity-status-color);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
  text-align: left;
}
.maturity-metric:not(:disabled) {
  cursor: pointer;
}
.maturity-metric:not(:disabled):hover {
  border-color: var(--border-hover);
  background: var(--bg-subtle);
  border-top-color: var(--maturity-status-color);
}
.maturity-metric:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.maturity-metric:disabled {
  cursor: default;
}
.maturity-metric__top {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-2);
}
.maturity-metric__title {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: 1.35;
}
.maturity-metric__value {
  margin-left: calc(var(--entity-icon-md) + var(--space-2) + var(--space-2));
  color: var(--maturity-status-color);
  font-size: var(--font-size-section-heading);
  font-variant-numeric: tabular-nums;
  line-height: 1;
}
.maturity-metric__value span {
  font-size: var(--font-size-body);
  font-weight: 500;
}
.maturity-metric__detail,
.maturity-metric__progress-label {
  margin-left: calc(var(--entity-icon-md) + var(--space-2) + var(--space-2));
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: 1.35;
}
.maturity-metric__progress-label {
  color: var(--maturity-status-color);
}
.maturity-metric :deep(.maturity-progress) {
  margin-left: calc(var(--entity-icon-md) + var(--space-2) + var(--space-2));
}
.maturity-metric__badge {
  align-self: flex-start;
  margin-left: calc(var(--entity-icon-md) + var(--space-2) + var(--space-2));
}
@media (max-width: 640px) {
  .maturity-metric {
    min-height: 6.75rem;
  }
}
</style>

<script setup lang="ts">
import { AlertTriangle, ArrowRight, BadgeCheck, CircleAlert, Minus, X } from '@lucide/vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import QualityMeasurement from './QualityMeasurement.vue';
import type { DataQualityCheckRead, DataQualityResultRead } from '../../services/dataQuality';
import {
  qualityDate,
  qualityMeasurement,
  qualityStatus,
  qualityThreshold,
  qualityTone,
} from './qualityPresentation';

defineProps<{
  checks: DataQualityCheckRead[];
  histories: Map<number, DataQualityResultRead[]>;
  historyLoading: boolean;
  historyError?: string;
}>();
defineEmits<{ select: [check: DataQualityCheckRead] }>();

function historicalOutcome(result: DataQualityResultRead) {
  // A failed collection is technical evidence, never a quality failure or a passing result.
  if (result.execution_status === 'failed' || result.execution_status === 'cancelled')
    return 'error';
  return result.execution_status === 'completed' ? result.outcome : 'not_evaluated';
}
function historyTitle(result: DataQualityResultRead) {
  return `${qualityDate(result.executed_at)} · ${qualityStatus(historicalOutcome(result))} · ${qualityMeasurement(result)} · ${result.execution_reference ?? (result.execution_id == null ? '—' : `Execution #${result.execution_id}`)}`;
}
function outcomeIcon(outcome: string) {
  return outcome === 'pass'
    ? BadgeCheck
    : outcome === 'warn'
      ? AlertTriangle
      : outcome === 'fail'
        ? X
        : outcome === 'error'
          ? CircleAlert
          : Minus;
}
</script>

<template>
  <div
    class="asset-quality__table-wrap"
    role="region"
    aria-label="Quality check evidence"
    tabindex="0"
  >
    <table class="quality-check-table">
      <caption class="sr-only">
        Current quality checks and recent observed results
      </caption>
      <thead>
        <tr>
          <th scope="col">Check name</th>
          <th scope="col">Dimension / type</th>
          <th scope="col">Severity</th>
          <th scope="col">Outcome</th>
          <th scope="col">Measured value</th>
          <th scope="col">Threshold</th>
          <th scope="col">Last execution</th>
          <th scope="col">Recent results</th>
          <th scope="col"><span class="sr-only">Details</span></th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="check in checks" :key="check.id">
          <th scope="row">
            <button class="asset-quality__link" @click="$emit('select', check)">
              {{ check.name }}
            </button>
          </th>
          <td>{{ check.check_type || '—' }}</td>
          <td>
            <MarketplaceStatusBadge
              :label="check.severity"
              :tone="
                check.severity === 'critical' || check.severity === 'high'
                  ? 'danger'
                  : check.severity === 'medium'
                    ? 'warning'
                    : 'neutral'
              "
            />
          </td>
          <td>
            <MarketplaceStatusBadge
              :label="qualityStatus(check.current_outcome ?? 'not_evaluated')"
              :tone="qualityTone(check.current_outcome)"
              with-indicator
            />
          </td>
          <td><QualityMeasurement :result="check.latest_result" /></td>
          <td>
            {{
              check.latest_result?.threshold_json == null
                ? '—'
                : qualityThreshold(check.latest_result.threshold_json)
            }}
          </td>
          <td>{{ qualityDate(check.latest_result?.executed_at) }}</td>
          <td>
            <span v-if="historyLoading" class="asset-quality__muted">Loading…</span>
            <span v-else-if="historyError" class="asset-quality__muted">History unavailable</span>
            <span v-else-if="!histories.get(check.id)?.length" class="asset-quality__muted"
              >No recent results</span
            >
            <div
              v-else
              class="quality-check-table__history"
              :aria-label="`Recent results for ${check.name}`"
            >
              <span
                v-for="result in histories.get(check.id)"
                :key="result.id"
                class="quality-check-table__tile"
                :class="`quality-check-table__tile--${historicalOutcome(result)}`"
                tabindex="0"
                :title="historyTitle(result)"
                :aria-label="historyTitle(result)"
              >
                <component :is="outcomeIcon(historicalOutcome(result))" aria-hidden="true" />
              </span>
            </div>
          </td>
          <td>
            <button
              class="asset-quality__link"
              :aria-label="`View ${check.name} details`"
              @click="$emit('select', check)"
            >
              <ArrowRight aria-hidden="true" />
            </button>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.quality-check-table {
  /* Let long check names wrap while protecting the space for all eight recent results. */
  min-width: 56rem;
}
.quality-check-table thead th:first-child {
  width: 31%;
}
.quality-check-table thead th:nth-child(2) {
  min-width: 7rem;
}
.quality-check-table thead th:nth-last-child(2) {
  min-width: 10.75rem;
}
.quality-check-table thead th:last-child {
  width: var(--space-8);
}
/* Preserve full-size controls while removing extra space around each result row. */
.asset-quality .quality-check-table tbody :is(th, td) {
  padding-block: 0;
  overflow-wrap: anywhere;
}
.quality-check-table tbody th {
  background: transparent;
}
.quality-check-table tbody th button {
  padding-block: var(--space-1);
  text-align: start;
}
.quality-check-table td :deep(.marketplace-status-badge) {
  max-width: 100%;
  white-space: normal;
}
.quality-check-table__history {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
}
.quality-check-table__tile {
  display: inline-grid;
  width: var(--space-4);
  height: var(--space-4);
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  color: var(--fg-muted);
  place-items: center;
}
.quality-check-table__tile svg {
  width: var(--space-3);
  height: var(--space-3);
}
.quality-check-table__tile--pass {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.quality-check-table__tile--warn {
  background: var(--status-warning-bg);
  color: var(--status-warning);
}
.quality-check-table__tile--fail {
  background: var(--status-danger-bg);
  color: var(--status-danger);
}
.quality-check-table__tile--error {
  background: var(--status-info-bg);
  color: var(--status-info);
}
.quality-check-table__tile:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
</style>

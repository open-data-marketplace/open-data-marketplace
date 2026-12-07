<script setup lang="ts">
import { Pencil, Trash2 } from '@lucide/vue';
import type { BusinessValueResponse } from '../../services/businessValues';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import {
  formatBenefitEstimate,
  formatBenefitFrequency,
  impactLabels,
  impactTones,
  valueTypeLabels,
} from './businessValuePresentation';

withDefaults(
  defineProps<{
    values: BusinessValueResponse[];
    compact?: boolean;
    canManage?: boolean;
    busy?: boolean;
  }>(),
  { compact: false, canManage: false, busy: false },
);
const emit = defineEmits<{
  select: [value: BusinessValueResponse];
  remove: [value: BusinessValueResponse];
}>();
</script>

<template>
  <div class="bv-table-wrap" :class="{ 'bv-table-wrap--full': !compact }">
    <table class="bv-table">
      <caption class="sr-only">
        {{
          compact ? 'Use Case business benefits' : 'Current business benefits'
        }}
      </caption>
      <thead>
        <tr>
          <th scope="col">Benefit</th>
          <th v-if="!compact" scope="col">Type</th>
          <th scope="col">Estimate</th>
          <th v-if="!compact" scope="col">Frequency</th>
          <th scope="col">Impact</th>
          <th v-if="!compact && canManage" scope="col"><span class="sr-only">Actions</span></th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="value in values" :key="value.id">
          <td data-label="Benefit">
            <button v-if="compact" type="button" class="bv-name" @click="emit('select', value)">
              {{ value.name }}</button
            ><span v-else>{{ value.name }}</span>
          </td>
          <td v-if="!compact" data-label="Type">
            <MarketplaceStatusBadge
              :label="valueTypeLabels[value.value_type]"
              :tone="value.value_type === 'QUANTITATIVE' ? 'success' : 'info'"
            />
          </td>
          <td data-label="Estimate" class="bv-estimate">
            {{
              !compact && value.value_type === 'QUALITATIVE'
                ? '—'
                : formatBenefitEstimate(value, compact)
            }}
          </td>
          <td v-if="!compact" data-label="Frequency">{{ formatBenefitFrequency(value) }}</td>
          <td data-label="Impact">
            <MarketplaceStatusBadge
              :label="impactLabels[value.impact]"
              :tone="impactTones[value.impact]"
            />
          </td>
          <td v-if="!compact && canManage" class="bv-row-actions" data-label="Actions">
            <button
              type="button"
              class="bv-icon-button"
              :aria-label="`Edit ${value.name}`"
              :disabled="busy"
              @click="emit('select', value)"
            >
              <Pencil aria-hidden="true" /></button
            ><button
              type="button"
              class="bv-icon-button"
              :aria-label="`Delete ${value.name}`"
              :disabled="busy"
              @click="emit('remove', value)"
            >
              <Trash2 aria-hidden="true" />
            </button>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.bv-table-wrap {
  overflow: hidden;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.bv-table {
  width: 100%;
  border-collapse: collapse;
  table-layout: fixed;
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
}
.bv-table th {
  background: var(--bg-canvas);
  color: var(--fg-secondary);
  font-weight: var(--font-weight-semibold);
  font-size: var(--font-size-badge);
}
.bv-table th,
.bv-table td {
  padding: var(--space-2);
  text-align: left;
  vertical-align: middle;
  overflow-wrap: anywhere;
}
.bv-table td {
  border-top: var(--border-width) solid var(--border-subtle);
}
.bv-table th:first-child {
  width: 43%;
}
.bv-table th:last-child {
  width: 23%;
}
.bv-name {
  min-height: 0;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--fg-primary);
  text-align: left;
  line-height: var(--line-height-body);
}
.bv-name:hover {
  color: var(--link-color);
  text-decoration: underline;
}
.bv-table-wrap--full th:first-child {
  width: 28%;
}
.bv-table-wrap--full th:last-child {
  width: auto;
}
.bv-table-wrap--full th:nth-child(2) {
  width: 22%;
}
.bv-table-wrap--full th:nth-child(3) {
  width: 13%;
}
.bv-row-actions {
  white-space: nowrap;
}
.bv-icon-button {
  min-width: var(--space-5);
  min-height: var(--space-5);
  display: inline-flex;
  padding: var(--space-1);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-secondary);
}
.bv-icon-button:hover {
  background: var(--bg-subtle);
  color: var(--link-color);
}
.bv-icon-button svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
@media (max-width: 600px) {
  .bv-name,
  .bv-icon-button {
    min-height: var(--space-7);
  }
  .bv-icon-button {
    min-width: var(--space-7);
  }
  .bv-table-wrap--full thead {
    display: none;
  }
  .bv-table-wrap--full tr {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    padding: var(--space-2);
    border-top: var(--border-width) solid var(--border-subtle);
  }
  .bv-table-wrap--full tr:first-child {
    border-top: 0;
  }
  .bv-table-wrap--full td {
    border: 0;
    padding: var(--space-1);
  }
  .bv-table-wrap--full td:first-child {
    grid-column: 1 / -1;
    font-weight: var(--font-weight-semibold);
  }
  .bv-table-wrap--full td::before {
    display: block;
    color: var(--fg-muted);
    font-size: var(--font-size-badge);
    content: attr(data-label);
    font-weight: normal;
  }
  .bv-table-wrap--full td:first-child::before,
  .bv-table-wrap--full .bv-row-actions::before {
    display: none;
  }
  .bv-table-wrap--full .bv-row-actions {
    display: flex;
    justify-content: flex-end;
    align-items: end;
  }
}
</style>

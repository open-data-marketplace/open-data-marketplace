<script setup lang="ts">
import { ref, watch } from 'vue';
import type { ImportView, RowPatch, RowResult } from '../../services/glossaryExcel';
import type { UserIdentity } from '../../services/auth';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import ExcelRowDetails from './ExcelRowDetails.vue';
const props = defineProps<{
  session: ImportView;
  review: boolean;
  busy: boolean;
  unavailable: boolean;
  owners: UserIdentity[];
  save: (rowId: number, patch: RowPatch) => Promise<boolean>;
}>();
const emit = defineEmits<{ page: [offset: number] }>();
const expanded = ref<number | null>(null);
const labels: Record<RowResult['outcome'], string> = {
  new: 'Create',
  updated: 'Update',
  unchanged: 'Unchanged',
  invalid: 'Invalid',
  conflict: 'Conflict',
};
const tones = {
  new: 'info',
  updated: 'success',
  unchanged: 'neutral',
  invalid: 'danger',
  conflict: 'warning',
} as const;
function errors(row: RowResult) {
  // Warnings remain visible but never inflate the number of blocking row errors.
  return row.issues.filter((issue) => issue.severity === 'error').length;
}
watch(
  () => [props.session.id, props.session.offset, props.review],
  () => {
    // Review opens the first changed row so before/after values are immediately visible.
    expanded.value = props.review
      ? (props.session.rows.find((row) => row.outcome === 'updated')?.id ?? null)
      : null;
  },
  { immediate: true },
);
</script>
<template>
  <div class="excel-results">
    <MarketplaceTableSurface
      :label="review ? 'Proposed business term changes' : 'Excel validation results'"
      compact
    >
      <thead>
        <tr>
          <th scope="col">Excel row</th>
          <th scope="col">Business term</th>
          <th scope="col">Proposed action</th>
          <th scope="col">Validation</th>
          <th scope="col">Errors</th>
          <th scope="col"><span class="sr-only">Details</span></th>
        </tr>
      </thead>
      <tbody v-if="!session.rows.length">
        <tr>
          <td colspan="6">No populated business term rows were found in this workbook.</td>
        </tr>
      </tbody>
      <tbody v-for="row in session.rows" :key="row.id">
        <tr>
          <td>{{ row.row_number }}</td>
          <td>
            <strong>{{ row.values.name || 'Unnamed business term' }}</strong
            ><small v-if="row.issues.some((issue) => issue.severity === 'warning')"
              >Contains warnings</small
            >
            <small
              v-if="
                row.changes.some(
                  (change) =>
                    change.field === 'status' &&
                    change.before === 'draft' &&
                    change.after === 'published',
                )
              "
              >Draft → Published</small
            >
          </td>
          <td>
            <MarketplaceStatusBadge :label="labels[row.outcome]" :tone="tones[row.outcome]" />
          </td>
          <td>{{ errors(row) ? 'Needs attention' : 'Valid' }}</td>
          <td>{{ errors(row) }}</td>
          <td>
            <button
              type="button"
              class="excel-results__details"
              :aria-label="`Details for row ${row.row_number}`"
              :aria-expanded="expanded === row.id"
              :aria-controls="`excel-row-${row.id}`"
              @click="expanded = expanded === row.id ? null : row.id"
            >
              {{ expanded === row.id ? 'Hide' : 'Details' }}
            </button>
          </td>
        </tr>
        <tr v-if="expanded === row.id">
          <td :id="`excel-row-${row.id}`" colspan="6" class="excel-results__expanded">
            <ExcelRowDetails
              :row="row"
              :review="review"
              :busy="busy"
              :unavailable="unavailable"
              :owners="owners"
              :save="save"
            />
          </td>
        </tr>
      </tbody>
    </MarketplaceTableSurface>
    <div class="excel-results__pagination">
      <span
        >{{ session.summary.total ? session.offset + 1 : 0 }}–{{
          Math.min(session.offset + session.rows.length, session.summary.total)
        }}
        of {{ session.summary.total }} rows</span
      >
      <div>
        <button
          type="button"
          class="tag-button"
          :disabled="busy || session.offset === 0"
          @click="emit('page', Math.max(0, session.offset - session.limit))"
        >
          Previous rows</button
        ><button
          type="button"
          class="tag-button"
          :disabled="busy || session.offset + session.rows.length >= session.summary.total"
          @click="emit('page', session.offset + session.rows.length)"
        >
          Next rows
        </button>
      </div>
    </div>
  </div>
</template>
<style scoped>
.excel-results {
  display: grid;
  min-width: 0;
  gap: var(--space-3);
}
.excel-results :deep(.marketplace-table-scroll) {
  position: relative;
}
.excel-results :deep(table) {
  min-width: var(--tag-table-width);
  table-layout: auto;
  font-size: var(--font-size-small);
}
.excel-results :deep(th),
.excel-results :deep(td) {
  padding: var(--space-3);
}
.excel-results :deep(tbody + tbody) {
  border-top: var(--border-width) solid var(--border-subtle);
}
.excel-results small {
  display: block;
  color: var(--status-warning);
  font-size: var(--font-size-caption);
}
.excel-results__details {
  padding: var(--space-2);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--link-color);
}
.excel-results__details:hover {
  background: var(--bg-subtle);
  color: var(--link-color);
}
.excel-results__expanded {
  background: var(--bg-subtle);
}
.excel-results__pagination,
.excel-results__pagination > div {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.excel-results__pagination {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
</style>

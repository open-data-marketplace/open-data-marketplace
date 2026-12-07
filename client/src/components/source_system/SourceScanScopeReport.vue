<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { Download, Search } from '@lucide/vue';
import { exportScopeReport, getScopeReport } from '../../services/sourceOperationHistory';
import type { ScanScopeReportPage } from '../../services/generated/scan_scope_report_page';
import type { ScopeReportFilters } from '../../services/generated/scope_report_filters';
import SourceScanScopeRow from './SourceScanScopeRow.vue';
import './source-scan-scope-report.css';

const props = defineProps<{ sourceId: number; operationId: number }>();
const emit = defineEmits<{ assessment: [complete: boolean] }>();
const draft = ref('');
const search = ref('');
const status = ref<NonNullable<ScopeReportFilters['status']> | ''>('');
const changesOnly = ref(false);
const sort = ref<NonNullable<ScopeReportFilters['sort']>>('started');
const limit = ref(25);
const offset = ref(0);
const page = ref<ScanScopeReportPage | null>(null);
const loading = ref(false);
const error = ref('');
const exportError = ref('');
const exporting = ref(false);
let controller: AbortController | undefined;
let searchTimer: ReturnType<typeof setTimeout> | undefined;
const exportController = new AbortController();
const filters = computed<ScopeReportFilters>(() => ({
  search: search.value,
  status: status.value || undefined,
  changes_only: changesOnly.value,
  sort: sort.value,
  limit: limit.value,
}));
const statusLabels = {
  completed: 'Completed',
  processing: 'Processing',
  warning: 'Needs attention',
  failed: 'Failed',
  cancelled: 'Cancelled',
  skipped: 'Skipped',
  unknown: 'Not recorded',
};
async function load() {
  controller?.abort();
  const request = new AbortController();
  controller = request;
  loading.value = true;
  error.value = '';
  try {
    const result = await getScopeReport(
      props.sourceId,
      props.operationId,
      { ...filters.value, offset: offset.value },
      request.signal,
    );
    if (!request.signal.aborted) {
      page.value = result;
      emit('assessment', !!result.missing_assessed);
    }
  } catch (reason) {
    if (!request.signal.aborted)
      error.value = reason instanceof Error ? reason.message : 'Scope results could not be loaded.';
  } finally {
    if (!request.signal.aborted) loading.value = false;
  }
}
async function download() {
  exporting.value = true;
  exportError.value = '';
  try {
    await exportScopeReport(
      props.sourceId,
      props.operationId,
      filters.value,
      exportController.signal,
    );
  } catch (reason) {
    if (!exportController.signal.aborted)
      exportError.value =
        reason instanceof Error ? reason.message : 'Scope export failed. Please retry.';
  } finally {
    exporting.value = false;
  }
}
watch(draft, () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    search.value = draft.value.trim();
  }, 250);
});
watch(filters, () => {
  offset.value = 0;
});
watch([filters, offset, () => props.operationId, () => props.sourceId], load, { immediate: true });
onBeforeUnmount(() => {
  controller?.abort();
  exportController.abort();
  clearTimeout(searchTimer);
});
</script>
<template>
  <section class="scope-report" aria-label="Scanned catalogs and schemas">
    <header class="scope-report-heading">
      <div>
        <h3>Scanned catalogs and schemas</h3>
        <p>Retained scope results and processing milestones</p>
      </div>
      <button
        type="button"
        class="button button-secondary"
        :disabled="exporting || !page?.available"
        @click="download"
      >
        <Download :size="16" aria-hidden="true" />
        {{ exporting ? 'Exporting…' : 'Export filtered CSV' }}
      </button>
    </header>
    <p v-if="exportError" role="alert" class="scope-report-error">{{ exportError }}</p>
    <div class="scope-report-filters">
      <label class="scope-report-search">
        <span class="sr-only">Search catalogs and schemas</span>
        <Search :size="16" aria-hidden="true" />
        <input
          v-model="draft"
          type="search"
          maxlength="255"
          placeholder="Search catalogs or schemas"
        />
      </label>
      <label>
        <span class="sr-only">Scope status</span>
        <select v-model="status" aria-label="Scope status">
          <option value="">All statuses</option>
          <option v-for="value in page?.status_options || []" :key="value" :value="value">
            {{ statusLabels[value] }}
          </option>
        </select>
      </label>
      <label class="scope-report-changes"
        ><input v-model="changesOnly" type="checkbox" /> Scopes with changes</label
      >
      <label>
        <span class="sr-only">Sort scopes</span>
        <select v-model="sort" aria-label="Sort scopes">
          <option value="started">Start time</option>
          <option value="name">Name</option>
          <option value="status">Status</option>
        </select>
      </label>
    </div>
    <div v-if="error" class="scope-report-message" role="alert">
      {{ error }}
      <button type="button" class="button button-secondary" @click="load">
        Retry scope results
      </button>
    </div>
    <p v-else-if="loading" class="scope-report-message" role="status">Loading scope results…</p>
    <p v-else-if="!page?.available" class="scope-report-message">
      Not recorded. No retained namespace results are available for this scan.
    </p>
    <p v-else-if="!page.items.length" class="scope-report-message" role="status">
      No scopes match these filters.
    </p>
    <div
      v-else
      class="scope-report-scroll"
      role="region"
      aria-label="Scanned scopes table"
      tabindex="0"
    >
      <table class="scope-report-table">
        <caption class="sr-only">
          Committed metadata Asset results. Parent rows include all retained descendants; do not add
          them to child rows.
        </caption>
        <thead>
          <tr>
            <th scope="col">Catalog / schema</th>
            <th scope="col">Status</th>
            <th scope="col">Started / finished</th>
            <th scope="col">Duration</th>
            <th
              v-for="label in ['Observed', 'Created', 'Updated', 'Unchanged', 'Marked missing']"
              :key="label"
              scope="col"
              class="scope-number"
            >
              {{ label }}
            </th>
            <th scope="col">Information</th>
          </tr>
        </thead>
        <tbody>
          <SourceScanScopeRow
            v-for="row in page.items"
            :key="`${row.scope_id}:${JSON.stringify(filters)}`"
            :row="row"
            :source-id="sourceId"
            :operation-id="operationId"
            :filters="filters"
            :depth="0"
          />
        </tbody>
      </table>
    </div>
    <div class="scope-report-notes">
      <p>
        Metadata Assets, not source rows. Observed counts successfully applied metadata; received
        discovery records are separate timeline evidence.
      </p>
      <p>
        Parent rollups include all retained descendants, each Asset once. * Partial assessment;
        numeric missing counts are known subtotals only.
      </p>
      <p>
        Filters select direct scope records; parents provide context. Sorted by first recorded
        evidence by default; processing may overlap. Times are not provider request timings.
      </p>
    </div>
    <footer class="scope-report-pagination">
      <span role="status">{{
        page?.total
          ? `${offset + 1}–${Math.min(offset + limit, page.total)} of ${page.total} top-level scopes`
          : '0 top-level scopes'
      }}</span>
      <label
        ><span class="sr-only">Scope page size</span
        ><select v-model.number="limit" aria-label="Scope page size">
          <option :value="10">10 per page</option>
          <option :value="25">25 per page</option>
          <option :value="50">50 per page</option>
          <option :value="100">100 per page</option>
        </select></label
      >
      <button
        type="button"
        class="button button-secondary"
        :disabled="loading || offset === 0"
        @click="offset -= limit"
      >
        Previous scopes
      </button>
      <button
        type="button"
        class="button button-secondary"
        :disabled="loading || offset + limit >= (page?.total || 0)"
        @click="offset += limit"
      >
        Next scopes
      </button>
    </footer>
  </section>
</template>

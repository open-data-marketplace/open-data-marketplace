<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue';
import { getSourceScanScopes } from '../../services/sourceScanProgress';
import type { ScanScopeProgress } from '../../services/generated/scan_scope_progress';
import type { ScanScopeProgressPage } from '../../services/generated/scan_scope_progress_page';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';

const props = defineProps<{
  sourceId: number;
  runId: number;
  revision: number;
  runStatus?: string;
  active: boolean;
}>();
const search = ref('');
const status = ref<NonNullable<ScanScopeProgress['status']> | ''>('');
const changesOnly = ref(false);
const offset = ref(0);
const page = ref<ScanScopeProgressPage | null>(null);
const loading = ref(false);
const error = ref('');
let controller: AbortController | undefined;
let delay: ReturnType<typeof setTimeout> | undefined;

async function refresh() {
  // Snapshots replace rows without remounting the panel, resetting filters, or adding replayed counts.
  controller?.abort();
  if (!props.active) return;
  const request = new AbortController();
  controller = request;
  loading.value = true;
  error.value = '';
  try {
    const result = await getSourceScanScopes(
      props.sourceId,
      props.runId,
      {
        search: search.value,
        status: status.value,
        changesOnly: changesOnly.value,
        offset: offset.value,
      },
      request.signal,
    );
    if (!request.signal.aborted) page.value = result;
  } catch {
    if (!request.signal.aborted)
      error.value = 'Scope progress is unavailable. Retry to view committed scope results.';
  } finally {
    if (!request.signal.aborted) loading.value = false;
  }
}
watch(
  () => [props.sourceId, props.runId],
  () => {
    // A different scan starts a separate browsing session; live revisions do not.
    search.value = '';
    status.value = '';
    changesOnly.value = false;
    offset.value = 0;
    page.value = null;
  },
);
watch(() => [props.active, props.revision, props.runStatus, props.runId, offset.value], refresh, {
  immediate: true,
});
watch([search, status, changesOnly], () => {
  // Coalesce typing without losing the user's current selection on the next worker update.
  clearTimeout(delay);
  delay = setTimeout(() => {
    if (offset.value) offset.value = 0;
    else void refresh();
  }, 200);
});
onBeforeUnmount(() => {
  controller?.abort();
  clearTimeout(delay);
});
function count(value: number | undefined) {
  return value == null ? 'Unavailable' : value.toLocaleString();
}
function duration(value: number | null | undefined) {
  return value == null
    ? 'Unavailable'
    : `${(value / 1000).toLocaleString(undefined, { maximumFractionDigits: 2 })} s`;
}
function completed(value: string | null | undefined) {
  return value ? new Date(value).toLocaleTimeString() : '—';
}
function tone(value: ScanScopeProgress['status']) {
  return value === 'completed'
    ? 'success'
    : value === 'failed'
      ? 'danger'
      : value === 'warning'
        ? 'warning'
        : value === 'processing'
          ? 'info'
          : 'neutral';
}
</script>

<template>
  <section data-testid="processed-scopes-panel" aria-label="Processed scopes" :aria-busy="loading">
    <div class="scope-toolbar">
      <label class="scope-search">
        <span class="sr-only">Search catalog or schema</span>
        <input
          v-model="search"
          type="search"
          maxlength="255"
          placeholder="Search catalog or schema"
        />
      </label>
      <select v-model="status" aria-label="Filter by scan status">
        <option value="">All statuses</option>
        <option value="processing">Processing</option>
        <option value="completed">Completed</option>
        <option value="warning">Warning</option>
        <option value="failed">Failed</option>
        <option value="cancelled">Cancelled</option>
      </select>
      <label class="scope-changes"
        ><input v-model="changesOnly" type="checkbox" /> Show changes only</label
      >
    </div>
    <p class="scope-note">
      Counts reflect committed scope outcomes. Catalog-only rows exclude their schemas. Durations
      measure committed processing, not provider discovery.
    </p>
    <p v-if="error" role="alert">
      {{ error }}
      <button type="button" class="button button-secondary" @click="refresh">Retry</button>
    </p>
    <p v-if="!page && loading">Loading scope progress…</p>
    <p v-else-if="page && !page.total" class="scope-note">No scopes match these filters.</p>
    <MarketplaceTableSurface v-if="page?.items.length" label="Catalog and schema progress" compact>
      <thead>
        <tr>
          <th scope="col">Status</th>
          <th scope="col">Catalog</th>
          <th scope="col">Schema</th>
          <th scope="col">Discovered</th>
          <th scope="col">Created</th>
          <th scope="col">Updated</th>
          <th scope="col">Unchanged</th>
          <th scope="col">Duration</th>
          <th scope="col">Completed</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="scope in page.items"
          :key="scope.scope_id"
          :class="{ 'scope-processing': scope.status === 'processing' }"
        >
          <td>
            <MarketplaceStatusBadge
              :label="
                scope.status === 'processing'
                  ? 'Processing'
                  : scope.status === 'completed'
                    ? 'Completed'
                    : scope.status === 'failed'
                      ? 'Failed'
                      : scope.status === 'warning'
                        ? 'Warning'
                        : 'Cancelled'
              "
              :tone="tone(scope.status)"
              with-indicator
            />
          </td>
          <td>
            <strong class="scope-name" :title="scope.catalog_name">{{ scope.catalog_name }}</strong>
          </td>
          <td>
            <strong class="scope-name" :title="scope.schema_name ?? 'Catalog only'">{{
              scope.schema_name ?? 'Catalog only'
            }}</strong>
          </td>
          <td>{{ count(scope.discovered) }}</td>
          <td>{{ count(scope.created) }}</td>
          <td>{{ count(scope.updated) }}</td>
          <td>{{ count(scope.unchanged) }}</td>
          <td>{{ scope.status === 'processing' ? 'Running' : duration(scope.duration_ms) }}</td>
          <td>
            <time
              v-if="scope.completed_at"
              :datetime="scope.completed_at"
              :title="new Date(scope.completed_at).toLocaleString()"
              >{{ completed(scope.completed_at) }}</time
            ><span v-else>—</span>
          </td>
        </tr>
      </tbody>
    </MarketplaceTableSurface>
    <div v-if="page && page.total > 50" class="scope-pagination" aria-label="Scope pages">
      <span
        >{{ count(offset + 1) }}–{{ count(Math.min(offset + 50, page.total)) }} of
        {{ count(page.total) }} scopes</span
      >
      <button
        type="button"
        class="button button-secondary"
        :disabled="offset === 0"
        @click="offset -= 50"
      >
        Previous
      </button>
      <button
        type="button"
        class="button button-secondary"
        :disabled="offset + 50 >= page.total"
        @click="offset += 50"
      >
        Next
      </button>
    </div>
  </section>
</template>

<style scoped>
.scope-toolbar,
.scope-pagination {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
  margin-block: var(--space-4);
}
.scope-search {
  flex: 1 1 auto;
  min-width: 0;
}
.scope-toolbar input[type='search'],
.scope-toolbar select {
  width: 100%;
  min-height: var(--space-8);
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
}
.scope-toolbar select {
  width: auto;
}
.scope-changes {
  display: inline-flex;
  min-height: var(--space-8);
  align-items: center;
  gap: var(--space-2);
}
.scope-note {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
:deep(.marketplace-table) {
  min-width: var(--usage-review-dialog-width);
}
:deep(th:nth-child(2)),
:deep(th:nth-child(3)) {
  width: 16%;
}
:deep(td:nth-child(n + 4)),
:deep(th:nth-child(n + 4)) {
  text-align: end;
  font-variant-numeric: tabular-nums;
}
:deep(td) {
  height: var(--space-8);
}
.scope-name {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.scope-processing {
  background: var(--status-info-bg);
  box-shadow: inset var(--focus-width) 0 0 var(--status-info);
}
.scope-toolbar :focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-width);
}
</style>

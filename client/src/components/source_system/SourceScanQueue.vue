<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { ArrowRight, Check, CircleX, Clock3, Play, RefreshCw, Search } from '@lucide/vue';
import AppSelect from '../shared/AppSelect.vue';
import MarketplaceConfirmationDialog from '../shared/MarketplaceConfirmationDialog.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import SourceScanProgressDialog from './SourceScanProgressDialog.vue';
import { usePersistentViewState } from '../../composables/usePersistentViewState';
import { useSourceScanProgress } from '../../composables/useSourceScanProgress';
import { getSourceSyncRun } from '../../services/sourceSystems';
import { cancelQueuedScan, getScanQueue, searchQueueSources } from '../../services/scanQueue';
import { ApiError } from '../../services/auth';
import { scanDate, scanStatus, scanTrigger } from './scanHistory';
import type { ScanQueueItem } from '../../services/generated/scan_queue_item';
import type { ScanQueuePage } from '../../services/generated/scan_queue_page';
import type { SourceSystemSyncRunRead } from '../../services/generated/source_system_sync_run_read';

defineEmits<{ navigate: [route: string] }>();
const data = ref<ScanQueuePage | null>(null);
const loading = ref(false);
const error = ref('');
const actionError = ref('');
const notice = ref('');
const search = ref('');
const sourceId = ref<number | null>(null);
const status = ref<SourceSystemSyncRunRead['status'] | ''>('');
const trigger = ref<SourceSystemSyncRunRead['trigger_type'] | ''>('');
const period = ref<'all' | 'today' | 'week'>('all');
const offset = ref(0);
// The default queue includes every request the viewer can access.
const hasFilters = computed(() =>
  Boolean(
    search.value.trim() ||
    sourceId.value ||
    status.value ||
    trigger.value ||
    period.value !== 'all',
  ),
);

function clearFilters() {
  // Restore the full queue and let its filters reload the first page.
  search.value = status.value = trigger.value = '';
  sourceId.value = null;
  period.value = 'all';
}
// Restore filters before installing reset/request watchers; reload must not silently change the user's queue view.
usePersistentViewState(
  ['admin/technical-metadata/scan-queue'],
  { q: search, source: sourceId, status, trigger, period, offset },
  {
    status: {
      values: ['', 'queued', 'running', 'succeeded', 'partially_succeeded', 'failed', 'cancelled'],
    },
    trigger: { values: ['', 'manual', 'scheduled', 'api'] },
    period: { values: ['all', 'today', 'week'] },
    offset: { step: 8 },
  },
);
let revision = 0;
let disposed = false;
let timer: ReturnType<typeof setTimeout> | undefined;
let debounce: ReturnType<typeof setTimeout> | undefined;
let controller: AbortController | undefined;
const now = ref(Date.now());
const confirm = ref<ScanQueueItem | null>(null);
const cancelling = ref(false);
const detail = ref<ScanQueueItem | null>(null);
const detailLoading = ref<number | null>(null);
const run = ref<SourceSystemSyncRunRead | null>(null);
const { open, progress, connectionError, monitor, reconnect, reset } = useSourceScanProgress(
  () => detail.value?.source_system_id ?? 0,
  run,
  async () => {
    await load(true);
  },
);
const cards = computed(() => [
  { label: 'Running', value: data.value?.summary.running, icon: Play, tone: 'info' },
  { label: 'Queued', value: data.value?.summary.queued, icon: Clock3, tone: 'warning' },
  {
    label: 'Succeeded today',
    value: data.value?.summary.succeeded_today,
    icon: Check,
    tone: 'success',
  },
  {
    label: 'Cancelled today',
    value: data.value?.summary.cancelled_today,
    icon: CircleX,
    tone: 'neutral',
  },
]);
async function load(quiet = false) {
  // Polling observes committed results only and never submits work; late responses cannot replace newer filters.
  const current = ++revision;
  controller?.abort();
  const active = new AbortController();
  controller = active;
  clearTimeout(timer);
  if (!quiet || !data.value) loading.value = true;
  try {
    const result = await getScanQueue(
      {
        search: search.value,
        sourceId: sourceId.value,
        status: status.value,
        trigger: trigger.value,
        period: period.value,
        offset: offset.value,
      },
      active.signal,
    );
    if (disposed || current !== revision) return;
    if (!result.items.length && result.total && offset.value >= result.total) {
      offset.value = Math.floor((result.total - 1) / 8) * 8;
      return;
    }
    data.value = result;
    if (
      result.selected_source &&
      !sourceChoices.value.some((s) => s.value === result.selected_source?.id)
    )
      sourceChoices.value.push({
        value: result.selected_source.id,
        label: result.selected_source.name,
      });
    now.value = new Date(
      `${result.as_of}${/Z|[+-]\d\d:\d\d$/.test(result.as_of) ? '' : 'Z'}`,
    ).getTime();
    error.value = '';
  } catch {
    if (!disposed && current === revision && !active.signal.aborted)
      error.value =
        'Unable to refresh the scan queue. Previously loaded results may be out of date. Retry to check current status.';
  } finally {
    if (!disposed && current === revision) {
      loading.value = false;
      timer = setTimeout(() => {
        if (document.visibilityState === 'visible') void load(true);
        else schedule();
      }, 5000);
    }
  }
}
function schedule() {
  // Hidden browser tabs avoid background traffic and resume observation when visible.
  timer = setTimeout(() => {
    if (document.visibilityState === 'visible') void load(true);
    else schedule();
  }, 5000);
}
async function sourceOptions(query: string, signal?: AbortSignal) {
  // Each option search is server bounded; the default covers all Sources, not only the current result page.
  return [
    { value: null, label: 'All sources' },
    ...(await searchQueueSources(query, signal)).map((s) => ({ value: s.id, label: s.name })),
  ];
}
const sourceChoices = ref<Array<{ value: number | null; label: string }>>([
  { value: null, label: 'All sources' },
]);
const sourceError = ref('');
async function loadSourceOptions() {
  // A restored source filter needs its real label; option failure is visible rather than silently clearing selection.
  try {
    const options = await sourceOptions('');
    if (disposed) return;
    sourceChoices.value = [
      ...options,
      ...sourceChoices.value.filter(
        (s) => s.value === sourceId.value && !options.some((o) => o.value === s.value),
      ),
    ];
    sourceError.value = '';
  } catch {
    sourceError.value = 'Unable to load source options. Search to retry.';
  }
}
function tone(row: ScanQueueItem) {
  return row.status === 'queued'
    ? 'warning'
    : row.status === 'running'
      ? 'info'
      : row.status === 'succeeded'
        ? 'success'
        : row.status === 'failed'
          ? 'danger'
          : row.status === 'partially_succeeded'
            ? 'warning'
            : 'neutral';
}
function phase(row: ScanQueueItem) {
  // Display authored processing states; never render provider messages or fabricate a percentage.
  if (row.status === 'queued')
    return row.waiting_for_id ? `Waiting for #${row.waiting_for_id}` : 'Waiting for a worker';
  if (row.status === 'cancelled' && !row.started_at) return 'Cancelled before starting';
  if (row.status === 'running' && row.source_type === 'soda')
    return (
      {
        preparing: 'Preparing quality scan',
        reading: 'Reading latest quality evaluations',
        saving: 'Saving matched quality evidence',
      }[row.phase ?? ''] ?? 'Processing quality evidence'
    );
  return row.status === 'running'
    ? ({
        preparing: 'Preparing scan',
        reading: 'Discovering and comparing metadata',
        saving: 'Applying metadata',
        reconciling: 'Finalizing scan',
        lineage: 'Collecting lineage',
      }[row.phase ?? ''] ?? 'Processing metadata')
    : '';
}
function elapsed(row: ScanQueueItem) {
  // Elapsed and waiting clocks are observations, not completion estimates; API timestamps without zones are UTC.
  const parse = (value: string) =>
    new Date(`${value}${/Z|[+-]\d\d:\d\d$/.test(value) ? '' : 'Z'}`).getTime();
  if (!row.started_at && row.status !== 'queued') return 'Not started';
  const seconds = Math.max(
    0,
    Math.floor(
      ((row.completed_at ? parse(row.completed_at) : now.value) -
        parse(row.started_at ?? row.created_at)) /
        1000,
    ),
  );
  const duration =
    seconds >= 3600
      ? `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`
      : seconds >= 60
        ? `${Math.floor(seconds / 60)}m ${seconds % 60}s`
        : `${seconds}s`;
  return row.status === 'queued' ? `Waiting ${duration}` : duration;
}
async function cancel(accepted: boolean) {
  // Keep the row as a cancelled history entry; the backend rechecks that execution did not win the race.
  if (!accepted) {
    confirm.value = null;
    return;
  }
  const target = confirm.value;
  if (!target || cancelling.value) return;
  cancelling.value = true;
  actionError.value = '';
  try {
    await cancelQueuedScan(target.id);
    notice.value = `Request #${target.id} cancelled. Its history is retained.`;
    confirm.value = null;
    await load(true);
  } catch (caught) {
    actionError.value =
      caught instanceof ApiError && caught.status === 409
        ? 'This request is no longer waiting. It was not cancelled; refresh to see its current status.'
        : 'Cancellation could not be confirmed. Refresh before retrying.';
    confirm.value = null;
  } finally {
    cancelling.value = false;
  }
}
async function showDetails(row: ScanQueueItem) {
  // Reuse the established progress/history dialog and its authorized stream, never start another execution.
  reset();
  detail.value = row;
  detailLoading.value = row.id;
  try {
    const result = await getSourceSyncRun(row.source_system_id, row.id);
    if (disposed || detail.value?.id !== row.id) return;
    run.value = result;
    open.value = true;
    monitor(row.id);
  } catch {
    if (!disposed) actionError.value = 'Unable to open scan details. Retry from this request.';
  } finally {
    if (detail.value?.id === row.id) detailLoading.value = null;
  }
}
watch([search, sourceId, status, trigger, period], () => {
  offset.value = 0;
  clearTimeout(debounce);
  debounce = setTimeout(() => void load(), 250);
});
watch(offset, () => {
  clearTimeout(debounce);
  void load();
});
void load();
void loadSourceOptions();
onBeforeUnmount(() => {
  disposed = true;
  revision += 1;
  controller?.abort();
  clearTimeout(timer);
  clearTimeout(debounce);
});
</script>

<template>
  <section class="scan-queue" aria-labelledby="scan-queue-title">
    <header class="scan-queue-header">
      <div>
        <h2 id="scan-queue-title">Scan queue</h2>
        <p>
          Track scan requests across all source systems. Cancel queued requests without deleting
          their history.
        </p>
      </div>
      <div class="scan-queue-refresh">
        <span>{{
          loading ? 'Refreshing…' : data ? `Updated ${scanDate(data.as_of)}` : 'Not loaded'
        }}</span
        ><button type="button" class="button secondary-button" :disabled="loading" @click="load()">
          <RefreshCw :size="16" aria-hidden="true" />Refresh
        </button>
      </div>
    </header>
    <div v-if="error || actionError" class="scan-queue-message" role="alert">
      {{ actionError || error
      }}<button type="button" class="button secondary-button" @click="load()">Retry</button>
    </div>
    <p v-if="notice" role="status" class="scan-queue-message">{{ notice }}</p>
    <div class="scan-queue-cards" aria-label="Scan summary">
      <article
        v-for="card in cards"
        :key="card.label"
        class="scan-queue-card"
        :class="`scan-queue-card--${card.tone}`"
      >
        <span class="scan-queue-card-icon"
          ><component :is="card.icon" :size="24" aria-hidden="true"
        /></span>
        <div>
          <span>{{ card.label }}</span
          ><strong>{{ card.value == null ? '—' : card.value.toLocaleString() }}</strong>
        </div>
      </article>
    </div>
    <p class="scan-queue-context">
      Summary across all sources · Completed-today counters use UTC · Active scans include ongoing
      discovery and finalization
    </p>
    <div class="scan-queue-filters">
      <label class="scan-queue-search"
        ><Search :size="18" aria-hidden="true" /><input
          v-model="search"
          type="search"
          aria-label="Search scan requests"
          placeholder="Search source or request ID…"
      /></label>
      <AppSelect
        id="scan-queue-source"
        v-model="sourceId"
        label="Source system"
        label-hidden
        :options="sourceChoices"
        :remote-search="sourceOptions"
        :error="sourceError"
        searchable
        search-placeholder="Search source systems…"
      />
      <label class="scan-queue-select"
        ><span class="sr-only">Status</span
        ><select v-model="status" aria-label="Scan status">
          <option value="">All statuses</option>
          <option value="running">Running</option>
          <option value="queued">Queued</option>
          <option value="succeeded">Succeeded</option>
          <option value="partially_succeeded">Partially succeeded</option>
          <option value="failed">Failed</option>
          <option value="cancelled">Cancelled</option>
        </select></label
      >
      <label class="scan-queue-select"
        ><span class="sr-only">Trigger</span
        ><select v-model="trigger" aria-label="Scan trigger">
          <option value="">All triggers</option>
          <option value="manual">Manual</option>
          <option value="scheduled">Scheduled</option>
          <option value="api">API</option>
        </select></label
      >
      <label class="scan-queue-select"
        ><span class="sr-only">Requested date</span
        ><select v-model="period" aria-label="Requested date">
          <option value="all">All time</option>
          <option value="today">Today (UTC)</option>
          <option value="week">Last 7 days (UTC)</option>
        </select></label
      >
    </div>
    <div :aria-busy="loading">
      <MarketplaceTableSurface label="Scan requests" compact>
        <table class="marketplace-table scan-queue-table">
          <thead>
            <tr>
              <th scope="col">Request</th>
              <th scope="col">Source system / Scope</th>
              <th scope="col">Trigger / Requested by</th>
              <th scope="col">Status</th>
              <th scope="col">Requested</th>
              <th scope="col">Duration / Waiting</th>
              <th scope="col" class="scan-queue-actions">Actions</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in data?.items ?? []" :key="row.id">
              <td>
                <strong>#{{ row.id }}</strong>
              </td>
              <td>
                <a
                  :href="`#admin/technical-metadata/source-systems/${row.source_system_id}`"
                  @click.prevent="
                    $emit(
                      'navigate',
                      `admin/technical-metadata/source-systems/${row.source_system_id}`,
                    )
                  "
                  >{{ row.source_name }}</a
                ><span class="scan-queue-secondary">{{ row.scope_label }}</span>
              </td>
              <td>
                <strong>{{ scanTrigger(row) }}</strong
                ><span class="scan-queue-secondary">{{ row.requested_by }}</span>
              </td>
              <td>
                <MarketplaceStatusBadge :label="scanStatus(row.status)" :tone="tone(row)" /><span
                  v-if="phase(row)"
                  class="scan-queue-secondary"
                  >{{ phase(row) }}</span
                >
              </td>
              <td>{{ scanDate(row.created_at) }}</td>
              <td>{{ elapsed(row) }}</td>
              <td class="scan-queue-actions">
                <button
                  v-if="row.can_cancel"
                  type="button"
                  class="button secondary-button"
                  :aria-label="`Cancel request #${row.id}`"
                  @click="confirm = row"
                >
                  Cancel request</button
                ><button
                  type="button"
                  class="scan-queue-details"
                  :disabled="detailLoading === row.id"
                  :aria-label="`View details for request #${row.id}`"
                  @click="showDetails(row)"
                >
                  {{ detailLoading === row.id ? 'Loading…' : 'View details'
                  }}<ArrowRight :size="16" aria-hidden="true" />
                </button>
              </td>
            </tr>
            <tr v-if="!loading && !error && data && !data.items.length">
              <td colspan="7" class="scan-queue-empty marketplace-empty-row">
                <span class="marketplace-empty-message">{{
                  hasFilters
                    ? 'No scan requests match your filters.'
                    : 'No scan requests yet. Scheduled and manual scans appear here once requested.'
                }}</span>
                <button v-if="hasFilters" type="button" class="text-link" @click="clearFilters">
                  Clear filters
                </button>
              </td>
            </tr>
            <tr v-if="loading && !data">
              <td colspan="7" class="scan-queue-empty" role="status">Loading scan requests…</td>
            </tr>
          </tbody>
        </table>
      </MarketplaceTableSurface>
      <TechnicalMetadataPagination
        v-if="data"
        :offset="offset"
        :count="data.items.length"
        :total="data.total"
        :page-size="8"
        singular="request"
        plural="requests"
        :loading="loading"
        @page="offset = ($event - 1) * 8"
      />
    </div>
    <MarketplaceConfirmationDialog
      :open="!!confirm"
      :title="`Cancel queued request #${confirm?.id ?? ''}?`"
      :message="`The scan for ${confirm?.source_name ?? 'this source'} will not start. Its request and cancellation history will be retained.`"
      confirm-label="Cancel request"
      cancel-label="Keep queued"
      :confirm-disabled="cancelling"
      danger
      @decide="cancel"
    />
    <SourceScanProgressDialog
      :open="open"
      :source-name="detail?.source_name ?? 'Source system'"
      :connector-type="detail?.source_type"
      :run="run"
      :progress="progress"
      :submitting="false"
      :connection-error="connectionError"
      start-error=""
      :can-cancel="false"
      @close="
        open = false;
        reset();
      "
      @reconnect="reconnect"
    />
  </section>
</template>

<style scoped>
.scan-queue {
  padding: var(--space-6);
  min-width: 0;
}
.scan-queue-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: var(--space-4);
  margin-bottom: var(--space-5);
}
.scan-queue-header h2 {
  margin: 0 0 var(--space-2);
  font-size: var(--font-size-section-heading);
  color: var(--fg-primary);
}
.scan-queue-header p,
.scan-queue-context {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.scan-queue-refresh {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-shrink: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.scan-queue button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
}
.scan-queue-cards {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-4);
}
.scan-queue-card {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-subtle);
}
.scan-queue-card strong {
  display: block;
  font-size: var(--font-size-section-heading);
  color: var(--fg-primary);
}
.scan-queue-card-icon {
  display: grid;
  place-items: center;
  padding: var(--space-3);
  border-radius: var(--radius-pill);
  background: var(--bg-surface);
}
.scan-queue-card--info {
  color: var(--status-info);
  background: var(--status-info-bg);
}
.scan-queue-card--warning {
  color: var(--status-warning);
  background: var(--status-warning-bg);
}
.scan-queue-card--success {
  color: var(--status-success);
  background: var(--status-success-bg);
}
.scan-queue-context {
  margin: var(--space-3) 0 var(--space-5);
}
.scan-queue-filters {
  display: grid;
  grid-template-columns: minmax(14rem, 2fr) minmax(12rem, 1fr) repeat(3, minmax(9rem, 1fr));
  gap: var(--space-3);
  margin-bottom: var(--space-4);
}
.scan-queue-search {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: 0 var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  color: var(--fg-secondary);
}
.scan-queue-search input {
  width: 100%;
  min-width: 0;
  border: 0;
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  padding: var(--space-3) 0;
}
.scan-queue-select select {
  width: 100%;
  height: 100%;
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
}
.scan-queue-table {
  min-width: 70rem;
}
.scan-queue-table a {
  font-weight: var(--font-weight-semibold);
  color: var(--fg-primary);
}
.scan-queue-secondary {
  display: block;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  margin-top: var(--space-1);
  overflow-wrap: anywhere;
}
.scan-queue-actions {
  text-align: right;
  white-space: nowrap;
}
.scan-queue-actions button + button {
  margin-top: var(--space-2);
}
.scan-queue .scan-queue-details {
  display: flex;
  margin-left: auto;
  border: 0;
  padding: var(--space-2) 0;
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  font-weight: var(--font-weight-semibold);
  cursor: pointer;
}
.scan-queue-message {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-3);
  margin: 0 0 var(--space-4);
  background: var(--status-info-bg);
  border-radius: var(--radius-md);
}
.scan-queue-message[role='alert'] {
  color: var(--status-danger);
  background: var(--status-danger-bg);
}
.scan-queue-empty {
  color: var(--fg-secondary);
}
.scan-queue-empty:where(:not(.marketplace-empty-row)) {
  padding: var(--space-8);
  text-align: center;
}
@media (max-width: 75rem) {
  .scan-queue-filters {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  .scan-queue-search {
    grid-column: span 2;
  }
  .scan-queue-header {
    flex-wrap: wrap;
  }
}
@media (max-width: 40rem) {
  .scan-queue {
    padding: var(--space-4);
  }
  .scan-queue-cards {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .scan-queue-filters {
    grid-template-columns: 1fr;
  }
  .scan-queue-search {
    grid-column: auto;
  }
  .scan-queue-refresh {
    flex-wrap: wrap;
  }
  .scan-queue-card {
    gap: var(--space-2);
    padding: var(--space-3);
  }
}
</style>

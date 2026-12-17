<script setup lang="ts">
import { Clock, TriangleAlert, CircleCheck, CircleX, FileText, Table2 } from '@lucide/vue';
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import {
  listOperationHistory,
  getOperationHistory,
  exportOperationHistory,
  type ScanHistoryRead,
  type ScanHistoryFilters,
} from '../../services/sourceOperationHistory';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import SourceOperationDetail from './SourceOperationDetail.vue';
import SourceScanHistory from './SourceScanHistory.vue';
import { scanDate, scanStatus, scanStatuses, scanTone } from './scanHistory';
import {
  operationName,
  operationDuration,
  operationRequester,
  operationOrigin,
  operationNumber,
} from './operationHistory';
import './source-operation-history.css';
const props = defineProps<{
  systemId: number;
  refreshKey: number;
  settingsAvailable?: boolean;
  sourceName?: string;
}>();
const legacy = ref(false);
const diagnosticCode = ref('');
const requesterId = ref<number>();
const emit = defineEmits<{ settings: [] }>();
const rows = ref<ScanHistoryRead[]>([]),
  total = ref(0),
  offset = ref(0),
  loading = ref(false),
  error = ref(''),
  search = ref('');
const kind = ref<ScanHistoryFilters['operation']>(),
  status = ref<ScanHistoryFilters['status']>(),
  origin = ref(''),
  since = ref(''),
  until = ref('');
const detail = ref<ScanHistoryRead | null>(null),
  exporting = ref(false);
const drawer = ref<HTMLDialogElement | null>(null);
let detailOpener: HTMLElement | null = null;
// Closing a modal returns keyboard focus to the operation that opened it.
function closeDetail() {
  drawer.value?.close();
  detail.value = null;
  void nextTick(() => detailOpener?.focus());
}
// Open the native dialog after mounting to preserve focus trapping and Escape dismissal.
watch(detail, async (value) => {
  await nextTick();
  if (value && drawer.value && !drawer.value.open) drawer.value.showModal();
});
let controller: AbortController | undefined;
let detailController: AbortController | undefined;
let exportController: AbortController | undefined;
const filters = computed<ScanHistoryFilters>(() => ({
  search: search.value,
  operation: kind.value,
  status: status.value,
  origin: origin.value,
  diagnostic_code: diagnosticCode.value,
  requested_by_id: requesterId.value,
  since: since.value ? new Date(since.value).toISOString() : undefined,
  until: until.value ? new Date(`${until.value}T23:59:59`).toISOString() : undefined,
}));
const latest = computed(() => rows.value[0]);
// Each new query cancels the previous source-scoped request so stale pages cannot replace current results.
async function load() {
  controller?.abort();
  const current = new AbortController();
  controller = current;
  loading.value = true;
  error.value = '';
  try {
    const page = await listOperationHistory(
      props.systemId,
      { ...filters.value, offset: offset.value, limit: 8 },
      current.signal,
    );
    if (!current.signal.aborted) {
      rows.value = page.items;
      total.value = page.total;
    }
  } catch {
    if (!current.signal.aborted) {
      rows.value = [];
      total.value = 0;

      detail.value = null;

      error.value = 'Unable to load scan history. Check your access and retry.';
    }
  } finally {
    if (!current.signal.aborted) loading.value = false;
  }
}
async function open(operation: Pick<ScanHistoryRead, 'id'>) {
  detailOpener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  // A newer detail request supersedes previous navigation.
  detailController?.abort();
  const current = new AbortController();
  detailController = current;
  error.value = '';
  try {
    const result = await getOperationHistory(props.systemId, operation.id, current.signal);
    if (!current.signal.aborted) detail.value = result;
  } catch {
    if (!current.signal.aborted) error.value = 'Unable to load operation details. Please retry.';
  }
}
async function download() {
  // Navigation cancels every export page before a download can be published.
  exportController?.abort();
  const current = new AbortController();
  exportController = current;
  exporting.value = true;
  error.value = '';
  try {
    await exportOperationHistory(props.systemId, filters.value, current.signal);
  } catch {
    if (!current.signal.aborted) error.value = 'Unable to export scan history. Please retry.';
  } finally {
    exporting.value = false;
  }
}
watch([filters], () => {
  offset.value = 0;
  void load();
});
watch(
  () => [props.systemId, props.refreshKey],
  () => {
    detailController?.abort();
    exportController?.abort();
    legacy.value = false;
    rows.value = [];
    total.value = 0;

    detail.value = null;

    offset.value = 0;
    void load();
    // Follow an Asset revision to the authorized operation within this Source.
    const id = Number(new URLSearchParams(location.hash.split('?')[1]).get('operation'));
    if (Number.isSafeInteger(id) && id > 0) void open({ id });
  },
  { immediate: true },
);
onBeforeUnmount(() => {
  controller?.abort();
  detailController?.abort();
  exportController?.abort();
});
</script>
<template>
  <section class="scan-operation-history" aria-label="Scan and catalog-listing history">
    <p v-if="error" role="alert" class="oph-notice oph-danger">
      {{ error }} <button type="button" class="button button-secondary" @click="load">Retry</button>
    </p>
    <template v-if="legacy"
      ><button type="button" class="button button-secondary" @click="legacy = false">
        Back to operation history</button
      ><SourceScanHistory :system-id="systemId" :refresh-key="refreshKey"
    /></template>
    <template v-else>
      <header class="oph-heading">
        <div>
          <h2>Scan history</h2>
          <p>Scans and catalog listings for this source.</p>
        </div>
        <div class="oph-actions">
          <button
            type="button"
            class="button button-secondary"
            :disabled="exporting"
            @click="download"
          >
            {{ exporting ? 'Exporting…' : 'Export CSV' }}</button
          ><button type="button" class="button button-secondary" :disabled="loading" @click="load">
            Refresh
          </button>
        </div>
      </header>
      <div class="oph-cards oph-summary">
        <article class="oph-card">
          <component
            :is="
              latest?.status === 'failed'
                ? CircleX
                : latest?.status === 'partially_succeeded'
                  ? TriangleAlert
                  : latest?.status === 'succeeded'
                    ? CircleCheck
                    : Clock
            "
            class="oph-summary-icon"
            :class="{
              'oph-warning-icon': latest?.status === 'partially_succeeded',
              'oph-error-icon': latest?.status === 'failed',
            }"
            aria-hidden="true"
          />
          <div>
            <span
              >Latest
              {{
                latest
                  ? operationName(latest.operation, latest.connector_type).toLowerCase()
                  : 'operation'
              }}</span
            ><strong>{{ latest ? scanStatus(latest.status) : 'No operations' }}</strong>
          </div>
        </article>
        <article class="oph-card">
          <Clock class="oph-summary-icon" aria-hidden="true" />
          <div>
            <span>Duration</span><strong>{{ latest ? operationDuration(latest) : '—' }}</strong>
          </div>
        </article>
        <article class="oph-card">
          <Table2 class="oph-summary-icon" aria-hidden="true" />
          <div>
            <span>{{
              latest?.operation === 'lineage_extraction'
                ? 'Relationships recorded'
                : 'Tables observed'
            }}</span
            ><strong>{{
              operationNumber(
                latest?.operation === 'lineage_extraction'
                  ? latest.counts.relationships_created
                  : latest?.counts.tables_discovered,
              )
            }}</strong>
          </div>
        </article>
        <article class="oph-card">
          <FileText class="oph-summary-icon" aria-hidden="true" />
          <div>
            <span>Diagnostics</span
            ><strong
              >{{ operationNumber(latest?.diagnostics.length) }} groups ·
              {{ operationNumber(latest?.warnings) }} warnings</strong
            >
          </div>
        </article>
      </div>
      <form class="oph-filters" @submit.prevent="load">
        <label
          >Search history<input
            v-model="search"
            type="search"
            placeholder="Search ID, requester or origin" /></label
        ><label
          >Operation<select v-model="kind">
            <option :value="undefined">All operations</option>
            <option value="metadata_scan">Metadata scans</option>
            <option value="catalog_listing">Catalog listings</option>
            <option value="lineage_extraction">Lineage extractions</option>
          </select></label
        ><label
          >Status<select v-model="status">
            <option :value="undefined">All statuses</option>
            <option v-for="value in scanStatuses" :key="value" :value="value">
              {{ scanStatus(value) }}
            </option>
          </select></label
        ><label
          >Origin<select v-model="origin">
            <option value="">All origins</option>
            <option value="manual">Manual</option>
            <option value="api">API</option>
            <option value="scheduled">Scheduled</option>
          </select></label
        >
        <details>
          <summary>More filters</summary>
          <label>Requester ID<input v-model.number="requesterId" type="number" min="1" /></label>
          <label
            >Diagnostic code<input v-model="diagnosticCode" placeholder="e.g. permission_denied"
          /></label>
          <label>From<input v-model="since" type="date" /></label
          ><label>Until<input v-model="until" type="date" /></label>
        </details>
      </form>
      <p v-if="loading" role="status">Loading history…</p>
      <div v-else class="oph-table">
        <table>
          <thead>
            <tr>
              <th>Started</th>
              <th>Operation</th>
              <th>Status</th>
              <th>Duration</th>
              <th>Origin / requester</th>
              <th>Results</th>
              <th>Diagnostics</th>
              <th>Details</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="operation in rows" :key="operation.id">
              <td>
                <strong>#{{ operation.id }}</strong
                ><small>{{ scanDate(operation.started_at || operation.requested_at) }}</small>
              </td>
              <td>{{ operationName(operation.operation, operation.connector_type) }}</td>
              <td>
                <MarketplaceStatusBadge
                  :label="scanStatus(operation.status)"
                  :tone="scanTone(operation.status)"
                />
              </td>
              <td>{{ operationDuration(operation) }}</td>
              <td>
                {{ operationOrigin(operation.origin)
                }}<small>{{ operationRequester(operation) }}</small>
              </td>
              <td>
                <template v-if="operation.operation === 'lineage_extraction'">
                  {{ operationNumber(operation.counts.relationships_created) }} relationships
                  created
                </template>
                <template v-else>
                  {{
                    operationNumber(
                      operation.counts.tables_discovered ?? operation.counts.catalogs_discovered,
                    )
                  }}
                  {{ operation.operation === 'catalog_listing' ? 'catalogs' : 'tables' }}
                  <small v-if="operation.inventory_complete === false">Inventory incomplete</small>
                </template>
              </td>
              <td>
                {{ operationNumber(operation.warnings) }} warnings<small
                  >{{ operationNumber(operation.errors) }} errors</small
                >
              </td>
              <td>
                <button
                  type="button"
                  class="button button-secondary"
                  :aria-label="`View operation ${operation.id}`"
                  @click="open(operation)"
                >
                  View details
                </button>
              </td>
            </tr>
            <tr v-if="!rows.length">
              <td colspan="8">No operations match these filters.</td>
            </tr>
          </tbody>
        </table>
      </div>
      <button type="button" class="oph-legacy button button-secondary" @click="legacy = true">
        View scan activity and lineage history
      </button>
      <footer class="oph-pagination">
        <span
          >{{ total ? offset + 1 : 0 }}–{{ Math.min(offset + 8, total) }} of
          {{ total }} operations</span
        >
        <div class="oph-actions">
          <button
            type="button"
            class="button button-secondary"
            :disabled="offset === 0 || loading"
            @click="
              offset -= 8;
              load();
            "
          >
            Previous</button
          ><button
            type="button"
            class="button button-secondary"
            :disabled="offset + 8 >= total || loading"
            @click="
              offset += 8;
              load();
            "
          >
            Next
          </button>
        </div>
      </footer>
    </template>
    <dialog
      v-if="detail"
      ref="drawer"
      class="oph-modal"
      aria-label="Scan operation details"
      aria-labelledby="scan-operation-title"
      @cancel.prevent="closeDetail"
    >
      <SourceOperationDetail
        :operation="detail"
        :settings-available="settingsAvailable"
        :source-name="sourceName"
        @close="closeDetail"
        @settings="
          closeDetail();
          emit('settings');
        "
      />
    </dialog>
  </section>
</template>

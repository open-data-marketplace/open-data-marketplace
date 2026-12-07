<script setup lang="ts">
import { anonymousVisitor } from '../../services/accessState';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import {
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  Clock3,
  Columns3,
  RefreshCw,
  Search,
  Table2,
} from '@lucide/vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import SourceLineageOutcome from './SourceLineageOutcome.vue';
import SourceScanActivity from './SourceScanActivity.vue';
import { listPublicSourceSyncRuns, listSourceSyncRuns } from '../../services/sourceSystems';
import type { SourceSystemSyncRunRead as Run } from '../../services/generated/source_system_sync_run_read';
import {
  type ScanSummary,
  scanChanges,
  scanDate,
  scanDuration,
  scanMatches,
  scanStatus,
  scanStatuses,
  scanTone,
  scanTrigger,
} from './scanHistory';

const props = defineProps<{
  systemId: number;
  refreshKey: number;
  scopeNotice?: string | null;
  liveRun?: Run | null;
  datasetType?: 'table' | 'collection';
  fieldType?: 'column' | 'field';
  quality?: boolean;
}>();
const rows = ref<ScanSummary[]>([]);
const latest = ref<ScanSummary | null>(null);
const allTotal = ref(0);
const total = ref(0);
const offset = ref(0);
const search = ref('');
const status = ref<Run['status'] | ''>('');
const availableStatuses = computed(() =>
  anonymousVisitor.value
    ? scanStatuses.filter((item) => item !== 'queued' && item !== 'running')
    : scanStatuses,
);
const expanded = ref<number | null>(null);
const loading = ref(false);
const error = ref('');
let revision = 0;
let timer: ReturnType<typeof setTimeout> | undefined;
let completeHistory: ScanSummary[] | null = null;
const tableLabel = computed(() =>
  props.quality ? 'Checks seen' : props.datasetType === 'collection' ? 'Collections' : 'Tables',
);
const columnLabel = computed(() =>
  props.quality ? 'Results saved' : props.fieldType === 'field' ? 'Fields' : 'Columns',
);
const tables = (run: ScanSummary) =>
  props.quality
    ? run.quality_metrics_json?.checks_seen
    : props.datasetType === 'collection'
      ? run.collections_discovered
      : run.tables_discovered;
const columns = (run: ScanSummary) =>
  props.quality
    ? run.quality_metrics_json?.results_created
    : props.fieldType === 'field'
      ? run.fields_discovered
      : run.columns_discovered;
const number = (value: number | null | undefined) => (value == null ? '—' : value.toLocaleString());
// Latest KPIs always refer to the unfiltered newest execution, never the current result page.
const kpis = computed(() => [
  {
    label: 'Latest scan',
    value: latest.value ? scanStatus(latest.value.status) : 'No scans',
    detail: latest.value
      ? scanDate(latest.value.started_at || latest.value.created_at)
      : 'No execution yet',
    icon: CheckCircle2,
    tone: latest.value ? scanTone(latest.value.status) : 'neutral',
  },
  {
    label: 'Duration',
    value: latest.value ? scanDuration(latest.value) : '—',
    detail: 'Latest execution',
    icon: Clock3,
  },
  {
    label: props.quality ? tableLabel.value : `${tableLabel.value} scanned`,
    value: latest.value ? number(tables(latest.value)) : '—',
    detail:
      latest.value && ['queued', 'running'].includes(latest.value.status)
        ? 'Latest execution · so far'
        : 'Latest execution',
    icon: Table2,
  },
  {
    label: props.quality ? columnLabel.value : `${columnLabel.value} scanned`,
    value: latest.value ? number(columns(latest.value)) : '—',
    detail:
      latest.value && ['queued', 'running'].includes(latest.value.status)
        ? 'Latest execution · so far'
        : 'Latest execution',
    icon: Columns3,
  },
]);
function lineage(run: Run) {
  // Old records without a pinned setting must remain unknown rather than being declared disabled.
  return run.lineage_snapshot?.import_lineage === false || run.lineage_result?.status === 'disabled'
    ? 'Disabled'
    : run.lineage_snapshot?.import_lineage === true || run.lineage_result?.status
      ? 'Enabled'
      : 'Not recorded';
}
function errors(run: Run) {
  // The API has a lineage error count, but no total job-error count; do not invent one.
  return run.error_code
    ? 'Reported'
    : run.lineage_result?.errors == null
      ? 'None reported'
      : number(run.lineage_result.errors);
}
async function load(refresh = false) {
  // Every response belongs to the current source/filter revision; stale requests cannot replace visible results.
  const current = ++revision;
  loading.value = true;
  error.value = '';
  expanded.value = null;
  if (refresh) completeHistory = null;
  try {
    const listRuns = anonymousVisitor.value ? listPublicSourceSyncRuns : listSourceSyncRuns;
    const first = await listRuns(props.systemId, 0, 8);
    if (current !== revision) return;
    latest.value = first.items[0] ?? null;
    allTotal.value = first.total;
    if (search.value.trim()) {
      // Text search is not offered by the API. Read all pages before filtering, never just the visible eight rows.
      if (!completeHistory) {
        const collected = new Map<number, ScanSummary>();
        let next = 0;
        let remaining = 1;
        while (next < remaining) {
          const page = await listRuns(props.systemId, next, 100, status.value || undefined);
          if (current !== revision) return;
          for (const run of page.items) collected.set(run.id, run);
          remaining = page.total;
          if (!page.items.length && next < remaining) throw new Error('Incomplete history');
          next += page.items.length;
        }
        completeHistory = [...collected.values()];
      }
      const matching = completeHistory.filter((run) => scanMatches(run, search.value));
      total.value = matching.length;
      rows.value = matching.slice(offset.value, offset.value + 8);
    } else {
      const page =
        !status.value && !offset.value
          ? first
          : await listRuns(props.systemId, offset.value, 8, status.value || undefined);
      if (current !== revision) return;
      total.value = page.total;
      rows.value = page.items;
    }
  } catch {
    if (current === revision) {
      rows.value = [];
      total.value = 0;
      error.value = 'Unable to load complete scan history. Please retry.';
    }
  } finally {
    if (current === revision) loading.value = false;
  }
}
function filterChanged(clearCache: boolean) {
  // Debounce typing while immediately invalidating any in-flight response from the previous filter.
  revision += 1;
  clearTimeout(timer);
  offset.value = 0;
  expanded.value = null;
  if (clearCache) completeHistory = null;
  timer = setTimeout(() => void load(), 250);
}
watch(search, () => filterChanged(false));
watch(status, () => filterChanged(true));
watch(
  () => [props.systemId, props.refreshKey],
  ([id], [previousId]) => {
    // Switching sources cannot display another source's KPIs while its history request is pending.
    if (id !== previousId) {
      rows.value = [];
      latest.value = null;
      allTotal.value = 0;
      total.value = 0;
    }
    offset.value = 0;
    void load(true);
  },
);
// Reuse the parent's authorized progress stream; history adds no polling or scan side effects.
watch(
  () => props.liveRun,
  (value) => {
    if (!value) return;
    const update = (record: ScanSummary): ScanSummary =>
      record.id !== value.id || !('trigger_type' in record)
        ? record
        : {
            ...record,
            status: value.status,
            assets_discovered: value.assets_discovered,
            assets_created: value.assets_created,
            assets_updated: value.assets_updated,
            assets_unchanged: value.assets_unchanged,
            assets_marked_missing: value.assets_marked_missing,
            error_code: value.error_code,
            error_message: value.error_message,
          };
    if (latest.value) latest.value = update(latest.value);
    if (search.value || status.value) return; // Terminal refresh re-evaluates filtered membership from the API.
    rows.value = rows.value.map(update);
  },
);
function page(value: number) {
  // Ordinary browsing remains server-paginated; complete search results use the same eight-row presentation.
  offset.value = (value - 1) * 8;
  void load();
}
void load();
onBeforeUnmount(() => {
  revision += 1;
  clearTimeout(timer);
});
</script>

<template>
  <section class="scan-history" :aria-busy="loading" aria-label="Scan history">
    <header class="scan-history-heading">
      <div>
        <h2>Scan history</h2>
        <p>
          {{ number(allTotal) }} scans<span v-if="latest">
            · Last run
            {{ scanDate(latest.completed_at || latest.started_at || latest.created_at) }}</span
          >
        </p>
      </div>
      <div class="scan-history-actions">
        <label class="source-search"
          ><Search :size="18" aria-hidden="true" /><input
            v-model="search"
            type="search"
            aria-label="Search scans"
            placeholder="Search scans"
        /></label>
        <select v-model="status" aria-label="Filter scans by status">
          <option value="">All statuses</option>
          <option v-for="state in availableStatuses" :key="state" :value="state">
            {{ scanStatus(state) }}
          </option>
        </select>
        <button
          type="button"
          class="source-icon-button"
          aria-label="Refresh scan history"
          :disabled="loading"
          @click="load(true)"
        >
          <RefreshCw :size="18" aria-hidden="true" />
        </button>
      </div>
    </header>
    <p v-if="scopeNotice" class="source-muted" role="note">{{ scopeNotice }}</p>
    <div class="scan-kpis">
      <article
        v-for="kpi in kpis"
        :key="kpi.label"
        class="scan-kpi"
        :class="kpi.tone ? `scan-kpi--${kpi.tone}` : ''"
      >
        <span class="scan-kpi-icon"
          ><component :is="kpi.icon" :size="26" aria-hidden="true"
        /></span>
        <div>
          <span class="scan-kpi-label">{{ kpi.label }}</span
          ><strong>{{ kpi.value }}</strong
          ><span class="scan-kpi-caption">{{ kpi.detail }}</span>
        </div>
      </article>
    </div>
    <p v-if="error" role="alert" class="source-error">
      {{ error }}
      <button type="button" class="source-text-button" @click="load(true)">Retry</button>
    </p>
    <div class="scan-history-surface">
      <MarketplaceTableSurface label="Scan executions" compact>
        <thead>
          <tr>
            <th scope="col">Started <ChevronDown :size="14" aria-hidden="true" /></th>
            <th scope="col">Status</th>
            <th scope="col">Duration</th>
            <th scope="col" class="scan-number">{{ quality ? 'Duplicates' : 'Schemas' }}</th>
            <th scope="col" class="scan-number">{{ tableLabel }}</th>
            <th scope="col" class="scan-number">{{ columnLabel }}</th>
            <th scope="col">Changes</th>
            <th v-if="!anonymousVisitor" scope="col" class="scan-details-heading">Details</th>
          </tr>
        </thead>
        <tbody>
          <template v-for="run in rows" :key="run.id">
            <tr class="scan-row" :class="{ 'scan-row--expanded': expanded === run.id }">
              <td>{{ scanDate(run.started_at || run.created_at) }}</td>
              <td>
                <MarketplaceStatusBadge
                  :label="scanStatus(run.status)"
                  :tone="scanTone(run.status)"
                />
              </td>
              <td>{{ scanDuration(run) }}</td>
              <td class="scan-number">
                {{
                  number(
                    quality ? run.quality_metrics_json?.results_duplicate : run.schemas_discovered,
                  )
                }}
              </td>
              <td class="scan-number">{{ number(tables(run)) }}</td>
              <td class="scan-number">{{ number(columns(run)) }}</td>
              <td>{{ scanChanges(run, quality) }}</td>
              <td v-if="!anonymousVisitor && 'trigger_type' in run" class="scan-details-control">
                <button
                  type="button"
                  class="source-icon-button"
                  :aria-label="`Toggle details for scan ${run.id}`"
                  :aria-expanded="expanded === run.id"
                  :aria-controls="`scan-details-${run.id}`"
                  @click="expanded = expanded === run.id ? null : run.id"
                >
                  <ChevronDown
                    :size="18"
                    :class="{ 'scan-chevron-expanded': expanded === run.id }"
                    aria-hidden="true"
                  />
                </button>
              </td>
            </tr>
            <tr
              v-if="!anonymousVisitor && expanded === run.id && 'trigger_type' in run"
              :id="`scan-details-${run.id}`"
              class="scan-details-row"
            >
              <td colspan="8">
                <div class="scan-execution-details">
                  <section>
                    <h3>Execution details</h3>
                    <dl class="scan-execution-stats">
                      <div>
                        <dt>Trigger</dt>
                        <dd>{{ scanTrigger(run) }}</dd>
                      </div>
                      <div v-if="!quality">
                        <dt>Lineage</dt>
                        <dd>{{ lineage(run) }}</dd>
                      </div>
                      <div>
                        <dt>Errors</dt>
                        <dd>{{ errors(run) }}</dd>
                      </div>
                    </dl>
                  </section>
                  <section v-if="quality" class="scan-lineage-summary">
                    <h3>Quality collection</h3>
                    <dl class="scan-execution-stats">
                      <div>
                        <dt>Checks created</dt>
                        <dd>{{ number(run.quality_metrics_json?.checks_created) }}</dd>
                      </div>
                      <div>
                        <dt>Checks refreshed</dt>
                        <dd>{{ number(run.quality_metrics_json?.checks_updated) }}</dd>
                      </div>
                      <div>
                        <dt>Results excluded</dt>
                        <dd>{{ number(run.quality_metrics_json?.results_skipped) }}</dd>
                      </div>
                      <div>
                        <dt>Unmapped checks</dt>
                        <dd>{{ number(run.quality_metrics_json?.mapping_failures) }}</dd>
                      </div>
                    </dl>
                    <p>
                      Only matched evidence is retained. Physical Assets and governance policies are
                      unchanged.
                    </p>
                  </section>
                  <section v-else class="scan-lineage-summary">
                    <h3>Lineage collection</h3>
                    <p v-if="lineage(run) === 'Disabled'">
                      Lineage was not collected for this scan. Previously imported relationships are
                      preserved.
                    </p>
                    <SourceLineageOutcome
                      v-else-if="run.lineage_result?.status"
                      :outcome="run.lineage_result"
                    />
                    <p v-else>
                      {{
                        lineage(run) === 'Enabled'
                          ? 'Collection enabled; no outcome recorded yet.'
                          : 'Lineage settings were not recorded for this execution.'
                      }}
                    </p>
                  </section>
                  <details class="scan-more-details">
                    <summary>
                      View scan details <ArrowRight :size="16" aria-hidden="true" />
                    </summary>
                    <dl class="scan-full-stats">
                      <div>
                        <dt>Run</dt>
                        <dd>#{{ run.id }} · {{ scanStatus(run.status) }}</dd>
                      </div>
                      <div>
                        <dt>Queued</dt>
                        <dd>{{ scanDate(run.created_at) }}</dd>
                      </div>
                      <div>
                        <dt>Started</dt>
                        <dd>{{ scanDate(run.started_at) }}</dd>
                      </div>
                      <div>
                        <dt>Completed</dt>
                        <dd>{{ scanDate(run.completed_at) }}</dd>
                      </div>
                      <div>
                        <dt>Databases</dt>
                        <dd>{{ number(run.databases_discovered) }}</dd>
                      </div>
                      <div>
                        <dt>Views</dt>
                        <dd>{{ number(run.views_discovered) }}</dd>
                      </div>
                      <div>
                        <dt>Assets observed</dt>
                        <dd>{{ number(run.assets_discovered) }}</dd>
                      </div>
                      <div>
                        <dt>Created / updated / unchanged</dt>
                        <dd>
                          {{ number(run.assets_created) }} / {{ number(run.assets_updated) }} /
                          {{ number(run.assets_unchanged) }}
                        </dd>
                      </div>
                      <div>
                        <dt>Marked missing</dt>
                        <dd>{{ number(run.assets_marked_missing) }}</dd>
                      </div>
                      <div>
                        <dt>Attributes updated</dt>
                        <dd>{{ number(run.attributes_updated) }}</dd>
                      </div>
                      <div>
                        <dt>Relationships created</dt>
                        <dd>{{ number(run.relationships_created) }}</dd>
                      </div>
                      <div>
                        <dt>Scan policy</dt>
                        <dd>
                          {{
                            run.scan_policy_id == null ? 'Not recorded' : `#${run.scan_policy_id}`
                          }}
                        </dd>
                      </div>
                      <div>
                        <dt>Containers discovered / excluded</dt>
                        <dd>
                          {{ number(run.containers_discovered) }} /
                          {{ number(run.containers_excluded) }}
                        </dd>
                      </div>
                      <div>
                        <dt>Domain conflicts / changes</dt>
                        <dd>
                          {{ number(run.domain_conflicts) }} / {{ number(run.domain_changes) }}
                        </dd>
                      </div>
                      <div>
                        <dt>Last heartbeat</dt>
                        <dd>{{ scanDate(run.heartbeat_at) }}</dd>
                      </div>
                    </dl>
                    <SourceScanActivity
                      v-if="!anonymousVisitor"
                      :source-id="systemId"
                      :run-id="run.id"
                    />
                  </details>
                  <!-- Older stored messages can contain private connector diagnostics; show the outcome code and safe guidance. -->
                  <p v-if="run.error_code || run.error_message" class="scan-error" role="note">
                    <strong>{{ run.error_code }}</strong
                    ><span>Review the source settings before retrying.</span>
                  </p>
                </div>
              </td>
            </tr>
          </template>
          <tr v-if="!rows.length">
            <td :colspan="anonymousVisitor ? 7 : 8" class="source-empty">
              {{
                loading
                  ? 'Loading scan history…'
                  : error
                    ? 'Scan history is unavailable.'
                    : search || status
                      ? 'No scans match your filters.'
                      : anonymousVisitor
                        ? 'No completed scans are available.'
                        : 'No scans have been queued yet.'
              }}
            </td>
          </tr>
        </tbody>
      </MarketplaceTableSurface>
      <TechnicalMetadataPagination
        :offset="offset"
        :count="rows.length"
        :total="total"
        :page-size="8"
        singular="scan"
        plural="scans"
        :loading="loading"
        @page="page"
      />
    </div>
  </section>
</template>
<style scoped src="./source-scan-history.css"></style>

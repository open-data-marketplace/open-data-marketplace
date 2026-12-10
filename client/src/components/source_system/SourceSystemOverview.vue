<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import {
  ArrowRight,
  BadgeCheck,
  Calendar,
  Check,
  CircleCheck,
  Clock3,
  Columns3,
  Database,
  File,
  FlaskConical,
  Folder,
  HardDrive,
  Layers,
  Link2,
  RefreshCw,
  Table2,
  TriangleAlert,
  Timer,
} from '@lucide/vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import DataAssetHierarchyCard from '../asset/DataAssetHierarchyCard.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import { getSourceSystemOverview } from '../../services/sourceSystems';
import { scanDate, scanStatus, scanTone } from './scanHistory';
import { isUnconnectedSyntheticSource } from './syntheticSource';
import type { SourceSystemDetailView } from '../../services/sourceSystems';
import type { SourceSystemOverviewRead } from '../../services/generated/source_system_overview_read';
import type { SourceOverviewScan } from '../../services/generated/source_overview_scan';

const props = defineProps<{
  system: SourceSystemDetailView;
  refreshKey: number;
  canScan: boolean;
  quality?: boolean;
  catalogueOnly?: boolean;
  configurationOnly?: boolean;
  canManageCatalogMapping?: boolean;
  relationshipCountLoading?: boolean;
  relationshipCountError?: boolean;
}>();
// Catalogue counts come from retained Assets even when scans are unavailable.
const manualSource = computed(() => props.system.source_type === 'manual');
// Physical Source Systems are the root of their own path; quality-only providers have no physical path.
const hierarchy = computed(() => [
  {
    id: props.system.id,
    type: 'source_system',
    label: 'Source system',
    name: props.system.name,
    is_current: true,
  },
]);
const emit = defineEmits<{ navigate: [tab: string]; scan: []; retryRelationshipCount: [] }>();
const days = ref(30);
const summary = ref<SourceSystemOverviewRead | null>(null);
const loading = ref(true);
const error = ref('');
let revision = 0;
// Source and period changes invalidate in-flight requests rather than showing another source's totals.
async function load() {
  const current = ++revision;
  loading.value = true;
  error.value = '';
  summary.value = null;
  if (manualSource.value || props.catalogueOnly) {
    loading.value = false;
    return;
  }
  try {
    const result = await getSourceSystemOverview(props.system.id, days.value);
    if (current === revision) summary.value = result;
  } catch {
    if (current === revision) error.value = 'Unable to load scan statistics. Please retry.';
  } finally {
    if (current === revision) loading.value = false;
  }
}
watch(() => [props.system.id, props.refreshKey, days.value, props.catalogueOnly], load, {
  immediate: true,
});
onBeforeUnmount(() => {
  revision += 1;
});
// Recorded connection checks and scan outcomes remain independent evidence, never live uptime.
const currentScanStatus = computed(() =>
  props.quality
    ? props.system.latest_sync_run?.job_kind === 'quality'
      ? props.system.latest_sync_run.status
      : summary.value?.recent_scans[0]?.status
    : props.system.sync_status,
);
const running = computed(() => ['queued', 'running'].includes(currentScanStatus.value ?? ''));
const health = computed(() => {
  if (!props.system.is_active) return { label: 'Source system inactive', tone: 'neutral' };
  if (
    props.system.connection_health === 'failed' ||
    ['failed', 'partially_succeeded'].includes(currentScanStatus.value ?? '')
  )
    return { label: 'Source needs attention', tone: 'warning' };
  if (running.value)
    return {
      label: props.quality ? 'Quality scan in progress' : 'Metadata scan in progress',
      tone: 'info',
    };
  if (props.system.catalogueProjection) return { label: 'Catalogue scan history', tone: 'neutral' };
  if (props.system.connection_health === 'succeeded' && currentScanStatus.value === 'succeeded')
    return {
      label: props.quality ? 'Latest quality scan completed' : 'Latest checks passed',
      tone: 'success',
    };
  return {
    label: props.quality ? 'Quality scan evidence incomplete' : 'Checks incomplete',
    tone: 'neutral',
  };
});
const connectionLabel = computed(
  () =>
    ({
      succeeded: 'Test passed',
      failed: 'Test failed',
      untested: 'Not tested',
      not_configured: 'Not configured',
    })[props.system.connection_health],
);
// Durations belong to completed scans only; running jobs never display a final duration.
function duration(run?: SourceOverviewScan | null) {
  if (!run?.started_at || !run.completed_at) return '—';
  const seconds = Math.max(
    0,
    Math.round((utc(run.completed_at).getTime() - utc(run.started_at).getTime()) / 1000),
  );
  if (seconds >= 3600)
    return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`;
  return seconds >= 60
    ? `${Math.floor(seconds / 60)}m ${String(seconds % 60).padStart(2, '0')}s`
    : `${seconds}s`;
}
function utc(value: string) {
  // Historical timestamps without offsets are recorded in UTC.
  return new Date(`${value}${/Z|[+-]\d\d:\d\d$/.test(value) ? '' : 'Z'}`);
}
function date(value?: string | null) {
  // Compact local dates preserve both recency and the time of recorded evidence.
  if (!value) return '—';
  const stamp = utc(value);
  const today = new Date().toDateString() === stamp.toDateString();
  return `${today ? 'Today' : stamp.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })}, ${stamp.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })}`;
}
const period = computed(() => `last ${days.value} days`);
// Format displayed counts consistently with the surrounding catalogue.
const number = (value: number) => value.toLocaleString('en-GB');
const historyValue = (value?: number) =>
  loading.value ? '…' : value == null ? '—' : number(value);
const latest = computed(() => summary.value?.latest_completed_scan);
const successfulAt = computed(() =>
  props.quality
    ? summary.value?.last_successful_scan?.completed_at
    : props.system.last_successful_sync_at,
);
// Missing measurements are unknown, not zero-height quality bars.
const scans = computed(() =>
  (summary.value?.chart_scans ?? []).flatMap((scan) => {
    const additions = props.quality
      ? scan.quality_metrics_json?.checks_created
      : scan.assets_created;
    return additions == null ? [] : [{ ...scan, additions }];
  }),
);
const qualityCount = (key: string) =>
  summary.value?.quality_metrics_json?.[key] ?? (summary.value?.scans_total === 0 ? 0 : undefined);
const newQualityChecks = computed(() => qualityCount('checks_created'));
// The bounded chart shows the newest ten completed imports, while KPIs cover the entire period.
const chartMaximum = computed(() => {
  // Choose readable integer tick intervals for quiet sources as well as large discovery batches.
  const roughStep = Math.max(...scans.value.map((run) => run.additions), 3) / 3;
  const scale = 10 ** Math.floor(Math.log10(roughStep));
  const normalized = roughStep / scale;
  const step = normalized <= 1 ? 1 : normalized <= 2 ? 2 : normalized <= 5 ? 5 : 10;
  return step * scale * 3;
});
const ticks = computed(() => [0, 1, 2, 3].map((index) => (chartMaximum.value * index) / 3));
const chartTotal = computed(() => scans.value.reduce((sum, scan) => sum + scan.additions, 0));
const composition = computed(() => {
  if (props.quality)
    return [
      { label: 'Checks seen', count: qualityCount('checks_seen'), icon: BadgeCheck },
      { label: 'Checks refreshed', count: qualityCount('checks_updated'), icon: RefreshCw },
      { label: 'Results saved', count: qualityCount('results_created'), icon: Check },
      { label: 'Duplicates skipped', count: qualityCount('results_duplicate'), icon: Layers },
      { label: 'Unmapped checks', count: qualityCount('mapping_failures'), icon: Link2 },
      { label: 'Results excluded', count: qualityCount('results_skipped'), icon: TriangleAlert },
    ];
  const counts = props.system.asset_counts;
  const document = props.system.connector_configuration?.dataset_type === 'collection';
  // Both Unity Catalog connectors can discover storage Assets alongside relational metadata.
  const unityCatalog = ['unity_catalog', 'databricks_unity_catalog'].includes(
    props.system.source_type,
  );
  return [
    ...(props.system.connector_configuration?.container_kinds?.[0] === 'catalog'
      ? [{ label: 'Catalogs', count: counts.catalog ?? 0, icon: Database }]
      : [{ label: 'Databases', count: counts.database, icon: Database }]),
    { label: 'Schemas', count: counts.schema, icon: Layers },
    {
      label: document ? 'Collections' : 'Tables',
      count: document ? (counts.collection ?? 0) : counts.table,
      icon: Table2,
    },
    ...(!document ? [{ label: 'Views', count: counts.view, icon: Table2 }] : []),
    {
      label: document ? 'Fields' : 'Columns',
      count: document ? (counts.field ?? 0) : counts.column,
      icon: Columns3,
    },
    ...(unityCatalog
      ? [
          { label: 'Volumes', count: counts.volume, icon: HardDrive },
          { label: 'Folders', count: counts.directory, icon: Folder },
          { label: 'Files', count: counts.file, icon: File },
        ]
      : []),
  ];
});
</script>

<template>
  <div class="source-dashboard">
    <section
      v-if="isUnconnectedSyntheticSource(system)"
      class="source-synthetic-banner"
      aria-label="Synthetic data source"
    >
      <FlaskConical aria-hidden="true" />
      <div>
        <h2>Synthetic data source</h2>
        <p>This source contains generated demo data for testing and demonstrations.</p>
      </div>
      <MarketplaceStatusBadge label="Demo metadata can't be scanned." tone="info" />
    </section>
    <section v-if="manualSource && !catalogueOnly" class="source-card">
      <h2>Metadata maintained manually</h2>
      <p>
        Marketplace cannot scan this Source system. Update its Asset details as the source changes.
      </p>
    </section>
    <!-- Evidence leads the overview without claiming continuous monitoring. -->
    <section
      v-else-if="!catalogueOnly"
      class="source-card source-health"
      :class="[
        `source-health--${health.tone}`,
        { 'source-health--catalogue': system.catalogueProjection },
      ]"
      aria-label="Source health"
    >
      <div class="source-health-title">
        <CircleCheck v-if="health.tone === 'success'" :size="38" aria-hidden="true" />
        <TriangleAlert v-else-if="health.tone === 'warning'" :size="38" aria-hidden="true" />
        <Clock3 v-else :size="38" aria-hidden="true" />
        <div>
          <h2>{{ health.label }}</h2>
          <p>
            {{
              system.catalogueProjection
                ? 'Completed scan outcomes'
                : quality
                  ? 'Connection tests and scan outcomes, not quality scores'
                  : 'Recorded checks, not live monitoring'
            }}
          </p>
        </div>
      </div>
      <div v-if="!system.catalogueProjection" class="source-health-evidence">
        <h3>Connection</h3>
        <strong :class="system.connection_health === 'succeeded' ? 'source-evidence-success' : ''"
          ><Check v-if="system.connection_health === 'succeeded'" :size="18" aria-hidden="true" />{{
            connectionLabel
          }}</strong
        ><span>{{ date(system.last_connection_test_at) }}</span>
      </div>
      <div class="source-health-evidence">
        <h3>{{ quality ? 'Last successful quality scan' : 'Last successful scan' }}</h3>
        <strong :class="successfulAt ? 'source-evidence-success' : ''"
          ><Check v-if="successfulAt" :size="18" aria-hidden="true" />{{
            successfulAt
              ? date(successfulAt)
              : quality && loading
                ? '…'
                : quality && error
                  ? 'Unavailable'
                  : 'No successful scan'
          }}</strong
        ><span>{{
          summary?.last_successful_scan
            ? `Completed in ${duration(summary.last_successful_scan)}`
            : loading
              ? '…'
              : error
                ? 'Scan duration unavailable'
                : 'No completion recorded'
        }}</span>
      </div>
      <div v-if="!system.catalogueProjection" class="source-health-evidence">
        <h3>{{ quality ? 'Scan mode' : 'Next scheduled scan' }}</h3>
        <strong
          ><Clock3 :size="18" aria-hidden="true" />{{
            quality
              ? 'Manual'
              : system.next_scheduled_sync_at
                ? date(system.next_scheduled_sync_at)
                : 'Not scheduled'
          }}</strong
        ><span>{{
          quality
            ? 'Run quality scans on demand'
            : system.next_scheduled_sync_at
              ? 'Scheduled'
              : 'Run a scan manually'
        }}</span>
      </div>
    </section>
    <p v-if="error" class="source-error" role="alert">
      {{ error }}
      <button type="button" class="source-text-button" @click="load">Retry statistics</button>
    </p>
    <p v-if="loading" role="status">Loading scan statistics…</p>
    <!-- Inventory is retained metadata; additions and success counts are scoped to completed imports. -->
    <div v-if="!manualSource && !catalogueOnly" class="source-dashboard-kpis" :aria-busy="loading">
      <section class="source-card source-dashboard-kpi">
        <h2>{{ quality ? 'Quality checks' : 'Assets in catalogue' }}</h2>
        <component :is="quality ? BadgeCheck : Database" :size="22" aria-hidden="true" /><strong>{{
          quality
            ? historyValue(summary?.quality_check_count ?? undefined)
            : number(system.asset_count)
        }}</strong>
        <p>
          {{
            quality
              ? 'Retained check definitions from this source'
              : 'Persisted metadata · includes missing assets'
          }}
        </p>
      </section>
      <section class="source-card source-dashboard-kpi">
        <h2>{{ quality ? 'New quality checks' : 'New assets' }}</h2>
        <Calendar :size="22" aria-hidden="true" /><strong>{{
          quality
            ? newQualityChecks == null
              ? historyValue()
              : `+${number(newQualityChecks)}`
            : summary
              ? `+${number(summary.assets_created)}`
              : historyValue()
        }}</strong>
        <p>
          {{
            summary
              ? `Across ${number(summary.scans_total)} completed scans · ${period}`
              : loading
                ? '…'
                : 'Statistics unavailable'
          }}
        </p>
      </section>
      <section class="source-card source-dashboard-kpi">
        <h2>{{ quality ? 'Successful quality scans' : 'Successful scans' }}</h2>
        <TriangleAlert
          v-if="summary?.scans_partial"
          class="source-evidence-warning"
          :size="22"
          aria-hidden="true"
        /><CircleCheck v-else :size="22" aria-hidden="true" /><strong>{{
          summary
            ? `${number(summary.scans_succeeded)} of ${number(summary.scans_total)}`
            : historyValue()
        }}</strong>
        <p>
          {{
            summary?.scans_partial
              ? `${number(summary.scans_partial)} partially succeeded · ${period}`
              : `Completed scans · ${period}`
          }}
        </p>
      </section>
      <section class="source-card source-dashboard-kpi">
        <h2>Latest scan duration</h2>
        <Timer :size="22" aria-hidden="true" /><strong>{{
          loading ? '…' : duration(latest)
        }}</strong>
        <p>
          {{
            latest
              ? 'Last completed scan'
              : loading
                ? '…'
                : error
                  ? 'Statistics unavailable'
                  : 'No completed scan'
          }}
        </p>
      </section>
    </div>
    <section
      v-if="!manualSource && quality && summary?.quality_check_count === 0"
      class="source-card source-first-scan"
    >
      <h2>No quality checks imported yet</h2>
      <p>Run a quality scan to import checks and results for mapped data sources.</p>
      <button v-if="canScan" type="button" class="button button-primary" @click="emit('scan')">
        Scan quality
      </button>
    </section>
    <div class="source-dashboard-row">
      <section
        v-if="!manualSource && !catalogueOnly"
        class="source-card source-additions"
        aria-labelledby="source-additions-title"
        :aria-busy="loading"
      >
        <header class="source-card-heading">
          <div>
            <h2 id="source-additions-title">
              {{ quality ? 'New checks over time' : 'New assets over time' }}
            </h2>
            <p>
              {{
                quality
                  ? 'Newly created quality checks per scan'
                  : 'Newly created metadata assets per scan'
              }}
            </p>
          </div>
          <label class="sr-only" for="source-overview-period">Scan statistics period</label
          ><select id="source-overview-period" v-model="days" class="source-period">
            <option :value="7">Last 7 days</option>
            <option :value="30">Last 30 days</option>
            <option :value="90">Last 90 days</option>
          </select>
        </header>
        <div v-if="scans.length" class="source-additions-plot">
          <div class="source-additions-total">
            <strong>+{{ number(chartTotal) }}</strong
            ><span>{{ quality ? 'new quality checks' : 'new assets' }}</span>
          </div>
          <div
            class="source-chart-scroll"
            tabindex="0"
            role="region"
            :aria-label="quality ? 'New quality checks chart' : 'New assets chart'"
          >
            <svg
              class="source-additions-chart"
              viewBox="0 0 760 190"
              role="img"
              aria-labelledby="source-chart-title source-chart-description"
            >
              <title id="source-chart-title">
                {{
                  quality
                    ? 'New quality checks per completed quality scan'
                    : 'New assets per completed metadata scan'
                }}
              </title>
              <desc id="source-chart-description">
                {{
                  scans
                    .map(
                      (scan) =>
                        `${scanDate(scan.completed_at)}: ${scan.additions} ${quality ? 'new quality checks' : 'new assets'}`,
                    )
                    .join('; ')
                }}
              </desc>
              <g v-for="tick in ticks" :key="tick">
                <line
                  x1="42"
                  x2="750"
                  :y1="150 - (tick / chartMaximum) * 125"
                  :y2="150 - (tick / chartMaximum) * 125"
                  class="source-chart-grid"
                />
                <text x="30" :y="155 - (tick / chartMaximum) * 125" text-anchor="end">
                  {{ number(tick) }}
                </text>
              </g>
              <g v-for="(scan, index) in scans" :key="scan.id">
                <rect
                  :x="48 + index * (700 / scans.length)"
                  :y="150 - (scan.additions / chartMaximum) * 125"
                  :width="(700 / scans.length) * 0.72"
                  :height="(scan.additions / chartMaximum) * 125"
                  rx="2"
                  :class="[
                    'source-chart-bar',
                    { 'source-chart-bar--latest': index === scans.length - 1 },
                  ]"
                >
                  <title>
                    {{ date(scan.completed_at) }}: {{ number(scan.additions) }}
                    {{ quality ? 'new quality checks' : 'new assets' }}
                  </title>
                </rect>
                <text
                  :x="48 + (index + 0.36) * (700 / scans.length)"
                  :y="140 - (scan.additions / chartMaximum) * 125"
                  text-anchor="middle"
                  class="source-chart-value"
                >
                  {{ number(scan.additions) }}
                </text>
                <text :x="48 + (index + 0.36) * (700 / scans.length)" y="175" text-anchor="middle">
                  {{
                    scan.completed_at
                      ? utc(scan.completed_at).toLocaleDateString('en-GB', {
                          day: 'numeric',
                          month: 'short',
                        })
                      : '—'
                  }}
                </text>
              </g>
            </svg>
          </div>
        </div>
        <p v-else class="source-dashboard-empty">
          {{
            loading
              ? '…'
              : error
                ? 'Statistics unavailable'
                : quality && summary?.scans_total
                  ? 'Check additions unavailable for this period.'
                  : 'No completed scans in this period.'
          }}
        </p>
        <footer class="source-chart-footer">
          <span><i aria-hidden="true" />{{ quality ? 'New quality checks' : 'New assets' }}</span
          ><span
            >{{
              quality && summary
                ? `Showing ${scans.length} measured scans from the latest ${Math.min(summary.scans_total, 10)} completed scans. `
                : (summary?.scans_total ?? 0) > 10
                  ? `Latest 10 of ${number(summary!.scans_total)} scans. `
                  : ''
            }}{{
              quality
                ? 'Check additions only; not quality scores.'
                : 'Additions only; not net catalogue growth.'
            }}</span
          >
        </footer>
      </section>
      <section v-if="!catalogueOnly || !configurationOnly" class="source-card source-composition">
        <h2>{{ quality ? 'Quality collection' : 'Catalogue composition' }}</h2>
        <p v-if="quality" class="source-dashboard-note">Completed scans · {{ period }}</p>
        <dl>
          <div v-for="item in composition" :key="item.label">
            <dt>
              <component :is="item.icon" :size="20" aria-hidden="true" /><span>{{
                item.label
              }}</span>
            </dt>
            <dd>{{ quality ? historyValue(item.count) : number(item.count ?? 0) }}</dd>
          </div>
          <div v-if="!quality && !catalogueOnly" class="source-composition-relationships">
            <dt><Link2 :size="20" aria-hidden="true" /><span>Relationships</span></dt>
            <dd>
              <span>
                {{
                  system.relationship_count == null
                    ? relationshipCountLoading
                      ? 'Loading…'
                      : 'Unavailable'
                    : number(system.relationship_count)
                }}
              </span>
              <button
                v-if="relationshipCountError"
                type="button"
                class="source-text-button"
                aria-label="Retry relationship count"
                @click="emit('retryRelationshipCount')"
              >
                Retry
              </button>
            </dd>
          </div>
        </dl>
        <a
          v-if="!quality || canManageCatalogMapping"
          :href="`#admin/technical-metadata/source-systems/${system.id}/${quality ? 'catalog-mapping' : system.connector_configuration?.container_kinds?.[0] === 'catalog' ? 'catalogs' : 'databases'}`"
          class="source-dashboard-link"
          @click.prevent="
            emit(
              'navigate',
              quality
                ? 'catalog-mapping'
                : system.connector_configuration?.container_kinds?.[0] === 'catalog'
                  ? 'catalogs'
                  : 'databases',
            )
          "
        >
          {{ quality ? 'View catalog mapping' : 'Browse assets' }}
          <ArrowRight :size="16" aria-hidden="true" />
        </a>
      </section>
      <aside v-if="manualSource || catalogueOnly" class="source-context">
        <DataAssetHierarchyCard v-if="!configurationOnly" :nodes="hierarchy" />
        <div class="source-card source-info-card"><slot name="about" /></div>
      </aside>
    </div>
    <div
      v-if="!manualSource && !catalogueOnly"
      class="source-dashboard-row source-dashboard-row--bottom"
    >
      <section class="source-card source-recent-scans" aria-labelledby="source-recent-scans-title">
        <header class="source-card-heading">
          <h2 id="source-recent-scans-title">
            {{ quality ? 'Recent quality scans' : 'Recent scans' }}
          </h2>
          <a
            v-if="!quality || canManageCatalogMapping"
            :href="`#admin/technical-metadata/source-systems/${system.id}/history`"
            class="source-dashboard-link"
            @click.prevent="emit('navigate', 'history')"
          >
            View scan history <ArrowRight :size="16" aria-hidden="true" />
          </a>
        </header>
        <MarketplaceTableSurface :label="quality ? 'Recent quality scans' : 'Recent metadata scans'"
          ><caption class="sr-only">
            {{
              quality ? 'Recent quality scan outcomes' : 'Recent metadata scan outcomes'
            }}
          </caption>
          <thead>
            <tr>
              <th scope="col">Started</th>
              <th scope="col">{{ quality ? 'Scan status' : 'Result' }}</th>
              <th scope="col">{{ quality ? 'New checks' : 'New' }}</th>
              <th scope="col">{{ quality ? 'Results saved' : 'Updated' }}</th>
              <th scope="col">{{ quality ? 'Duplicates skipped' : 'Missing' }}</th>
              <th scope="col">Duration</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="scan in summary?.recent_scans ?? []" :key="scan.id">
              <td>{{ date(scan.started_at || scan.created_at) }}</td>
              <td>
                <MarketplaceStatusBadge
                  :label="scanStatus(scan.status)"
                  :tone="scanTone(scan.status)"
                />
              </td>
              <td>
                {{
                  quality
                    ? historyValue(scan.quality_metrics_json?.checks_created)
                    : `+${number(scan.assets_created)}`
                }}
              </td>
              <td>
                {{
                  quality
                    ? historyValue(scan.quality_metrics_json?.results_created)
                    : number(scan.assets_updated)
                }}
              </td>
              <td>
                {{
                  quality
                    ? historyValue(scan.quality_metrics_json?.results_duplicate)
                    : number(scan.assets_marked_missing)
                }}
              </td>
              <td>{{ duration(scan) }}</td>
            </tr>
            <tr v-if="!summary?.recent_scans.length">
              <td colspan="6" class="source-empty">
                {{
                  loading
                    ? '…'
                    : error
                      ? 'Scan history unavailable'
                      : quality
                        ? 'No quality scans yet.'
                        : 'No metadata scans yet.'
                }}
              </td>
            </tr>
          </tbody></MarketplaceTableSurface
        >
        <p class="source-dashboard-note">
          {{
            quality
              ? 'Saved results are matched quality evidence. A successful scan does not mean its checks passed.'
              : 'Missing means not observed in that scan; assets are retained.'
          }}
        </p>
      </section>
      <aside class="source-context">
        <DataAssetHierarchyCard v-if="!quality" :nodes="hierarchy" />
        <div class="source-card source-info-card"><slot name="about" /></div>
      </aside>
    </div>
  </div>
</template>

<style scoped src="./source-system-overview.css"></style>

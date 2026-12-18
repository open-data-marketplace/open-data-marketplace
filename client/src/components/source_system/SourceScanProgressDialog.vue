<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue';
import {
  ChartNoAxesColumnIncreasing,
  Clock3,
  Database,
  FileCheck,
  Info,
  Plus,
  RefreshCw,
  Settings2,
} from '@lucide/vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import SourceScanScopes from './SourceScanScopes.vue';
import SourceScanActivity from './SourceScanActivity.vue';
import type { ScanProgressRead } from '../../services/generated/scan_progress_read';
import type { SourceSystemSyncRunRead } from '../../services/generated/source_system_sync_run_read';
import { formatExactDateTime } from '../../utils/relativeDateTime';

const props = withDefaults(
  defineProps<{
    open: boolean;
    sourceName: string;
    connectorType?: string;
    scopeNotice?: string | null;
    run: SourceSystemSyncRunRead | null;
    progress: ScanProgressRead | null;
    submitting: boolean;
    connectionError: string;
    startError: string;
    cancelling?: boolean;
    canCancel?: boolean;
  }>(),
  { canCancel: true },
);
const emit = defineEmits<{ close: []; reconnect: []; cancel: [] }>();
const id = useId();
const tab = ref('performance');
const isQuality = computed(
  () =>
    props.connectorType === 'soda' ||
    props.progress?.job_kind === 'quality' ||
    props.run?.job_kind === 'quality',
);
const tabs = computed(() => [
  { key: 'performance', label: 'Performance' },
  ...(isQuality.value ? [] : [{ key: 'scopes', label: 'Processed scopes' }]),
  { key: 'settings', label: 'Settings' },
]);
const title = computed(() =>
  isQuality.value
    ? 'Quality scan progress'
    : props.connectorType === 'unity_catalog'
      ? 'Unity Catalog scan'
      : 'Metadata scan progress',
);
// A rejected or pending request cannot inherit a historical run's counters or completion state.
const current = computed(() => (props.submitting || props.startError ? null : props.progress));
const displayedRun = computed(() => (props.submitting || props.startError ? null : props.run));
const displayedRunId = computed(() => current.value?.run_id ?? displayedRun.value?.id);
const displayedSourceId = computed(
  () => current.value?.source_system_id ?? displayedRun.value?.source_system_id,
);
const status = computed(() => current.value?.status ?? displayedRun.value?.status ?? 'queued');
const active = computed(
  () => !props.startError && (props.submitting || ['queued', 'running'].includes(status.value)),
);
// Only a complete inventory establishes a denominator for the current phase.
const workProgress = computed(() => {
  const discovery = current.value?.discovery;
  const work = current.value?.work;
  let completed: number;
  let total: number;
  let unit: string;
  let verb: string;
  let name: string;
  let percent: number;
  if (discovery?.catalogs_pinned) {
    ({ complete: completed, total } = discovery);
    unit = 'catalogs';
    verb = 'discovered';
    name = 'Catalog discovery progress';
    // Every catalog contributes the same share, including concurrent schema work.
    const equivalent = completed + (discovery.partial_catalogs ?? 0);
    percent =
      completed === total
        ? 100
        : Math.min(99.9, Math.floor((equivalent * 1000) / total + 1e-9) / 10);
  } else if (work) {
    ({ completed, total } = work);
    unit =
      work.unit === 'relations'
        ? 'tables and views'
        : work.unit === 'datasets'
          ? 'collections and views'
          : work.unit;
    verb = work.unit === 'observations' ? 'processed' : 'discovered';
    name =
      work.unit === 'observations' ? 'Quality evidence progress' : 'Metadata discovery progress';
    percent = Math.floor((completed * 100) / total);
  } else {
    return null;
  }
  if (total === 0 || completed > total) return null;
  return {
    name,
    percent,
    label: `${completed.toLocaleString()} of ${total.toLocaleString()} ${unit} ${verb}`,
  };
});
const finalization = computed(() => current.value?.finalization);
const completionStep = computed(
  () =>
    ({
      missing: 'Missing reconciliation',
      coverage: 'Coverage validation',
      lineage: 'Lineage processing',
      compatibility: 'Compatibility assessment',
      terminal: 'Completing scan',
      complete: 'Required steps finished',
    })[finalization.value?.phase ?? ''] ?? 'Required completion checks',
);
const statusText = computed(() => {
  if (props.submitting) return 'Queueing…';
  if (props.startError) return 'Scan request was not accepted';
  if (props.cancelling) return 'Cancelling…';
  if (finalization.value && !finalization.value.required_complete) {
    if (status.value === 'queued') return 'Scan completion queued';
    if (status.value === 'running') return 'Completing scan';
  }
  return {
    queued: 'Queued — waiting for worker',
    running: 'Running',
    succeeded: 'Completed successfully',
    partially_succeeded: 'Completed with warnings',
    failed: 'Failed',
    cancelled: 'Cancelled',
  }[status.value];
});
const statusTone = computed(() =>
  status.value === 'succeeded'
    ? 'success'
    : status.value === 'failed'
      ? 'danger'
      : status.value === 'partially_succeeded'
        ? 'warning'
        : status.value === 'running'
          ? 'info'
          : 'neutral',
);
const currentOperation = computed(() => {
  // Only structured scope identifiers describe live work; technical batch messages stay in scan history.
  if (props.submitting || props.startError || !active.value) return statusText.value;
  if (isQuality.value)
    return status.value === 'queued'
      ? 'Waiting for a worker to claim the quality scan'
      : current.value?.phase === 'saving'
        ? 'Saving matched quality evidence'
        : 'Reading latest quality evaluations';
  if (finalization.value && !finalization.value.required_complete) return completionStep.value;
  if (['lineage', 'reconciling'].includes(current.value?.phase ?? ''))
    return 'Finalizing discovered assets';
  const scope = current.value?.current_scope;
  if (scope)
    return scope.schema_name
      ? `Processing schema ${scope.catalog_name}.${scope.schema_name}`
      : `Processing catalog ${scope.catalog_name}`;
  if (current.value?.phase === 'saving') return 'Applying discovered metadata';
  if (current.value?.discovery?.phase === 'discovery')
    return 'Discovering authorized catalogs and schemas';
  return status.value === 'queued'
    ? 'Waiting for a worker to claim the scan'
    : props.connectorType === 'unity_catalog'
      ? 'Discovering catalogs and schemas'
      : 'Discovering source metadata';
});
const counters = computed(() => {
  const data = current.value ?? displayedRun.value;
  if (isQuality.value) {
    const metrics = data?.quality_metrics_json;
    return [
      { label: 'Checks seen', value: metrics?.checks_seen ?? 0, icon: FileCheck },
      { label: 'Checks created', value: metrics?.checks_created ?? 0, icon: Plus },
      { label: 'Results saved', value: metrics?.results_created ?? 0, icon: RefreshCw },
      { label: 'Duplicates skipped', value: metrics?.results_duplicate ?? 0, icon: FileCheck },
    ];
  }
  return [
    { label: 'Assets discovered', value: data?.assets_discovered ?? 0, icon: Database },
    { label: 'Created', value: data?.assets_created ?? 0, icon: Plus },
    { label: 'Updated', value: data?.assets_updated ?? 0, icon: RefreshCw },
    { label: 'Unchanged', value: data?.assets_unchanged ?? 0, icon: FileCheck },
  ];
});
const performance = computed(() => current.value?.performance);
function measured(value: number | null | undefined, seconds = false) {
  return value == null
    ? 'Unavailable'
    : `${value.toLocaleString(undefined, { maximumFractionDigits: seconds ? 2 : 0 })}${seconds ? ' s' : ''}`;
}
const timingRows = computed(() => {
  const data = performance.value;
  return [
    ['Elapsed wall time', measured(data?.elapsed_seconds, true)],
    ['Execution wall time', measured(data?.execution_seconds, true)],
    ['Queue to first claim', measured(data?.queue_seconds, true)],
    ['Summed worker time', measured(data?.worker_seconds, true)],
  ];
});
const requestRows = computed(() => {
  const data = performance.value;
  return [
    ['HTTP time', measured(data?.http_seconds, true)],
    ['HTTP requests', measured(data?.requests)],
    ['Database executions', measured(data?.sql_executions)],
    ['Database commits', measured(data?.commits)],
  ];
});
const settingRows = computed(() => {
  const settings = performance.value?.settings;
  return [
    [
      'Worker processes',
      settings?.worker_processes == null ? 'Unavailable' : String(settings.worker_processes),
    ],
    [
      'Source ceiling',
      settings?.request_rate == null
        ? 'Unavailable'
        : `${settings.request_rate} request starts/second`,
    ],
    ['Burst', settings?.burst == null ? 'Unavailable' : String(settings.burst)],
    [
      'Shared quota scope',
      settings?.quota_scope == null ? 'Unavailable' : String(settings.quota_scope).slice(0, 12),
    ],
  ];
});
const phases = computed(() => performance.value?.phases ?? []);
const longestPhase = computed(() => Math.max(0, ...phases.value.map((phase) => phase.seconds)));
const startedAt = computed(() => current.value?.started_at ?? displayedRun.value?.started_at);
const scopeAnnouncement = computed(() => `${statusText.value}. ${currentOperation.value}`);
watch(displayedRunId, () => {
  tab.value = 'performance';
});

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() =>
  tabs.value.map((item) => ({
    id: item.key,
    label: item.label,
    controlId: `${id}-${item.key}-tab`,
    panelId: `${id}-${item.key}-panel`,
  })),
);
</script>

<template>
  <MarketplaceDialog
    v-if="open"
    class="source-scan-dialog"
    :title="title"
    :description="`${sourceName}${displayedRunId ? ` · Run ${displayedRunId}` : ''}`"
    widescreen
    body-test-id="scan-dialog-body"
    @close="emit('close')"
  >
    <template #heading="{ titleId }">
      <div class="scan-heading">
        <Database class="scan-heading-icon" aria-hidden="true" />
        <div class="scan-identity">
          <div class="scan-title-row">
            <h2 :id="titleId">{{ title }}</h2>
            <span
              class="source-progress-status"
              role="status"
              aria-live="polite"
              aria-atomic="true"
            >
              <MarketplaceStatusBadge :label="statusText" :tone="statusTone" with-indicator />
            </span>
          </div>
          <p :id="`${titleId}-description`">
            {{ sourceName }}<span v-if="displayedRunId"> · Run {{ displayedRunId }}</span>
          </p>
          <p class="scan-note">Closing this dialog does not stop the scan.</p>
        </div>
        <div class="scan-header-meta">
          <span v-if="startedAt"
            >Started
            <time :datetime="startedAt" :title="formatExactDateTime(startedAt)">{{
              formatExactDateTime(startedAt)
            }}</time></span
          >
          <span>Elapsed {{ measured(performance?.elapsed_seconds, true) }}</span>
        </div>
      </div>
    </template>
    <div class="scan-content">
      <div class="scan-operation">
        <strong :title="currentOperation">{{ currentOperation }}</strong>
        <span
          >{{ counters[0]!.value.toLocaleString() }}
          {{ isQuality ? 'checks seen' : 'assets discovered' }}</span
        >
      </div>
      <dl v-if="active && current?.current_scope" class="scan-current-scope">
        <div>
          <dt>Catalog</dt>
          <dd>{{ current.current_scope.catalog_name }}</dd>
        </div>
        <div v-if="current.current_scope.schema_name">
          <dt>Schema</dt>
          <dd>{{ current.current_scope.schema_name }}</dd>
        </div>
      </dl>
      <template v-if="active && workProgress">
        <p class="scan-note">{{ workProgress.label }} · {{ workProgress.percent }}%</p>
        <div
          class="scan-progress"
          role="progressbar"
          :aria-label="workProgress.name"
          :aria-valuenow="workProgress.percent"
          :aria-valuetext="`${workProgress.label} · ${workProgress.percent}%`"
          :style="{ '--scan-progress-width': `${workProgress.percent}%` }"
        />
      </template>
      <dl class="source-progress-counters" aria-label="Scan totals">
        <div v-for="counter in counters" :key="counter.label">
          <component :is="counter.icon" aria-hidden="true" />
          <div>
            <dt>{{ counter.label }}</dt>
            <dd>{{ counter.value.toLocaleString() }}</dd>
          </div>
        </div>
      </dl>
      <p class="scan-note scan-information">
        <Info aria-hidden="true" />
        <template v-if="isQuality">
          Only matched quality evidence is saved. Physical assets remain unchanged.
        </template>
        <template v-else>
          Created and Updated are committed asset changes. Discovered does not mean Updated, and
          total work may be unknown.
        </template>
      </p>
      <!-- Acceptance feedback distinguishes another intention from another execution. -->
      <p v-if="displayedRun?.submission_message" class="scan-note" role="status">
        {{ displayedRun.submission_message }}
      </p>
      <p v-if="scopeNotice" class="scan-note" role="note">{{ scopeNotice }}</p>
      <p v-if="startError" class="source-error" role="alert">{{ startError }}</p>
      <p v-if="connectionError" class="source-error" role="alert">
        {{ connectionError }}
        <button type="button" class="button button-secondary" @click="emit('reconnect')">
          Reconnect
        </button>
      </p>
      <p v-if="current?.error_message" class="source-error" role="alert">
        {{ current.error_message }}
        <span v-if="current.error_code">({{ current.error_code }})</span>
      </p>
      <p class="sr-only" aria-live="polite" aria-atomic="true">{{ scopeAnnouncement }}</p>
      <MarketplacePageNavigation
        as="div"
        scope="section"
        aria-label="Scan details"
        wrap
        :items="pageNavigationItems"
        :active-id="tab"
        mode="tabs"
        @select="(id) => (tab = id)"
      />
      <section
        v-show="tab === 'performance'"
        :id="`${id}-performance-panel`"
        role="tabpanel"
        :aria-labelledby="`${id}-performance-tab`"
        tabindex="0"
      >
        <div class="scan-performance-grid">
          <section class="scan-card">
            <h3><Clock3 aria-hidden="true" />Timing</h3>
            <dl class="scan-values">
              <div v-for="[label, value] in timingRows" :key="label">
                <dt>{{ label }}</dt>
                <dd :class="{ 'scan-unavailable': value === 'Unavailable' }">{{ value }}</dd>
              </div>
            </dl>
            <h3 class="scan-phase-heading">
              <ChartNoAxesColumnIncreasing aria-hidden="true" />Phase durations
            </h3>
            <p class="scan-note">Durations are summed across workers and may overlap.</p>
            <p v-if="!phases.length" class="scan-unavailable">Unavailable</p>
            <dl class="scan-phases">
              <div v-for="phase in phases" :key="phase.name">
                <dt>{{ phase.name.replace(/_/g, ' ') }}</dt>
                <dd>
                  <span class="scan-phase-track" aria-hidden="true"
                    ><span
                      :style="{
                        width: `${longestPhase ? (phase.seconds / longestPhase) * 100 : 0}%`,
                      }" /></span
                  ><span>{{ measured(phase.seconds, true) }}</span>
                </dd>
              </div>
            </dl>
          </section>
          <div class="scan-performance-side">
            <section class="scan-card">
              <h3><Database aria-hidden="true" />Request &amp; database</h3>
              <dl class="scan-values">
                <div v-for="[label, value] in requestRows" :key="label">
                  <dt>{{ label }}</dt>
                  <dd :class="{ 'scan-unavailable': value === 'Unavailable' }">{{ value }}</dd>
                </div>
              </dl>
              <p class="scan-note scan-information">
                <Info aria-hidden="true" />{{ performance?.availability ?? 'Unavailable' }};
                periodic best-effort samples, latest interval may be unavailable.
              </p>
            </section>
            <section class="scan-card">
              <h3><Settings2 aria-hidden="true" />Pinned settings</h3>
              <dl class="scan-values">
                <div v-for="[label, value] in settingRows" :key="label">
                  <dt>{{ label }}</dt>
                  <dd :class="{ 'scan-unavailable': value === 'Unavailable' }">{{ value }}</dd>
                </div>
              </dl>
            </section>
          </div>
        </div>
        <section
          v-if="current?.discovery"
          class="scan-card scan-completion"
          aria-label="Catalog discovery"
        >
          <h3>Catalog discovery</h3>
          <p v-if="!current.discovery.catalogs_pinned">
            {{
              active
                ? 'Discovering authorized catalogs; total work is not yet known.'
                : 'Catalog enumeration was incomplete; the total is unknown.'
            }}
          </p>
          <p v-else>
            {{ current.discovery.total.toLocaleString() }} catalogs ·
            {{ current.discovery.running.toLocaleString() }} running ·
            {{ current.discovery.queued.toLocaleString() }} queued ·
            {{ current.discovery.complete.toLocaleString() }} complete ·
            {{ current.discovery.failed.toLocaleString() }} incomplete ·
            {{ current.discovery.revoked.toLocaleString() }} revoked
          </p>
          <p>
            {{ current.discovery.unique_observations.toLocaleString() }} unique staged identities ·
            {{ current.discovery.replayed_observations.toLocaleString() }} repeated observations ·
            {{ current.discovery.requests.toLocaleString() }} requests reserved · Phase:
            {{ current.discovery.phase }}
          </p>
          <p v-if="current.discovery.failed" class="source-error" role="alert">
            Some catalogs are incomplete. Unvisited metadata cannot be marked missing.
          </p>
        </section>
        <section v-if="finalization" class="scan-card scan-completion" aria-label="Scan completion">
          <h3>Scan completion</h3>
          <p>{{ completionStep }}</p>
          <p>
            Metadata application: {{ finalization.applied ? 'finished' : 'pending' }} · Coverage
            validation: {{ finalization.coverage_completed ? 'finished' : 'pending' }}
          </p>
          <p v-if="!finalization.required_complete" role="note">
            Required completion work is still pending.
          </p>
        </section>
        <SourceScanActivity
          v-if="displayedRunId && displayedSourceId"
          :source-id="displayedSourceId"
          :run-id="displayedRunId"
          :activities="current?.activities ?? []"
        />
      </section>
      <section
        v-show="tab === 'scopes'"
        :id="`${id}-scopes-panel`"
        role="tabpanel"
        :aria-labelledby="`${id}-scopes-tab`"
        tabindex="0"
      >
        <SourceScanScopes
          v-if="current?.scope_details_available && displayedRunId"
          :source-id="current.source_system_id"
          :run-id="displayedRunId"
          :revision="current.scope_revision ?? 0"
          :run-status="current.status"
          :active="tab === 'scopes'"
        />
        <p v-else-if="active && !counters[0]!.value" class="scan-note">
          Waiting for the first catalog or schema to be claimed.
        </p>
        <p v-else class="scan-note">
          Scope details are unavailable for this scan. Technical events are available in scan
          history.
        </p>
      </section>
      <section
        v-show="tab === 'settings'"
        :id="`${id}-settings-panel`"
        role="tabpanel"
        :aria-labelledby="`${id}-settings-tab`"
        tabindex="0"
        class="scan-card"
      >
        <h3><Settings2 aria-hidden="true" />Pinned settings</h3>
        <p class="scan-note">Read-only settings captured for this run.</p>
        <dl class="scan-values">
          <div v-for="[label, value] in settingRows" :key="label">
            <dt>{{ label }}</dt>
            <dd :class="{ 'scan-unavailable': value === 'Unavailable' }">{{ value }}</dd>
          </div>
        </dl>
      </section>
    </div>
    <template #footer>
      <div class="source-progress-footer">
        <a
          v-if="displayedRun"
          :href="`#admin/technical-metadata/source-systems/${displayedRun.source_system_id}/history`"
          @click="emit('close')"
          >View scan history</a
        >
        <div class="source-progress-actions">
          <button
            v-if="active && displayedRunId && canCancel !== false"
            type="button"
            class="button button-secondary"
            :disabled="cancelling"
            @click="emit('cancel')"
          >
            {{ cancelling ? 'Cancelling…' : 'Cancel scan' }}
          </button>
          <button type="button" class="button button-secondary" @click="emit('close')">
            Close
          </button>
        </div>
      </div>
    </template>
  </MarketplaceDialog>
</template>

<style scoped>
.source-scan-dialog :deep(.tag-dialog__body) {
  display: block;
}
.source-scan-dialog :deep(.tag-icon-button) {
  min-width: var(--space-8);
  min-height: var(--space-8);
}
.scan-content {
  min-width: 0;
}
.scan-heading,
.scan-title-row,
.source-progress-actions,
.source-progress-footer,
.scan-operation {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}
.scan-heading {
  flex: 1;
  min-width: 0;
  align-items: flex-start;
}
.scan-heading-icon {
  width: var(--space-6);
  height: var(--space-6);
  flex: none;
  color: var(--status-info);
}
.scan-title-row {
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-3);
}
.scan-identity {
  min-width: 0;
}
.scan-identity p {
  overflow-wrap: anywhere;
}
.scan-header-meta {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-2) var(--space-3);
  margin-left: auto;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.scan-operation {
  justify-content: space-between;
  align-items: flex-start;
  font-size: var(--font-size-caption);
}
.scan-operation strong {
  min-width: 0;
  overflow-wrap: anywhere;
}
.scan-operation > span {
  flex-shrink: 0;
  color: var(--fg-secondary);
}
.scan-current-scope,
.scan-current-scope > div {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-3);
}
.scan-current-scope {
  margin-block: var(--space-1) 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.scan-current-scope dd {
  margin: 0;
  overflow-wrap: anywhere;
}
.scan-progress {
  display: block;
  width: 100%;
  height: var(--space-3);
  margin-top: var(--space-2);
  overflow: hidden;
  border-radius: var(--radius-pill);
  background: var(--border-subtle);
}
.scan-progress::before {
  display: block;
  width: var(--scan-progress-width);
  height: 100%;
  border-radius: inherit;
  background: var(--status-info);
  content: '';
}
.source-progress-counters {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-3);
  margin-block: var(--space-4) var(--space-2);
}
.source-progress-counters > div {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.source-progress-counters svg {
  width: var(--space-7);
  height: var(--space-7);
  flex: none;
  padding: var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--status-info-bg);
  color: var(--status-info);
}
.source-progress-counters dt {
  font-size: var(--font-size-caption);
}
.source-progress-counters dd {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-section-title);
  font-weight: var(--font-weight-semibold);
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}
.scan-note,
.scan-unavailable {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.scan-information {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
}
.scan-information svg,
.scan-card h3 svg {
  width: var(--space-4);
  height: var(--space-4);
  flex: none;
  color: var(--status-info);
}
.scan-performance-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr);
  align-items: start;
  gap: var(--space-3);
}
.scan-performance-side {
  display: grid;
  gap: var(--space-3);
}
.scan-card {
  min-width: 0;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-subtle);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.scan-card h3 {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: 0 0 var(--space-2);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.scan-values,
.scan-phases {
  margin: 0;
  font-size: var(--font-size-caption);
}
.scan-values > div {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, auto);
  gap: var(--space-2);
  padding-block: 0;
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.scan-values dd {
  margin: 0;
  text-align: end;
  overflow-wrap: anywhere;
  font-variant-numeric: tabular-nums;
}
.scan-card .scan-phase-heading {
  margin-top: var(--space-4);
}
.scan-phases > div {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 3fr);
  gap: var(--space-3);
  padding-block: 0;
}
.scan-phases dd {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--space-3);
  margin: 0;
  font-variant-numeric: tabular-nums;
}
.scan-phase-track {
  height: var(--space-2);
  flex: 1;
  overflow: hidden;
  border-radius: var(--radius-pill);
  background: var(--border-subtle);
}
.scan-phase-track > span {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--status-info);
}
.scan-completion {
  margin-top: var(--space-3);
}
.source-progress-footer {
  width: 100%;
  flex-wrap: wrap;
  justify-content: space-between;
}
.source-progress-actions {
  margin-left: auto;
}
@media (width <= 900px) {
  .source-progress-counters {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .scan-heading {
    flex-wrap: wrap;
  }
  .scan-header-meta {
    flex-basis: 100%;
    justify-content: flex-start;
    margin-left: 0;
  }
  .scan-performance-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (width <= 560px) {
  .scan-operation {
    flex-direction: column;
    gap: var(--space-1);
  }
  .source-progress-counters > div {
    gap: var(--space-2);
    padding: var(--space-2);
  }
  .source-progress-counters svg {
    display: none;
  }
  .scan-heading-icon {
    display: none;
  }
  .source-progress-actions,
  .source-progress-actions button {
    flex: 1;
  }
  .source-progress-actions {
    margin-left: 0;
  }
}
</style>

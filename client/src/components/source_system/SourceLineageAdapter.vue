<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { Settings, Workflow } from '@lucide/vue';
import {
  extractLineage,
  getLineageSchedule,
  setLineageSchedule,
  testLineageAdapter,
} from '../../services/sourceLineageAdapter';
import { getSourceSyncRun } from '../../services/sourceSystems';
import type { SourceSystemSyncRunRead } from '../../services/generated/source_system_sync_run_read';
import type { LineageScheduleRead } from '../../services/generated/lineage_schedule_read';
import SourceLineageOutcome from './SourceLineageOutcome.vue';
import SourceSqlWarehouseOutcome from './SourceSqlWarehouseOutcome.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import { scanDate, scanStatus, scanTone } from './scanHistory';
const props = defineProps<{
  systemId: number;
  declaredEnabled: boolean;
  runtimeEnabled: boolean;
  configurationReady: boolean;
  configurationError?: string;
}>();
const emit = defineEmits<{ retry: []; configure: [] }>();
const configured = computed(
  () => props.configurationReady && (props.declaredEnabled || props.runtimeEnabled),
);
const testing = ref(false);
const submitting = ref(false);
const message = ref('');
const testAction = ref('');
const run = ref<SourceSystemSyncRunRead | null>(null);
const schedule = ref<LineageScheduleRead | null>(null);
const scheduleEnabled = ref(false);
const interval = ref(1440);
const scheduleLoading = ref(false);
const scheduleSaving = ref(false);
const scheduleError = ref('');
const scheduleNotice = ref('');
const intervalValid = computed(
  () => Number.isInteger(interval.value) && interval.value >= 1 && interval.value <= 10080,
);
// A saved interval remains available when the schedule is turned back on.
const scheduleChanged = computed(
  () =>
    !!schedule.value &&
    (scheduleEnabled.value !== schedule.value.is_enabled ||
      interval.value !== (schedule.value.interval_minutes ?? 60)),
);
const controller = new AbortController();
let timer: ReturnType<typeof setTimeout> | undefined;
let revision = 0;
let scheduleRevision = 0;
// Navigation stops local requests and polling; it never cancels independently queued lineage work.
onBeforeUnmount(() => {
  controller.abort();
  clearTimeout(timer);
});
async function loadSchedule() {
  // Stored lineage timing does not borrow the metadata scan schedule or overwrite unsaved Source settings.
  const current = ++scheduleRevision;
  scheduleLoading.value = true;
  scheduleError.value = '';
  try {
    const result = await getLineageSchedule(props.systemId, controller.signal);
    if (controller.signal.aborted || current !== scheduleRevision) return;
    schedule.value = result;
    scheduleEnabled.value = result.is_enabled;
    interval.value = result.interval_minutes ?? 60;
  } catch {
    if (!controller.signal.aborted && current === scheduleRevision)
      scheduleError.value = 'Could not load the lineage schedule. Retry to view or change it.';
  } finally {
    if (current === scheduleRevision) scheduleLoading.value = false;
  }
}
watch(
  () => props.systemId,
  () => {
    revision += 1;
    clearTimeout(timer);
    run.value = null;
    message.value = '';
    testAction.value = '';
    void loadSchedule();
  },
  { immediate: true },
);
async function test() {
  // The adapter reports declared REST and/or Databricks runtime availability without retaining provider events.
  const current = revision;
  testing.value = true;
  message.value = '';
  testAction.value = '';
  try {
    const result = await testLineageAdapter(props.systemId, controller.signal);
    if (!controller.signal.aborted && current === revision) {
      message.value = result.message;
      testAction.value = result.action;
    }
  } catch {
    if (!controller.signal.aborted)
      message.value = 'Lineage test failed. Review the saved provider settings and permissions.';
  } finally {
    testing.value = false;
  }
}
async function poll() {
  // A lineage job uses the ordinary Source progress contract while retaining independent provider outcomes.
  if (!run.value || controller.signal.aborted) return;
  const current = revision;
  try {
    const result = await getSourceSyncRun(props.systemId, run.value.id, controller.signal);
    if (controller.signal.aborted || current !== revision) return;
    run.value = result;
    if (['queued', 'running'].includes(run.value.status)) timer = setTimeout(poll, 1500);
  } catch {
    if (!controller.signal.aborted)
      message.value =
        'Could not refresh lineage status. Review scan history for the retained result.';
  }
}
async function extract() {
  // Submit one lineage-only job; no metadata or SQL-enrichment job is issued by this action.
  const current = revision;
  submitting.value = true;
  message.value = '';
  testAction.value = '';
  try {
    const result = await extractLineage(props.systemId);
    if (controller.signal.aborted || current !== revision) return;
    run.value = result;
    message.value = 'Lineage extraction queued. You can leave this page.';
    await poll();
  } catch {
    if (!controller.signal.aborted)
      message.value =
        'Could not queue lineage extraction. Review the saved provider settings and permissions.';
  } finally {
    submitting.value = false;
  }
}
function changeScheduleEnabled() {
  // Turning automatic extraction off keeps the saved interval for the next activation.
  if (!scheduleEnabled.value) interval.value = schedule.value?.interval_minutes ?? 60;
  scheduleNotice.value = '';
}
async function saveSchedule() {
  // Explicit saves preserve the previous schedule on failure and cannot affect a running extraction.
  if (
    !scheduleChanged.value ||
    !intervalValid.value ||
    (scheduleEnabled.value && !configured.value)
  )
    return;
  scheduleSaving.value = true;
  scheduleError.value = '';
  scheduleNotice.value = '';
  try {
    const result = await setLineageSchedule(props.systemId, {
      is_enabled: scheduleEnabled.value,
      interval_minutes: interval.value,
    });
    if (!controller.signal.aborted) {
      schedule.value = result;
      scheduleEnabled.value = result.is_enabled;
      interval.value = result.interval_minutes ?? 60;
      scheduleNotice.value = 'Lineage schedule saved.';
    }
  } catch {
    if (!controller.signal.aborted)
      scheduleError.value =
        'Could not save the lineage schedule. Your changes are still here; retry when available.';
  } finally {
    scheduleSaving.value = false;
  }
}
</script>
<template>
  <section
    class="source-lineage-settings lineage-adapter"
    aria-labelledby="source-lineage-adapter-title"
  >
    <h3 id="source-lineage-adapter-title"><Workflow :size="18" aria-hidden="true" /> Lineage</h3>
    <div class="lineage-columns">
      <section class="lineage-providers" aria-labelledby="source-lineage-providers">
        <h4 id="source-lineage-providers">Providers</h4>
        <p v-if="configurationError" class="source-error" role="alert">
          {{ configurationError }}
          <button type="button" class="button button-secondary" @click="emit('retry')">
            Retry lineage settings
          </button>
        </p>
        <p v-else-if="!configurationReady" role="status">Loading saved lineage configuration…</p>
        <dl v-else class="lineage-provider-status">
          <dt>Declared REST lineage</dt>
          <dd>
            <MarketplaceStatusBadge
              :tone="declaredEnabled ? 'success' : 'neutral'"
              :label="declaredEnabled ? 'Enabled' : 'Disabled'"
            />
          </dd>
          <dt>Databricks SQL runtime lineage</dt>
          <dd>
            <MarketplaceStatusBadge
              :tone="runtimeEnabled ? 'success' : 'neutral'"
              :label="runtimeEnabled ? 'Enabled' : 'Disabled'"
            />
          </dd>
        </dl>
        <button type="button" class="source-settings-text-button" @click="emit('configure')">
          <Settings :size="16" aria-hidden="true" /> Configure providers
        </button>
      </section>
      <form class="lineage-schedule" @submit.prevent="saveSchedule">
        <h4>Lineage schedule</h4>
        <p v-if="scheduleLoading" role="status">Loading lineage schedule…</p>
        <template v-else-if="schedule">
          <label class="lineage-schedule-toggle">
            Enable automatic lineage extraction
            <span class="lineage-switch">
              <input
                v-model="scheduleEnabled"
                type="checkbox"
                role="switch"
                @change="changeScheduleEnabled"
                :disabled="scheduleSaving || (!configured && !schedule.is_enabled)"
              />
              <span aria-hidden="true"></span>
            </span>
          </label>
          <div v-if="scheduleEnabled" class="glossary-form-field">
            <label :for="`lineage-interval-${systemId}`">Lineage interval (minutes)</label>
            <input
              :id="`lineage-interval-${systemId}`"
              v-model.number="interval"
              class="glossary-form-control"
              type="number"
              min="1"
              max="10080"
              required
              :disabled="scheduleSaving"
              :aria-invalid="!intervalValid"
            />
          </div>
          <p v-if="!intervalValid" class="source-error">
            Enter an interval from 1 to 10,080 minutes.
          </p>
          <p v-if="scheduleEnabled && !configured" class="source-error">
            Enable a lineage provider before scheduling extraction.
          </p>
          <p class="source-muted">
            {{
              schedule.next_run_at
                ? `Next lineage run: ${scanDate(schedule.next_run_at)}`
                : 'No run scheduled'
            }}
          </p>
          <p v-if="schedule.last_enqueued_at" class="source-muted">
            Last queued: {{ scanDate(schedule.last_enqueued_at) }}
          </p>
          <button
            v-if="scheduleChanged || scheduleSaving"
            type="submit"
            class="button button-secondary"
            :disabled="scheduleSaving || !intervalValid || (scheduleEnabled && !configured)"
          >
            {{ scheduleSaving ? 'Saving schedule…' : 'Save lineage schedule' }}
          </button>
        </template>
        <p v-if="scheduleNotice" role="status">{{ scheduleNotice }}</p>
        <p v-if="scheduleError" class="source-error" role="alert">
          {{ scheduleError }}
          <button
            v-if="!schedule"
            type="button"
            class="button button-secondary"
            @click="loadSchedule"
          >
            Retry lineage schedule
          </button>
        </p>
      </form>
    </div>
    <footer class="lineage-footer">
      <p class="source-muted">
        {{
          configurationReady && !configured
            ? 'Enable a lineage provider to schedule, test or run lineage.'
            : 'Lineage runs independently of metadata scanning and SQL Warehouse enrichment.'
        }}
      </p>
      <div class="lineage-actions">
        <button
          type="button"
          class="button button-secondary"
          :disabled="!configured || testing || submitting"
          @click="test"
        >
          {{ testing ? 'Testing lineage…' : 'Test lineage' }}
        </button>
        <button
          type="button"
          class="button button-secondary"
          :disabled="
            !configured ||
            testing ||
            submitting ||
            (!!run && ['queued', 'running'].includes(run.status))
          "
          @click="extract"
        >
          Run lineage
        </button>
      </div>
    </footer>
    <div v-if="message" role="status">
      <p>{{ message }}</p>
      <p v-if="testAction">{{ testAction }}</p>
    </div>
    <template v-if="run">
      <p>
        Lineage extraction #{{ run.id }}
        <MarketplaceStatusBadge :tone="scanTone(run.status)" :label="scanStatus(run.status)" />
      </p>
      <SourceLineageOutcome v-if="run.lineage_result" :outcome="run.lineage_result" />
      <SourceLineageOutcome
        v-if="run.runtime_lineage_result"
        :outcome="run.runtime_lineage_result"
      />
      <SourceSqlWarehouseOutcome
        v-if="run.sql_warehouse_result"
        :outcome="run.sql_warehouse_result"
        lineage
      />
    </template>
  </section>
</template>
<style scoped src="../shared/editor-form.css"></style>
<style scoped>
.lineage-adapter,
.lineage-schedule,
.lineage-providers {
  display: grid;
  align-content: start;
  gap: var(--space-3);
}

.lineage-adapter h3,
.lineage-adapter h4,
.lineage-adapter p {
  margin: 0;
}

.lineage-adapter h3,
.lineage-schedule-toggle {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.lineage-columns {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-5);
}

.lineage-provider-status {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-2);
  margin: 0;
}

.lineage-provider-status dd {
  margin: 0;
}

.lineage-schedule {
  padding-inline-start: var(--space-5);
  border-inline-start: var(--border-width) solid var(--border-default);
}

.lineage-schedule-toggle,
.lineage-footer {
  justify-content: space-between;
}

.lineage-switch {
  position: relative;
  display: grid;
  width: var(--space-8);
  min-height: var(--space-8);
  flex-shrink: 0;
  align-items: center;
}

.lineage-switch input {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  margin: 0;
  cursor: pointer;
  opacity: 0;
}

.lineage-switch input:disabled {
  cursor: not-allowed;
}

.lineage-switch span {
  display: flex;
  height: var(--space-5);
  align-items: center;
  padding-inline: var(--space-1);
  border: var(--border-width) solid var(--fg-secondary);
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  pointer-events: none;
}

.lineage-switch span::before {
  width: var(--space-4);
  height: var(--space-4);
  border-radius: var(--radius-pill);
  background: var(--fg-secondary);
  content: '';
}

.lineage-switch input:checked + span {
  justify-content: flex-end;
  border-color: var(--status-success);
  background: var(--status-success-bg);
}

.lineage-switch input:checked + span::before {
  background: var(--status-success);
}

.lineage-switch input:focus-visible + span {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}

.lineage-switch input:disabled + span {
  opacity: 0.65;
}

.lineage-footer,
.lineage-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
}

.lineage-footer {
  padding-top: var(--space-3);
  border-top: var(--border-width) solid var(--border-default);
}

.lineage-schedule button,
.lineage-providers button {
  justify-self: start;
}

@media (max-width: 700px) {
  .lineage-columns {
    grid-template-columns: minmax(0, 1fr);
  }

  .lineage-schedule {
    padding-top: var(--space-4);
    padding-inline-start: 0;
    border-top: var(--border-width) solid var(--border-default);
    border-inline-start: 0;
  }
}
</style>

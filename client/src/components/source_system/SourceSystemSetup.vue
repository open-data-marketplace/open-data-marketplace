<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import {
  Check,
  ArrowLeft,
  ArrowRight,
  RefreshCw,
  CircleAlert,
  Database,
  UsersRound,
} from '@lucide/vue';
import SourceSystemForm from './SourceSystemForm.vue';
import SourceScanMapping from './SourceScanMapping.vue';
import SourceCatalogWorklist from './SourceCatalogWorklist.vue';
import UnityCatalogFetchDialog from './UnityCatalogFetchDialog.vue';
import SourceScanReview from './SourceScanReview.vue';
import DomainChangeConfirmation from './DomainChangeConfirmation.vue';
import { useUnsavedChanges, requestUnsavedAction } from '../../composables/useUnsavedChanges';
import { confirmAction } from '../../composables/useActionConfirmation';
import { getCatalogEditor } from '../../services/catalogReview';
import { ApiError } from '../../services/auth';
import {
  getSourceSchedule,
  getSourceConnection,
  getSourceSystemFilterOptions,
  type ConnectorConfiguration,
  getSourceSyncRun,
  listSourceSyncRuns,
  type SourceSystem,
  type SourceTypeOption,
} from '../../services/sourceSystems';
import {
  createPolicy,
  discardPolicy,
  editablePolicy,
  listPolicies,
  savePolicy,
  previewPolicy,
  policyImpacts,
  publishPolicy,
  containerDecisions,
  discoverContainers,
  discoverCatalogs,
  testPolicyRule,
  type PolicyRead,
  type DraftPolicy,
  type PreviewRead,
  type ContainerPage,
} from '../../services/sourceScanPolicies';
import type { SourceSystemSyncRunRead } from '../../services/generated/source_system_sync_run_read';
import type { SourceSystemSyncScheduleRead } from '../../services/generated/source_system_sync_schedule_read';

const props = defineProps<{
  system: SourceSystem | null;
  sourceTypes: SourceTypeOption[];
  connectorConfigurations?: ConnectorConfiguration[];
  guidedEdit?: boolean;
  mappingOnly?: boolean;
}>();
const configurations = ref(props.connectorConfigurations ?? []);
const configuration = computed(() =>
  configurations.value.find((profile) =>
    profile.source_types.includes(source.value?.source_type ?? ''),
  ),
);
// Manual sources have general settings and skip the scan setup workflow.
const manualSource = computed(() => source.value?.source_type === 'manual');
const simpleFlow = computed(
  () =>
    configuration.value?.flow === 'database' ||
    configuration.value?.flow === 'configuration' ||
    (!props.mappingOnly && configuration.value?.code === 'unity_catalog'),
);
const emit = defineEmits<{
  saved: [source: SourceSystem, destination?: 'overview'];
  cancel: [];
  stageChange: [step: number];
  connectionChange: [connector: string | null];
}>();
const source = ref(props.system);
// The dedicated mapping tab opens the workspace directly, independently of connection editing.
const step = ref(props.mappingOnly ? 1 : 0);
const mappingStarted = ref(props.mappingOnly === true);
const formScreen = ref<'general' | 'connection'>('general');
// A saved connection marks completion even before discovery or rule authoring succeeds.
const setupComplete = ref(false);
const mappingFocus = ref('');
watch(
  step,
  (value) => {
    if (value > 0) mappingStarted.value = true;
    emit('stageChange', value);
  },
  { flush: 'sync' },
);
const supported = computed(
  () =>
    !source.value ||
    configurations.value.some((profile) =>
      profile.source_types.includes(source.value?.source_type ?? ''),
    ),
);
const titles = computed(() => [
  'Connection & setup',
  catalogOnly.value ? 'Resolve catalog scope' : 'Scan scope & data domains',
  ...(!catalogOnly.value ? ['Review scan policy'] : []),
]);
const record = ref<PolicyRead>();
const catalogWorkspace = ref<InstanceType<typeof SourceCatalogWorklist>>();
const draft = ref<DraftPolicy>(editablePolicy());
const preview = ref<PreviewRead>();
const page = ref<ContainerPage>();
const busy = ref(false);
const publishing = ref(false);
const discovering = ref(false);
const catalogOnly = computed(() => configuration.value?.review_container_kind === 'catalog');
const unityMappingStep = computed(
  () => configuration.value?.code === 'unity_catalog' && step.value === 1,
);
const catalogFetchState = ref<'idle' | 'loading' | 'success' | 'partial' | 'error' | 'timeout'>(
  'idle',
);
const fetchPopupDismissed = ref(false);
const catalogWorkspaceHidden = ref(false);
const retryFetching = ref<HTMLButtonElement>();
const fetchProblem = computed(() =>
  ['error', 'partial', 'timeout'].includes(catalogFetchState.value),
);
const fetchPopupState = computed(() =>
  unityMappingStep.value &&
  !fetchPopupDismissed.value &&
  (catalogFetchState.value === 'loading' ||
    catalogFetchState.value === 'error' ||
    catalogFetchState.value === 'partial' ||
    catalogFetchState.value === 'timeout')
    ? catalogFetchState.value
    : undefined,
);
let discoveryController: AbortController | undefined;
let discoveryTimeout: ReturnType<typeof setTimeout> | undefined;
let discoverySequence = 0;
// Existing policy defaults must load before the form takes its editable initial values.
const loading = ref(!props.connectorConfigurations || (!!source.value && supported.value));
const error = ref('');
const stale = ref(false);
const published = ref(false);
const resumable = ref(false);
const job = ref<SourceSystemSyncRunRead>();
const schedule = ref<SourceSystemSyncScheduleRead | null>(null);
const guard = useUnsavedChanges(() => draft.value, {
  ready: () => !!record.value,
  busy: () => busy.value,
});
const jobActive = computed(() => job.value && ['queued', 'running'].includes(job.value.status));
let timer: ReturnType<typeof setTimeout> | undefined;
let progress: AbortController | undefined;
let disposed = false;
onBeforeUnmount(() => {
  disposed = true;
  stopPolling();
  clearTimeout(discoveryTimeout);
  discoverySequence++;
  discoveryController?.abort();
});
watch(fetchPopupState, async (current, previous) => {
  if (current || !previous) return;
  await nextTick();
  if (!disposed && step.value === 1) {
    if (catalogWorkspaceHidden.value) retryFetching.value?.focus();
    else catalogWorkspace.value?.focusSearch();
  }
});
function closeFetchPopup() {
  // Keep staged work mounted, but do not expose incomplete inventory after dismissal.
  fetchPopupDismissed.value = true;
  if (fetchProblem.value) catalogWorkspaceHidden.value = true;
}
function message(caught: unknown) {
  // Deliberate server errors explain stale drafts, authority and connector failures without secrets.
  return caught instanceof Error
    ? caught.message
    : 'Unable to complete this operation. Please retry.';
}
async function initialize(unmatched?: 'source_default' | 'unassigned', resume = false) {
  if (!source.value) return;
  loading.value = true;
  error.value = '';
  try {
    const [policies, timing, runs, connection] = await Promise.all([
      listPolicies(source.value.id),
      getSourceSchedule(source.value.id),
      listSourceSyncRuns(source.value.id, 0, 1),
      getSourceConnection(source.value.id),
    ]);
    if (disposed) return;
    schedule.value = timing;
    setupComplete.value = setupComplete.value || !!connection;
    if (props.mappingOnly || (resume && setupComplete.value)) step.value = 1;
    const existing = policies.find((p) => p.status === 'draft');
    if (existing) record.value = existing;
    else {
      const active =
        policies.find((p) => p.id === source.value?.active_scan_policy_id) ||
        policies.find((p) => p.status === 'published');
      const input = editablePolicy(active);
      if (!active && catalogOnly.value) {
        input.catalog_review_enabled = true;
        input.default_scan_action = 'exclude';
      }
      if (unmatched) input.unmatched_domain_action = unmatched;
      record.value = await createPolicy(source.value.id, input);
      if (disposed) return;
    }
    draft.value = editablePolicy(record.value);
    if (catalogOnly.value) {
      const editorWork = await getCatalogEditor(source.value.id, record.value.id);
      if (disposed) return;
      resumable.value =
        setupComplete.value ||
        !!editorWork.content ||
        record.value.scope_rules.some((rule) => rule.logical_key);
    }
    guard.markSaved();
    if (!catalogOnly.value)
      page.value = await containerDecisions(source.value.id, record.value.id, {
        parent_id: 0,
        kind: catalogOnly.value ? 'catalog' : undefined,
        limit: 15,
      });
    if (disposed) return;
    stopPolling();
    job.value = undefined;
    if (runs.items[0] && ['queued', 'running'].includes(runs.items[0].status)) {
      job.value = runs.items[0];
      poll();
    }
  } catch (caught) {
    error.value = message(caught);
  } finally {
    loading.value = false;
  }
}
async function retryConfiguration() {
  // Recover the direct mapping destination after a failed policy read without opening connection settings.
  await initialize(undefined, true);
  if (props.mappingOnly && record.value) await discover();
}
async function configured(
  saved: SourceSystem,
  setup?: {
    multiple: boolean;
    unmatched: 'source_default' | 'unassigned';
    connectionChanged?: boolean;
  },
) {
  // Unity setup automatically fetches catalog names; saving never imports Assets or traverses child metadata.
  source.value = saved;
  setupComplete.value = true;
  if (props.guidedEdit) formScreen.value = 'connection';
  if (!props.system) {
    emit('saved', saved);
    return;
  }
  if (simpleFlow.value) {
    emit('saved', saved);
    return;
  }
  if (!supported.value) {
    emit('saved', saved);
    return;
  }
  if (catalogOnly.value && mappingStarted.value && record.value) {
    step.value = 1;
    if (setup?.connectionChanged !== false || catalogFetchState.value !== 'success')
      await discover();
    return;
  }
  await initialize(setup?.unmatched);
  if (disposed) return;
  if (record.value) {
    if (setup && draft.value.unmatched_domain_action !== setup.unmatched) {
      draft.value.unmatched_domain_action = setup.unmatched;
      if (!(await persist())) return;
    }
    if (disposed) return;
    step.value = 1;
    if (catalogOnly.value) await discover();
  }
}
function catalogChanged(policy: PolicyRead) {
  // Only initial loading and the complete review batch update the shared draft revision.
  record.value = policy;
  draft.value = editablePolicy(policy);
  preview.value = undefined;
  guard.markSaved();
}
async function persist(): Promise<boolean> {
  if (!source.value || !record.value || busy.value) return false;
  busy.value = true;
  error.value = '';
  preview.value = undefined;
  try {
    record.value = await savePolicy(source.value.id, record.value, draft.value);
    if (disposed) return false;
    draft.value = editablePolicy(record.value);
    guard.markSaved();
    return true;
  } catch (caught) {
    error.value = message(caught);
    if (caught instanceof ApiError && caught.status === 409) stale.value = true;
    return false;
  } finally {
    busy.value = false;
  }
}
async function reloadDraft() {
  // Concurrent edits require an explicit discard before replacing the local draft.
  if (catalogOnly.value) {
    await requestUnsavedAction(() => {
      void initialize();
      stale.value = false;
    });
    return;
  }
  await guard.confirm(() => {
    void initialize();
    stale.value = false;
  });
}
async function review() {
  if (busy.value || publishing.value || jobActive.value) return;
  if (catalogOnly.value) {
    if (discovering.value || fetchProblem.value || catalogWorkspaceHidden.value) {
      error.value = 'Fetch the complete catalog inventory successfully before publishing.';
      return;
    }
    if (!catalogWorkspace.value) {
      error.value = 'Catalog workspace is unavailable. Reload before publishing.';
      return;
    }
    // Keep publication visible until the complete Mapping rules revision is activated.
    publishing.value = true;
    try {
      if (!(await catalogWorkspace.value.prepareReview())) return;
      if (await loadPreview()) await apply(false);
    } finally {
      publishing.value = false;
    }
    return;
  }
  await requestUnsavedAction(() => {
    void loadPreview();
  });
}
async function loadPreview(): Promise<boolean> {
  // Mapping preparation can finish after the administrator has left setup.
  if (disposed) return false;
  if (guard.dirty.value && !(await persist())) return false;
  if (!source.value || !record.value) return false;
  busy.value = true;
  error.value = '';
  try {
    // Refresh the displayed snapshot too: a new token must never describe hidden concurrent edits.
    const latest = (await listPolicies(source.value.id)).find(
      (policy) => policy.id === record.value?.id,
    );
    if (disposed) return false;
    if (!latest || latest.status !== 'draft')
      throw new Error(
        'This policy has already been published. Reload the source to create a new draft.',
      );
    if (catalogOnly.value && latest.revision !== record.value.revision)
      throw new ApiError(
        'The shared draft changed. Reconcile your preserved local work before publishing.',
        409,
      );
    record.value = latest;
    draft.value = editablePolicy(latest);
    guard.markSaved();
    preview.value = await previewPolicy(source.value.id, record.value.id);
    if (preview.value.policy) {
      record.value = preview.value.policy;
      draft.value = editablePolicy(record.value);
      guard.markSaved();
    }
    stale.value = false;
    if (!catalogOnly.value) step.value = 2;
    return true;
  } catch (caught) {
    error.value = message(caught);
    if (caught instanceof ApiError && caught.status === 409) stale.value = true;
    return false;
  } finally {
    busy.value = false;
  }
}
async function discover() {
  if (disposed || !source.value || (!catalogOnly.value && jobActive.value) || busy.value) return;
  if (guard.dirty.value && !(await persist())) return;
  busy.value = true;
  error.value = '';
  preview.value = undefined;
  const request = ++discoverySequence;
  const controller = new AbortController();
  discoveryController = controller;
  const unityFetch = unityMappingStep.value;
  clearTimeout(discoveryTimeout);
  if (unityFetch) {
    catalogFetchState.value = 'loading';
    fetchPopupDismissed.value = false;
    // Bound this page's waiting time, not the connector's backend execution or configuration.
    discoveryTimeout = setTimeout(() => {
      if (disposed || request !== discoverySequence) return;
      discoverySequence++;
      discoveryTimeout = undefined;
      catalogFetchState.value = 'timeout';
      controller.abort();
      busy.value = false;
      discovering.value = false;
    }, 30_000);
  }
  try {
    discovering.value = true;
    const result = catalogOnly.value
      ? await discoverCatalogs(source.value.id, controller.signal)
      : await discoverContainers(source.value.id);
    if (disposed || request !== discoverySequence || controller.signal.aborted) return;
    // Discovery now owns the displayed job. Leave the underlying scan running on the server.
    stopPolling();
    job.value = result;
    if (unityFetch && result.status !== 'succeeded') {
      catalogFetchState.value = result.status === 'partially_succeeded' ? 'partial' : 'error';
      return;
    }
    if (catalogOnly.value && record.value) {
      await nextTick();
      if (!catalogWorkspace.value) throw new Error('Catalog workspace is unavailable.');
      await catalogWorkspace.value.prepareInventory();
      if (disposed || request !== discoverySequence || controller.signal.aborted) return;
      if (unityFetch) {
        catalogFetchState.value = 'success';
        catalogWorkspaceHidden.value = false;
      }
    } else poll();
  } catch (caught) {
    if (disposed || request !== discoverySequence || controller.signal.aborted) return;
    if (unityFetch) catalogFetchState.value = 'error';
    else error.value = message(caught);
  } finally {
    if (!disposed && request === discoverySequence) {
      clearTimeout(discoveryTimeout);
      busy.value = false;
      discovering.value = false;
    }
  }
}
function stopPolling() {
  // Invalidate both scheduled and in-flight reads when the displayed job changes.
  clearTimeout(timer);
  progress?.abort();
}
function poll() {
  // Stop polling on terminal state or unmount; partial discovery stays explicit and retryable.
  if (disposed) return;
  stopPolling();
  progress = new AbortController();
  const { signal } = progress;
  timer = setTimeout(async () => {
    if (disposed || !source.value || !job.value) return;
    try {
      const run = await getSourceSyncRun(source.value.id, job.value.id, signal);
      // A late terminal result must not reload the mapping inventory after leaving setup.
      if (signal.aborted) return;
      job.value = run;
      if (jobActive.value) poll();
      else if (record.value) {
        const decisions = await containerDecisions(source.value.id, record.value.id, {
          kind: catalogOnly.value ? 'catalog' : undefined,
          parent_id: 0,
          limit: 15,
        });
        if (signal.aborted) return;
        page.value = decisions;
        if (!published.value) preview.value = undefined;
      }
    } catch (caught) {
      if (signal.aborted) return;
      error.value = `Progress unavailable. ${message(caught)}`;
    }
  }, 1200);
}
const domainConfirmation = ref<InstanceType<typeof DomainChangeConfirmation>>();
async function apply(scan: boolean) {
  if (disposed || !source.value || !record.value || !preview.value || busy.value || jobActive.value)
    return;
  if (preview.value.validation?.some((issue) => issue.blocking)) {
    error.value = 'Resolve the scan policy validation errors before publishing.';
    return;
  }
  const publicationTrigger = document.activeElement;
  busy.value = true;
  error.value = '';
  try {
    // Review the complete policy impact, independent of which editor or bulk operation changed the draft.
    const sourceId = source.value.id,
      policyId = record.value.id,
      token = preview.value.token;
    if (catalogOnly.value && (preview.value.domain_changes || preview.value.ownership_exceptions)) {
      if (!domainConfirmation.value)
        throw new Error('Ownership confirmation is unavailable. Retry before publishing.');
      if (
        !(await domainConfirmation.value.confirm(
          (category, offset) => policyImpacts(sourceId, policyId, category, offset),
          scan ? 'Confirm & start scan' : 'Confirm & publish',
        ))
      )
        return;
    }
    if (disposed) return;
    // A different preview must never inherit an acknowledgement from an earlier impact review.
    if (record.value.id !== policyId || preview.value?.token !== token)
      throw new Error('The review changed. Refresh the preview and confirm again.');
    record.value = await publishPolicy(sourceId, policyId, token, scan);
    if (disposed) return;
    published.value = true;
    guard.markSaved();
    if (catalogOnly.value) emit('saved', source.value, 'overview');
    if (scan) {
      const runs = await listSourceSyncRuns(source.value.id, 0, 1);
      if (disposed) return;
      job.value = runs.items[0];
      poll();
    }
  } catch (caught) {
    error.value = message(caught);
    if (caught instanceof ApiError && caught.status === 409) {
      preview.value = undefined;
      stale.value = true;
    }
  } finally {
    busy.value = false;
    // Restore the initiating action after cancellation once the busy controls are enabled again.
    await nextTick();
    if (publicationTrigger instanceof HTMLElement && publicationTrigger.isConnected)
      publicationTrigger.focus();
  }
}
async function discard() {
  // One deliberate confirmation covers saved and unsaved draft work while retaining the active policy.
  if (!source.value || !record.value || busy.value || published.value) return;
  if (
    !(await confirmAction(
      `Discard draft version ${record.value.version}? Saved draft rules and unsaved edits will be removed. The published policy and existing assets are preserved.`,
      'Discard policy draft',
    ))
  )
    return;
  if (disposed) return;
  busy.value = true;
  error.value = '';
  try {
    await discardPolicy(source.value.id, record.value);
    guard.markSaved();
    emit('saved', source.value);
  } catch (caught) {
    error.value = message(caught);
  } finally {
    busy.value = false;
  }
}
async function testRule(category: 'scope' | 'domain', index: number) {
  // Save first so tested matches correspond to a durable draft revision.
  if (guard.dirty.value && !(await persist())) return undefined;
  if (!source.value || !record.value) return undefined;
  try {
    return await testPolicyRule(source.value.id, record.value.id, category, index);
  } catch (caught) {
    error.value = message(caught);
    return undefined;
  }
}
onMounted(async () => {
  // Existing detail pages load the same public adapter descriptions used by creation and filtering.
  if (!props.connectorConfigurations && !manualSource.value) {
    try {
      configurations.value = (await getSourceSystemFilterOptions()).connector_configurations ?? [];
      if (disposed) return;
    } catch {
      error.value = 'Unable to load connector configuration. Reload before editing.';
      loading.value = false;
      return;
    }
  }
  if (simpleFlow.value) {
    // Existing Unity connections retain their saved identity lock without reading or creating mapping policies.
    if (props.system && configuration.value?.code === 'unity_catalog') {
      try {
        setupComplete.value = !!(await getSourceConnection(props.system.id));
      } catch (caught) {
        error.value = message(caught);
      }
    }
    loading.value = false;
    return;
  }
  if (props.system && supported.value) {
    await initialize(undefined, !props.guidedEdit);
    if (step.value === 1 && catalogOnly.value && record.value) await discover();
  } else loading.value = false;
});
</script>
<template>
  <DomainChangeConfirmation ref="domainConfirmation" />
  <UnityCatalogFetchDialog
    v-if="fetchPopupState"
    :state="fetchPopupState"
    @close="closeFetchPopup"
    @retry="discover"
  />
  <section
    class="scan-workflow"
    :aria-labelledby="
      system &&
      !manualSource &&
      (mappingOnly || (configuration?.code !== 'unity_catalog' && (!guidedEdit || step > 0)))
        ? 'scan-workflow-title'
        : undefined
    "
    :aria-busy="busy || loading"
  >
    <header
      v-if="
        system &&
        !manualSource &&
        (mappingOnly || (configuration?.code !== 'unity_catalog' && (!guidedEdit || step > 0)))
      "
      class="scan-workflow-heading"
    >
      <div>
        <h2 id="scan-workflow-title">
          {{
            published ? 'Scan policy published' : mappingOnly ? 'Mapping Catalogs' : titles[step]
          }}
        </h2>
        <p v-if="!mappingOnly">
          {{ source?.name || 'Register your source' }} ·
          {{
            step === 2
              ? 'Preview the effect before importing or updating assets.'
              : step === 1 && catalogOnly
                ? 'Create rules to work through discovered catalogs. Resolved items leave this list.'
                : 'Connect once. Choose what to scan and who owns the data.'
          }}
        </p>
      </div>
      <span v-if="record" class="scan-version"
        >Version {{ record.version }} · {{ record.status
        }}<span v-if="guard.dirty.value"> · Unsaved changes</span></span
      >
    </header>
    <!-- Explain the ownership boundary and the explicit team-access step before administrators author mappings. -->
    <section
      v-if="mappingOnly"
      class="catalog-mapping-intro"
      aria-labelledby="catalog-mapping-purpose"
    >
      <div class="catalog-mapping-intro__heading">
        <span class="catalog-mapping-intro__icon" aria-hidden="true">
          <Database :size="40" /><UsersRound :size="28" />
        </span>
        <div>
          <h3 id="catalog-mapping-purpose">Give Data Domain teams ownership of their catalogs</h3>
          <p>
            Assign catalogs to the Data Domain responsible for them. Give teams a clear boundary to
            organize their metadata and manage what is scanned.
          </p>
        </div>
      </div>
      <ol class="catalog-mapping-intro__steps" aria-label="Catalog ownership setup">
        <li>
          <span aria-hidden="true">1</span>
          <div>
            <strong>Assign catalogs</strong>
            <p>Map catalog names or patterns to the accountable Data Domain.</p>
          </div>
        </li>
        <li>
          <span aria-hidden="true">2</span>
          <div>
            <strong>Enable team management</strong>
            <p>
              Use Filter Groups to authorize team members to manage scan filters within their
              catalogs.
            </p>
          </div>
        </li>
        <li>
          <span aria-hidden="true">3</span>
          <div>
            <strong>Publish mappings</strong>
            <p>Activate the mappings. Existing metadata updates during the next scan.</p>
          </div>
        </li>
      </ol>
      <p class="catalog-mapping-intro__boundary">
        Teams can narrow scan scope within their assigned catalogs. Only administrators can change
        catalog-to-domain mappings.
      </p>
    </section>
    <ol
      v-if="supported && source && !simpleFlow && !guidedEdit && !mappingOnly"
      class="scan-steps"
      aria-label="Source setup progress"
    >
      <li
        v-for="(label, index) in titles"
        :key="label"
        :aria-current="index === step ? 'step' : undefined"
        :class="{ 'is-complete': index < step }"
      >
        <span
          ><Check v-if="index < step" :size="16" aria-hidden="true" /><template v-else>{{
            index + 1
          }}</template></span
        >{{ label }}<small v-if="index < step">completed</small>
      </li>
    </ol>
    <p v-if="error" class="scan-notice scan-notice--error" role="alert">
      {{ error }}
      <button
        v-if="stale && step !== 2"
        type="button"
        class="secondary-button"
        @click="reloadDraft"
      >
        Reload draft
      </button>
    </p>
    <p v-if="loading" role="status">Loading source configuration…</p>
    <p
      v-if="!loading && source && supported && !simpleFlow && !record"
      class="scan-notice"
      role="status"
    >
      Configuration unavailable.
      <button type="button" @click="retryConfiguration">Retry</button>
    </p>
    <SourceSystemForm
      v-if="step === 0 && !loading && (simpleFlow || record || !source || !supported)"
      :system="source"
      :source-types="sourceTypes"
      :connector-configurations="configurations"
      :initial-unmatched="draft.unmatched_domain_action"
      :initial-multiple="draft.domain_rules.length > 0"
      :workflow="supported || simpleFlow"
      :guided="!system || (guidedEdit && supported)"
      :initial-screen="formScreen"
      @connection-change="emit('connectionChange', $event)"
      :general-information-locked="!!system && setupComplete"
      @saved="configured"
      @cancel="emit('cancel')"
    />
    <p v-if="step === 0 && resumable && !loading && !guidedEdit" class="scan-notice" role="status">
      Saved catalog configuration is available.
      <button type="button" class="secondary-button" @click="step = 1">
        Resume saved catalog work
      </button>
    </p>
    <!-- A loaded draft alone does not mean the review step is active; initialization can still be waiting for inventory. -->
    <template v-if="!loading && record && source">
      <div
        v-if="unityMappingStep && (catalogFetchState === 'loading' || fetchProblem)"
        class="scan-notice"
        role="status"
      >
        <CircleAlert v-if="fetchProblem" :size="20" aria-hidden="true" />
        <RefreshCw v-else :size="20" aria-hidden="true" />
        <strong>{{
          fetchProblem ? 'Catalog discovery interrupted' : 'Catalog discovery in progress'
        }}</strong>
        <span>{{
          fetchProblem
            ? 'Retry to load catalogs from Unity Catalog.'
            : 'Fetching catalogs from Unity Catalog. This may take a few seconds.'
        }}</span>
        <button
          v-if="fetchProblem"
          ref="retryFetching"
          type="button"
          class="secondary-button"
          :disabled="busy"
          @click="discover"
        >
          Retry fetching
        </button>
      </div>
      <div
        v-else-if="
          step > 0 &&
          job &&
          !(unityMappingStep && job.job_kind === 'discovery' && job.status === 'succeeded')
        "
        class="scan-notice"
        role="status"
        aria-live="polite"
      >
        <strong
          >{{
            catalogOnly && job.job_kind === 'discovery'
              ? 'Catalog discovery'
              : job.job_kind === 'discovery'
                ? 'Container discovery'
                : 'Metadata scan'
          }}
          #{{ job.id }} · {{ job.status.replace(/_/g, ' ') }}</strong
        ><span
          >{{ job.containers_discovered || 0 }} {{ catalogOnly ? 'catalogs' : 'containers' }} ·
          {{ job.assets_created }} assets created · {{ job.domain_conflicts || 0 }} conflicts</span
        ><span v-if="job.error_message">{{ job.error_message }}</span
        ><button v-if="error && jobActive" type="button" @click="poll">Retry progress</button
        ><a :href="`#admin/technical-metadata/source-systems/${source.id}/history`"
          >View job results</a
        >
      </div>
      <SourceCatalogWorklist
        v-if="catalogOnly && mappingStarted && !published"
        v-show="step === 1 && !catalogWorkspaceHidden"
        ref="catalogWorkspace"
        :source="source"
        :record="record"
        :busy="busy"
        :discovering="discovering || (mappingOnly && catalogFetchState === 'idle')"
        @changed="catalogChanged"
        @busy="busy = $event"
        @discover="discover"
      />
      <SourceScanMapping
        v-if="step === 1 && !catalogOnly"
        v-model="draft"
        :source="source"
        :catalog-only="catalogOnly"
        :focus="mappingFocus"
        :record="record"
        :initial-page="page"
        :busy="busy"
        :job-active="!!jobActive"
        :discovering="discovering"
        :dirty="guard.dirty.value"
        :test-rule="testRule"
        @save="persist"
        @discover="discover"
        @page="page = $event"
      />
      <SourceScanReview
        v-else-if="step === 2"
        :source="source"
        :record="record"
        :preview="preview"
        :schedule="schedule"
        :published="published"
        :live-counts-supported="configuration?.scope_preview_supported"
        @refresh-preview="review"
        @mappings="
          mappingFocus = $event || '';
          step = 1;
        "
      />
      <p v-if="publishing" class="scan-context" role="status">
        Validating and publishing Mapping rules. You will return to the source overview when it
        finishes. Existing Assets update during the next metadata scan; no scan will start now.
      </p>
      <p v-else-if="step === 1 && catalogOnly" class="scan-context">
        Publish saves and activates the catalog mapping rules. You can start a metadata scan from
        the source overview afterward.
      </p>
      <footer
        v-if="step > 0"
        class="scan-actions"
        :class="{ 'scan-actions--mapping': mappingOnly }"
      >
        <button
          type="button"
          v-if="!mappingOnly"
          class="secondary-button"
          :disabled="busy || published"
          @click="
            catalogOnly
              ? (step = step === 1 ? 0 : 1)
              : requestUnsavedAction(() => {
                  step = step === 1 ? 0 : 1;
                })
          "
        >
          <ArrowLeft :size="16" /> {{ step === 1 ? 'Back to connection' : 'Back to mappings' }}
        </button>
        <div>
          <button
            v-if="!published"
            type="button"
            class="secondary-button"
            :disabled="busy"
            @click="discard"
          >
            Discard draft
          </button>
          <button
            v-if="step === 1 && !catalogOnly"
            type="button"
            class="secondary-button"
            :disabled="busy || !guard.dirty.value"
            @click="persist"
          >
            Save draft</button
          ><button
            v-if="step === 1"
            type="button"
            class="save-button"
            :disabled="
              busy ||
              publishing ||
              !!jobActive ||
              guard.dirty.value ||
              (catalogOnly &&
                (fetchProblem || catalogWorkspaceHidden || !catalogWorkspace?.canReview))
            "
            @click="review"
          >
            {{ publishing ? 'Publishing…' : catalogOnly ? 'Publish' : 'Review policy' }}
            <ArrowRight :size="16" /></button
          ><template v-else-if="!published"
            ><button
              v-if="!preview"
              type="button"
              class="save-button"
              :disabled="busy || !!jobActive"
              @click="review"
            >
              <RefreshCw :size="16" /> Refresh preview</button
            ><template v-else
              ><button
                type="button"
                class="secondary-button"
                :disabled="
                  busy || !!jobActive || !!preview?.validation?.some((issue) => issue.blocking)
                "
                @click="apply(false)"
              >
                Save policy</button
              ><button
                type="button"
                class="save-button"
                :disabled="
                  busy ||
                  !!jobActive ||
                  !!preview?.validation?.some((issue) => issue.blocking) ||
                  (catalogOnly &&
                    !record?.scope_rules.some(
                      (rule) =>
                        rule.enabled !== false &&
                        rule.kind === 'catalog' &&
                        rule.action === 'include',
                    ))
                "
                @click="apply(true)"
              >
                Apply policy & start scan
              </button></template
            ></template
          ><button v-else type="button" class="save-button" @click="emit('saved', source)">
            Done · view source
          </button>
        </div>
      </footer>
    </template>
  </section>
</template>
<style src="./scan-policy.css"></style>

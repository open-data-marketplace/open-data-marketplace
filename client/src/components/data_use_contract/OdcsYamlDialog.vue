<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { Copy, Download, FileCode2, Maximize2, Minimize2 } from '@lucide/vue';
import { readRevision, revisionHistory, type RevisionResponse } from '../../services/ducRevisions';
import { ApiError } from '../../services/auth';
import { downloadYaml, odcsComparison } from '../../services/odcsPresentation';
import { odcsSections, yamlLines } from '../../services/contractYamlDiff';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import ContractViewMode from '../contracts/ContractViewMode.vue';
import ContractYamlDocument from '../contracts/ContractYamlDocument.vue';
const props = defineProps<{
  open: boolean;
  contractId: number;
  revisionId: number;
  revisions: RevisionResponse[];
}>();
const emit = defineEmits<{ close: [] }>();
const selected = ref(props.revisionId);
const revision = ref<RevisionResponse | null>(null);
const base = ref<RevisionResponse | null>(null);
const baseId = ref(0);
const mode = ref<'yaml' | 'changes'>('yaml');
const expanded = ref(false);
const error = ref('');
const baseError = ref('');
const historyError = ref('');
const busy = ref(false);
const baseBusy = ref(false);
const historyBusy = ref(false);
const notice = ref('');
const query = ref('');
const exactComparison = ref(false);
const history = ref<RevisionResponse[]>([]);
let historyOffset = 0;
let historyTotal = Infinity;
let historyRequest: Promise<boolean> | null = null;
let session = 0;
let generation = 0;
let baseGeneration = 0;
let predecessorGeneration = 0;
const cache = new Map<number, RevisionResponse>();
// Metadata choices remain separate from exact artifacts; history never pretends to contain YAML.
const choices = computed(() =>
  [
    ...new Map(
      [...props.revisions, ...history.value, ...(revision.value ? [revision.value] : [])].map(
        (item) => [item.id, item],
      ),
    ).values(),
  ].sort((a, b) => b.revision_number - a.revision_number),
);
const yaml = computed(() => revision.value?.odcs_yaml ?? '');
const available = computed(() => !busy.value && typeof revision.value?.odcs_yaml === 'string');
const comparisonReady = computed(
  () =>
    available.value &&
    !baseBusy.value &&
    typeof base.value?.odcs_yaml === 'string' &&
    baseId.value !== selected.value,
);
const filename = computed(
  () => `DUC-${String(props.contractId).padStart(4, '0')}-R${revision.value?.revision_number}.yaml`,
);
const targetLabel = computed(() => `Revision ${revision.value?.revision_number ?? '…'}`);
const baseLabel = computed(() => `Revision ${base.value?.revision_number ?? '…'}`);
const comparison = computed(() =>
  comparisonReady.value && base.value && revision.value
    ? odcsComparison(base.value, revision.value)
    : null,
);
const derived = computed(() => comparison.value?.derived && !exactComparison.value);
const comparisonText = computed(() => (derived.value ? comparison.value!.targetText : yaml.value));
const comparisonBase = computed(() =>
  derived.value ? comparison.value!.baseText : (base.value?.odcs_yaml ?? ''),
);
function message(cause: unknown, side: string) {
  // Identify permission failures without disclosing the inaccessible document.
  return cause instanceof ApiError && cause.status === 403
    ? `You do not have permission to read the ${side} revision.`
    : `Unable to load the ${side} revision. ${cause instanceof ApiError ? cause.message : 'Please retry.'}`;
}
async function fetchRevision(id: number) {
  // Cache authorized artifacts only for this open viewer session.
  const saved = cache.get(id);
  if (saved) return saved;
  const token = session;
  const result = await readRevision(props.contractId, id);
  if (token === session) cache.set(id, result);
  return result;
}
async function load() {
  // Immediately disable stale exports and cancel the previous target's comparison.
  const token = ++generation;
  ++predecessorGeneration;
  ++baseGeneration;
  base.value = null;
  baseBusy.value = false;
  revision.value = null;
  error.value = '';
  notice.value = '';
  busy.value = true;
  try {
    const saved = await fetchRevision(selected.value);
    if (token === generation) {
      revision.value = saved;
      if (saved.odcs_yaml == null)
        error.value = 'Stored ODCS YAML is unavailable for this historical revision.';
    }
  } catch (cause) {
    if (token === generation) error.value = message(cause, 'target');
  } finally {
    if (token === generation) {
      busy.value = false;
      if (mode.value === 'changes') void choosePredecessor();
    }
  }
}
async function loadHistory(): Promise<boolean> {
  // Read authoritative descending revision pages independently of the parent's partial choices.
  if (historyRequest) return historyRequest;
  const token = session;
  historyBusy.value = true;
  historyError.value = '';
  historyRequest = (async () => {
    try {
      const page = await revisionHistory(props.contractId, historyOffset);
      if (token !== session) return false;
      history.value = [
        ...new Map([...history.value, ...page.items].map((item) => [item.id, item])).values(),
      ];
      historyOffset = page.offset + page.items.length;
      historyTotal = page.total;
      if (!page.items.length && historyOffset < historyTotal) {
        historyError.value = 'Revision history changed. Retry history.';
        return false;
      }
      return true;
    } catch {
      if (token === session) historyError.value = 'Revision history could not be loaded.';
      return false;
    } finally {
      if (token === session) {
        historyBusy.value = false;
        historyRequest = null;
      }
    }
  })();
  return historyRequest;
}
async function choosePredecessor() {
  // A persisted parent identifies the immediate predecessor even outside the loaded history window.
  const token = ++predecessorGeneration;
  base.value = null;
  baseBusy.value = false;
  baseId.value = 0;
  baseError.value = '';
  ++baseGeneration;
  if (!revision.value) return;
  if (revision.value.parent_revision_id) {
    baseId.value = revision.value.parent_revision_id;
    await loadBase();
    return;
  }
  if (revision.value.revision_number === 1) return;
  while (token === predecessorGeneration && mode.value === 'changes') {
    if (historyRequest && !(await historyRequest)) return;
    if (token !== predecessorGeneration) return;
    const index = history.value.findIndex((item) => item.id === selected.value);
    if (index >= 0 && index + 1 < history.value.length) {
      baseId.value = history.value[index + 1].id;
      await loadBase();
      return;
    }
    if (historyOffset >= historyTotal) return;
    if (!(await loadHistory())) return;
  }
}
function selectBase() {
  // An explicit revision choice cancels any unfinished automatic history lookup.
  ++predecessorGeneration;
  void loadBase();
}
async function loadBase() {
  // Base failures never hide the target or disable its exact exports.
  const token = ++baseGeneration;
  base.value = null;
  baseError.value = '';
  baseBusy.value = false;
  if (!baseId.value || baseId.value === selected.value) return;
  baseBusy.value = true;
  try {
    const saved = await fetchRevision(baseId.value);
    if (token === baseGeneration) {
      base.value = saved;
      if (saved.odcs_yaml == null)
        baseError.value = 'Stored ODCS YAML is unavailable for the base revision.';
    }
  } catch (cause) {
    if (token === baseGeneration) baseError.value = message(cause, 'base');
  } finally {
    if (token === baseGeneration) baseBusy.value = false;
  }
}
function cancelReads() {
  // Closing invalidates every async branch; MarketplaceDialog restores focus to the original opening control.
  ++session;
  ++generation;
  ++baseGeneration;
  ++predecessorGeneration;
  historyRequest = null;
}
function close() {
  /* End the modal session without changing the overview or route. */ cancelReads();
  emit('close');
}
async function copy() {
  // Copy the exact target artifact, including while comparing revisions.
  const saved = revision.value;
  if (!available.value || saved?.odcs_yaml == null) return;
  try {
    await navigator.clipboard.writeText(saved.odcs_yaml);
    if (saved === revision.value) notice.value = 'YAML copied.';
  } catch {
    if (saved === revision.value)
      notice.value = 'Unable to copy. Download YAML instead or permit clipboard access.';
  }
}
watch(
  () => [props.open, props.contractId],
  () => {
    // Reopening starts clean in YAML mode and never reuses permission-sensitive artifacts from earlier sessions.
    cancelReads();
    if (!props.open) return;
    cache.clear();
    query.value = '';
    exactComparison.value = false;
    mode.value = 'yaml';
    expanded.value = false;
    history.value = [];
    historyOffset = 0;
    historyTotal = Infinity;
    historyError.value = '';
    const unchanged = selected.value === props.revisionId;
    selected.value = props.revisionId;
    if (unchanged) void load();
    void loadHistory();
  },
  { immediate: true },
);
watch(selected, () => {
  if (props.open) void load();
});
watch(mode, (value) => {
  // Switching presentation reuses the target while preserving the underlying route and overview.
  if (value === 'changes') void choosePredecessor();
  else {
    ++predecessorGeneration;
    ++baseGeneration;
    baseBusy.value = false;
  }
});
onBeforeUnmount(cancelReads);
</script>
<template>
  <Teleport to="body">
    <MarketplaceDialog
      v-if="open"
      class="contract-viewer-dialog odcs-modal"
      :class="{ 'contract-viewer-dialog--expanded': expanded }"
      title="Open Data Contract · YAML"
      widescreen
      @close="close"
    >
      <template #heading="{ titleId }">
        <div class="contract-viewer-heading">
          <span class="contract-viewer-mark contract-viewer-mark--document"
            ><FileCode2 aria-hidden="true"
          /></span>
          <div>
            <h2 :id="titleId" aria-label="Open Data Contract · YAML">Data use contract</h2>
            <p>
              DUC-{{ String(contractId).padStart(4, '0') }} · {{ targetLabel }} · Read-only snapshot
            </p>
          </div>
        </div>
        <div class="contract-viewer-release">
          <MarketplaceStatusBadge
            v-if="revision"
            :label="revision.validation_status === 'valid' ? 'Valid' : 'Not validated'"
            :tone="revision.validation_status === 'valid' ? 'success' : 'warning'"
          /><MarketplaceStatusBadge
            v-if="revision"
            :label="`ODCS ${revision.odcs_api_version}`"
            tone="info"
          />
        </div>
      </template>
      <ContractViewMode v-model="mode" />
      <div class="contract-viewer-toolbar">
        <template v-if="mode === 'changes'"
          ><label for="duc-base-selector">Compare</label
          ><select
            id="duc-base-selector"
            v-model="baseId"
            aria-label="Base revision"
            :disabled="busy"
            @change="selectBase"
          >
            <option :value="0" disabled>Select base revision</option>
            <option v-if="base && !choices.some((item) => item.id === base?.id)" :value="base.id">
              Revision {{ base.revision_number }}
            </option>
            <option
              v-for="item in choices"
              :key="item.id"
              :value="item.id"
              :disabled="item.id === selected"
            >
              Revision {{ item.revision_number }}
            </option></select
          ><span aria-hidden="true">→</span></template
        >
        <label class="sr-only" for="duc-target-selector">{{
          mode === 'yaml' ? 'YAML revision' : 'Target revision'
        }}</label
        ><select
          id="duc-target-selector"
          v-model="selected"
          :aria-label="mode === 'yaml' ? 'YAML revision' : 'Target revision'"
        >
          <option v-for="item in choices" :key="item.id" :value="item.id">
            Revision {{ item.revision_number }}{{ item.is_current ? ' (Current)' : '' }}
          </option>
        </select>
        <button
          v-if="historyOffset < historyTotal"
          class="text-link"
          type="button"
          :disabled="historyBusy"
          @click="loadHistory"
        >
          Load older revisions
        </button>
        <div class="contract-viewer-tools">
          <button
            type="button"
            class="button button-secondary"
            :disabled="!available"
            :title="`Copy ${targetLabel} target YAML`"
            @click="copy"
          >
            <Copy aria-hidden="true" />Copy YAML</button
          ><button
            type="button"
            class="button button-secondary"
            :disabled="!available"
            :title="`Download ${targetLabel} target YAML`"
            @click="downloadYaml(yaml, filename)"
          >
            <Download aria-hidden="true" />Download .yaml</button
          ><button
            type="button"
            class="button button-secondary"
            :aria-label="expanded ? 'Restore contract viewer' : 'Expand contract viewer'"
            :aria-pressed="expanded"
            @click="expanded = !expanded"
          >
            <Minimize2 v-if="expanded" aria-hidden="true" /><Maximize2 v-else aria-hidden="true" />
          </button>
        </div>
      </div>
      <p v-if="historyError" role="alert" class="contract-viewer-message">
        {{ historyError }}
        <button
          type="button"
          class="text-link"
          @click="
            async () => {
              if ((await loadHistory()) && mode === 'changes') await choosePredecessor();
            }
          "
        >
          Retry history
        </button>
      </p>
      <p v-if="busy" role="status" class="contract-viewer-message">Loading immutable revision…</p>
      <p v-if="error" role="alert" class="contract-viewer-message">
        {{ error }} <button type="button" class="text-link" @click="load">Retry document</button>
      </p>
      <p
        v-if="mode === 'changes' && comparison?.derived"
        role="status"
        class="contract-viewer-message"
      >
        <template v-if="derived">
          Derived comparison: missing effective access comes from recorded policies. Formatting and
          line numbers are comparison-only. Stored YAML, Copy YAML and downloads are unchanged.
        </template>
        <template v-else
          >Comparing exact stored YAML, including legacy effective-access additions.</template
        >
        <button type="button" class="text-link" @click="exactComparison = !exactComparison">
          {{ derived ? 'Compare exact stored YAML' : 'Use derived comparison' }}
        </button>
      </p>
      <p
        v-if="mode === 'changes' && comparison?.unavailable"
        role="status"
        class="contract-viewer-message"
      >
        Derived comparison is unavailable because recorded column policies are missing. Showing
        exact stored YAML.
      </p>
      <ContractYamlDocument
        v-model:query="query"
        standard="ODCS"
        v-if="available"
        :mode="mode"
        :text="mode === 'changes' ? comparisonText : yaml"
        :base-text="comparisonBase"
        :filename="filename"
        :sections="odcsSections(mode === 'changes' ? comparisonText : yaml)"
        :base-sections="odcsSections(comparisonBase)"
        :target-label="targetLabel"
        :base-label="baseLabel"
        :comparison-ready="comparisonReady"
        searchable
      >
        <template #comparison-state
          ><p v-if="baseBusy || historyBusy" role="status">Loading comparison revisions…</p>
          <p v-else-if="baseError" role="alert">
            {{ baseError }}
            <button type="button" class="text-link" @click="loadBase">Retry base revision</button>
          </p>
          <p v-else-if="historyError">Revision history is unavailable. Retry history above.</p>
          <p v-else-if="baseId === selected">Choose different base and target revisions.</p>
          <p v-else>No earlier persisted revision is available for comparison.</p></template
        >
      </ContractYamlDocument>
      <template #footer
        ><div class="contract-viewer-footer">
          <span role="status" aria-live="polite">{{
            notice ||
            `Full document · ${revision ? yamlLines(yaml).length : 0} lines · ${revision?.validation_status === 'valid' ? 'Validated' : 'Not validated'}`
          }}</span
          ><button type="button" class="button button-secondary" @click="close">Close</button>
        </div></template
      >
    </MarketplaceDialog>
  </Teleport>
</template>
<style scoped src="../contracts/contractViewer.css"></style>

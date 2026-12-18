<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import {
  Code2,
  Copy,
  Download,
  Maximize2,
  Minimize2,
  Lock,
  CheckCircle2,
  CircleHelp,
  CircleX,
} from '@lucide/vue';
import ContractViewMode from '../contracts/ContractViewMode.vue';
import ContractYamlDocument from '../contracts/ContractYamlDocument.vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import PublicationMethodBadge from './PublicationMethodBadge.vue';
import PublicationActor from './PublicationActor.vue';
import {
  publicationChannel,
  publicationCheckDescription,
  releaseDate,
} from './publicationPresentation';
import {
  getPublicationYaml,
  getReleaseSummaries,
  type ProductPublicationDetail,
  type ReleaseYamlResponse,
} from '../../services/dataProductPublications';
import type { PublicationReleaseSummary } from '../../services/generated/publication_release_summary';
import type { DataProduct } from '../../services/dataProducts';
import { ApiError } from '../../services/auth';
import { downloadYaml } from '../../services/odcsPresentation';

const props = defineProps<{
  product: DataProduct;
  details: ProductPublicationDetail;
  initialVersion?: string;
}>();
defineEmits<{ close: [] }>();
const selectedVersion = ref(props.initialVersion ?? props.details.current_release?.version ?? '');
const declaration = ref<ReleaseYamlResponse | null>(null);
const releases = ref<PublicationReleaseSummary[]>([]);
const total = ref(0);
const loading = ref(false);
const historyLoading = ref(false);
const error = ref('');
const historyError = ref('');
const notice = ref('');
const expanded = ref(false);
const checksOpen = ref(!matchMedia('(max-width: 720px)').matches);
// Target and base are independent immutable releases; comparison cannot change export contents.
const viewMode = ref<'yaml' | 'changes'>('yaml');
const baseVersion = ref('');
const baseDeclaration = ref<ReleaseYamlResponse | null>(null);
const baseLoading = ref(false);
const baseError = ref('');
let baseGeneration = 0;
let predecessorGeneration = 0;
let historyOffset = 0;
let historyRequest: Promise<boolean> | null = null;
let generation = 0;
let historyGeneration = 0;
const comparisonReady = computed(
  () =>
    available.value &&
    !baseLoading.value &&
    typeof baseDeclaration.value?.yaml_text === 'string' &&
    baseVersion.value !== selectedVersion.value,
);
const available = computed(
  () => !loading.value && typeof declaration.value?.yaml_text === 'string',
);

async function load() {
  // Clear target evidence before fetching so release metadata always matches its YAML.
  const current = ++generation;
  ++predecessorGeneration;
  ++baseGeneration;
  baseDeclaration.value = null;
  baseLoading.value = false;
  declaration.value = null;
  error.value = '';
  notice.value = '';
  if (!selectedVersion.value) return;
  loading.value = true;
  try {
    const result = await getPublicationYaml(props.product.id, selectedVersion.value);
    if (current === generation) declaration.value = result;
  } catch (caught) {
    if (current === generation)
      error.value =
        caught instanceof ApiError && caught.status === 403
          ? 'You do not have permission to read this release.'
          : 'The immutable declaration could not be loaded. Please retry.';
  } finally {
    if (current === generation) {
      loading.value = false;
      if (viewMode.value === 'changes') void choosePredecessor();
    }
  }
}

async function loadHistory(): Promise<boolean> {
  // Serialize history pages and track the server offset independently of deduplicated choices.
  if (historyRequest) return historyRequest;
  const current = historyGeneration;
  historyLoading.value = true;
  historyError.value = '';
  historyRequest = (async () => {
    try {
      const page = await getReleaseSummaries(props.product.id, historyOffset);
      if (current !== historyGeneration) return false;
      releases.value = [
        ...new Map([...releases.value, ...page.items].map((item) => [item.version, item])).values(),
      ];
      historyOffset = page.offset + page.items.length;
      total.value = page.total;
      if (!page.items.length && historyOffset < total.value) {
        historyError.value = 'Release history changed. Retry releases.';
        return false;
      }
      return true;
    } catch {
      if (current === historyGeneration)
        historyError.value = 'Published release choices could not be loaded.';
      return false;
    } finally {
      if (current === historyGeneration) historyLoading.value = false;
      historyRequest = null;
    }
  })();
  return historyRequest;
}
async function choosePredecessor() {
  // The API orders published semantic versions numerically, newest first. Read only as far as the predecessor.
  const token = ++predecessorGeneration;
  const target = selectedVersion.value;
  baseVersion.value = '';
  baseDeclaration.value = null;
  baseLoading.value = false;
  baseError.value = '';
  ++baseGeneration;
  do {
    if (historyRequest && !(await historyRequest)) return;
    if (token !== predecessorGeneration || viewMode.value !== 'changes') return;
    const index = releases.value.findIndex((item) => item.version === target);
    if (index >= 0 && index + 1 < releases.value.length) {
      baseVersion.value = releases.value[index + 1].version;
      await loadBase();
      return;
    }
    if (historyOffset >= total.value) {
      if (index < 0) baseError.value = 'The selected release is no longer in published history.';
      return;
    }
  } while (await loadHistory());
}
function selectBase() {
  // An explicit choice wins over an automatic predecessor lookup still waiting on history.
  ++predecessorGeneration;
  void loadBase();
}
async function loadBase() {
  // Separate generations prevent a late base request from replacing a newer comparison.
  const token = ++baseGeneration;
  baseDeclaration.value = null;
  baseError.value = '';
  baseLoading.value = false;
  if (!baseVersion.value || baseVersion.value === selectedVersion.value) return;
  baseLoading.value = true;
  try {
    const result = await getPublicationYaml(props.product.id, baseVersion.value);
    if (token === baseGeneration) baseDeclaration.value = result;
  } catch (caught) {
    if (token === baseGeneration)
      baseError.value =
        caught instanceof ApiError && caught.status === 403
          ? 'You do not have permission to read the base release.'
          : 'The base release declaration could not be loaded. Please retry.';
  } finally {
    if (token === baseGeneration) baseLoading.value = false;
  }
}
watch(viewMode, (mode) => {
  // Changing presentation reuses the target response already displayed in YAML mode.
  if (mode === 'changes') void choosePredecessor();
  else {
    ++predecessorGeneration;
    ++baseGeneration;
    baseLoading.value = false;
  }
});

async function copy() {
  const selected = declaration.value;
  if (!available.value || !selected || typeof selected.yaml_text !== 'string') return;
  try {
    await navigator.clipboard.writeText(selected.yaml_text);
    if (declaration.value === selected) notice.value = `Copied v${selected.release.version} YAML.`;
  } catch {
    if (declaration.value === selected)
      notice.value = 'Clipboard access failed. You can download the exact YAML instead.';
  }
}

onMounted(() => {
  void load();
  void loadHistory();
});
onBeforeUnmount(() => {
  ++generation;
  ++historyGeneration;
  ++baseGeneration;
  ++predecessorGeneration;
});
</script>

<template>
  <Teleport to="body">
    <MarketplaceDialog
      class="contract-viewer-dialog"
      :class="{ 'contract-viewer-dialog--expanded': expanded }"
      title="Data product contract"
      :description="`${product.name} · ODPS publication declaration`"
      widescreen
      @close="$emit('close')"
    >
      <template #heading="{ titleId }">
        <div class="contract-viewer-heading">
          <span class="contract-viewer-mark"><Code2 aria-hidden="true" /></span>
          <div>
            <h2 :id="titleId">Data product contract</h2>
            <p :id="`${titleId}-description`">{{ product.name }} · ODPS publication declaration</p>
          </div>
        </div>
      </template>
      <ContractViewMode v-model="viewMode" />
      <div class="contract-viewer-toolbar">
        <template v-if="viewMode === 'changes'">
          <label for="publication-base-selector">Compare</label>
          <select
            id="publication-base-selector"
            v-model="baseVersion"
            aria-label="Base release"
            :disabled="loading"
            @change="selectBase"
          >
            <option value="" disabled>Select base release</option>
            <option
              v-for="release in releases"
              :key="release.id"
              :value="release.version"
              :disabled="release.version === selectedVersion"
            >
              v{{ release.version }}
            </option>
          </select>
          <span aria-hidden="true">→</span>
        </template>
        <label class="sr-only" for="publication-release-selector">Published release</label>
        <select
          id="publication-release-selector"
          v-model="selectedVersion"
          :aria-label="viewMode === 'changes' ? 'Target release' : 'Published release'"
          @change="load"
        >
          <option
            v-if="!releases.some((release) => release.version === selectedVersion)"
            :value="selectedVersion"
          >
            v{{ selectedVersion
            }}{{
              selectedVersion === details.current_release?.version ? ' — Current' : ' — Historical'
            }}
          </option>
          <option v-for="release in releases" :key="release.id" :value="release.version">
            v{{ release.version
            }}{{
              release.version === details.current_release?.version ? ' — Current' : ' — Historical'
            }}
          </option>
        </select>
        <button
          v-if="releases.length < total"
          type="button"
          class="button button-secondary"
          :disabled="historyLoading"
          @click="loadHistory"
        >
          Load older releases
        </button>
        <PublicationMethodBadge
          :method="details.publication_method"
          :known="details.creation_method_known"
        />
        <span class="contract-viewer-readonly"><Lock aria-hidden="true" />Read-only</span>
        <div class="contract-viewer-tools">
          <button
            type="button"
            class="button button-secondary"
            :disabled="!available"
            :title="`Copy v${selectedVersion} target YAML`"
            @click="copy"
          >
            <Copy aria-hidden="true" />Copy YAML
          </button>
          <button
            type="button"
            class="button button-secondary"
            :disabled="!available"
            :title="`Download v${selectedVersion} target YAML`"
            @click="
              declaration?.yaml_text != null &&
              downloadYaml(declaration.yaml_text, declaration.filename)
            "
          >
            <Download aria-hidden="true" />Download .yaml
          </button>
          <button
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
      <p v-if="historyError" class="contract-viewer-message" role="alert">
        {{ historyError }}
        <button
          type="button"
          class="text-link"
          @click="
            async () => {
              if ((await loadHistory()) && viewMode === 'changes') await choosePredecessor();
            }
          "
        >
          Retry releases
        </button>
      </p>
      <div v-if="declaration" class="contract-viewer-release">
        <span>Published {{ releaseDate(declaration.release.published_at) }}</span>
        <PublicationActor
          :display-name="declaration.release.publisher?.name"
          :user-id="
            declaration.release.publisher?.kind === 'user' ? declaration.release.publisher.id : null
          "
        />
        <span>{{ publicationChannel(declaration.release.channel) }}</span>
        <span v-if="declaration.release.provenance?.pipeline">{{
          declaration.release.provenance.pipeline
        }}</span>
        <span>{{ declaration.source_label }}</span>
      </div>
      <p v-if="loading" class="contract-viewer-message" role="status">Loading immutable release…</p>
      <p v-if="error" class="contract-viewer-message" role="alert">
        {{ error }} <button type="button" class="text-link" @click="load">Retry declaration</button>
      </p>
      <p v-if="declaration?.yaml_text === null" class="contract-viewer-message">
        {{ declaration.unavailable_reason || 'No declaration was retained for this release.' }}
      </p>
      <ContractYamlDocument
        standard="ODPS"
        v-if="declaration && declaration.yaml_text !== null"
        :mode="viewMode"
        :text="declaration.yaml_text"
        :base-text="baseDeclaration?.yaml_text ?? undefined"
        :filename="declaration.filename"
        :sections="declaration.sections"
        :base-sections="baseDeclaration?.sections"
        :target-label="`v${selectedVersion}`"
        :base-label="`v${baseVersion}`"
        :comparison-ready="comparisonReady"
      >
        <template #comparison-state>
          <p v-if="historyLoading || baseLoading" role="status">Loading comparison releases…</p>
          <p v-else-if="historyError">Release history is unavailable. Retry releases above.</p>
          <p v-else-if="baseError" role="alert">
            {{ baseError }}
            <button class="text-link" type="button" @click="loadBase">Retry base release</button>
          </p>
          <p v-else-if="baseVersion === selectedVersion">
            Choose different base and target releases.
          </p>
          <p v-else-if="baseDeclaration?.yaml_text === null">
            {{
              baseDeclaration.unavailable_reason ||
              'No declaration was retained for the base release.'
            }}
          </p>
          <p v-else>No earlier published release is available for comparison.</p>
        </template>
        <template #checks>
          <details
            class="contract-viewer-checks"
            :open="checksOpen"
            @toggle="checksOpen = ($event.target as HTMLDetailsElement).open"
          >
            <summary>{{ declaration.checks_label }}</summary>
            <ul>
              <li
                v-for="check in declaration.checks"
                :key="check.key"
                :data-check-status="check.status"
              >
                <CheckCircle2 v-if="check.status === 'passed'" aria-hidden="true" />
                <CircleX v-else-if="check.status === 'failed'" aria-hidden="true" />
                <CircleHelp v-else aria-hidden="true" />
                <div>
                  <span>{{ check.label }}</span
                  ><small>{{ publicationCheckDescription(check) }}</small>
                </div>
              </li>
            </ul>
            <p class="contract-viewer-drift">
              Live catalog drift: not checked here. Publication-time evidence does not establish
              physical runtime compatibility.
            </p>
          </details>
        </template>
      </ContractYamlDocument>
      <template #footer>
        <div class="contract-viewer-footer">
          <span role="status" aria-live="polite">{{
            notice || 'Immutable release snapshot · Publishing does not grant data access'
          }}</span>
          <button type="button" class="button button-secondary" @click="$emit('close')">
            Close
          </button>
        </div>
      </template>
    </MarketplaceDialog>
  </Teleport>
</template>

<style scoped src="../contracts/contractViewer.css"></style>

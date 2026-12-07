<script setup lang="ts">
import EntityIcon from '../shared/EntityIcon.vue';
import { computed, onMounted, ref } from 'vue';
import { ApiError } from '../../services/auth';
import {
  downloadLineageTemplate,
  importLineage,
  lineageLimits,
  selectableLineageAssets,
  validateLineage,
  type LineageValidation,
} from '../../services/customLineage';
import type { AssetRead } from '../../services/generated/asset_read';
import type { LineageLimits } from '../../services/generated/lineage_limits';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import MarketplacePrimaryAction from '../shared/MarketplacePrimaryAction.vue';
import CustomLineagePreview from './CustomLineagePreview.vue';

const emit = defineEmits<{ imported: []; cancel: [] }>();
const step = ref(1);
const file = ref<File | null>(null);
const content = ref('');
const report = ref<LineageValidation | null>(null);
const mappings = ref<Record<string, number>>({});
const createAssets = ref<string[]>([]);
const limits = ref<LineageLimits | null>(null);
const error = ref('');
const busy = ref(false);
const stale = ref(false);
const search = ref('');
const candidates = ref<AssetRead[]>([]);
const ready = computed(() => !!report.value?.valid && !busy.value && !stale.value);
const payload = computed(() => ({
  content: content.value,
  mappings: mappings.value,
  create_assets: createAssets.value,
  filename: file.value?.name,
  origin: 'json_import' as const,
}));
// Tokenize for presentation only; all authoritative parsing and validation happens on the server.
const lines = computed(() =>
  content.value.split('\n').map((line) =>
    line
      .split(/("(?:[^"\\]|\\.)*"\s*:|"(?:[^"\\]|\\.)*"|\b(?:true|false|null|\d+)\b)/g)
      .map((text) => ({
        text,
        kind: text.endsWith(':') ? 'key' : text.startsWith('"') ? 'string' : 'plain',
      })),
  ),
);
const resolutionPanel = ref<HTMLDetailsElement | null>(null);
function resolveMappings() {
  // Keep detailed mapping controls available without crowding the validation overview.
  if (resolutionPanel.value) {
    resolutionPanel.value.open = true;
    resolutionPanel.value.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' });
    resolutionPanel.value.querySelector<HTMLInputElement>('input')?.focus();
  }
}

async function chooseFile(selected?: File) {
  // Replacing an upload invalidates every prior mapping and import decision.
  file.value = null;
  content.value = '';
  report.value = null;
  mappings.value = {};
  createAssets.value = [];
  error.value = '';
  step.value = 1;
  if (!selected) return;
  if (!limits.value) {
    error.value = 'Upload limits could not be loaded. Reload this page.';
    return;
  }
  if (!selected.name.toLowerCase().endsWith('.json')) {
    error.value = 'Choose a .json file.';
    return;
  }
  if (selected.size > limits.value.max_bytes) {
    error.value = 'This file exceeds the upload limit.';
    return;
  }
  file.value = selected;
  content.value = await selected.text();
}
function selectFile(event: Event) {
  // Native file selection also supports keyboard-only use.
  void chooseFile((event.target as HTMLInputElement).files?.[0]);
}
function dropFile(event: DragEvent) {
  // Dropping a file follows exactly the same checks as Browse files.
  void chooseFile(event.dataTransfer?.files[0]);
}
async function validate() {
  // A changed resolution must be validated again before the review action is enabled.
  busy.value = true;
  error.value = '';
  try {
    report.value = await validateLineage(payload.value);
    stale.value = false;
    step.value = 2;
  } catch (caught) {
    error.value =
      caught instanceof ApiError ? caught.message : 'Validation could not be completed. Try again.';
  } finally {
    busy.value = false;
  }
}
function changeMapping(uri: string, event: Event) {
  // Explicit choices never become silent approximate name matches.
  const id = Number((event.target as HTMLSelectElement).value);
  if (id) mappings.value[uri] = id;
  else delete mappings.value[uri];
  createAssets.value = createAssets.value.filter((value) => value !== uri);
  stale.value = true;
}
function chooseCreation(uri: string, event: Event) {
  // Explicit consent applies to this qualified path only and requires fresh server validation.
  createAssets.value = createAssets.value.filter((value) => value !== uri);
  if ((event.target as HTMLInputElement).checked) {
    createAssets.value.push(uri);
    delete mappings.value[uri];
  }
  stale.value = true;
}
async function findCandidates() {
  // The server filters choices by each source system's actual write scope.
  try {
    candidates.value = (await selectableLineageAssets(search.value)).items;
  } catch {
    error.value = 'Available assets could not be loaded.';
  }
}
async function publish() {
  // The server independently revalidates this request and commits all relationships together.
  if (!ready.value) return;
  busy.value = true;
  error.value = '';
  try {
    await importLineage(payload.value);
    emit('imported');
  } catch (caught) {
    error.value =
      caught instanceof ApiError ? caught.message : 'Import failed. Validate and try again.';
    step.value = 2;
    report.value = null;
  } finally {
    busy.value = false;
  }
}
onMounted(async () => {
  // Load server constraints before accepting an upload, rather than guessing limits.
  try {
    limits.value = await lineageLimits();
    await findCandidates();
  } catch {
    error.value = 'Upload limits could not be loaded. Reload this page.';
  }
});
</script>

<template>
  <section aria-label="Upload lineage">
    <ol class="custom-lineage-steps" aria-label="Import progress">
      <li
        v-for="(title, index) in ['Upload JSON', 'Validate & Match', 'Review & Import']"
        :key="title"
        :aria-current="step === index + 1 ? 'step' : undefined"
        :class="{ 'is-complete': step > index + 1 }"
      >
        <span
          ><MarketplaceIcon v-if="step > index + 1" name="check" /><template v-else>{{
            index + 1
          }}</template></span
        >{{ title }}
      </li>
    </ol>
    <p v-if="error" class="custom-lineage-warning" role="alert">{{ error }}</p>
    <div v-if="step < 3" class="custom-lineage-upload-layout">
      <section class="custom-lineage-card">
        <h2>Lineage JSON</h2>
        <div
          class="custom-lineage-drop"
          :class="{ 'has-file': file }"
          @dragover.prevent
          @drop.prevent="dropFile"
        >
          <template v-if="file">
            <MarketplaceIcon name="document" />
            <div class="custom-lineage-upload-identity">
              <strong>{{ file.name }}</strong
              ><small>{{ (file.size / 1024).toFixed(1) }} KB · Uploaded</small>
            </div>
            <MarketplaceIcon name="check" />
          </template>
          <strong v-else>Drop your lineage JSON here</strong>
          <label class="custom-lineage-file"
            >{{ file ? 'Replace file' : 'Browse files'
            }}<input
              aria-label="Browse files"
              type="file"
              accept=".json,application/json"
              :disabled="busy || !limits"
              @change="selectFile"
          /></label>
          <button v-if="file" type="button" :disabled="busy" @click="chooseFile()">
            Remove file
          </button>
          <small v-if="limits && !file"
            >.json · Up to {{ (limits.max_bytes / 1_000_000).toFixed(1) }} MB ·
            {{ limits.max_assets }} assets · {{ limits.max_relations }} relationships ·
            {{ limits.max_column_mappings }} mappings per file</small
          >
        </div>
        <pre
          v-if="content"
          class="custom-lineage-json"
          aria-label="JSON preview"
        ><code><span v-for="(line, index) in lines" :key="index" class="custom-lineage-code-line"><span class="custom-lineage-line-number" aria-hidden="true">{{ index + 1 }}</span><span><span v-for="(token, part) in line" :key="part" :class="`custom-lineage-json-${token.kind}`">{{ token.text }}</span></span></span></code></pre>
        <div v-else class="custom-lineage-upload-empty">
          <MarketplaceIcon name="document" />
          <p>Your JSON preview will appear here.</p>
          <small>Upload a file, then validate its asset paths before importing.</small>
        </div>
        <div class="custom-lineage-upload-help">
          <small><MarketplaceIcon name="help" /> Use canonical paths. No credentials in URIs.</small
          ><button type="button" @click="downloadLineageTemplate">Download JSON template</button>
        </div>
      </section>
      <section class="custom-lineage-card" aria-live="polite">
        <div class="custom-lineage-validation-heading">
          <h2>Validation results</h2>
          <span
            v-if="report"
            class="custom-lineage-validation-state"
            :class="{ 'has-errors': !ready }"
            ><MarketplaceIcon :name="ready ? 'check' : 'help'" />{{
              stale
                ? 'Validate mappings again'
                : report.valid
                  ? 'Ready to review'
                  : 'Needs attention'
            }}</span
          >
        </div>
        <p v-if="!report">
          Validate your file to resolve technical paths and preview the import. Choosing a new
          mapping requires validation again.
        </p>
        <template v-else>
          <p v-if="stale" role="status">Mappings changed. Validate again before reviewing.</p>
          <dl class="custom-lineage-metrics">
            <div
              v-for="metric in [
                { key: 'assets', label: 'Assets', icon: 'database' },
                { key: 'relations', label: 'Relations', icon: 'network' },
                { key: 'matched', label: 'Matched', icon: 'check' },
                { key: 'created', label: 'New relations', icon: 'document' },
              ] as const"
              :key="metric.key"
            >
              <MarketplaceIcon :name="metric.icon" />
              <dt>{{ metric.label }}</dt>
              <dd>{{ report.summary?.[metric.key] ?? 0 }}</dd>
            </div>
          </dl>
          <p class="custom-lineage-validation-counts">
            {{ report.summary?.unresolved ?? 0 }} unresolved ·
            {{ report.summary?.duplicates ?? 0 }} duplicates ·
            {{ report.summary?.errors ?? 0 }} errors · {{ report.summary?.warnings ?? 0 }} warnings
          </p>
          <div class="custom-lineage-table-wrap">
            <table>
              <caption>
                Asset resolution
              </caption>
              <thead>
                <tr>
                  <th>Asset path</th>
                  <th>Marketplace match</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(row, index) in report.resolutions" :key="index">
                  <td>
                    <span>{{ row.uri }}</span
                    ><small>{{ row.type }}</small>
                  </td>
                  <td>
                    <span class="custom-lineage-match"
                      ><EntityIcon entity-type="data_asset" size="lg" />{{ row.name || '—' }}</span
                    >
                  </td>
                  <td>
                    <span
                      class="custom-lineage-resolution-status"
                      :class="{ 'is-unresolved': row.status !== 'Matched' }"
                      >{{ row.status }}</span
                    >
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <h3>Lineage preview</h3>
          <CustomLineagePreview
            compact
            v-if="report.document"
            :document="report.document"
            :resolutions="report.resolutions"
          />
          <div v-if="!report.valid" class="custom-lineage-mapping-notice">
            <MarketplaceIcon name="help" /><span
              >{{ report.summary?.unresolved ?? 0 }} unresolved assets. Map existing metadata or
              choose creation under an authorized source system.</span
            ><button type="button" @click="resolveMappings">Resolve mappings →</button>
          </div>
          <details v-if="report.issues?.length" class="custom-lineage-issue-details">
            <summary>Validation messages</summary>
            <ul v-if="report.issues?.length" class="custom-lineage-issues">
              <li
                v-for="(issue, index) in report.issues"
                :key="index"
                :class="issue.severity === 'error' ? 'custom-lineage-warning' : ''"
              >
                <strong>{{ issue.severity }} · {{ issue.code }}</strong> {{ issue.path }}:
                {{ issue.message }}
              </li>
            </ul>
          </details>
        </template>
        <details v-if="report" ref="resolutionPanel" class="custom-lineage-resolution-panel">
          <summary>Resolve asset mappings</summary>
          <form class="custom-lineage-search" @submit.prevent="findCandidates">
            <label
              >Find an existing asset<input
                v-model="search"
                type="search"
                placeholder="Search technical metadata" /></label
            ><button type="submit">Search</button>
          </form>
          <div
            v-for="row in report.resolutions"
            :key="row.uri"
            class="custom-lineage-resolution-choice"
          >
            <label
              >{{ row.uri
              }}<select
                :aria-label="`Resolve ${row.uri}`"
                :value="mappings[row.uri] || ''"
                @change="changeMapping(row.uri, $event)"
              >
                <option value="">
                  {{ row.status === 'Matched' ? `Matched: ${row.name}` : 'Select asset' }}
                </option>
                <option v-for="asset in candidates" :key="asset.id" :value="asset.id">
                  {{ asset.external_qualified_name || asset.name }} (#{{ asset.id }})
                </option>
              </select></label
            >
            <label v-if="row.can_create" class="custom-lineage-create-choice"
              ><input
                type="checkbox"
                :aria-label="`Create during import ${row.uri}`"
                :checked="createAssets.includes(row.uri)"
                :disabled="busy"
                @change="chooseCreation(row.uri, $event)"
              />
              Create during import in {{ row.source_system_name }}</label
            >
            <small v-if="row.can_create"
              >The qualified name identifies the registered source system and table. No source
              system will be created.</small
            >
          </div>
        </details>
      </section>
    </div>
    <section v-else-if="report?.document" class="custom-lineage-card">
      <h2>Review & Import</h2>
      <h3>{{ report.document.metadata.name }}</h3>
      <p>{{ report.document.metadata.description }}</p>
      <p>
        {{ report.summary?.relations }} relationships · {{ report.summary?.created }} new ·
        {{ report.summary?.reused }} existing relationships reused ·
        {{ report.summary?.warnings }} warnings · {{ report.summary?.assets_created ?? 0 }} assets
        to create
      </p>
      <p>Existing metadata will be preserved. All changes are imported together.</p>
      <ul>
        <li v-for="row in report.resolutions" :key="row.uri">
          {{ row.uri }} → {{ row.name }}
          {{
            row.status === 'Create on import'
              ? `(Create in ${row.source_system_name})`
              : `(#${row.asset_id})`
          }}
        </li>
      </ul>
      <CustomLineagePreview :document="report.document" :resolutions="report.resolutions" />
      <ul>
        <li v-for="issue in report.issues" :key="issue.path + issue.code">{{ issue.message }}</li>
      </ul>
    </section>
    <footer class="custom-lineage-footer">
      <small class="custom-lineage-footer-note"
        >Existing assets are reused; explicitly selected missing assets are created during
        import.</small
      >
      <button type="button" :disabled="busy" @click="emit('cancel')">Cancel</button>
      <button v-if="step > 1" type="button" :disabled="busy" @click="step--">Back</button>
      <span v-if="busy" role="status">{{ step === 3 ? 'Importing lineage…' : 'Validating…' }}</span>
      <MarketplacePrimaryAction
        v-if="step < 3"
        label="Validate file"
        :disabled="!file || busy"
        @click="validate"
      />
      <MarketplacePrimaryAction
        v-if="step === 2"
        label="Continue to review"
        :disabled="!ready"
        @click="step = 3"
      />
      <MarketplacePrimaryAction
        v-if="step === 3"
        label="Import lineage"
        :disabled="!ready"
        @click="publish"
      />
    </footer>
  </section>
</template>

<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import ContributionNotice from '../shared/ContributionNotice.vue';
import { ArrowLeft, ArrowRight, Check, FileText, Info, ShieldCheck, Upload, X } from '@lucide/vue';
import { computed, nextTick, onBeforeUnmount, ref } from 'vue';
import MarketplacePage from '../shared/MarketplacePage.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import {
  getLogicalImportOptions,
  previewLogicalImport,
  commitLogicalImport,
} from '../../services/logicalModelImport';
import type { LogicalImportOptions } from '../../services/generated/logical_import_options';
import type { LogicalImportRequest } from '../../services/generated/logical_import_request';
import type { LogicalImportPreview } from '../../services/generated/logical_import_preview';
import type { LogicalImportResult } from '../../services/generated/logical_import_result';
import '../shared/editor-form.css';

// Configuration owns the file and metadata until a frozen server-reviewed plan is confirmed.
const options = ref<LogicalImportOptions | null>(null);
const loading = ref(true);
const busy = ref(false);
const error = ref('');
const action = ref<'create' | 'update'>('create');
const selectedModel = ref('');
const name = ref('');
const description = ref('');
const domain = ref('');
const applicationDomain = ref('');
const mode = ref<'merge' | 'synchronize' | 'replace'>('merge');
const file = ref<File | null>(null);
const fileInput = ref<HTMLInputElement | null>(null);
const dragging = ref(false);
const preview = ref<LogicalImportPreview | null>(null);
const reviewed = ref<LogicalImportRequest | null>(null);
const confirmRemovals = ref(false);
const result = ref<LogicalImportResult | null>(null);
const reviewHeading = ref<HTMLElement | null>(null);
const alive = new AbortController();
let fileRevision = 0;

const updateModes = [
  {
    value: 'merge',
    label: 'Merge',
    description: 'Add new objects and update matches. Keep objects missing from the file.',
  },
  {
    value: 'synchronize',
    label: 'Synchronize',
    description: 'Add and update objects. Remove objects missing from the file.',
  },
  {
    value: 'replace',
    label: 'Replace',
    description: 'Remove all model contents and import a fresh set.',
  },
] as const;
// Field authority comes from the selected model as well as the person's eligible domains.
const targetModel = computed(() =>
  options.value?.models.find((item) => String(item.id) === selectedModel.value),
);
const canSetDataDomain = computed(() =>
  action.value === 'update'
    ? !!targetModel.value?.can_set_data_domain
    : !!options.value?.domains.length,
);
const canSetApplicationDomain = computed(() =>
  action.value === 'update'
    ? !!targetModel.value?.can_set_application_domain
    : !!options.value?.application_domains.length,
);
const step = computed(() => (result.value ? 3 : preview.value ? 2 : 1));
const ready = computed(
  () =>
    !!name.value.trim() &&
    (!!domain.value || !!applicationDomain.value) &&
    !!file.value &&
    (action.value === 'create' || !!selectedModel.value),
);
const canCommit = computed(
  () =>
    !!preview.value?.preview_token &&
    !preview.value.errors.length &&
    (!preview.value.removed || confirmRemovals.value),
);
const size = computed(() =>
  file.value ? `${Math.max(1, Math.ceil(file.value.size / 1024))} KB` : '',
);

async function loadOptions() {
  // Failed or denied target reads never expose an editable import form.
  loading.value = true;
  error.value = '';
  try {
    options.value = await getLogicalImportOptions(alive.signal);
    prefillDomains();
  } catch (cause) {
    if (!alive.signal.aborted)
      error.value = cause instanceof Error ? cause.message : 'Import options could not be loaded.';
  } finally {
    loading.value = false;
  }
}
function prefillDomains() {
  // A single eligible assignment is prefilled; people with multiple responsibilities choose explicitly.
  domain.value = options.value?.domains.length === 1 ? String(options.value.domains[0].id) : '';
  applicationDomain.value =
    options.value?.application_domains.length === 1
      ? String(options.value.application_domains[0].id)
      : '';
}
function chooseModel() {
  // An explicit selection loads saved metadata instead of matching models by their display names.
  const model = options.value?.models.find((item) => String(item.id) === selectedModel.value);
  name.value = model?.name ?? '';
  description.value = model?.description ?? '';
  domain.value = model?.data_domain_id ? String(model.data_domain_id) : '';
  applicationDomain.value = model?.application_domain_id ? String(model.application_domain_id) : '';
}
function chooseAction() {
  // Starting a new model must not silently carry over the target of an earlier update.
  selectedModel.value = '';
  name.value = '';
  description.value = '';
  domain.value = '';
  applicationDomain.value = '';
  if (action.value === 'create') prefillDomains();
}
function selectFile(selected: File | undefined) {
  // File type and size errors appear before a review request; the API validates them again.
  if (busy.value) return;
  fileRevision++;
  error.value = '';
  file.value = null;
  if (!selected) return;
  if (!selected.name.toLowerCase().endsWith('.dbml')) error.value = 'Select a .dbml file.';
  else if (!selected.size || selected.size > 1_000_000)
    error.value = 'Select a non-empty DBML file up to 1 MB.';
  else file.value = selected;
  if (fileInput.value) fileInput.value.value = '';
}
function drop(event: DragEvent) {
  // Drag and keyboard file selection lead to the same validated file state.
  dragging.value = false;
  selectFile(event.dataTransfer?.files[0]);
}
async function review() {
  if (!(await contributions.check())) return;
  // Freeze the request before awaiting file reads so later edits cannot change the reviewed payload.
  if (!ready.value || !file.value || busy.value) return;
  const revision = fileRevision;
  const selected = file.value;
  const payload: LogicalImportRequest = {
    name: name.value.trim(),
    description: description.value,
    data_domain_id: domain.value ? Number(domain.value) : null,
    application_domain_id: applicationDomain.value ? Number(applicationDomain.value) : null,
    model_id: action.value === 'update' ? Number(selectedModel.value) : null,
    mode: action.value === 'create' ? 'create' : mode.value,
    filename: selected.name,
    content: '',
  };
  busy.value = true;
  error.value = '';
  try {
    const bytes = await selected.arrayBuffer();
    payload.content = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
    const response = await previewLogicalImport(payload);
    if (alive.signal.aborted || revision !== fileRevision) return;
    reviewed.value = payload;
    preview.value = response;
    confirmRemovals.value = false;
    await nextTick();
    reviewHeading.value?.focus();
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'The file could not be reviewed.';
  } finally {
    busy.value = false;
  }
}
function editConfiguration() {
  // Returning to configuration invalidates the previous review and its destructive confirmation.
  preview.value = null;
  reviewed.value = null;
  confirmRemovals.value = false;
  error.value = '';
}
async function importModel() {
  if (!(await contributions.check())) return;
  // Only explicit confirmation publishes the exact server-reviewed plan.
  if (!canCommit.value || !reviewed.value || !preview.value || busy.value) return;
  busy.value = true;
  error.value = '';
  try {
    result.value = await commitLogicalImport({
      ...reviewed.value,
      preview_token: preview.value.preview_token,
      confirm_removals: confirmRemovals.value,
    });
    await nextTick();
    reviewHeading.value?.focus();
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'Import failed. Review changes again.';
  } finally {
    busy.value = false;
  }
}
void loadOptions();
onBeforeUnmount(() => {
  alive.abort();
  fileRevision++;
});
// Refresh contribution rights independently so open authoring values remain intact.
const contributions = useContributionAccess('logical_data_model', () => ({
  resourceId: action.value === 'update' ? Number(selectedModel.value) || undefined : undefined,
  domainId: Number(domain.value) || undefined,
}));
</script>

<template>
  <MarketplacePage
    class="logical-import"
    hero-family="logical-data-model"
    background="image"
    title="Import Logical Data Model"
    title-id="logical-import-title"
    description="Upload a DBML file and review changes before importing."
    :breadcrumbs="[
      { label: 'Home', href: '#discover' },
      { label: 'Logical Data Models', href: '#logical-data-models' },
      { label: 'Import' },
    ]"
  >
    <template #leading
      ><span class="logical-import__hero-icon"><Upload aria-hidden="true" /></span
    ></template>
    <template #actions
      ><a class="logical-import__button" href="#logical-data-models"
        ><ArrowLeft aria-hidden="true" />Back to models</a
      ></template
    >
    <ol class="logical-import__steps" aria-label="Import progress">
      <li
        v-for="(label, index) in ['Configure import', 'Review changes', 'Import']"
        :key="label"
        :class="{ 'is-current': step === index + 1, 'is-complete': step > index + 1 }"
        :aria-current="step === index + 1 ? 'step' : undefined"
      >
        <span
          ><Check v-if="step > index + 1" aria-hidden="true" /><template v-else>{{
            index + 1
          }}</template></span
        >{{ label }}
      </li>
    </ol>
    <p v-if="loading" role="status">Loading import options…</p>
    <div v-if="error" class="logical-import__message logical-import__message--error" role="alert">
      <p>{{ error }}</p>
      <button
        v-if="!options && !loading"
        class="logical-import__button"
        type="button"
        @click="loadOptions"
      >
        Retry
      </button>
    </div>
    <ContributionNotice :message="contributions.message.value" />
    <section v-if="options && !options.can_import" class="glossary-edit-card">
      <h2>Import is unavailable</h2>
      <p>
        No eligible import destination is available. Ask an administrator to review your
        responsibilities and the domain’s contribution settings.
      </p>
    </section>
    <template v-else-if="options?.can_import">
      <section v-if="result" class="glossary-edit-card logical-import__success" role="status">
        <ShieldCheck aria-hidden="true" />
        <h2 ref="reviewHeading" tabindex="-1">Logical Data Model imported</h2>
        <p>{{ result.name }} and its imported contents are published.</p>
        <a
          class="logical-import__button logical-import__button--review"
          :href="`#logical-data-models/${result.model_id}/entities`"
          >Browse entities<ArrowRight aria-hidden="true"
        /></a>
      </section>
      <template v-else-if="preview">
        <section class="glossary-edit-card logical-import__preview" aria-label="Import review">
          <header class="glossary-edit-card__header">
            <h2 ref="reviewHeading" tabindex="-1">Review changes</h2>
            <p>{{ reviewed?.name }} · {{ reviewed?.filename }} · {{ reviewed?.mode }}</p>
          </header>
          <div class="logical-import__totals">
            <span
              ><strong>{{ preview.added }}</strong> added</span
            ><span
              ><strong>{{ preview.updated }}</strong> matched updates</span
            ><span
              ><strong>{{ preview.removed }}</strong> removed</span
            ><span
              ><strong>{{ preview.retained }}</strong> retained</span
            >
          </div>
          <p class="logical-import__hint">
            Matched updates show all objects whose file values will be applied, including values
            that are already the same. Imported contents will be published immediately.
          </p>
          <div
            v-if="preview.errors.length"
            class="logical-import__message logical-import__message--error"
            role="alert"
          >
            <strong>Resolve these issues before importing</strong>
            <ul>
              <li v-for="issue in preview.errors" :key="issue">{{ issue }}</li>
            </ul>
          </div>
          <details v-if="preview.warnings.length" class="logical-import__warnings" open>
            <summary>Warnings and import rules ({{ preview.warnings.length }})</summary>
            <ul>
              <li v-for="warning in preview.warnings" :key="warning">{{ warning }}</li>
            </ul>
          </details>
          <div
            class="logical-import__changes"
            role="region"
            aria-label="Object changes"
            tabindex="0"
          >
            <table>
              <thead>
                <tr>
                  <th>Object</th>
                  <th>Name / code</th>
                  <th>Change</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(change, index) in preview.changes" :key="index">
                  <td>{{ change.object_type.replace('_', ' ') }}</td>
                  <td>{{ change.name }}</td>
                  <td>
                    <MarketplaceStatusBadge
                      :label="change.action"
                      :tone="
                        change.action === 'remove'
                          ? 'danger'
                          : change.action === 'add'
                            ? 'success'
                            : 'neutral'
                      "
                    />
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <label v-if="preview.removed" class="logical-import__confirmation"
            ><input v-model="confirmRemovals" type="checkbox" :disabled="busy" />I confirm removal
            of the {{ preview.removed }} objects listed above. Their logical identities will be
            lost.</label
          >
        </section>
        <footer class="logical-import__footer">
          <span><ShieldCheck aria-hidden="true" />Nothing changes until you confirm.</span>
          <div>
            <button
              type="button"
              class="logical-import__button"
              :disabled="busy"
              @click="editConfiguration"
            >
              Back to configuration</button
            ><button
              type="button"
              class="logical-import__button logical-import__button--commit"
              :disabled="busy || !canCommit || !contributions.allowed.value"
              @click="importModel"
            >
              {{ busy ? 'Importing…' : 'Import model' }}<ArrowRight aria-hidden="true" />
            </button>
          </div>
        </footer>
      </template>
      <form v-else @submit.prevent="review">
        <fieldset :disabled="busy" class="logical-import__fields">
          <div class="logical-import__main">
            <section class="glossary-edit-card">
              <header class="glossary-edit-card__header">
                <h2>Model details</h2>
                <p>Choose where the imported model belongs.</p>
              </header>
              <div
                class="logical-import__choices"
                role="radiogroup"
                aria-label="Import destination"
              >
                <label
                  class="logical-import__choice"
                  :class="{ 'is-selected': action === 'create' }"
                  ><input
                    v-model="action"
                    type="radio"
                    value="create"
                    name="destination"
                    @change="chooseAction"
                  />Create new model</label
                >
                <label
                  class="logical-import__choice"
                  :class="{ 'is-selected': action === 'update' }"
                  ><input
                    v-model="action"
                    type="radio"
                    value="update"
                    name="destination"
                    :disabled="!options.models.length"
                    @change="chooseAction"
                  />Update existing model</label
                >
              </div>
              <div class="glossary-form-grid">
                <div
                  v-if="action === 'update'"
                  class="glossary-form-field glossary-form-field--full"
                >
                  <label for="import-target">Existing model <span>*</span></label
                  ><select
                    id="import-target"
                    v-model="selectedModel"
                    class="glossary-form-control"
                    required
                    @change="chooseModel"
                  >
                    <option value="" disabled>Select a model</option>
                    <option
                      v-for="model in options.models"
                      :key="model.id"
                      :value="String(model.id)"
                    >
                      {{ model.name }}
                    </option>
                  </select>
                </div>
                <div class="glossary-form-field glossary-form-field--full">
                  <label for="import-name">Model name <span>*</span></label
                  ><input
                    id="import-name"
                    v-model="name"
                    class="glossary-form-control"
                    maxlength="255"
                    required
                  />
                </div>
                <div class="glossary-form-field">
                  <label for="import-domain">Data Domain</label
                  ><select
                    id="import-domain"
                    v-model="domain"
                    class="glossary-form-control"
                    :disabled="!canSetDataDomain"
                    aria-describedby="import-domain-help import-domains-help"
                  >
                    <option value="">No Data Domain</option>
                    <option
                      v-if="
                        targetModel?.data_domain_id &&
                        !options.domains.some((item) => item.id === targetModel?.data_domain_id)
                      "
                      :value="String(targetModel.data_domain_id)"
                    >
                      {{ targetModel.data_domain_name }}
                    </option>
                    <option v-for="item in options.domains" :key="item.id" :value="String(item.id)">
                      {{ item.name }}
                    </option>
                  </select>
                  <p id="import-domain-help" class="logical-import__hint">
                    Select only a Data Domain where you have a governance responsibility.
                  </p>
                </div>
                <div class="glossary-form-field">
                  <label for="import-application-domain">Application Domain</label>
                  <select
                    id="import-application-domain"
                    v-model="applicationDomain"
                    class="glossary-form-control"
                    :disabled="!canSetApplicationDomain"
                    aria-describedby="import-application-domain-help import-domains-help"
                  >
                    <option value="">No Application Domain</option>
                    <option
                      v-if="
                        targetModel?.application_domain_id &&
                        !options.application_domains.some(
                          (item) => item.id === targetModel?.application_domain_id,
                        )
                      "
                      :value="String(targetModel.application_domain_id)"
                    >
                      {{ targetModel.application_domain_name }}
                    </option>
                    <option
                      v-for="item in options.application_domains"
                      :key="item.id"
                      :value="String(item.id)"
                    >
                      {{ item.name }}
                    </option>
                  </select>
                  <p id="import-application-domain-help" class="logical-import__hint">
                    Select only an Application Domain you own or where you are a Data Custodian.
                  </p>
                </div>
                <div class="glossary-form-field glossary-form-field--full">
                  <p id="import-domains-help" class="logical-import__hint">
                    Select at least one Data Domain or Application Domain. You can select both.
                  </p>
                </div>
                <div class="glossary-form-field glossary-form-field--full">
                  <label for="import-description">Description</label
                  ><textarea
                    id="import-description"
                    v-model="description"
                    class="glossary-form-control logical-import__description"
                    maxlength="20000"
                    rows="2"
                  />
                </div>
              </div>
              <p class="logical-import__hint">These details will be applied when you import.</p>
            </section>
            <section class="glossary-edit-card" aria-labelledby="dbml-file-title">
              <header class="logical-import__file-heading">
                <h2 id="dbml-file-title">DBML file</h2>
                <MarketplaceStatusBadge label="DBML" />
              </header>
              <div
                class="logical-import__dropzone"
                :class="{ 'is-dragging': dragging }"
                @dragover.prevent="dragging = true"
                @dragleave="dragging = false"
                @drop.prevent="drop"
              >
                <Upload aria-hidden="true" />
                <p>
                  Drop a .dbml file here or
                  <button type="button" class="logical-import__browse" @click="fileInput?.click()">
                    browse files
                  </button>
                </p>
                <span>Entities, attributes, identifiers and relationships · Up to 1 MB</span>
                <input
                  ref="fileInput"
                  class="sr-only"
                  type="file"
                  accept=".dbml"
                  aria-label="Select DBML file"
                  tabindex="-1"
                  @change="selectFile(($event.target as HTMLInputElement).files?.[0])"
                />
              </div>
              <div v-if="file" class="logical-import__file">
                <FileText aria-hidden="true" /><strong>{{ file.name }}</strong
                ><span>{{ size }}</span
                ><button
                  type="button"
                  class="logical-import__remove"
                  aria-label="Remove selected file"
                  @click="selectFile(undefined)"
                >
                  <X aria-hidden="true" />
                </button>
              </div>
            </section>
          </div>
          <aside class="glossary-edit-card logical-import__modes">
            <header class="glossary-edit-card__header">
              <h2>{{ action === 'update' ? 'How to update this model' : 'Create a new model' }}</h2>
              <p>
                {{
                  action === 'update'
                    ? 'Choose what happens to existing objects.'
                    : 'The file will become a new Logical Data Model.'
                }}
              </p>
            </header>
            <div
              v-if="action === 'update'"
              class="logical-import__mode-list"
              role="radiogroup"
              aria-label="Update mode"
            >
              <label
                v-for="item in updateModes"
                :key="item.value"
                class="logical-import__choice logical-import__mode"
                :class="{ 'is-selected': mode === item.value }"
                ><input v-model="mode" type="radio" name="update-mode" :value="item.value" /><span
                  ><strong>{{ item.label }}</strong
                  ><span>{{ item.description }}</span></span
                ></label
              >
            </div>
            <p v-else class="logical-import__hint">
              Existing models and their contents are preserved. To change a model, select Update
              existing model.
            </p>
            <div class="logical-import__info">
              <Info aria-hidden="true" />
              <p>Applies to this logical model only. Your physical databases are unchanged.</p>
            </div>
            <p class="logical-import__hint">
              Object references and unsupported DBML constructs are checked in the preview.
            </p>
            <p class="logical-import__hint">
              The model and its imported contents will be published when you confirm.
            </p>
          </aside>
        </fieldset>
        <footer class="logical-import__footer">
          <span
            ><ShieldCheck aria-hidden="true" />Nothing changes until you review and confirm.</span
          >
          <div>
            <a class="logical-import__button" href="#logical-data-models">Cancel</a
            ><button
              class="logical-import__button logical-import__button--review"
              type="submit"
              :disabled="busy || !ready || !contributions.allowed.value"
            >
              {{ busy ? 'Reviewing…' : 'Review changes' }}<ArrowRight aria-hidden="true" />
            </button>
          </div>
        </footer>
      </form>
    </template>
  </MarketplacePage>
</template>

<style scoped src="./logicalModelImport.css"></style>

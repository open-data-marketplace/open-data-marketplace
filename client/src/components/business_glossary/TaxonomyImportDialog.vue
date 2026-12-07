<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import ContributionNotice from '../shared/ContributionNotice.vue';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import { CircleAlert, CircleCheck, FileText, TriangleAlert, Upload, X } from '@lucide/vue';
import {
  importTaxonomy,
  TaxonomyImportApiError,
  validateTaxonomyImport,
  type TaxonomyImportResult,
  type TaxonomyImportValidation,
  type TaxonomyImportOptions,
  type TaxonomyReferenceChoice,
} from '../../services/taxonomyImports';

const props = defineProps<{ glossaryId: number }>();
const emit = defineEmits<{
  cancel: [];
  completed: [result: TaxonomyImportResult];
}>();

const dialog = ref<HTMLDialogElement | null>(null);
const fileInput = ref<HTMLInputElement | null>(null);
const uploadButton = ref<HTMLButtonElement | null>(null);
const file = ref<File | null>(null);
const dragging = ref(false);
const mode = ref<'validate-only' | 'import-draft'>('validate-only');
const validation = ref<TaxonomyImportValidation | null>(null);
const options = ref<TaxonomyImportOptions>({ skip_archaic_terms: false, references: [] });
const externalReferences = ref<string[]>([]);
const optionsChanged = ref(false);
const loadingValidation = ref(false);
const importing = ref(false);
const error = ref('');
const previewTerms = computed(() => validation.value?.preview?.terms ?? []);
const validationErrors = computed(() => validation.value?.errors ?? []);
const validationWarnings = computed(() => validation.value?.warnings ?? []);
const readyToImport = computed(
  () =>
    validation.value?.success === true &&
    !!validation.value.preview_token &&
    !optionsChanged.value &&
    validationErrors.value.length === 0,
);
const busy = computed(() => loadingValidation.value || importing.value);
const canSubmit = computed(
  () => !busy.value && !!file.value && (mode.value === 'validate-only' || canImport()),
);
const status = computed(() => {
  if (importing.value) return 'Importing drafts...';
  if (loadingValidation.value) return 'Validating taxonomy...';
  if (error.value) return 'Action failed';
  if (validation.value) return validation.value.success ? 'Validation passed' : 'Validation failed';
  return 'No file selected';
});

const canImport = () => readyToImport.value && !busy.value && contributions.allowed.value;

function close() {
  if (loadingValidation.value || importing.value) return;
  void draftGuard.run(() => emit('cancel'));
}

function handleFileChange(event: Event) {
  selectFile((event.target as HTMLInputElement).files?.[0] ?? null);
}

function selectFile(selected: File | null) {
  if (busy.value) return;
  file.value = selected;
  validation.value = null;
  options.value = {
    skip_archaic_terms: selected ? (options.value.skip_archaic_terms ?? false) : false,
    references: [],
  };
  externalReferences.value = [];
  optionsChanged.value = false;
  mode.value = 'validate-only';
  error.value = '';
  if (file.value) void validate();
}

function handleDrop(event: DragEvent) {
  dragging.value = false;
  if (busy.value) return;
  const selected = event.dataTransfer?.files[0];
  if (selected) selectFile(selected);
}

async function removeFile() {
  if (busy.value) return;
  selectFile(null);
  if (fileInput.value) fileInput.value.value = '';
  await nextTick();
  uploadButton.value?.focus();
}

function submit() {
  if (!canSubmit.value) return;
  if (mode.value === 'import-draft') void submitImport();
  else if (mode.value === 'validate-only') void validate();
}

async function validate() {
  if (!file.value || loadingValidation.value || importing.value) return;
  const incompleteMapping = options.value.references?.find(
    (choice) => choice.action === 'map' && !choice.term_id,
  );
  if (incompleteMapping) {
    error.value = `Choose a readable term ID for ${incompleteMapping.source_uri} before validating.`;
    return;
  }
  validation.value = null;
  error.value = '';
  loadingValidation.value = true;
  try {
    validation.value = await validateTaxonomyImport(props.glossaryId, file.value, options.value);
    externalReferences.value =
      validation.value.preview?.external_references?.map((item) => item.source_uri) ?? [];
    optionsChanged.value = false;
    if (readyToImport.value) mode.value = 'import-draft';
  } catch (cause) {
    error.value =
      cause instanceof TaxonomyImportApiError
        ? cause.message
        : 'The taxonomy could not be validated. Try again.';
  } finally {
    loadingValidation.value = false;
  }
}

async function submitImport() {
  if (!(await contributions.check())) return;
  const token = validation.value?.preview_token;
  if (!file.value || !canImport() || !token) return;
  error.value = '';
  importing.value = true;
  try {
    const result = await importTaxonomy(props.glossaryId, file.value, options.value, token);
    draftGuard.markSaved();
    emit('completed', result);
  } catch (cause) {
    error.value =
      cause instanceof TaxonomyImportApiError
        ? cause.message
        : 'The taxonomy could not be imported. The transaction was rolled back.';
    invalidateOptions();
  } finally {
    importing.value = false;
  }
}

function referenceChoice(uri: string) {
  return options.value.references?.find((item) => item.source_uri === uri);
}

function savedReference(uri: string) {
  return validation.value?.preview?.external_references?.find(
    (item) => item.source_uri === uri && item.saved,
  );
}

function setReferenceAction(uri: string, event: Event) {
  const action = (event.target as HTMLSelectElement).value;
  const references = (options.value.references ?? []).filter((item) => item.source_uri !== uri);
  if (action === 'map' || action === 'create-reference' || action === 'skip') {
    references.push({ source_uri: uri, action, ...(action === 'map' ? { term_id: null } : {}) });
  }
  options.value.references = references;
  invalidateOptions();
}

function setReferenceTarget(uri: string, event: Event) {
  const choice: TaxonomyReferenceChoice | undefined = referenceChoice(uri);
  if (choice) {
    const value = (event.target as HTMLInputElement).valueAsNumber;
    choice.term_id = Number.isInteger(value) && value > 0 ? value : null;
    invalidateOptions();
  }
}

function invalidateOptions() {
  optionsChanged.value = true;
  mode.value = 'validate-only';
}

onMounted(() => {
  if (dialog.value?.showModal) dialog.value.showModal();
  else dialog.value?.setAttribute('open', '');
  uploadButton.value?.focus();
});
onBeforeUnmount(() => {
  if (dialog.value?.open) dialog.value.close();
});
const draftGuard = useUnsavedChanges(
  () => ({
    file: file.value ? [file.value.name, file.value.size, file.value.lastModified] : null,
    mode: mode.value,
    options: options.value,
  }),
  { busy: () => busy.value },
);
const contributions = useContributionAccess(
  'glossary',
  () => ({ resourceId: props.glossaryId }),
  'edit',
);
</script>

<template>
  <dialog
    ref="dialog"
    class="taxonomy-import-dialog"
    aria-labelledby="taxonomy-import-title"
    aria-describedby="taxonomy-import-subtitle"
    @cancel.prevent="close"
  >
    <ContributionNotice :message="contributions.message.value" />
    <form class="taxonomy-import-dialog__content" :aria-busy="busy" @submit.prevent="submit">
      <header class="taxonomy-import-dialog__header">
        <div>
          <h2 id="taxonomy-import-title">Import taxonomy</h2>
          <p id="taxonomy-import-subtitle">
            Validate a Turtle taxonomy or import it into this glossary as draft content.
          </p>
        </div>
        <button
          class="taxonomy-import-dialog__close"
          type="button"
          aria-label="Close import dialog"
          :disabled="busy"
          @click="close"
        >
          <X aria-hidden="true" />
        </button>
      </header>

      <div class="taxonomy-import-dialog__body">
        <p class="taxonomy-import-dialog__explanation">
          Classes become business terms. Object and generic RDF properties become relationship
          types; datatype properties and domain/range declarations remain property-schema metadata.
          Imported terms and relationships remain drafts until reviewed and published.
        </p>

        <div
          class="taxonomy-import-dialog__upload"
          :class="{
            'taxonomy-import-dialog__upload--dragging': dragging && !busy,
            'taxonomy-import-dialog__upload--selected': file,
          }"
          @dragover.prevent="dragging = true"
          @dragleave.prevent="dragging = false"
          @drop.prevent="handleDrop"
        >
          <input
            id="taxonomy-file"
            ref="fileInput"
            type="file"
            accept=".ttl,text/turtle"
            aria-label="Turtle file (.ttl)"
            hidden
            :disabled="busy"
            @change="handleFileChange"
          />
          <button
            v-show="!file"
            ref="uploadButton"
            class="taxonomy-import-dialog__choose"
            type="button"
            :disabled="busy"
            @click="fileInput?.click()"
          >
            <Upload aria-hidden="true" />
            <span>Choose a Turtle file or drag it here</span>
            <span class="taxonomy-import-dialog__file-hint">.ttl files</span>
          </button>
          <div v-if="file" class="taxonomy-import-dialog__selected-file">
            <FileText aria-hidden="true" />
            <span class="taxonomy-import-dialog__filename">{{ file.name }}</span>
            <button
              class="taxonomy-import-dialog__remove"
              type="button"
              aria-label="Remove selected file"
              :disabled="busy"
              @click="removeFile"
            >
              <X aria-hidden="true" />
            </button>
          </div>
        </div>

        <label>
          <input
            v-model="options.skip_archaic_terms"
            type="checkbox"
            :disabled="busy"
            @change="invalidateOptions"
          />
          Skip archaic terms
        </label>
        <fieldset v-if="externalReferences.length" class="taxonomy-import-dialog__modes">
          <legend>External class references</legend>
          <p>
            No external ontologies are fetched. Choose how to resolve each source IRI, then validate
            again.
          </p>
          <div
            v-for="uri in externalReferences"
            :key="uri"
            class="taxonomy-import-dialog__reference"
          >
            <p v-if="savedReference(uri)">
              <span class="taxonomy-import-dialog__resource">{{ uri }}</span>
              Saved mapping to term {{ savedReference(uri)?.term_id }} (preserved)
            </p>
            <label v-else>
              <span class="taxonomy-import-dialog__resource">{{ uri }}</span>
              <select
                :aria-label="`Resolution for ${uri}`"
                :value="referenceChoice(uri)?.action ?? ''"
                :disabled="busy"
                @change="setReferenceAction(uri, $event)"
              >
                <option value="">Choose a resolution</option>
                <option value="map">Map to an existing term</option>
                <option value="create-reference">Create an external class reference</option>
                <option value="skip">Skip edges to this class</option>
              </select>
            </label>
            <label v-if="referenceChoice(uri)?.action === 'map'">
              Existing readable term ID
              <input
                type="number"
                min="1"
                :aria-label="`Mapped term ID for ${uri}`"
                :value="referenceChoice(uri)?.term_id ?? ''"
                :disabled="busy"
                @input="setReferenceTarget(uri, $event)"
              />
            </label>
          </div>
        </fieldset>

        <fieldset class="taxonomy-import-dialog__modes">
          <legend>Import mode</legend>
          <div class="taxonomy-import-dialog__mode-grid">
            <label
              class="taxonomy-import-dialog__mode"
              :class="{ 'taxonomy-import-dialog__mode--selected': mode === 'validate-only' }"
            >
              <input
                v-model="mode"
                name="taxonomy-import-mode"
                type="radio"
                value="validate-only"
                :disabled="busy"
                aria-label="Validate only"
                aria-describedby="taxonomy-validate-description"
              />
              <span>
                <strong>Validate only</strong>
                <span id="taxonomy-validate-description"
                  >Check the taxonomy for issues without importing anything.</span
                >
              </span>
            </label>
            <label
              class="taxonomy-import-dialog__mode"
              :class="{ 'taxonomy-import-dialog__mode--selected': mode === 'import-draft' }"
            >
              <input
                v-model="mode"
                name="taxonomy-import-mode"
                type="radio"
                value="import-draft"
                :disabled="busy"
                aria-label="Import as draft"
                aria-describedby="taxonomy-draft-description"
              />
              <span>
                <strong>Import as draft</strong>
                <span id="taxonomy-draft-description"
                  >Validate and create the business terms and relationships as drafts.</span
                >
              </span>
            </label>
          </div>
        </fieldset>

        <div aria-live="polite">
          <p v-if="optionsChanged">Validate the preview again before importing.</p>
          <section
            v-if="validation"
            class="taxonomy-import-dialog__validation"
            :class="
              validation.success
                ? 'taxonomy-import-dialog__validation--success'
                : 'taxonomy-import-dialog__validation--failed'
            "
            aria-labelledby="taxonomy-validation-title"
          >
            <div class="taxonomy-import-dialog__result-header">
              <CircleCheck v-if="validation.success" aria-hidden="true" />
              <CircleAlert v-else aria-hidden="true" />
              <div>
                <h3 id="taxonomy-validation-title">
                  {{
                    validation.success ? 'Taxonomy validation passed' : 'Taxonomy validation failed'
                  }}
                </h3>
                <p>{{ validation.success ? validation.summary : 'No records were imported.' }}</p>
              </div>
            </div>
            <div
              class="taxonomy-import-dialog__results"
              tabindex="0"
              role="region"
              aria-label="Validation details"
            >
              <template v-if="validation.preview">
                <ul class="taxonomy-import-dialog__counts">
                  <li>
                    {{ validation.classes_discovered ?? 0 }} classes;
                    {{ validation.new_terms ?? 0 }} new terms,
                    {{ validation.existing_terms ?? 0 }} reused (including resolved references)
                  </li>
                  <li>
                    {{ validation.relationship_types_discovered ?? 0 }} relationship types:
                    {{ validation.new_relationship_types ?? 0 }} new,
                    {{ validation.existing_relationship_types ?? 0 }} reused
                  </li>
                  <li>
                    {{ validation.relationships_to_create ?? 0 }} relationships to create,
                    {{ validation.existing_relationships_to_skip ?? 0 }} existing or duplicate
                    relationships to skip
                  </li>
                </ul>
                <div v-if="previewTerms.length">
                  <h4>Term preview</h4>
                  <ul>
                    <li v-for="term in previewTerms" :key="term.source_uri">
                      {{ term.name }}<span v-if="term.existing"> (existing)</span
                      ><span class="taxonomy-import-dialog__resource">{{ term.source_uri }}</span>
                    </li>
                  </ul>
                </div>
                <div v-if="validation.preview.properties?.length">
                  <h4>Property schema</h4>
                  <ul>
                    <li
                      v-for="property in validation.preview.properties"
                      :key="property.source_uri"
                    >
                      {{ property.label }} — {{ property.kind }} — {{ property.key }}
                      <span class="taxonomy-import-dialog__resource">{{
                        property.source_uri
                      }}</span>
                      <span v-if="property.domains.length" class="taxonomy-import-dialog__resource"
                        >Domain: {{ property.domains.join(', ') }}</span
                      >
                      <span v-if="property.ranges.length" class="taxonomy-import-dialog__resource"
                        >Range: {{ property.ranges.join(', ') }}</span
                      >
                    </li>
                  </ul>
                </div>
                <div v-if="validation.preview.relationship_types.length">
                  <h4>Relationship types</h4>
                  <ul>
                    <li
                      v-for="type in validation.preview.relationship_types"
                      :key="type.source_uri"
                    >
                      {{ type.label }} — {{ type.key }}<span v-if="type.existing"> (existing)</span>
                      <span class="taxonomy-import-dialog__resource">{{ type.source_uri }}</span>
                    </li>
                  </ul>
                </div>
                <div v-if="validation.preview.relationships.length">
                  <h4>Draft assertions to create</h4>
                  <ul>
                    <li
                      v-for="relationship in validation.preview.relationships"
                      :key="`${relationship.subject_source_uri}-${relationship.relationship_type}-${relationship.object_source_uri}`"
                    >
                      {{ relationship.subject }} — {{ relationship.relationship_type }} —
                      {{ relationship.object }}
                      <span class="taxonomy-import-dialog__resource"
                        >{{ relationship.subject_source_uri }} | {{ relationship.predicate_uri }} |
                        {{ relationship.object_source_uri }}</span
                      >
                    </li>
                  </ul>
                </div>
              </template>
              <div v-if="validationErrors.length">
                <h4
                  class="taxonomy-import-dialog__issue-heading taxonomy-import-dialog__issue-heading--error"
                >
                  <CircleAlert aria-hidden="true" /> Errors ({{ validationErrors.length }})
                </h4>
                <ul class="taxonomy-import-dialog__issues" aria-label="Validation errors">
                  <li
                    v-for="(issue, index) in validationErrors"
                    :key="`${issue.resource}-${index}`"
                  >
                    {{ issue.message }}
                    <strong class="taxonomy-import-dialog__resource">{{
                      issue.category === 'syntax'
                        ? 'RDF syntax error'
                        : issue.category === 'unsupported'
                          ? 'Unsupported construct'
                          : 'Mapping conflict'
                    }}</strong>
                    <span class="taxonomy-import-dialog__resource"
                      >{{ issue.subject }} | {{ issue.predicate }} | {{ issue.object }}</span
                    >
                    <span class="taxonomy-import-dialog__resource taxonomy-import-dialog__source"
                      >Source: {{ issue.source_uri ?? issue.resource }}</span
                    >
                    <span>{{ issue.resolution }}</span>
                  </li>
                </ul>
              </div>
              <div v-if="validationWarnings.length">
                <h4
                  class="taxonomy-import-dialog__issue-heading taxonomy-import-dialog__issue-heading--warning"
                >
                  <TriangleAlert aria-hidden="true" /> Warnings ({{ validationWarnings.length }})
                </h4>
                <ul class="taxonomy-import-dialog__issues" aria-label="Validation warnings">
                  <li
                    v-for="(issue, index) in validationWarnings"
                    :key="`${issue.resource}-${index}`"
                  >
                    {{ issue.message }}
                    <strong class="taxonomy-import-dialog__resource">{{
                      issue.category === 'unsupported' ? 'Unsupported construct' : 'Import warning'
                    }}</strong>
                    <span class="taxonomy-import-dialog__resource"
                      >{{ issue.subject }} | {{ issue.predicate }} | {{ issue.object }}</span
                    >
                    <span class="taxonomy-import-dialog__resource taxonomy-import-dialog__source"
                      >Source: {{ issue.source_uri ?? issue.resource }}</span
                    >
                    <span>{{ issue.resolution }}</span>
                  </li>
                </ul>
              </div>
            </div>
          </section>
        </div>
        <p v-if="error" class="taxonomy-import-dialog__error" role="alert">
          {{ error }} No records were imported; the transaction was rolled back.
        </p>
      </div>

      <footer class="taxonomy-import-dialog__footer">
        <p class="taxonomy-import-dialog__status" role="status">{{ status }}</p>
        <div class="taxonomy-import-dialog__actions">
          <button class="secondary-button" type="button" :disabled="busy" @click="close">
            Cancel
          </button>
          <button class="primary-button" type="submit" :disabled="!canSubmit">
            {{
              importing
                ? 'Importing...'
                : loadingValidation
                  ? 'Validating...'
                  : mode === 'import-draft'
                    ? 'Import taxonomy'
                    : 'Validate taxonomy'
            }}
          </button>
        </div>
      </footer>
    </form>
  </dialog>
</template>

<style scoped>
.taxonomy-import-dialog {
  width: min(calc(100vw - var(--space-6)), 48rem);
  max-width: none;
  max-height: calc(100dvh - var(--space-8));
  padding: 0;
  overflow: hidden;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--shadow-xs);
}
.taxonomy-import-dialog__content {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr) auto;
  max-height: calc(100dvh - var(--space-8) - 2 * var(--border-width));
}
.taxonomy-import-dialog__header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-4);
  padding: var(--space-5) var(--space-6);
}
.taxonomy-import-dialog h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-section-heading);
  line-height: var(--line-height-heading);
}
.taxonomy-import-dialog__header p {
  margin-top: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.taxonomy-import-dialog__close,
.taxonomy-import-dialog__remove {
  display: inline-grid;
  flex: 0 0 var(--form-select-height);
  width: var(--form-select-height);
  height: var(--form-select-height);
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--fg-secondary);
}
.taxonomy-import-dialog__close:hover:not(:disabled),
.taxonomy-import-dialog__remove:hover:not(:disabled) {
  background: var(--bg-subtle);
  color: var(--link-color);
}
.taxonomy-import-dialog__close svg,
.taxonomy-import-dialog__remove svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.taxonomy-import-dialog__body {
  display: grid;
  align-content: start;
  gap: var(--space-4);
  min-height: 0;
  padding: 0 var(--space-6) var(--space-5);
  overflow-y: auto;
}
.taxonomy-import-dialog__body > div[aria-live]:empty {
  display: none;
}
.taxonomy-import-dialog__explanation {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.taxonomy-import-dialog__upload {
  border: var(--border-width) dashed var(--border-hover);
  border-radius: var(--radius-md);
  transition:
    background var(--motion),
    border-color var(--motion);
}
.taxonomy-import-dialog__upload--dragging {
  background: var(--bg-subtle);
  border-color: var(--focus-ring);
}
.taxonomy-import-dialog__upload--selected {
  border-style: solid;
  border-color: var(--border-default);
}
.taxonomy-import-dialog__choose {
  display: grid;
  justify-items: center;
  gap: var(--space-2);
  width: 100%;
  padding: var(--space-5);
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--link-color);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.taxonomy-import-dialog__choose:hover:not(:disabled) {
  background: var(--bg-subtle);
}
.taxonomy-import-dialog__choose svg {
  width: var(--feature-icon-glyph-size);
  height: var(--feature-icon-glyph-size);
  margin-bottom: var(--space-1);
}
.taxonomy-import-dialog__file-hint {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-weight: normal;
}
.taxonomy-import-dialog__selected-file {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-4);
}
.taxonomy-import-dialog__selected-file > svg {
  flex-shrink: 0;
  width: var(--feature-icon-glyph-size);
  height: var(--feature-icon-glyph-size);
  color: var(--link-color);
}
.taxonomy-import-dialog__filename {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.taxonomy-import-dialog__modes {
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
}
.taxonomy-import-dialog__modes legend {
  margin-bottom: var(--space-3);
  padding: 0;
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.taxonomy-import-dialog__reference {
  display: grid;
  gap: var(--space-2);
  margin-block: var(--space-3);
}
.taxonomy-import-dialog__reference label {
  display: grid;
  gap: var(--space-2);
}
.taxonomy-import-dialog__mode-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3);
}
.taxonomy-import-dialog__mode {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  cursor: pointer;
}
.taxonomy-import-dialog__mode:hover {
  border-color: var(--border-hover);
}
.taxonomy-import-dialog__mode--selected {
  border-color: var(--focus-ring);
  background: var(--bg-subtle);
}
.taxonomy-import-dialog__mode:has(input:focus-visible) {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.taxonomy-import-dialog__mode input {
  flex-shrink: 0;
  margin: var(--space-1) 0 0;
  accent-color: var(--focus-ring);
}
.taxonomy-import-dialog__mode > span {
  display: grid;
  gap: var(--space-1);
  font-size: var(--font-size-small);
}
.taxonomy-import-dialog__mode strong {
  font-weight: var(--font-weight-semibold);
}
.taxonomy-import-dialog__mode--selected strong {
  color: var(--link-color);
}
.taxonomy-import-dialog__mode span span {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.taxonomy-import-dialog__validation {
  display: grid;
  gap: var(--space-4);
  padding: var(--space-4);
  border: var(--border-width) solid
    color-mix(in srgb, var(--status-danger) 25%, var(--border-subtle));
  border-radius: var(--radius-md);
  background: color-mix(in srgb, var(--status-danger-bg) 30%, var(--bg-surface));
  font-size: var(--font-size-small);
}
.taxonomy-import-dialog__validation--success {
  border-color: color-mix(in srgb, var(--status-success) 25%, var(--border-subtle));
  background: color-mix(in srgb, var(--status-success-bg) 40%, var(--bg-surface));
}
.taxonomy-import-dialog__result-header {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
}
.taxonomy-import-dialog__result-header > svg {
  flex-shrink: 0;
  width: var(--space-5);
  height: var(--space-5);
  color: var(--status-danger);
}
.taxonomy-import-dialog__validation--success .taxonomy-import-dialog__result-header > svg {
  color: var(--status-success);
}
.taxonomy-import-dialog h3,
.taxonomy-import-dialog h4 {
  margin: 0;
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.taxonomy-import-dialog__result-header p {
  margin-top: var(--space-1);
  color: var(--fg-secondary);
}
.taxonomy-import-dialog__results {
  display: grid;
  gap: var(--space-4);
  max-height: min(20dvh, 12rem);
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: var(--space-1);
  overflow-wrap: anywhere;
}
.taxonomy-import-dialog__results ul {
  display: grid;
  gap: var(--space-2);
  margin: var(--space-2) 0 0;
  padding-left: var(--space-5);
}
.taxonomy-import-dialog__results .taxonomy-import-dialog__counts {
  margin-top: 0;
}
.taxonomy-import-dialog__issue-heading {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.taxonomy-import-dialog__issue-heading svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.taxonomy-import-dialog__issue-heading--error {
  color: var(--status-danger);
}
.taxonomy-import-dialog__issue-heading--warning {
  color: var(--status-warning);
}
.taxonomy-import-dialog__resource {
  display: block;
  margin-top: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.taxonomy-import-dialog__error {
  color: var(--status-danger);
  font-size: var(--font-size-small);
  overflow-wrap: anywhere;
}
.taxonomy-import-dialog__footer {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-4) var(--space-6);
  border-top: var(--border-width) solid var(--border-subtle);
  background: var(--bg-surface);
}
.taxonomy-import-dialog__status {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.taxonomy-import-dialog__actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin-left: auto;
}
.primary-button,
.secondary-button {
  min-height: var(--form-control-height);
  padding: var(--space-2) var(--space-4);
  border: var(--border-width) solid transparent;
  border-radius: var(--radius-md);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
  transition:
    background var(--motion),
    border-color var(--motion);
}
.primary-button {
  background: var(--action-bg);
  color: var(--action-text);
}
.primary-button:hover:not(:disabled) {
  background: var(--action-bg-hover);
}
.secondary-button {
  border-color: var(--border-default);
  background: var(--bg-surface);
  color: var(--fg-primary);
}
.secondary-button:hover:not(:disabled) {
  border-color: var(--border-hover);
  background: var(--bg-subtle);
}

@media (max-width: 600px) {
  .taxonomy-import-dialog__header {
    padding: var(--space-5);
  }
  .taxonomy-import-dialog__body {
    padding-inline: var(--space-5);
  }
  .taxonomy-import-dialog__mode-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .taxonomy-import-dialog__footer {
    padding-inline: var(--space-5);
  }
}
</style>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { CircleCheck, Info, LoaderCircle, Sparkles, X } from '@lucide/vue';
import { ApiError } from '../../services/auth';
import {
  createGlossaryBusinessTerms,
  suggestGlossaryBusinessTerms,
  type AiBusinessTermSuggestion,
  type BusinessTerm,
} from '../../services/businessTerms';

const props = defineProps<{ glossaryId: number; collectionContext?: boolean }>();
const emit = defineEmits<{
  cancel: [];
  completed: [terms: BusinessTerm[]];
  view: [];
}>();

const MAX_SOURCE_CHARACTERS = 50_000;
type WorkflowStep = 'input' | 'analyzing' | 'review' | 'creating' | 'success';

const dialog = ref<HTMLDialogElement | null>(null);
const sourceInput = ref<HTMLTextAreaElement | null>(null);
const sourceText = ref('');
const step = ref<WorkflowStep>('input');
const suggestions = ref<AiBusinessTermSuggestion[]>([]);
const selectedTerms = ref<string[]>([]);
const createdTerms = ref<BusinessTerm[]>([]);
const error = ref('');
const heading = ref<HTMLElement | null>(null);
const busy = computed(() => step.value === 'analyzing' || step.value === 'creating');
const selectedCount = computed(() => selectedTerms.value.length);
const itemLabel = computed(() =>
  props.collectionContext ? 'objects & attributes' : 'business terms',
);
const containerLabel = computed(() => (props.collectionContext ? 'Collection' : 'glossary'));
const canAnalyze = computed(
  () => sourceText.value.trim().length > 0 && sourceText.value.length <= MAX_SOURCE_CHARACTERS,
);

function focusCurrentStep() {
  // Keep keyboard and screen-reader focus with the current stage after transitions.
  void nextTick(() => {
    if (step.value === 'input') sourceInput.value?.focus();
    else heading.value?.focus();
  });
}

function closeDialog(action: 'cancel' | 'view' = 'cancel') {
  if (busy.value) return;
  dialog.value?.close?.();
  if (action === 'view') emit('view');
  else emit('cancel');
}

function setAllSelected() {
  // Duplicate-marked suggestions stay visible for review but cannot be submitted.
  selectedTerms.value = suggestions.value
    .filter((suggestion) => suggestion.duplicate_status === 'new')
    .map((suggestion) => suggestion.term);
}

function toggleSelection(term: string, checked: boolean) {
  selectedTerms.value = checked
    ? [...selectedTerms.value, term]
    : selectedTerms.value.filter((selected) => selected !== term);
}

async function analyze() {
  if (!canAnalyze.value || busy.value) return;
  error.value = '';
  step.value = 'analyzing';
  try {
    const response = await suggestGlossaryBusinessTerms(
      props.glossaryId,
      sourceText.value,
      undefined,
      props.collectionContext ? 'business_layer' : 'glossary',
    );
    suggestions.value = response.suggestions.slice(0, 25);
    selectedTerms.value = [];
    step.value = 'review';
    focusCurrentStep();
  } catch (cause) {
    error.value =
      cause instanceof ApiError
        ? cause.message
        : 'The text could not be analyzed. Your input is still here; try again.';
    step.value = 'input';
    focusCurrentStep();
  }
}

async function addSelectedTerms() {
  if (selectedCount.value === 0 || busy.value) return;
  error.value = '';
  step.value = 'creating';
  const selected = suggestions.value
    .filter((suggestion) => selectedTerms.value.includes(suggestion.term))
    .map(({ term, definition, kind }) => ({
      name: term,
      definition,
      ...(props.collectionContext ? { kind } : {}),
    }));
  try {
    createdTerms.value = await createGlossaryBusinessTerms(props.glossaryId, { terms: selected });
    emit('completed', createdTerms.value);
    step.value = 'success';
    focusCurrentStep();
  } catch (cause) {
    error.value =
      cause instanceof ApiError
        ? cause.message
        : 'No items were added. The request failed; review your selection and try again.';
    step.value = 'review';
    focusCurrentStep();
  }
}

function backToInput() {
  if (busy.value) return;
  error.value = '';
  step.value = 'input';
  focusCurrentStep();
}

function addMoreTerms() {
  // A new batch starts clean so earlier suggestions cannot be added twice accidentally.
  sourceText.value = '';
  suggestions.value = [];
  selectedTerms.value = [];
  createdTerms.value = [];
  error.value = '';
  step.value = 'input';
  focusCurrentStep();
}

function handleCancel(event: Event) {
  if (busy.value) {
    event.preventDefault();
    return;
  }
  event.preventDefault();
  closeDialog();
}

watch(step, focusCurrentStep);

onMounted(async () => {
  if (dialog.value?.showModal) dialog.value.showModal();
  else dialog.value?.setAttribute('open', '');
  await nextTick();
  sourceInput.value?.focus();
});

onBeforeUnmount(() => {
  if (dialog.value?.open) dialog.value.close?.();
});
</script>

<template>
  <Teleport to="body">
    <dialog
      ref="dialog"
      class="ai-business-terms-dialog"
      :class="{ 'ai-business-terms-dialog--success': step === 'success' }"
      aria-labelledby="ai-business-terms-title"
      :aria-busy="busy"
      @cancel="handleCancel"
    >
      <header class="ai-business-terms-dialog__header">
        <div class="ai-business-terms-dialog__title">
          <Sparkles class="ai-business-terms-dialog__sparkle" aria-hidden="true" />
          <h2 id="ai-business-terms-title" ref="heading" tabindex="-1">
            {{
              step === 'review' || step === 'creating'
                ? `Review and select ${itemLabel}`
                : step === 'success'
                  ? `${collectionContext ? 'Objects & attributes' : 'Business terms'} added successfully`
                  : `Add multiple ${itemLabel} (AI)`
            }}
          </h2>
        </div>
        <button
          class="icon-button ai-business-terms-dialog__close"
          type="button"
          aria-label="Close dialog"
          :disabled="busy"
          @click="closeDialog()"
        >
          <X aria-hidden="true" />
        </button>
      </header>

      <template v-if="step === 'input' || step === 'analyzing'">
        <section class="ai-business-terms-dialog__content">
          <h3>Let AI suggest {{ itemLabel }} from your text</h3>
          <p>
            Paste text from a document, policy, process description or other source. AI will analyze
            the content and propose relevant {{ itemLabel }} and definitions for this
            {{ containerLabel }}.
          </p>

          <aside class="ai-business-terms-dialog__info" role="note">
            <Info aria-hidden="true" />
            <div>
              <strong>Good results with rich context</strong>
              <span>The more context you provide, the better the suggestions.</span>
            </div>
          </aside>

          <label for="ai-business-term-source">Paste your text here</label>
          <textarea
            id="ai-business-term-source"
            ref="sourceInput"
            v-model="sourceText"
            :maxlength="MAX_SOURCE_CHARACTERS"
            :disabled="busy"
            placeholder="Paste text from a document, policy, process description or other source..."
            aria-describedby="ai-business-term-count"
          ></textarea>
          <div class="ai-business-terms-dialog__input-meta">
            <div class="ai-business-terms-dialog__examples" aria-label="Example source types">
              <span>Process description</span>
              <span>Project documentation</span>
              <span>Policy document</span>
              <span>Strategy document</span>
            </div>
            <span id="ai-business-term-count" class="ai-business-terms-dialog__counter">
              {{ sourceText.length.toLocaleString() }} / 50,000 characters
            </span>
          </div>
          <p v-if="step === 'analyzing'" class="ai-business-terms-dialog__loading" role="status">
            <LoaderCircle aria-hidden="true" /> Analyzing your text and preparing suggestions...
          </p>
          <p v-if="error" class="ai-business-terms-dialog__error" role="alert">{{ error }}</p>
        </section>

        <footer class="ai-business-terms-dialog__footer">
          <button
            class="button button-secondary"
            type="button"
            :disabled="busy"
            @click="closeDialog()"
          >
            Cancel
          </button>
          <button
            class="ai-business-terms-dialog__primary"
            type="button"
            :disabled="!canAnalyze || busy"
            @click="analyze"
          >
            <LoaderCircle
              v-if="busy"
              class="ai-business-terms-dialog__spinner"
              aria-hidden="true"
            />
            {{ busy ? 'Analyzing...' : 'Analyze text' }}
          </button>
        </footer>
      </template>

      <template v-else-if="step === 'review' || step === 'creating'">
        <section class="ai-business-terms-dialog__content ai-business-terms-dialog__review">
          <div class="ai-business-terms-dialog__review-summary">
            <div>
              <strong>
                We found {{ suggestions.length }}
                {{
                  collectionContext
                    ? suggestions.length === 1
                      ? 'possible object or attribute'
                      : 'possible objects & attributes'
                    : suggestions.length === 1
                      ? 'possible business term'
                      : 'possible business terms'
                }}
                in your text.
              </strong>
              <p>Select the {{ itemLabel }} you want to add to this {{ containerLabel }}.</p>
            </div>
            <div class="ai-business-terms-dialog__selection-actions" aria-label="Selection actions">
              <button type="button" :disabled="busy || !suggestions.length" @click="setAllSelected">
                All
              </button>
              <button type="button" :disabled="busy || !selectedCount" @click="selectedTerms = []">
                None
              </button>
            </div>
          </div>

          <div v-if="suggestions.length" class="ai-business-terms-dialog__table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col"><span class="sr-only">Select</span></th>
                  <th scope="col">{{ collectionContext ? 'Name' : 'Term' }}</th>
                  <th v-if="collectionContext" class="ai-business-terms-dialog__type" scope="col">
                    Type
                  </th>
                  <th scope="col">Proposed definition</th>
                  <th scope="col">Source (excerpt)</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="suggestion in suggestions" :key="suggestion.term">
                  <td>
                    <input
                      :id="`ai-term-${suggestion.term}`"
                      type="checkbox"
                      :checked="selectedTerms.includes(suggestion.term)"
                      :disabled="busy || suggestion.duplicate_status === 'possible_duplicate'"
                      @change="
                        toggleSelection(
                          suggestion.term,
                          ($event.target as HTMLInputElement).checked,
                        )
                      "
                    />
                  </td>
                  <td>
                    <label :for="`ai-term-${suggestion.term}`">{{ suggestion.term }}</label>
                    <span
                      v-if="suggestion.duplicate_status === 'possible_duplicate'"
                      class="ai-business-terms-dialog__duplicate"
                    >
                      Already in {{ containerLabel }}
                    </span>
                  </td>
                  <td v-if="collectionContext" class="ai-business-terms-dialog__type">
                    {{
                      suggestion.kind === 'business_object'
                        ? 'Business Object'
                        : 'Business Attribute'
                    }}
                  </td>
                  <td>{{ suggestion.definition }}</td>
                  <td>{{ suggestion.source_excerpt || '—' }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-else class="ai-business-terms-dialog__empty" role="status">
            <strong>No new {{ itemLabel }} were found</strong>
            <p>Try adding more context or a different source document.</p>
          </div>

          <p v-if="step === 'creating'" class="ai-business-terms-dialog__loading" role="status">
            <LoaderCircle aria-hidden="true" /> Adding selected {{ itemLabel }}...
          </p>
          <p v-if="error" class="ai-business-terms-dialog__error" role="alert">{{ error }}</p>
        </section>

        <footer class="ai-business-terms-dialog__footer ai-business-terms-dialog__footer--split">
          <button
            class="ai-business-terms-dialog__text-action"
            type="button"
            :disabled="busy"
            @click="backToInput"
          >
            <span aria-hidden="true">←</span> Back to input
          </button>
          <div>
            <button
              class="button button-secondary"
              type="button"
              :disabled="busy"
              @click="closeDialog()"
            >
              Cancel
            </button>
            <button
              class="ai-business-terms-dialog__primary ai-business-terms-dialog__primary--confirm"
              type="button"
              :disabled="selectedCount === 0 || busy"
              @click="addSelectedTerms"
            >
              <LoaderCircle
                v-if="busy"
                class="ai-business-terms-dialog__spinner"
                aria-hidden="true"
              />
              {{
                busy
                  ? collectionContext
                    ? 'Adding items...'
                    : 'Adding terms...'
                  : `Add ${selectedCount} selected ${collectionContext ? 'items' : 'terms'}`
              }}
            </button>
          </div>
        </footer>
      </template>

      <template v-else>
        <section class="ai-business-terms-dialog__success-content">
          <div class="ai-business-terms-dialog__success-icon">
            <CircleCheck aria-hidden="true" />
          </div>
          <p>
            {{ createdTerms.length }}
            {{
              collectionContext
                ? createdTerms.length === 1
                  ? 'new object or attribute has'
                  : 'new objects & attributes have'
                : createdTerms.length === 1
                  ? 'new business term has'
                  : 'new business terms have'
            }}
            been added to this {{ containerLabel }}.
          </p>
          <section
            class="ai-business-terms-dialog__created-list"
            aria-labelledby="added-terms-title"
          >
            <h3 id="added-terms-title">
              {{ collectionContext ? 'Added objects & attributes' : 'Added terms' }}
            </h3>
            <ul>
              <li v-for="term in createdTerms" :key="term.id">
                <strong>{{ term.name }}</strong>
                <span>{{ term.definition }}</span>
              </li>
            </ul>
          </section>
          <aside class="ai-business-terms-dialog__info" role="note">
            <Info aria-hidden="true" />
            <div>
              <strong>Next steps</strong>
              <span
                >You can now view and edit the new {{ itemLabel }} in the
                {{ containerLabel }}.</span
              >
            </div>
          </aside>
        </section>
        <footer class="ai-business-terms-dialog__footer">
          <button class="button button-secondary" type="button" @click="addMoreTerms">
            Add more {{ collectionContext ? 'objects & attributes' : 'terms' }}
          </button>
          <button
            class="ai-business-terms-dialog__primary ai-business-terms-dialog__primary--navigation"
            type="button"
            @click="closeDialog('view')"
          >
            View {{ containerLabel }} <span aria-hidden="true">→</span>
          </button>
        </footer>
      </template>
    </dialog>
  </Teleport>
</template>

<style scoped>
.ai-business-terms-dialog {
  display: flex;
  width: min(1200px, calc(100vw - var(--space-6)));
  max-width: none;
  max-height: calc(100dvh - var(--space-6));
  flex-direction: column;
  padding: 0;
  overflow: hidden;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--shadow-xs);
}
.ai-business-terms-dialog::backdrop {
  backdrop-filter: blur(2px);
}
.ai-business-terms-dialog__header,
.ai-business-terms-dialog__footer {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-4) var(--space-5);
}
.ai-business-terms-dialog__header {
  justify-content: space-between;
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.ai-business-terms-dialog__title {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-2);
}
.ai-business-terms-dialog__title h2 {
  margin: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
}
.ai-business-terms-dialog__sparkle {
  flex: 0 0 auto;
  color: var(--entity-glossary-color);
}
.ai-business-terms-dialog__close {
  display: grid;
  flex: 0 0 auto;
  place-items: center;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-secondary);
  cursor: pointer;
}
.ai-business-terms-dialog__close:hover:not(:disabled) {
  background: var(--bg-subtle);
}
.ai-business-terms-dialog__content,
.ai-business-terms-dialog__success-content {
  min-height: 0;
  padding: var(--space-4) var(--space-5);
  overflow: auto;
}
.ai-business-terms-dialog__content h3 {
  margin: 0 0 var(--space-2);
  font-size: var(--font-size-control);
}
.ai-business-terms-dialog__content > p,
.ai-business-terms-dialog__success-content > p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.ai-business-terms-dialog__info {
  display: flex;
  gap: var(--space-3);
  margin: var(--space-4) 0;
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  background: var(--status-info-bg);
  color: var(--fg-primary);
}
.ai-business-terms-dialog__info > svg {
  width: var(--icon-size-control);
  flex: 0 0 auto;
  color: var(--status-info);
}
.ai-business-terms-dialog__info div {
  display: grid;
  gap: var(--space-1);
}
.ai-business-terms-dialog__info strong {
  font-size: var(--font-size-caption);
}
.ai-business-terms-dialog__info span {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
.ai-business-terms-dialog__content label {
  display: block;
  margin-bottom: var(--space-2);
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.ai-business-terms-dialog textarea {
  display: block;
  width: 100%;
  min-height: 170px;
  resize: vertical;
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  line-height: var(--line-height-body);
}
.ai-business-terms-dialog textarea:focus-visible,
.ai-business-terms-dialog button:focus-visible,
.ai-business-terms-dialog input:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.ai-business-terms-dialog__input-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-2);
  margin-top: var(--space-2);
}
.ai-business-terms-dialog__examples {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.ai-business-terms-dialog__examples span {
  padding: var(--space-1) var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.ai-business-terms-dialog__counter {
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
}
.ai-business-terms-dialog__footer {
  justify-content: flex-end;
  border-top: var(--border-width) solid var(--border-subtle);
}
.ai-business-terms-dialog__footer--split {
  justify-content: space-between;
}
.ai-business-terms-dialog__footer > div {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-2);
}
.ai-business-terms-dialog__primary {
  display: inline-flex;
  min-height: 40px;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-4);
  border: 1px solid var(--standard-action-border);
  border-radius: var(--radius-md);
  background: var(--standard-action-background);
  color: var(--standard-action-text);
  font: inherit;
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
  cursor: pointer;
}
.ai-business-terms-dialog__primary:hover:not(:disabled) {
  border-color: var(--focus-ring);
  background: var(--standard-action-hover-background);
}
.ai-business-terms-dialog__primary--confirm {
  border-color: transparent;
  background: var(--action-bg);
  color: var(--action-text);
}
.ai-business-terms-dialog__primary--confirm:hover:not(:disabled) {
  background: var(--action-bg-hover);
}
.ai-business-terms-dialog__primary--navigation {
  border-color: transparent;
  background: transparent;
  color: var(--link-color);
}
.ai-business-terms-dialog__primary--navigation:hover:not(:disabled) {
  border-color: transparent;
  background: transparent;
  color: var(--link-hover);
  text-decoration: underline;
}
.ai-business-terms-dialog__primary:disabled,
.ai-business-terms-dialog button:disabled {
  border-color: var(--standard-action-border);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  opacity: 1;
  cursor: not-allowed;
}
.ai-business-terms-dialog__review-summary {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-4);
  margin-bottom: var(--space-3);
}
.ai-business-terms-dialog__review-summary strong {
  font-size: var(--font-size-small);
}
.ai-business-terms-dialog__review-summary p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.ai-business-terms-dialog__selection-actions {
  display: flex;
  flex: 0 0 auto;
  gap: var(--space-2);
}
.ai-business-terms-dialog__selection-actions button,
.ai-business-terms-dialog__text-action {
  padding: var(--space-1) var(--space-2);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--link-color);
  font: inherit;
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
  cursor: pointer;
}
.ai-business-terms-dialog__selection-actions button:hover:not(:disabled),
.ai-business-terms-dialog__text-action:hover:not(:disabled) {
  background: var(--bg-subtle);
}
.ai-business-terms-dialog__table-wrap {
  max-height: min(48vh, 500px);
  overflow: auto;
  border: var(--border-width) solid var(--border-subtle);
  border-radius: var(--radius-md);
}
.ai-business-terms-dialog table {
  width: 100%;
  min-width: 660px;
  border-collapse: collapse;
  font-size: var(--font-size-caption);
}
.ai-business-terms-dialog th,
.ai-business-terms-dialog td {
  padding: var(--space-3);
  border-bottom: var(--border-width) solid var(--border-subtle);
  text-align: left;
  vertical-align: top;
  line-height: var(--line-height-body);
  overflow-wrap: anywhere;
}
.ai-business-terms-dialog th {
  position: sticky;
  z-index: 1;
  top: 0;
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.ai-business-terms-dialog td:first-child {
  width: 42px;
}
.ai-business-terms-dialog td:first-child input {
  width: 16px;
  height: 16px;
  accent-color: var(--action-bg);
}
.ai-business-terms-dialog td label {
  margin: 0;
  cursor: pointer;
}
.ai-business-terms-dialog .ai-business-terms-dialog__type {
  white-space: nowrap;
}
.ai-business-terms-dialog tr:last-child td {
  border-bottom: 0;
}
.ai-business-terms-dialog__duplicate {
  display: block;
  margin-top: var(--space-1);
  color: var(--status-warning);
  font-size: var(--font-size-badge);
}
.ai-business-terms-dialog__empty {
  padding: var(--space-6) var(--space-4);
  border: var(--border-width) dashed var(--border-default);
  border-radius: var(--radius-md);
  text-align: center;
}
.ai-business-terms-dialog__empty p {
  margin: var(--space-2) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.ai-business-terms-dialog__loading,
.ai-business-terms-dialog__error {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin-top: var(--space-3) !important;
}
.ai-business-terms-dialog__loading {
  color: var(--status-info) !important;
}
.ai-business-terms-dialog__loading svg,
.ai-business-terms-dialog__spinner {
  width: var(--icon-size-control);
  animation: ai-business-terms-spin 1s linear infinite;
}
.ai-business-terms-dialog__error {
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--status-danger-bg);
  color: var(--status-danger) !important;
}
.ai-business-terms-dialog__success-content {
  padding-top: var(--space-5);
  text-align: center;
}
.ai-business-terms-dialog__success-icon {
  display: grid;
  width: var(--space-8);
  height: var(--space-8);
  place-items: center;
  margin: 0 auto var(--space-3);
  border-radius: 50%;
  background: var(--status-success-bg);
  color: var(--status-success);
}
.ai-business-terms-dialog__success-icon svg {
  width: var(--icon-size-close);
  height: var(--icon-size-close);
}
.ai-business-terms-dialog__created-list {
  margin: var(--space-4) 0;
  border: var(--border-width) solid var(--border-subtle);
  border-radius: var(--radius-md);
  text-align: left;
}
.ai-business-terms-dialog__created-list h3 {
  margin: 0;
  padding: var(--space-3) var(--space-4);
  border-bottom: var(--border-width) solid var(--border-subtle);
  font-size: var(--font-size-caption);
}
.ai-business-terms-dialog__created-list ul {
  max-height: 220px;
  margin: 0;
  padding: 0;
  overflow: auto;
  list-style: none;
}
.ai-business-terms-dialog__created-list li {
  display: grid;
  gap: var(--space-1);
  padding: var(--space-3) var(--space-4);
  border-bottom: var(--border-width) solid var(--border-subtle);
  font-size: var(--font-size-caption);
}
.ai-business-terms-dialog__created-list li:last-child {
  border-bottom: 0;
}
.ai-business-terms-dialog__created-list li span {
  color: var(--fg-secondary);
  line-height: var(--line-height-body);
}
@keyframes ai-business-terms-spin {
  to {
    transform: rotate(360deg);
  }
}
@media (prefers-reduced-motion: reduce) {
  .ai-business-terms-dialog__loading svg,
  .ai-business-terms-dialog__spinner {
    animation-duration: 2s;
  }
}
@media (max-width: 640px) {
  .ai-business-terms-dialog {
    width: calc(100vw - var(--space-4));
    max-height: calc(100dvh - var(--space-4));
  }
  .ai-business-terms-dialog__header,
  .ai-business-terms-dialog__footer {
    padding: var(--space-3);
  }
  .ai-business-terms-dialog__content,
  .ai-business-terms-dialog__success-content {
    padding: var(--space-3);
  }
  .ai-business-terms-dialog__review-summary,
  .ai-business-terms-dialog__footer--split {
    flex-direction: column;
    align-items: stretch;
  }
  .ai-business-terms-dialog__footer > div {
    width: 100%;
  }
  .ai-business-terms-dialog__footer > div button {
    flex: 1;
  }
}
</style>

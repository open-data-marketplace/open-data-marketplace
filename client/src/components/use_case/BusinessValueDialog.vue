<script setup lang="ts">
import { requestUnsavedAction, useUnsavedChanges } from '../../composables/useUnsavedChanges';
import { useAgentAvailability } from '../../composables/useAgentAvailability';
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import { ChartNoAxesColumnIncreasing, Info, PlusCircle, Sparkles, X } from '@lucide/vue';
import {
  createBusinessValue,
  deleteBusinessValue,
  listBusinessValues,
  suggestBusinessValues,
  updateBusinessValue,
  type BusinessValueCreate,
  type BusinessValueResponse,
} from '../../services/businessValues';
import { ApiError } from '../../services/auth';
import { useConfirmedDeletion } from '../../composables/useConfirmedDeletion';
import AppSelect, { type AppSelectOption } from '../shared/AppSelect.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import BusinessValueTable from './BusinessValueTable.vue';
import {
  categoryLabels,
  formatBenefitEstimate,
  impactLabels,
  periodLabels,
} from './businessValuePresentation';

const agentAvailable = useAgentAvailability();

const props = defineProps<{
  useCaseId: number;
  canManage: boolean;
  focusAi?: boolean;
  initialValue?: BusinessValueResponse;
}>();
const values = defineModel<BusinessValueResponse[]>('values', { required: true });
const emit = defineEmits<{ close: [] }>();
const dialog = ref<HTMLDialogElement | null>(null);
const promptInput = ref<HTMLTextAreaElement | null>(null);
const nameInput = ref<HTMLInputElement | null>(null);
const prompt = ref('Suggest business benefits based on this use case.');
const aiBusy = ref(false);
const aiError = ref('');
const attemptedAi = ref(false);
const proposals = ref<BusinessValueCreate[]>([]);
const chosenProposal = ref<number | null>(null);
const editing = ref<BusinessValueResponse | null>(null);
const saving = ref(false);
const saveError = ref('');
const conflict = ref(false);
const notice = ref('');
const submitted = ref(false);
const form = ref(emptyForm());
let controller: AbortController | undefined;
let requestId = 0;
const previousOverflow = document.body.style.overflow;

function emptyForm() {
  // A new manually authored benefit starts without an invented numeric estimate.
  return {
    name: '',
    value_type: 'QUANTITATIVE' as BusinessValueCreate['value_type'],
    category: 'OTHER' as BusinessValueCreate['category'],
    estimated_value: '',
    unit: 'EUR',
    frequency: 'ONE_OFF' as BusinessValueCreate['frequency'],
    recurrence_period: 'YEARLY' as NonNullable<BusinessValueCreate['recurrence_period']>,
    impact: 'MEDIUM' as BusinessValueCreate['impact'],
    description: '',
    source: 'MANUAL' as BusinessValueCreate['source'],
  };
}
const categoryOptions = Object.entries(categoryLabels).map(([value, label]) => ({
  value: value as BusinessValueCreate['category'],
  label,
}));
const impactOptions = Object.entries(impactLabels).map(([value, label]) => ({
  value: value as BusinessValueCreate['impact'],
  label,
}));
const periodOptions: AppSelectOption<NonNullable<BusinessValueCreate['recurrence_period']>>[] =
  Object.entries(periodLabels).map(([value, label]) => ({
    value: value as NonNullable<BusinessValueCreate['recurrence_period']>,
    label,
  }));
const errors = computed(() => {
  // Validate decimal text without converting it to an imprecise JavaScript number.
  const result: Record<string, string> = {};
  if (!submitted.value) return result;
  if (!form.value.name.trim()) result.name = 'Enter a benefit name.';
  if (form.value.value_type === 'QUANTITATIVE') {
    if (!/^\d{1,16}(?:\.\d{1,2})?$/.test(form.value.estimated_value))
      result.estimated_value =
        'Enter a non-negative amount with at most 16 digits and 2 decimal places.';
    if (!form.value.unit.trim()) result.unit = 'Enter a unit.';
  }
  return result;
});
const {
  deletingId,
  pendingRecord,
  deleteError,
  confirmationMessage,
  request: requestDeletion,
  cancel: cancelDeletion,
  confirm: confirmDeletion,
} = useConfirmedDeletion(
  values,
  async (id) => {
    // Removal uses the reviewed row version and updates this same saved-benefit collection.
    const value = values.value.find((item) => item.id === id);
    if (value) await deleteBusinessValue(value);
  },
  (value) => value.name,
);
const busy = computed(() => saving.value || deletingId.value !== null);

function prefill(value: BusinessValueCreate, record: BusinessValueResponse | null = null) {
  // Keep decimal strings and provenance intact through review and subsequent editing.
  editing.value = record;
  form.value = {
    ...emptyForm(),
    ...value,
    estimated_value: value.estimated_value == null ? '' : String(value.estimated_value),
    unit: value.unit ?? 'EUR',
    recurrence_period: value.recurrence_period ?? 'YEARLY',
    description: value.description ?? '',
  };
  submitted.value = false;
  saveError.value = '';
  conflict.value = false;
  notice.value = '';
  cancelDeletion();
  void nextTick(() => nameInput.value?.focus());
}
function edit(value: BusinessValueResponse) {
  void draftGuard.confirm(() => {
    applyEdit(value);
    draftGuard.markSaved();
  });
}
function applyEdit(value: BusinessValueResponse) {
  // All edits use the same form; existing AI provenance survives ordinary corrections.
  if (!props.canManage || busy.value) return;
  chosenProposal.value = null;
  prefill(value, value);
}
function choose(value: BusinessValueCreate, index: number) {
  void draftGuard.confirm(() => applyChoice(value, index));
}
function applyChoice(value: BusinessValueCreate, index: number) {
  // Selecting a proposal only fills local form state; persistence requires the footer action.
  chosenProposal.value = index;
  prefill({ ...value, source: 'AI_GENERATED' });
}
function addNew() {
  void draftGuard.confirm(() => {
    applyNew();
    draftGuard.markSaved();
  });
}
function applyNew() {
  // Leave saved benefits intact while switching from an edit or AI proposal to manual entry.
  chosenProposal.value = null;
  prefill(emptyForm());
}
async function generate() {
  // Additional requests replace transient proposals without changing saved benefits or the current form.
  if (
    !agentAvailable.value ||
    aiBusy.value ||
    busy.value ||
    !props.canManage ||
    !prompt.value.trim()
  )
    return;
  const current = ++requestId;
  controller = new AbortController();
  aiBusy.value = true;
  aiError.value = '';
  attemptedAi.value = false;
  try {
    const response = await suggestBusinessValues(
      props.useCaseId,
      { prompt: prompt.value.trim() },
      controller.signal,
    );
    if (current !== requestId) return;
    proposals.value = response.suggestions;
    chosenProposal.value = null;
    attemptedAi.value = true;
  } catch (caught) {
    if (current === requestId)
      aiError.value =
        caught instanceof Error
          ? caught.message
          : 'Suggestions could not be generated. Please try again.';
  } finally {
    if (current === requestId) aiBusy.value = false;
  }
}
async function save() {
  // Normalize hidden measurements and periods to null, following the existing API invariants.
  submitted.value = true;
  if (busy.value || !props.canManage || Object.keys(errors.value).length) {
    await nextTick();
    dialog.value?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
    return;
  }
  const payload: BusinessValueCreate = {
    name: form.value.name.trim(),
    value_type: form.value.value_type,
    category: form.value.category,
    estimated_value: form.value.value_type === 'QUANTITATIVE' ? form.value.estimated_value : null,
    unit: form.value.value_type === 'QUANTITATIVE' ? form.value.unit.trim() : null,
    frequency: form.value.frequency,
    recurrence_period: form.value.frequency === 'RECURRING' ? form.value.recurrence_period : null,
    impact: form.value.impact,
    description: form.value.description.trim() || null,
    source: form.value.source,
  };
  saving.value = true;
  saveError.value = '';
  try {
    const saved = editing.value
      ? await updateBusinessValue(editing.value, payload)
      : await createBusinessValue(props.useCaseId, payload);
    values.value = editing.value
      ? values.value.map((value) => (value.id === saved.id ? saved : value))
      : [...values.value, saved];
    proposals.value = proposals.value.filter((value) => value.name !== saved.name);
    editing.value = null;
    form.value = emptyForm();
    submitted.value = false;
    chosenProposal.value = null;
    notice.value = 'Benefit saved.';
    draftGuard.markSaved();
  } catch (caught) {
    conflict.value = caught instanceof ApiError && [404, 412].includes(caught.status);
    saveError.value =
      caught instanceof Error ? caught.message : 'Benefit could not be saved. Please try again.';
  } finally {
    saving.value = false;
  }
}
function reloadBenefits() {
  // Conflict recovery replaces the current local model only after an explicit discard decision.
  void draftGuard.confirm(() => {
    void loadLatestBenefits();
  });
}
async function loadLatestBenefits() {
  // A conflict reload shows the current saved record before the author decides how to edit it.
  if (busy.value) return;
  const identifier = editing.value?.id;
  saving.value = true;
  try {
    values.value = await listBusinessValues(props.useCaseId);
    const latest = values.value.find((value) => value.id === identifier);
    if (latest) prefill(latest, latest);
    else applyNew();
    draftGuard.markSaved();
    notice.value = 'Current benefits loaded. Review before saving.';
  } catch (caught) {
    saveError.value = caught instanceof Error ? caught.message : 'Benefits could not be reloaded.';
  } finally {
    saving.value = false;
  }
}

async function remove() {
  // Confirm deletion inline rather than stacking another dialog on the editor.
  const id = pendingRecord.value?.id;
  if (await confirmDeletion()) {
    cancelDeletion();
    if (editing.value?.id === id) addNew();
    notice.value = 'Benefit deleted.';
  }
}
function close(event?: Event) {
  // Prevent dismissal during a save; provider requests can safely be cancelled without saving anything.
  event?.preventDefault();
  if (busy.value) return;
  void requestUnsavedAction(() => {
    requestId++;
    controller?.abort();
    dialog.value?.close();
    emit('close');
  }, dialog.value ?? undefined);
}
onMounted(async () => {
  // Native modal semantics provide keyboard containment and a backdrop in every layout.
  document.body.style.overflow = 'hidden';
  dialog.value?.showModal();
  if (props.initialValue && props.canManage) edit(props.initialValue);
  await nextTick();
  if (agentAvailable.value && props.focusAi && props.canManage) promptInput.value?.focus();
  else if (props.canManage) nameInput.value?.focus();
});
onBeforeUnmount(() => {
  document.body.style.overflow = previousOverflow;
  requestId++;
  controller?.abort();
  dialog.value?.close();
});
// Unsaved manual edits, pasted prompts and transient AI proposals remain in memory until explicitly discarded.
const draftGuard = useUnsavedChanges(() => form.value, { busy: () => busy.value });
// AI proposals remain explicitly discardable even after one selected benefit was saved.
useUnsavedChanges(() => ({ prompt: prompt.value, proposals: proposals.value }), {
  busy: () => busy.value,
});
</script>

<template>
  <dialog
    ref="dialog"
    class="bv-dialog"
    aria-labelledby="business-value-dialog-title"
    @cancel="close"
  >
    <header class="bv-dialog__header">
      <h2 id="business-value-dialog-title">Business value</h2>
      <button
        type="button"
        class="bv-close"
        aria-label="Close Business value"
        :disabled="busy"
        @click="close"
      >
        <X aria-hidden="true" />
      </button>
    </header>
    <div class="bv-dialog__content">
      <section class="bv-current" aria-labelledby="bv-current-title">
        <h3 id="bv-current-title">
          <ChartNoAxesColumnIncreasing aria-hidden="true" />Current benefits ({{ values.length }})
        </h3>
        <BusinessValueTable
          v-if="values.length"
          :values="values"
          :can-manage="canManage"
          :busy="busy"
          @select="edit"
          @remove="requestDeletion"
        />
        <p v-else class="bv-muted">No benefits have been added yet.</p>
        <div
          v-if="pendingRecord"
          class="bv-confirm"
          role="group"
          aria-label="Confirm benefit deletion"
        >
          <p>{{ confirmationMessage }}</p>
          <p v-if="deleteError" class="bv-error" role="alert">{{ deleteError }}</p>
          <div>
            <button
              type="button"
              class="button button-secondary"
              :disabled="busy"
              @click="cancelDeletion"
            >
              Keep benefit</button
            ><button
              type="button"
              class="button button-danger bv-delete"
              :disabled="busy"
              @click="remove"
            >
              {{ deletingId ? 'Deleting…' : 'Delete benefit' }}
            </button>
          </div>
        </div>
      </section>
      <template v-if="canManage">
        <section class="bv-author" aria-labelledby="bv-form-title">
          <div class="bv-form-title">
            <h3 id="bv-form-title">
              <PlusCircle aria-hidden="true" />{{ editing ? 'Edit benefit' : 'Add benefit' }}
            </h3>
            <MarketplaceStatusBadge
              v-if="form.source === 'AI_GENERATED'"
              label="AI-assisted"
              tone="success"
            /><button
              v-if="editing || chosenProposal !== null"
              type="button"
              class="bv-text-button"
              :disabled="busy"
              @click="addNew"
            >
              Add a new benefit
            </button>
          </div>
          <div v-if="agentAvailable" class="bv-ai" :aria-busy="aiBusy">
            <label for="bv-ai-prompt"
              ><Sparkles aria-hidden="true" /><span class="sr-only"
                >AI suggestion prompt</span
              ></label
            >
            <textarea
              id="bv-ai-prompt"
              ref="promptInput"
              v-model="prompt"
              class="bv-control"
              rows="4"
              maxlength="4000"
              :disabled="aiBusy || busy"
            />
            <button
              type="button"
              class="button"
              :disabled="aiBusy || busy || !prompt.trim()"
              @click="generate"
            >
              <Sparkles aria-hidden="true" />{{
                aiBusy ? 'Suggesting…' : aiError ? 'Retry with AI' : 'Suggest with AI'
              }}
            </button>
            <p v-if="aiBusy" class="bv-ai__message" role="status">
              Reviewing this Use Case and its existing benefits…
            </p>
            <p v-if="aiError" class="bv-ai__message bv-error" role="alert">{{ aiError }}</p>
          </div>
          <div
            v-if="agentAvailable && proposals.length"
            class="bv-proposals"
            role="group"
            aria-label="Suggested business benefits"
          >
            <p class="bv-muted">Select a suggestion to review. Nothing is saved yet.</p>
            <button
              v-for="(proposal, index) in proposals"
              :key="index"
              type="button"
              class="bv-proposal"
              :aria-pressed="chosenProposal === index"
              :disabled="busy"
              @click="choose(proposal, index)"
            >
              <span>{{ proposal.name }}</span
              ><small
                >{{ formatBenefitEstimate(proposal) }} ·
                {{ impactLabels[proposal.impact] }} impact</small
              >
            </button>
          </div>
          <p v-else-if="attemptedAi" class="bv-muted" role="status">
            No additional distinct benefits found. Refine your prompt and try again.
          </p>
          <form id="bv-form" class="bv-form" novalidate :aria-busy="saving" @submit.prevent="save">
            <div class="bv-field">
              <label for="bv-name">Benefit name <span aria-hidden="true">*</span></label
              ><input
                id="bv-name"
                ref="nameInput"
                v-model="form.name"
                class="bv-control"
                maxlength="150"
                required
                :disabled="busy"
                :aria-invalid="errors.name ? 'true' : undefined"
                :aria-describedby="errors.name ? 'bv-name-error' : undefined"
              />
              <p v-if="errors.name" id="bv-name-error" class="bv-error" role="alert">
                {{ errors.name }}
              </p>
            </div>
            <fieldset class="bv-field bv-segments" :disabled="busy">
              <legend>Value type</legend>
              <div>
                <label
                  v-for="[value, label] in [
                    ['QUANTITATIVE', 'Quantitative'],
                    ['QUALITATIVE', 'Qualitative'],
                  ]"
                  :key="value"
                  ><input
                    v-model="form.value_type"
                    type="radio"
                    name="bv-type"
                    :value="value"
                  /><span>{{ label }}</span></label
                >
              </div>
            </fieldset>
            <AppSelect
              id="bv-category"
              v-model="form.category"
              label="Category"
              :options="categoryOptions"
              size="compact"
              :disabled="busy"
              required
            />
            <AppSelect
              id="bv-impact"
              v-model="form.impact"
              label="Impact"
              :options="impactOptions"
              size="compact"
              :disabled="busy"
              required
            />
            <template v-if="form.value_type === 'QUANTITATIVE'">
              <div class="bv-field">
                <label for="bv-estimated-value"
                  >Estimated value <span aria-hidden="true">*</span></label
                ><input
                  id="bv-estimated-value"
                  v-model="form.estimated_value"
                  class="bv-control"
                  type="text"
                  inputmode="decimal"
                  required
                  :disabled="busy"
                  :aria-invalid="errors.estimated_value ? 'true' : undefined"
                  :aria-describedby="errors.estimated_value ? 'bv-estimate-error' : undefined"
                />
                <p
                  v-if="errors.estimated_value"
                  id="bv-estimate-error"
                  class="bv-error"
                  role="alert"
                >
                  {{ errors.estimated_value }}
                </p>
              </div>
              <div class="bv-field">
                <label for="bv-unit">Unit <span aria-hidden="true">*</span></label
                ><input
                  id="bv-unit"
                  v-model="form.unit"
                  class="bv-control"
                  list="bv-units"
                  maxlength="30"
                  required
                  :disabled="busy"
                  :aria-invalid="errors.unit ? 'true' : undefined"
                  :aria-describedby="errors.unit ? 'bv-unit-error' : undefined"
                /><datalist id="bv-units">
                  <option
                    v-for="unit in ['EUR', 'USD', 'GBP', 'hours', '%']"
                    :key="unit"
                    :value="unit"
                  />
                </datalist>
                <p v-if="errors.unit" id="bv-unit-error" class="bv-error" role="alert">
                  {{ errors.unit }}
                </p>
              </div>
            </template>
            <fieldset class="bv-field bv-segments" :disabled="busy">
              <legend>Benefit frequency</legend>
              <div>
                <label
                  v-for="[value, label] in [
                    ['ONE_OFF', 'One-off'],
                    ['RECURRING', 'Recurring'],
                  ]"
                  :key="value"
                  ><input
                    v-model="form.frequency"
                    type="radio"
                    name="bv-frequency"
                    :value="value"
                  /><span>{{ label }}</span></label
                >
              </div>
            </fieldset>
            <AppSelect
              v-if="form.frequency === 'RECURRING'"
              id="bv-period"
              v-model="form.recurrence_period"
              label="Recurrence period"
              :options="periodOptions"
              size="compact"
              :disabled="busy"
              required
            />
            <div class="bv-field bv-field--full">
              <label for="bv-description">Description</label
              ><textarea
                id="bv-description"
                v-model="form.description"
                class="bv-control"
                rows="2"
                :disabled="busy"
              />
            </div>
          </form>
          <p class="bv-hint">
            <Info aria-hidden="true" />{{
              form.source === 'AI_GENERATED'
                ? 'AI suggestions are estimates. Review before saving.'
                : 'Estimates are not verified business results.'
            }}
          </p>
          <p v-if="saveError" class="bv-error" role="alert">{{ saveError }}</p>
          <button
            v-if="conflict"
            type="button"
            class="button button-secondary"
            :disabled="busy"
            @click="reloadBenefits"
          >
            Reload current benefits
          </button>
          <p v-if="notice" class="bv-success" role="status">{{ notice }}</p>
        </section>
      </template>
    </div>
    <footer class="bv-dialog__footer">
      <button type="button" class="button button-secondary" :disabled="busy" @click="close">
        {{ canManage ? 'Cancel' : 'Close' }}</button
      ><button
        v-if="canManage"
        type="submit"
        form="bv-form"
        class="button button-primary"
        :disabled="busy"
      >
        {{ saving ? 'Saving…' : editing ? 'Save changes' : 'Add benefit' }}
      </button>
    </footer>
  </dialog>
</template>

<style scoped>
.bv-dialog {
  box-sizing: border-box;
  width: min(100% - var(--space-6), 46rem);
  max-width: none;
  max-height: calc(100dvh - var(--space-6));
  overflow: hidden;
  padding: var(--space-5);
  color: var(--fg-primary);
}
.bv-dialog[open] {
  display: flex;
  flex-direction: column;
}
.bv-dialog__content {
  min-height: 0;
  overflow-y: auto;
  padding: var(--space-1);
  scroll-padding-block: var(--space-3);
}
.bv-dialog__header,
.bv-dialog__footer {
  flex-shrink: 0;
}
.bv-dialog__header,
.bv-form-title,
.bv-dialog h3,
.bv-ai label,
.bv-hint,
.bv-dialog__footer,
.bv-confirm > div {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.bv-dialog__header {
  padding-bottom: var(--space-2);
  justify-content: space-between;
  margin-bottom: var(--space-4);
}
.bv-dialog__header h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-section-heading);
}
.bv-close {
  display: inline-grid;
  place-items: center;
  padding: var(--space-1);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-secondary);
}
.bv-close:hover {
  background: var(--bg-subtle);
  color: var(--link-color);
}
.bv-close svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.bv-dialog h3 {
  margin: 0 0 var(--space-2);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-card-title);
  color: var(--fg-heading);
}
.bv-dialog h3 svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.bv-author {
  margin-top: var(--space-4);
  padding-top: var(--space-3);
  border-top: var(--border-width) solid var(--border-subtle);
}
.bv-form-title {
  margin-bottom: var(--space-3);
  flex-wrap: wrap;
}
.bv-form-title h3 {
  margin-bottom: 0;
}
.bv-text-button {
  margin-left: auto;
  padding: var(--space-1);
  border: 0;
  background: transparent;
  color: var(--link-color);
  font-size: var(--font-size-caption);
}
.bv-text-button:hover {
  text-decoration: underline;
}
.bv-ai {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-3);
  margin-bottom: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  color: var(--link-color);
}
.bv-ai label svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.bv-ai .button {
  padding-inline: var(--space-3);
}
.bv-ai .button svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.bv-ai__message {
  grid-column: 2 / -1;
  margin: 0;
  font-size: var(--font-size-caption);
}
.bv-form {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3) var(--space-4);
}
.bv-field {
  display: grid;
  min-width: 0;
  align-content: start;
  gap: var(--space-1);
}
.bv-field label,
.bv-field legend {
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
}
.bv-field label > span[aria-hidden] {
  color: var(--link-color);
}
.bv-field--full {
  grid-column: 1 / -1;
}
.bv-control {
  box-sizing: border-box;
  width: 100%;
  min-width: 0;
  min-height: var(--space-6);
  padding: var(--space-1) var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-small);
}
textarea.bv-control {
  resize: vertical;
  line-height: var(--line-height-body);
}
.bv-control[aria-invalid='true'] {
  border-color: var(--status-danger);
}
.bv-segments {
  margin: 0;
  padding: 0;
  border: 0;
}
.bv-segments legend {
  padding: 0;
  margin-bottom: var(--space-1);
}
.bv-segments > div {
  display: flex;
  min-height: var(--space-6);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  overflow: hidden;
}
.bv-segments label {
  position: relative;
  display: flex;
  flex: 1;
}
.bv-segments input {
  position: absolute;
  opacity: 0;
  width: 100%;
  height: 100%;
  margin: 0;
}
.bv-segments span {
  display: flex;
  align-items: center;
  justify-content: center;
  flex: 1;
  padding: var(--space-1);
  font-size: var(--font-size-caption);
  font-weight: normal;
  background: var(--bg-canvas);
  color: var(--fg-primary);
}
.bv-segments input:checked + span {
  background: var(--action-bg);
  color: var(--action-text);
}
.bv-segments input:focus-visible + span {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: calc(-1 * var(--focus-width));
}
.bv-segments input:disabled + span {
  opacity: var(--disabled-opacity);
}
.bv-hint {
  margin: var(--space-2) 0 0;
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
}
.bv-hint svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  flex-shrink: 0;
}
.bv-dialog__footer {
  padding-top: var(--space-3);
  border-top: var(--border-width) solid var(--border-subtle);
  background: var(--bg-surface);
  justify-content: flex-end;
  margin-top: var(--space-4);
}
.bv-dialog .button {
  min-height: var(--space-6);
  padding-block: var(--space-1);
}
.bv-error {
  margin: var(--space-1) 0;
  color: var(--status-danger);
  font-size: var(--font-size-caption);
}
.bv-muted {
  margin: var(--space-2) 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.bv-success {
  color: var(--status-success);
  font-size: var(--font-size-small);
}
.bv-confirm {
  padding: var(--space-3);
  margin-top: var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.bv-confirm p {
  margin: 0 0 var(--space-2);
  font-size: var(--font-size-small);
}
.bv-confirm > div {
  justify-content: flex-end;
}
.bv-delete {
  /* Confirm destructive changes with the dedicated filled-action palette. */
  background: var(--action-danger-bg);
  color: var(--action-text);
}
.bv-delete:hover {
  background: var(--action-danger-bg-hover);
}
.bv-proposals {
  display: grid;
  gap: var(--space-1);
  margin-bottom: var(--space-3);
}
.bv-proposal {
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  min-height: var(--space-7);
  display: grid;
  gap: var(--space-1);
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-primary);
  text-align: left;
  font-size: var(--font-size-small);
}
.bv-proposal:hover,
.bv-proposal[aria-pressed='true'] {
  background: var(--bg-subtle);
  border-color: var(--border-hover);
}
.bv-proposal small {
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
@media (max-width: 600px) {
  .bv-proposal {
    grid-template-columns: minmax(0, 1fr);
  }
  .bv-dialog {
    width: calc(100% - var(--space-4));
    max-height: calc(100dvh - var(--space-4));
    padding: var(--space-4);
  }
  .bv-form {
    grid-template-columns: minmax(0, 1fr);
  }
  .bv-ai {
    grid-template-columns: auto minmax(0, 1fr);
  }
  .bv-ai .button {
    grid-column: 2;
    justify-self: end;
  }
  .bv-ai__message {
    grid-column: 1 / -1;
  }
}
</style>

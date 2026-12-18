<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import ContributionNotice from '../shared/ContributionNotice.vue';
import EvidenceImage from './EvidenceImage.vue';
import './forms.css';
import { computed, nextTick, ref } from 'vue';
import { CircleCheck, CircleX, ExternalLink, FileText, Upload, X } from '@lucide/vue';
import { ApiError } from '../../services/auth';
import { completeIssueVerification } from '../../services/dataIssues';
import type { CompleteVerificationCommand } from '../../services/generated/complete_verification_command';
import type { IssueDetail } from '../../services/generated/issue_detail';
import type { ActionRead } from '../../services/generated/action_read';
import AppSelect, { type AppSelectOption } from '../shared/AppSelect.vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';

const props = defineProps<{
  issue: IssueDetail;
  actions: ActionRead[];
  people: Record<number, string>;
  actionsUnavailable?: boolean;
  formatDate: (value: string | null | undefined) => string;
}>();
const emit = defineEmits<{ close: []; completed: [issue: IssueDetail] }>();
const reviewedVersion = props.issue.version;
const saving = ref(false);
const conflict = ref(false);
const requestError = ref('');
const errorElement = ref<HTMLParagraphElement | null>(null);
const description =
  'Confirm that the remediation resolved the issue and meets the agreed acceptance criteria.';
const result = ref('passed');
const method = ref('DATA_QUALITY_CHECK');
const notes = ref('');
const resolutionSummary = ref('');
const resolutionError = ref('');
const comments = ref('');
const submitted = ref(false);
const form = ref<HTMLFormElement | null>(null);
const files = ref<File[]>([]);
const fileInput = ref<HTMLInputElement | null>(null);
const uploadButton = ref<HTMLButtonElement | null>(null);
const fileList = ref<HTMLUListElement | null>(null);
const fileError = ref('');
const dragging = ref(false);
const resultOptions: AppSelectOption<string>[] = [
  { value: 'passed', label: 'Passed', icon: CircleCheck },
  { value: 'failed', label: 'Failed', icon: CircleX },
];
const methods = [
  { value: 'DATA_QUALITY_CHECK', label: 'Data quality check' },
  { value: 'DATA_COMPARISON', label: 'Data comparison' },
  { value: 'MANUAL_VALIDATION', label: 'Manual validation' },
  { value: 'BUSINESS_VALIDATION', label: 'Business validation' },
  { value: 'TECHNICAL_VALIDATION', label: 'Technical validation' },
  { value: 'OTHER', label: 'Other' },
] satisfies AppSelectOption<CompleteVerificationCommand['verification_method']>[];
const primaryLabel = computed(() =>
  result.value === 'failed' ? 'Return to remediation' : 'Verify and resolve',
);
const errors = computed(() => {
  const fields = new Map<string, string>();
  if (result.value === 'passed' && !resolutionSummary.value.trim())
    fields.set('resolution-summary', 'Describe what was actually done to resolve the issue.');
  else if (result.value === 'passed' && resolutionSummary.value.length > 10000)
    fields.set('resolution-summary', 'Use at most 10,000 characters.');
  if (!resultOptions.some((option) => option.value === result.value))
    fields.set('verification-result', 'Choose a verification result.');
  if (!methods.some((option) => option.value === method.value))
    fields.set('verification-method', 'Choose a verification method.');
  if (!notes.value.trim())
    fields.set(
      'verification-notes',
      result.value === 'failed'
        ? 'Explain why verification failed and what remains unresolved.'
        : 'Describe what was validated and the result.',
    );
  else if (notes.value.length > 1000)
    fields.set('verification-notes', 'Use at most 1,000 characters.');
  if (comments.value.length > 1000)
    fields.set('verification-comments', 'Use at most 1,000 characters.');
  return fields;
});
const summary = computed(() => [
  { label: 'Issue ID', value: props.issue.reference },
  { label: 'Type', value: humanize(props.issue.category ?? 'Not classified') },
  { label: 'Data domain', value: props.issue.data_domain.name },
  {
    label: 'Affected entity',
    value: props.issue.primary_subject?.name ?? 'Not set',
  },
  { label: 'Severity', value: humanize(props.issue.severity), severity: true },
  { label: 'Priority', value: humanize(props.issue.priority) },
  {
    label: 'Responsible owner',
    value: props.issue.owner
      ? (props.people[props.issue.owner.id] ?? props.issue.owner.name)
      : 'Unassigned',
  },
  { label: 'Target resolution date', value: props.formatDate(props.issue.target_at) },
]);

function humanize(value: string): string {
  if (value === 'TODO') return 'To do';
  return value
    .toLowerCase()
    .replace(/_/g, ' ')
    .replace(/^./, (letter) => letter.toUpperCase());
}
function errorFor(id: string): string {
  if (id === 'resolution-summary' && resolutionError.value) return resolutionError.value;
  return submitted.value ? (errors.value.get(id) ?? '') : '';
}
function close() {
  if (!saving.value) emit('close');
}
async function complete() {
  // Save the reviewed outcome and optional evidence in a single version-checked command.
  if (saving.value || conflict.value) return;
  submitted.value = true;
  const selectedMethod = methods.find((option) => option.value === method.value);
  if (errors.value.size || !selectedMethod) {
    await nextTick();
    const first = errors.value.keys().next().value;
    form.value?.querySelector<HTMLElement>(`[id="${first}"]`)?.focus();
    return;
  }
  saving.value = true;
  requestError.value = '';
  resolutionError.value = '';
  try {
    if (!(await contributions.check())) return;
    const updated = await completeIssueVerification(
      props.issue.id,
      {
        expected_version: reviewedVersion,
        verification_result: result.value === 'failed' ? 'FAILED' : 'PASSED',
        verification_method: selectedMethod.value,
        verification_notes: notes.value.trim(),
        verification_comments: comments.value.trim() || null,
        ...(result.value === 'passed'
          ? { resolution_summary: resolutionSummary.value.trim() }
          : {}),
      },
      files.value,
    );
    emit('completed', updated);
  } catch (caught) {
    if (
      caught instanceof ApiError &&
      caught.status === 422 &&
      /resolution summary/i.test(caught.message)
    )
      resolutionError.value = caught.message;
    conflict.value = caught instanceof ApiError && caught.status === 409;
    requestError.value = conflict.value
      ? 'This issue changed while you were verifying it. Cancel and reload the page before trying again.'
      : caught instanceof Error
        ? caught.message
        : 'Verification could not be completed. Your entries are kept; please try again.';
  } finally {
    saving.value = false;
    if (requestError.value) {
      await nextTick();
      errorElement.value?.focus();
    }
  }
}
function addFiles(selected: File[]) {
  // Match private evidence storage limits before sending the reviewed files.
  if (saving.value || conflict.value) return;
  fileError.value = '';
  for (const file of selected) {
    if (files.value.length >= 5) {
      fileError.value = 'Choose at most 5 verification evidence files.';
    } else if (
      !/\.(pdf|xlsx|csv|png|jpe?g)$/i.test(file.name) ||
      file.name.length > 255 ||
      /[/\\\0\r\n]/.test(file.name)
    ) {
      fileError.value =
        'Choose PDF, XLSX, CSV, PNG or JPG files. Unsupported files were not added.';
    } else if (file.size === 0) {
      fileError.value = 'Verification evidence files cannot be empty.';
    } else if (file.size > 10 * 1024 * 1024) {
      fileError.value = 'Each file must be at most 10 MB. Oversized files were not added.';
    } else if (files.value.reduce((sum, item) => sum + item.size, file.size) > 20 * 1024 * 1024) {
      fileError.value = 'Verification evidence must be at most 20 MB in total.';
    } else files.value.push(file);
  }
}
function selectedFiles(event: Event) {
  const input = event.target as HTMLInputElement;
  addFiles(Array.from(input.files ?? []));
  input.value = '';
}
function dropFiles(event: DragEvent) {
  dragging.value = false;
  addFiles(Array.from(event.dataTransfer?.files ?? []));
}
async function removeFile(index: number) {
  if (saving.value || conflict.value) return;
  files.value.splice(index, 1);
  await nextTick();
  const next = fileList.value?.querySelectorAll<HTMLButtonElement>('button[aria-label^="Remove "]')[
    Math.min(index, files.value.length - 1)
  ];
  (next ?? uploadButton.value)?.focus();
}
function closeOnEscape(event: KeyboardEvent) {
  // A select consumes Escape before the surrounding dialog discards the draft.
  if (!event.defaultPrevented) {
    event.preventDefault();
    close();
  }
}
// Lifecycle forms retain their entered draft when Quality & remediation becomes restricted.
const contributions = useContributionAccess('data_issue', () => ({
  domainId: props.issue.data_domain.id,
}));
</script>

<template>
  <MarketplaceDialog
    class="verification-dialog subtle-control-focus"
    title="Verify resolution"
    :description="description"
    :busy="saving"
    aria-modal="true"
    @close="close"
    @keydown.esc="closeOnEscape"
  >
    <template #heading="{ titleId }">
      <div class="verification-heading">
        <span class="verification-icon"><CircleCheck :size="28" aria-hidden="true" /></span>
        <div>
          <h2 :id="titleId">Verify resolution</h2>
          <p :id="`${titleId}-description`">{{ description }}</p>
        </div>
      </div>
    </template>
    <div class="verification-content">
      <ContributionNotice :message="contributions.message.value" />
      <form
        id="verification-form"
        ref="form"
        class="verification-form"
        novalidate
        @submit.prevent="complete"
      >
        <section class="verification-section">
          <label class="tag-field" for="resolution-summary">
            <span
              >Resolution summary
              <span v-if="result === 'passed'" class="verification-required">*</span
              ><span v-else class="verification-optional"> (required only for Passed)</span></span
            >
            <small id="resolution-summary-help"
              >Describe what was actually done to resolve the issue, including relevant process
              changes, technical corrections or controls introduced.</small
            >
            <textarea
              id="resolution-summary"
              v-model="resolutionSummary"
              rows="4"
              maxlength="10000"
              placeholder="Summarize the implemented resolution..."
              :required="result === 'passed'"
              :aria-required="result === 'passed'"
              :disabled="saving || conflict"
              :aria-invalid="!!errorFor('resolution-summary')"
              aria-describedby="resolution-summary-help resolution-summary-count resolution-summary-error"
              @input="resolutionError = ''"
            />
          </label>
          <div id="resolution-summary-count" class="verification-counter">
            {{ resolutionSummary.length }}/10000
          </div>
          <p
            v-if="errorFor('resolution-summary')"
            id="resolution-summary-error"
            class="tag-error"
            role="alert"
          >
            {{ errorFor('resolution-summary') }}
          </p>
        </section>
        <div class="verification-grid">
          <AppSelect
            id="verification-result"
            v-model="result"
            label="Verification result"
            :options="resultOptions"
            :error="errorFor('verification-result')"
            size="compact"
            :disabled="saving || conflict"
            required
          />
          <AppSelect
            id="verification-method"
            v-model="method"
            label="Verification method"
            :options="methods"
            :error="errorFor('verification-method')"
            size="compact"
            :disabled="saving || conflict"
            required
          />
        </div>
        <section class="verification-section">
          <label class="tag-field" for="verification-notes">
            <span>Verification notes <span class="verification-required">*</span></span>
            <small>Describe what was validated, how it was validated and the result.</small>
            <textarea
              id="verification-notes"
              v-model="notes"
              rows="4"
              maxlength="1000"
              required
              autofocus
              :disabled="saving || conflict"
              :aria-invalid="!!errorFor('verification-notes')"
              aria-describedby="verification-notes-count verification-notes-error"
            />
          </label>
          <div id="verification-notes-count" class="verification-counter">
            {{ notes.length }}/1000
          </div>
          <p
            v-if="errorFor('verification-notes')"
            id="verification-notes-error"
            class="tag-error"
            role="alert"
          >
            {{ errorFor('verification-notes') }}
          </p>
        </section>
        <section class="verification-section" aria-labelledby="verification-evidence-title">
          <h3 id="verification-evidence-title">Verification evidence</h3>
          <p class="verification-helper">
            Add files or links to support the verification result (optional).
          </p>
          <button
            ref="uploadButton"
            type="button"
            :disabled="saving || conflict"
            class="verification-dropzone"
            :class="{ 'is-dragging': dragging }"
            aria-describedby="verification-file-support verification-file-error"
            @click="fileInput?.click()"
            @dragover.prevent="dragging = true"
            @dragleave.prevent="dragging = false"
            @drop.prevent="dropFiles"
          >
            <Upload :size="24" aria-hidden="true" />
            <span
              >Drag and drop files here, or click to upload
              <small id="verification-file-support"
                >Supports: PDF, XLSX, CSV, PNG, JPG (10 MB per file; 5 files, 20 MB total)</small
              >
            </span>
          </button>
          <input
            ref="fileInput"
            type="file"
            accept=".pdf,.xlsx,.csv,.png,.jpg,.jpeg"
            multiple
            :disabled="saving || conflict"
            hidden
            aria-label="Select verification evidence files"
            @change="selectedFiles"
          />
          <p v-if="fileError" id="verification-file-error" class="tag-error" role="alert">
            {{ fileError }}
          </p>
          <ul v-if="files.length" ref="fileList" class="verification-files">
            <li v-for="(file, index) in files" :key="index">
              <EvidenceImage :filename="file.name" :file="file" compact />
              <FileText v-if="!/\.(png|jpe?g)$/i.test(file.name)" :size="20" aria-hidden="true" />
              <span
                >{{ file.name }}<small>{{ Math.ceil(file.size / 1024) }} KB</small></span
              >
              <button
                type="button"
                :disabled="saving || conflict"
                class="tag-icon-button"
                :aria-label="`Remove ${file.name}`"
                @click="removeFile(index)"
              >
                <X :size="16" aria-hidden="true" />
              </button>
            </li>
          </ul>
        </section>
        <section class="verification-section verification-comments">
          <label class="tag-field" for="verification-comments">
            <span>Additional comments <span class="verification-optional">(optional)</span></span>
            <small>Add any additional context for the verification.</small>
            <textarea
              id="verification-comments"
              v-model="comments"
              rows="2"
              maxlength="1000"
              :disabled="saving || conflict"
              placeholder="Enter additional comments..."
              :aria-invalid="!!errorFor('verification-comments')"
              aria-describedby="verification-comments-count verification-comments-error"
            />
          </label>
          <div id="verification-comments-count" class="verification-counter">
            {{ comments.length }}/1000
          </div>
          <p
            v-if="errorFor('verification-comments')"
            id="verification-comments-error"
            class="tag-error"
            role="alert"
          >
            {{ errorFor('verification-comments') }}
          </p>
        </section>
      </form>
      <aside class="verification-sidebar" aria-label="Verification context">
        <section class="verification-card">
          <h3>Issue summary</h3>
          <dl>
            <div v-for="item in summary" :key="item.label">
              <dt>{{ item.label }}</dt>
              <dd>
                <span
                  :class="{ 'verification-severity': item.severity }"
                  :data-severity="item.severity ? issue.severity : undefined"
                  >{{ item.value }}</span
                >
              </dd>
            </div>
          </dl>
          <button type="button" class="verification-details" :disabled="saving" @click="close">
            View full issue details <ExternalLink :size="13" aria-hidden="true" />
          </button>
        </section>
        <section class="verification-card">
          <h3>Acceptance criteria</h3>
          <p>{{ issue.acceptance_criteria || 'Not recorded.' }}</p>
        </section>
        <section class="verification-card">
          <h3>
            Remediation actions<span v-if="!actionsUnavailable"> ({{ actions.length }})</span>
          </h3>
          <p v-if="actionsUnavailable">
            Remediation actions are unavailable. Reload the issue to review them.
          </p>
          <p v-else-if="!actions.length">No remediation actions.</p>
          <ul v-else class="verification-actions">
            <li v-for="action in actions" :key="action.id">
              <CircleCheck
                v-if="action.status === 'DONE'"
                :size="20"
                class="verification-completed"
                aria-hidden="true"
              />
              <span v-else class="verification-action-marker" aria-hidden="true">—</span>
              <div>
                <span>{{ action.title }}</span>
                <small
                  >{{ humanize(action.status)
                  }}<template v-if="action.completed_at">
                    · Completed {{ formatDate(action.completed_at) }}</template
                  ><template v-else-if="action.target_at">
                    · Target {{ formatDate(action.target_at) }}</template
                  ></small
                >
              </div>
            </li>
          </ul>
        </section>
        <section class="verification-card">
          <h3>Expected outcome</h3>
          <p>{{ issue.expected_state || 'Not recorded.' }}</p>
        </section>
      </aside>
    </div>
    <p v-if="requestError" ref="errorElement" class="tag-error" role="alert" tabindex="-1">
      {{ requestError }}
    </p>
    <template #footer>
      <button type="button" class="tag-button" :disabled="saving" @click="close">Cancel</button>
      <button
        type="submit"
        form="verification-form"
        class="tag-button verification-primary"
        :disabled="!contributions.allowed.value || saving || conflict"
      >
        {{ saving ? 'Saving…' : primaryLabel }}
      </button>
    </template>
  </MarketplaceDialog>
</template>

<style scoped>
.verification-dialog {
  width: min(calc(var(--tag-management-width) + var(--space-8)), calc(100vw - var(--space-8)));
  max-width: none;
  max-height: calc(100dvh - var(--space-8));
  box-shadow: var(--typeahead-shadow);
}
.verification-dialog[open] {
  display: flex;
  flex-direction: column;
}
.verification-dialog :deep(.tag-dialog__heading) {
  flex: none;
  padding: var(--space-4) var(--space-5);
}
.verification-dialog :deep(.tag-dialog__body) {
  display: block;
  padding: 0;
}
.verification-dialog :deep(.tag-dialog__footer) {
  flex: none;
  justify-content: space-between;
}
.verification-heading {
  display: flex;
  align-items: flex-start;
  gap: var(--space-4);
  min-width: 0;
}
.verification-icon {
  display: grid;
  flex: none;
  place-items: center;
  width: calc(var(--space-8) + var(--space-2));
  height: calc(var(--space-8) + var(--space-2));
  border-radius: var(--radius-card);
  background: var(--entity-data-domain-background);
  color: var(--entity-data-domain-color);
}
.verification-heading h2 {
  margin: 0 0 var(--space-1);
}
.verification-heading p {
  margin: 0;
}
.verification-content {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(260px, 1fr);
}
.verification-form {
  min-width: 0;
  padding: var(--space-4) var(--space-5) var(--space-3);
}
.verification-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-4);
  align-items: start;
}
.verification-section {
  margin-top: var(--space-5);
}
.verification-form .tag-field,
.verification-form h3,
.verification-card h3,
.verification-form :deep(.app-select__label) {
  color: var(--fg-heading);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-heading);
}
.verification-form .tag-field,
.verification-form :deep(.app-select) {
  gap: var(--space-1);
}
.verification-form :deep(.app-select__trigger) {
  height: calc(var(--form-select-height) - var(--space-2));
  font-size: var(--font-size-caption);
}
.verification-form h3,
.verification-card h3 {
  margin: 0 0 var(--space-1);
}
.verification-form small,
.verification-helper,
.verification-optional {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-weight: 400;
  line-height: var(--line-height-body);
}
.verification-helper {
  margin: 0 0 var(--space-2);
}
.verification-form textarea {
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
.verification-required {
  color: var(--status-danger);
}
.verification-counter {
  margin-top: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  text-align: right;
}
.verification-comments {
  padding-top: var(--space-5);
  border-top: var(--border-width) solid var(--border-subtle);
}
.verification-dropzone {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-4);
  width: 100%;
  min-height: calc(var(--space-8) + var(--space-2));
  padding: var(--space-2);
  border: var(--border-width) dashed var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  color: var(--fg-heading);
  font: inherit;
  font-size: var(--font-size-caption);
  cursor: pointer;
}
.verification-dropzone:hover,
.verification-dropzone.is-dragging {
  border-color: var(--entity-data-domain-color);
  background: var(--entity-data-domain-background);
}
.verification-dropzone small,
.verification-files small {
  display: block;
}
.verification-files {
  display: grid;
  gap: var(--space-2);
  margin: var(--space-2) 0 0;
  padding: 0;
  list-style: none;
}
.verification-files li {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2);
  border: var(--border-width) solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  font-size: var(--font-size-caption);
}
.verification-files li > span {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}
.verification-sidebar {
  min-width: 0;
  padding: 0 var(--space-3) var(--space-4);
  border-left: var(--border-width) solid var(--border-subtle);
}
.verification-card {
  margin-bottom: var(--space-2);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
  overflow-wrap: anywhere;
}
.verification-card p {
  margin: var(--space-2) 0 0;
  white-space: pre-wrap;
}
.verification-card dl {
  display: grid;
  gap: var(--space-1);
  margin: var(--space-3) 0;
}
.verification-card dl > div {
  display: grid;
  grid-template-columns: minmax(0, 0.9fr) minmax(0, 1.1fr);
  gap: var(--space-2);
}
.verification-card dt,
.verification-actions small {
  color: var(--fg-secondary);
}
.verification-card dd {
  margin: 0;
}
.verification-severity {
  display: inline-flex;
  padding: var(--space-1) var(--space-3);
  border-radius: var(--radius-pill);
  background: var(--entity-data-domain-background);
  color: var(--entity-data-domain-color);
}
.verification-severity[data-severity='high'],
.verification-severity[data-severity='critical'] {
  background: var(--status-danger-bg);
  color: var(--status-danger);
}
.verification-details {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--link-color);
  font: inherit;
  text-align: left;
  text-decoration: underline;
  cursor: pointer;
}
.verification-actions {
  margin: var(--space-2) 0 0;
  padding: 0;
  list-style: none;
}
.verification-actions li {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding-block: var(--space-3);
}
.verification-actions li + li {
  border-top: var(--border-width) solid var(--border-subtle);
}
.verification-actions small {
  display: block;
  margin-top: var(--space-1);
}
.verification-completed {
  flex: none;
  color: var(--entity-data-domain-color);
}
.verification-action-marker {
  color: var(--fg-secondary);
}
.verification-primary {
  border-color: transparent;
  background: color-mix(in srgb, var(--entity-data-domain-primary) 80%, var(--workspace-navy));
  color: var(--neutral-000);
}
.verification-primary:hover:not(:disabled) {
  background: color-mix(in srgb, var(--entity-data-domain-primary) 70%, var(--workspace-navy));
  color: var(--neutral-000);
}
@media (max-width: 800px) {
  .verification-content {
    grid-template-columns: minmax(0, 1fr);
  }
  .verification-sidebar {
    padding: var(--space-4);
    border-top: var(--border-width) solid var(--border-subtle);
    border-left: 0;
  }
}
@media (max-width: 680px) {
  .verification-dialog {
    width: calc(100vw - var(--space-5));
    max-height: calc(100dvh - var(--space-5));
  }
  .verification-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .verification-form,
  .verification-dialog :deep(.tag-dialog__heading) {
    padding: var(--space-4);
  }
  .verification-dialog :deep(.tag-dialog__footer) {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  }
}
</style>

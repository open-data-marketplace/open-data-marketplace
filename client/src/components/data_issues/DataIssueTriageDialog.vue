<script setup lang="ts">
import { useContributionDomainOptions } from '../../composables/useContributionDomainOptions';
import { useContributionAccess } from '../../composables/useContributionAccess';
import ContributionNotice from '../shared/ContributionNotice.vue';
import EvidenceImage from './EvidenceImage.vue';
import './forms.css';
import { computed, nextTick, reactive, ref } from 'vue';
import { ClipboardCheck, ExternalLink, Info, Lightbulb, Upload, X } from '@lucide/vue';
import type { IssueDetail } from '../../services/generated/issue_detail';
import type { CompleteTriageCommand } from '../../services/generated/complete_triage_command';
import {
  completeIssueTriage,
  getIssues,
  getIssueAssignmentCandidates,
} from '../../services/dataIssues';
import { ApiError } from '../../services/auth';
import AppSelect, { type AppSelectOption } from '../shared/AppSelect.vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';

const props = defineProps<{ issue: IssueDetail; suggestedPerson: string }>();
const emit = defineEmits<{ close: []; completed: [issue: IssueDetail] }>();
const saving = ref(false);
const saveError = ref('');
const conflict = ref(false);

const initialEntity =
  props.issue.primary_subject?.subject_type !== 'data_domain' && props.issue.primary_subject
    ? props.issue.primary_subject
    : (props.issue.subjects.find((subject) => subject.subject_type !== 'data_domain') ??
      props.issue.primary_subject);
// The reviewed version stays fixed until completion succeeds or the user discards the draft.
const draft = reactive({
  quality: props.issue.category && props.issue.category !== 'QUALITY' ? 'no' : 'yes',
  otherType: props.issue.non_quality_issue_type ?? '',
  issueType: props.issue.quality_dimension ?? '',
  newIssue: props.issue.related_issue_id ? 'no' : 'yes',
  relatedIssue: props.issue.related_issue_id ? String(props.issue.related_issue_id) : '',
  description: props.issue.description,
  affectedDomain: String(props.issue.data_domain.id),
  entity: initialEntity ? `${initialEntity.subject_type}:${initialEntity.subject_id}` : '',
  observed: props.issue.observed_outcome ?? props.issue.description,
  expected: props.issue.expected_state ?? '',
  impact: props.issue.business_impact ?? '',
  severity: props.issue.severity.toLowerCase(),
  responsibleDomain: String(props.issue.data_domain.id),
  person: props.issue.suggested_assignee_id ? String(props.issue.suggested_assignee_id) : '',
});
const submitted = ref(false);
const files = ref<File[]>([]);
const fileError = ref('');
const dragging = ref(false);
const fileInput = ref<HTMLInputElement | null>(null);
const uploadButton = ref<HTMLButtonElement | null>(null);
const fileList = ref<HTMLUListElement | null>(null);
const yesNo = [
  { value: 'yes', label: 'Yes' },
  { value: 'no', label: 'No' },
];
const newIssueOptions = [
  { value: 'yes', label: 'Yes, new issue' },
  { value: 'no', label: 'No, related to an existing issue' },
];
const qualityTypes = [
  { value: 'COMPLETENESS', label: 'Data completeness' },
  { value: 'ACCURACY', label: 'Data accuracy' },
  { value: 'CONSISTENCY', label: 'Data consistency' },
  { value: 'VALIDITY', label: 'Data validity' },
  { value: 'TIMELINESS', label: 'Data timeliness' },
  { value: 'UNIQUENESS', label: 'Data uniqueness' },
  { value: 'INTEGRITY', label: 'Data integrity' },
  { value: 'AVAILABILITY', label: 'Data availability' },
  { value: 'OTHER', label: 'Other' },
] satisfies AppSelectOption<CompleteTriageCommand['quality_dimension']>[];
const otherTypes = [
  { value: 'BUSINESS_TERM', label: 'Business term problem', category: 'SEMANTICS' },
  { value: 'DATA_ASSET', label: 'Data asset problem', category: 'COVERAGE' },
  { value: 'DATA_PRODUCT', label: 'Data product problem', category: 'PRODUCT_CONTRACT' },
  { value: 'DATA_USE', label: 'Data use problem', category: 'PRODUCT_CONTRACT' },
  { value: 'METADATA', label: 'Metadata problem', category: 'GOVERNANCE' },
  { value: 'OWNERSHIP', label: 'Ownership problem', category: 'GOVERNANCE' },
  { value: 'ACCESS', label: 'Access problem', category: 'ACCESS' },
  { value: 'OTHER', label: 'Other', category: 'GOVERNANCE' },
] satisfies (AppSelectOption<NonNullable<CompleteTriageCommand['non_quality_issue_type']>> & {
  category: CompleteTriageCommand['category'];
})[];
const relatedIssues = computed<AppSelectOption<string>[]>(() =>
  props.issue.related_issue_id
    ? [
        {
          value: String(props.issue.related_issue_id),
          label: `Issue #${props.issue.related_issue_id}`,
        },
      ]
    : [],
);
async function searchRelatedIssues(query: string, signal?: AbortSignal) {
  // Only actual issues visible to the reviewer can become related records.
  const page = await getIssues({ search: query, limit: 25, signal });
  return page.items
    .filter((issue) => issue.id !== props.issue.id)
    .map((issue) => ({
      value: String(issue.id),
      label: `${issue.reference} — ${issue.title}`,
    }));
}
async function searchPeople(query: string, signal?: AbortSignal) {
  const people = await getIssueAssignmentCandidates(Number(draft.responsibleDomain), query, signal);
  return people.map((person) => ({ value: String(person.id), label: person.name }));
}
const severities = [
  { value: 'low', label: 'Low' },
  { value: 'medium', label: 'Medium' },
  { value: 'high', label: 'High' },
  { value: 'critical', label: 'Critical' },
] satisfies AppSelectOption<CompleteTriageCommand['severity']>[];
const textFields = [
  { key: 'description', label: 'Brief description of the issue', full: true },
  { key: 'observed', label: 'Observed outcome', full: false },
  { key: 'expected', label: 'Expected outcome', full: false },
  { key: 'impact', label: 'Business impact', full: true },
] as const;
const allDomainOptions = computed<AppSelectOption<string>[]>(() => [
  { value: String(props.issue.data_domain.id), label: props.issue.data_domain.name },
  ...props.issue.subjects
    .filter(
      (subject) =>
        subject.subject_type === 'data_domain' && subject.subject_id !== props.issue.data_domain.id,
    )
    .map((subject) => ({ value: String(subject.subject_id), label: subject.name })),
]);
const entityOptions = computed<AppSelectOption<string>[]>(() => {
  const subjects = [
    ...(props.issue.primary_subject ? [props.issue.primary_subject] : []),
    ...props.issue.subjects,
  ];
  return [
    ...new Map(
      subjects.map((subject) => [
        `${subject.subject_type}:${subject.subject_id}`,
        { value: `${subject.subject_type}:${subject.subject_id}`, label: subject.name },
      ]),
    ).values(),
  ];
});
const personOptions = computed<AppSelectOption<string>[]>(() => [
  { value: '', label: 'No suggestion' },
  ...(props.issue.suggested_assignee_id
    ? [{ value: String(props.issue.suggested_assignee_id), label: props.suggestedPerson }]
    : []),
]);
const summaryType = computed(() =>
  props.issue.category
    ? props.issue.category
        .toLowerCase()
        .replace(/_/g, ' ')
        .replace(/^./, (c) => c.toUpperCase())
    : 'Unclassified',
);
const created = computed(() =>
  new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(
    new Date(props.issue.created_at),
  ),
);
const currentSeverity = computed(
  () => severities.find((option) => option.value === props.issue.severity.toLowerCase())?.label,
);
const invalidFields = computed(() => {
  const missing: string[] = [
    ...textFields
      .filter(({ key }) => !draft[key].trim() || draft[key].length > 500)
      .map(({ key }) => key),
    ...(['issueType', 'affectedDomain', 'entity', 'responsibleDomain', 'severity'] as const).filter(
      (key) => !draft[key],
    ),
  ];
  if (draft.quality === 'no' && !draft.otherType) missing.push('otherType');
  if (draft.newIssue === 'no' && !draft.relatedIssue) missing.push('relatedIssue');
  return new Set<string>(missing);
});
function fieldError(key: string): string {
  return submitted.value && invalidFields.value.has(key)
    ? 'Complete this field (maximum 500 characters for text).'
    : '';
}
async function complete() {
  if (saving.value || conflict.value) return;
  submitted.value = true;
  if (invalidFields.value.size) return;
  const dimension = qualityTypes.find((option) => option.value === draft.issueType);
  const other = otherTypes.find((option) => option.value === draft.otherType);
  const severity = severities.find((option) => option.value === draft.severity);
  const subject = [props.issue.primary_subject, ...props.issue.subjects].find(
    (subject) => subject && `${subject.subject_type}:${subject.subject_id}` === draft.entity,
  );
  if (!dimension || !severity || !subject || (draft.quality === 'no' && !other)) {
    saveError.value = 'Review the classification, severity and affected entity.';
    return;
  }
  saving.value = true;
  saveError.value = '';
  try {
    if (!(await contributions.check())) return;
    const result = await completeIssueTriage(
      props.issue.id,
      {
        expected_version: props.issue.version,
        category: draft.quality === 'yes' ? 'QUALITY' : other!.category,
        quality_dimension: dimension.value,
        non_quality_issue_type: draft.quality === 'no' ? other!.value : null,
        related_issue_id: draft.newIssue === 'no' ? Number(draft.relatedIssue) : null,
        description: draft.description,
        observed_outcome: draft.observed,
        expected_state: draft.expected,
        business_impact: draft.impact,
        severity: severity.value,
        data_domain_id: Number(draft.responsibleDomain),
        affected_data_domain_id: Number(draft.affectedDomain),
        affected_subject: {
          subject_type:
            subject.subject_type as CompleteTriageCommand['affected_subject']['subject_type'],
          subject_id: subject.subject_id,
          role: 'AFFECTED',
        },
        suggested_assignee_id: draft.person ? Number(draft.person) : null,
      },
      files.value,
    );
    emit('completed', result);
  } catch (error) {
    conflict.value = error instanceof ApiError && error.status === 409;
    saveError.value = conflict.value
      ? 'This issue changed while you were reviewing it. Discard changes and reload the page before trying again.'
      : error instanceof Error
        ? error.message
        : 'Triage could not be saved. Your entries are kept.';
  } finally {
    saving.value = false;
  }
}
function discard() {
  if (!saving.value) emit('close');
}
function closeOnEscape(event: KeyboardEvent) {
  // An open picker consumes Escape first; otherwise discard this local preview.
  if (event.defaultPrevented) return;
  event.preventDefault();
  discard();
}
function addFiles(selected: File[]) {
  // Selecting files never uploads them; only Complete retains evidence on the server.
  fileError.value = '';
  for (const file of selected) {
    if (!/\.(pdf|xlsx|csv|png|jpe?g)$/i.test(file.name)) {
      fileError.value =
        'Choose PDF, XLSX, CSV, PNG or JPG files. Unsupported files were not added.';
    } else if (
      !file.size ||
      file.size > 10 * 1024 * 1024 ||
      files.value.length >= 5 ||
      files.value.reduce((sum, item) => sum + item.size, 0) + file.size > 20 * 1024 * 1024
    ) {
      fileError.value = 'Choose up to 5 non-empty files, at most 10 MB each and 20 MB in total.';
    } else files.value.push(file);
  }
}
async function removeFile(index: number) {
  // Keep keyboard users at the next attachment or the picker after removing evidence.
  files.value.splice(index, 1);
  await nextTick();
  const next = fileList.value?.querySelectorAll<HTMLButtonElement>('button[aria-label^="Remove "]')[
    Math.min(index, files.value.length - 1)
  ];
  (next ?? uploadButton.value)?.focus();
}
function selectFiles(event: Event) {
  const input = event.target;
  if (!(input instanceof HTMLInputElement)) return;
  addFiles(Array.from(input.files ?? []));
  input.value = '';
}
function dropFiles(event: DragEvent) {
  dragging.value = false;
  addFiles(Array.from(event.dataTransfer?.files ?? []));
}
// Lifecycle forms retain their entered draft when Quality & remediation becomes restricted.
const contributions = useContributionAccess('data_issue', () => ({
  domainId: props.issue.data_domain.id,
}));
const domainOptions = useContributionDomainOptions(
  'data_issue',
  () => allDomainOptions.value,
  () => draft.responsibleDomain,
);
</script>

<template>
  <MarketplaceDialog
    class="triage-dialog subtle-control-focus"
    title="Start triage"
    description="Review and complete the issue information to confirm its scope, impact and responsibility."
    @close="discard"
    @keydown.esc="closeOnEscape"
  >
    <template #heading="{ titleId }">
      <div class="triage-title-group">
        <span class="triage-icon"><ClipboardCheck :size="28" aria-hidden="true" /></span>
        <div>
          <h2 :id="titleId">Start triage</h2>
          <p :id="`${titleId}-description`">
            Review and complete the issue information to confirm its scope, impact and
            responsibility.
          </p>
        </div>
      </div>
    </template>
    <div class="triage-content" :inert="saving">
      <ContributionNotice :message="contributions.message.value" />
      <form
        id="triage-form"
        class="triage-form"
        novalidate
        :aria-busy="saving"
        @submit.prevent="complete"
      >
        <header class="triage-section-heading">
          <h3>Triage details</h3>
          <p>
            Confirm the issue classification and complete the information needed before the issue
            can be planned.
          </p>
        </header>
        <p v-if="saveError" class="triage-error" role="alert">{{ saveError }}</p>
        <p v-if="submitted && invalidFields.size" class="triage-error" role="alert">
          Complete the required fields before completing triage.
        </p>
        <div class="triage-form-grid">
          <AppSelect
            id="triage-quality"
            v-model="draft.quality"
            label="Is this a data quality issue?"
            :options="yesNo"
            required
            size="compact"
          />
          <AppSelect
            id="triage-type"
            v-model="draft.issueType"
            label="Issue type"
            :options="qualityTypes"
            :error="fieldError('issueType')"
            required
            size="compact"
          />
          <AppSelect
            v-if="draft.quality === 'no'"
            id="triage-other-type"
            v-model="draft.otherType"
            label="What type of issue is this?"
            :options="otherTypes"
            :error="fieldError('otherType')"
            required
            size="compact"
          />
          <div class="triage-form-grid triage-field-full">
            <AppSelect
              id="triage-new"
              v-model="draft.newIssue"
              label="Is this a new issue?"
              :options="newIssueOptions"
              required
              size="compact"
            />
            <AppSelect
              v-if="draft.newIssue === 'no'"
              id="triage-related"
              v-model="draft.relatedIssue"
              label="Related to existing issue"
              placeholder="Search for an issue"
              search-placeholder="Search for an issue"
              :options="relatedIssues"
              :remote-search="searchRelatedIssues"
              :error="fieldError('relatedIssue')"
              searchable
              required
              size="compact"
            />
          </div>
          <div class="triage-field-full">
            <label class="tag-field" for="triage-description">
              <span>Brief description of the issue <span class="triage-required">*</span></span>
              <textarea
                id="triage-description"
                v-model="draft.description"
                rows="3"
                maxlength="500"
                required
                :aria-invalid="!!fieldError('description')"
                aria-describedby="triage-description-count"
              />
            </label>
            <div id="triage-description-count" class="triage-counter">
              {{ draft.description.length }} / 500
            </div>
          </div>
          <AppSelect
            id="triage-domain"
            v-model="draft.affectedDomain"
            label="Affected data domain"
            :options="domainOptions"
            :error="fieldError('affectedDomain')"
            required
            size="compact"
          />
          <AppSelect
            id="triage-entity"
            v-model="draft.entity"
            label="Affected data product / entity"
            :options="entityOptions"
            :error="fieldError('entity')"
            empty-text="No affected entities are available on this issue."
            searchable
            required
            size="compact"
          />
          <div
            v-for="field in textFields.filter((item) => item.key !== 'description')"
            :key="field.key"
            :class="{ 'triage-field-full': field.full }"
          >
            <label class="tag-field" :for="`triage-${field.key}`">
              <span>{{ field.label }} <span class="triage-required">*</span></span>
              <textarea
                :id="`triage-${field.key}`"
                v-model="draft[field.key]"
                rows="3"
                maxlength="500"
                required
                :aria-invalid="!!fieldError(field.key)"
                :aria-describedby="`triage-${field.key}-count`"
              />
            </label>
            <div :id="`triage-${field.key}-count`" class="triage-counter">
              {{ draft[field.key].length }} / 500
            </div>
          </div>
          <AppSelect
            id="triage-severity"
            v-model="draft.severity"
            label="Severity"
            :options="severities"
            :error="fieldError('severity')"
            required
            size="compact"
          />
          <h4 class="triage-field-full triage-responsibility">Responsibility</h4>
          <AppSelect
            id="triage-responsible-domain"
            v-model="draft.responsibleDomain"
            label="Responsible data domain"
            :options="domainOptions"
            :error="fieldError('responsibleDomain')"
            required
            size="compact"
          />
          <AppSelect
            id="triage-person"
            v-model="draft.person"
            label="Suggested responsible person"
            :options="personOptions"
            :remote-search="searchPeople"
            :pinned-options="[{ value: '', label: 'No suggestion' }]"
            searchable
            size="compact"
          />
          <div class="triage-field-full triage-evidence">
            <span class="triage-field-label"
              >Supporting evidence <span class="triage-optional">(optional)</span></span
            >
            <button
              type="button"
              ref="uploadButton"
              class="triage-dropzone"
              :class="{ 'is-dragging': dragging }"
              @click="fileInput?.click()"
              @dragover.prevent="dragging = true"
              @dragleave.prevent="dragging = false"
              @drop.prevent="dropFiles"
            >
              <Upload :size="22" aria-hidden="true" />
              <span
                >Drag and drop files here, or click to upload<small
                  >PDF, XLSX, CSV, PNG, JPG · Up to 5 files, 10 MB each, 20 MB total</small
                ></span
              >
            </button>
            <input
              ref="fileInput"
              type="file"
              accept=".pdf,.xlsx,.csv,.png,.jpg,.jpeg"
              multiple
              hidden
              aria-label="Choose supporting evidence"
              @change="selectFiles"
            />
            <p v-if="fileError" class="triage-error" role="alert">{{ fileError }}</p>
            <ul v-if="files.length" ref="fileList" class="triage-files">
              <li v-for="(file, index) in files" :key="index">
                <EvidenceImage :filename="file.name" :file="file" compact />
                <span
                  >{{ file.name }} <small>· {{ Math.ceil(file.size / 1024) }} KB</small></span
                >
                <button
                  type="button"
                  class="tag-icon-button"
                  :aria-label="`Remove ${file.name}`"
                  @click="removeFile(index)"
                >
                  <X :size="16" aria-hidden="true" />
                </button>
              </li>
            </ul>
          </div>
        </div>
      </form>
      <aside class="triage-sidebar" aria-label="Triage context">
        <section class="triage-summary">
          <h3>Issue summary</h3>
          <dl>
            <div>
              <dt>Type</dt>
              <dd>{{ summaryType }}</dd>
            </div>
            <div>
              <dt>Reporter</dt>
              <dd>{{ issue.reporter?.name ?? 'Not available' }}</dd>
            </div>
            <div>
              <dt>Created</dt>
              <dd>{{ created }}</dd>
            </div>
            <div>
              <dt>Severity (current)</dt>
              <dd>
                <span class="triage-severity">{{ currentSeverity ?? issue.severity }}</span>
              </dd>
            </div>
            <div>
              <dt>Data domain</dt>
              <dd>{{ issue.data_domain.name }}</dd>
            </div>
          </dl>
          <button type="button" class="triage-details-link" @click="discard">
            View full issue details <ExternalLink :size="14" aria-hidden="true" />
          </button>
        </section>
        <section class="triage-guidance">
          <Info :size="20" aria-hidden="true" />
          <div>
            <h3>About triage</h3>
            <p>
              Complete saves a new version of the reviewed issue and its evidence, then moves it to
              Triage. Ownership and the remediation plan are confirmed during planning.
            </p>
          </div>
        </section>
        <section class="triage-tips">
          <Lightbulb :size="20" aria-hidden="true" />
          <div>
            <h3>Tips</h3>
            <ul>
              <li>Confirm the issue against the information already submitted.</li>
              <li>Make the observed and expected outcomes explicit.</li>
              <li>Confirm the affected data and responsible domain.</li>
              <li>Add supporting evidence where available.</li>
            </ul>
          </div>
        </section>
      </aside>
    </div>
    <template #footer>
      <button type="button" class="tag-button" :disabled="saving" @click="discard">
        Discard changes
      </button>
      <div class="triage-footer-actions">
        <button type="button" class="tag-button" :disabled="saving" @click="discard">Cancel</button>
        <button
          type="submit"
          form="triage-form"
          class="tag-button triage-primary"
          :disabled="!contributions.allowed.value || saving || conflict"
        >
          {{ saving ? 'Completing…' : 'Complete' }}
        </button>
      </div>
    </template>
  </MarketplaceDialog>
</template>

<style scoped>
.triage-dialog {
  width: min(1080px, calc(100vw - var(--space-8)));
  max-width: none;
  max-height: calc(100dvh - var(--space-8));
  box-shadow: var(--typeahead-shadow);
}
.triage-dialog :deep(.tag-dialog__heading) {
  padding: var(--space-5);
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.triage-dialog :deep(.tag-dialog__body) {
  display: block;
  padding: 0;
}
.triage-dialog :deep(.tag-dialog__footer) {
  justify-content: space-between;
  background: var(--bg-surface);
}
.triage-title-group {
  display: flex;
  align-items: flex-start;
  gap: var(--space-5);
}
.triage-icon {
  display: grid;
  place-items: center;
  flex: none;
  width: var(--space-9);
  height: var(--space-9);
  border-radius: var(--radius-card);
  color: var(--entity-data-domain-color);
  background: var(--entity-data-domain-background);
}
.triage-title-group h2 {
  padding-top: var(--space-1);
}
.triage-title-group p {
  line-height: 1.5;
}
.triage-content {
  display: grid;
  grid-template-columns: minmax(0, 1.8fr) minmax(280px, 1fr);
}
.triage-form {
  min-width: 0;
  padding: var(--space-5);
}
.triage-section-heading h3 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
.triage-section-heading p {
  margin: var(--space-1) 0 var(--space-3);
  font-size: var(--font-size-small);
}
.triage-preview-note {
  margin: 0 0 var(--space-4);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.triage-form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  align-items: start;
  gap: var(--space-4);
}
.triage-field-full {
  grid-column: 1 / -1;
  min-width: 0;
}
.triage-form .tag-field {
  gap: var(--space-1);
  font-size: var(--font-size-caption);
}
.triage-form textarea {
  line-height: 1.5;
  border-radius: var(--radius-sm);
}
.triage-required,
.triage-error {
  color: var(--status-danger);
}
.triage-counter {
  margin-top: var(--space-1);
  text-align: right;
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
}
.triage-responsibility {
  margin: 0;
  padding-top: var(--space-3);
  border-top: var(--border-width) solid var(--border-subtle);
  color: var(--fg-heading);
  font-size: var(--font-size-small);
}
.triage-field-label {
  font-size: var(--font-size-caption);
  font-weight: 600;
}
.triage-optional {
  color: var(--fg-secondary);
  font-weight: 400;
}
.triage-dropzone {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-4);
  width: 100%;
  margin-top: var(--space-2);
  padding: var(--space-4);
  border: var(--border-width) dashed var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-canvas);
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-small);
}
.triage-dropzone:hover,
.triage-dropzone.is-dragging {
  border-color: var(--entity-data-domain-color);
  background: var(--entity-data-domain-background);
}
.triage-dropzone svg {
  flex: none;
}
.triage-dropzone small {
  display: block;
  margin-top: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.triage-files {
  padding: 0;
  list-style: none;
}
.triage-files li {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  overflow-wrap: anywhere;
}
.triage-sidebar {
  min-width: 0;
  padding: var(--space-4);
  border-left: var(--border-width) solid var(--border-subtle);
  background: var(--bg-canvas);
  font-size: var(--font-size-caption);
}
.triage-sidebar h3 {
  margin: 0 0 var(--space-3);
  color: var(--fg-heading);
  font-size: var(--font-size-caption);
}
.triage-summary {
  padding: var(--space-4);
  border-radius: var(--radius-md);
  background: color-mix(in srgb, var(--fg-muted) 6%, var(--bg-surface));
}
.triage-summary dl {
  display: grid;
  gap: var(--space-3);
  margin: 0 0 var(--space-4);
}
.triage-summary dl > div {
  display: grid;
  grid-template-columns: minmax(0, 0.9fr) minmax(0, 1.1fr);
  gap: var(--space-2);
}
.triage-summary dt {
  color: var(--fg-secondary);
}
.triage-summary dd {
  margin: 0;
  overflow-wrap: anywhere;
}
.triage-severity {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: var(--space-1) var(--space-3);
  border-radius: var(--radius-pill);
  background: var(--entity-data-domain-background);
  color: var(--entity-data-domain-color);
  font-size: var(--font-size-badge);
  font-weight: 700;
}
.triage-details-link {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--status-info);
  font: inherit;
  font-weight: 600;
  text-align: left;
}
.triage-guidance,
.triage-tips {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  margin-top: var(--space-4);
  padding: var(--space-4);
  border-radius: var(--radius-md);
}
.triage-guidance {
  background: var(--status-info-bg);
}
.triage-guidance > svg {
  flex: none;
  color: var(--status-info);
}
.triage-tips > svg {
  flex: none;
  color: var(--fg-heading);
}
.triage-guidance p {
  margin: 0;
}
.triage-tips ul {
  display: grid;
  gap: var(--space-1);
  margin: 0;
  padding-left: var(--space-4);
  color: var(--fg-secondary);
}
.triage-footer-actions {
  display: flex;
  gap: var(--space-3);
}
.triage-primary {
  border-color: transparent;
  background: color-mix(in srgb, var(--entity-data-domain-primary) 80%, var(--workspace-navy));
  color: var(--neutral-000);
}
.triage-primary:hover:not(:disabled) {
  background: color-mix(in srgb, var(--entity-data-domain-primary) 70%, var(--workspace-navy));
  color: var(--neutral-000);
}
@media (max-width: 850px) {
  .triage-content {
    grid-template-columns: 1fr;
  }
  .triage-sidebar {
    border-left: 0;
    border-top: var(--border-width) solid var(--border-subtle);
  }
}
@media (max-width: 600px) {
  .triage-dialog {
    width: calc(100vw - var(--space-5));
    max-height: calc(100dvh - var(--space-5));
  }
  .triage-title-group {
    gap: var(--space-3);
  }
  .triage-icon {
    width: var(--space-7);
    height: var(--space-7);
  }
  .triage-form {
    padding: var(--space-4);
  }
  .triage-form-grid {
    grid-template-columns: 1fr;
  }
  .triage-dialog :deep(.tag-dialog__footer) {
    flex-direction: column-reverse;
    align-items: stretch;
  }
  .triage-footer-actions > button {
    flex: 1;
  }
}
</style>

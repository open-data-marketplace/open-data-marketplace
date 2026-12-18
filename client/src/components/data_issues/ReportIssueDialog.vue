<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import ContributionNotice from '../shared/ContributionNotice.vue';
import { computed, nextTick, onMounted, reactive, ref, useId } from 'vue';
import { Sparkles } from '@lucide/vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import UseCaseContextDialog from '../use_case/UseCaseContextDialog.vue';
import { useAgentAvailability } from '../../composables/useAgentAvailability';
import type { IssueContextDraft } from '../../services/generated/issue_context_draft';
import type { UseCaseContextDraft } from '../../services/generated/use_case_context_draft';
import AppSelect, { type AppSelectOption } from '../shared/AppSelect.vue';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import {
  getIssueAssignmentCandidates,
  IssueReportError,
  reportIssue,
  searchIssueCandidates,
  type IssueCreate,
  type IssueDetail,
} from '../../services/dataIssues';
import type { SubjectWrite } from '../../services/generated/subject_write';
import { getEffectiveCapabilitiesForDomains } from '../../services/authorization';
import { listDomains, type Domain } from '../../services/domains';
import { getSourceSystem, type SourceSystem } from '../../services/sourceSystems';

const props = defineProps<{
  subject: SubjectWrite;
  subjectName: string;
  domainId?: number | null;
  domainName?: string;
  candidateProductId?: number;
  initialCategory?: IssueCreate['category'];
  sourceSystemId?: number;
}>();
const emit = defineEmits<{ close: []; reported: [issue: IssueDetail] }>();
const id = useId();
const agentAvailable = useAgentAvailability();
const supportsContext = computed(() =>
  ['data_product', 'asset', 'business_term', 'glossary', 'use_case'].includes(
    props.subject.subject_type,
  ),
);
const contextOpen = ref(false);
const contextNotice = ref('');
const contextTrigger = ref<HTMLButtonElement | null>(null);
const selectedDomainId = ref<number | null>(props.domainId || null);
const availableDomains = ref<Domain[]>([]);
const domainsLoading = ref(false);
const domainsError = ref('');
const sourceSystem = ref<SourceSystem | null>(null);
const sourceLoading = ref(false);
const sourceError = ref('');
const domainOptions = computed<AppSelectOption<number | null>[]>(() =>
  availableDomains.value.map((domain) => ({ value: domain.id, label: domain.name })),
);
const selectedDomainName = computed(
  () => availableDomains.value.find((domain) => domain.id === selectedDomainId.value)?.name ?? '',
);
// An explicit null means the Asset is shared and the reporter must choose a responsible domain.
const assignedDomainId = computed(() =>
  props.domainId === undefined ? sourceSystem.value?.data_domain_id : props.domainId,
);
const reportDomainId = computed(() => assignedDomainId.value || selectedDomainId.value || 0);
const reportDomainName = computed(
  () =>
    props.domainName ||
    (sourceSystem.value?.data_domain_id === assignedDomainId.value
      ? sourceSystem.value?.data_domain_name
      : null) ||
    selectedDomainName.value,
);
const needsDomainChoice = computed(
  () => !assignedDomainId.value && !sourceLoading.value && !sourceError.value,
);
const subjectLabel = computed(() =>
  props.subject.subject_type === 'asset'
    ? 'Data asset'
    : props.subject.subject_type === 'use_case'
      ? 'Use case'
      : props.subject.subject_type === 'glossary'
        ? 'Glossary'
        : props.subject.subject_type === 'business_term'
          ? 'Business term'
          : 'Data product',
);
async function loadDomains() {
  // Subjects without a resolved Data Domain need reporter selection before triage.
  domainsLoading.value = true;
  domainsError.value = '';
  try {
    const domains = await listDomains();
    const rights = await getEffectiveCapabilitiesForDomains(
      'data_issue',
      domains.map((d) => d.id),
    );
    const allowed = new Set(
      rights.items.filter((item) => item.capabilities.create).map((item) => item.resource_id),
    );
    availableDomains.value = domains.filter((domain) => allowed.has(domain.id));
    if (!availableDomains.value.length)
      domainsError.value =
        'No Data Domain currently allows issue contributions. Ask an administrator to enable Data quality & remediation.';
  } catch {
    domainsError.value = 'Data Domains could not be loaded.';
  } finally {
    domainsLoading.value = false;
  }
}
async function loadSourceSystem() {
  // Asset reports use the current Source System associations before choosing triage routing.
  if (!props.sourceSystemId) return;
  sourceLoading.value = true;
  sourceError.value = '';
  try {
    sourceSystem.value = await getSourceSystem(props.sourceSystemId);
    if (!assignedDomainId.value) await loadDomains();
  } catch {
    sourceError.value = 'Source System context could not be loaded.';
  } finally {
    sourceLoading.value = false;
  }
}
onMounted(() => {
  if (props.sourceSystemId) void loadSourceSystem();
  else if (!props.domainId) void loadDomains();
});
// The dialog owns one transient intake draft; only confirmed persistence releases it.
const draft = reactive({
  title: '',
  category: props.initialCategory ?? null,
  description: '',
  expected_state: '',
  business_impact: '',
  suggested_assignee_id: null as number | null,
  evidence_url: '',
});
const pending = ref(false);
const error = ref('');
const fields = ref<Record<string, string>>({});
const form = ref<HTMLFormElement | null>(null);
const guard = useUnsavedChanges(() => draft, { busy: () => pending.value });
const unassigned: AppSelectOption<number | null>[] = [
  {
    value: null,
    label: 'Let domain triage decide',
    description: 'No person assigned at reporting.',
  },
];
const selectedAssignee = ref<AppSelectOption<number | null> | null>(null);
const pinnedAssignees = computed(() =>
  selectedAssignee.value ? [...unassigned, selectedAssignee.value] : unassigned,
);
const categories: AppSelectOption<Exclude<IssueCreate['category'], undefined>>[] = [
  { value: null, label: 'Not sure' },
  { value: 'QUALITY', label: 'Data quality' },
  { value: 'COVERAGE', label: 'Missing data or coverage' },
  { value: 'SEMANTICS', label: 'Definition or meaning' },
  { value: 'GOVERNANCE', label: 'Ownership or governance' },
  { value: 'PRODUCT_CONTRACT', label: 'Product delivery or commitment' },
  { value: 'ACCESS', label: 'Access or usability' },
];
const replacesText = computed(
  () =>
    !!(
      draft.title ||
      draft.description ||
      draft.expected_state ||
      draft.business_impact ||
      draft.category ||
      draft.suggested_assignee_id ||
      draft.evidence_url
    ),
);
async function closeContext(result: UseCaseContextDraft | IssueContextDraft | null) {
  // Apply checked issue suggestions while keeping routing and submission under reporter control.
  contextOpen.value = false;
  if (result && 'title' in result) {
    draft.title = result.title;
    draft.description = result.description;
    draft.expected_state = result.expected_state ?? '';
    draft.business_impact = result.business_impact ?? '';
    draft.category = result.category ?? null;
    draft.evidence_url = result.evidence_url ?? '';
    draft.suggested_assignee_id = result.suggested_assignee_id ?? null;
    selectedAssignee.value =
      result.suggested_assignee_id && result.suggested_assignee_name
        ? { value: result.suggested_assignee_id, label: result.suggested_assignee_name }
        : null;
    fields.value = {};
    contextNotice.value =
      'Issue details pre-filled from your context. Review and edit before submitting.';
  }
  await nextTick();
  if (result && 'title' in result)
    form.value?.querySelector<HTMLInputElement>('input[name="title"]')?.focus();
  else contextTrigger.value?.focus();
}
const routing = computed(
  () =>
    `Routed to ${reportDomainName.value || (reportDomainId.value ? `Data Domain #${reportDomainId.value}` : 'the selected Data Domain')} triage. You can suggest a person or let the team assign ownership.`,
);
const textFields = [
  {
    key: 'title',
    label: 'What is wrong?',
    placeholder: 'For example, a required dataset is missing',
    required: true,
    max: 255,
    rows: 1,
  },
  {
    key: 'description',
    label: 'Describe the issue',
    placeholder: 'Explain what is wrong or missing and where you noticed it.',
    required: true,
    max: 10000,
    rows: 3,
  },
  {
    key: 'expected_state',
    label: 'Expected outcome',
    placeholder: 'What should be available or correct?',
    required: false,
    max: 10000,
    rows: 2,
  },
  {
    key: 'business_impact',
    label: 'Business impact',
    placeholder: 'Which activity is affected? Include any relevant deadline.',
    required: false,
    max: 10000,
    rows: 2,
  },
] as const;

async function candidates(
  query: string,
  signal?: AbortSignal,
): Promise<AppSelectOption<number | null>[]> {
  // Product reports prioritize their owner; other subjects use the same Domain triage pool.
  const people = props.candidateProductId
    ? await searchIssueCandidates(props.candidateProductId, query, signal)
    : reportDomainId.value
      ? await getIssueAssignmentCandidates(reportDomainId.value, query, signal)
      : [];
  return people.map((person) => ({
    value: person.id,
    label: person.name,
    avatarName: person.name,
    description: person.contexts?.join('; ') || person.role,
    group:
      person.domain_kind === 'data_product'
        ? 'Product responsibility'
        : 'Data Domain responsibilities',
    badge: person.suggested ? 'Suggested' : undefined,
  }));
}
function validate() {
  // Only the concern title and explanation are mandatory at intake.
  const errors: Record<string, string> = {};
  if (!reportDomainId.value) errors.data_domain_id = 'Choose a responsible Data Domain.';
  for (const field of textFields) {
    const value = draft[field.key].trim();
    if (field.required && !value)
      errors[field.key] =
        `Enter ${field.key === 'title' ? 'what is wrong' : 'a description of the issue'}.`;
    else if (value.length > field.max) errors[field.key] = `Use ${field.max} characters or fewer.`;
  }
  if (draft.evidence_url) {
    try {
      const url = new URL(draft.evidence_url);
      if (!['http:', 'https:'].includes(url.protocol))
        errors.evidence_url = 'Enter an http or https evidence link.';
    } catch {
      errors.evidence_url = 'Enter a complete http or https evidence link.';
    }
  }
  fields.value = errors;
  return !Object.keys(errors).length;
}
async function focusError() {
  // Move keyboard and screen-reader users directly to the first actionable field.
  await nextTick();
  form.value?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
}
async function submit() {
  if (!(await contributions.check())) return;
  // Guard before awaiting anything so repeated clicks cannot create duplicate issues.
  if (pending.value || sourceLoading.value || sourceError.value) return;
  error.value = '';
  if (!validate()) {
    void focusError();
    return;
  }
  if (!reportDomainId.value) {
    error.value = 'Choose the Data Domain responsible for this concern. Your entries are kept.';
    return;
  }
  pending.value = true;
  try {
    const issue = await reportIssue({
      title: draft.title.trim(),
      description: draft.description.trim(),
      category: draft.category,
      expected_state: draft.expected_state.trim() || null,
      business_impact: draft.business_impact.trim() || null,
      data_domain_id: reportDomainId.value,
      suggested_assignee_id: draft.suggested_assignee_id,
      subjects: [{ ...props.subject, role: 'PRIMARY' }],
      evidence_url: draft.evidence_url.trim() || null,
    });
    guard.markSaved();
    emit('reported', issue);
  } catch (cause) {
    if (cause instanceof IssueReportError) {
      error.value = cause.message;
      fields.value = cause.fields;
      void focusError();
    } else {
      error.value =
        'No confirmation was received. The issue may have been created. Check with domain triage before submitting again. Your entries are kept.';
    }
  } finally {
    pending.value = false;
  }
}
function close() {
  // The shared draft guard also protects footer cancellation.
  if (!pending.value) void guard.run(() => emit('close'));
}
// Refresh contribution rights independently so open authoring values remain intact.
const contributions = useContributionAccess('data_issue', () => ({
  domainId: reportDomainId.value || undefined,
}));
</script>

<template>
  <MarketplaceDialog
    class="issue-report-dialog"
    title="Report an issue"
    :description="`Help us improve this ${subjectLabel.toLowerCase()}.`"
    :busy="pending"
    @close="emit('close')"
  >
    <div class="issue-context">
      <div>
        <span>{{ subjectLabel }}</span
        ><strong>{{ subjectName }}</strong>
      </div>
      <div v-if="sourceSystem">
        <span>Source system</span><strong>{{ sourceSystem.name }}</strong>
      </div>
      <div v-if="sourceSystem?.application_domain_id">
        <span>Application domain</span
        ><strong>{{
          sourceSystem.application_domain_name ||
          `Application Domain #${sourceSystem.application_domain_id}`
        }}</strong>
      </div>
      <div v-if="reportDomainId && !needsDomainChoice">
        <span>Data domain</span
        ><strong>{{
          reportDomainName || `Data Domain #${reportDomainId} (name unavailable)`
        }}</strong>
      </div>
    </div>
    <p v-if="sourceLoading" role="status">Loading Source System routing…</p>
    <p v-if="sourceError" role="alert">
      {{ sourceError }}
      <button type="button" class="button button-secondary" @click="loadSourceSystem">Retry</button>
    </p>
    <div v-if="needsDomainChoice" class="issue-domain-choice">
      <AppSelect
        :id="`${id}-domain`"
        v-model="selectedDomainId"
        label="Responsible Data Domain"
        :options="domainOptions"
        :disabled="domainsLoading || !domainOptions.length"
        searchable
        placeholder="Choose a Data Domain"
        helper-text="Choose the team responsible for the asset. The issue will be sent to its triage queue."
        :error="fields.data_domain_id"
      />
      <p v-if="domainsLoading" role="status">Loading Data Domains…</p>
      <p v-if="domainsError" role="alert">
        {{ domainsError }}
        <button type="button" class="button button-secondary" @click="loadDomains">Retry</button>
      </p>
      <p v-else-if="!domainsLoading && !domainOptions.length">
        No Data Domains are available. Ask a Marketplace administrator for help.
      </p>
    </div>
    <div v-if="agentAvailable && supportsContext" class="issue-context-action">
      <button
        ref="contextTrigger"
        type="button"
        class="button button-secondary use-case-context-trigger"
        :disabled="pending || !reportDomainId || !contributions.allowed.value"
        @click="contextOpen = true"
      >
        <Sparkles aria-hidden="true" /> Generate from context
      </button>
    </div>
    <p v-if="contextNotice" role="status" class="issue-context-notice">{{ contextNotice }}</p>
    <UseCaseContextDialog
      v-if="agentAvailable && supportsContext"
      :open="contextOpen"
      :replaces-text="replacesText"
      :issue-subject="subject"
      :issue-domain-id="reportDomainId || null"
      :issue-category="draft.category"
      @close="closeContext"
    />
    <div v-if="error" class="tag-error" role="alert">{{ error }}</div>
    <ContributionNotice :message="contributions.message.value" />
    <form
      :id="`${id}-form`"
      ref="form"
      class="issue-form"
      novalidate
      :aria-busy="pending"
      @submit.prevent="submit"
    >
      <template v-for="field in textFields" :key="field.key">
        <div class="tag-field">
          <label :for="`${id}-${field.key}`"
            >{{ field.label }}<span v-if="field.required" aria-hidden="true"> *</span></label
          >
          <input
            v-if="field.key === 'title'"
            :id="`${id}-${field.key}`"
            v-model="draft.title"
            autofocus
            name="title"
            required
            :disabled="pending"
            :placeholder="field.placeholder"
            :aria-invalid="fields[field.key] ? 'true' : undefined"
            :aria-describedby="fields[field.key] ? `${id}-${field.key}-error` : undefined"
          />
          <textarea
            v-else
            :id="`${id}-${field.key}`"
            v-model="draft[field.key]"
            :name="field.key"
            :rows="field.rows"
            :required="field.required"
            :disabled="pending"
            :placeholder="field.placeholder"
            :aria-invalid="fields[field.key] ? 'true' : undefined"
            :aria-describedby="fields[field.key] ? `${id}-${field.key}-error` : undefined"
          />
          <p
            v-if="fields[field.key]"
            :id="`${id}-${field.key}-error`"
            class="issue-field-error"
            role="alert"
          >
            {{ fields[field.key] }}
          </p>
        </div>
        <AppSelect
          v-if="field.key === 'title'"
          :id="`${id}-category`"
          v-model="draft.category"
          label="Issue type"
          :options="categories"
          :disabled="pending"
          :error="fields.category"
        />
      </template>
      <AppSelect
        :id="`${id}-assignee`"
        v-model="draft.suggested_assignee_id"
        data-testid="issue-assignee-picker"
        label="Suggested assignee"
        :options="pinnedAssignees"
        :pinned-options="pinnedAssignees"
        :remote-search="candidates"
        searchable
        search-placeholder="Search names or roles"
        empty-text="No matching responsibility holders. You can let domain triage decide."
        :menu-max-height="280"
        :helper-text="routing"
        :error="fields.suggested_assignee_id"
        :disabled="pending"
      />
      <div class="tag-field">
        <label :for="`${id}-evidence`"
          >Evidence link <span class="issue-optional">(optional)</span></label
        >
        <input
          :id="`${id}-evidence`"
          v-model="draft.evidence_url"
          type="url"
          name="evidence_url"
          placeholder="https://…"
          :disabled="pending"
          :aria-invalid="fields.evidence_url ? 'true' : undefined"
          :aria-describedby="fields.evidence_url ? `${id}-evidence-error` : undefined"
        />
        <p
          v-if="fields.evidence_url"
          :id="`${id}-evidence-error`"
          class="issue-field-error"
          role="alert"
        >
          {{ fields.evidence_url }}
        </p>
      </div>
    </form>
    <template #footer>
      <span class="issue-submission-status" role="status">{{
        pending ? 'Submitting issue…' : ''
      }}</span>
      <button class="button button-secondary" type="button" :disabled="pending" @click="close">
        Cancel
      </button>
      <button
        class="button button-primary"
        type="submit"
        :form="`${id}-form`"
        :disabled="pending || sourceLoading || !!sourceError || !contributions.allowed.value"
        data-testid="submit-product-issue"
      >
        {{ pending ? 'Submitting…' : 'Submit issue' }}
      </button>
    </template>
  </MarketplaceDialog>
</template>

<style scoped>
/* Keep the header and submission controls available while the intake body scrolls. */
.issue-report-dialog[open] {
  display: flex;
  flex-direction: column;
  width: min(720px, calc(100% - var(--space-6)));
  max-width: none;
  overflow: visible;
}
.issue-report-dialog :deep(.tag-dialog__heading),
.issue-report-dialog :deep(.tag-dialog__footer) {
  flex-shrink: 0;
}
.issue-report-dialog :deep(.tag-dialog__body) {
  overflow-y: auto;
}
.issue-form {
  /* A thin outline keeps the active field clear without the heavier shared control ring. */
  --focus-width: var(--border-width);
  --focus-offset: var(--border-width);

  display: grid;
  gap: var(--space-4);
}
.issue-domain-choice {
  display: grid;
  gap: var(--space-2);
  margin-block: var(--space-3);
}
.issue-domain-choice p {
  margin: 0;
  color: var(--fg-secondary);
}
.issue-context-action {
  display: flex;
  justify-content: flex-end;
  margin: var(--space-3) 0;
}
.issue-context-action svg {
  width: var(--space-5);
  height: var(--space-5);
}
.issue-context-notice {
  color: var(--status-success);
  font-size: var(--font-size-small);
}
.issue-form :deep(.app-select__trigger:focus-visible),
.issue-form :deep(.app-select--open .app-select__trigger) {
  box-shadow: none;
}
.issue-context {
  display: grid;
  gap: var(--space-3);
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
}
.issue-context span {
  display: block;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.issue-context strong {
  display: block;
  overflow-wrap: anywhere;
  font-size: var(--font-size-small);
}
.issue-field-error {
  margin: 0;
  color: var(--status-danger);
  font-size: var(--font-size-caption);
  font-weight: 400;
}
.issue-form input::placeholder,
.issue-form textarea::placeholder {
  color: var(--fg-secondary);
  opacity: 1;
}
.issue-form [aria-invalid='true'] {
  border-color: var(--status-danger);
}
.issue-optional {
  color: var(--fg-secondary);
  font-weight: 400;
}
.issue-submission-status {
  margin-right: auto;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
@media (max-width: 600px) {
  .issue-report-dialog[open] {
    width: 100%;
    height: 100dvh;
    max-height: 100dvh;
    margin: 0;
    border-radius: 0;
  }
  .issue-report-dialog :deep(.tag-dialog__body) {
    flex: 1;
    padding-inline: var(--space-4);
  }
  .issue-report-dialog :deep(.tag-dialog__heading),
  .issue-report-dialog :deep(.tag-dialog__footer) {
    padding: var(--space-4);
  }
  .issue-report-dialog :deep(.tag-dialog__footer) {
    padding-bottom: max(var(--space-4), env(safe-area-inset-bottom));
  }
}
</style>

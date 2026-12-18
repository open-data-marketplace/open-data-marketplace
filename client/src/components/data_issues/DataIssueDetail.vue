<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import ContributionNotice from '../shared/ContributionNotice.vue';
import EvidenceImage from './EvidenceImage.vue';
import MarketplacePage from '../shared/MarketplacePage.vue';
import './forms.css';
import { computed, onMounted, reactive, ref, watch } from 'vue';
import {
  ArrowRight,
  Calendar,
  Check,
  ChevronRight,
  FileText,
  Link2,
  Pencil,
  Plus,
  Search,
  User,
} from '@lucide/vue';
import { ApiError, getUserIdentities } from '../../services/auth';
import {
  createIssueAction,
  createIssueEvidence,
  downloadIssueEvidence,
  getIssue,
  getIssueActions,
  getIssueAssignmentCandidates,
  getIssueEvents,
  getIssueEvidence,
  getIssueExternalLinks,
  patchIssue,
  patchIssuePlanning,
  patchIssueAction,
  runIssueCommand,
  issueTargetDate as timedDate,
  type IssueCommand,
} from '../../services/dataIssues';
import type { IssueDetail } from '../../services/generated/issue_detail';
import type { ActionRead } from '../../services/generated/action_read';
import type { EvidenceRead } from '../../services/generated/evidence_read';
import type { EventRead } from '../../services/generated/event_read';
import type { ExternalLinkRead } from '../../services/generated/external_link_read';
import type { AssignmentCandidate } from '../../services/generated/assignment_candidate';
import type { PlanningPatch } from '../../services/generated/planning_patch';
import type { SubjectRead } from '../../services/generated/subject_read';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import CommentsSection from '../comments/CommentsSection.vue';
import DataIssueLifecycle from './DataIssueLifecycle.vue';
import LifecycleStageDetailsDialog from './LifecycleStageDetailsDialog.vue';
import { isPreviousStage, type IssueStage } from '../../services/issueLifecycle';
import DataIssueRevisions from './DataIssueRevisions.vue';
import DataIssueTriageDialog from './DataIssueTriageDialog.vue';
import PlanningDialog from './PlanningDialog.vue';
import InProgressDialog from './InProgressDialog.vue';
import VerificationDialog from './VerificationDialog.vue';
import SimilarDataIssueDialog from './SimilarDataIssueDialog.vue';
import type { IssueCandidate } from '../../services/dataIssueFinder';
import HistoryDetailsDialog from './HistoryDetailsDialog.vue';
import { historyEventTitle } from '../../services/dataIssueHistory';
import MarketplaceDateField from '../shared/MarketplaceDateField.vue';
import AppSelect, { type AppSelectOption } from '../shared/AppSelect.vue';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';

const props = defineProps<{ issueId: number }>();
const emit = defineEmits<{ navigate: [route: string] }>();
const issue = ref<IssueDetail | null>(null);
const actions = ref<ActionRead[]>([]);
const evidence = ref<EvidenceRead[]>([]);
const externalLinks = ref<ExternalLinkRead[]>([]);
const events = ref<EventRead[]>([]);
const nextCursor = ref<number | null>(null);
const people = ref<Record<number, string>>({});
const candidates = ref<AssignmentCandidate[]>([]);
const loading = ref(true);
const error = ref('');
const sectionErrors = reactive({ actions: '', evidence: '', links: '', history: '' });
const tab = ref<'overview' | 'history'>('overview');
const historySelection = ref<{ kind: 'event' | 'revision'; id: number } | null>(null);
const historicalStage = ref<IssueStage | null>(null);
function openHistoricalStage(stage: IssueStage) {
  // Lifecycle navigation cannot open or execute the live or a future workflow stage.
  if (issue.value && isPreviousStage(stage, issue.value.status)) historicalStage.value = stage;
}
const dialog = ref<
  | 'problem'
  | 'analysis'
  | 'severity'
  | 'planning'
  | 'assign'
  | 'suggestion'
  | 'action'
  | 'evidence'
  | 'transition'
  | null
>(null);
const transition = ref('');
const editingAction = ref<ActionRead | null>(null);
const actionTeamOption = computed<AppSelectOption<string>[]>(() =>
  editingAction.value?.assigned_team_name
    ? [
        {
          value: `team:${editingAction.value.assigned_team_name}`,
          label: editingAction.value.assigned_team_name,
        },
      ]
    : [],
);
const saving = ref(false);
const formError = ref('');
const conflict = ref(false);
const notice = ref('');
const triageOpen = ref(false);
const planningOpen = ref(false);
const inProgressOpen = ref(false);
const verificationOpen = ref(false);
const issueFinderOpen = ref(false);
const selectedDuplicate = ref<IssueCandidate | null>(null);
function selectDuplicate(candidate: IssueCandidate) {
  // Selecting an existing issue only fills the draft; closure still requires its reason and confirmation.
  draft.duplicate_of_id = String(candidate.id);
  selectedDuplicate.value = candidate;
  issueFinderOpen.value = false;
}
const verificationSubmitting = ref(false);
const verificationError = ref('');
const triageEvent = computed(() =>
  events.value.find((event) => ['TRIAGE_COMPLETED', 'TRIAGED'].includes(event.event_type)),
);
async function completedRemediation(updated: IssueDetail) {
  inProgressOpen.value = false;
  issue.value = updated;
  notice.value = 'Remediation started. A new version has been saved.';
  await loadRelated();
}
async function completedVerification(updated: IssueDetail) {
  verificationOpen.value = false;
  issue.value = updated;
  notice.value =
    updated.status === 'CLOSED'
      ? 'Verification completed. The issue is closed and a new version has been saved.'
      : 'Verification recorded. The issue has returned to remediation in a new version.';
  await loadRelated();
}
async function beginVerification(): Promise<void> {
  // Persist the handoff before a verifier reviews it; coordinators without review authority stop there.
  if (!issue.value || verificationSubmitting.value) return;
  if (issue.value.status === 'VERIFICATION') {
    verificationOpen.value = true;
    return;
  }
  const issueId = props.issueId;
  const version = issue.value.version;
  verificationSubmitting.value = true;
  verificationError.value = '';
  try {
    const updated = await runIssueCommand(issueId, 'submit-for-verification', {
      expected_version: version,
      reason: 'Completed remediation submitted for verification.',
    });
    if (props.issueId !== issueId) return;
    issue.value = updated;
    await loadRelated();
    if (props.issueId !== issueId) return;
    notice.value = 'Remediation submitted for verification. A new version has been saved.';
    verificationOpen.value = updated.allowed_actions.includes('verify_and_close');
  } catch (caught) {
    if (props.issueId === issueId)
      verificationError.value =
        caught instanceof ApiError && caught.status === 409
          ? `${caught.message} Reload the issue before trying again.`
          : caught instanceof Error
            ? caught.message
            : 'Could not submit remediation for verification.';
  } finally {
    if (props.issueId === issueId) verificationSubmitting.value = false;
  }
}
async function completedPlanning(updated: IssueDetail) {
  planningOpen.value = false;
  const unchanged = updated.version === issue.value?.version;
  const wasPlanned = issue.value?.status === 'PLANNED';
  issue.value = updated;
  notice.value = unchanged
    ? 'Planning is unchanged.'
    : wasPlanned
      ? 'Plan updated. A new version has been saved.'
      : 'Planning completed. A new version has been saved.';
  await loadRelated();
}
async function completedTriage(updated: IssueDetail) {
  triageOpen.value = false;
  planningOpen.value = false;
  issue.value = updated;
  notice.value = 'Triage completed. A new version and supporting evidence have been saved.';
  await loadRelated();
}
async function downloadEvidence(item: EvidenceRead) {
  try {
    await downloadIssueEvidence(props.issueId, item);
  } catch (caught) {
    sectionErrors.evidence =
      caught instanceof Error ? caught.message : 'Could not download this evidence file.';
  }
}
const draft = reactive({
  description: '',
  expected_state: '',
  business_impact: '',
  root_cause: '',
  acceptance_criteria: '',
  resolution_summary: '',
  severity: 'medium',
  priority: 'medium',
  target_at: '',
  owner_id: '',
  suggested_assignee_id: '',
  reason: '',
  category: '',
  outcome: 'INVALID',
  duplicate_of_id: '',
  review_at: '',
  reopen_status: 'TRIAGE',
  action_title: '',
  action_description: '',
  action_assignee: '',
  action_status: 'TODO',
  completion_summary: '',
  cancellation_reason: '',
  evidence_type: 'LINK',
  evidence_explanation: '',
  evidence_url: '',
});
// Editing starts from the last server response; closing a changed form requires an explicit discard.
const draftGuard = useUnsavedChanges(() => draft, {
  ready: () => dialog.value !== null,
  busy: () => saving.value,
});

const stages: Record<string, { label: string; instruction: string; command: string }> = {
  NEW: {
    label: 'Start triage',
    instruction: 'Begin the initial review. Confirm scope, impact and responsibility.',
    command: 'start_triage',
  },
  TRIAGE: {
    label: 'Start planning',
    instruction: 'Agree the remediation approach, ownership, actions and target date.',
    command: 'plan',
  },
  PLANNED: {
    label: 'Start in progress',
    instruction: 'Begin the agreed remediation work.',
    command: 'start',
  },
  IN_PROGRESS: {
    label: 'Verification',
    instruction: 'Summarise the resolution and finish or cancel all actions.',
    command: 'submit_for_verification',
  },
  VERIFICATION: {
    label: 'Verification',
    instruction: 'Review the evidence against the acceptance criteria.',
    command: 'verify_and_close',
  },
  CLOSED: {
    label: 'Closed',
    instruction: 'Review the closure outcome and history. Reopen from More actions if needed.',
    command: '',
  },
};
const friendlyStatus = computed(() => label(issue.value?.status ?? ''));
const nextStep = computed(() => stages[issue.value?.status ?? ''] ?? null);
const can = (action: string) =>
  contributions.allowed.value && (issue.value?.allowed_actions.includes(action) ?? false);
// Before planning, remediation is reviewed through the guided workflow rather than edited separately.
const beforePlanning = computed(() => ['NEW', 'TRIAGE'].includes(issue.value?.status ?? ''));
const inTriage = computed(() => issue.value?.status === 'TRIAGE');
const showActions = computed(
  () =>
    !beforePlanning.value ||
    actions.value.length > 0 ||
    Boolean(sectionErrors.actions || sectionErrors.links),
);
const canManageActions = computed(() => !beforePlanning.value && can('manage_actions'));
const nextAllowed = computed(() => Boolean(nextStep.value && can(nextStep.value.command)));
const moreActions = computed(() =>
  [
    ['reject_verification', 'Return for remediation'],
    ['close', 'Close as duplicate, invalid or withdrawn'],
    ['accept_risk', 'Accept risk'],
    ['block', 'Block issue'],
    ['unblock', 'Unblock issue'],
    ['reopen', 'Reopen issue'],
  ].filter(([command]) => can(command) && command !== nextStep.value?.command),
);
const candidateOptions = computed<AppSelectOption<string>[]>(() => {
  // Keep the current owner readable even if the first candidate page does not include them.
  const options: AppSelectOption<string>[] = candidates.value.map((person) => ({
    value: String(person.id),
    label: person.name,
    avatarName: person.name,
    description: person.contexts?.join('; ') || person.role,
  }));
  const owner = issue.value?.owner;
  if (owner && !options.some((person) => person.value === String(owner.id)))
    options.unshift({ value: String(owner.id), label: people.value[owner.id] ?? owner.name });
  return options;
});
const unassignedCandidate: AppSelectOption<string> = { value: '', label: 'Unassigned' };
async function searchCandidateOptions(
  query: string,
  signal?: AbortSignal,
): Promise<AppSelectOption<string>[]> {
  // Search only the issue's routing Data Domain responsibility roster.
  if (!issue.value) return [];
  const rows = await getIssueAssignmentCandidates(issue.value.data_domain.id, query, signal);
  return rows.map((person) => ({
    value: String(person.id),
    label: person.name,
    avatarName: person.name,
    description: person.contexts?.join('; ') || person.role,
  }));
}
const blockers = computed(() => {
  if (!issue.value) return [];
  if (issue.value.status === 'TRIAGE')
    return [!issue.value.category && 'Issue type required'].filter((item): item is string =>
      Boolean(item),
    );
  if (issue.value.status === 'IN_PROGRESS')
    return [
      !issue.value.resolution_summary?.trim() && 'Resolution summary missing',
      actions.value.some((action) => !['DONE', 'CANCELLED'].includes(action.status)) &&
        'Open actions remain',
    ].filter((item): item is string => Boolean(item));
  return [];
});

function label(value: string): string {
  // Human-readable status and field labels stay consistent with the overview.
  return value
    .toLocaleLowerCase()
    .replace(/_/g, ' ')
    .replace(/^./, (letter) => letter.toLocaleUpperCase());
}
function date(value: string | null | undefined): string {
  return value
    ? new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(new Date(value))
    : 'Not set';
}
function dateTime(value: string): string {
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(
    new Date(value),
  );
}
function dateInput(value: string | null | undefined): string {
  return value?.slice(0, 10) ?? '';
}
function subjectHref(subject: SubjectRead): string | null {
  // Only known catalogue detail routes become links; other subject identities remain readable text.
  const routes: Record<string, string> = {
    data_product: 'products',
    asset: 'assets',
    business_term: 'business-terms',
    glossary: 'glossary',
    data_domain: 'domains',
    application_domain: 'application-domains',
    source_system: 'source-systems',
    use_case: 'use-cases',
    data_use_contract: 'data-use-contracts',
  };
  return routes[subject.subject_type]
    ? `#${routes[subject.subject_type]}/${subject.subject_id}`
    : null;
}
function personName(id: number | null | undefined): string {
  return id ? (people.value[id] ?? `Person #${id}`) : 'Unassigned';
}
async function loadRelated(): Promise<void> {
  // Independent sections keep their own retry messages when one endpoint fails.
  const issueId = props.issueId;
  const [work, proof, links, history] = await Promise.allSettled([
    getIssueActions(issueId),
    getIssueEvidence(issueId),
    getIssueExternalLinks(issueId),
    getIssueEvents(issueId),
  ]);
  if (props.issueId !== issueId) return;
  if (work.status === 'fulfilled') {
    actions.value = work.value;
    sectionErrors.actions = '';
  } else sectionErrors.actions = 'Could not load remediation actions.';
  if (proof.status === 'fulfilled') {
    evidence.value = proof.value;
    sectionErrors.evidence = '';
  } else sectionErrors.evidence = 'Could not load evidence.';
  if (links.status === 'fulfilled') {
    externalLinks.value = links.value;
    sectionErrors.links = '';
  } else {
    externalLinks.value = [];
    sectionErrors.links = 'Could not load delivery links.';
  }
  if (history.status === 'fulfilled') {
    events.value = history.value.items;
    nextCursor.value = history.value.next_cursor;
    sectionErrors.history = '';
  } else sectionErrors.history = 'Could not load history.';
  const ids = [
    ...actions.value.map((item) => item.assigned_to_id),
    ...evidence.value.map((item) => item.submitted_by),
    issue.value?.suggested_assignee_id,
    issue.value?.owner?.id,
    issue.value?.reporter?.id,
  ];
  if (ids.some(Boolean)) {
    try {
      const identities = await getUserIdentities(ids);
      if (props.issueId !== issueId) return;
      people.value = Object.fromEntries(
        identities.map((person) => [
          person.id,
          [person.firstname, person.lastname].filter(Boolean).join(' ') || person.username,
        ]),
      );
    } catch {
      /* Names remain non-sensitive fallback labels when identity lookup is unavailable. */
    }
  }
}
async function load(): Promise<void> {
  // The server remains authoritative for version, visibility and available commands.
  const issueId = props.issueId;
  loading.value = true;
  error.value = '';
  notice.value = '';
  actions.value = [];
  evidence.value = [];
  externalLinks.value = [];
  events.value = [];
  people.value = {};
  try {
    const updated = await getIssue(issueId);
    if (props.issueId !== issueId) return;
    issue.value = updated;
    await loadRelated();
  } catch (caught) {
    if (props.issueId === issueId)
      error.value = caught instanceof Error ? caught.message : 'This issue is unavailable.';
  } finally {
    if (props.issueId === issueId) loading.value = false;
  }
}
watch(
  () => props.issueId,
  () => {
    tab.value = 'overview';
    historySelection.value = null;
    historicalStage.value = null;
    dialog.value = null;
    triageOpen.value = false;
    planningOpen.value = false;
    inProgressOpen.value = false;
    verificationOpen.value = false;
    verificationSubmitting.value = false;
    verificationError.value = '';
    void load();
  },
);
onMounted(() => void load());
async function loadMoreHistory(): Promise<void> {
  if (!nextCursor.value) return;
  const issueId = props.issueId;
  try {
    const page = await getIssueEvents(issueId, nextCursor.value);
    if (props.issueId !== issueId) return;
    events.value.push(...page.items);
    nextCursor.value = page.next_cursor;
    sectionErrors.history = '';
  } catch {
    if (props.issueId === issueId) sectionErrors.history = 'Could not load older history.';
  }
}
async function openDialog(
  mode: NonNullable<typeof dialog.value>,
  command = '',
  action: ActionRead | null = null,
): Promise<void> {
  if (!issue.value || !(await contributions.check())) return;
  formError.value = '';
  conflict.value = false;
  issueFinderOpen.value = false;
  selectedDuplicate.value = null;
  dialog.value = mode;
  transition.value = command;
  editingAction.value = action;
  Object.assign(draft, {
    description: issue.value.description,
    expected_state: issue.value.expected_state ?? '',
    business_impact: issue.value.business_impact ?? '',
    root_cause: issue.value.root_cause ?? '',
    acceptance_criteria: issue.value.acceptance_criteria ?? '',
    resolution_summary: issue.value.resolution_summary ?? '',
    severity: issue.value.severity,
    priority: issue.value.priority,
    target_at: dateInput(action ? action.target_at : issue.value.target_at),
    owner_id: String(issue.value.owner?.id ?? ''),
    suggested_assignee_id: String(issue.value.suggested_assignee_id ?? ''),
    reason: '',
    category: issue.value.category ?? '',
    outcome: 'INVALID',
    duplicate_of_id: '',
    review_at: '',
    reopen_status: 'TRIAGE',
    action_title: action?.title ?? '',
    action_description: action?.description ?? '',
    action_assignee: action?.assigned_team_name
      ? `team:${action.assigned_team_name}`
      : String(action?.assigned_to_id ?? ''),
    action_status: action?.status ?? 'TODO',
    completion_summary: action?.completion_summary ?? '',
    cancellation_reason: action?.cancellation_reason ?? '',
    evidence_type: 'LINK',
    evidence_explanation: '',
    evidence_url: '',
  });
  draftGuard.markSaved();
  if (['assign', 'suggestion', 'action'].includes(mode) || command === 'plan') {
    try {
      candidates.value = await getIssueAssignmentCandidates(issue.value.data_domain.id, '');
    } catch {
      candidates.value = [];
      formError.value = 'Could not load the current responsibility roster.';
    }
  }
}
function closeDialog(): void {
  if (!saving.value)
    void draftGuard.run(() => {
      dialog.value = null;
    });
}
async function save(): Promise<void> {
  if (!(await contributions.check())) return;
  if (!issue.value || !dialog.value || saving.value) return;
  saving.value = true;
  formError.value = '';
  conflict.value = false;
  const version = issue.value.version;
  try {
    let updated: IssueDetail | null = null;
    if (dialog.value === 'problem')
      updated = await patchIssue(props.issueId, {
        expected_version: version,
        description: draft.description,
        expected_state: draft.expected_state || null,
        business_impact: draft.business_impact || null,
      });
    if (dialog.value === 'analysis')
      updated = await patchIssue(props.issueId, {
        expected_version: version,
        root_cause: draft.root_cause || null,
        acceptance_criteria: draft.acceptance_criteria || null,
        resolution_summary: draft.resolution_summary || null,
      });
    if (dialog.value === 'planning') updated = await runPlanning();
    if (dialog.value === 'severity')
      updated = await patchIssuePlanning(props.issueId, {
        expected_version: version,
        severity: draft.severity as NonNullable<PlanningPatch['severity']>,
      });
    if (dialog.value === 'assign')
      updated = await runIssueCommand(props.issueId, 'assign', {
        expected_version: version,
        owner_id: Number(draft.owner_id),
        reason: draft.reason,
      });
    if (dialog.value === 'suggestion')
      updated = await patchIssue(props.issueId, {
        expected_version: version,
        suggested_assignee_id: draft.suggested_assignee_id
          ? Number(draft.suggested_assignee_id)
          : null,
      });
    if (dialog.value === 'transition') updated = await runTransition(version);
    if (dialog.value === 'action') {
      const fields = {
        title: draft.action_title,
        description: draft.action_description || null,
        assigned_to_id:
          draft.action_assignee && !draft.action_assignee.startsWith('team:')
            ? Number(draft.action_assignee)
            : null,
        assigned_team_name: draft.action_assignee.startsWith('team:')
          ? draft.action_assignee.slice(5)
          : null,
        target_at: timedDate(draft.target_at),
      };
      if (editingAction.value)
        await patchIssueAction(props.issueId, editingAction.value.id, {
          expected_version: version,
          action_expected_version: editingAction.value.version,
          ...fields,
          status: draft.action_status as 'TODO' | 'IN_PROGRESS' | 'BLOCKED' | 'DONE' | 'CANCELLED',
          completion_summary: draft.completion_summary || null,
          cancellation_reason: draft.cancellation_reason || null,
        });
      else await createIssueAction(props.issueId, { expected_version: version, ...fields });
    }
    if (dialog.value === 'evidence')
      await createIssueEvidence(props.issueId, {
        expected_version: version,
        evidence_type: draft.evidence_type as
          'INVESTIGATION' | 'REMEDIATION' | 'VERIFICATION' | 'LINK',
        explanation: draft.evidence_explanation,
        external_url: draft.evidence_url || null,
      });
    issue.value = updated ?? (await getIssue(props.issueId));
    draftGuard.markSaved();
    dialog.value = null;
    notice.value = 'Changes saved.';
    await loadRelated();
  } catch (caught) {
    conflict.value = caught instanceof ApiError && caught.status === 409;
    formError.value = caught instanceof Error ? caught.message : 'Could not save changes.';
  } finally {
    saving.value = false;
  }
}
async function runPlanning(): Promise<IssueDetail> {
  // Scheduling uses its dedicated permission check rather than narrative PATCH.
  return patchIssuePlanning(props.issueId, {
    expected_version: issue.value!.version,
    severity: draft.severity as NonNullable<PlanningPatch['severity']>,
    priority: draft.priority as NonNullable<PlanningPatch['priority']>,
    target_at: timedDate(draft.target_at),
  });
}
async function runTransition(version: number): Promise<IssueDetail> {
  const command = transition.value.replace(/_/g, '-') as IssueCommand;
  const payload: Record<string, string | number | null> = { expected_version: version };
  if (command !== 'start-triage') payload.reason = draft.reason;
  if (command === 'plan') {
    payload.owner_id = draft.owner_id ? Number(draft.owner_id) : null;
    payload.category = draft.category || null;
    payload.acceptance_criteria = draft.acceptance_criteria;
  }
  if (command === 'close') {
    payload.outcome = draft.outcome;
    payload.duplicate_of_id = draft.duplicate_of_id ? Number(draft.duplicate_of_id) : null;
  }
  if (command === 'accept-risk') {
    payload.rationale = draft.reason;
    payload.review_at = timedDate(draft.review_at);
    delete payload.reason;
  }
  if (command === 'reopen') payload.status = draft.reopen_status;
  return runIssueCommand(props.issueId, command, payload);
}
async function refreshAfterConflict(): Promise<void> {
  // Preserve the unsaved form while displaying the latest server version for review.
  try {
    issue.value = await getIssue(props.issueId);
    await loadRelated();
    formError.value = 'Issue refreshed. Review your draft before saving again.';
    conflict.value = false;
  } catch {
    formError.value = 'Could not refresh the issue. Your draft is still here.';
  }
}
async function copy(value: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(value);
    notice.value = 'Copied to clipboard.';
  } catch {
    notice.value = 'Copy is unavailable in this browser.';
  }
}
function copyIssueLink(): void {
  void copy(`${window.location.origin}${window.location.pathname}#data-issues/${props.issueId}`);
}
function eventDescription(event: EventRead): string {
  // Event types are translated without exposing raw audit payloads as the primary history UI.
  return historyEventTitle(event.event_type);
}
function historyIcon(type: string) {
  // Distinguish the kind of recorded change without relying on color.
  if (type === 'CREATED') return Plus;
  if (type === 'ASSIGNED') return User;
  if (type.includes('PLANN')) return Calendar;
  if (type.includes('TRIAG') || type.includes('VERIF')) return Check;
  return FileText;
}
// Lifecycle forms retain their entered draft when Quality & remediation becomes restricted.
const contributions = useContributionAccess('data_issue', () => ({
  domainId: issue.value?.data_domain.id,
}));

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() =>
  [
    { id: 'overview', label: 'Overview' },
    { id: 'history', label: 'History' },
  ].map((item) => ({
    ...item,
    controlId: `issue-detail-${item.id}-tab`,
    panelId: `issue-detail-${item.id}-panel`,
  })),
);
</script>

<template>
  <MarketplacePage
    @breadcrumb-navigate="(route) => emit('navigate', route)"
    class="issue-detail-page"
    hero-family="data-issue"
    hero-class="issue-detail-hero"
    :breadcrumbs="[
      { label: 'Data issues', to: '#data-issues' },
      { label: issue?.reference ?? 'Issue', current: true },
    ]"
    ><template #header
      ><MarketplacePageHeader
        hero-family="data-issue"
        embedded
        variant="banner"
        eyebrow="Data governance"
        :title="issue?.title ?? 'Data issue'"
        description="Coordinate investigation, remediation and verification."
        :show-brand-statement="false"
    /></template>
    <!-- The application workspace owns the main landmark and its skip-link target. -->
    <div class="issue-detail-content">
      <p v-if="loading" role="status" class="issue-panel">Loading issue workspace…</p>
      <div v-else-if="error" role="alert" class="issue-panel">
        <h2>Issue unavailable</h2>
        <p>{{ error }}</p>
        <button type="button" class="button" @click="load">Retry</button>
      </div>
      <template v-else-if="issue">
        <p v-if="notice" class="issue-notice" role="status">{{ notice }}</p>
        <DataIssueLifecycle :issue="issue" @historical="openHistoricalStage" />
        <MarketplacePageNavigation
          scope="main"
          aria-label="Issue views"
          class="issue-tabs"
          :items="pageNavigationItems"
          :active-id="tab"
          mode="tabs"
          @select="(id) => (tab = id as typeof tab)"
        />
        <div
          :id="`issue-detail-${tab}-panel`"
          role="tabpanel"
          :aria-labelledby="`issue-detail-${tab}-tab`"
        >
          <section
            v-if="tab === 'history'"
            class="issue-panel issue-history"
            aria-labelledby="issue-history-title"
          >
            <h2 id="issue-history-title">History</h2>
            <!-- Recurrence links use the same issue navigation as other related issues. -->
            <p v-if="issue.recurred_from_issue" class="issue-recurrence">
              Recurred after
              <a :href="`#data-issues/${issue.recurred_from_issue.id}`">{{
                issue.recurred_from_issue.name
              }}</a>
              was closed.
            </p>
            <DataIssueRevisions
              :issue-id="issue.id"
              :version="issue.version"
              @select="historySelection = { kind: 'revision', id: $event }"
            />
            <p v-if="sectionErrors.history" role="alert">
              {{ sectionErrors.history }} <button type="button" @click="loadRelated">Retry</button>
            </p>
            <ol v-if="events.length">
              <li v-for="event in events" :key="event.id">
                <button
                  type="button"
                  class="history-line-item"
                  aria-haspopup="dialog"
                  :aria-current="
                    historySelection?.kind === 'event' && historySelection.id === event.id
                      ? 'true'
                      : undefined
                  "
                  @click="historySelection = { kind: 'event', id: event.id }"
                >
                  <component
                    :is="historyIcon(event.event_type)"
                    class="history-line-item__icon"
                    :size="22"
                    aria-hidden="true"
                  />
                  <span class="history-line-item__content"
                    ><strong>{{ eventDescription(event) }}</strong>
                    <span
                      >{{
                        event.actor_name ??
                        (event.actor_kind === 'user' ? 'Not recorded' : 'System')
                      }}
                      · {{ dateTime(event.occurred_at) }}</span
                    >
                    <span v-if="event.reason" class="history-line-item__comment">{{
                      event.reason
                    }}</span>
                  </span>
                  <ChevronRight :size="18" aria-hidden="true" />
                </button>
              </li>
            </ol>
            <p v-else-if="!sectionErrors.history">No recorded changes yet.</p>
            <button v-if="nextCursor" type="button" class="issue-button" @click="loadMoreHistory">
              Load older history
            </button>
          </section>
          <div v-else class="issue-workspace">
            <div class="issue-main-stack">
              <section class="issue-panel" aria-labelledby="issue-problem-title">
                <header class="issue-section-heading">
                  <h2 id="issue-problem-title">Problem</h2>
                  <button
                    v-if="can('edit')"
                    type="button"
                    class="issue-button"
                    @click="openDialog('problem')"
                  >
                    <Pencil :size="16" aria-hidden="true" /> Edit
                  </button>
                </header>
                <p class="issue-body-text">{{ issue.description }}</p>
                <div class="issue-field-columns">
                  <section v-if="issue.observed_outcome">
                    <h3>Observed outcome</h3>
                    <p>{{ issue.observed_outcome }}</p>
                  </section>
                  <section>
                    <h3>Expected outcome</h3>
                    <p>
                      {{
                        issue.expected_state ||
                        'Describe the intended outcome during investigation.'
                      }}
                    </p>
                  </section>
                  <section>
                    <h3>Business impact</h3>
                    <p>{{ issue.business_impact || 'Impact has not been recorded yet.' }}</p>
                  </section>
                </div>
                <div class="issue-subjects">
                  <div>
                    <FileText :size="17" aria-hidden="true" /> Affected entities:
                    <template v-if="issue.subjects.length"
                      ><span v-for="subject in issue.subjects" :key="subject.id">
                        <a v-if="subjectHref(subject)" :href="subjectHref(subject)!">{{
                          subject.name
                        }}</a
                        ><span v-else>{{ subject.name }}</span>
                        <small v-if="subject.role !== 'PRIMARY'">({{ label(subject.role) }})</small>
                      </span></template
                    ><span v-else>None recorded</span>
                  </div>
                  <div>
                    Type:
                    <strong>{{ issue.category ? label(issue.category) : 'Unclassified' }}</strong>
                  </div>
                  <div v-if="issue.quality_dimension">
                    Quality dimension: <strong>{{ label(issue.quality_dimension) }}</strong>
                  </div>
                  <div v-if="issue.non_quality_issue_type">
                    Non-quality issue type:
                    <strong>{{ label(issue.non_quality_issue_type) }}</strong>
                  </div>
                  <div v-if="issue.related_issue_id">
                    Related issue:
                    <a :href="`#data-issues/${issue.related_issue_id}`"
                      >Issue #{{ issue.related_issue_id }}</a
                    >
                  </div>
                </div>
              </section>
              <section class="issue-panel" aria-labelledby="issue-analysis-title">
                <header class="issue-section-heading">
                  <h2 id="issue-analysis-title">Analysis and acceptance</h2>
                  <button
                    v-if="can('edit')"
                    type="button"
                    class="issue-button"
                    @click="openDialog('analysis')"
                  >
                    <Pencil :size="16" aria-hidden="true" /> Edit
                  </button>
                </header>
                <div v-if="inTriage" class="issue-field-followup">
                  <header class="issue-section-heading">
                    <h3>Severity</h3>
                    <button
                      v-if="can('edit_planning')"
                      type="button"
                      class="issue-button"
                      @click="openDialog('severity')"
                    >
                      <Pencil :size="16" aria-hidden="true" /> Edit severity
                    </button>
                  </header>
                  <p>
                    <span class="issue-pill">{{ label(issue.severity) }}</span>
                  </p>
                </div>
                <div class="issue-field-columns">
                  <section>
                    <h3>Root cause</h3>
                    <p>{{ issue.root_cause || 'Not investigated yet.' }}</p>
                  </section>
                  <section>
                    <h3>Acceptance criteria</h3>
                    <p>{{ issue.acceptance_criteria || 'Define during triage.' }}</p>
                  </section>
                </div>
                <div
                  v-if="
                    issue.resolution_summary ||
                    issue.status === 'IN_PROGRESS' ||
                    issue.status === 'VERIFICATION'
                  "
                  v-show="issue.status !== 'CLOSED'"
                  class="issue-field-followup"
                >
                  <h3>Resolution summary</h3>
                  <p>{{ issue.resolution_summary || 'Record the outcome before verification.' }}</p>
                </div>
              </section>
              <section
                v-if="issue.status === 'CLOSED'"
                class="issue-panel"
                aria-labelledby="issue-resolution-title"
              >
                <header class="issue-section-heading">
                  <h2 id="issue-resolution-title">Resolution</h2>
                </header>
                <p>The final resolution recorded when this issue was closed.</p>
                <dl class="issue-metadata">
                  <div>
                    <dt>Resolved at</dt>
                    <dd>{{ issue.resolved_at ? dateTime(issue.resolved_at) : 'Not recorded' }}</dd>
                  </div>
                  <div>
                    <dt>Resolved by</dt>
                    <dd>{{ issue.resolved_by?.name || 'Not recorded' }}</dd>
                  </div>
                </dl>
                <div class="issue-field-followup">
                  <h3>Resolution summary</h3>
                  <p class="issue-body-text">{{ issue.resolution_summary || 'Not recorded' }}</p>
                </div>
              </section>
              <section
                v-if="issue.verification_result"
                class="issue-panel"
                aria-labelledby="issue-verification-title"
              >
                <header class="issue-section-heading">
                  <h2 id="issue-verification-title">Verification</h2>
                </header>
                <dl class="issue-metadata">
                  <div>
                    <dt>Verification result</dt>
                    <dd>{{ label(issue.verification_result) }}</dd>
                  </div>
                  <div v-if="issue.verification_method">
                    <dt>Verification method</dt>
                    <dd>{{ label(issue.verification_method) }}</dd>
                  </div>
                  <div v-if="issue.verified_at">
                    <dt>Verified</dt>
                    <dd>{{ dateTime(issue.verified_at) }}</dd>
                  </div>
                  <div v-if="issue.closure_outcome">
                    <dt>Closure outcome</dt>
                    <dd>{{ label(issue.closure_outcome) }}</dd>
                  </div>
                </dl>
                <div class="issue-field-followup">
                  <h3>Verification notes</h3>
                  <p class="issue-body-text">{{ issue.verification_notes }}</p>
                </div>
                <div v-if="issue.verification_comments" class="issue-field-followup">
                  <h3>Additional comments</h3>
                  <p class="issue-body-text">{{ issue.verification_comments }}</p>
                </div>
              </section>
              <section v-if="showActions" class="issue-panel" aria-labelledby="issue-actions-title">
                <header class="issue-section-heading">
                  <h2 id="issue-actions-title">Remediation actions ({{ actions.length }})</h2>
                  <button
                    v-if="canManageActions"
                    type="button"
                    class="issue-button"
                    @click="openDialog('action')"
                  >
                    <Plus :size="17" aria-hidden="true" /> Add action
                  </button>
                </header>
                <p v-if="sectionErrors.actions" role="alert">
                  {{ sectionErrors.actions }}
                  <button type="button" @click="loadRelated">Retry</button>
                </p>
                <p v-if="sectionErrors.links" role="alert">
                  {{ sectionErrors.links }}
                  <button type="button" @click="loadRelated">Retry</button>
                </p>
                <p v-else-if="!sectionErrors.actions && !actions.length" class="issue-empty">
                  Plan the work once the issue has been assessed.
                </p>
                <ul v-else class="issue-record-list">
                  <li v-for="action in actions" :key="action.id">
                    <div>
                      <strong>{{ action.title }}</strong>
                      <p>
                        {{ action.assigned_team_name || personName(action.assigned_to_id) }} ·
                        {{ label(action.status) }} ·
                        {{ date(action.target_at) }}
                      </p>
                      <p v-if="action.description">{{ action.description }}</p>
                      <p v-if="action.completion_summary">
                        Completed: {{ action.completion_summary }}
                      </p>
                      <p v-if="action.cancellation_reason">
                        Cancelled: {{ action.cancellation_reason }}
                      </p>
                      <a
                        v-for="link in externalLinks.filter((item) => item.action_id === action.id)"
                        :key="link.id"
                        :href="link.url"
                        target="_blank"
                        rel="noopener noreferrer"
                        >{{ link.external_system }} · {{ link.external_identifier }}</a
                      >
                    </div>
                    <button
                      v-if="canManageActions"
                      type="button"
                      class="issue-button"
                      :aria-label="`Edit ${action.title}`"
                      @click="openDialog('action', '', action)"
                    >
                      Edit
                    </button>
                  </li>
                </ul>
              </section>
              <section class="issue-panel" aria-labelledby="issue-evidence-title">
                <header class="issue-section-heading">
                  <h2 id="issue-evidence-title">Evidence</h2>
                  <button
                    v-if="can('add_evidence')"
                    type="button"
                    class="issue-button"
                    @click="openDialog('evidence')"
                  >
                    <Plus :size="17" aria-hidden="true" /> Add evidence
                  </button>
                </header>
                <p v-if="sectionErrors.evidence" role="alert">
                  {{ sectionErrors.evidence }}
                  <button type="button" @click="loadRelated">Retry</button>
                </p>
                <p v-else-if="!evidence.length" class="issue-empty">
                  No supporting evidence added yet.
                </p>
                <ul v-else class="issue-record-list">
                  <li v-for="item in evidence" :key="item.id" class="issue-evidence-record">
                    <EvidenceImage
                      v-if="
                        item.attachment_filename && /\.(png|jpe?g)$/i.test(item.attachment_filename)
                      "
                      :filename="item.attachment_filename"
                      :issue-id="issueId"
                      :evidence-id="item.id"
                    />
                    <FileText v-else :size="18" aria-hidden="true" />
                    <div>
                      <strong>{{ item.attachment_filename ?? label(item.evidence_type) }}</strong>
                      <p v-if="item.attachment_filename">
                        {{ label(item.evidence_type)
                        }}<template v-if="item.attachment_size_bytes != null">
                          · {{ Math.ceil(item.attachment_size_bytes / 1024) }} KB</template
                        >
                      </p>
                      <p>{{ item.explanation }}</p>
                      <p>{{ personName(item.submitted_by) }} · {{ dateTime(item.created_at) }}</p>
                      <button
                        v-if="item.attachment_filename"
                        type="button"
                        class="issue-button"
                        @click="downloadEvidence(item)"
                      >
                        Download {{ item.attachment_filename }}
                      </button>
                      <a
                        v-if="item.external_url"
                        :href="item.external_url"
                        target="_blank"
                        rel="noopener noreferrer"
                        >Open evidence link</a
                      >
                      <p v-if="item.result_id">Data Quality result #{{ item.result_id }}</p>
                      <p v-if="item.business_term_revision_id">
                        Business Term revision #{{ item.business_term_revision_id }}
                      </p>
                    </div>
                  </li>
                </ul>
              </section>
              <div class="issue-panel issue-discussion">
                <CommentsSection
                  entity-type="data_issue"
                  :entity-id="issue.id"
                  title="Discussion"
                  composer-placeholder="Add a comment…"
                />
              </div>
            </div>
            <aside class="issue-sidebar-stack" aria-label="Issue context and next steps">
              <section class="issue-panel issue-next-step" aria-labelledby="issue-next-title">
                <header class="issue-section-heading">
                  <h2 id="issue-next-title">Next step</h2>
                  <span class="issue-status">{{ friendlyStatus }}</span>
                </header>
                <template v-if="nextStep"
                  ><h3>
                    {{
                      nextStep.label === 'Start triage'
                        ? 'Begin the initial review'
                        : nextStep.label
                    }}
                  </h3>
                  <p>{{ nextStep.instruction }}</p>
                  <ul v-if="blockers.length" class="issue-blockers">
                    <li v-for="item in blockers" :key="item">{{ item }}</li>
                  </ul>
                  <button
                    v-if="nextAllowed"
                    type="button"
                    class="issue-button issue-button--primary issue-button--full"
                    :disabled="
                      verificationSubmitting ||
                      (nextStep.command === 'submit_for_verification' &&
                        (blockers.length > 0 || !!sectionErrors.actions))
                    "
                    @click="
                      nextStep.command === 'start_triage'
                        ? (triageOpen = true)
                        : nextStep.command === 'plan'
                          ? (planningOpen = true)
                          : nextStep.command === 'start'
                            ? (inProgressOpen = true)
                            : ['verify_and_close', 'submit_for_verification'].includes(
                                  nextStep.command,
                                )
                              ? beginVerification()
                              : openDialog('transition', nextStep.command)
                    "
                  >
                    {{ verificationSubmitting ? 'Submitting…' : nextStep.label }}
                    <ArrowRight :size="18" aria-hidden="true" />
                  </button>
                  <button
                    v-else-if="issue.status === 'CLOSED'"
                    type="button"
                    class="issue-button issue-button--primary issue-button--full"
                    disabled
                  >
                    Closed
                  </button>
                  <p v-else class="issue-helper">
                    A domain coordinator can move this issue to the next stage.
                  </p></template
                >
                <p v-if="verificationError" class="issue-form-error" role="alert">
                  {{ verificationError }}
                </p>
                <details v-if="moreActions.length" class="issue-more">
                  <summary class="issue-button issue-button--full">More actions</summary>
                  <div>
                    <button
                      v-for="[command, title] in moreActions"
                      :key="command"
                      type="button"
                      @click="openDialog('transition', command)"
                    >
                      {{ title }}
                    </button>
                  </div>
                </details>
                <p v-if="issue.status === 'NEW'" class="issue-helper">
                  Starting triage does not assign an owner.
                </p>
              </section>
              <section class="issue-panel" aria-labelledby="issue-accountability-title">
                <header class="issue-section-heading">
                  <h2 id="issue-accountability-title">Accountability</h2>
                  <button
                    v-if="can('edit')"
                    type="button"
                    class="issue-button"
                    @click="openDialog('suggestion')"
                  >
                    Edit suggestion
                  </button>
                  <button
                    v-if="!inTriage && can('assign')"
                    type="button"
                    class="issue-button"
                    @click="openDialog('assign')"
                  >
                    <Pencil :size="16" aria-hidden="true" /> Edit
                  </button>
                </header>
                <dl class="issue-metadata">
                  <div>
                    <dt>Accountable owner</dt>
                    <dd>
                      {{
                        issue.owner ? (people[issue.owner.id] ?? issue.owner.name) : 'Unassigned'
                      }}
                    </dd>
                  </div>
                  <div v-if="issue.suggested_assignee_id">
                    <dt>Suggested assignee</dt>
                    <dd>{{ personName(issue.suggested_assignee_id) }}</dd>
                  </div>
                </dl>
                <p v-if="!issue.owner" class="issue-assignment-notice">
                  <strong>Awaiting assignment</strong><br />Routed to
                  {{ issue.data_domain.name }} triage.
                </p>
                <dl class="issue-metadata">
                  <div>
                    <dt>Data domain</dt>
                    <dd>
                      <a :href="`#domains/${issue.data_domain.id}`">{{ issue.data_domain.name }}</a>
                    </dd>
                  </div>
                  <div>
                    <dt>Reporter</dt>
                    <dd>
                      {{
                        issue.reporter
                          ? (people[issue.reporter.id] ?? issue.reporter.name)
                          : 'System'
                      }}
                    </dd>
                  </div>
                </dl>
              </section>
              <section class="issue-panel" aria-labelledby="issue-planning-title">
                <header class="issue-section-heading">
                  <h2 id="issue-planning-title">Planning</h2>
                  <button
                    v-if="!inTriage && can('edit_planning')"
                    type="button"
                    class="issue-button"
                    @click="
                      issue.status === 'PLANNED' ? (planningOpen = true) : openDialog('planning')
                    "
                  >
                    <Pencil :size="16" aria-hidden="true" /> Edit
                  </button>
                </header>
                <dl class="issue-metadata">
                  <div v-if="!inTriage">
                    <dt>Severity</dt>
                    <dd>
                      <span class="issue-pill">{{ label(issue.severity) }}</span>
                    </dd>
                  </div>
                  <div>
                    <dt>Priority</dt>
                    <dd>{{ label(issue.priority) }}</dd>
                  </div>
                  <div>
                    <dt>Target date</dt>
                    <dd>
                      {{ date(issue.target_at)
                      }}<span v-if="issue.overdue" class="issue-overdue">Overdue</span>
                    </dd>
                  </div>
                  <div>
                    <dt>Blocking</dt>
                    <dd>{{ issue.blocked ? issue.blocked_reason : 'Not blocked' }}</dd>
                  </div>
                </dl>
                <div v-if="issue.remediation_approach" class="issue-field-followup">
                  <h3>Remediation approach</h3>
                  <p class="issue-body-text">{{ issue.remediation_approach }}</p>
                </div>
                <div v-if="issue.responsible_team_name" class="issue-field-followup">
                  <h3>Responsible team</h3>
                  <p>{{ issue.responsible_team_name }}</p>
                </div>
                <div
                  v-if="issue.has_dependencies !== null && issue.has_dependencies !== undefined"
                  class="issue-field-followup"
                >
                  <h3>Dependencies / blockers</h3>
                  <p class="issue-body-text">
                    {{
                      issue.has_dependencies
                        ? issue.dependency_description || 'Dependencies recorded without details.'
                        : 'No dependencies recorded.'
                    }}
                  </p>
                </div>
                <div v-if="issue.planning_notes" class="issue-field-followup">
                  <h3>Planning notes</h3>
                  <p class="issue-body-text">{{ issue.planning_notes }}</p>
                </div>
              </section>
              <section class="issue-panel" aria-labelledby="issue-record-title">
                <header class="issue-section-heading">
                  <h2 id="issue-record-title">Record details</h2>
                </header>
                <dl class="issue-metadata">
                  <div>
                    <dt>Created</dt>
                    <dd>{{ dateTime(issue.created_at) }}</dd>
                  </div>
                  <div>
                    <dt>Updated</dt>
                    <dd>{{ dateTime(issue.updated_at) }}</dd>
                  </div>
                  <!-- Last seen uses the failure time supplied by the check. -->
                  <div v-if="issue.quality_last_seen_at">
                    <dt>Last seen</dt>
                    <dd>{{ dateTime(issue.quality_last_seen_at) }}</dd>
                  </div>
                  <div>
                    <dt>Origin</dt>
                    <dd>
                      {{
                        issue.origin === 'DQ_MONITORING'
                          ? 'Data Quality monitoring'
                          : label(issue.origin)
                      }}
                    </dd>
                  </div>
                </dl>
                <button type="button" class="issue-copy" @click="copyIssueLink">
                  <Link2 :size="17" aria-hidden="true" /> Copy issue link
                </button>
                <button
                  type="button"
                  class="issue-copy"
                  :title="issue.reference"
                  @click="copy(issue.reference)"
                >
                  Copy full reference
                </button>
              </section>
            </aside>
          </div>
        </div>
      </template>
    </div>
    <HistoryDetailsDialog
      v-if="historySelection && issue"
      :issue-id="issue.id"
      :selection="historySelection"
      @close="historySelection = null" />
    <DataIssueTriageDialog
      v-if="triageOpen && issue"
      :issue="issue"
      :suggested-person="personName(issue.suggested_assignee_id)"
      @close="triageOpen = false"
      @completed="completedTriage" />
    <PlanningDialog
      v-if="planningOpen && issue"
      :issue="issue"
      :people="people"
      :triage-event="triageEvent"
      :existing-actions="actions"
      @close="planningOpen = false"
      @completed="completedPlanning" />
    <InProgressDialog
      v-if="inProgressOpen && issue"
      :issue-id="issue.id"
      :version="issue.version"
      :responsible-owner="issue.owner ? (people[issue.owner.id] ?? issue.owner.name) : 'Unassigned'"
      :target-resolution-date="date(issue.target_at)"
      :priority="label(issue.priority)"
      :remediation-action-count="sectionErrors.actions ? null : actions.length"
      @close="inProgressOpen = false"
      @completed="completedRemediation" />
    <VerificationDialog
      v-if="verificationOpen && issue"
      :issue="issue"
      :actions="actions"
      :people="people"
      :actions-unavailable="!!sectionErrors.actions"
      :format-date="date"
      @close="verificationOpen = false"
      @completed="completedVerification" />
    <LifecycleStageDetailsDialog
      v-if="historicalStage && issue"
      :issue-id="issue.id"
      :stage="historicalStage"
      @close="historicalStage = null" />
    <MarketplaceDialog
      v-if="dialog && issue"
      class="subtle-control-focus"
      :title="
        dialog === 'transition'
          ? label(transition)
          : dialog === 'action'
            ? editingAction
              ? 'Edit action'
              : 'Add action'
            : `Edit ${dialog}`
      "
      entity-type="data_issue"
      :busy="saving"
      @close="closeDialog"
    >
      <ContributionNotice :message="contributions.message.value" />
      <form class="issue-edit-form" @submit.prevent="save">
        <p v-if="formError" role="alert" class="issue-form-error">
          {{ formError }}
          <button v-if="conflict" type="button" @click="refreshAfterConflict">
            Refresh issue and review draft
          </button>
        </p>
        <template v-if="dialog === 'problem'"
          ><label
            >Description<textarea
              v-model="draft.description"
              required
              maxlength="10000"
              rows="5"
            /></label
          ><label
            >Expected outcome<textarea
              v-model="draft.expected_state"
              maxlength="10000"
              rows="3"
            /></label
          ><label
            >Business impact<textarea
              v-model="draft.business_impact"
              maxlength="10000"
              rows="3"
            /></label
        ></template>
        <template v-else-if="dialog === 'analysis'"
          ><label
            >Root cause<textarea v-model="draft.root_cause" maxlength="10000" rows="3" /></label
          ><label
            >Acceptance criteria<textarea
              v-model="draft.acceptance_criteria"
              maxlength="10000"
              rows="3"
            /></label
          ><label
            >Resolution summary<textarea
              v-model="draft.resolution_summary"
              maxlength="10000"
              rows="3"
            /></label
        ></template>
        <template v-else-if="dialog === 'severity'">
          <label
            >Severity<select v-model="draft.severity">
              <option
                v-for="value in ['low', 'medium', 'high', 'critical']"
                :key="value"
                :value="value"
              >
                {{ label(value) }}
              </option>
            </select></label
          >
        </template>
        <template v-else-if="dialog === 'planning'"
          ><label
            >Severity<select v-model="draft.severity">
              <option
                v-for="value in ['low', 'medium', 'high', 'critical']"
                :key="value"
                :value="value"
              >
                {{ label(value) }}
              </option>
            </select></label
          ><label
            >Priority<select v-model="draft.priority">
              <option
                v-for="value in ['low', 'medium', 'high', 'critical']"
                :key="value"
                :value="value"
              >
                {{ label(value) }}
              </option>
            </select></label
          ><MarketplaceDateField
            id="issue-planning-target"
            v-model="draft.target_at"
            label="Target date"
          />
        </template>
        <template v-else-if="dialog === 'assign'"
          ><AppSelect
            id="issue-accountable-owner"
            v-model="draft.owner_id"
            label="Accountable owner"
            :options="candidateOptions"
            :remote-search="searchCandidateOptions"
            searchable
            required
            search-placeholder="Search names or roles" />
          <label>Reason<textarea v-model="draft.reason" required maxlength="2000" rows="3" /></label
        ></template>
        <template v-else-if="dialog === 'suggestion'">
          <AppSelect
            id="issue-suggested-assignee"
            v-model="draft.suggested_assignee_id"
            label="Suggested assignee"
            :options="[unassignedCandidate, ...candidateOptions]"
            :pinned-options="[unassignedCandidate]"
            :remote-search="searchCandidateOptions"
            searchable
            search-placeholder="Search names or roles"
          />
        </template>
        <template v-else-if="dialog === 'action'"
          ><label>Action title<input v-model="draft.action_title" required maxlength="255" /></label
          ><label
            >Description<textarea
              v-model="draft.action_description"
              maxlength="10000"
              rows="3"
            /></label
          ><AppSelect
            id="issue-action-assignee"
            v-model="draft.action_assignee"
            label="Assignee"
            :options="[unassignedCandidate, ...actionTeamOption, ...candidateOptions]"
            :pinned-options="[unassignedCandidate, ...actionTeamOption]"
            :remote-search="searchCandidateOptions"
            searchable
            search-placeholder="Search names or roles" />
          <MarketplaceDateField
            id="issue-action-target"
            v-model="draft.target_at"
            label="Target date" />
          <template v-if="editingAction"
            ><label
              >Status<select v-model="draft.action_status">
                <option
                  v-for="value in ['TODO', 'IN_PROGRESS', 'BLOCKED', 'DONE', 'CANCELLED']"
                  :key="value"
                  :value="value"
                >
                  {{ label(value) }}
                </option>
              </select></label
            ><label v-if="draft.action_status === 'DONE'"
              >Completion summary<textarea
                v-model="draft.completion_summary"
                required
                maxlength="10000"
                rows="3"
              /></label
            ><label v-if="draft.action_status === 'CANCELLED'"
              >Cancellation reason<textarea
                v-model="draft.cancellation_reason"
                required
                maxlength="10000"
                rows="3"
              /></label></template
        ></template>
        <template v-else-if="dialog === 'evidence'"
          ><label
            >Purpose<select v-model="draft.evidence_type">
              <option value="LINK">Link</option>
              <option value="INVESTIGATION">Investigation</option>
              <option value="REMEDIATION">Remediation</option>
              <option value="VERIFICATION">Verification</option>
            </select></label
          ><label
            >Description<textarea
              v-model="draft.evidence_explanation"
              required
              maxlength="10000"
              rows="3"
            /></label
          ><label
            >Evidence URL<input
              v-model="draft.evidence_url"
              type="url"
              placeholder="https://…"
              :required="draft.evidence_type === 'VERIFICATION'" /></label
        ></template>
        <template v-else-if="dialog === 'transition'"
          ><p>{{ stages[issue.status]?.instruction ?? 'Confirm this issue workflow change.' }}</p>
          <template v-if="transition === 'plan'"
            ><AppSelect
              id="issue-plan-owner"
              v-model="draft.owner_id"
              label="Accountable owner"
              :options="candidateOptions"
              :remote-search="searchCandidateOptions"
              searchable
              required
              search-placeholder="Search names or roles" />
            <label
              >Issue type<select v-model="draft.category" required>
                <option value="">Choose a type</option>
                <option
                  v-for="value in [
                    'QUALITY',
                    'COVERAGE',
                    'SEMANTICS',
                    'GOVERNANCE',
                    'PRODUCT_CONTRACT',
                    'ACCESS',
                  ]"
                  :key="value"
                  :value="value"
                >
                  {{ label(value) }}
                </option>
              </select></label
            ><label
              >Acceptance criteria<textarea
                v-model="draft.acceptance_criteria"
                required
                maxlength="10000"
                rows="3"
              /></label></template
          ><template v-if="transition === 'close'"
            ><label
              >Closure outcome<select v-model="draft.outcome">
                <option value="INVALID">Invalid</option>
                <option value="WITHDRAWN">Withdrawn</option>
                <option value="DUPLICATE">Duplicate</option>
              </select></label
            >
            <div v-if="draft.outcome === 'DUPLICATE'" class="issue-duplicate-picker">
              <label
                >Existing issue ID<input
                  v-model="draft.duplicate_of_id"
                  type="number"
                  min="1"
                  required
                  @input="selectedDuplicate = null"
              /></label>
              <button
                type="button"
                class="issue-button"
                :disabled="saving"
                @click="issueFinderOpen = true"
              >
                <Search aria-hidden="true" /> Find issue
              </button>
              <p v-if="selectedDuplicate" class="issue-helper">
                {{ selectedDuplicate.reference }} · {{ selectedDuplicate.title }}
              </p>
            </div></template
          ><template v-if="transition === 'reopen'"
            ><label
              >Reopen to<select v-model="draft.reopen_status">
                <option value="TRIAGE">Triage</option>
                <option value="IN_PROGRESS">In progress</option>
              </select></label
            ></template
          ><MarketplaceDateField
            v-if="transition === 'accept_risk'"
            id="issue-risk-review"
            v-model="draft.review_at"
            label="Review date" />
          <label v-if="transition !== 'start_triage'"
            >{{ transition === 'accept_risk' ? 'Rationale' : 'Reason'
            }}<textarea v-model="draft.reason" required maxlength="2000" rows="3" /></label
        ></template>
        <div class="issue-edit-actions">
          <button type="button" class="issue-button" :disabled="saving" @click="closeDialog">
            Cancel</button
          ><button
            type="submit"
            class="issue-button issue-button--primary"
            :disabled="!contributions.allowed.value || saving"
          >
            {{ saving ? 'Saving…' : dialog === 'transition' ? 'Confirm' : 'Save' }}
          </button>
        </div>
      </form>
    </MarketplaceDialog>
    <SimilarDataIssueDialog
      v-if="issueFinderOpen && dialog === 'transition' && transition === 'close' && issue"
      :issue="issue"
      @close="issueFinderOpen = false"
      @selected="selectDuplicate"
  /></MarketplacePage>
</template>

<style scoped>
/* Keep issue selection beside the existing closure reference and preserve manual entry. */
.issue-duplicate-picker {
  display: grid;
  gap: var(--space-2);
}
.issue-duplicate-picker .issue-button {
  justify-self: start;
}
.issue-detail-page {
  color: var(--fg-primary);
  min-width: 0;
}
.issue-detail-hero :deep(.marketplace-page-header) {
  margin-bottom: 0;
}
.issue-detail-content {
  display: block;
  min-height: 0;
  padding: var(--space-5) var(--space-4) var(--space-8);
}
.issue-notice {
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--entity-data-domain-background);
  color: var(--entity-data-domain-color);
}
.issue-panel {
  min-width: 0;
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.issue-panel h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-section-heading);
}
.issue-workspace {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(18rem, 1fr);
  align-items: start;
  gap: var(--space-5);
}
.issue-main-stack,
.issue-sidebar-stack {
  display: grid;
  align-content: start;
  min-width: 0;
  gap: var(--space-4);
}
.issue-section-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin-bottom: var(--space-4);
}
.issue-section-heading h2 {
  margin: 0;
}
.issue-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  min-height: var(--form-select-height);
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-heading);
  font: inherit;
  font-size: var(--font-size-small);
  font-weight: 600;
  cursor: pointer;
}
.issue-button:hover:not(:disabled) {
  border-color: var(--border-hover);
  background: var(--bg-hover);
}
.issue-button--primary {
  border-color: var(--action-bg);
  background: var(--action-bg);
  color: var(--action-text);
}
.issue-button--primary:hover:not(:disabled) {
  background: var(--action-bg-hover);
  color: var(--action-text);
}
.issue-button--full {
  width: 100%;
}
.issue-button:disabled {
  /* Disabled actions keep the same readable foreground. */
  opacity: 1;
  cursor: not-allowed;
}
.issue-button:focus-visible,
.issue-copy:focus-visible,
.issue-recurrence a:focus-visible,
.issue-more button:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.issue-body-text,
.issue-panel p {
  line-height: var(--line-height-body);
  overflow-wrap: anywhere;
}
.issue-field-columns {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-5);
  margin-top: var(--space-5);
}
.issue-field-columns > section + section {
  padding-left: var(--space-5);
  border-left: var(--border-width) solid var(--border-default);
}
.issue-field-columns h3,
.issue-field-followup h3,
.issue-next-step h3 {
  margin: 0 0 var(--space-2);
  color: var(--fg-heading);
  font-size: var(--font-size-small);
}
.issue-field-columns p,
.issue-field-followup p {
  margin: 0;
}
.issue-field-followup {
  margin-top: var(--space-4);
}
.issue-subjects {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-4);
  margin-top: var(--space-5);
  padding-top: var(--space-4);
  border-top: var(--border-width) solid var(--border-default);
  font-size: var(--font-size-small);
  overflow-wrap: anywhere;
}
.issue-subjects > div,
.issue-copy {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.issue-subjects a,
.issue-metadata a,
.issue-recurrence a,
.issue-record-list a,
.issue-copy {
  color: var(--link-color);
}
.issue-subjects a:hover,
.issue-metadata a:hover,
.issue-recurrence a:hover,
.issue-record-list a:hover,
.issue-copy:hover {
  color: var(--link-hover);
  text-decoration: underline;
}
.issue-empty {
  margin: 0;
  padding: var(--space-4);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
}
.issue-record-list,
.issue-history ol {
  display: grid;
  gap: var(--space-3);
  list-style: none;
  padding: 0;
  margin: 0;
}
.issue-record-list li {
  display: flex;
  align-items: start;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-3);
  border-bottom: var(--border-width) solid var(--border-default);
}
.issue-evidence-record > div:last-child {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}
@media (max-width: 600px) {
  .issue-record-list .issue-evidence-record {
    flex-wrap: wrap;
  }
  .issue-evidence-record > div:last-child {
    flex-basis: 100%;
  }
}
.issue-record-list li:last-child {
  border-bottom: 0;
}
.issue-record-list p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.issue-status,
.issue-pill {
  display: inline-flex;
  padding: var(--space-1) var(--space-3);
  border-radius: var(--radius-pill);
  background: var(--entity-data-domain-background);
  color: var(--entity-data-domain-color);
  font-size: var(--font-size-caption);
  font-weight: 700;
}
.issue-next-step > p {
  margin: var(--space-2) 0 var(--space-4);
  color: var(--fg-secondary);
}
.issue-helper {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.issue-blockers {
  padding-left: var(--space-4);
  color: var(--status-warning);
  font-size: var(--font-size-small);
}
.issue-more {
  margin-top: var(--space-2);
}
.issue-more summary {
  list-style: none;
}
.issue-more > div {
  display: grid;
  gap: var(--space-1);
  padding: var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.issue-more button {
  padding: var(--space-2);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-primary);
  text-align: left;
  cursor: pointer;
}
.issue-more button:hover {
  background: var(--bg-hover);
}
.issue-metadata {
  display: grid;
  gap: var(--space-3);
  margin: 0;
}
.issue-metadata > div {
  display: grid;
  grid-template-columns: minmax(7rem, 0.8fr) minmax(0, 1.2fr);
  gap: var(--space-3);
}
.issue-metadata dt {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.issue-metadata dd {
  margin: 0;
  overflow-wrap: anywhere;
}
.issue-assignment-notice {
  /* Separate the assignment state from the owner and domain details around it. */
  margin-block: var(--space-4);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--status-warning-bg);
  color: var(--status-warning);
}
.issue-overdue {
  display: block;
  margin-top: var(--space-1);
  color: var(--status-danger);
  font-size: var(--font-size-caption);
}
.issue-copy {
  display: flex;
  margin-top: var(--space-2);
  padding: var(--space-2) 0;
  border: 0;
  background: transparent;
  cursor: pointer;
  font: inherit;
}
.issue-history ol {
  margin: var(--space-4) 0;
}
.issue-history {
  width: 100%;
}
.issue-recurrence {
  margin-block-end: var(--space-3);
}
.issue-recurrence a {
  text-decoration: underline;
}
.issue-history li {
  padding: 0;
}
.history-line-item {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-3);
  width: 100%;
  padding: var(--space-4);
  border: 0;
  border-left: var(--focus-width) solid var(--entity-data-domain-color);
  background: var(--bg-canvas);
  color: var(--fg-primary);
  text-align: left;
  cursor: pointer;
  font: inherit;
}
.history-line-item:hover,
.history-line-item[aria-current='true'] {
  background: var(--status-info-bg);
}
.history-line-item:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--space-1);
}
.history-line-item__content {
  min-width: 0;
  overflow-wrap: anywhere;
}
.history-line-item__icon {
  color: var(--entity-data-domain-color);
  box-sizing: content-box;
  padding: var(--space-3);
  border-radius: var(--radius-pill);
  background: var(--status-info-bg);
}
.history-line-item__comment {
  margin-top: var(--space-1);
}
.history-line-item strong {
  color: var(--fg-heading);
}
.issue-history li span {
  display: block;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.issue-history li p {
  margin: var(--space-2) 0 0;
}
.issue-discussion :deep(.comments-section) {
  border: 0;
  padding: 0;
}
.issue-edit-form {
  display: grid;
  gap: var(--space-4);
}
.issue-edit-form label {
  display: grid;
  gap: var(--space-2);
  color: var(--fg-heading);
  font-weight: 600;
}
.issue-edit-form :is(input, select, textarea) {
  width: 100%;
  min-height: var(--form-select-height);
  padding: var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
}
.issue-edit-form :is(input, select, textarea):focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.issue-edit-actions {
  display: flex;
  justify-content: end;
  gap: var(--space-3);
}
.issue-form-error {
  color: var(--status-danger);
}
@media (max-width: 900px) {
  .issue-workspace {
    grid-template-columns: minmax(0, 1fr);
  }
  .issue-sidebar-stack {
    order: -1;
  }
}
@media (max-width: 600px) {
  .issue-detail-content {
    padding-inline: var(--space-3);
  }
  .issue-panel {
    padding: var(--space-4);
  }
  .issue-field-columns {
    grid-template-columns: 1fr;
  }
  .issue-field-columns > section + section {
    padding: var(--space-4) 0 0;
    border-left: 0;
    border-top: var(--border-width) solid var(--border-default);
  }
}
</style>

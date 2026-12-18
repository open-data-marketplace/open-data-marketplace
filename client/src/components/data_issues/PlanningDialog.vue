<script setup lang="ts">
import { useContributionDomainOptions } from '../../composables/useContributionDomainOptions';
import { useContributionAccess } from '../../composables/useContributionAccess';
import ContributionNotice from '../shared/ContributionNotice.vue';
import './forms.css';
import { computed, nextTick, onBeforeUnmount, reactive, ref } from 'vue';
import {
  CalendarDays,
  ExternalLink,
  GripVertical,
  Info,
  Lightbulb,
  Plus,
  Sparkles,
  Trash2,
  X,
} from '@lucide/vue';
import type { IssueDetail } from '../../services/generated/issue_detail';
import type { EventRead } from '../../services/generated/event_read';
import type { ActionRead } from '../../services/generated/action_read';
import type { CompletePlanningCommand } from '../../services/generated/complete_planning_command';
import {
  completeIssuePlanning,
  issueTargetDate,
  suggestIssueActions,
} from '../../services/dataIssues';
import { ApiError } from '../../services/auth';
import AppSelect, { type AppSelectOption } from '../shared/AppSelect.vue';
import MarketplaceDateField from '../shared/MarketplaceDateField.vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';

const props = defineProps<{
  issue: IssueDetail;
  people: Record<number, string>;
  triageEvent?: EventRead;
  existingActions?: ActionRead[];
}>();
const emit = defineEmits<{ close: []; completed: [issue: IssueDetail] }>();
const saving = ref(false);
const saveError = ref('');
const saveErrorElement = ref<HTMLParagraphElement | null>(null);
const conflict = ref(false);
const reviewedVersion = props.issue.version;
const revising = props.issue.status === 'PLANNED';
const form = ref<HTMLFormElement | null>(null);
const addButton = ref<HTMLButtonElement | null>(null);
const submitted = ref(false);
const generating = ref(false);
const generationError = ref('');
const generationMessage = ref('');
const suggestedPeople = ref<Record<string, string>>({});
let generationController: AbortController | undefined;
onBeforeUnmount(() => generationController?.abort());

function relativeDate(value: string | undefined, days: number): string {
  // Sample action dates follow the current issue target, or today's calendar when it is unset.
  const date = value ? new Date(`${value}T12:00:00`) : new Date();
  date.setDate(date.getDate() + days);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
}
const initialTarget = props.issue.target_at?.slice(0, 10) || relativeDate(undefined, 28);
const draft = reactive({
  approach:
    props.issue.remediation_approach ??
    'Align the cession definitions with the source system, correct the identifier mapping and rerun validation for the affected recovery records.',
  domain: String(props.issue.data_domain.id),
  owner: String(props.issue.owner?.id ?? props.issue.suggested_assignee_id ?? ''),
  team: props.issue.responsible_team_name ?? '',
  priority: props.issue.priority?.toLowerCase() || 'medium',
  target: initialTarget,
  dependencies: props.issue.has_dependencies ? 'yes' : 'no',
  blockers: props.issue.dependency_description ?? '',
  notes: props.issue.planning_notes ?? '',
});
type ActionDraft = {
  id: number;
  recordId: number | null;
  text: string;
  owner: string;
  target: string;
};
const retainedActions = (props.existingActions ?? []).filter((row) => row.status !== 'CANCELLED');
// Existing work is reviewed in place; suggested rows are created only after explicit completion.
const actions = ref<ActionDraft[]>(
  retainedActions.length || revising
    ? retainedActions.map((row, index) => ({
        id: index + 1,
        recordId: row.id,
        text: row.title,
        owner: row.assigned_team_name
          ? `team:${row.assigned_team_name}`
          : row.assigned_to_id
            ? `person:${row.assigned_to_id}`
            : '',
        target: row.target_at?.slice(0, 10) ?? '',
      }))
    : [
        {
          id: 1,
          recordId: null,
          text: 'Correct treaty identifier mapping',
          owner: 'team:Data Engineering',
          target: relativeDate(initialTarget, -4),
        },
        {
          id: 2,
          recordId: null,
          text: 'Re-run DQ validation for affected records',
          owner: `team:${props.issue.data_domain.name} Data Stewards`,
          target: initialTarget,
        },
      ],
);
let nextActionId = actions.value.length + 1;
const removedActionIds = ref<number[]>([]);
const teams = [
  ...new Set([
    'Data Engineering',
    `${props.issue.data_domain.name} Data Stewards`,
    'Data Operations',
    ...(props.issue.responsible_team_name ? [props.issue.responsible_team_name] : []),
    ...retainedActions.flatMap((row) => (row.assigned_team_name ? [row.assigned_team_name] : [])),
  ]),
].map((name) => ({ value: name, label: name }));
const allDomainOptions = computed<AppSelectOption<string>[]>(() => [
  { value: String(props.issue.data_domain.id), label: props.issue.data_domain.name },
  ...props.issue.subjects
    .filter(
      (subject) =>
        subject.subject_type === 'data_domain' && subject.subject_id !== props.issue.data_domain.id,
    )
    .map((subject) => ({ value: String(subject.subject_id), label: subject.name })),
]);
const owners = computed<AppSelectOption<string>[]>(() => {
  // Resolve labels locally, including suggested owners absent from the detail page's loaded identities.
  const people = new Map(Object.entries(props.people));
  for (const [id, name] of Object.entries(suggestedPeople.value)) people.set(id, name);
  if (props.issue.owner) people.set(String(props.issue.owner.id), props.issue.owner.name);
  if (props.issue.suggested_assignee_id && !people.has(String(props.issue.suggested_assignee_id)))
    people.set(
      String(props.issue.suggested_assignee_id),
      `Person #${props.issue.suggested_assignee_id}`,
    );
  const options = [...people].map(([value, label]) => ({ value, label, avatarName: label }));
  return options;
});
const clearOwner = [{ value: '', label: 'Select an owner' }];
const actionOwners = computed<AppSelectOption<string>[]>(() => [
  { value: '', label: 'Unassigned' },
  ...owners.value.map((owner) => ({ ...owner, value: `person:${owner.value}` })),
  ...teams.map((team) => ({ ...team, value: `team:${team.value}` })),
]);
const priorities = [
  { value: 'low', label: 'Low' },
  { value: 'medium', label: 'Medium' },
  { value: 'high', label: 'High' },
  { value: 'critical', label: 'Critical' },
] satisfies AppSelectOption<CompletePlanningCommand['priority']>[];
const affected = computed(
  () =>
    (props.issue.primary_subject?.subject_type !== 'data_domain'
      ? props.issue.primary_subject
      : null) ??
    props.issue.subjects.find((subject) => subject.subject_type !== 'data_domain') ??
    props.issue.primary_subject,
);
const summary = computed(() => [
  { label: 'Issue ID', value: props.issue.reference },
  { label: 'Type', value: props.issue.category ? humanize(props.issue.category) : 'Unclassified' },
  { label: 'Reporter', value: props.issue.reporter?.name ?? 'Not available' },
  { label: 'Created', value: dateTime(props.issue.created_at) },
  { label: 'Data domain', value: props.issue.data_domain.name },
  ...(affected.value ? [{ label: 'Affected entity', value: affected.value.name }] : []),
]);
function humanize(value: string): string {
  return value
    .toLowerCase()
    .replace(/_/g, ' ')
    .replace(/^./, (letter) => letter.toUpperCase());
}
function dateTime(value: string): string {
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(
    new Date(value),
  );
}
const errors = computed(() => {
  const fields = new Map<string, string>();
  if (!draft.approach.trim()) fields.set('planning-approach', 'Describe the remediation approach.');
  else if (draft.approach.length > 1000)
    fields.set('planning-approach', 'Use at most 1,000 characters.');
  if (!draft.domain) fields.set('planning-domain', 'Choose a responsible domain.');
  if (!draft.owner) fields.set('planning-owner', 'Choose a responsible owner.');
  if (!draft.priority) fields.set('planning-priority', 'Choose a priority.');
  if (!draft.target) fields.set('planning-target', 'Choose a target resolution date.');
  for (const action of actions.value)
    if (!action.text.trim())
      fields.set(`planning-action-${action.id}`, 'Describe this action or remove it.');
    else if (action.text.length > 255)
      fields.set(`planning-action-${action.id}`, 'Use at most 255 characters.');
  if (draft.dependencies === 'yes' && draft.blockers.length > 1000)
    fields.set('planning-blockers', 'Use at most 1,000 characters.');
  if (draft.notes.length > 1000) fields.set('planning-notes', 'Use at most 1,000 characters.');
  return fields;
});
function errorFor(id: string): string {
  return submitted.value ? (errors.value.get(id) ?? '') : '';
}
function targetDate(value: string, original?: string | null): string | null {
  // An unchanged calendar date must not silently change the saved instant or create a version.
  return original && original.slice(0, 10) === value ? original : issueTargetDate(value);
}
async function validatePreview() {
  // Keep the reviewed version and draft intact until one atomic completion succeeds.
  if (saving.value || generating.value || conflict.value) return;
  submitted.value = true;
  if (errors.value.size) {
    await nextTick();
    const first = errors.value.keys().next().value;
    form.value?.querySelector<HTMLElement>(`[id="${first}"]`)?.focus();
    return;
  }
  const priority = priorities.find((option) => option.value === draft.priority);
  const target = targetDate(draft.target, props.issue.target_at);
  if (!priority || !target) {
    saveError.value = 'Review the priority and target resolution date.';
    return;
  }
  saving.value = true;
  saveError.value = '';
  try {
    if (!(await contributions.check())) return;
    const updated = await completeIssuePlanning(props.issue.id, {
      expected_version: reviewedVersion,
      remediation_approach: draft.approach,
      data_domain_id: Number(draft.domain),
      owner_id: Number(draft.owner),
      responsible_team_name: draft.team || null,
      priority: priority.value,
      target_at: target,
      has_dependencies: draft.dependencies === 'yes',
      dependency_description: draft.blockers || null,
      planning_notes: draft.notes || null,
      actions: actions.value.map((row) => ({
        id: row.recordId,
        title: row.text,
        assigned_to_id: row.owner.startsWith('person:') ? Number(row.owner.slice(7)) : null,
        assigned_team_name: row.owner.startsWith('team:') ? row.owner.slice(5) : null,
        target_at: targetDate(
          row.target,
          retainedActions.find((action) => action.id === row.recordId)?.target_at,
        ),
      })),
      removed_action_ids: removedActionIds.value,
    });
    emit('completed', updated);
  } catch (error) {
    conflict.value = error instanceof ApiError && error.status === 409;
    saveError.value = conflict.value
      ? 'This issue changed while you were planning. Discard changes and reload the page before trying again.'
      : error instanceof Error
        ? error.message
        : 'Planning could not be saved. Your entries are kept.';
  } finally {
    saving.value = false;
    if (saveError.value) {
      await nextTick();
      saveErrorElement.value?.focus();
    }
  }
}
function discard() {
  if (!saving.value) {
    generationController?.abort();
    emit('close');
  }
}
async function generateActions() {
  // Only successful suggestions replace unsaved drafts; existing work keeps its identity and history.
  if (saving.value || generating.value || conflict.value) return;
  generating.value = true;
  generationError.value = '';
  generationMessage.value = '';
  const controller = new AbortController();
  generationController = controller;
  let suggestedActionId: number | undefined;
  try {
    const suggestion = await suggestIssueActions(
      props.issue.id,
      { expected_version: reviewedVersion },
      controller.signal,
    );
    if (controller.signal.aborted) return;
    for (const action of suggestion.actions) {
      if (action.assigned_to_id !== null && action.assigned_to_name !== null)
        suggestedPeople.value[String(action.assigned_to_id)] = action.assigned_to_name;
    }
    const savedActions = actions.value.filter((action) => action.recordId !== null);
    actions.value = [
      ...savedActions,
      ...suggestion.actions.map((action) => ({
        id: nextActionId++,
        recordId: null,
        text: action.title,
        owner: action.assigned_to_id !== null ? `person:${action.assigned_to_id}` : '',
        target: action.target_date,
      })),
    ];
    generationMessage.value = `${suggestion.actions.length} AI suggestions added. Review the actions, proposed owners and estimated target dates before saving.`;
    suggestedActionId = actions.value[savedActions.length].id;
  } catch (error) {
    if (controller.signal.aborted) return;
    conflict.value = error instanceof ApiError && error.status === 409;
    generationError.value = conflict.value
      ? 'This issue changed or is no longer ready for planning. Discard changes and reload before trying again.'
      : error instanceof Error
        ? error.message
        : 'Actions could not be generated. Your entries are kept.';
  } finally {
    generating.value = false;
    generationController = undefined;
  }
  if (suggestedActionId !== undefined) {
    // Restore interaction before focusing the first suggestion; inert controls cannot receive focus.
    await nextTick();
    form.value?.querySelector<HTMLInputElement>(`#planning-action-${suggestedActionId}`)?.focus();
  }
}
async function addAction() {
  if (generating.value) return;
  const id = nextActionId++;
  actions.value.push({ id, recordId: null, text: '', owner: '', target: '' });
  await nextTick();
  form.value?.querySelector<HTMLInputElement>(`#planning-action-${id}`)?.focus();
}
async function removeAction(index: number) {
  if (generating.value) return;
  // Stable identities keep another row's owner and calendar attached to the right action.
  const removed = actions.value.splice(index, 1)[0];
  if (removed.recordId !== null) removedActionIds.value.push(removed.recordId);
  await nextTick();
  const next = actions.value[Math.min(index, actions.value.length - 1)];
  if (next) form.value?.querySelector<HTMLInputElement>(`#planning-action-${next.id}`)?.focus();
  else addButton.value?.focus();
}
function closeOnEscape(event: KeyboardEvent) {
  // Selects consume Escape locally; the calendar consumes it later at document level.
  if (
    event.defaultPrevented ||
    (event.currentTarget instanceof Element &&
      event.currentTarget.querySelector('.marketplace-date-field__panel'))
  )
    return;
  event.preventDefault();
  discard();
}
// Lifecycle forms retain their entered draft when Quality & remediation becomes restricted.
const contributions = useContributionAccess('data_issue', () => ({
  domainId: props.issue.data_domain.id,
}));
const domains = useContributionDomainOptions(
  'data_issue',
  () => allDomainOptions.value,
  () => draft.domain,
);
</script>

<template>
  <MarketplaceDialog
    class="planning-dialog subtle-control-focus"
    title="Plan remediation"
    description="Define how this issue will be resolved, who is responsible and when resolution is expected."
    :busy="saving"
    @close="discard"
    @keydown.esc="closeOnEscape"
  >
    <template #heading="{ titleId }">
      <div class="planning-heading">
        <span class="planning-icon"><CalendarDays :size="26" aria-hidden="true" /></span>
        <div>
          <h2 :id="titleId">Plan remediation</h2>
          <p :id="`${titleId}-description`">
            Define how this issue will be resolved, who is responsible and when resolution is
            expected.
          </p>
        </div>
      </div>
    </template>
    <div class="planning-content" :inert="saving">
      <ContributionNotice :message="contributions.message.value" />
      <form
        id="planning-form"
        ref="form"
        class="planning-form"
        novalidate
        :aria-busy="saving"
        @submit.prevent="validatePreview"
      >
        <p class="planning-preview-note">
          {{
            revising
              ? 'Save plan records meaningful changes as a new version while keeping the issue Planned.'
              : 'Save for Planned saves this plan and changes the issue status to Planned.'
          }}
        </p>
        <p
          v-if="saveError"
          ref="saveErrorElement"
          class="planning-error"
          role="alert"
          tabindex="-1"
        >
          {{ saveError }}
        </p>
        <div class="planning-grid">
          <div class="planning-full">
            <label class="tag-field" for="planning-approach">
              <span>Remediation approach <span class="planning-required">*</span></span>
              <small
                >Describe how you intend to resolve this issue. Include the main steps or solution
                direction.</small
              >
              <textarea
                id="planning-approach"
                v-model="draft.approach"
                rows="2"
                maxlength="1000"
                required
                autofocus
                :aria-invalid="!!errorFor('planning-approach')"
                aria-describedby="planning-approach-count planning-approach-error"
              />
            </label>
            <div id="planning-approach-count" class="planning-counter">
              {{ draft.approach.length }} / 1000
            </div>
            <p
              v-if="errorFor('planning-approach')"
              id="planning-approach-error"
              class="planning-error"
              role="alert"
            >
              {{ errorFor('planning-approach') }}
            </p>
          </div>
          <AppSelect
            id="planning-domain"
            v-model="draft.domain"
            label="Responsible domain"
            :options="domains"
            :error="errorFor('planning-domain')"
            required
            size="compact"
          />
          <AppSelect
            id="planning-owner"
            v-model="draft.owner"
            label="Accountable owner"
            :options="owners"
            :pinned-options="clearOwner"
            :error="errorFor('planning-owner')"
            searchable
            required
            size="compact"
          />
          <AppSelect
            id="planning-team"
            v-model="draft.team"
            class="planning-full"
            label="Responsible team (optional)"
            placeholder="Select a team"
            :options="teams"
            :pinned-options="[{ value: '', label: 'Select a team' }]"
            size="compact"
          />
          <AppSelect
            id="planning-priority"
            v-model="draft.priority"
            label="Priority"
            :options="priorities"
            :error="errorFor('planning-priority')"
            required
            size="compact"
          />
          <div class="planning-date-field" :class="{ 'is-invalid': !!errorFor('planning-target') }">
            <label class="planning-label" for="planning-target"
              >Target resolution date <span class="planning-required">*</span></label
            >
            <div
              class="planning-date-input"
              role="group"
              aria-label="Target resolution date"
              aria-required="true"
              :aria-describedby="errorFor('planning-target') ? 'planning-target-error' : undefined"
            >
              <MarketplaceDateField
                id="planning-target"
                v-model="draft.target"
                label="Target resolution date"
              />
              <button
                v-if="draft.target"
                type="button"
                class="tag-icon-button planning-date-clear"
                aria-label="Clear target resolution date"
                @click="draft.target = ''"
              >
                <X :size="14" aria-hidden="true" />
              </button>
            </div>
            <p
              v-if="errorFor('planning-target')"
              id="planning-target-error"
              class="planning-error"
              role="alert"
            >
              {{ errorFor('planning-target') }}
            </p>
          </div>
        </div>

        <section class="planning-actions" aria-labelledby="planning-actions-title">
          <header class="planning-actions-heading">
            <h3 id="planning-actions-title">Remediation actions</h3>
            <div class="planning-action-buttons">
              <button
                ref="addButton"
                type="button"
                class="tag-button planning-add"
                :disabled="generating"
                @click="addAction"
              >
                <Plus :size="15" aria-hidden="true" /> Add remediation action
              </button>
              <button
                type="button"
                class="tag-button planning-add"
                :disabled="generating || conflict"
                :aria-busy="generating"
                @click="generateActions"
              >
                <Sparkles :size="15" aria-hidden="true" />
                {{ generating ? 'Generating actions…' : 'Generate actions with AI' }}
              </button>
            </div>
          </header>
          <p class="planning-helper">
            Add the key actions needed to resolve this issue. These will be tracked during
            remediation.
          </p>
          <p class="planning-helper">
            AI uses classifications, entity type, eligible owner IDs and roles, and today's date.
            Names, records and issue details stay private. Estimates use Monday–Friday, excluding
            weekends but not public holidays. Suggestions replace unsaved actions; saved actions are
            kept.
          </p>
          <p v-if="generationError" class="planning-error" role="alert">{{ generationError }}</p>
          <p v-if="generationMessage" class="planning-helper" role="status">
            {{ generationMessage }}
          </p>
          <div :inert="generating" :aria-busy="generating">
            <div v-for="(action, index) in actions" :key="action.id" class="planning-action-row">
              <GripVertical class="planning-grip" :size="16" aria-hidden="true" />
              <div>
                <label class="tag-field" :for="`planning-action-${action.id}`">
                  <span>Action <span class="planning-required">*</span></span>
                  <input
                    :id="`planning-action-${action.id}`"
                    v-model="action.text"
                    maxlength="255"
                    :aria-label="`Action ${index + 1}`"
                    :aria-invalid="!!errorFor(`planning-action-${action.id}`)"
                    :aria-describedby="
                      errorFor(`planning-action-${action.id}`)
                        ? `planning-action-${action.id}-error`
                        : undefined
                    "
                    required
                  />
                </label>
                <p
                  v-if="errorFor(`planning-action-${action.id}`)"
                  :id="`planning-action-${action.id}-error`"
                  class="planning-error"
                  role="alert"
                >
                  {{ errorFor(`planning-action-${action.id}`) }}
                </p>
              </div>
              <AppSelect
                :id="`planning-action-owner-${action.id}`"
                v-model="action.owner"
                label="Owner"
                :options="actionOwners"
                size="compact"
              />
              <div class="planning-date-field">
                <label class="planning-label" :for="`planning-action-target-${action.id}`"
                  >Target date</label
                >
                <div class="planning-date-input">
                  <MarketplaceDateField
                    :id="`planning-action-target-${action.id}`"
                    v-model="action.target"
                    :label="`Action ${index + 1} target date`"
                  />
                  <button
                    v-if="action.target"
                    type="button"
                    class="tag-icon-button planning-date-clear"
                    :aria-label="`Clear action ${index + 1} target date`"
                    @click="action.target = ''"
                  >
                    <X :size="14" aria-hidden="true" />
                  </button>
                </div>
              </div>
              <button
                type="button"
                class="tag-icon-button planning-remove"
                :aria-label="`Remove remediation action ${index + 1}`"
                @click="removeAction(index)"
              >
                <Trash2 :size="16" aria-hidden="true" />
              </button>
            </div>
            <p v-if="!actions.length" class="planning-helper">
              No actions added. You can add remediation work to this plan.
            </p>
          </div>
        </section>

        <fieldset class="planning-dependencies">
          <legend>Dependencies / blockers</legend>
          <p class="planning-helper">
            Are there any dependencies or blockers that may impact the resolution of this issue?
          </p>
          <div class="planning-radios">
            <label
              ><input
                v-model="draft.dependencies"
                type="radio"
                name="planning-dependencies"
                value="no"
              />
              No</label
            >
            <label
              ><input
                v-model="draft.dependencies"
                type="radio"
                name="planning-dependencies"
                value="yes"
              />
              Yes</label
            >
          </div>
          <template v-if="draft.dependencies === 'yes'">
            <label class="tag-field" for="planning-blockers">
              <span>Describe dependencies or blockers</span>
              <textarea
                id="planning-blockers"
                v-model="draft.blockers"
                rows="2"
                maxlength="1000"
                placeholder="Describe the dependency, blocker and its expected impact..."
                :aria-invalid="!!errorFor('planning-blockers')"
                aria-describedby="planning-blockers-count"
              />
            </label>
            <div id="planning-blockers-count" class="planning-counter">
              {{ draft.blockers.length }} / 1000
            </div>
            <p v-if="errorFor('planning-blockers')" class="planning-error" role="alert">
              {{ errorFor('planning-blockers') }}
            </p>
          </template>
        </fieldset>
        <div class="planning-notes">
          <label class="tag-field" for="planning-notes">
            <span>Planning notes <span class="planning-optional">(optional)</span></span>
            <small>Add any additional context for the remediation plan.</small>
            <textarea
              id="planning-notes"
              v-model="draft.notes"
              rows="2"
              maxlength="1000"
              placeholder="Enter planning notes..."
              :aria-invalid="!!errorFor('planning-notes')"
              aria-describedby="planning-notes-count"
            />
          </label>
          <div id="planning-notes-count" class="planning-counter">
            {{ draft.notes.length }} / 1000
          </div>
          <p v-if="errorFor('planning-notes')" class="planning-error" role="alert">
            {{ errorFor('planning-notes') }}
          </p>
        </div>
      </form>

      <aside class="planning-sidebar" aria-label="Planning context">
        <section class="planning-summary">
          <h3>Issue summary</h3>
          <dl>
            <div v-for="item in summary" :key="item.label">
              <dt>{{ item.label }}</dt>
              <dd>{{ item.value }}</dd>
            </div>
            <div>
              <dt>Severity</dt>
              <dd>
                <span class="planning-severity">{{ humanize(issue.severity) }}</span>
              </dd>
            </div>
            <div>
              <dt>Priority (current)</dt>
              <dd>{{ humanize(issue.priority || 'medium') }}</dd>
            </div>
            <div v-if="triageEvent">
              <dt>Triage completed</dt>
              <dd>
                {{ dateTime(triageEvent.occurred_at)
                }}<span v-if="triageEvent.actor_name" class="planning-triage-by"
                  >by {{ triageEvent.actor_name }}</span
                >
              </dd>
            </div>
          </dl>
          <button type="button" class="planning-details-link" @click="discard">
            View full issue details <ExternalLink :size="13" aria-hidden="true" />
          </button>
        </section>
        <section class="planning-info">
          <Info :size="20" aria-hidden="true" />
          <div>
            <h3>Ready for planning</h3>
            <p>
              The issue has completed triage. Define the remediation approach, ownership and target
              resolution date.
            </p>
          </div>
        </section>
        <section class="planning-tips">
          <Lightbulb :size="20" aria-hidden="true" />
          <div>
            <h3>Tips</h3>
            <ul>
              <li>Keep the remediation approach concise but clear.</li>
              <li>Add specific, actionable remediation actions.</li>
              <li>Set a realistic target resolution date.</li>
              <li>Note any dependencies or blockers early.</li>
            </ul>
          </div>
        </section>
      </aside>
    </div>
    <template #footer>
      <button type="button" class="tag-button" :disabled="saving" @click="discard">
        Discard changes
      </button>
      <div class="planning-footer-actions">
        <button type="button" class="tag-button" :disabled="saving" @click="discard">Cancel</button>
        <button
          type="submit"
          form="planning-form"
          class="tag-button planning-primary"
          :disabled="!contributions.allowed.value || saving || generating || conflict"
        >
          {{ saving ? 'Saving…' : revising ? 'Save plan' : 'Save for Planned' }}
        </button>
      </div>
    </template>
  </MarketplaceDialog>
</template>

<style scoped>
.planning-dialog {
  --planning-control-height: calc(var(--form-select-height) - var(--space-2));

  width: min(1120px, calc(100vw - var(--space-8)));
  max-width: none;
  max-height: calc(100dvh - var(--space-8));
  box-shadow: var(--typeahead-shadow);
}
:global([data-theme='dark'] .planning-dialog) {
  color-scheme: dark;
}
.planning-dialog :deep(.tag-dialog__heading) {
  padding: var(--space-4) var(--space-5);
}
.planning-dialog :deep(.tag-dialog__body) {
  display: block;
  padding: 0;
}
.planning-dialog :deep(.tag-dialog__footer) {
  justify-content: space-between;
  background: var(--bg-surface);
}
.planning-heading {
  display: flex;
  align-items: flex-start;
  gap: var(--space-4);
}
.planning-icon {
  display: grid;
  flex: none;
  place-items: center;
  width: var(--space-8);
  height: var(--space-8);
  border-radius: var(--radius-card);
  color: var(--entity-data-domain-color);
  background: var(--entity-data-domain-background);
}
.planning-content {
  display: grid;
  grid-template-columns: minmax(0, 2.1fr) minmax(280px, 1fr);
}
.planning-form {
  min-width: 0;
  padding: var(--space-3) var(--space-5) var(--space-4);
}
.planning-preview-note {
  margin: 0 0 var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.planning-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  align-items: start;
  gap: var(--space-3);
}
.planning-full {
  grid-column: 1 / -1;
}
.planning-form .tag-field,
.planning-label {
  gap: var(--space-1);
  color: var(--fg-heading);
  font-size: var(--font-size-caption);
  font-weight: 600;
  line-height: var(--line-height-heading);
}
.planning-form :deep(.app-select) {
  gap: var(--space-1);
}
.planning-form :deep(.app-select__label) {
  color: var(--fg-heading);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-heading);
}
.planning-form :deep(.app-select__trigger) {
  height: var(--planning-control-height);
  font-size: var(--font-size-caption);
}
.planning-form :deep(.app-select__trigger .owner-avatar) {
  width: var(--space-5);
  height: var(--space-5);
}
.planning-form small,
.planning-helper {
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  font-weight: 400;
}
.planning-helper {
  margin: var(--space-1) 0 var(--space-3);
}
.planning-form textarea {
  line-height: 1.5;
  border-radius: var(--radius-sm);
  font-size: var(--font-size-caption);
}
.planning-form input:not([type='radio']) {
  height: var(--planning-control-height);
  min-height: var(--planning-control-height);
  padding-block: var(--space-1);
  font-size: var(--font-size-caption);
}
.planning-required,
.planning-error {
  color: var(--status-danger);
}
.planning-error {
  margin: var(--space-1) 0 0;
  font-size: var(--font-size-badge);
}
.planning-counter {
  margin-top: var(--space-1);
  color: var(--fg-muted);
  text-align: right;
  font-size: var(--font-size-badge);
}
.planning-optional {
  color: var(--fg-secondary);
  font-weight: 400;
}
.planning-date-field {
  display: grid;
  min-width: 0;
  gap: var(--space-1);
}
.planning-date-input {
  position: relative;
}
.planning-date-input :deep(.marketplace-date-field__label) {
  display: none;
}
.planning-date-input :deep(.marketplace-date-field__trigger) {
  flex-direction: row-reverse;
  height: var(--planning-control-height);
  min-height: var(--planning-control-height);
  padding-block: var(--space-1);
  padding-right: var(--space-7);
  font-size: var(--font-size-caption);
}
.planning-date-input :deep(.marketplace-date-field__trigger span) {
  flex: 1;
  text-align: left;
}
.planning-date-clear {
  position: absolute;
  inset: 0 var(--space-1) 0 auto;
  width: var(--space-6);
  padding: var(--space-1);
}
.planning-date-clear svg {
  width: var(--space-4);
  height: var(--space-4);
}
.is-invalid :deep(.marketplace-date-field__trigger) {
  border-color: var(--status-danger);
}
.planning-actions {
  margin-top: var(--space-4);
  padding-top: var(--space-4);
  border-top: var(--border-width) solid var(--border-subtle);
}
.planning-actions-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
}
.planning-action-buttons {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.planning-actions h3,
.planning-dependencies legend {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-small);
  font-weight: 700;
}
.planning-add {
  min-height: var(--planning-control-height);
  padding: var(--space-1) var(--space-2);
  font-size: var(--font-size-badge);
}
.planning-action-row {
  display: grid;
  grid-template-columns: var(--space-3) minmax(0, 1.4fr) minmax(0, 1fr) minmax(0, 1fr) var(
      --space-6
    );
  align-items: start;
  gap: var(--space-2);
  margin-top: var(--space-2);
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-sm);
  background: var(--bg-canvas);
}
.planning-action-row > * {
  min-width: 0;
}
.planning-grip,
.planning-remove {
  align-self: center;
  margin-top: var(--space-4);
  color: var(--fg-secondary);
}
.planning-remove {
  padding: var(--space-1);
  background: var(--bg-canvas);
}
.planning-dependencies {
  min-width: 0;
  margin: var(--space-4) 0 0;
  padding: 0;
  border: 0;
}
.planning-radios {
  display: flex;
  gap: var(--space-5);
  margin-bottom: var(--space-3);
}
.planning-radios label {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--font-size-small);
}
.planning-radios input {
  margin: 0;
  accent-color: var(--entity-data-domain-color);
}
.planning-notes {
  margin-top: var(--space-3);
}
.planning-sidebar {
  min-width: 0;
  padding: var(--space-3) var(--space-4) var(--space-4);
  border-left: var(--border-width) solid var(--border-subtle);
  font-size: var(--font-size-caption);
}
.planning-sidebar h3 {
  margin: 0 0 var(--space-3);
  color: var(--fg-heading);
  font-size: var(--font-size-caption);
}
.planning-summary {
  padding: var(--space-4);
  border-radius: var(--radius-sm);
  background: var(--bg-canvas);
}
.planning-summary dl {
  display: grid;
  gap: var(--space-3);
  margin: 0 0 var(--space-4);
}
.planning-summary dl > div {
  display: grid;
  grid-template-columns: minmax(0, 0.9fr) minmax(0, 1.1fr);
  gap: var(--space-2);
}
.planning-summary dt {
  color: var(--fg-secondary);
}
.planning-summary dd {
  margin: 0;
  overflow-wrap: anywhere;
}
.planning-triage-by {
  display: block;
  margin-top: var(--space-1);
  color: var(--fg-secondary);
}
.planning-severity {
  display: inline-flex;
  padding: var(--space-1) var(--space-3);
  border-radius: var(--radius-pill);
  color: var(--entity-data-domain-color);
  background: var(--entity-data-domain-background);
  font-size: var(--font-size-badge);
  font-weight: 700;
}
.planning-details-link {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--status-info);
  font: inherit;
  text-align: left;
  text-decoration: underline;
}
.planning-info,
.planning-tips {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  margin-top: var(--space-4);
  padding: var(--space-4);
  border-radius: var(--radius-sm);
}
.planning-info {
  background: var(--status-info-bg);
}
.planning-info > svg {
  flex: none;
  color: var(--status-info);
}
.planning-tips > svg {
  flex: none;
  color: var(--fg-heading);
}
.planning-info p {
  margin: 0;
  line-height: 1.5;
}
.planning-tips ul {
  display: grid;
  gap: var(--space-1);
  margin: 0;
  padding-left: var(--space-4);
  color: var(--fg-secondary);
}
.planning-footer-actions {
  display: flex;
  gap: var(--space-3);
}
.planning-primary {
  border-color: transparent;
  background: color-mix(in srgb, var(--entity-data-domain-primary) 80%, var(--workspace-navy));
  color: var(--neutral-000);
}
.planning-primary:hover {
  background: color-mix(in srgb, var(--entity-data-domain-primary) 70%, var(--workspace-navy));
  color: var(--neutral-000);
}
@media (max-width: 940px) {
  .planning-content {
    grid-template-columns: 1fr;
  }
  .planning-sidebar {
    border-top: var(--border-width) solid var(--border-subtle);
    border-left: 0;
  }
}
@media (max-width: 720px) {
  .planning-dialog {
    width: calc(100vw - var(--space-5));
    max-height: calc(100dvh - var(--space-5));
  }
  .planning-form {
    padding-inline: var(--space-4);
  }
  .planning-grid {
    grid-template-columns: 1fr;
  }
  .planning-action-row {
    grid-template-columns: minmax(0, 1fr) var(--space-6);
  }
  .planning-action-row > div {
    grid-column: 1;
  }
  .planning-action-row :deep(.app-select) {
    grid-column: 1;
  }
  .planning-grip {
    display: none;
  }
  .planning-remove {
    grid-column: 2;
    grid-row: 1;
    margin-top: var(--space-4);
  }
  .planning-actions-heading {
    flex-wrap: wrap;
  }
  .planning-dialog :deep(.tag-dialog__footer) {
    flex-direction: column-reverse;
    align-items: stretch;
  }
  .planning-footer-actions > button {
    flex: 1;
  }
  .planning-heading {
    gap: var(--space-3);
  }
}
</style>

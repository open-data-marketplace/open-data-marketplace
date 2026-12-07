<script setup lang="ts">
import { computed } from 'vue';
import type { IssueDetail } from '../../services/generated/issue_detail';
import { ISSUE_LIFECYCLE, isPreviousStage, type IssueStage } from '../../services/issueLifecycle';

const props = defineProps<{ issue: IssueDetail }>();
const emit = defineEmits<{ historical: [stage: IssueStage] }>();
const stages = ISSUE_LIFECYCLE;
const explanations: Record<string, string> = {
  NEW: 'Reported and awaiting initial review.',
  TRIAGE: 'Confirming scope, impact and accountability.',
  PLANNED: 'Remediation is agreed and ready to start.',
  IN_PROGRESS: 'Remediation work is underway.',
  VERIFICATION: 'Checking the outcome against acceptance criteria.',
};
const stageLabel = computed(
  () => stages.find((stage) => stage.status === props.issue.status)?.label ?? props.issue.status,
);
const explanation = computed(() => {
  if (props.issue.status !== 'CLOSED') return explanations[props.issue.status] ?? '';
  const outcome = props.issue.closure_outcome?.replace(/_/g, ' ').toLocaleLowerCase() ?? 'closed';
  const date = props.issue.closed_at
    ? new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(
        new Date(props.issue.closed_at),
      )
    : '';
  return `Closed as ${outcome}${date ? ` on ${date}` : ''}.`;
});
</script>

<template>
  <section class="issue-lifecycle issue-panel" aria-labelledby="issue-lifecycle-heading">
    <header class="issue-lifecycle__heading">
      <h2 id="issue-lifecycle-heading">Issue lifecycle</h2>
      <span class="issue-lifecycle__current">Current stage: {{ stageLabel }}</span>
    </header>
    <ol class="issue-lifecycle__steps" aria-label="Issue lifecycle stages">
      <li
        v-for="({ status, label }, index) in stages"
        :key="status"
        :aria-current="issue.status === status ? 'step' : undefined"
        :class="{
          'is-current': issue.status === status,
          'is-traversed': isPreviousStage(status, issue.status),
          'is-future': !isPreviousStage(status, issue.status) && issue.status !== status,
          'has-traversed-connector': isPreviousStage(status, issue.status),
        }"
      >
        <button
          v-if="isPreviousStage(status, issue.status)"
          type="button"
          class="issue-lifecycle__stage"
          aria-haspopup="dialog"
          @click="emit('historical', status)"
        >
          <span class="issue-lifecycle__marker" aria-hidden="true">✓</span>
          <span>{{ label }}</span>
        </button>
        <div v-else class="issue-lifecycle__stage">
          <span class="issue-lifecycle__marker" aria-hidden="true">{{ index + 1 }}</span>
          <span>{{ label }}</span>
        </div>
      </li>
    </ol>
    <p>{{ explanation }}</p>
  </section>
</template>

<style scoped>
.issue-lifecycle {
  width: 100%;
  min-width: 0;
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.issue-lifecycle__heading {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}
.issue-lifecycle__heading h2 {
  margin: 0;
}
.issue-lifecycle__current {
  padding: var(--space-1) var(--space-3);
  border-radius: var(--radius-pill);
  background: var(--entity-data-domain-background);
  color: var(--entity-data-domain-color);
  font-size: var(--font-size-caption);
  font-weight: 700;
}
.issue-lifecycle__steps {
  display: flex;
  overflow-x: auto;
  list-style: none;
  margin: var(--space-5) 0 var(--space-4);
  padding: 0 0 var(--space-2);
}
.issue-lifecycle__steps li {
  position: relative;
  display: grid;
  flex: 1 0 6.5rem;
  justify-items: center;
  align-content: start;
  gap: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  text-align: center;
}
.issue-lifecycle__steps li:not(:last-child)::after {
  content: '';
  position: absolute;
  top: 1rem;
  left: calc(50% + 1.1rem);
  width: calc(100% - 2.2rem);
  height: var(--border-width);
  background: var(--border-default);
}
.issue-lifecycle__stage {
  display: grid;
  justify-items: center;
  gap: var(--space-2);
  width: 100%;
  min-width: 0;
  padding: 0;
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: inherit;
  font: inherit;
}
button.issue-lifecycle__stage {
  cursor: pointer;
}
button.issue-lifecycle__stage:hover {
  background: var(--bg-hover);
}
button.issue-lifecycle__stage:focus-visible {
  outline: var(--border-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.issue-lifecycle__steps .is-future {
  color: var(--fg-muted);
}
.issue-lifecycle__steps .is-traversed {
  color: var(--fg-primary);
}
.issue-lifecycle__steps .has-traversed-connector::after {
  background: var(--entity-data-domain-color);
}
.issue-lifecycle__marker {
  position: relative;
  z-index: 1;
  display: grid;
  place-items: center;
  width: 2.2rem;
  height: 2.2rem;
  border: var(--border-width) solid var(--border-default);
  border-radius: 50%;
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-weight: 700;
}
.issue-lifecycle__steps .is-current {
  color: var(--entity-data-domain-color);
  font-weight: 700;
}
.is-current .issue-lifecycle__marker {
  border-color: var(--entity-data-domain-color);
  background: var(--entity-data-domain-color);
  color: var(--neutral-000);
}
.is-traversed .issue-lifecycle__marker {
  border-color: var(--entity-data-domain-color);
  background: var(--entity-data-domain-background);
  color: var(--entity-data-domain-color);
}
.issue-lifecycle p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
@media (max-width: 600px) {
  .issue-lifecycle {
    padding: var(--space-4);
  }
}
</style>

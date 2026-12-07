<script setup lang="ts">
import { computed } from 'vue';
import { Check, ChevronDown, Lightbulb, X } from '@lucide/vue';

type ExecutionState = 'running' | 'failed' | 'cancelled';
type StepStatus = 'pending' | 'active' | 'completed' | 'failed' | 'cancelled';

const props = defineProps<{
  prompt: string;
  activity: string;
  executionStep: number;
  state: ExecutionState;
  compact: boolean;
}>();

// The stream reports milestones rather than percentages, so these steps stay a view of actual work.
const executionStages = [
  {
    title: 'Understand your request',
    description: 'Interpreting your marketplace question',
  },
  {
    title: 'Search marketplace',
    description: 'Searching data products, metadata and curated relationships',
  },
  {
    title: 'Evaluate and rank results',
    description: 'Reviewing relevance, quality and access criteria',
  },
  {
    title: 'Prepare insights',
    description: 'Summarizing relevant findings and use cases',
  },
  {
    title: 'Deliver response',
    description: 'Writing the answer with source references',
  },
] as const;

const currentStep = computed(() =>
  Math.max(0, Math.min(executionStages.length - 1, Math.trunc(props.executionStep))),
);
const progressPercent = computed(() =>
  Math.round((currentStep.value / executionStages.length) * 100),
);
const steps = computed(() =>
  executionStages.map((stage, index) => {
    let status: StepStatus = 'pending';
    if (index < currentStep.value) status = 'completed';
    else if (index === currentStep.value) {
      status = props.state === 'running' ? 'active' : props.state;
    }
    return { ...stage, status };
  }),
);
const taskTitle = computed(() => {
  // Familiar request verbs give the execution card a useful title without changing the prompt.
  const prompt = props.prompt
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/[?.!]+$/, '');
  const findingRequest = prompt.match(/^(?:find|search for|show)\s+(.+)$/i);
  const comparisonRequest = prompt.match(/^compare\s+(.+)$/i);
  if (findingRequest) return `Finding ${findingRequest[1]}`;
  if (comparisonRequest) return `Comparing ${comparisonRequest[1]}`;
  return `Working on: ${prompt}`;
});
const stateLabel = computed(() => {
  if (props.state === 'cancelled') return 'Response stopped';
  if (props.state === 'failed') return 'Response could not complete';
  return `Step ${currentStep.value + 1} of ${executionStages.length}`;
});
</script>

<template>
  <details
    class="agent-execution-card"
    :class="{ 'agent-execution-card--compact': compact }"
    :open="state !== 'running' || !compact"
    :data-state="state"
    aria-label="Marketplace AI execution progress"
  >
    <summary class="agent-execution-summary">
      <span
        class="agent-execution-status-icon"
        :class="`agent-execution-status-icon--${state}`"
        aria-hidden="true"
      />
      <span class="agent-execution-heading">
        <strong>{{ taskTitle }}</strong>
        <span class="agent-execution-activity" aria-live="polite" aria-atomic="true">
          {{ activity }}
        </span>
      </span>
      <span class="agent-execution-step-count">{{ stateLabel }}</span>
      <ChevronDown class="agent-execution-expand-icon" aria-hidden="true" />
    </summary>
    <div class="agent-execution-body">
      <div v-if="state === 'running'" class="agent-execution-progress">
        <progress
          :value="progressPercent"
          max="100"
          aria-label="Completed execution stages"
          :aria-valuetext="`${currentStep} of ${steps.length} stages complete`"
        >
          {{ progressPercent }}%
        </progress>
        <span>{{ progressPercent }}%</span>
      </div>
      <ol class="agent-execution-timeline" aria-label="Execution steps">
        <li
          v-for="(step, index) in steps"
          :key="step.title"
          class="agent-execution-step"
          :class="`agent-execution-step--${step.status}`"
        >
          <span class="agent-execution-marker" aria-hidden="true">
            <Check v-if="step.status === 'completed'" />
            <X v-else-if="step.status === 'failed'" />
            <span v-else-if="step.status === 'cancelled'" class="agent-execution-cancel-mark" />
          </span>
          <span class="agent-execution-step-copy">
            <strong>{{ step.title }}</strong>
            <span>{{ step.description }}</span>
            <span class="agent-execution-sr-only"> Step {{ index + 1 }}: {{ step.status }} </span>
          </span>
        </li>
      </ol>
      <aside v-if="state === 'running'" class="agent-execution-hint">
        <Lightbulb aria-hidden="true" />
        <span>
          <strong>Did you know?</strong>
          You can refine results by specifying a domain, industry, region or use case.
        </span>
      </aside>
    </div>
  </details>
</template>

<style scoped>
.agent-execution-card {
  width: min(100%, 46rem);
  overflow: hidden;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}

.agent-execution-summary {
  display: grid;
  min-width: 0;
  grid-template-columns: 24px minmax(0, 1fr) auto 16px;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  color: var(--fg-primary);
  cursor: pointer;
  list-style: none;
}

.agent-execution-summary::-webkit-details-marker {
  display: none;
}

.agent-execution-status-icon {
  position: relative;
  display: block;
  width: 22px;
  height: 22px;
  border: 2px solid var(--border-default);
  border-radius: 50%;
}

.agent-execution-status-icon--running {
  border-color: var(--border-default);
  border-top-color: var(--link-color);
  animation: agent-execution-spin 1.1s linear infinite;
}

.agent-execution-status-icon--failed {
  border-color: var(--status-danger);
}

.agent-execution-status-icon--cancelled {
  border-color: var(--fg-muted);
}

.agent-execution-heading {
  display: grid;
  min-width: 0;
  gap: var(--space-1);
}

.agent-execution-heading strong {
  color: var(--fg-heading);
  font-size: var(--font-size-control);
  line-height: var(--line-height-body);
  overflow-wrap: anywhere;
}

.agent-execution-activity {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}

.agent-execution-step-count {
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  white-space: nowrap;
}

.agent-execution-expand-icon {
  width: 16px;
  height: 16px;
  color: var(--fg-muted);
  transition: transform var(--motion) ease;
}

.agent-execution-card[open] .agent-execution-expand-icon {
  transform: rotate(180deg);
}

.agent-execution-body {
  display: grid;
  gap: var(--space-3);
  padding: 0 var(--space-4) var(--space-3) calc(var(--space-4) + 36px);
}

.agent-execution-progress {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
}

.agent-execution-progress progress {
  width: 100%;
  height: 6px;
  overflow: hidden;
  border: 0;
  border-radius: var(--radius-pill);
  background: var(--border-subtle);
  color: var(--link-color);
}

.agent-execution-progress progress::-webkit-progress-bar {
  border-radius: var(--radius-pill);
  background: var(--border-subtle);
}

.agent-execution-progress progress::-webkit-progress-value {
  border-radius: var(--radius-pill);
  background: var(--link-color);
  transition: width var(--motion) ease;
}

.agent-execution-progress progress::-moz-progress-bar {
  border-radius: var(--radius-pill);
  background: var(--link-color);
  transition: width var(--motion) ease;
}

.agent-execution-timeline {
  display: grid;
  gap: var(--space-2);
  padding: 0;
  margin: 0;
  list-style: none;
}

.agent-execution-step {
  position: relative;
  display: grid;
  min-width: 0;
  grid-template-columns: 20px minmax(0, 1fr);
  align-items: start;
  gap: var(--space-3);
}

.agent-execution-step:not(:last-child)::after {
  position: absolute;
  top: 20px;
  bottom: calc(-1 * var(--space-2));
  left: 9px;
  width: 1px;
  background: var(--border-default);
  content: '';
}

.agent-execution-marker {
  z-index: 1;
  display: grid;
  width: 20px;
  height: 20px;
  place-items: center;
  border: 2px solid var(--border-default);
  border-radius: 50%;
  background: var(--bg-surface);
  color: var(--action-text);
}

.agent-execution-marker svg {
  width: 13px;
  height: 13px;
  stroke-width: 3;
}

.agent-execution-step--completed .agent-execution-marker {
  border-color: var(--link-color);
  color: var(--link-color);
}

.agent-execution-step--active .agent-execution-marker {
  border: 2px solid var(--link-color);
  box-shadow:
    inset 0 0 0 3px var(--bg-surface),
    inset 0 0 0 5px var(--link-color);
}

.agent-execution-step--failed .agent-execution-marker {
  border-color: var(--status-danger);
  background: var(--status-danger-bg);
  color: var(--status-danger);
}

.agent-execution-step--cancelled .agent-execution-marker {
  border-color: var(--fg-muted);
}

.agent-execution-cancel-mark {
  width: 8px;
  height: 2px;
  border-radius: var(--radius-pill);
  background: var(--fg-muted);
}

.agent-execution-step-copy {
  display: grid;
  min-width: 0;
  gap: 1px;
  padding-bottom: var(--space-1);
}

.agent-execution-step-copy strong {
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  font-weight: 500;
  line-height: var(--line-height-body);
}

.agent-execution-step--active .agent-execution-step-copy strong,
.agent-execution-step--failed .agent-execution-step-copy strong,
.agent-execution-step--cancelled .agent-execution-step-copy strong {
  font-weight: var(--font-weight-semibold);
}

.agent-execution-step--pending .agent-execution-step-copy strong,
.agent-execution-step--pending .agent-execution-step-copy > span:first-of-type {
  color: var(--fg-muted);
}

.agent-execution-step-copy > span:first-of-type {
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  line-height: var(--line-height-body);
}

.agent-execution-hint {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  line-height: var(--line-height-body);
}

.agent-execution-hint svg {
  width: 20px;
  height: 20px;
  flex: 0 0 auto;
  color: var(--link-color);
}

.agent-execution-hint strong {
  display: block;
  color: var(--fg-primary);
}

.agent-execution-sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  white-space: nowrap;
  clip-path: inset(50%);
}

@keyframes agent-execution-spin {
  to {
    transform: rotate(360deg);
  }
}

@media (max-width: 480px) {
  .agent-execution-summary {
    grid-template-columns: 22px minmax(0, 1fr) 16px;
    gap: var(--space-2);
    padding: var(--space-3);
  }

  .agent-execution-step-count {
    grid-column: 2;
    grid-row: 2;
  }

  .agent-execution-expand-icon {
    grid-column: 3;
    grid-row: 1;
  }

  .agent-execution-body {
    padding-inline: var(--space-3);
  }
}

@media (prefers-reduced-motion: reduce) {
  .agent-execution-status-icon--running {
    animation: none;
  }

  .agent-execution-expand-icon,
  .agent-execution-progress progress::-webkit-progress-value,
  .agent-execution-progress progress::-moz-progress-bar {
    transition: none;
  }
}
</style>

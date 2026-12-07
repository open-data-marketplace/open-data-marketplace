<script setup lang="ts">
export type TaskStatus = 'open' | 'completed' | 'issues';

defineProps<{
  status: TaskStatus;
  count: number | null;
  description: string;
  selected: boolean;
  loading: boolean;
  unavailable: boolean;
}>();

defineEmits<{ select: [status: TaskStatus] }>();
</script>

<template>
  <button
    type="button"
    class="task-status-summary"
    :class="{ 'task-status-summary--selected': selected }"
    :aria-pressed="selected"
    :aria-label="`${status === 'issues' ? 'Open data issues' : status === 'open' ? 'Open actions' : 'Completed actions'}: ${
      count ?? 'count unavailable'
    }`"
    :aria-busy="loading"
    @click="$emit('select', status)"
  >
    <span class="task-status-summary__main">
      <strong
        :class="{ 'task-status-summary__count--attention': status !== 'completed' && !!count }"
      >
        {{ count ?? '—' }}
      </strong>
      <span class="task-status-summary__label">
        {{
          status === 'issues'
            ? 'Open data issues'
            : status === 'open'
              ? 'Open actions'
              : 'Completed actions'
        }}
      </span>
    </span>
    <span class="task-status-summary__description">
      <span>{{ description }}</span>
      <small v-if="count === null">
        {{
          loading
            ? 'Loading action counts...'
            : unavailable
              ? 'Count unavailable. Retry to load it.'
              : ''
        }}
      </small>
    </span>
    <span v-if="selected" class="task-status-summary__selected">Selected</span>
  </button>
</template>

<style scoped>
.task-status-summary {
  display: grid;
  min-width: 0;
  grid-template-columns: minmax(0, 1fr) auto;
  align-content: center;
  gap: var(--space-2) var(--space-3);
  padding: var(--space-3) var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
  text-align: left;
  cursor: pointer;
  transition:
    background-color var(--motion),
    border-color var(--motion);
}
.task-status-summary:hover {
  background: var(--bg-subtle);
}
.task-status-summary:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.task-status-summary--selected {
  border-color: var(--link-color);
  background: var(--bg-subtle);
}
.task-status-summary__main {
  display: flex;
  min-width: 0;
  align-items: baseline;
  gap: var(--space-2);
}
.task-status-summary__main strong {
  color: var(--fg-heading);
  font-size: var(--font-size-section-heading);
  line-height: 1;
}
.task-status-summary__main strong.task-status-summary__count--attention {
  color: var(--status-danger);
}
.task-status-summary__label {
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.task-status-summary__description {
  display: grid;
  min-width: 0;
  gap: var(--space-1);
  grid-column: 1;
  padding-left: var(--space-3);
  border-left: var(--border-width) solid var(--border-default);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.task-status-summary__description small {
  font-size: var(--font-size-caption);
}
.task-status-summary__selected {
  grid-column: 2;
  grid-row: 1 / span 2;
  align-self: center;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
}
@media (max-width: 640px) {
  .task-status-summary {
    padding: var(--space-3);
  }
}
</style>

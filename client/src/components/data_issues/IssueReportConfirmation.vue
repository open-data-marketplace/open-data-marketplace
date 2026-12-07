<script setup lang="ts">
import { CircleCheck, X } from '@lucide/vue';

defineProps<{ reference: string; domainName: string }>();
const emit = defineEmits<{ dismiss: [] }>();
</script>

<template>
  <div class="issue-report-confirmation">
    <!-- Keep the saved receipt readable without letting its reference dominate the page. -->
    <div
      class="issue-report-confirmation__receipt"
      role="status"
      aria-live="polite"
      aria-atomic="true"
    >
      <span class="issue-report-confirmation__icon" aria-hidden="true">
        <CircleCheck />
      </span>
      <div class="issue-report-confirmation__content">
        <p class="issue-report-confirmation__title">Issue reported</p>
        <p class="issue-report-confirmation__destination">
          Routed to <strong>{{ domainName }}</strong> triage.
        </p>
        <p class="issue-report-confirmation__reference">{{ reference }}</p>
      </div>
    </div>
    <button
      type="button"
      class="issue-report-confirmation__dismiss"
      aria-label="Dismiss issue confirmation"
      @click="emit('dismiss')"
    >
      <X aria-hidden="true" />
    </button>
  </div>
</template>

<style scoped>
.issue-report-confirmation {
  position: fixed;
  right: var(--space-4);
  bottom: var(--space-4);
  z-index: 5;
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  width: min(var(--layout-sidebar-expanded), calc(100% - var(--space-6)));
  max-height: calc(100dvh - var(--space-6));
  overflow-y: auto;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-inline-start: var(--space-1) solid var(--status-success);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--shadow-xs);
}
.issue-report-confirmation__receipt {
  display: flex;
  flex: 1;
  gap: var(--space-3);
  min-width: 0;
}
.issue-report-confirmation__icon {
  display: grid;
  flex: 0 0 var(--space-7);
  place-items: center;
  width: var(--space-7);
  height: var(--space-7);
  border-radius: var(--radius-pill);
  background: var(--status-success-bg);
  color: var(--status-success);
}
.issue-report-confirmation__icon svg {
  width: var(--space-5);
  height: var(--space-5);
}
.issue-report-confirmation__content {
  min-width: 0;
  overflow-wrap: anywhere;
}
.issue-report-confirmation__content p {
  margin: 0;
}
.issue-report-confirmation__title {
  color: var(--fg-heading);
  font-size: var(--font-size-body);
  font-weight: var(--font-weight-semibold);
  line-height: var(--line-height-heading);
}
.issue-report-confirmation__content .issue-report-confirmation__destination {
  margin-top: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.issue-report-confirmation__content .issue-report-confirmation__reference {
  margin-top: var(--space-2);
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
  word-break: break-all;
}
.issue-report-confirmation__dismiss {
  display: grid;
  flex: 0 0 auto;
  place-items: center;
  width: var(--form-select-height);
  min-height: var(--form-select-height);
  padding: 0;
  border: var(--border-width) solid transparent;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--fg-secondary);
  cursor: pointer;
}
.issue-report-confirmation__dismiss:hover {
  background: var(--bg-hover);
  color: var(--fg-primary);
}
.issue-report-confirmation__dismiss:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.issue-report-confirmation__dismiss svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
</style>

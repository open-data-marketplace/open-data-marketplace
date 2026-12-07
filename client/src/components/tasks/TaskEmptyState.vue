<script setup lang="ts">
import { CheckCircle2 } from '@lucide/vue';

defineProps<{ title?: string; description: string }>();
</script>

<template>
  <div class="task-empty-state" role="status">
    <CheckCircle2 aria-hidden="true" />
    <h2>{{ title ?? "You're all caught up" }}</h2>
    <p>{{ description }}</p>
    <slot name="action" />
  </div>
</template>

<style scoped>
.task-empty-state {
  padding: var(--space-5);
  color: var(--fg-secondary);
  text-align: center;
}
.task-empty-state > svg {
  width: var(--space-7);
  height: var(--space-7);
  color: var(--status-success);
}
.task-empty-state h2 {
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
</style>

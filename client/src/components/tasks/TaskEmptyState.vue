<script setup lang="ts">
import { CheckCircle2 } from '@lucide/vue';

defineProps<{ title?: string; description: string }>();
</script>

<template>
  <div class="task-empty-state marketplace-empty-panel" role="status">
    <CheckCircle2 aria-hidden="true" />
    <h2 class="marketplace-empty-heading">{{ title ?? "You're all caught up" }}</h2>
    <p class="marketplace-empty-description">{{ description }}</p>
    <slot name="action" />
  </div>
</template>

<style scoped>
.task-empty-state {
  color: var(--fg-secondary);
}
.task-empty-state > svg {
  width: var(--space-7);
  height: var(--space-7);
  color: var(--status-success);
}
</style>

<script setup lang="ts">
// Explain unavailable authoring without replacing the visible record or discarding the author's draft.
defineProps<{ message: string }>();
</script>

<template>
  <p v-if="message" class="contribution-notice" role="status">{{ message }}</p>
</template>

<style scoped>
.contribution-notice {
  margin-block: var(--space-3);
  padding: var(--space-3);
  color: var(--fg-primary);
  background: var(--bg-subtle);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
</style>

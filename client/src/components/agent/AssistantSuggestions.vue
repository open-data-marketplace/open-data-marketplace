<script setup lang="ts">
defineProps<{ questions: readonly string[]; disabled?: boolean; compact?: boolean }>();
defineEmits<{ select: [question: string] }>();
</script>
<template>
  <div
    class="agent-example-prompts"
    :class="{ 'agent-example-prompts--compact': compact }"
    aria-label="Example questions"
  >
    <button
      v-for="question in questions"
      :key="question"
      type="button"
      :disabled="disabled"
      @click="$emit('select', question)"
    >
      {{ question }}
    </button>
  </div>
</template>
<style scoped>
.agent-example-prompts {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.agent-example-prompts button {
  min-height: calc(var(--space-7) - var(--space-1) / 2);
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-pill);
  background: var(--bg-surface);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  text-align: left;
}
.agent-example-prompts--compact button {
  min-height: calc(var(--space-6) + var(--space-1) / 2);
  padding: var(--space-1) var(--space-3);
}
.agent-example-prompts button:hover:not(:disabled) {
  border-color: var(--focus-ring);
  background: var(--bg-subtle);
}
</style>

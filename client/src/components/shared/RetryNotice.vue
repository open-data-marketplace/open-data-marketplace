<script setup lang="ts">
// Recovery keeps error copy separate from explicit shared button foreground/background tokens.
defineProps<{ message: string; pending?: boolean; disabled?: boolean }>();
defineEmits<{ retry: [] }>();
</script>
<template>
  <div class="retry-notice" :aria-busy="pending">
    <p v-if="pending" role="status">Retrying…</p>
    <p v-else role="alert">{{ message }}</p>
    <button
      class="button button-secondary"
      type="button"
      :disabled="pending || disabled"
      @click="$emit('retry')"
    >
      {{ pending ? 'Retrying…' : 'Retry' }}
    </button>
  </div>
</template>
<style scoped>
.retry-notice {
  display: grid;
  gap: var(--space-2);
  padding: var(--space-3);
  color: var(--fg-primary);
}
.retry-notice p {
  margin: 0;
  font-size: var(--font-size-small);
}
.retry-notice button {
  justify-self: start;
}
</style>

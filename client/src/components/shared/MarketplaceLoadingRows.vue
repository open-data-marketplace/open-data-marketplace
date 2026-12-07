<script setup lang="ts">
// Reserve collection space while results load without blocking navigation or hiding progress.
withDefaults(defineProps<{ label: string; rows?: number; compact?: boolean }>(), { rows: 5 });
</script>
<template>
  <div
    class="marketplace-loading-rows"
    :class="{ 'marketplace-loading-rows--compact': compact }"
    role="status"
    aria-live="polite"
  >
    <p>{{ label }}</p>
    <div v-for="row in rows" :key="row" class="marketplace-loading-rows__row" aria-hidden="true" />
  </div>
</template>
<style scoped>
.marketplace-loading-rows {
  display: grid;
  gap: var(--space-3);
  padding: var(--space-5);
}
.marketplace-loading-rows p {
  margin: 0;
  color: var(--fg-secondary);
}
.marketplace-loading-rows__row {
  height: var(--space-9);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  animation: loading-rows-pulse 1.4s ease-in-out infinite;
}
.marketplace-loading-rows--compact .marketplace-loading-rows__row {
  height: var(--space-7);
}
@keyframes loading-rows-pulse {
  50% {
    opacity: 0.5;
  }
}
@media (prefers-reduced-motion: reduce) {
  .marketplace-loading-rows__row {
    animation: none;
  }
}
</style>

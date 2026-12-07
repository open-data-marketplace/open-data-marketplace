<script setup lang="ts">
defineProps<{ label: string }>();
</script>

<template>
  <!-- Only context shared by every section belongs in this optional strip. -->
  <ul class="marketplace-metadata-strip" :aria-label="label">
    <slot />
  </ul>
</template>

<style scoped>
.marketplace-metadata-strip {
  display: flex;
  min-width: 0;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3) var(--space-5);
  padding: var(--space-2) 0;
  margin: 0 0 var(--layout-card-gap);
  list-style: none;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.marketplace-metadata-strip > :deep(li) {
  display: inline-flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-2);
  overflow-wrap: anywhere;
}
.marketplace-metadata-strip :deep(svg) {
  flex-shrink: 0;
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
</style>

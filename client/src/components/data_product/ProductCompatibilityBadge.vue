<script setup lang="ts">
import { AlertTriangle } from '@lucide/vue';
// A separate badge preserves Published as the Product's lifecycle state.
</script>

<template>
  <span class="product-compatibility-badge"
    ><AlertTriangle aria-hidden="true" />Broken compatibility</span
  >
</template>

<style scoped>
.product-compatibility-badge {
  display: inline-flex;
  min-height: var(--space-5);
  align-items: center;
  gap: var(--space-1);
  padding-inline: var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--status-danger-bg);
  color: var(--status-danger);
  font-size: var(--font-size-badge);
  font-weight: var(--font-weight-semibold);
  white-space: nowrap;
}
.product-compatibility-badge svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
</style>

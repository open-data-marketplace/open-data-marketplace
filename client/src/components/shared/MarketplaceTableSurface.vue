<script setup lang="ts">
withDefaults(defineProps<{ label: string; compact?: boolean }>(), { compact: false });
</script>

<template>
  <div class="marketplace-table-scroll" tabindex="0" role="region" :aria-label="label">
    <table class="marketplace-table" :class="{ 'marketplace-table--compact': compact }">
      <slot />
    </table>
  </div>
</template>

<style>
.marketplace-table-scroll {
  /* Hidden action labels stay anchored inside their locally scrolling collection. */
  position: relative;
  max-width: 100%;
  overflow-x: auto;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  scrollbar-color: var(--border-default) transparent;
}
.marketplace-table {
  width: 100%;
  min-width: 900px;
  border-collapse: collapse;
  table-layout: fixed;
  text-align: left;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
.marketplace-table th,
.marketplace-table td {
  padding: var(--space-3) var(--space-4);
  border-bottom: 1px solid var(--border-subtle);
  overflow-wrap: anywhere;
  vertical-align: middle;
}
.marketplace-table th {
  height: 54px;
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  font-weight: var(--font-weight-semibold);
}
.marketplace-table tbody tr {
  transition: background-color var(--motion);
}
.marketplace-table tbody tr:hover {
  background: var(--bg-subtle);
}
.marketplace-table tbody tr:last-child td {
  border-bottom: 0;
}
.marketplace-table--compact {
  min-width: 760px;
}
.marketplace-table--compact th {
  height: 50px;
}
.marketplace-table--compact th,
.marketplace-table--compact td {
  padding-block: var(--space-2);
}

@media (prefers-reduced-motion: reduce) {
  .marketplace-table tbody tr {
    transition-duration: 0.01ms;
  }
}
</style>

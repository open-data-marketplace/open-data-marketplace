<script setup lang="ts">
import type { DataUseContractOverviewItem } from '../../services/dataUseContracts';
import DataProductHoverPreview from './DataProductHoverPreview.vue';

// Embedded collections retain their existing density; the overview can reveal three products.
withDefaults(
  defineProps<{ products: DataUseContractOverviewItem['data_products']; visibleCount?: number }>(),
  { visibleCount: 2 },
);
</script>

<template>
  <div class="duc-chips">
    <DataProductHoverPreview
      v-for="product in products.slice(0, visibleCount)"
      :key="product.id"
      class="duc-chip"
      :product="product"
    />
    <span
      v-if="products.length > visibleCount"
      class="duc-chip"
      tabindex="0"
      :title="
        products
          .slice(visibleCount)
          .map((item) => item.name)
          .join(', ')
      "
      :aria-label="`Other data products: ${products
        .slice(visibleCount)
        .map((item) => item.name)
        .join(', ')}`"
      >+{{ products.length - visibleCount }}</span
    >
  </div>
</template>

<style scoped>
.duc-chips {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-1);
}
.duc-chip {
  display: inline-block;
  min-width: 0;
  max-width: 100%;
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--bg-canvas);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.duc-chip:last-child {
  flex-shrink: 0;
}
.marketplace-table tbody tr:hover .duc-chip:not(.data-product-preview) {
  background: var(--border-default);
  color: var(--fg-primary);
}
</style>

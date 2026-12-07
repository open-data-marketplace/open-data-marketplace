<script setup lang="ts">
import { computed } from 'vue';
import type { DataProductAssetOverviewItem } from '../../services/generated/data_product_asset_overview_item';
import { assetTypeIcon, assetTypeLabel } from '../shared/assetTypeIcons';

const props = defineProps<{ items: DataProductAssetOverviewItem[] }>();
const visibleItems = computed(() => props.items.filter((item) => item.count > 0));
const maxVisibleTypes = 6;
</script>

<template>
  <section class="product-assets" aria-labelledby="product-assets-heading">
    <div class="product-assets__divider" aria-hidden="true"></div>
    <h4 id="product-assets-heading" class="product-assets__heading">Overview assets</h4>
    <p v-if="!visibleItems.length" class="product-assets__empty">
      No assets are currently linked to this data product.
    </p>
    <ul v-else class="product-assets__list" aria-label="Asset overview">
      <li
        v-for="item in visibleItems.slice(0, maxVisibleTypes)"
        :key="item.asset_type"
        class="product-assets__row"
      >
        <component
          :is="assetTypeIcon(item.asset_type)"
          class="product-assets__icon"
          aria-hidden="true"
        />
        <span class="product-assets__label">{{
          assetTypeLabel(item.asset_type, item.label, item.count)
        }}</span>
        <span class="product-assets__count">{{ item.count.toLocaleString() }}</span>
      </li>
      <li v-if="visibleItems.length > maxVisibleTypes" class="product-assets__more">
        +{{ visibleItems.length - maxVisibleTypes }} more asset types
      </li>
    </ul>
  </section>
</template>

<style scoped>
.product-assets__divider {
  height: 1px;
  margin: var(--space-3) 0;
  background: var(--border-subtle);
}
.product-assets__heading {
  margin: 0 0 var(--space-2);
  color: var(--fg-heading);
  font-size: var(--font-size-small);
  font-weight: 600;
}
.product-assets__list {
  padding: 0;
  margin: 0;
  list-style: none;
}
.product-assets__row {
  display: grid;
  min-height: 36px;
  grid-template-columns: 24px minmax(0, 1fr) auto;
  gap: var(--space-2);
  align-items: center;
  border-bottom: 1px solid var(--border-subtle);
  color: var(--fg-primary);
}
.product-assets__row:last-child {
  border-bottom: 0;
}
.product-assets__icon {
  width: 17px;
  height: 17px;
  color: var(--fg-secondary);
  stroke-width: 1.8;
}
.product-assets__label {
  overflow: hidden;
  font-size: var(--font-size-caption);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.product-assets__count {
  min-width: 2ch;
  font-size: var(--font-size-caption);
  font-variant-numeric: tabular-nums;
  font-weight: 600;
  text-align: right;
}
.product-assets__more,
.product-assets__empty {
  padding-top: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
</style>

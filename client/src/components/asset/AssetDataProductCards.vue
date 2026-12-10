<script setup lang="ts">
import { ArrowRight } from '@lucide/vue';
import type { AssetDataProductSummary } from '../../services/generated/asset_data_product_summary';
import EntityIcon from '../shared/EntityIcon.vue';

// Each membership points to its own major Data Product entry.
defineProps<{ products: AssetDataProductSummary[] }>();
</script>

<template>
  <!-- A single link lets readers open the product from anywhere on its card. -->
  <ul class="asset-product-cards" role="list">
    <li v-for="product in products" :key="product.id">
      <a class="asset-product-card" :href="`#products/${product.id}`">
        <EntityIcon entity-type="data_product" variant="soft" size="lg" />
        <div class="asset-product-card__content">
          <h3 class="asset-product-card__title">
            {{ product.name }}
            <span v-if="product.major_version" class="asset-product-card__version">
              v{{ product.major_version }}
            </span>
          </h3>
          <p v-if="product.definition" class="asset-product-card__definition">
            {{ product.definition }}
          </p>
          <span class="asset-product-card__action">
            View data product <ArrowRight aria-hidden="true" />
          </span>
        </div>
      </a>
    </li>
  </ul>
</template>

<style scoped>
.asset-product-cards {
  /* Wrap within the available panel width while keeping at most two cards per row. */
  display: grid;
  grid-template-columns: repeat(
    auto-fit,
    minmax(min(100%, max(21rem, (100% - var(--layout-card-gap)) / 2)), 1fr)
  );
  gap: var(--layout-card-gap);
  margin: var(--space-3) 0 0;
  padding: 0;
  list-style: none;
}

.asset-product-cards > li {
  display: grid;
  min-width: 0;
}

.asset-product-card {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-heading);
  text-decoration: none;
}

.asset-product-card:hover {
  border-color: var(--border-hover);
  background: var(--standard-action-hover-background);
}

.asset-product-card:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--border-width);
}

.asset-product-card__content {
  display: flex;
  min-width: 0;
  flex: 1;
  flex-direction: column;
  align-self: stretch;
  gap: var(--space-2);
  overflow-wrap: anywhere;
}

.asset-product-card__title {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-body);
  font-weight: var(--font-weight-card-title);
}

.asset-product-card__version {
  display: inline-flex;
  align-items: center;
  margin-inline-start: var(--space-1);
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--border-subtle);
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  line-height: 1;
  white-space: nowrap;
}

.asset-product-card__definition {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  white-space: pre-wrap;
}

.asset-product-card__action {
  /* Keep the action aligned across cards even when descriptions wrap differently. */
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  margin-top: auto;
  padding-top: var(--space-2);
  color: var(--link-color);
  font-size: var(--font-size-small);
}

.asset-product-card__action svg {
  width: var(--entity-icon-sm);
  height: var(--entity-icon-sm);
  flex: none;
}

.asset-product-card:is(:hover, :focus-visible) .asset-product-card__action {
  text-decoration: underline;
}
</style>

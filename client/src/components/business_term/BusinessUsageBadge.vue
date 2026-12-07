<script setup lang="ts">
import { Network } from '@lucide/vue';
import { computed } from 'vue';
import type { BusinessTerm } from '../../services/businessTerms';
import MarketplaceHoverCard from '../shared/MarketplaceHoverCard.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import { entityVisualTokens } from '../shared/entityVisuals';

const props = defineProps<{ term: BusinessTerm }>();
const colors = entityVisualTokens('business_layer');
const count = computed(() =>
  props.term.is_imported || props.term.referenced_business_concept_id != null
    ? 0
    : (props.term.virtual_reference_usage?.collection_count ?? 0),
);
const collections = computed(() => props.term.virtual_reference_usage?.collections ?? []);
const countLabel = computed(
  () => `${count.value} ${count.value === 1 ? 'collection' : 'collections'}`,
);
const summary = computed(
  () =>
    `This business ${props.term.kind === 'business_object' ? 'object' : 'attribute'} is imported into ${count.value} other ${count.value === 1 ? 'collection' : 'collections'}.`,
);
const incomplete = computed(
  () =>
    collections.value.length !== count.value || collections.value.some((item) => !item.name.trim()),
);
</script>

<template>
  <span v-if="!count" class="usage-empty" aria-label="Not used in other collections">–</span>
  <MarketplaceHoverCard
    v-else
    class="usage-badge"
    :label="`${term.name} is imported into ${count} other ${count === 1 ? 'collection' : 'collections'}. Show collection details.`"
    :dialog-label="`Collection usage for ${term.name}`"
    panel-class="usage-popover"
  >
    <template #trigger>
      <MarketplaceStatusBadge :label="countLabel" tone="info">
        <template #leading><Network aria-hidden="true" /></template>
      </MarketplaceStatusBadge>
    </template>
    <h3 :style="{ color: colors.color }">
      <Network aria-hidden="true" />Imported into other collections
    </h3>
    <p class="usage-summary">{{ summary }}</p>
    <h4>Collections:</h4>
    <ul class="usage-collections" aria-label="Target Collections" tabindex="0">
      <li v-for="collection in collections" :key="collection.id">
        <a v-if="collection.name.trim()" :href="`#business-layer/collections/${collection.id}`">{{
          collection.name
        }}</a>
        <span v-else>Unavailable collection</span>
      </li>
      <li v-if="!collections.length">Unavailable collection</li>
    </ul>
    <p v-if="incomplete" role="alert">
      Some Collection details are unavailable. Reload to try again.
    </p>
  </MarketplaceHoverCard>
</template>

<style scoped>
svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  flex: none;
}
.usage-empty {
  color: var(--fg-secondary);
}
.usage-summary {
  margin: 0 0 var(--space-3);
  line-height: var(--line-height-body);
}
h4 {
  margin: 0 0 var(--space-2);
  font-size: inherit;
}
.usage-collections {
  max-height: calc(7 * var(--space-5));
  margin: 0;
  overflow: auto;
  padding: var(--space-1) var(--space-5);
  overflow-wrap: anywhere;
}
.usage-collections li + li {
  margin-top: var(--space-1);
}
.usage-collections a {
  color: var(--status-info);
}
</style>

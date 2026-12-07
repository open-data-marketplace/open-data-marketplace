<script setup lang="ts">
import type { ExplorerNode } from '../../services/dataExplorer';
import BusinessOriginBadge from '../business_term/BusinessOriginBadge.vue';
import MarketplaceHoverCard from '../shared/MarketplaceHoverCard.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import EntityIcon from '../shared/EntityIcon.vue';
defineProps<{ node: ExplorerNode }>();
</script>
<template>
  <BusinessOriginBadge
    v-if="node.is_imported"
    :term="{
      name: node.name,
      kind: node.kind === 'business_object' ? 'business_object' : 'business_attribute',
      is_imported: true,
      referenced_business_concept_id: node.referenced_business_concept_id,
      origin: node.origin,
    }"
  />
  <MarketplaceHoverCard
    v-else
    :label="`Authoritative concept details for ${node.name}`"
    :dialog-label="`Authoritative concept for ${node.name}`"
    panel-class="explorer-authority-popover"
  >
    <template #trigger><MarketplaceStatusBadge label="Authoritative" tone="success" /></template>
    <h3>
      <EntityIcon
        :entity-type="node.kind === 'business_object' ? 'business_object' : 'business_attribute'"
        size="xs"
      />Authoritative concept
    </h3>
    <dl>
      <dt>Name</dt>
      <dd>
        <a :href="`#${node.route}`">{{ node.name }}</a>
      </dd>
      <dt>Collection</dt>
      <dd>
        <a v-if="node.collection" :href="`#business-layer/collections/${node.collection.id}`">{{
          node.collection.name
        }}</a>
      </dd>
      <dt>Data domain</dt>
      <dd>{{ node.domain }}</dd>
      <dt>Owner</dt>
      <dd>{{ node.owner }}</dd>
      <dt>Status</dt>
      <dd>{{ node.archived ? 'Archived' : node.status }}</dd>
    </dl>
    <h4>Used in other collections</h4>
    <ul v-if="node.adopted_collections?.length">
      <li v-for="collection in node.adopted_collections" :key="collection.id">
        <a :href="`#business-layer/collections/${collection.id}`">{{ collection.name }}</a>
      </li>
    </ul>
    <p v-else>No virtual-reference implementations found.</p>
    <p class="explorer-popup-hint">Press Escape to close.</p>
  </MarketplaceHoverCard>
</template>
<style scoped>
h3 {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--status-success);
}
dl {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: var(--space-2) var(--space-4);
  margin: 0;
}
dt,
.explorer-popup-hint {
  color: var(--fg-secondary);
}
dd {
  margin: 0;
  overflow-wrap: anywhere;
}
ul {
  max-height: var(--tag-list-height);
  overflow: auto;
  padding-left: var(--space-4);
}
</style>

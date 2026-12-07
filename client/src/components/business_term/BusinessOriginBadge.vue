<script setup lang="ts">
import { ExternalLink } from '@lucide/vue';
import { computed } from 'vue';
import type { BusinessTerm } from '../../services/businessTerms';
import UserLink from '../shared/UserLink.vue';
import { entityVisualTokens } from '../shared/entityVisuals';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceHoverCard from '../shared/MarketplaceHoverCard.vue';

const props = defineProps<{
  term: Pick<
    BusinessTerm,
    'name' | 'kind' | 'is_imported' | 'referenced_business_concept_id' | 'origin'
  >;
}>();
const imported = computed(
  () => props.term.referenced_business_concept_id != null || props.term.is_imported === true,
);
const colors = entityVisualTokens('business_attribute');
</script>

<template>
  <MarketplaceStatusBadge v-if="!imported" class="origin-local" label="Local" tone="neutral" />
  <MarketplaceHoverCard
    v-else
    class="origin-imported"
    :label="`Imported reference details for ${term.name}`"
    :dialog-label="`Imported reference for ${term.name}`"
    panel-class="origin-popover"
  >
    <template #trigger>
      <MarketplaceStatusBadge label="Imported" tone="info">
        <template #leading><ExternalLink aria-hidden="true" /></template>
      </MarketplaceStatusBadge>
    </template>
    <h3 :style="{ color: colors.color }"><ExternalLink aria-hidden="true" />Imported reference</h3>
    <dl>
      <dt>Original item</dt>
      <dd>
        <a
          v-if="term.origin && term.referenced_business_concept_id"
          :href="`#business-terms/${term.referenced_business_concept_id}`"
          >{{ term.name }}</a
        ><span v-else>Unavailable</span>
      </dd>
      <dt>Type</dt>
      <dd>{{ term.kind === 'business_object' ? 'Business object' : 'Business attribute' }}</dd>
      <dt>Collection</dt>
      <dd>
        <a v-if="term.origin" :href="`#business-layer/collections/${term.origin.collection.id}`">{{
          term.origin.collection.name
        }}</a
        ><span v-else>Unavailable</span>
      </dd>
      <dt>Data domain</dt>
      <dd>{{ term.origin?.data_domain.name ?? 'Unavailable' }}</dd>
      <dt>Owner</dt>
      <dd>
        <UserLink
          v-if="term.origin?.owner"
          :user-id="term.origin.owner.id"
          :display-name="term.origin.owner.display_name"
          show-avatar
        /><span v-else>Unavailable</span>
      </dd>
    </dl>
    <p v-if="!term.origin" role="alert">
      Origin details are unavailable. Reload the Collection or contact its owner.
    </p>
    <p v-if="term.origin?.archived" class="origin-archived">Original item is archived.</p>
    <p class="origin-explanation">
      This is a virtual reference. The definition and governance are managed in the original
      Collection.
    </p>
  </MarketplaceHoverCard>
</template>

<style scoped>
svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  flex: none;
}
dl {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: var(--space-2) var(--space-4);
  margin: 0;
}
dt {
  color: var(--fg-secondary);
}
dd {
  margin: 0;
  overflow-wrap: anywhere;
}
.origin-explanation {
  margin: var(--space-4) 0 0;
  padding-top: var(--space-3);
  border-top: var(--border-width) solid var(--border-subtle);
  color: var(--fg-secondary);
}
.origin-archived {
  color: var(--fg-secondary);
}
</style>

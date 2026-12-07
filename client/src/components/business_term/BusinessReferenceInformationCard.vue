<script setup lang="ts">
import { ExternalLink } from '@lucide/vue';
import type { BusinessTerm } from '../../services/businessTerms';
import MarketplaceInformationCard from '../shared/MarketplaceInformationCard.vue';

defineProps<{ term: BusinessTerm }>();
</script>

<template>
  <MarketplaceInformationCard
    v-if="term.authoritative_concept"
    class="business-reference-information"
    title="Reference information"
    title-id="business-reference-information-title"
  >
    <dl>
      <div>
        <dt>ID (this reference)</dt>
        <dd>{{ term.id }}</dd>
      </div>
      <div>
        <dt>References</dt>
        <dd>
          <a :href="`#business-terms/${term.authoritative_concept.id}`"
            >{{ term.authoritative_concept.id }} <ExternalLink aria-hidden="true"
          /></a>
        </dd>
      </div>
      <div>
        <dt>Original item</dt>
        <dd>
          <a :href="`#business-terms/${term.authoritative_concept.id}`"
            >{{ term.authoritative_concept.name }} <ExternalLink aria-hidden="true"
          /></a>
        </dd>
      </div>
      <div>
        <dt>Original collection</dt>
        <dd>
          <a :href="`#business-layer/collections/${term.authoritative_concept.collection.id}`"
            >{{ term.authoritative_concept.collection.name }} <ExternalLink aria-hidden="true"
          /></a>
        </dd>
      </div>
      <div>
        <dt>Original domain</dt>
        <dd>
          <a :href="`#domains/${term.authoritative_concept.data_domain.id}`">{{
            term.authoritative_concept.data_domain.name
          }}</a>
        </dd>
      </div>
    </dl>
  </MarketplaceInformationCard>
</template>

<style scoped>
.business-reference-information dl {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 0;
}
.business-reference-information dl > div {
  display: grid;
  grid-template-columns: minmax(0, 0.8fr) minmax(0, 1fr);
  gap: var(--space-3);
  padding: var(--space-2) 0;
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.business-reference-information dl > div:last-child {
  border-bottom: 0;
}
.business-reference-information dt {
  margin: 0;
  font-size: var(--font-size-caption);
}
.business-reference-information dd {
  font-size: var(--font-size-caption);
}
svg {
  display: inline;
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  vertical-align: middle;
}
</style>

<script setup lang="ts">
import { computed } from 'vue';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
export type BusinessTermTab = 'overview' | 'relationships' | 'explorer';

const props = defineProps<{ termId: number; active: BusinessTermTab; kind?: string }>();

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() =>
  [
    { id: 'overview', label: 'Overview' },
    { id: 'relationships', label: 'Relationships' },
    ...(['business_object', 'business_attribute'].includes(props.kind ?? '')
      ? [{ id: 'explorer', label: 'Data Explorer' }]
      : []),
  ].map((item) => ({
    ...item,
    controlId: `business-term-${item.id}`,
    href: `#business-terms/${props.termId}${item.id === 'overview' ? '' : '/' + item.id}`,
  })),
);
</script>

<template>
  <MarketplacePageNavigation
    scope="main"
    class="business-term-tabs"
    aria-label="Business term sections"
    :items="pageNavigationItems"
    :active-id="active"
    mode="links"
  />
</template>

<script setup lang="ts">
import type { BusinessTerm } from '../../services/businessTerms';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';

const props = defineProps<{ status: BusinessTerm['status'] }>();
</script>

<template>
  <MarketplaceStatusBadge
    :label="props.status === 'published' ? 'Published' : 'Draft'"
    :tone="props.status === 'published' ? 'success' : 'warning'"
    with-indicator
  />
</template>

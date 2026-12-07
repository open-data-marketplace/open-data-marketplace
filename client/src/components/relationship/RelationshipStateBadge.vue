<script setup lang="ts">
import { computed } from 'vue';
import type { TermRelationship } from '../../services/relationships';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';

const props = defineProps<{
  relationship: Pick<TermRelationship, 'state' | 'pending_retirement'>;
}>();

const presentation = computed(() => {
  if (props.relationship.state === 'draft')
    return { label: 'Draft – not yet published', tone: 'warning' as const };
  if (props.relationship.state === 'retired') return { label: 'Retired', tone: 'neutral' as const };
  if (props.relationship.pending_retirement)
    return { label: 'Published – retirement pending', tone: 'warning' as const };
  return { label: 'Published', tone: 'success' as const };
});
</script>

<template>
  <MarketplaceStatusBadge :label="presentation.label" :tone="presentation.tone" with-indicator />
</template>

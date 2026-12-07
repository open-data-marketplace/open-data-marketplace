<script setup lang="ts">
import { computed } from 'vue';
import { assetTypeIcon, normalizeAssetType } from './assetTypeIcons';

const props = defineProps<{ type: string }>();
// Selection and management use the same physical-kind symbols as the catalogue.
const kind = computed(() => normalizeAssetType(props.type));
const icon = computed(() => assetTypeIcon(props.type));
</script>

<template>
  <span class="technical-asset-icon" :class="`technical-asset-icon--${kind}`" aria-hidden="true">
    <component :is="icon" />
  </span>
</template>

<style scoped>
.technical-asset-icon {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  width: var(--space-8);
  height: var(--space-8);
  border-radius: var(--radius-md);
  /* Asset membership uses the same blue identity as catalogue records in both themes. */
  background: var(--entity-data-asset-background);
  color: var(--entity-data-asset-color);
}
.technical-asset-icon svg {
  width: var(--space-4);
  height: var(--space-4);
}
</style>

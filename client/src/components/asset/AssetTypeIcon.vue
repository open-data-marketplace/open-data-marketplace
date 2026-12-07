<script setup lang="ts">
import EntityIcon from '../shared/EntityIcon.vue';
// Asset records show their physical kind while retaining shared sizing and theme colors.
withDefaults(defineProps<{ code: string; size?: 'sm' | 'xl' }>(), { size: 'sm' });
</script>
<template>
  <EntityIcon
    entity-type="data_asset"
    :asset-type="code"
    :size="size"
    variant="soft"
    class="asset-type-icon"
    :data-asset-kind="code"
  />
</template>

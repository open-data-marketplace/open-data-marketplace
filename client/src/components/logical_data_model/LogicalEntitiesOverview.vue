<script setup lang="ts">
import LogicalEntityList from './LogicalEntityList.vue';
import LogicalEntityAttributes from './LogicalEntityAttributes.vue';

defineProps<{
  modelId: number;
  chooseForAttributes?: boolean;
  routeQuery?: string;
}>();
</script>

<template>
  <LogicalEntityAttributes v-if="chooseForAttributes" :model-id="modelId" />
  <LogicalEntityList v-else :model-id="modelId" />
</template>

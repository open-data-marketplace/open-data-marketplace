<script setup lang="ts">
import { lazyComponent } from '../shared/lazyComponent';

// Catalogue and import share one deferred entry so the import form stays outside the initial shell.
defineProps<{ importing: boolean }>();
const Overview = lazyComponent(() => import('./LogicalDataModelsOverview.vue'));
const ImportPage = lazyComponent(() => import('./LogicalModelImportPage.vue'));
</script>

<template>
  <component :is="importing ? ImportPage : Overview" />
</template>

<script setup lang="ts">
import { Database } from '@lucide/vue';
// A shared database glyph identifies connector controls across supported providers.
</script>
<template>
  <Database class="connector-icon" aria-hidden="true" />
</template>
<style scoped>
.connector-icon {
  flex-shrink: 0;
  width: var(--entity-icon-xl);
  height: var(--entity-icon-xl);
  color: var(--link-color);
}
</style>

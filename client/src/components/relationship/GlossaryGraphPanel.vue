<script setup lang="ts">
import TermRelationshipExplorer from './graph/TermRelationshipExplorer.vue';

defineProps<{ glossaryId: number }>();
</script>

<template>
  <section
    id="glossary-graph-panel"
    class="glossary-graph-panel"
    role="tabpanel"
    tabindex="0"
    aria-labelledby="glossary-graph-tab"
  >
    <TermRelationshipExplorer :glossary-id="glossaryId" />
  </section>
</template>

<style scoped>
.glossary-graph-panel {
  min-width: 0;
  padding-top: var(--space-5);
}
</style>

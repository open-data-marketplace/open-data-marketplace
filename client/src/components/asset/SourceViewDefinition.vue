<script setup lang="ts">
import { computed } from 'vue';
const props = defineProps<{ metadata: Record<string, unknown> | null }>();
// Display only definitions collected with the source administrator's explicit opt-in.
const definition = computed(() => {
  const ownership = props.metadata?._source_sync;
  if (ownership && typeof ownership === 'object' && 'properties' in ownership) {
    const properties = ownership.properties;
    if (
      properties &&
      typeof properties === 'object' &&
      'view_definition' in properties &&
      typeof properties.view_definition === 'string' &&
      properties.view_definition
    )
      return properties.view_definition;
  }
  // Authorized SQL collection fills a missing REST definition, without executing or inferring from its text.
  const enrichment = props.metadata?._databricks_sql;
  if (!enrichment || typeof enrichment !== 'object' || !('views' in enrichment)) return '';
  const view = enrichment.views;
  return view &&
    typeof view === 'object' &&
    'view_definition' in view &&
    typeof view.view_definition === 'string'
    ? view.view_definition
    : '';
});
</script>
<template>
  <details v-if="definition" class="source-view-definition">
    <summary>Collected view definition</summary>
    <p>
      Provider-supplied definition. Marketplace does not execute this text or infer lineage from it.
    </p>
    <pre>{{ definition }}</pre>
  </details>
</template>
<style scoped>
.source-view-definition {
  margin-block: var(--space-4);
}
.source-view-definition pre {
  padding: var(--space-3);
  background: var(--bg-surface);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
</style>

<script setup lang="ts">
import type { LineageOutcome } from '../../services/generated/lineage_outcome';
// Keep lineage failures and counts separate from successful metadata import.
defineProps<{ outcome?: LineageOutcome | null }>();
</script>
<template>
  <section v-if="outcome" aria-label="Lineage collection result" class="source-lineage-result">
    <h3>Lineage collection: {{ outcome.status }}</h3>
    <p>
      {{ outcome.label }} ·
      {{ outcome.complete ? 'Collection complete' : 'No complete provider coverage' }}
    </p>
    <p>
      {{ outcome.observations_fetched }} observations ·
      {{ outcome.relationships_created }} relationships created ·
      {{ outcome.relationships_refreshed }} refreshed ·
      {{ outcome.observations_deduplicated }} duplicates ignored
    </p>
    <p>
      {{ outcome.unresolved_endpoints }} unresolved · {{ outcome.excluded_endpoints }} excluded /
      out of scope · {{ outcome.external_endpoints }} external endpoints skipped ·
      {{ outcome.unsupported_capability }} unsupported · {{ outcome.errors }} errors
    </p>
    <p>
      Displayed imported lineage is limited to included assets in this source system’s scan scope.
      Previously imported relationships are preserved.
    </p>
    <p v-for="reason in outcome.diagnostics" :key="reason">{{ reason.split('_').join(' ') }}</p>
  </section>
</template>
<style scoped>
.source-lineage-result {
  display: grid;
  gap: var(--space-2);
  padding-block: var(--space-3);
}
.source-lineage-result p {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
</style>

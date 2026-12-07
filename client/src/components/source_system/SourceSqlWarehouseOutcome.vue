<script setup lang="ts">
import type { SqlWarehouseOutcome } from '../../services/generated/sql_warehouse_outcome';
defineProps<{ outcome: SqlWarehouseOutcome; lineage?: boolean }>();
</script>
<template>
  <div class="sql-outcome">
    <p>
      {{
        lineage
          ? 'Observed runtime dependencies link existing, eligible Assets. Empty or incomplete results do not remove previously imported lineage.'
          : 'SQL enriches visible, eligible Assets. A completed query does not prove complete source visibility.'
      }}
    </p>
    <dl>
      <div v-for="phase in outcome.phases" :key="phase.phase">
        <dt>{{ phase.phase.replace(/_/g, ' ') }}</dt>
        <dd>
          {{ phase.status.replace(/_/g, ' ') }} · {{ phase.records }} rows ·
          {{ phase.matched }} matched · {{ phase.unresolved }} unresolved
        </dd>
        <dd v-if="phase.message">{{ phase.message }}</dd>
      </div>
    </dl>
  </div>
</template>
<style scoped>
.sql-outcome {
  display: grid;
  gap: var(--space-3);
}
.sql-outcome p,
.sql-outcome dl {
  margin: 0;
}
.sql-outcome dl {
  display: grid;
  gap: var(--space-2);
}
.sql-outcome dl > div {
  display: grid;
  gap: var(--space-1);
  padding-block: var(--space-2);
  border-bottom: 1px solid var(--border-default);
}
.sql-outcome dt {
  font-weight: var(--font-weight-semibold);
}
.sql-outcome dd {
  margin: 0;
  color: var(--fg-secondary);
  overflow-wrap: anywhere;
}
</style>

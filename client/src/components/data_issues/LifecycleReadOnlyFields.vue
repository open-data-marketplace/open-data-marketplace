<script setup lang="ts">
import type { HistoryField } from '../../services/generated/history_field';
import { historyDate } from '../../services/dataIssueHistory';
import { safeExternalUrl } from '../../services/sourceSystems';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';

defineProps<{ fields: HistoryField[] }>();
function link(field: HistoryField): string | null {
  // Stored links remain text unless they have an explicitly supported web protocol.
  return /\.(?:external_url|url)$/.test(field.field) ? safeExternalUrl(field.value) : null;
}
</script>
<template>
  <dl class="lifecycle-fields">
    <div
      v-for="field in fields"
      :key="field.field"
      class="lifecycle-field"
      :class="{ 'lifecycle-field--long': field.kind === 'text' }"
    >
      <dt>{{ field.label }}</dt>
      <dd>
        <a
          v-if="link(field)"
          :href="link(field) ?? undefined"
          target="_blank"
          rel="noopener noreferrer"
          >{{ field.value }}</a
        >
        <MarketplaceStatusBadge
          v-else-if="['severity', 'priority', 'verification_result'].includes(field.field)"
          :label="field.value ?? 'Not set'"
          :tone="
            field.value === 'Passed' ? 'success' : field.value === 'Failed' ? 'danger' : 'neutral'
          "
        />
        <template v-else>{{
          field.value === null
            ? 'Not set'
            : field.kind === 'date'
              ? historyDate(field.value)
              : field.value
        }}</template>
      </dd>
    </div>
  </dl>
</template>
<style scoped>
.lifecycle-fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-4);
  margin: 0;
}
.lifecycle-field {
  min-width: 0;
}
.lifecycle-field--long {
  grid-column: 1 / -1;
}
dt {
  margin-bottom: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
dd {
  margin: 0;
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-canvas);
  color: var(--fg-primary);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
a {
  color: var(--link-color);
  text-decoration: underline;
}
@media (max-width: 600px) {
  .lifecycle-fields {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

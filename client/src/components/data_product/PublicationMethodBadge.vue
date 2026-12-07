<script setup lang="ts">
import { Code2, Users, CircleHelp } from '@lucide/vue';
import { computed } from 'vue';
import type { DataProduct } from '../../services/dataProducts';
import { publicationMethod } from './publicationPresentation';

// Stored-release viewers omit this prop; only explicit working proposals use the creation-only label.
const props = withDefaults(
  defineProps<{
    method?: DataProduct['publication_method'] | null;
    known: boolean;
    published?: boolean;
  }>(),
  { published: true },
);
const presentation = computed(() => publicationMethod(props.method, props.known, props.published));
const knownMethod = computed(() => props.known && !!props.method);
</script>

<template>
  <span
    class="publication-method-badge"
    :class="
      knownMethod ? `publication-method-badge--${method}` : 'publication-method-badge--unknown'
    "
    :title="presentation.explanation"
  >
    <CircleHelp v-if="!knownMethod" aria-hidden="true" />
    <Users v-else-if="method === 'steward_ui'" aria-hidden="true" />
    <Code2 v-else aria-hidden="true" />
    {{ presentation.label }}
  </span>
</template>

<style scoped>
.publication-method-badge {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--status-neutral-bg);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  font-weight: var(--font-weight-semibold);
}
.publication-method-badge--programmatic {
  background: var(--status-info-bg);
  color: var(--status-info);
}
.publication-method-badge--steward_ui {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.publication-method-badge svg {
  width: var(--entity-icon-xs);
  height: var(--entity-icon-xs);
  flex-shrink: 0;
}
</style>

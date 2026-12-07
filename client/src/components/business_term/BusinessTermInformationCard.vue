<script setup lang="ts">
import type { BusinessTerm } from '../../services/businessTerms';
import BusinessTermStatusBadge from './BusinessTermStatusBadge.vue';

defineProps<{ term: BusinessTerm; publication?: boolean }>();

function formatDate(value: string | undefined) {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  return new Intl.DateTimeFormat('en-GB', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date);
}
</script>

<template>
  <section
    class="business-term-sidebar-card business-term-information"
    :class="{ 'business-term-information--publication': publication }"
    aria-labelledby="business-term-information-title"
  >
    <h2 id="business-term-information-title">
      {{
        term.kind === 'business_object'
          ? 'Object information'
          : term.kind === 'business_attribute'
            ? 'Attribute information'
            : 'Term information'
      }}
    </h2>
    <dl>
      <div>
        <dt>ID</dt>
        <dd>{{ term.id }}</dd>
      </div>
      <div v-if="formatDate(term.created_at)">
        <dt>Created</dt>
        <dd>{{ formatDate(term.created_at) }}</dd>
      </div>
      <div v-if="formatDate(term.updated_at)">
        <dt>Last updated</dt>
        <dd>{{ formatDate(term.updated_at) }}</dd>
      </div>
      <template v-if="publication">
        <div>
          <dt>Status</dt>
          <dd><BusinessTermStatusBadge :status="term.status" /></dd>
        </div>
        <div>
          <dt>Published version</dt>
          <dd>{{ term.published_revision_id ? term.version : 'Not published' }}</dd>
        </div>
      </template>
    </dl>
  </section>
</template>

<style scoped>
.business-term-sidebar-card {
  min-width: 0;
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.business-term-sidebar-card h2 {
  margin: 0 0 var(--space-4);
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-card-title);
  line-height: var(--line-height-heading);
}
.business-term-information dl {
  margin: 0;
}
.business-term-information dl > div {
  display: grid;
  grid-template-columns: minmax(5rem, 0.8fr) minmax(0, 1fr);
  gap: var(--space-3);
  padding: var(--space-3) 0;
  border-bottom: 1px solid var(--border-subtle);
}
.business-term-information dl > div:last-child {
  padding-bottom: 0;
  border-bottom: 0;
}
.business-term-information dt {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.business-term-information dd {
  min-width: 0;
  margin: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
  overflow-wrap: anywhere;
}
.business-term-information--publication dl > div {
  padding-block: var(--space-2);
}
.business-term-information--publication dt,
.business-term-information--publication dd {
  font-size: var(--font-size-caption);
}
@media (max-width: 700px) {
  .business-term-sidebar-card {
    padding: var(--space-4);
  }
}
</style>

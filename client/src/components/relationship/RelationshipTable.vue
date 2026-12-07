<script setup lang="ts">
import { computed } from 'vue';
import { ArrowDownLeft, ArrowRight, Network } from '@lucide/vue';
import type { TermRelationship } from '../../services/relationships';
import { ENTITY_VISUALS } from '../shared/entityVisuals';
import EntityIcon from '../shared/EntityIcon.vue';
import RelationshipCriticalityBadge from './RelationshipCriticalityBadge.vue';
import RelationshipStateBadge from './RelationshipStateBadge.vue';

const props = defineProps<{
  rows: TermRelationship[];
  incoming?: boolean;
  dense?: boolean;
  businessLayer: boolean;
  glossaryNames: Map<number, string>;
  canManage: boolean;
}>();
const title = computed(() =>
  props.incoming ? 'Incoming relationships' : 'Outgoing relationships',
);
const relatedLabel = computed(
  () => `${props.incoming ? 'Source' : 'Target'} ${props.businessLayer ? 'concept' : 'term'}`,
);
const ownerLabel = computed(() => `Owning ${props.businessLayer ? 'collection' : 'glossary'}`);
const conceptNoun = computed(() => (props.businessLayer ? 'concept' : 'term'));
// Incoming uses the configured inverse wording, but never reverses the underlying criticality.
const relationLabel = (row: TermRelationship) =>
  props.incoming ? (row.type_inverse_label ?? `${row.type_label} (incoming)`) : row.type_label;
const related = (row: TermRelationship) =>
  props.incoming
    ? {
        id: row.subject_term_id,
        name: row.subject_name,
        kind: row.subject_kind ?? 'business_term',
        glossary: row.subject_glossary_id,
      }
    : {
        id: row.object_term_id,
        name: row.object_name,
        kind: row.object_kind ?? 'business_term',
        glossary: row.object_glossary_id,
      };
const glossaryName = (id: number) =>
  props.glossaryNames.get(id) ?? `Another ${props.businessLayer ? 'collection' : 'glossary'}`;
</script>

<template>
  <section
    class="relationship-overview"
    :class="{ 'relationship-overview--dense': dense }"
    :aria-label="title"
  >
    <header class="relationship-overview__header">
      <component
        :is="incoming ? ArrowDownLeft : ArrowRight"
        class="relationship-overview__direction"
        :class="{ 'relationship-overview__direction--incoming': incoming }"
        aria-hidden="true"
      />
      <div>
        <h3>{{ title }}</h3>
        <p>
          {{
            incoming
              ? `These are relationships where this ${conceptNoun} is the target. They show which ${conceptNoun}s are related to this ${conceptNoun}.`
              : `These are relationships where this ${conceptNoun} is the subject. They show how this ${conceptNoun} is related to other ${conceptNoun}s.`
          }}
        </p>
      </div>
      <slot name="header-actions" />
    </header>
    <p v-if="!rows.length" class="relationship-overview__empty">
      {{
        incoming
          ? `No other ${conceptNoun}s point to this ${conceptNoun}.`
          : `This ${conceptNoun} has no outgoing relationships.`
      }}
    </p>
    <table
      v-else
      class="relationship-overview__table"
      :class="{ 'relationship-overview__table--actions': canManage }"
    >
      <caption class="sr-only">
        {{
          title
        }}
      </caption>
      <thead>
        <tr>
          <th scope="col">Relationship</th>
          <th scope="col">{{ relatedLabel }}</th>
          <th scope="col">Type</th>
          <th scope="col">Critical in this context</th>
          <th scope="col">State</th>
          <th scope="col">{{ ownerLabel }}</th>
          <th v-if="canManage" scope="col">Actions</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="row.id" :data-relationship-id="row.id">
          <td data-label="Relationship">
            <span class="relationship-overview__predicate"
              ><Network aria-hidden="true" />{{ relationLabel(row) }}</span
            >
          </td>
          <td :data-label="relatedLabel">
            <a class="relationship-overview__concept" :href="`#business-terms/${related(row).id}`"
              ><EntityIcon :entity-type="related(row).kind" size="sm" /><span
                ><strong>{{ related(row).name }}</strong
                ><small v-if="dense">
                  {{ ENTITY_VISUALS[related(row).kind].label }} ·
                  {{ glossaryName(related(row).glossary) }}
                </small>
                <template v-else>
                  <small>{{ ENTITY_VISUALS[related(row).kind].label }}</small>
                  <small>{{ glossaryName(related(row).glossary) }}</small>
                </template></span
              ></a
            >
          </td>
          <td data-label="Type">{{ row.type_label }}</td>
          <td data-label="Critical in this context">
            <RelationshipCriticalityBadge :critical="row.is_critical" />
          </td>
          <td data-label="State"><RelationshipStateBadge :relationship="row" /></td>
          <td :data-label="ownerLabel">{{ glossaryName(row.owning_glossary_id) }}</td>
          <td v-if="canManage" data-label="Actions"><slot name="actions" :row="row" /></td>
        </tr>
      </tbody>
    </table>
  </section>
</template>

<style scoped>
.relationship-overview {
  min-width: 0;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-subtle);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.relationship-overview__header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
  margin-bottom: var(--space-4);
}
.relationship-overview__header > div {
  flex: 1;
  min-width: 0;
}
.relationship-overview__header h3 {
  margin: 0 0 var(--space-1);
  font-size: var(--font-size-card-title);
  color: var(--fg-primary);
}
.relationship-overview__header p,
.relationship-overview__empty {
  font-size: var(--font-size-caption);
  color: var(--fg-secondary);
}
.relationship-overview__direction {
  box-sizing: content-box;
  flex-shrink: 0;
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  padding: var(--space-2);
  border-radius: var(--radius-pill);
  color: var(--status-info);
  background: var(--status-info-bg);
}
.relationship-overview__table {
  width: 100%;
  border-collapse: collapse;
  table-layout: fixed;
  font-size: var(--font-size-caption);
  color: var(--fg-primary);
}
.relationship-overview__direction--incoming {
  color: var(--status-success);
  background: var(--status-success-bg);
}
.relationship-overview__table :deep(.marketplace-status-badge) {
  max-width: 100%;
  white-space: normal;
}
.relationship-overview__table th,
.relationship-overview__table td {
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-subtle);
  text-align: left;
  vertical-align: middle;
  overflow-wrap: anywhere;
}
.relationship-overview__table th {
  background: var(--bg-subtle);
  font-size: var(--font-size-badge);
  font-weight: var(--font-weight-semibold);
}
.relationship-overview__table th:nth-child(2) {
  width: 22%;
}
.relationship-overview__table--actions th:last-child {
  width: 8%;
}
.relationship-overview__concept {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--link-color);
  text-decoration: none;
}
.relationship-overview__concept > span {
  min-width: 0;
}
.relationship-overview__concept small {
  display: block;
  color: var(--fg-secondary);
  margin-top: var(--space-1);
}
.relationship-overview__predicate {
  display: inline-flex;
  gap: var(--space-2);
  align-items: center;
}
.relationship-overview__predicate svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  flex-shrink: 0;
  color: var(--link-color);
}
/* The parent overview already frames the relationship groups. */
.relationship-overview--dense {
  padding: 0;
  border: 0;
}
.relationship-overview--dense .relationship-overview__header {
  margin-bottom: var(--space-2);
}
.relationship-overview--dense .relationship-overview__table :is(th, td) {
  padding-block: var(--space-1);
}
.relationship-overview--dense .relationship-overview__concept small {
  margin-top: 0;
}
@media (max-width: 1200px) {
  .relationship-overview__table,
  .relationship-overview__table tbody {
    display: block;
  }
  .relationship-overview__table thead {
    display: none;
  }
  .relationship-overview__table tr {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: var(--space-2) var(--space-3);
    padding: var(--space-3) 0;
    border-top: var(--border-width) solid var(--border-subtle);
  }
  .relationship-overview__table td {
    display: flex;
    flex-wrap: wrap;
    min-width: 0;
    align-items: center;
    gap: var(--space-1) var(--space-2);
    border: 0;
    padding: var(--space-1);
  }
  .relationship-overview__table td::before {
    content: attr(data-label);
    width: 100%;
    color: var(--fg-secondary);
    font-size: var(--font-size-badge);
  }
  .relationship-overview__table td:nth-child(2) {
    grid-row: 1;
    grid-column: 1 / -1;
  }
}
@media (max-width: 420px) {
  .relationship-overview__table tr {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 540px) {
  .relationship-overview__header {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    align-items: start;
  }
  .relationship-overview__header :deep(.comment-button) {
    grid-column: 1 / -1;
    justify-self: start;
  }
}
</style>

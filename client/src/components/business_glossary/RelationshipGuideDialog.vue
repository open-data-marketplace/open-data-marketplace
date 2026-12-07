<script setup lang="ts">
import { ChevronRight, Info, Network } from '@lucide/vue';
import { starterRelationshipTypes } from '../../services/generated/starter_relationship_types';
import VocabularyGuideDialog from './VocabularyGuideDialog.vue';

const emit = defineEmits<{ close: [] }>();
const relationshipTypes = Object.values(starterRelationshipTypes);
// Examples explain direction without implying that a concept must be an Object rather than a Term.
const examples = [
  { type: starterRelationshipTypes.is_a, subject: 'Customer', object: 'Party' },
  { type: starterRelationshipTypes.part_of, subject: 'Customer Address', object: 'Customer' },
  {
    type: starterRelationshipTypes.derived_from,
    subject: 'Customer Segment',
    object: 'Customer Profile',
  },
  { type: starterRelationshipTypes.related_to, subject: 'Customer', object: 'Agreement' },
];
</script>

<template>
  <VocabularyGuideDialog
    class="relationship-guide-dialog"
    title="Link with relationships"
    subtitle="Connect business concepts using relationship types"
    :icon="Network"
    tone="relationships"
    wide
    @close="emit('close')"
  >
    <div class="relationship-guide-layout">
      <div class="relationship-guide-explanation">
        <section>
          <h3>Why use relationships?</h3>
          <p>
            Relationships show how business concepts are connected. They provide context, improve
            understanding and make meaning easier to navigate and reuse. Use the relationship type
            that best expresses the business meaning of the connection.
          </p>
        </section>
        <section>
          <h3>Common relationship types</h3>
          <table
            class="relationship-guide-types"
            role="table"
            aria-label="Common relationship types"
          >
            <colgroup>
              <col />
              <col />
              <col />
            </colgroup>
            <thead>
              <tr>
                <th scope="col">Relationship type</th>
                <th scope="col">Description</th>
                <th scope="col">Inverse</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="type in relationshipTypes" :key="type.key">
                <th scope="row">
                  <strong>{{ type.label }}</strong
                  ><code>{{ type.key }}</code>
                </th>
                <td>{{ type.description }}</td>
                <td>
                  <span class="relationship-guide-types__mobile-label">Inverse: </span
                  >{{ type.inverse_label }}
                </td>
              </tr>
            </tbody>
          </table>
        </section>
      </div>
      <section class="relationship-guide-examples" aria-label="Examples in context">
        <h3>Examples in context</h3>
        <figure v-for="example in examples" :key="example.type.key" class="relationship-example">
          <figcaption>{{ example.type.label }}</figcaption>
          <div
            class="relationship-example__diagram"
            role="img"
            :aria-label="`${example.subject} ${example.type.label} ${example.object}`"
          >
            <span class="relationship-example__node">{{ example.subject }}</span>
            <span class="relationship-example__connector" aria-hidden="true">
              <span class="relationship-example__label">{{ example.type.label }}</span>
              <span class="relationship-example__arrow"><span /><ChevronRight /></span>
            </span>
            <span class="relationship-example__node">{{ example.object }}</span>
          </div>
        </figure>
      </section>
    </div>
    <aside class="relationship-guide-callout">
      <Info aria-hidden="true" />
      <div>
        <h3>Choose the right relationship type</h3>
        <p>
          Select the relationship type that best matches the business meaning of the connection.
        </p>
      </div>
    </aside>
  </VocabularyGuideDialog>
</template>

<style scoped>
.relationship-guide-layout {
  display: grid;
  grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr);
  align-items: start;
  gap: var(--space-4);
}
.relationship-guide-explanation {
  display: grid;
  min-width: 0;
  gap: var(--space-4);
}
.relationship-guide-dialog h3 {
  margin: 0 0 var(--space-2);
  color: var(--fg-heading);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-card-title);
  line-height: var(--line-height-heading);
}
.relationship-guide-dialog p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
.relationship-guide-types {
  width: 100%;
  overflow: hidden;
  border: var(--border-width) solid var(--border-default);
  border-spacing: 0;
  border-radius: var(--radius-md);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
  table-layout: fixed;
}
.relationship-guide-types col:nth-child(1) {
  width: 33%;
}
.relationship-guide-types col:nth-child(2) {
  width: 44%;
}
.relationship-guide-types col:nth-child(3) {
  width: 23%;
}
.relationship-guide-types th,
.relationship-guide-types td {
  padding: var(--space-1) var(--space-2);
  border-inline-end: var(--border-width) solid var(--border-subtle);
  border-bottom: var(--border-width) solid var(--border-subtle);
  text-align: start;
  vertical-align: top;
  overflow-wrap: anywhere;
}
.relationship-guide-types th:last-child,
.relationship-guide-types td:last-child {
  border-inline-end: 0;
}
.relationship-guide-types tr:last-child > * {
  border-bottom: 0;
}
.relationship-guide-types thead th {
  background: var(--bg-subtle);
  color: var(--fg-heading);
  font-weight: var(--font-weight-card-title);
}
.relationship-guide-types strong {
  display: block;
  margin-bottom: var(--space-1);
  color: var(--fg-heading);
}
.relationship-guide-types code {
  display: inline-block;
  padding: 0 var(--space-1);
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  font-weight: normal;
}
.relationship-guide-types__mobile-label {
  display: none;
}
.relationship-guide-examples {
  min-width: 0;
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
}
.relationship-example {
  margin: var(--space-3) 0 0;
}
.relationship-example + .relationship-example {
  padding-top: var(--space-3);
  border-top: var(--border-width) solid var(--border-default);
}
.relationship-example figcaption {
  color: var(--fg-heading);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-card-title);
}
.relationship-example__diagram {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 0.85fr) minmax(0, 1fr);
  align-items: center;
  gap: var(--space-1);
  padding-top: var(--space-3);
}
.relationship-example__node {
  display: grid;
  min-height: var(--space-7);
  align-items: center;
  padding: var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-heading);
  text-align: center;
  overflow-wrap: anywhere;
}
.relationship-example__node:first-child {
  border-color: var(--status-info-bg);
  background: var(--status-info-bg);
  color: var(--status-info);
}
.relationship-example__connector {
  position: relative;
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  line-height: var(--line-height-heading);
  text-align: center;
}
.relationship-example__label {
  position: absolute;
  inset-inline: 0;
  bottom: 100%;
  margin-bottom: var(--space-1);
}
.relationship-example__arrow {
  display: flex;
  align-items: center;
}
.relationship-example__arrow > span {
  flex: 1;
  border-top: var(--border-width) solid currentColor;
}
.relationship-example__arrow svg {
  width: var(--space-3);
  height: var(--space-3);
  flex-shrink: 0;
  margin-inline-start: calc(-1 * var(--space-1));
}
.relationship-guide-callout {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--status-info-bg);
  color: var(--status-info);
}
.relationship-guide-callout > svg {
  width: var(--space-5);
  height: var(--space-5);
  flex-shrink: 0;
}
.relationship-guide-callout h3 {
  margin-bottom: var(--space-1);
}
@media (max-width: 800px) {
  .relationship-guide-layout {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 600px) {
  .relationship-guide-types {
    display: block;
    border: 0;
  }
  .relationship-guide-types colgroup {
    display: none;
  }
  .relationship-guide-types thead {
    position: absolute;
    width: var(--border-width);
    height: var(--border-width);
    overflow: hidden;
    clip-path: inset(50%);
  }
  .relationship-guide-types tbody {
    display: grid;
    width: 100%;
    gap: var(--space-3);
  }
  .relationship-guide-types tbody tr {
    display: grid;
    border: var(--border-width) solid var(--border-default);
    border-radius: var(--radius-md);
  }
  .relationship-guide-types tbody th,
  .relationship-guide-types tbody td {
    padding: var(--space-2);
    border: 0;
  }
  .relationship-guide-types tbody th {
    padding-bottom: 0;
  }
  .relationship-guide-types tbody td:last-child {
    padding-top: 0;
  }
  .relationship-guide-types__mobile-label {
    display: inline;
    font-weight: var(--font-weight-card-title);
  }
  .relationship-example__diagram {
    grid-template-columns: minmax(0, 1fr);
    padding-top: var(--space-2);
    gap: var(--space-2);
  }
  .relationship-example__connector {
    display: grid;
    justify-items: center;
    gap: var(--space-2);
  }
  .relationship-example__label {
    position: static;
    margin: 0;
  }
  .relationship-example__arrow {
    width: var(--space-6);
    height: var(--space-6);
    transform: rotate(90deg);
  }
}
</style>

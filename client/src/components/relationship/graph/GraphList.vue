<script setup lang="ts">
import type { CanonicalGraph } from './graphModel';

defineProps<{ graph: CanonicalGraph; selectedTermId: number | null }>();
const emit = defineEmits<{ select: [termId: number] }>();
</script>

<template>
  <div class="graph-list">
    <table>
      <caption>
        Business terms in the graph
      </caption>
      <thead>
        <tr>
          <th scope="col">Term</th>
          <th scope="col">Glossary</th>
          <th scope="col">Relationships</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="node in graph.nodes.values()" :key="node.id">
          <th scope="row">
            <button
              type="button"
              :aria-pressed="selectedTermId === node.id"
              @click="emit('select', node.id)"
            >
              {{ node.name }}
            </button>
            <span v-if="node.is_root"> (selected term)</span>
          </th>
          <td>
            {{ node.glossary_name }}<span v-if="node.is_external_context"> (external context)</span>
          </td>
          <td>
            {{ node.knownIncident }} loaded<template v-if="node.totalIncident > node.knownIncident"
              >, more available</template
            >
          </td>
        </tr>
      </tbody>
    </table>
    <table>
      <caption>
        Relationships
      </caption>
      <thead>
        <tr>
          <th scope="col">Subject</th>
          <th scope="col">Relationship</th>
          <th scope="col">Target</th>
          <th scope="col">Critical in this context</th>
        </tr>
      </thead>
      <tbody>
        <tr v-if="!graph.edges.length">
          <td colspan="4">No relationships to show.</td>
        </tr>
        <tr v-for="edge in graph.edges" :key="edge.id">
          <td>{{ graph.nodes.get(edge.source_term_id)?.name }}</td>
          <td>{{ edge.type_label }}</td>
          <td>{{ graph.nodes.get(edge.target_term_id)?.name }}</td>
          <td>{{ edge.is_critical ? 'Critical' : 'Not designated critical' }}</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.graph-list {
  display: grid;
  gap: var(--space-5);
  padding: var(--space-4);
  overflow: auto;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--font-size-caption);
}
caption {
  padding-bottom: var(--space-2);
  color: var(--fg-primary);
  font-weight: var(--font-weight-semibold);
  text-align: left;
}
th,
td {
  padding: var(--space-2) var(--space-3);
  border-bottom: 1px solid var(--border-default);
  color: var(--fg-primary);
  text-align: left;
}
thead th {
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  font-weight: var(--font-weight-semibold);
}
tbody th {
  font-weight: 400;
}
button {
  padding: 0;
  border: 0;
  background: none;
  color: var(--link-color);
  font: inherit;
  font-weight: var(--font-weight-semibold);
  text-decoration: underline;
  cursor: pointer;
}
button[aria-pressed='true'] {
  color: var(--fg-primary);
}
button:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: 2px;
}
</style>

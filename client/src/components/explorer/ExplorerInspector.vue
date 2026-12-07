<script setup lang="ts">
import { computed } from 'vue';
import type { ExplorerGraph, ExplorerNode } from '../../services/dataExplorer';
import { connectionPaths, kindLabel } from './explorerGraph';
const props = defineProps<{ graph: ExplorerGraph; node: ExplorerNode }>();
const paths = computed(() => connectionPaths(props.graph, props.node.id));
const related = computed(() =>
  props.graph.edges
    .filter((edge) => edge.source === props.node.id)
    .map((edge) => ({ edge, node: props.graph.nodes.find((node) => node.id === edge.target)! })),
);
// Product inspectors list the actual included Assets even when the Product itself is the root.
const includedAssets = computed(() =>
  props.graph.edges
    .filter((edge) => edge.target === props.node.id && edge.relationship === 'included_in')
    .map((edge) => ({ edge, node: props.graph.nodes.find((node) => node.id === edge.source)! })),
);
// Keep UI destinations canonical even when a previously loaded graph contains a legacy Product route.
const destination = computed(() =>
  props.node.route
    ? props.node.lane === 'product'
      ? `#products/${props.node.object_id}`
      : `#${props.node.route}`
    : null,
);
const registeredProducts = computed(() =>
  props.graph.edges
    .filter((edge) => edge.target === props.node.id && edge.relationship === 'consumed_by')
    .map((edge) => ({ edge, node: props.graph.nodes.find((node) => node.id === edge.source)! })),
);
const action = computed(
  () =>
    ({
      business: 'Open business concept',
      logical: 'Open logical model',
      physical: 'Open asset',
      product: 'Open product',
      use_case: 'Open use case',
    })[props.node.lane],
);
// The inspector uses only the authorized graph snapshot, so rapid selection needs no detail request.
const fields = computed(() =>
  [
    ['Collection', props.node.lane === 'business' ? props.node.context : null],
    ['Model', props.node.lane === 'logical' ? props.node.context : null],
    ['Parent', props.node.parent],
    ['Source System', props.node.source_system],
    ['Datatype', props.node.data_type],
    ['Qualified name', props.node.qualified_name],
    ['Version', props.node.version],
    ['Business objective', props.node.business_objective],
    ['Status', props.node.status],
    ['Owning domain', props.node.domain],
    ['Accountable owner', props.node.owner],
  ].filter(([, value]) => value),
);
</script>
<template>
  <aside class="explorer-inspector" aria-label="Selected node details" aria-live="polite">
    <div class="explorer-inspector__body">
      <span class="explorer-inspector__kind" :class="`explorer-tone--${node.lane}`">{{
        kindLabel(node)
      }}</span>
      <h3>{{ node.name }}</h3>
      <p>{{ node.definition || 'No definition recorded.' }}</p>
      <dl>
        <div v-for="[label, value] in fields" :key="label!">
          <dt>{{ label }}</dt>
          <dd>{{ value }}</dd>
        </div>
      </dl>
      <section>
        <h4>How it connects</h4>
        <p v-if="node.id === graph.root_id">
          Exploration starts from this {{ kindLabel(node).toLowerCase() }}.
        </p>
        <details
          v-for="(path, index) in paths.filter((path) => path.evidence.length)"
          :key="path.names"
          :open="index === 0"
        >
          <summary>{{ path.names }}</summary>
          <p>{{ path.evidence[path.evidence.length - 1] }}</p>
        </details>
        <template v-if="node.lane === 'product' && includedAssets.length">
          <h4>Included assets</h4>
          <ul>
            <li v-for="item in includedAssets" :key="item.edge.id">
              {{ item.node.name }}<span> — {{ item.edge.evidence }}</span>
            </li>
          </ul>
        </template>
        <template v-if="node.lane === 'use_case'">
          <h4>Registered Data Products</h4>
          <ul v-if="registeredProducts.length">
            <li v-for="item in registeredProducts" :key="item.edge.id">
              {{ item.node.name }}<span v-if="item.node.version"> ({{ item.node.version }})</span
              ><span> — {{ item.edge.evidence }}</span>
            </li>
          </ul>
          <p v-else>No registered data products visible</p>
        </template>
        <h4 v-if="node.lane === 'product'">Linked Use Cases</h4>
        <ul v-if="related.length">
          <li v-for="item in related" :key="item.edge.id">
            {{ item.node.name }}<span> — {{ item.edge.evidence }}</span>
          </li>
        </ul>
        <p v-else-if="node.lane !== 'use_case'">
          {{
            node.lane === 'product'
              ? 'No linked use cases visible'
              : node.lane === 'physical'
                ? 'No linked data products visible'
                : node.lane === 'logical'
                  ? 'No physical implementations visible'
                  : 'No mapped logical concepts visible'
          }}
        </p>
      </section>
    </div>
    <a v-if="destination" class="button button-primary" :href="destination">{{ action }}</a>
  </aside>
</template>
<style scoped>
.explorer-inspector {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  overflow-wrap: anywhere;
}
.explorer-inspector__body {
  min-height: 0;
  overflow: auto;
}
.explorer-inspector h3 {
  margin: var(--space-3) 0;
  font-size: var(--font-size-card-title);
}
.explorer-inspector p,
.explorer-inspector li,
.explorer-inspector summary,
.explorer-inspector dl {
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.explorer-inspector p,
.explorer-inspector li span {
  color: var(--fg-secondary);
}
.explorer-inspector__kind {
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--explorer-background);
  color: var(--explorer-color);
  font-size: var(--font-size-badge);
}
.explorer-inspector dl > div {
  display: grid;
  grid-template-columns: 1fr 1.5fr;
  gap: var(--space-2);
  padding: var(--space-2) 0;
}
.explorer-inspector dt {
  color: var(--fg-secondary);
}
.explorer-inspector dd {
  margin: 0;
}
.explorer-inspector section {
  margin: var(--space-4) 0;
  padding-top: var(--space-4);
  border-top: var(--border-width) solid var(--border-default);
}
.explorer-inspector h4 {
  margin: 0 0 var(--space-3);
}
.explorer-inspector details {
  margin-bottom: var(--space-3);
}
.explorer-inspector summary {
  cursor: pointer;
}
.explorer-inspector ul {
  padding-left: var(--space-4);
}
/* Inspector navigation uses the standard white action surface and readable action text. */
.explorer-inspector .button-primary {
  display: inline-flex;
  flex-shrink: 0;
  align-self: flex-start;
  margin-top: var(--space-4);
  border-color: var(--standard-action-border);
  background: var(--standard-action-background);
  color: var(--standard-action-text);
}
.explorer-inspector .button-primary:hover {
  border-color: var(--focus-ring);
  background: var(--standard-action-hover-background);
  color: var(--standard-action-text);
}
.explorer-inspector .button-primary:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
</style>

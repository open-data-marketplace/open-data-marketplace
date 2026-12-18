<script setup lang="ts">
import { ArrowDown, ChevronRight } from '@lucide/vue';
import type { AssetHierarchyNode } from '../../services/generated/asset_hierarchy_node';
import AssetTypeIcon from './AssetTypeIcon.vue';
import EntityIcon from '../shared/EntityIcon.vue';

// Asset readers own loading; the same compact path can also describe a Source System itself.
withDefaults(defineProps<{ nodes: AssetHierarchyNode[]; loading?: boolean; error?: string }>(), {
  loading: false,
  error: '',
});
function nodeHref(node: AssetHierarchyNode): string {
  // Source Systems are separate resources; all physical Assets share the existing Asset route.
  return node.type === 'source_system'
    ? `#admin/technical-metadata/source-systems/${node.id}`
    : `#assets/${node.id}`;
}
</script>

<template>
  <article
    v-if="loading || error || nodes.length"
    class="asset-hierarchy"
    aria-label="Data hierarchy"
  >
    <h2>Data hierarchy</h2>
    <div v-if="loading" class="asset-hierarchy__loading" role="status">
      <span class="sr-only">Loading data hierarchy</span>
      <span v-for="level in 3" :key="level" class="asset-hierarchy__skeleton" />
    </div>
    <p v-else-if="error" class="asset-hierarchy__error" role="alert">{{ error }}</p>
    <ol v-else class="asset-hierarchy__list">
      <li v-for="(node, index) in nodes" :key="`${node.type}:${node.id}`">
        <component
          :is="node.is_current ? 'div' : 'a'"
          :href="node.is_current ? undefined : nodeHref(node)"
          :aria-current="node.is_current ? 'page' : undefined"
          class="asset-hierarchy__node"
          :class="{
            'asset-hierarchy__node--current': node.is_current,
            'asset-hierarchy__node--source': node.type === 'source_system',
          }"
        >
          <!-- Source Systems keep their own theme identity; physical Assets retain the blue Asset theme. -->
          <EntityIcon
            v-if="node.type === 'source_system'"
            entity-type="source_system"
            size="sm"
            variant="soft"
            class="asset-hierarchy__icon"
          />
          <AssetTypeIcon v-else :code="node.type" class="asset-hierarchy__icon" />
          <span class="asset-hierarchy__identity">
            <span class="asset-hierarchy__type">{{ node.label }}</span>
            <span class="asset-hierarchy__name-row">
              <span class="asset-hierarchy__name" :title="node.name">{{ node.name }}</span>
            </span>
            <span v-if="node.is_current" class="asset-hierarchy__badge">Current</span>
          </span>
          <ChevronRight
            v-if="!node.is_current"
            class="asset-hierarchy__chevron"
            aria-hidden="true"
          />
        </component>
        <span v-if="index < nodes.length - 1" class="asset-hierarchy__connector" aria-hidden="true">
          <ArrowDown />
        </span>
      </li>
    </ol>
  </article>
</template>

<style scoped>
/* Match the adjacent quality card while allowing each real path to set its own height. */
.asset-hierarchy {
  min-width: 0;
  padding: var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.asset-hierarchy h2 {
  margin: 0 0 var(--space-2);
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
  font-weight: 600;
}
.asset-hierarchy__list {
  margin: 0;
  padding: 0;
  list-style: none;
}
.asset-hierarchy__node {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-3);
  padding-inline: var(--space-1);
  border-radius: var(--radius-md);
  color: var(--fg-heading);
  text-decoration: none;
}
.asset-hierarchy__node[href]:hover {
  background: var(--bg-subtle);
}
.asset-hierarchy__node[href]:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.asset-hierarchy__node--current {
  background: var(--entity-data-asset-background);
  color: var(--entity-data-asset-color);
}
.asset-hierarchy__node--source.asset-hierarchy__node--current {
  background: var(--entity-data-domain-background);
  /* Keep the source tint and icon while giving the name and Current badge readable contrast. */
  color: var(--fg-heading);
}
.asset-hierarchy__identity {
  /* Reserve a separate badge column so Current stays centred beside both identity lines. */
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  column-gap: var(--space-2);
  min-width: 0;
  flex: 1;
}
.asset-hierarchy__type {
  grid-column: 1;
  display: block;
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  line-height: var(--line-height-heading);
  text-transform: uppercase;
}
.asset-hierarchy__name-row {
  grid-column: 1;
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.asset-hierarchy__name {
  display: -webkit-box;
  min-width: 0;
  overflow: hidden;
  font-size: var(--font-size-caption);
  font-weight: 600;
  line-height: var(--line-height-heading);
  overflow-wrap: anywhere;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}
.asset-hierarchy__badge {
  grid-column: 2;
  grid-row: 1 / span 2;
  align-self: center;
  margin-inline-end: var(--space-1);
  padding-inline: var(--space-1);
  border: 1px solid currentColor;
  border-radius: var(--radius-sm);
  font-size: var(--font-size-badge);
  line-height: var(--line-height-heading);
}
.asset-hierarchy__chevron,
.asset-hierarchy__connector svg {
  width: var(--space-4);
  height: var(--space-4);
  flex: none;
}
.asset-hierarchy__connector {
  /* Keep the arrow on the icon centreline, including the node's leading inset. */
  display: flex;
  width: calc(var(--entity-icon-sm) + var(--space-2) + var(--space-2));
  height: var(--space-3);
  margin-inline-start: var(--space-1);
  align-items: center;
  justify-content: center;
  color: var(--fg-muted);
}
.asset-hierarchy__loading {
  display: grid;
  gap: var(--space-2);
}
.asset-hierarchy__skeleton {
  height: var(--space-8);
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
}
.asset-hierarchy__error {
  margin: 0;
  color: var(--status-danger);
  font-size: var(--font-size-caption);
}
</style>

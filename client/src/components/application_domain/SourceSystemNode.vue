<script setup lang="ts">
import { Handle, Position, type NodeProps } from '@vue-flow/core';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import ExplorerNodeMenu from './ExplorerNodeMenu.vue';
import type { SourceSystemNodeData } from './applicationDomainNode';

defineProps<NodeProps<SourceSystemNodeData>>();
</script>
<template>
  <article
    class="source-system-node"
    :class="{
      'source-system-node--selected': data.selected,
      'source-system-node--match': data.matchesSearch,
    }"
  >
    <Handle type="target" :position="Position.Top" :connectable="false" />
    <button
      class="source-system-node__main nodrag nopan"
      type="button"
      :aria-label="`${data.source.name}. Source system.`"
      :aria-pressed="data.selected"
      @click="data.onSelect"
    >
      <EntityIconBadge entity-type="source_system" size="medium" />
      <span class="source-system-node__copy"
        ><strong :title="data.source.name">{{ data.source.name }}</strong
        ><span>Source system</span></span
      >
    </button>
    <ExplorerNodeMenu :label="`Actions for source system ${data.source.name}`">
      <button type="button" role="menuitem" @click="data.onAction('details')">
        View source system
      </button>
      <button v-if="data.canEdit" type="button" role="menuitem" @click="data.onAction('edit')">
        Edit source system
      </button>
      <button v-if="data.canEdit" type="button" role="menuitem" @click="data.onAction('reassign')">
        Change application domain
      </button>
      <button
        v-if="data.canRemove"
        type="button"
        role="menuitem"
        data-danger
        @click="data.onAction('detach')"
      >
        Remove from application domain
      </button>
    </ExplorerNodeMenu>
  </article>
</template>
<style scoped>
.source-system-node {
  position: relative;
  width: 300px;
  height: 108px;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);
}
.source-system-node--selected {
  border-color: var(--status-success);
  background: var(--status-success-bg);
}
.source-system-node--match:not(.source-system-node--selected) {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: 2px;
}
.source-system-node__main {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  width: 100%;
  height: 100%;
  padding: var(--space-3) var(--space-8) var(--space-3) var(--space-3);
  border: 0;
  border-radius: inherit;
  background: transparent;
  color: var(--fg-primary);
  text-align: left;
  cursor: pointer;
}
.source-system-node__main:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: 2px;
}
.source-system-node__copy {
  display: grid;
  min-width: 0;
  gap: var(--space-1);
}
.source-system-node__copy strong {
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  color: var(--fg-heading);
  font-size: var(--font-size-control);
  font-weight: var(--font-weight-semibold);
  overflow-wrap: anywhere;
}
.source-system-node__copy > span {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
</style>

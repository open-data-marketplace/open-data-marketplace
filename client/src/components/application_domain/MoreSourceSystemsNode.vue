<script setup lang="ts">
import { Handle, Position, type NodeProps } from '@vue-flow/core';
defineProps<NodeProps<{ remaining: number; onExpand: () => void; onViewAll: () => void }>>();
</script>
<template>
  <article class="more-source-systems-node">
    <Handle type="target" :position="Position.Top" :connectable="false" />
    <button class="nodrag nopan" type="button" @click="data.onExpand">
      Show {{ Math.min(data.remaining, 8) }} more source systems
    </button>
    <span>{{ data.remaining }} source systems not yet shown</span>
    <button class="nodrag nopan" type="button" @click="data.onViewAll">
      View all source systems
    </button>
  </article>
</template>
<style scoped>
.more-source-systems-node {
  display: grid;
  align-content: center;
  justify-items: center;
  gap: var(--space-1);
  width: 300px;
  height: 108px;
  padding: var(--space-3);
  border: var(--border-width) dashed var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.more-source-systems-node button {
  padding: var(--space-1);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--link-color);
  font: inherit;
  cursor: pointer;
}
.more-source-systems-node button:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
}
</style>

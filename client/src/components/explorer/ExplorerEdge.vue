<script setup lang="ts">
import { BaseEdge, EdgeLabelRenderer, type EdgeProps } from '@vue-flow/core';
import type { ExplorerEdgeData } from './explorerGraph';
// Orthogonal routes and labels share the same measured lane coordinates.
defineProps<EdgeProps<ExplorerEdgeData>>();
</script>
<template>
  <g :class="{ 'explorer-dimmed': data?.dimmed, 'explorer-edge--imported': data?.imported }"
    ><BaseEdge
      :id="id"
      :path="data?.path ?? ''"
      :marker-end="markerEnd"
      :style="
        data?.imported ? { stroke: 'var(--status-success)', strokeDasharray: '6 4' } : undefined
      "
  /></g>
  <EdgeLabelRenderer v-if="data?.label"
    ><span
      class="explorer-edge-label"
      :class="{ 'explorer-dimmed': data.dimmed }"
      :style="{ transform: `translate(-50%, -50%) translate(${data.x}px, ${data.y}px)` }"
      >{{ data.label }}</span
    ></EdgeLabelRenderer
  >
</template>
<style scoped>
.explorer-edge-label {
  position: absolute;
  padding: var(--space-1) var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  white-space: nowrap;
  pointer-events: none;
}
</style>

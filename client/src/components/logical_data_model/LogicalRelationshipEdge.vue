<script setup lang="ts">
import { computed } from 'vue';
import { BaseEdge, EdgeLabelRenderer, type EdgeProps } from '@vue-flow/core';
import type { DiagramEdgeData } from './logicalDiagramGraph';
import { cardinalityLabel } from './logicalDiagramGraph';
import { relationshipLabelPoint, roundedOrthogonalPath } from './logicalDiagramLayout';

defineOptions({ inheritAttrs: false });
const props = defineProps<EdgeProps<DiagramEdgeData>>();
const path = computed(() => roundedOrthogonalPath(props.data.points));
const center = computed(
  () => props.data.labelPosition ?? relationshipLabelPoint(props.data.points),
);
const source = computed(() => props.data.points[0]);
const target = computed(() => props.data.points[props.data.points.length - 1]);
const sourceLabel = computed(() => cardinalityLabel(props.data.relationship.source_cardinality));
const targetLabel = computed(() => cardinalityLabel(props.data.relationship.target_cardinality));
const accessibleName = computed(
  () =>
    `${props.data.relationship.label || 'Entity relationship'}${props.data.relationship.source_attribute ? `: ${props.data.relationship.source_attribute.name} to ${props.data.relationship.target_attribute?.name}` : ' (Entity-level connection)'}`,
);
</script>

<template>
  <g class="logical-relationship-edge" :class="{ 'is-highlighted': data.highlighted }">
    <BaseEdge :id="id" :path="path" :interaction-width="18" />
  </g>
  <EdgeLabelRenderer>
    <button
      v-if="data.points.length"
      type="button"
      class="logical-relationship-label nodrag nopan"
      :class="{
        'is-highlighted': data.highlighted,
        'is-unlabeled': !data.showLabel || !data.relationship.label,
      }"
      :style="{ transform: `translate(-50%, -50%) translate(${center.x}px, ${center.y}px)` }"
      :aria-label="`Select ${accessibleName}`"
      :aria-pressed="data.highlighted"
      :title="accessibleName"
      @click.stop="data.select?.(data.relationship.logical_relationship_id)"
      @keydown.esc="data.select?.(null)"
    >
      {{ data.showLabel ? data.relationship.label : '' }}
      <span v-if="!data.showLabel || !data.relationship.label" class="sr-only">{{
        accessibleName
      }}</span>
    </button>
    <span
      v-if="source && sourceLabel"
      class="logical-cardinality nodrag nopan"
      :style="{ transform: `translate(-50%, -50%) translate(${source.x + 22}px, ${source.y}px)` }"
      >{{ sourceLabel }}</span
    >
    <span
      v-if="target && targetLabel"
      class="logical-cardinality nodrag nopan"
      :style="{ transform: `translate(-50%, -50%) translate(${target.x - 22}px, ${target.y}px)` }"
      >{{ targetLabel }}</span
    >
  </EdgeLabelRenderer>
</template>

<style scoped>
.logical-relationship-edge :deep(.vue-flow__edge-path) {
  stroke: var(--entity-logical-data-model-color);
  stroke-width: 1.5;
}
.logical-relationship-edge.is-highlighted :deep(.vue-flow__edge-path) {
  stroke: var(--entity-logical-data-model-color);
  stroke-width: 3;
}
.logical-relationship-label,
.logical-cardinality {
  position: absolute;
  border: 1px solid var(--entity-logical-data-model-color);
  border-radius: var(--radius-pill);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-size: var(--font-size-badge);
  line-height: 1.2;
  white-space: nowrap;
}
.logical-relationship-label {
  min-height: 0;
  max-width: 14rem;
  overflow: hidden;
  text-overflow: ellipsis;
  padding: var(--space-1) var(--space-2);
  pointer-events: all;
}
.logical-relationship-label.is-highlighted {
  border-color: var(--entity-logical-data-model-color);
  background: var(--entity-logical-data-model-background);
}
.logical-relationship-label.is-unlabeled {
  width: var(--space-3);
  height: var(--space-3);
  padding: 0;
  border: 0;
  background: transparent;
}
.logical-cardinality {
  padding-inline: var(--space-1);
  color: var(--entity-logical-data-model-color);
  pointer-events: none;
}
</style>

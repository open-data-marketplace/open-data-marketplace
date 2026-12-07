<script setup lang="ts">
import { entitySvgMask } from '../shared/entitySvg';
import { entityVisualTokens } from '../shared/entityVisuals';
import { computed, ref, shallowRef, watch, nextTick } from 'vue';
import { VueFlow, MarkerType, Position, type Connection, type VueFlowStore } from '@vue-flow/core';
import type { LineageDocument } from '../../services/generated/lineage_document';
import type { LineageResolution } from '../../services/generated/lineage_resolution';

const props = defineProps<{
  document: LineageDocument;
  resolutions?: LineageResolution[];
  editable?: boolean;
  compact?: boolean;
  contextUri?: string;
}>();
const emit = defineEmits<{ connect: [connection: Connection]; select: [uri: string] }>();
const flow = shallowRef<VueFlowStore | null>(null);
const inspected = ref('');
function fitCanvas() {
  // Fit every added asset while keeping metadata labels readable.
  void flow.value?.fitView({ padding: 0.2, maxZoom: 1 });
}
watch(
  () => props.document.assets.length,
  async () => {
    // New graph nodes change the bounds after their DOM dimensions are measured.
    await nextTick();
    fitCanvas();
  },
);
watch(
  () => [flow.value?.dimensions.value.width, flow.value?.dimensions.value.height],
  () => {
    // Refit when a tablet or mobile layout changes the available graph width.
    fitCanvas();
  },
);
function inspectRelation(id: string) {
  // Keep edge labels short while making the complete transformation available on selection.
  const relation = props.document.relations[Number(id)];
  inspected.value = relation?.transformation?.description || 'Data flow';
}
// Stack the preview on narrow screens so asset labels remain readable.
const stacked = computed(
  () => !!props.compact && (flow.value?.dimensions.value.width ?? 640) < 450,
);
// Keep unresolved nodes visible and labeled; a preview never implies successful matching.
const nodes = computed(() =>
  props.document.assets.map((asset, index) => {
    const match = props.resolutions?.find((row) => row.uri === asset.uri);
    return {
      id: asset.uri,
      style: {
        '--lineage-entity-mask': entitySvgMask('data_asset'),
        '--lineage-entity-color': entityVisualTokens('data_asset').color,
      },
      position: {
        x: stacked.value
          ? 0
          : (props.compact ? index : index % (props.editable ? 3 : 2)) *
            (props.compact ? 220 : 300),
        y: stacked.value
          ? index * 110
          : props.compact
            ? 0
            : Math.floor(index / (props.editable ? 3 : 2)) * 160,
      },
      sourcePosition: stacked.value ? Position.Bottom : Position.Right,
      targetPosition: stacked.value ? Position.Top : Position.Left,
      label: `${match?.name || asset.uri.split('/').slice(-1)[0]}\n${asset.type}${match ? ` · ${match.status}` : ''}${props.contextUri === asset.uri ? ' · Starting asset' : ''}`,
      class: match && match.status !== 'Matched' ? 'custom-lineage-node-unresolved' : '',
    };
  }),
);
const edges = computed(() =>
  props.document.relations.map((relation, index) => ({
    id: String(index),
    source: relation.from,
    target: relation.to,
    label: relation.transformation?.type.toUpperCase() || 'Data flow',
    markerEnd: MarkerType.ArrowClosed,
  })),
);
</script>

<template>
  <section
    class="custom-lineage-preview"
    :class="{ 'is-compact': compact }"
    aria-label="Lineage preview"
  >
    <button type="button" @click="fitCanvas">Fit to canvas</button>
    <VueFlow
      :nodes="nodes"
      :edges="edges"
      :nodes-connectable="!!editable"
      :nodes-draggable="!!editable"
      :min-zoom="0.2"
      :max-zoom="2"
      @pane-ready="flow = $event"
      @nodes-initialized="fitCanvas"
      @connect="emit('connect', $event)"
      @node-click="
        inspected = $event.node.id;
        emit('select', $event.node.id);
      "
      @edge-click="inspectRelation($event.edge.id)"
    />
    <p v-if="inspected" class="custom-lineage-inspection" role="status">
      {{ inspected }} <button type="button" @click="inspected = ''">Clear selection</button>
    </p>
  </section>
</template>

<style>
@import '@vue-flow/core/dist/style.css';
@import '@vue-flow/core/dist/theme-default.css';
</style>
<style scoped>
.custom-lineage-inspection {
  position: absolute;
  bottom: 0;
  z-index: 5;
  max-width: 100%;
  margin: 0;
  padding: var(--space-2);
  background: var(--bg-surface);
  color: var(--fg-primary);
  overflow-wrap: anywhere;
}
.custom-lineage-preview {
  height: 380px;
  min-width: 0;
  position: relative;
  background: var(--bg-canvas);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
}
.custom-lineage-preview.is-compact {
  height: 140px;
  background: var(--bg-subtle);
}
.custom-lineage-preview.is-compact :deep(.vue-flow__node) {
  width: 180px;
  padding: var(--space-3);
}
.custom-lineage-preview > button {
  position: absolute;
  z-index: 5;
  top: var(--space-2);
  right: var(--space-2);
  padding: var(--space-2);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--link-color);
}
.custom-lineage-preview :deep(.vue-flow__node) {
  width: 240px;
  padding: var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  white-space: pre-line;
  overflow-wrap: anywhere;
}
.custom-lineage-preview :deep(.vue-flow__node.selected) {
  border-color: var(--link-color);
  box-shadow: 0 0 0 2px var(--focus-ring);
}
.custom-lineage-preview :deep(.custom-lineage-node-unresolved) {
  border-color: var(--status-warning);
}
.custom-lineage-preview :deep(.vue-flow__edge-text) {
  fill: var(--fg-primary);
}
.custom-lineage-preview :deep(.vue-flow__edge-textbg) {
  fill: var(--bg-surface);
}
.custom-lineage-preview :deep(.vue-flow__edge-path) {
  stroke: var(--fg-muted);
}
@media (max-width: 600px) {
  .custom-lineage-preview.is-compact {
    height: 360px;
  }
}
/* Reuse the registry's geometry while retaining VueFlow's native drag/connect handles. */
.custom-lineage-preview :deep(.vue-flow__node)::before {
  content: '';
  display: block;
  width: var(--entity-icon-sm);
  height: var(--entity-icon-sm);
  margin: 0 auto var(--space-1);
  background: var(--lineage-entity-color);
  mask-image: var(--lineage-entity-mask);
  mask-size: contain;
  mask-repeat: no-repeat;
}
</style>

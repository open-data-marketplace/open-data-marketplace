<script setup lang="ts">
import { computed, markRaw, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue';
import { VueFlow, type VueFlowStore } from '@vue-flow/core';
import ELK from 'elkjs/lib/elk-api.js';
import elkWorkerUrl from 'elkjs/lib/elk-worker.min.js?url';
import { Maximize, Minus, Plus } from '@lucide/vue';
import LogicalEntityNode from './LogicalEntityNode.vue';
import LogicalRelationshipEdge from './LogicalRelationshipEdge.vue';
import {
  highlightRelationship,
  type DiagramGeometry,
  type DiagramGraph,
} from './logicalDiagramGraph';
import { layoutLogicalDiagram, routeDraggedDiagram } from './logicalDiagramLayout';

const props = defineProps<{ graph: DiagramGraph }>();
const emit = defineEmits<{ ready: [ready: boolean] }>();
const nodes = shallowRef(props.graph.nodes);
const edges = shallowRef(props.graph.edges);
const flow = shallowRef<VueFlowStore | null>(null);
const arranging = ref(true);
const error = ref('');
const caption = ref<HTMLElement | null>(null);
const measurements = new Map<string, DiagramGeometry>();
const elk = new ELK({ workerUrl: elkWorkerUrl });
const nodeTypes = { logicalEntity: markRaw(LogicalEntityNode) };
const edgeTypes = { logicalRelationship: markRaw(LogicalRelationshipEdge) };
const selectedRelationship = ref<number | null>(null);
const minZoom = 0.1;
const maxZoom = 2;
let layoutRequest = 0;
let dragTimer: ReturnType<typeof setTimeout> | undefined;
let disposed = false;
let hasLayout = false;
const zoom = computed(() => flow.value?.viewport.value.zoom ?? 1);
const zoomPercent = computed(() => Math.round(zoom.value * 100));
const bounds = computed(() => {
  const routePoints = edges.value.flatMap((edge) => [
    ...edge.data.points,
    ...(edge.data.labelPosition
      ? [
          { x: edge.data.labelPosition.x - 112, y: edge.data.labelPosition.y - 12 },
          { x: edge.data.labelPosition.x + 112, y: edge.data.labelPosition.y + 12 },
        ]
      : []),
  ]);
  const left =
    Math.min(
      0,
      ...nodes.value.map((node) => node.position.x),
      ...routePoints.map((point) => point.x),
    ) - 32;
  const top =
    Math.min(
      0,
      ...nodes.value.map((node) => node.position.y),
      ...routePoints.map((point) => point.y),
    ) - 32;
  const right =
    Math.max(
      1,
      ...nodes.value.map((node) => node.position.x + (measurements.get(node.id)?.width ?? 0)),
      ...routePoints.map((point) => point.x),
    ) + 32;
  const bottom =
    Math.max(
      1,
      ...nodes.value.map((node) => node.position.y + (measurements.get(node.id)?.height ?? 0)),
      ...routePoints.map((point) => point.y),
    ) + 32;
  return { left, top, width: right - left, height: bottom - top };
});
const minimapViewport = computed(() => {
  const viewport = flow.value?.viewport.value;
  const dimensions = flow.value?.dimensions.value;
  if (!viewport || !dimensions) return null;
  return {
    x: -viewport.x / viewport.zoom,
    y: -viewport.y / viewport.zoom,
    width: dimensions.width / viewport.zoom,
    height: dimensions.height / viewport.zoom,
  };
});

function selectRelationship(id: number | null) {
  selectedRelationship.value = id;
  const highlighted = highlightRelationship({ nodes: nodes.value, edges: edges.value }, id);
  nodes.value = highlighted.nodes;
  edges.value = highlighted.edges;
}
function fit() {
  // Fit all remains available as an overview, even when labels need zooming to read.
  frameDiagram('overview');
}
function readableView() {
  // Restore full-size Attributes after inspecting the whole diagram.
  frameDiagram('readable');
}
function frameDiagram(view: 'readable' | 'overview') {
  const store = flow.value;
  if (!hasLayout || !store) return;
  const { width, height } = store.dimensions.value;
  const { left, top, width: graphWidth, height: graphHeight } = bounds.value;
  // Wrapped guidance on narrow screens must stay above the first Entity header.
  const topInset = caption.value ? caption.value.offsetTop * 2 + caption.value.offsetHeight : 64;
  const fittedZoom = Math.max(
    minZoom,
    Math.min(1, (width - 64) / graphWidth, (height - topInset - 48) / graphHeight),
  );
  const zoom = view === 'readable' ? 1 : fittedZoom;
  // Catalogue order can start in the middle of the network; keep preceding Entities in view.
  const startAtOrigin = view === 'readable' && fittedZoom < 1;
  // Use measured graph bounds rather than Vue Flow's still-updating initialization dimensions.
  void store.setViewport({
    x: startAtOrigin ? 32 - left * zoom : width / 2 - (left + graphWidth / 2) * zoom,
    y: topInset - top * zoom,
    zoom,
  });
}
function reportGeometry(id: string, geometry: DiagramGeometry) {
  const previous = measurements.get(id);
  if (JSON.stringify(previous) === JSON.stringify(geometry)) return;
  measurements.set(id, geometry);
  flow.value?.updateNodeInternals([id]);
  if (measurements.size === nodes.value.length) void arrange();
}
async function arrange() {
  if (!flow.value || measurements.size !== nodes.value.length || disposed) return;
  const request = ++layoutRequest;
  arranging.value = true;
  error.value = '';
  emit('ready', false);
  try {
    // The first layout uses actual rendered rows after application fonts have loaded.
    await document.fonts?.ready;
    await nextTick();
    const result = await layoutLogicalDiagram(
      elk,
      { nodes: nodes.value, edges: edges.value },
      measurements,
    );
    if (disposed || request !== layoutRequest) return;
    nodes.value = result.nodes;
    edges.value = result.edges;
    hasLayout = true;
    arranging.value = false;
    await nextTick();
    flow.value?.updateNodeInternals();
    if (request === layoutRequest) {
      readableView();
      emit('ready', true);
    }
  } catch (caught) {
    if (disposed || request !== layoutRequest) return;
    error.value = caught instanceof Error ? caught.message : 'The diagram could not be arranged.';
    arranging.value = false;
  }
}
function syncDraggedNodes() {
  const positions = new Map(flow.value?.getNodes.value.map((node) => [node.id, node.position]));
  nodes.value = nodes.value.map((node) => ({
    ...node,
    position: positions.get(node.id) ?? node.position,
  }));
}
function routeDrag() {
  dragTimer = undefined;
  syncDraggedNodes();
  try {
    const result = routeDraggedDiagram({ nodes: nodes.value, edges: edges.value }, measurements);
    edges.value = result.edges;
    error.value = '';
  } catch (caught) {
    error.value =
      caught instanceof Error ? caught.message : 'The dragged relationships could not be routed.';
  }
}
function dragging() {
  // Update routes during dragging, not only after a card is released.
  if (dragTimer === undefined) dragTimer = setTimeout(routeDrag, 40);
}
function dragStopped() {
  clearTimeout(dragTimer);
  routeDrag();
}
function panMinimap(event: MouseEvent) {
  const store = flow.value;
  if (!store) return;
  const rectangle = (event.currentTarget as SVGSVGElement).getBoundingClientRect();
  const scale = Math.min(
    rectangle.width / bounds.value.width,
    rectangle.height / bounds.value.height,
  );
  const x =
    bounds.value.left +
    (event.clientX - rectangle.left - (rectangle.width - bounds.value.width * scale) / 2) / scale;
  const y =
    bounds.value.top +
    (event.clientY - rectangle.top - (rectangle.height - bounds.value.height * scale) / 2) / scale;
  void store.setViewport({
    x: store.dimensions.value.width / 2 - x * zoom.value,
    y: store.dimensions.value.height / 2 - y * zoom.value,
    zoom: zoom.value,
  });
}
function minimapKey(event: KeyboardEvent) {
  const direction = {
    ArrowLeft: [64, 0],
    ArrowRight: [-64, 0],
    ArrowUp: [0, 64],
    ArrowDown: [0, -64],
  }[event.key];
  if (!direction || !flow.value) return;
  event.preventDefault();
  const viewport = flow.value.viewport.value;
  void flow.value.setViewport({
    ...viewport,
    x: viewport.x + direction[0],
    y: viewport.y + direction[1],
  });
}
watch(
  () => props.graph,
  (graph) => {
    layoutRequest++;
    hasLayout = false;
    measurements.clear();
    selectedRelationship.value = null;
    nodes.value = graph.nodes.map((node) => ({
      ...node,
      data: { ...node.data, measure: reportGeometry },
    }));
    edges.value = graph.edges.map((edge) => ({
      ...edge,
      data: { ...edge.data, select: selectRelationship },
    }));
  },
  { immediate: true },
);
onBeforeUnmount(() => {
  disposed = true;
  layoutRequest++;
  clearTimeout(dragTimer);
  elk.terminateWorker();
});
defineExpose({ fit, readableView });
</script>

<template>
  <section
    class="logical-diagram-canvas"
    aria-label="Entity relationship diagram canvas"
    :aria-busy="arranging"
  >
    <VueFlow
      :nodes="nodes"
      :edges="edges"
      :node-types="nodeTypes"
      :edge-types="edgeTypes"
      :nodes-connectable="false"
      :edges-updatable="false"
      :delete-key-code="null"
      :min-zoom="minZoom"
      :max-zoom="maxZoom"
      :class="{ 'is-arranging': arranging && !hasLayout }"
      @pane-ready="
        flow = $event;
        void arrange();
      "
      @edge-click="
        selectRelationship($event.edge.data?.relationship.logical_relationship_id ?? null)
      "
      @node-click="selectRelationship(null)"
      @pane-click="selectRelationship(null)"
      @node-drag="dragging"
      @node-drag-stop="dragStopped"
      @keydown.esc="selectRelationship(null)"
    />
    <div ref="caption" class="logical-diagram-canvas__caption">
      <strong>Entity relationship diagram</strong>
      <span>Connections attach to mapped attributes; unmapped links connect entities.</span>
    </div>
    <p v-if="arranging" class="logical-diagram-canvas__state" role="status">Arranging diagram…</p>
    <div
      v-if="error"
      class="logical-diagram-canvas__state logical-diagram-canvas__error"
      role="alert"
    >
      <p>{{ error }}</p>
      <button type="button" @click="arrange">Retry diagram layout</button>
    </div>
    <div class="logical-diagram-canvas__zoom nodrag nopan" aria-label="Diagram zoom controls">
      <button
        type="button"
        aria-label="Zoom out"
        :disabled="!hasLayout || zoom <= minZoom + 0.001"
        @click="flow?.zoomOut()"
      >
        <Minus :size="16" aria-hidden="true" />
      </button>
      <output aria-label="Current zoom">{{ zoomPercent }}%</output>
      <button
        type="button"
        aria-label="Zoom in"
        :disabled="!hasLayout || zoom >= maxZoom - 0.001"
        @click="flow?.zoomIn()"
      >
        <Plus :size="16" aria-hidden="true" />
      </button>
      <button type="button" aria-label="Fit diagram to view" :disabled="!hasLayout" @click="fit">
        <Maximize :size="16" aria-hidden="true" />
      </button>
    </div>
    <svg
      v-if="hasLayout"
      class="logical-diagram-canvas__minimap nodrag nopan"
      :viewBox="`${bounds.left} ${bounds.top} ${bounds.width} ${bounds.height}`"
      role="button"
      tabindex="0"
      aria-label="Diagram minimap. Click to pan; use arrow keys to move the view."
      @click="panMinimap"
      @keydown="minimapKey"
    >
      <path
        v-for="edge in edges"
        :key="edge.id"
        :d="
          edge.data.points
            .map((point, index) => `${index ? 'L' : 'M'}${point.x} ${point.y}`)
            .join(' ')
        "
        class="logical-diagram-canvas__mini-edge"
      />
      <rect
        v-for="node in nodes"
        :key="node.id"
        :x="node.position.x"
        :y="node.position.y"
        :width="measurements.get(node.id)?.width"
        :height="measurements.get(node.id)?.height"
        class="logical-diagram-canvas__mini-node"
      />
      <rect
        v-if="minimapViewport"
        v-bind="minimapViewport"
        class="logical-diagram-canvas__mini-viewport"
      />
    </svg>
  </section>
</template>

<style>
@import '@vue-flow/core/dist/style.css';
@import '@vue-flow/core/dist/theme-default.css';
</style>
<style scoped>
.logical-diagram-canvas {
  position: relative;
  height: clamp(
    var(--relationship-workspace-min-height),
    calc(100dvh - 19rem),
    var(--relationship-workspace-max-height)
  );
  min-width: 0;
  background-color: var(--bg-surface);
  background-image: radial-gradient(var(--border-default) 1px, transparent 1px);
  background-size: var(--space-3) var(--space-3);
}
.logical-diagram-canvas :deep(.vue-flow.is-arranging .vue-flow__transformationpane) {
  opacity: 0;
}
.logical-diagram-canvas :deep(.vue-flow__node-logicalEntity) {
  border-radius: var(--radius-md);
}
.logical-diagram-canvas :deep(.vue-flow__node-logicalEntity:focus-visible) {
  outline: 2px solid var(--entity-logical-data-model-color);
  outline-offset: var(--space-1);
}
.logical-diagram-canvas__caption {
  position: absolute;
  top: var(--space-4);
  left: var(--space-4);
  display: grid;
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  pointer-events: none;
}
.logical-diagram-canvas__caption span {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.logical-diagram-canvas__state {
  position: absolute;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  padding: var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
}
.logical-diagram-canvas__error {
  color: var(--status-danger);
  max-width: 80%;
}
.logical-diagram-canvas__zoom {
  position: absolute;
  bottom: var(--space-3);
  left: var(--space-4);
  display: flex;
  align-items: center;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);
}
.logical-diagram-canvas__zoom button {
  display: grid;
  place-items: center;
  min-height: var(--space-6);
  width: var(--space-6);
  padding: 0;
  border: 0;
  border-radius: 0;
  background: transparent;
  color: var(--fg-primary);
}
.logical-diagram-canvas__zoom output {
  padding-inline: var(--space-2);
  font-size: var(--font-size-badge);
  min-width: var(--space-7);
  text-align: center;
}
.logical-diagram-canvas__minimap {
  position: absolute;
  bottom: var(--space-3);
  right: var(--space-3);
  width: calc(var(--space-10) + var(--space-9));
  height: var(--space-10);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  cursor: pointer;
}
.logical-diagram-canvas__mini-node {
  fill: var(--entity-logical-data-model-background);
  stroke: var(--entity-logical-data-model-color);
  stroke-width: 3;
}
.logical-diagram-canvas__mini-edge {
  fill: none;
  stroke: var(--entity-logical-data-model-color);
  stroke-width: 3;
}
.logical-diagram-canvas__mini-viewport {
  fill: transparent;
  stroke: var(--fg-secondary);
  stroke-width: 3;
}
@media (width <= 600px) {
  .logical-diagram-canvas__minimap {
    width: var(--space-10);
    height: var(--space-8);
  }
  .logical-diagram-canvas__caption {
    right: var(--space-4);
  }
}
</style>

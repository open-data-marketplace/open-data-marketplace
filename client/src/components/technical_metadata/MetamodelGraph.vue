<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, useId, watch, useTemplateRef } from 'vue';
import { Database, Minus, Plus } from '@lucide/vue';
import type { AssetType } from '../../services/assetTypes';
import type { AssetRelationshipType } from '../../services/assetRelationshipTypes';

const props = defineProps<{
  selected: AssetType;
  connections: {
    key: string;
    source: AssetType;
    target: AssetType;
    relationship: AssetRelationshipType;
  }[];
}>();
const emit = defineEmits<{ select: [id: number] }>();
const arrowId = useId();
const zoom = ref(1);
const canvas = useTemplateRef<HTMLDivElement>('canvas');
const canvasWidth = ref(840);
let observer: ResizeObserver | undefined;

// Fit a two-column neighborhood on a phone while keeping node labels readable.
onMounted(() => {
  if (!canvas.value || typeof ResizeObserver === 'undefined') return;
  observer = new ResizeObserver(([entry]) => {
    if (entry?.contentRect.width) canvasWidth.value = entry.contentRect.width;
  });
  observer.observe(canvas.value);
});
onUnmounted(() => observer?.disconnect());

const compact = computed(() => canvasWidth.value < 560);
const nodeWidth = computed(() => (compact.value ? 100 : 164));
const nodeHeight = 56;
const rowSpacing = computed(() => (compact.value ? 84 : 112));
const incoming = computed(() =>
  props.connections.filter(({ source }) => source.id !== props.selected.id),
);
const outgoing = computed(() =>
  props.connections.filter(({ source }) => source.id === props.selected.id),
);

// Keep predecessors to the left and successors to the right of the selected type.
// Same-type pairs use separate endpoint boxes to distinguish the source and target roles.
const bothSides = computed(() => Boolean(incoming.value.length && outgoing.value.length));
const graphWidth = computed(() =>
  compact.value ? Math.max(bothSides.value ? 490 : 272, canvasWidth.value) : 840,
);
const displayWidth = computed(
  () => Math.max(canvasWidth.value, compact.value ? graphWidth.value : 560) * zoom.value,
);
const height = computed(() =>
  Math.max(
    compact.value ? 250 : 420,
    Math.max(incoming.value.length, outgoing.value.length) * rowSpacing.value + 90,
  ),
);
const centerY = computed(() => height.value / 2);
const laneInset = computed(() =>
  compact.value ? nodeWidth.value / 2 + 5 : bothSides.value ? 96 : 190,
);
const centerX = computed(() => {
  if (!props.connections.length || bothSides.value) return graphWidth.value / 2;
  return incoming.value.length ? graphWidth.value - laneInset.value : laneInset.value;
});
const lanes = computed(() => [
  { edges: incoming.value, incoming: true, x: laneInset.value },
  { edges: outgoing.value, incoming: false, x: graphWidth.value - laneInset.value },
]);
const branches = computed(() =>
  lanes.value.flatMap((lane) =>
    lane.edges.map((edge, index) => {
      const y = centerY.value + (index - (lane.edges.length - 1) / 2) * rowSpacing.value;
      const fromX = (lane.incoming ? lane.x : centerX.value) + nodeWidth.value / 2;
      const toX = (lane.incoming ? centerX.value : lane.x) - nodeWidth.value / 2;
      const portY = centerY.value + ((index + 1) / (lane.edges.length + 1) - 0.5) * nodeHeight;
      const fromY = lane.incoming ? y : portY;
      const toY = lane.incoming ? portY : y;
      const bendOffset = (toX - fromX) * (0.08 + (0.12 * index) / lane.edges.length);
      const bendX = lane.incoming ? toX - bendOffset : fromX + bendOffset;
      return {
        ...edge,
        endpoint: lane.incoming ? edge.source : edge.target,
        x: lane.x,
        y,
        path: `M ${fromX} ${fromY} H ${bendX} V ${toY} H ${toX - 2}`,
        labelX: lane.incoming ? (fromX + bendX) / 2 : (bendX + toX) / 2,
      };
    }),
  ),
);

// Preserve keyboard context when the old graph node disappears after selection.
async function selectNode(id: number) {
  emit('select', id);
  await nextTick();
  canvas.value?.focus({ preventScroll: true });
}

// Reset the view when moving to another Asset Type.
watch(
  () => props.selected.id,
  () => {
    zoom.value = 1;
  },
);
</script>

<template>
  <div class="metamodel-graph" :class="{ 'metamodel-graph--compact': compact }">
    <h3>Direct connections to {{ selected.name }}</h3>
    <p v-if="!connections.length">No configured connections match these filters.</p>
    <div
      ref="canvas"
      class="metamodel-graph__canvas"
      role="region"
      aria-label="Asset type graph"
      tabindex="0"
    >
      <svg
        :viewBox="`0 0 ${graphWidth} ${height}`"
        :style="{ width: `${displayWidth}px` }"
        :data-zoom="zoom"
        role="group"
        aria-label="Direct relationship diagram"
      >
        <defs>
          <marker
            :id="arrowId"
            viewBox="0 0 10 10"
            refX="9"
            refY="5"
            markerWidth="7"
            markerHeight="7"
            orient="auto-start-reverse"
          >
            <path d="M 0 0 L 10 5 L 0 10 Z" class="metamodel-graph__arrow" />
          </marker>
        </defs>
        <g v-for="branch in branches" :key="branch.key">
          <path
            :d="branch.path"
            :marker-end="`url(#${arrowId})`"
            class="metamodel-graph__edge"
            aria-hidden="true"
          />
          <foreignObject :x="branch.labelX - 68" :y="branch.y - 14" width="136" height="28">
            <div class="metamodel-graph__label">
              <span :title="branch.relationship.name"
                >{{ branch.relationship.name
                }}{{ branch.relationship.is_active ? '' : ' (Inactive)' }}</span
              >
            </div>
          </foreignObject>
          <foreignObject
            :x="branch.x - nodeWidth / 2"
            :y="branch.y - nodeHeight / 2"
            :width="nodeWidth"
            :height="nodeHeight"
          >
            <button
              type="button"
              class="metamodel-graph__node"
              :title="branch.endpoint.name"
              @click="selectNode(branch.endpoint.id)"
            >
              <Database aria-hidden="true" />
              <span
                >{{ branch.endpoint.name
                }}{{ branch.endpoint.is_active ? '' : ' (Inactive)' }}</span
              >
            </button>
          </foreignObject>
        </g>
        <foreignObject
          :x="centerX - nodeWidth / 2"
          :y="centerY - nodeHeight / 2"
          :width="nodeWidth"
          :height="nodeHeight"
        >
          <div class="metamodel-graph__node metamodel-graph__node--selected" :title="selected.name">
            <Database aria-hidden="true" />
            <span>{{ selected.name }}</span>
          </div>
        </foreignObject>
      </svg>
    </div>
    <div class="metamodel-graph__zoom" role="group" aria-label="Graph zoom">
      <button type="button" aria-label="Zoom in" :disabled="zoom >= 2" @click="zoom += 0.25">
        <Plus aria-hidden="true" />
      </button>
      <button type="button" aria-label="Zoom out" :disabled="zoom <= 0.75" @click="zoom -= 0.25">
        <Minus aria-hidden="true" />
      </button>
    </div>
  </div>
</template>

<style scoped>
/* The graph viewport scrolls independently so zoom and dense neighborhoods fit narrow screens. */
.metamodel-graph {
  position: relative;
  display: flex;
  flex-direction: column;
  min-height: 100%;
  padding: var(--space-3);
}
.metamodel-graph h3 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
  overflow-wrap: anywhere;
}
.metamodel-graph p {
  margin: var(--space-2) 0;
  color: var(--fg-secondary);
}
.metamodel-graph__canvas {
  flex: 1;
  display: grid;
  align-items: safe center;
  min-height: 28rem;
  max-height: 30rem;
  overflow: auto;
  margin-block-start: var(--space-2);
  background-image: radial-gradient(
    color-mix(in srgb, var(--fg-muted) 34%, transparent) 1px,
    transparent 1px
  );
  background-size: var(--space-5) var(--space-5);
}
.metamodel-graph--compact .metamodel-graph__canvas {
  min-height: 16rem;
  max-height: 24rem;
}
.metamodel-graph--compact .metamodel-graph__node {
  gap: var(--space-1);
  font-size: var(--font-size-small);
}
.metamodel-graph--compact .metamodel-graph__node svg {
  width: var(--space-4);
  height: var(--space-4);
}
.metamodel-graph__canvas > svg {
  display: block;
  margin-inline: auto;
}
.metamodel-graph__edge {
  stroke: var(--fg-muted);
  stroke-width: 1.5;
  fill: none;
}
.metamodel-graph__arrow {
  fill: var(--fg-muted);
}
.metamodel-graph__label {
  display: flex;
  justify-content: center;
  align-items: center;
  height: 100%;
}
.metamodel-graph__label span {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  padding: 0 var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-canvas);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.metamodel-graph__node {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  width: calc(100% - var(--space-1));
  height: calc(100% - var(--space-1));
  margin: 2px;
  padding: 0 var(--space-2);
  color: var(--fg-heading);
  background: var(--bg-surface);
  border: var(--border-width) solid var(--fg-muted);
  border-radius: var(--radius-card);
  font: inherit;
  font-weight: 700;
}
.metamodel-graph__node span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.metamodel-graph__node svg {
  width: var(--space-5);
  height: var(--space-5);
  flex: 0 0 auto;
  color: var(--fg-muted);
}
button.metamodel-graph__node:hover {
  background: var(--bg-canvas);
}
.metamodel-graph__node--selected {
  background: var(--status-success-bg);
  border-color: var(--status-success);
}
.metamodel-graph__node--selected svg {
  color: var(--status-success);
}
.metamodel-graph__zoom {
  position: absolute;
  inset: auto var(--space-4) var(--space-4) auto;
  display: grid;
  overflow: hidden;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.metamodel-graph__zoom button {
  display: grid;
  place-items: center;
  width: var(--space-6);
  height: var(--space-6);
  background: var(--bg-surface);
  color: var(--fg-primary);
  border: 0;
}
.metamodel-graph__zoom button + button {
  border-top: var(--border-width) solid var(--border-default);
}
.metamodel-graph__zoom button:disabled {
  /* Keep the zoom limit visible using the muted theme color at full strength. */
  color: var(--fg-muted);
  cursor: default;
}
.metamodel-graph__zoom svg {
  width: var(--space-4);
  height: var(--space-4);
}
.metamodel-graph :is(button, [tabindex]):focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: calc(-1 * var(--focus-width));
}
</style>

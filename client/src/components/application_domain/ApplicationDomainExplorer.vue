<script setup lang="ts">
import { computed, markRaw, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue';
import { VueFlow, type Edge, type Node, type VueFlowStore } from '@vue-flow/core';
import ELK from 'elkjs/lib/elk-api.js';
import elkWorkerUrl from 'elkjs/lib/elk-worker.min.js?url';
import { Maximize, Minus, Plus, ScanText } from '@lucide/vue';
import type { ApplicationDomain } from '../../services/applicationDomains';
import type { ExplorerSource } from '../../services/sourceSystems';
import type { User } from '../../services/auth';
import ApplicationDomainDetailsPanel from './ApplicationDomainDetailsPanel.vue';
import SourceSystemDetailsPanel from './SourceSystemDetailsPanel.vue';
import ApplicationDomainNode from './ApplicationDomainNode.vue';
import SourceSystemNode from './SourceSystemNode.vue';
import EnterpriseRootNode from './EnterpriseRootNode.vue';
import MoreSourceSystemsNode from './MoreSourceSystemsNode.vue';
import type {
  ApplicationDomainNodeAction,
  ApplicationDomainNodeData,
  SourceSystemNodeAction,
  SourceSystemNodeData,
} from './applicationDomainNode';
import { getApplicationDomainAncestors } from './applicationDomainHierarchy';
import {
  buildExplorerGraph,
  groupDomainSources,
  domainNodeId,
  sourceNodeId,
  SOURCE_PAGE_SIZE,
  EXPAND_ALL_SOURCE_LIMIT,
  GRAPH_NODE_WIDTH,
  GRAPH_NODE_HEIGHT,
  type ExplorerGraphItem,
} from './applicationDomainGraph';

const props = defineProps<{
  domains: ApplicationDomain[];
  ownerNames: Map<number, string>;
  sourceSystems: ExplorerSource[];
  sourcesUnavailable: boolean;
  currentUser?: User;
  selectedDomainId: number | null;
  search: string;
  ownerFilter: string;
  deletingId: number | null;
  editableSourceIds?: Set<number>;
}>();
const emit = defineEmits<{
  selectDomain: [domainId: number];
  action: [action: ApplicationDomainNodeAction, domain: ApplicationDomain];
  sourceAction: [action: SourceSystemNodeAction, source: ExplorerSource];
  navigate: [route: string];
}>();
type RootData = { expanded: boolean; onToggle: () => void };
type MoreData = { remaining: number; onExpand: () => void; onViewAll: () => void };
type GraphData = ApplicationDomainNodeData | SourceSystemNodeData | RootData | MoreData;
type GraphNode = Node<GraphData> & { data: GraphData };
const elk = new ELK({ workerUrl: elkWorkerUrl });
const nodeTypes = {
  applicationDomain: markRaw(ApplicationDomainNode),
  sourceSystem: markRaw(SourceSystemNode),
  enterpriseRoot: markRaw(EnterpriseRootNode),
  moreSources: markRaw(MoreSourceSystemsNode),
};
const nodes = shallowRef<GraphNode[]>([]);
const edges = shallowRef<Edge[]>([]);
const flow = shallowRef<VueFlowStore | null>(null);
const controls = ref<HTMLElement | null>(null);
const expandedIds = ref(new Set<number>());
const sourceLimits = ref(new Map<number, number>());
const rootExpanded = ref(true);
const selectedSourceId = ref<number | null>(null);
const layoutError = ref('');
const isLoadingLayout = ref(false);
let layoutRequest = 0;
let initialized = false;
let initialExpansion = true;
let frame: number | undefined;
let framing: 'readable' | 'overview' = 'readable';

const groups = computed(() => groupDomainSources(props.sourceSystems));
const graph = computed(() =>
  buildExplorerGraph({
    domains: props.domains,
    sources: props.sourceSystems,
    ownerNames: props.ownerNames,
    search: props.search,
    ownerFilter: props.ownerFilter,
    expanded: expandedIds.value,
    sourceLimits: sourceLimits.value,
    rootExpanded: rootExpanded.value,
  }),
);
const selectedDomain = computed(() =>
  props.domains.find((domain) => domain.id === props.selectedDomainId),
);
const selectedSource = computed(() =>
  props.sourceSystems.find((source) => source.id === selectedSourceId.value),
);
const selectedSourceDomain = computed(() =>
  props.domains.find((domain) => domain.id === selectedSource.value?.application_domain_id),
);
const selectedChildren = computed(() =>
  props.domains.filter((domain) => domain.parent_application_domain_id === props.selectedDomainId),
);
const expandableIds = computed(
  () =>
    new Set(
      props.domains
        .filter(
          (domain) =>
            props.domains.some((child) => child.parent_application_domain_id === domain.id) ||
            (groups.value.get(domain.id)?.length ?? 0) > 0,
        )
        .map((domain) => domain.id),
    ),
);
const sourceCounts = computed(
  () =>
    new Map(
      props.domains.map((domain) => [
        domain.id,
        domain.source_system_count ?? groups.value.get(domain.id)?.length ?? 0,
      ]),
    ),
);

function updateSelection() {
  // Selecting a card changes only highlights and the details panel, never the viewport or layout.
  nodes.value = nodes.value.map((node) => ({
    ...node,
    data:
      'selected' in node.data
        ? {
            ...node.data,
            selected:
              selectedSourceId.value != null
                ? node.id === sourceNodeId(selectedSourceId.value)
                : node.id === domainNodeId(props.selectedDomainId ?? -1),
          }
        : node.data,
  }));
}
function selectDomain(id: number) {
  selectedSourceId.value = null;
  emit('selectDomain', id);
  const next = new Set(expandedIds.value);
  getApplicationDomainAncestors(id, props.domains).forEach((ancestor) => next.add(ancestor));
  if (next.size !== expandedIds.value.size) expandedIds.value = next;
  updateSelection();
}
function selectSource(source: ExplorerSource) {
  selectedSourceId.value = source.id;
  updateSelection();
}
function toggleDomain(id: number) {
  initialExpansion = false;
  const next = new Set(expandedIds.value);
  if (next.has(id)) next.delete(id);
  else next.add(id);
  expandedIds.value = next;
}
function expandAll() {
  // Large source groups expand in bounded batches; every remaining leaf has a Show more control.
  initialExpansion = false;
  rootExpanded.value = true;
  expandedIds.value = new Set(expandableIds.value);
  sourceLimits.value = new Map(props.domains.map((domain) => [domain.id, EXPAND_ALL_SOURCE_LIMIT]));
}
function collapseAll() {
  initialExpansion = false;
  rootExpanded.value = true;
  expandedIds.value = new Set();
  sourceLimits.value = new Map();
}
function areAllExpanded() {
  return rootExpanded.value && [...expandableIds.value].every((id) => expandedIds.value.has(id));
}
function showMore(id: number) {
  const next = new Map(sourceLimits.value);
  next.set(id, (next.get(id) ?? SOURCE_PAGE_SIZE) + SOURCE_PAGE_SIZE);
  sourceLimits.value = next;
}
function frameCanvas(duration = 180) {
  const store = flow.value;
  if (!store || nodes.value.length === 0) return;
  const { width, height } = store.dimensions.value;
  if (!width || !height) return;
  // On narrow canvases, reserve the controls' lower strip so fitted cards remain operable.
  const availableHeight = width < 600 ? height - (controls.value?.offsetHeight ?? 0) - 32 : height;
  const minX = Math.min(...nodes.value.map((node) => node.position.x));
  const minY = Math.min(...nodes.value.map((node) => node.position.y));
  const maxX = Math.max(...nodes.value.map((node) => node.position.x + GRAPH_NODE_WIDTH));
  const maxY = Math.max(...nodes.value.map((node) => node.position.y + GRAPH_NODE_HEIGHT));
  const fittedZoom = Math.max(
    0.1,
    Math.min(1, (width - 64) / (maxX - minX), (availableHeight - 64) / (maxY - minY)),
  );
  // Open around a real matching or selected card, keeping names at their designed size.
  const zoom = framing === 'readable' ? 1 : fittedZoom;
  const focus =
    nodes.value.find((node) => node.id === sourceNodeId(selectedSourceId.value ?? -1)) ??
    (props.search.trim()
      ? nodes.value.find((node) => 'matchesSearch' in node.data && node.data.matchesSearch)
      : undefined) ??
    nodes.value.find((node) => node.id === domainNodeId(props.selectedDomainId ?? -1)) ??
    nodes.value.find((node) => node.type === 'applicationDomain') ??
    nodes.value[0];
  const centre =
    framing === 'readable' && fittedZoom < 1 && focus
      ? {
          x: focus.position.x + GRAPH_NODE_WIDTH / 2,
          y: focus.position.y + GRAPH_NODE_HEIGHT / 2,
        }
      : { x: (minX + maxX) / 2, y: (minY + maxY) / 2 };
  if (frame !== undefined) cancelAnimationFrame(frame);
  frame = requestAnimationFrame(() => {
    void store.viewportHelper.value.setViewport(
      {
        x: width / 2 - centre.x * zoom,
        y: availableHeight / 2 - centre.y * zoom,
        zoom,
      },
      { duration },
    );
  });
}
function readableView() {
  // Readers can restore legible names after using the whole-network overview.
  framing = 'readable';
  frameCanvas();
}
function fitCanvas() {
  // Whole-network fitting remains an explicit overview command.
  framing = 'overview';
  frameCanvas();
}
function nodeData(item: ExplorerGraphItem): { type: string; data: GraphData } {
  if (item.kind === 'root')
    return {
      type: 'enterpriseRoot',
      data: {
        expanded: rootExpanded.value,
        onToggle: () => {
          initialExpansion = false;
          rootExpanded.value = !rootExpanded.value;
        },
      },
    };
  if (item.kind === 'more')
    return {
      type: 'moreSources',
      data: {
        remaining: item.remaining,
        onExpand: () => showMore(item.domainId),
        onViewAll: () => emit('navigate', `application-domains/${item.domainId}/source-systems`),
      },
    };
  if (item.kind === 'source')
    return {
      type: 'sourceSystem',
      data: {
        source: item.source,
        selected: item.source.id === selectedSourceId.value,
        matchesSearch: item.matches,
        canEdit: props.editableSourceIds?.has(item.source.id) ?? false,
        canRemove: props.currentUser?.role === 'admin',
        onSelect: () => selectSource(item.source),
        onAction: (action: SourceSystemNodeAction) => emit('sourceAction', action, item.source),
      },
    };
  const domain = item.domain;
  return {
    type: 'applicationDomain',
    data: {
      domain,
      ownerName: props.ownerNames.get(domain.application_domain_owner_id) ?? 'Unknown user',
      sourceSystemCount: sourceCounts.value.get(domain.id) ?? 0,
      selected: selectedSourceId.value == null && domain.id === props.selectedDomainId,
      hasChildren: item.hasChildren,
      expanded: item.expanded,
      matchesSearch: item.matches,
      canEdit:
        props.currentUser?.role === 'admin' ||
        props.currentUser?.id === domain.application_domain_owner_id,
      canAddChild:
        props.currentUser?.role === 'admin' &&
        getApplicationDomainAncestors(domain.id, props.domains).length < 2,
      deleting: props.deletingId === domain.id,
      onSelect: () => selectDomain(domain.id),
      onToggle: () => toggleDomain(domain.id),
      onAction: (action: ApplicationDomainNodeAction) => emit('action', action, domain),
    },
  };
}
async function layoutGraph() {
  const current = ++layoutRequest;
  isLoadingLayout.value = true;
  layoutError.value = '';
  const snapshot = graph.value;
  try {
    const result = await elk.layout({
      id: 'application-domain-explorer',
      layoutOptions: {
        'elk.algorithm': 'layered',
        'elk.direction': 'DOWN',
        'elk.edgeRouting': 'ORTHOGONAL',
        'elk.layered.spacing.nodeNodeBetweenLayers': '80',
        'elk.spacing.nodeNode': '48',
        'elk.layered.considerModelOrder.strategy': 'NODES_AND_EDGES',
        'elk.layered.crossingMinimization.forceNodeModelOrder': 'true',
        'elk.layered.nodePlacement.strategy': 'BRANDES_KOEPF',
        'elk.layered.nodePlacement.bk.fixedAlignment': 'BALANCED',
      },
      children: snapshot.items.map((item) => ({
        id: item.id,
        width: GRAPH_NODE_WIDTH,
        height: GRAPH_NODE_HEIGHT,
        layoutOptions: { 'elk.portConstraints': 'FIXED_POS' },
        ports: [
          {
            id: `${item.id}:in`,
            x: GRAPH_NODE_WIDTH / 2,
            y: 0,
            layoutOptions: { 'elk.port.side': 'NORTH' },
          },
          {
            id: `${item.id}:out`,
            x: GRAPH_NODE_WIDTH / 2,
            y: GRAPH_NODE_HEIGHT,
            layoutOptions: { 'elk.port.side': 'SOUTH' },
          },
        ],
      })),
      edges: snapshot.edges.map((edge) => ({
        id: edge.id,
        sources: [`${edge.source}:out`],
        targets: [`${edge.target}:in`],
      })),
    });
    if (current !== layoutRequest) return;
    const positions = new Map(
      (result.children ?? []).map((node) => [node.id, { x: node.x ?? 0, y: node.y ?? 0 }]),
    );
    nodes.value = snapshot.items.map((item) => ({
      id: item.id,
      ...nodeData(item),
      position: positions.get(item.id) ?? { x: 0, y: 0 },
      width: GRAPH_NODE_WIDTH,
      height: GRAPH_NODE_HEIGHT,
      draggable: false,
      selectable: false,
    }));
    edges.value = snapshot.edges.map((edge) => ({
      id: edge.id,
      source: edge.source,
      target: edge.target,
      type: 'smoothstep',
      data: { relationship: edge.kind },
      style: { stroke: 'var(--domain-connector)', strokeWidth: 1.4 },
    }));
    await nextTick();
    // Measure new cards and their Handles after Vue has mounted the custom node components.
    flow.value?.updateNodeInternals();
    if (current === layoutRequest) {
      frameCanvas(initialized ? 180 : 0);
      initialized = true;
    }
  } catch (error) {
    if (current === layoutRequest)
      layoutError.value =
        error instanceof Error ? error.message : 'The hierarchy could not be arranged.';
  } finally {
    if (current === layoutRequest) isLoadingLayout.value = false;
  }
}
function setFlow(store: VueFlowStore) {
  flow.value = store;
  void nextTick(() => {
    store.updateNodeInternals();
    frameCanvas(0);
  });
}
watch(
  () => [props.domains, props.sourceSystems],
  () => {
    // Sources may arrive after domains; expand the small initial hierarchy once both are available.
    if (initialExpansion)
      expandedIds.value = new Set(props.domains.length <= 24 ? expandableIds.value : []);
    if (selectedSourceId.value != null && !selectedSource.value) selectedSourceId.value = null;
  },
  { immediate: true },
);
watch(graph, () => void layoutGraph(), { immediate: true });
watch(
  () => [flow.value?.dimensions.value.width, flow.value?.dimensions.value.height],
  () => frameCanvas(0),
);
watch(
  () => props.selectedDomainId,
  () => {
    selectedSourceId.value = null;
    updateSelection();
  },
);
watch(
  () => [props.editableSourceIds, props.deletingId],
  () => {
    nodes.value = nodes.value.map((node) => {
      const item = graph.value.items.find((item) => item.id === node.id);
      return item ? { ...node, ...nodeData(item) } : node;
    });
  },
);
onBeforeUnmount(() => {
  layoutRequest++;
  if (frame !== undefined) cancelAnimationFrame(frame);
  flow.value = null;
});
defineExpose({ expandAll, collapseAll, areAllExpanded });
</script>

<template>
  <section class="application-domain-explorer" aria-label="Application-domain map">
    <div class="application-domain-explorer__canvas" aria-label="Application-domain hierarchy map">
      <div ref="controls" class="application-domain-explorer__controls" aria-label="Map controls">
        <button type="button" aria-label="Zoom in" title="Zoom in" @click="flow?.zoomIn()">
          <Plus :size="16" aria-hidden="true" />
        </button>
        <button type="button" aria-label="Zoom out" title="Zoom out" @click="flow?.zoomOut()">
          <Minus :size="16" aria-hidden="true" />
        </button>
        <button
          type="button"
          aria-label="Readable view"
          title="Readable view"
          @click="readableView"
        >
          <ScanText :size="16" aria-hidden="true" />
        </button>
        <button
          type="button"
          aria-label="Fit map to screen"
          title="Fit map to screen"
          @click="fitCanvas()"
        >
          <Maximize :size="16" aria-hidden="true" />
        </button>
      </div>
      <p v-if="isLoadingLayout" class="application-domain-explorer__layout-status" role="status">
        Arranging hierarchy...
      </p>
      <p v-if="layoutError" class="application-domain-explorer__layout-error" role="alert">
        {{ layoutError }}
      </p>
      <p
        v-if="!isLoadingLayout && graph.items.length === 1 && rootExpanded"
        class="application-domain-explorer__empty-search"
        role="status"
      >
        {{
          search.trim() || ownerFilter !== 'all'
            ? 'No application domains match these filters.'
            : 'No application domains have been created.'
        }}
      </p>
      <div
        v-if="graph.unassignedMatches.length"
        class="application-domain-explorer__unassigned"
        role="region"
        aria-label="Unassigned source search results"
      >
        <p>Matching source systems with no Application Domain</p>
        <button
          v-for="source in graph.unassignedMatches"
          :key="source.id"
          type="button"
          @click="selectSource(source)"
        >
          {{ source.name }}
        </button>
      </div>
      <VueFlow
        v-model:nodes="nodes"
        v-model:edges="edges"
        class="application-domain-flow"
        :node-types="nodeTypes"
        :nodes-draggable="false"
        :nodes-connectable="false"
        :elements-selectable="false"
        :pan-on-drag="true"
        :zoom-on-scroll="true"
        :zoom-on-pinch="true"
        :fit-view-on-init="false"
        :min-zoom="0.1"
        @pane-ready="setFlow"
      />
    </div>
    <SourceSystemDetailsPanel
      v-if="selectedSource"
      :source="selectedSource"
      :domain="selectedSourceDomain"
      :owner-name="ownerNames.get(selectedSource.application_owner_id ?? -1)"
      @select-domain="selectDomain"
      @view-details="emit('sourceAction', 'details', selectedSource)"
    />
    <ApplicationDomainDetailsPanel
      v-else-if="selectedDomain"
      :domain="selectedDomain"
      :owner-name="ownerNames.get(selectedDomain.application_domain_owner_id) ?? 'Unknown user'"
      :children="selectedChildren"
      :source-systems="sourceSystems"
      :sources-unavailable="sourcesUnavailable"
      @select-child="selectDomain"
      @view-details="emit('action', 'details', selectedDomain)"
    />
    <aside v-else class="application-domain-explorer__empty-details">
      Select an application domain or source system to see its details.
    </aside>
  </section>
</template>

<style>
@import '@vue-flow/core/dist/style.css';
@import '@vue-flow/core/dist/theme-default.css';
</style>
<style scoped>
.application-domain-explorer {
  --domain-connector: color-mix(in srgb, var(--status-success) 76%, transparent);
  --domain-dot: color-mix(in srgb, var(--border-default) 58%, transparent);
  display: grid;
  min-width: 0;
  height: 680px;
  grid-template-columns: minmax(0, 1fr) minmax(300px, 340px);
  overflow: hidden;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.application-domain-explorer__canvas {
  position: relative;
  min-width: 0;
  min-height: 0;
  background-color: var(--bg-canvas);
  background-image: radial-gradient(var(--domain-dot) 0.7px, transparent 0.7px);
  background-size: 16px 16px;
}
.application-domain-flow {
  width: 100%;
  /* Keep the viewport measurable during transient collapses of the surrounding grid. */
  min-width: 1px;
  height: 100%;
  background: transparent;
}
.application-domain-flow :deep(.vue-flow__node) {
  width: 300px;
  pointer-events: auto !important;
}
.application-domain-flow :deep(.vue-flow__node:has([role='menu'])) {
  z-index: 10 !important;
}
.application-domain-flow :deep(.vue-flow__handle) {
  width: 7px;
  height: 7px;
  border: 0;
  background: var(--domain-connector);
  pointer-events: none;
}
.application-domain-explorer__controls {
  position: absolute;
  z-index: 5;
  right: var(--space-4);
  bottom: var(--space-4);
  display: grid;
  padding: var(--space-1);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);
}
.application-domain-explorer__controls button {
  display: grid;
  width: 40px;
  height: 40px;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-secondary);
  cursor: pointer;
}
.application-domain-explorer__controls button:hover {
  background: var(--bg-subtle);
}
.application-domain-explorer__controls button:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
}
.application-domain-explorer__layout-status,
.application-domain-explorer__layout-error,
.application-domain-explorer__empty-search,
.application-domain-explorer__unassigned {
  position: absolute;
  z-index: 4;
  top: var(--space-3);
  left: var(--space-3);
  max-width: calc(100% - var(--space-6));
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.application-domain-explorer__layout-error {
  color: var(--status-danger);
}
.application-domain-explorer__unassigned {
  display: grid;
  gap: var(--space-2);
}
.application-domain-explorer__unassigned button {
  border: 0;
  background: var(--bg-subtle);
  color: var(--link-color);
  cursor: pointer;
}
.application-domain-explorer__empty-details {
  padding: var(--space-5);
  color: var(--fg-secondary);
}
@media (max-width: 900px) {
  .application-domain-explorer {
    height: auto;
    grid-template-columns: minmax(0, 1fr);
  }
  .application-domain-explorer__canvas {
    height: 450px;
  }
}
</style>

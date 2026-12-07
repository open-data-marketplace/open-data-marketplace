<script setup lang="ts">
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue';
import {
  MarkerType,
  Position,
  VueFlow,
  type Edge,
  type Node,
  type VueFlowStore,
} from '@vue-flow/core';
import ELK from 'elkjs/lib/elk-api.js';
import elkWorkerUrl from 'elkjs/lib/elk-worker.min.js?url';
import { ChevronLeft, ChevronRight, Download, Expand, RotateCcw } from '@lucide/vue';
import {
  getAssetLineage,
  listAssetRelationships,
  type AssetRelationship,
} from '../../services/assets';
import { findAssetRelationshipType } from '../../services/assetRelationshipTypes';
import type { LineageGraphResponse } from '../../services/generated/lineage_graph_response';
import type { LineageNode } from '../../services/generated/lineage_node';
import { lineageWriteAccess } from '../../services/customLineage';
import MarketplacePrimaryAction from '../shared/MarketplacePrimaryAction.vue';
import AssetLineageGraphNode from './AssetLineageGraphNode.vue';
import { lineageTypeCounts } from './lineageTypeCounts';
import { LINEAGE_CANVAS_LAYOUT } from './lineageCanvasLayout';

const props = defineProps<{
  assetId: number;
  assetType: string;
  sourceSystemType?: string | null;
  fieldLevelSupported?: boolean;
}>();

// Offer creation only after the server confirms this starting asset's write scope.
const canCreate = ref(false);
void lineageWriteAccess(props.assetId)
  .then((allowed) => {
    canCreate.value = allowed;
  })
  .catch(() => {
    canCreate.value = false;
  });
function createCustomLineage() {
  // Preserve the initiating asset in the dedicated creation route.
  window.location.hash = `assets/${props.assetId}/lineage/create`;
}

type Direction = 'upstream' | 'downstream' | 'both';
type Level = 'table' | 'column';
type PanelTab = 'details' | 'columns';
interface GraphNodeData {
  asset: LineageNode;
  focused: boolean;
  inspected: boolean;
  dimmed: boolean;
}
type LineageGraphNode = Node<GraphNodeData> & { data: GraphNodeData };
interface GraphLane {
  x: number;
  label: string;
  count: string;
  focused: boolean;
  visible: boolean;
}

// Keep large lineage layouts off the UI thread and out of the page's JavaScript chunk.
const elk = new ELK({ workerUrl: elkWorkerUrl });
const direction = ref<Direction>('both');
const depth = ref(3);
const level = ref<Level>(props.assetType === 'column' ? 'column' : 'table');
const graph = ref<LineageGraphResponse | null>(null);
const nodes = shallowRef<LineageGraphNode[]>([]);
const edges = shallowRef<Edge[]>([]);
const flow = shallowRef<VueFlowStore | null>(null);
const canvasZoom = ref(1);
const selectedNodeId = ref(String(props.assetId));
const selectedByUser = ref(false);
const hoveredNodeId = ref<string | null>(null);
const search = ref('');
const activePanelTab = ref<PanelTab>('details');
const canvasElement = ref<HTMLElement | null>(null);
const columns = ref<AssetRelationship[]>([]);
const columnsOffset = ref(0);
const columnsTotal = ref(0);
const columnsLoading = ref(false);
const columnsError = ref('');
const loading = ref(false);
const error = ref('');
const fullscreen = ref(false);
let requestNumber = 0;
let columnsRequestNumber = 0;
let canvasHasFit = false;
let nodesInitialized = false;
let controller: AbortController | undefined;

const selectedNode = computed(
  () => graph.value?.nodes.find((node) => String(node.id) === selectedNodeId.value) ?? null,
);
const visibleNodeIds = computed(() => {
  const query = search.value.trim().toLocaleLowerCase();
  return new Set(
    (graph.value?.nodes ?? [])
      .filter((node) => {
        if (!query) return true;
        return [
          node.display_name,
          node.name,
          node.external_qualified_name,
          node.asset_type.name,
          node.source_system?.name,
          node.catalog?.display_name,
          node.catalog?.name,
          node.schema?.display_name,
          node.schema?.name,
          node.table?.display_name,
          node.table?.name,
        ]
          .filter(Boolean)
          .some((value) => typeof value === 'string' && value.toLocaleLowerCase().includes(query));
      })
      .map((node) => String(node.id)),
  );
});
function reachableNodeIds(startIds: Set<string>, graphEdges: Edge[], reverse = false): Set<string> {
  const seen = new Set(startIds);
  const queue = [...startIds];
  for (let index = 0; index < queue.length; index += 1) {
    const current = queue[index];
    for (const edge of graphEdges) {
      const from = reverse ? edge.target : edge.source;
      const to = reverse ? edge.source : edge.target;
      if (from === current && !seen.has(to)) {
        seen.add(to);
        queue.push(to);
      }
    }
  }
  return seen;
}

const focusNodeIds = computed(
  () => new Set(nodes.value.filter((node) => node.data.focused).map((node) => node.id)),
);
const inspectedNodeId = computed(
  () => hoveredNodeId.value ?? (selectedByUser.value ? selectedNodeId.value : null),
);
const highlightedEdgeIds = computed(() => {
  if (!inspectedNodeId.value) return new Set<string>();
  const focusIds = focusNodeIds.value;
  const inspectedIds = new Set([inspectedNodeId.value]);
  if (focusIds.has(inspectedNodeId.value)) {
    const fromFocus = reachableNodeIds(focusIds, edges.value);
    const toFocus = reachableNodeIds(focusIds, edges.value, true);
    return new Set(
      edges.value
        .filter(
          (edge) =>
            (fromFocus.has(edge.source) && fromFocus.has(edge.target)) ||
            (toFocus.has(edge.source) && toFocus.has(edge.target)),
        )
        .map((edge) => edge.id),
    );
  }

  const inspectedDownstream = reachableNodeIds(inspectedIds, edges.value);
  const inspectedUpstream = reachableNodeIds(inspectedIds, edges.value, true);
  const focusDownstream = reachableNodeIds(focusIds, edges.value);
  const focusUpstream = reachableNodeIds(focusIds, edges.value, true);
  return new Set(
    edges.value
      .filter(
        (edge) =>
          (inspectedDownstream.has(edge.source) && focusUpstream.has(edge.target)) ||
          (focusDownstream.has(edge.source) && inspectedUpstream.has(edge.target)),
      )
      .map((edge) => edge.id),
  );
});
const relatedNodeIds = computed(() => {
  if (!inspectedNodeId.value) return new Set(nodes.value.map((node) => node.id));
  const related = new Set([...focusNodeIds.value, inspectedNodeId.value]);
  for (const edge of edges.value) {
    if (highlightedEdgeIds.value.has(edge.id)) {
      related.add(edge.source);
      related.add(edge.target);
    }
  }
  return related;
});
const filteredNodes = computed<LineageGraphNode[]>(() =>
  nodes.value
    .filter((node) => visibleNodeIds.value.has(node.id))
    .map((node) => ({
      ...node,
      data: {
        ...node.data,
        inspected:
          (selectedByUser.value && node.id === selectedNodeId.value) ||
          node.id === hoveredNodeId.value,
        dimmed: !relatedNodeIds.value.has(node.id),
      },
    })),
);
const filteredEdges = computed<Edge[]>(() =>
  edges.value
    .filter(
      (edge) => visibleNodeIds.value.has(edge.source) && visibleNodeIds.value.has(edge.target),
    )
    .map((edge) => {
      const highlighted = highlightedEdgeIds.value.has(edge.id);
      return {
        ...edge,
        class: highlighted ? 'lineage-edge--highlighted' : 'lineage-edge--muted',
        style: {
          stroke: highlighted ? 'var(--link-color)' : 'var(--fg-muted)',
          strokeWidth: highlighted ? 1.75 : 1.25,
          opacity: highlighted ? 1 : 0.8,
        },
        markerEnd: {
          type: MarkerType.ArrowClosed,
          color: highlighted ? 'var(--link-color)' : 'var(--fg-muted)',
          width: 8,
          height: 8,
        },
      };
    }),
);
const graphLanes = computed<GraphLane[]>(() => {
  const visibleIds = visibleNodeIds.value;
  const grouped = new Map<number, { all: LineageGraphNode[]; visible: LineageGraphNode[] }>();
  for (const node of nodes.value) {
    const x = Math.round(node.position.x);
    const layer = grouped.get(x) ?? { all: [], visible: [] };
    layer.all.push(node);
    if (visibleIds.has(node.id)) layer.visible.push(node);
    grouped.set(x, layer);
  }

  const layers = [...grouped.entries()].sort(([left], [right]) => left - right);
  const focusX = layers.find(([, layer]) => layer.all.some((node) => node.data.focused))?.[0] ?? 0;
  const upstreamDistances = layers
    .filter(([x]) => x < focusX)
    .flatMap(([, layer]) => layer.all.map((node) => node.data.asset.distance));
  const downstreamDistances = layers
    .filter(([x]) => x > focusX)
    .flatMap(([, layer]) => layer.all.map((node) => node.data.asset.distance));
  const farthestUpstream = Math.max(0, ...upstreamDistances);
  const farthestDownstream = Math.max(0, ...downstreamDistances);
  return layers.map(([x, layerNodes]) => {
    const visibleLayerNodes = layerNodes.visible;
    const focused = layerNodes.all.some((node) => node.data.focused);
    const position = x < focusX ? 'upstream' : x > focusX ? 'downstream' : 'focus';
    const assetCount =
      graph.value?.level === 'column' &&
      focused &&
      ['table', 'view', 'collection'].includes(graph.value.root_asset_type)
        ? `${visibleLayerNodes.length} ${visibleLayerNodes.length === 1 ? 'starting column' : 'starting columns'}`
        : lineageTypeCounts(visibleLayerNodes.map((node) => node.data.asset));
    let label = 'Current asset';
    if (visibleLayerNodes.length === 0) {
      label = '';
    } else if (position === 'upstream') {
      const distance = Math.max(...layerNodes.all.map((node) => node.data.asset.distance));
      label =
        distance === farthestUpstream
          ? 'Upstream sources'
          : `Upstream · ${distance} ${distance === 1 ? 'hop' : 'hops'}`;
    } else if (position === 'downstream') {
      const distance = Math.min(...layerNodes.all.map((node) => node.data.asset.distance));
      label = distance === 1 ? 'Direct downstream' : `Downstream · ${distance} hops`;
      if (distance === farthestDownstream) label = 'Downstream consumers';
    } else if (
      graph.value?.level === 'column' &&
      ['table', 'view', 'collection'].includes(graph.value.root_asset_type)
    ) {
      label = `Current ${graph.value?.root_asset_type || 'dataset'}`;
    }
    return {
      x,
      label,
      count: visibleLayerNodes.length ? assetCount : '',
      focused,
      visible: !!label,
    };
  });
});
const laneStyle = computed(() => ({
  '--lineage-lane-count': graphLanes.value.length,
  '--lineage-stage-width': `${LINEAGE_CANVAS_LAYOUT.nodeWidth * canvasZoom.value}px`,
  '--lineage-stage-gap': `${LINEAGE_CANVAS_LAYOUT.layerGap * canvasZoom.value}px`,
  '--lineage-content-width': `${
    (LINEAGE_CANVAS_LAYOUT.nodeWidth * graphLanes.value.length +
      LINEAGE_CANVAS_LAYOUT.layerGap * Math.max(0, graphLanes.value.length - 1)) *
      canvasZoom.value +
    LINEAGE_CANVAS_LAYOUT.sidePadding * 2
  }px`,
  '--lineage-side-padding': `${LINEAGE_CANVAS_LAYOUT.sidePadding}px`,
}));
const lineageColumns = computed<
  {
    id: number;
    name: string;
    display_name: string | null;
    external_qualified_name: string | null;
  }[]
>(() => {
  const result: {
    id: number;
    name: string;
    display_name: string | null;
    external_qualified_name: string | null;
  }[] = [];
  for (const relationship of columns.value) {
    if (
      relationship.relationship_type.code !== 'contains' ||
      relationship.target_asset.asset_type?.code !== 'column'
    )
      continue;
    const column = relationship.target_asset;
    result.push({
      id: column.id,
      name: column.name,
      display_name: column.display_name,
      external_qualified_name: column.external_qualified_name ?? null,
    });
  }
  return result;
});

function nodeTitle(node: LineageNode): string {
  return node.display_name || node.name;
}

function qualifiedContext(node: LineageNode): string {
  return [node.catalog, node.schema, node.table]
    .filter((context) => context !== null)
    .map((context) => context?.display_name || context?.name)
    .join(' / ');
}

async function layoutGraph(response: LineageGraphResponse, currentRequest: number) {
  const nodeIds = new Set(response.nodes.map((node) => String(node.id)));
  const layout = await elk.layout({
    id: 'lineage',
    layoutOptions: {
      'elk.algorithm': 'layered',
      'elk.direction': 'RIGHT',
      'elk.layered.spacing.nodeNodeBetweenLayers': String(LINEAGE_CANVAS_LAYOUT.layerGap),
      'elk.spacing.nodeNode': String(LINEAGE_CANVAS_LAYOUT.siblingGap),
      'elk.edgeRouting': 'ORTHOGONAL',
    },
    children: response.nodes.map((node) => ({
      id: String(node.id),
      width: LINEAGE_CANVAS_LAYOUT.nodeWidth,
      height: LINEAGE_CANVAS_LAYOUT.nodeHeight,
    })),
    edges: response.edges
      .filter(
        (edge) =>
          nodeIds.has(String(edge.source_asset_id)) && nodeIds.has(String(edge.target_asset_id)),
      )
      .map((edge) => ({
        id: String(edge.id),
        sources: [String(edge.source_asset_id)],
        targets: [String(edge.target_asset_id)],
      })),
  });
  if (currentRequest !== requestNumber) return;

  const focusedNodes = response.nodes.filter((node) => node.direction === 'root');
  const focusedPositions = (layout.children ?? []).filter((node) =>
    focusedNodes.some((asset) => String(asset.id) === node.id),
  );
  const layerXPositions = [...new Set((layout.children ?? []).map((node) => node.x ?? 0))].sort(
    (left, right) => left - right,
  );
  const layerXIndexes = new Map(layerXPositions.map((x, index) => [x, index]));
  const layerWidth = LINEAGE_CANVAS_LAYOUT.nodeWidth + LINEAGE_CANVAS_LAYOUT.layerGap;
  const graphTop = Math.min(...(layout.children ?? []).map((node) => node.y ?? 0));
  const graphBottom = Math.max(
    ...(layout.children ?? []).map(
      (node) => (node.y ?? 0) + (node.height ?? LINEAGE_CANVAS_LAYOUT.nodeHeight),
    ),
  );
  const focusCenter = focusedPositions.length
    ? (Math.min(...focusedPositions.map((node) => node.y ?? 0)) +
        Math.max(
          ...focusedPositions.map((node) => (node.y ?? 0) + LINEAGE_CANVAS_LAYOUT.nodeHeight),
        )) /
      2
    : (graphTop + graphBottom) / 2;
  const verticalOffset = (graphTop + graphBottom) / 2 - focusCenter;
  const rawPositions = (layout.children ?? []).map((node) => ({
    id: node.id,
    x: (layerXIndexes.get(node.x ?? 0) ?? 0) * layerWidth,
    y: (node.y ?? 0) + verticalOffset,
  }));
  const minY = Math.min(...rawPositions.map((position) => position.y));
  const positions = new Map(
    rawPositions.map((position) => [position.id, { x: position.x, y: position.y - minY }]),
  );
  nodes.value = response.nodes.map((node) => ({
    id: String(node.id),
    type: 'default',
    position: positions.get(String(node.id)) ?? { x: 0, y: 0 },
    width: LINEAGE_CANVAS_LAYOUT.nodeWidth,
    height: LINEAGE_CANVAS_LAYOUT.nodeHeight,
    data: {
      asset: node,
      focused: node.direction === 'root',
      inspected: String(node.id) === selectedNodeId.value,
      dimmed: false,
    },
    sourcePosition: Position.Right,
    targetPosition: Position.Left,
  }));
  edges.value = response.edges.map((edge) => ({
    id: String(edge.id),
    source: String(edge.source_asset_id),
    target: String(edge.target_asset_id),
    type: 'default',
    sourcePosition: Position.Right,
    targetPosition: Position.Left,
    markerEnd: MarkerType.ArrowClosed,
    // Short edge labels stay readable between nodes; the scope notice spells out test-provider provenance.
    label:
      edge.metadata?.lineage_provider === 'Imported test lineage'
        ? 'Test'
        : edge.metadata?.lineage_provider === 'Unity Catalog declared dependencies'
          ? 'UC'
          : typeof edge.metadata?.lineage_provider === 'string'
            ? 'Import'
            : undefined,
  }));
}

function setFlow(flowStore: VueFlowStore) {
  flow.value = flowStore;
  fitCanvas();
}

function handleNodesInitialized() {
  nodesInitialized = true;
  fitCanvas();
}

function fitCanvas() {
  if (!flow.value || !nodesInitialized || canvasHasFit) return;
  const currentFlow = flow.value;
  const flowWidth = currentFlow.dimensions.value.width;
  const flowHeight = currentFlow.dimensions.value.height;
  if (flowWidth <= 0 || flowHeight <= 0 || nodes.value.length === 0) return;
  canvasHasFit = true;
  const minX = Math.min(...nodes.value.map((node) => node.position.x));
  const minY = Math.min(...nodes.value.map((node) => node.position.y));
  const maxX = Math.max(
    ...nodes.value.map((node) => node.position.x + LINEAGE_CANVAS_LAYOUT.nodeWidth),
  );
  const maxY = Math.max(
    ...nodes.value.map((node) => node.position.y + LINEAGE_CANVAS_LAYOUT.nodeHeight),
  );
  const graphWidth = maxX - minX;
  const graphHeight = maxY - minY;
  const zoom = Math.max(
    LINEAGE_CANVAS_LAYOUT.minInitialZoom,
    Math.min(
      LINEAGE_CANVAS_LAYOUT.maxInitialZoom,
      (flowWidth - LINEAGE_CANVAS_LAYOUT.sidePadding * 2) / graphWidth,
      (flowHeight - LINEAGE_CANVAS_LAYOUT.topPadding - LINEAGE_CANVAS_LAYOUT.bottomPadding) /
        graphHeight,
    ),
  );
  const x =
    Math.max(LINEAGE_CANVAS_LAYOUT.sidePadding, (flowWidth - graphWidth * zoom) / 2) - minX * zoom;
  const y = LINEAGE_CANVAS_LAYOUT.topPadding - minY * zoom;
  canvasZoom.value = zoom;
  requestAnimationFrame(() => {
    void currentFlow.viewportHelper.value.setViewport({ x, y, zoom }, { duration: 0 });
    requestAnimationFrame(centerFocusedNodeInCanvas);
  });
}

function centerFocusedNodeInCanvas() {
  const canvas = canvasElement.value;
  const focusedNodeId = nodes.value.find((node) => node.data.focused)?.id;
  if (!canvas || !focusedNodeId || canvas.scrollWidth <= canvas.clientWidth) return;

  const nodeElement = [...canvas.querySelectorAll<HTMLElement>('.vue-flow__node')].find(
    (element) =>
      element.querySelector('[data-asset-id]')?.getAttribute('data-asset-id') === focusedNodeId,
  );
  if (!nodeElement) return;

  const nodeBounds = nodeElement.getBoundingClientRect();
  const canvasBounds = canvas.getBoundingClientRect();
  const nodeCenter = nodeBounds.left - canvasBounds.left + canvas.scrollLeft + nodeBounds.width / 2;
  canvas.scrollLeft = Math.max(
    0,
    Math.min(canvas.scrollWidth - canvas.clientWidth, nodeCenter - canvas.clientWidth / 2),
  );
}

async function loadGraph() {
  const currentRequest = ++requestNumber;
  canvasHasFit = false;
  nodesInitialized = false;
  flow.value = null;
  controller?.abort();
  controller = new AbortController();
  loading.value = true;
  error.value = '';
  graph.value = null;
  nodes.value = [];
  edges.value = [];
  selectedNodeId.value = String(props.assetId);
  selectedByUser.value = false;
  columns.value = [];
  columnsTotal.value = 0;
  columnsRequestNumber += 1;
  try {
    const provider =
      props.sourceSystemType === 'unity_catalog' && level.value === 'table'
        ? 'databricks'
        : 'persisted';
    const response = await getAssetLineage(
      props.assetId,
      {
        direction: direction.value,
        depth: depth.value,
        level: level.value,
        provider,
      },
      controller.signal,
    );
    if (currentRequest !== requestNumber) return;
    graph.value = response;
    selectedNodeId.value = String(
      response.nodes.find((node) => node.direction === 'root')?.id ?? response.root_asset_id,
    );
    if (response.edges.length === 0) {
      nodes.value = [];
      edges.value = [];
      return;
    }
    await layoutGraph(response, currentRequest);
  } catch {
    if (currentRequest !== requestNumber || controller.signal.aborted) return;
    graph.value = null;
    nodes.value = [];
    edges.value = [];
    error.value = 'Technical lineage could not be loaded. Please try again.';
  } finally {
    if (currentRequest === requestNumber) loading.value = false;
  }
}

function selectNode(nodeId: string, userInitiated = true) {
  selectedNodeId.value = nodeId;
  selectedByUser.value = userInitiated;
  activePanelTab.value = 'details';
}

let containmentTypeId: number | undefined;
async function loadColumns(offset = columnsOffset.value) {
  if (!selectedNode.value || !['table', 'view'].includes(selectedNode.value.asset_type.code)) {
    columns.value = [];
    columnsTotal.value = 0;
    columnsOffset.value = 0;
    columnsError.value = '';
    return;
  }
  const currentRequest = ++columnsRequestNumber;
  columnsLoading.value = true;
  columnsError.value = '';
  try {
    // Data Flow edges are not columns; server pagination must count only containment links.
    if (containmentTypeId === undefined) {
      const type = await findAssetRelationshipType('contains');
      if (!type) throw new Error('Containment type is unavailable');
      containmentTypeId = type.id;
    }
    if (currentRequest !== columnsRequestNumber || !selectedNode.value) return;
    const result = await listAssetRelationships(selectedNode.value.id, {
      direction: 'outgoing',
      relationshipTypeIds: [containmentTypeId],
      limit: 25,
      offset,
    });
    if (currentRequest !== columnsRequestNumber) return;
    columns.value = result.items;
    columnsTotal.value = result.total;
    columnsOffset.value = offset;
  } catch {
    if (currentRequest !== columnsRequestNumber) return;
    columnsError.value = 'Columns for this asset could not be loaded.';
  } finally {
    if (currentRequest === columnsRequestNumber) columnsLoading.value = false;
  }
}

function exportGraph() {
  if (!graph.value) return;
  const file = new Blob([JSON.stringify(graph.value, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(file);
  const link = document.createElement('a');
  link.href = url;
  link.download = `asset-${props.assetId}-lineage.json`;
  link.click();
  URL.revokeObjectURL(url);
}

async function toggleFullscreen() {
  const container = document.querySelector<HTMLElement>('.lineage-workspace');
  if (!container) return;
  try {
    if (document.fullscreenElement === container) {
      await document.exitFullscreen();
    } else {
      await container.requestFullscreen();
    }
  } catch {
    error.value = 'Fullscreen mode is unavailable in this browser.';
  }
}

function updateFullscreen() {
  fullscreen.value = document.fullscreenElement !== null;
}

watch([direction, depth, level], () => void loadGraph());
watch([selectedNodeId, activePanelTab], ([, tab]) => {
  if (tab === 'columns') {
    columnsOffset.value = 0;
    void loadColumns();
  }
});
watch(filteredNodes, (visibleNodes) => {
  if (!visibleNodes.length) {
    canvasHasFit = false;
    nodesInitialized = false;
    flow.value = null;
    return;
  }
  if (!visibleNodes.some((node) => node.id === selectedNodeId.value))
    selectNode(visibleNodes[0].id, false);
});
watch(
  () =>
    [flow.value?.dimensions.value.width ?? 0, flow.value?.dimensions.value.height ?? 0] as const,
  (dimensions, previousDimensions) => {
    if (
      !nodesInitialized ||
      (dimensions[0] === previousDimensions[0] && dimensions[1] === previousDimensions[1])
    )
      return;
    canvasHasFit = false;
    fitCanvas();
  },
);
watch(
  () => [props.assetId, props.assetType] as const,
  () => {
    graph.value = null;
    level.value = props.assetType === 'column' ? 'column' : 'table';
    void loadGraph();
  },
);
document.addEventListener('fullscreenchange', updateFullscreen);
onBeforeUnmount(() => {
  controller?.abort();
  // Release the layout worker when the user leaves this asset's lineage workspace.
  elk.terminateWorker();
  document.removeEventListener('fullscreenchange', updateFullscreen);
});
void loadGraph();

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() =>
  [
    { id: 'details', label: 'Details' },
    ...(props.fieldLevelSupported !== false &&
    selectedNode.value &&
    ['table', 'view'].includes(selectedNode.value.asset_type.code)
      ? [{ id: 'columns', label: 'Columns' }]
      : []),
  ].map((item) => ({
    ...item,
    controlId: `lineage-tab-${item.id}`,
    panelId: `lineage-panel-${item.id}`,
  })),
);
</script>

<template>
  <section class="lineage-workspace" :class="{ 'lineage-workspace--fullscreen': fullscreen }">
    <header class="lineage-toolbar">
      <div>
        <h2>Technical lineage</h2>
        <p>Follow explicit data flow between technical assets.</p>
      </div>
      <div class="lineage-toolbar__actions">
        <MarketplacePrimaryAction
          v-if="canCreate"
          label="Create custom lineage"
          @click="createCustomLineage"
        />
        <button type="button" :disabled="!graph || loading" @click="exportGraph">
          <Download aria-hidden="true" /> Export graph
        </button>
        <button type="button" :aria-pressed="fullscreen" @click="toggleFullscreen">
          <Expand aria-hidden="true" /> {{ fullscreen ? 'Exit expanded view' : 'Expand graph' }}
        </button>
      </div>
    </header>

    <div class="lineage-controls" aria-label="Lineage controls">
      <label>
        Direction
        <select v-model="direction" aria-label="Lineage direction">
          <option value="both">Upstream and downstream</option>
          <option value="upstream">Upstream</option>
          <option value="downstream">Downstream</option>
        </select>
      </label>
      <label>
        Depth
        <select v-model.number="depth" aria-label="Lineage depth">
          <option v-for="option in [1, 2, 3, 4, 5]" :key="option" :value="option">
            {{ option }} {{ option === 1 ? 'hop' : 'hops' }}
          </option>
        </select>
      </label>
      <label v-if="['table', 'view'].includes(assetType) && fieldLevelSupported !== false">
        Asset level
        <select v-model="level" aria-label="Lineage asset level">
          <option value="table">Tables &amp; views</option>
          <option value="column">Columns</option>
        </select>
      </label>
      <label class="lineage-controls__search">
        Search graph
        <input v-model="search" type="search" placeholder="Name, type, or source system" />
      </label>
      <button type="button" :disabled="loading" @click="loadGraph">
        <RotateCcw aria-hidden="true" /> Refresh
      </button>
    </div>

    <p v-if="graph?.truncated" class="lineage-truncated" role="status">
      This graph was shortened at the service limit. Reduce the depth or narrow the search to
      explore the available lineage.
    </p>

    <MarketplaceDetailLayout sidebar="tools" collapse="navigation" joined class="lineage-layout">
      <div class="lineage-graph-panel">
        <div v-if="loading" class="lineage-state" role="status">Loading technical lineage…</div>
        <div v-else-if="error" class="lineage-state" role="alert">
          <p>{{ error }}</p>
          <button type="button" @click="loadGraph">Retry</button>
        </div>
        <div v-else-if="graph && graph.edges.length === 0" class="lineage-state">
          <h3>No technical lineage recorded</h3>
          <p>No explicit data-flow relationships were found for this asset and level.</p>
        </div>
        <div v-else-if="graph && filteredNodes.length === 0" class="lineage-state">
          <h3>No matching assets</h3>
          <p>Try a different search term.</p>
        </div>
        <div
          v-else
          ref="canvasElement"
          class="lineage-canvas"
          data-testid="technical-lineage-canvas"
        >
          <div
            v-if="graphLanes.length"
            class="lineage-lanes"
            :style="laneStyle"
            role="group"
            aria-label="Lineage stages"
          >
            <div
              v-for="lane in graphLanes"
              :key="lane.x"
              class="lineage-lane"
              :class="{ 'lineage-lane--focused': lane.focused }"
              :aria-hidden="!lane.visible"
            >
              <h3 v-if="lane.visible">{{ lane.label }}</h3>
              <span v-if="lane.count">{{ lane.count }}</span>
            </div>
          </div>
          <VueFlow
            class="lineage-flow"
            :nodes="filteredNodes"
            :edges="filteredEdges"
            :min-zoom="0.3"
            :max-zoom="1.6"
            :nodes-draggable="false"
            :default-viewport="{ zoom: 0.8 }"
            aria-label="Technical lineage graph"
            @pane-ready="setFlow"
            @nodes-initialized="handleNodesInitialized"
            @node-click="({ node }) => selectNode(node.id)"
            @node-mouse-enter="hoveredNodeId = $event.node.id"
            @node-mouse-leave="hoveredNodeId = null"
          >
            <template #node-default="{ data }">
              <AssetLineageGraphNode
                :asset="data.asset"
                :focused="data.focused"
                :inspected="data.inspected"
                :dimmed="data.dimmed"
              />
            </template>
          </VueFlow>
        </div>
      </div>

      <aside class="lineage-details" aria-label="Selected asset details">
        <MarketplacePageNavigation
          scope="section"
          as="div"
          v-if="selectedNode"
          class="lineage-details__tabs"
          aria-label="Asset detail sections"
          :items="pageNavigationItems"
          :active-id="activePanelTab"
          mode="tabs"
          @select="(id) => (activePanelTab = id as typeof activePanelTab)"
        />
        <section
          v-if="selectedNode && activePanelTab === 'details'"
          id="lineage-panel-details"
          role="tabpanel"
          tabindex="0"
          aria-labelledby="lineage-tab-details"
        >
          <h3>{{ nodeTitle(selectedNode) }}</h3>
          <p>{{ selectedNode.asset_type.name }} · {{ selectedNode.status }}</p>
          <dl>
            <div v-if="selectedNode.external_qualified_name">
              <dt>Qualified name</dt>
              <dd>{{ selectedNode.external_qualified_name }}</dd>
            </div>
            <div v-if="selectedNode.source_system">
              <dt>Source system</dt>
              <dd>{{ selectedNode.source_system.name }}</dd>
            </div>
            <div v-if="qualifiedContext(selectedNode)">
              <dt>Technical context</dt>
              <dd>{{ qualifiedContext(selectedNode) }}</dd>
            </div>
            <div>
              <dt>Lineage distance</dt>
              <dd>
                {{ selectedNode.distance }} {{ selectedNode.distance === 1 ? 'hop' : 'hops' }}
              </dd>
            </div>
          </dl>
          <a class="lineage-details__asset-link" :href="`#assets/${selectedNode.id}`">
            Open data asset
          </a>
        </section>
        <section
          v-else-if="selectedNode && activePanelTab === 'columns'"
          id="lineage-panel-columns"
          role="tabpanel"
          tabindex="0"
          aria-labelledby="lineage-tab-columns"
        >
          <h3>Columns</h3>
          <p v-if="columnsLoading" role="status">Loading columns…</p>
          <p v-else-if="columnsError" role="alert">{{ columnsError }}</p>
          <p v-else-if="!lineageColumns.length">
            No column assets were found among these outgoing relationships.
          </p>
          <ul v-else>
            <li v-for="column in lineageColumns" :key="column.id">
              <a :href="`#assets/${column.id}`">{{ column.display_name || column.name }}</a>
              <span>{{ column.external_qualified_name || 'Column asset' }}</span>
            </li>
          </ul>
          <div v-if="columnsTotal > 25" class="lineage-columns-pagination">
            <button
              type="button"
              :disabled="columnsLoading || columnsOffset <= 0"
              @click="loadColumns(Math.max(0, columnsOffset - 25))"
            >
              <ChevronLeft aria-hidden="true" /> Previous
            </button>
            <span>
              Outgoing relationships {{ columnsOffset + 1 }}–{{
                Math.min(columnsOffset + 25, columnsTotal)
              }}
              of {{ columnsTotal }}
            </span>
            <button
              type="button"
              :disabled="columnsLoading || columnsOffset + 25 >= columnsTotal"
              @click="loadColumns(columnsOffset + 25)"
            >
              Next <ChevronRight aria-hidden="true" />
            </button>
          </div>
        </section>
        <p v-else class="lineage-details__empty">Select a node to inspect its details.</p>
        <p v-if="graph" class="lineage-details__root">
          Starting asset: {{ graph.root_asset.display_name || graph.root_asset.name }}
        </p>
      </aside>
    </MarketplaceDetailLayout>
  </section>
</template>

<style>
@import '@vue-flow/core/dist/style.css';
@import '@vue-flow/core/dist/theme-default.css';
</style>

<style scoped>
.lineage-workspace {
  min-width: 0;
  overflow: hidden;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
}
.lineage-workspace--fullscreen {
  display: flex;
  flex-direction: column;
  padding: var(--space-4);
  background: var(--bg-canvas);
}
.lineage-toolbar,
.lineage-toolbar__actions,
.lineage-controls {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}
.lineage-toolbar {
  justify-content: space-between;
  padding: var(--space-4);
  border-bottom: 1px solid var(--border-subtle);
}
.lineage-toolbar h2,
.lineage-toolbar p {
  margin: 0;
}
.lineage-toolbar h2,
.lineage-details h3 {
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
.lineage-toolbar p,
.lineage-details p {
  margin-top: var(--space-1);
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.lineage-toolbar__actions button:not(.create-button),
.lineage-controls button {
  display: inline-flex;
  min-height: 36px;
  align-items: center;
  gap: var(--space-2);
  padding-inline: var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
}
.lineage-toolbar__actions button:not(.create-button):hover:not(:disabled),
.lineage-controls button:hover:not(:disabled) {
  border-color: var(--border-hover);
  background: var(--bg-subtle);
  color: var(--fg-heading);
}
.lineage-toolbar__actions button:not(.create-button):disabled,
.lineage-controls button:disabled {
  opacity: var(--disabled-opacity);
}
.lineage-toolbar svg,
.lineage-controls svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.lineage-controls {
  flex-wrap: wrap;
  padding: var(--space-3) var(--space-4);
  background: var(--bg-canvas);
}
.lineage-controls label {
  display: grid;
  gap: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.lineage-controls select,
.lineage-controls input {
  min-height: 38px;
  min-width: 150px;
  padding-inline: var(--space-2);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-caption);
}
.lineage-controls__search {
  flex: 1 1 220px;
}
.lineage-controls__search input {
  width: 100%;
}
.lineage-controls > button {
  min-height: 38px;
  align-self: flex-end;
}
.lineage-layout {
  min-height: 560px;
}
.lineage-graph-panel {
  position: relative;
  min-width: 0;
  min-height: 560px;
  background: var(--bg-surface);
}
.lineage-canvas {
  display: grid;
  min-width: 0;
  min-height: 600px;
  grid-template-rows: auto minmax(0, 1fr);
  background: var(--bg-surface);
}
.lineage-lanes {
  display: grid;
  grid-template-columns: repeat(var(--lineage-lane-count), var(--lineage-stage-width));
  justify-content: center;
  column-gap: var(--lineage-stage-gap);
  padding: var(--space-3) var(--space-4);
  border-bottom: 1px solid var(--border-subtle);
  background: var(--bg-surface);
}
.lineage-lane {
  min-width: 0;
  width: var(--lineage-stage-width);
  text-align: center;
}
.lineage-lane h3 {
  overflow: hidden;
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.lineage-lane span {
  display: block;
  margin-top: var(--space-1);
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
}
.lineage-flow {
  width: 100%;
  height: 540px;
  min-height: 0;
  background: var(--bg-surface);
}
.lineage-flow :deep(.vue-flow__node) {
  padding: 0;
  border: 0;
  background: transparent;
  box-shadow: none;
}
.lineage-flow :deep(.vue-flow__node.selected) {
  box-shadow: none;
}
/* Imported provider labels stay readable in both installation themes. */
.lineage-flow :deep(.vue-flow__edge-text) {
  fill: var(--fg-primary);
  font-size: var(--font-size-caption);
}
.lineage-flow :deep(.vue-flow__edge-textbg) {
  fill: var(--bg-surface);
}
.lineage-flow :deep(.vue-flow__edge-path) {
  stroke: var(--fg-muted);
  stroke-width: 1.25;
}
.lineage-flow :deep(.vue-flow__edge.animated .vue-flow__edge-path) {
  animation: none;
}
.lineage-details {
  min-width: 0;
  padding: var(--space-4);
  border-left: 1px solid var(--border-default);
  background: var(--bg-surface);
}

.lineage-details h3 {
  margin: 0;
  overflow-wrap: anywhere;
}
.lineage-details__asset-link {
  display: inline-flex;
  margin-top: var(--space-4);
}
.lineage-columns-pagination,
.lineage-columns-pagination button {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.lineage-columns-pagination {
  justify-content: space-between;
  padding-top: var(--space-3);
  border-top: 1px solid var(--border-subtle);
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
}
.lineage-columns-pagination button {
  min-height: 36px;
  padding-inline: var(--space-1);
  background: transparent;
  color: var(--link-color);
  font-size: var(--font-size-badge);
}
.lineage-columns-pagination button:disabled {
  color: var(--fg-secondary);
}
.lineage-details dl {
  display: grid;
  gap: var(--space-3);
  margin-top: var(--space-4);
}
.lineage-details dt,
.lineage-details dd,
.lineage-details li span {
  font-size: var(--font-size-badge);
  overflow-wrap: anywhere;
}
.lineage-details dt {
  color: var(--fg-muted);
}
.lineage-details dd {
  margin: var(--space-1) 0 0;
  color: var(--fg-primary);
}
.lineage-details ul {
  display: grid;
  gap: var(--space-3);
  padding: 0;
  margin: var(--space-3) 0;
  list-style: none;
}
.lineage-details li {
  display: grid;
  gap: var(--space-1);
}
.lineage-details a {
  color: var(--link-color);
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
}
.lineage-details li span {
  color: var(--fg-muted);
}
.lineage-details__root {
  padding-top: var(--space-3);
  border-top: 1px solid var(--border-subtle);
}
.lineage-details__empty {
  padding-block: var(--space-5);
  text-align: center;
}
.lineage-state {
  display: grid;
  min-height: 560px;
  align-content: center;
  justify-items: center;
  padding: var(--space-5);
  color: var(--fg-secondary);
  text-align: center;
}
.lineage-state h3,
.lineage-state p {
  margin: var(--space-2);
}
.lineage-state button {
  margin-top: var(--space-2);
}
.lineage-truncated {
  padding: var(--space-3) var(--space-4);
  margin: 0;
  background: var(--status-warning-bg);
  color: var(--status-warning);
  font-size: var(--font-size-caption);
}
.lineage-workspace:focus-within,
.lineage-workspace button:focus-visible,
.lineage-workspace select:focus-visible,
.lineage-workspace input:focus-visible,
.lineage-workspace a:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
@media (max-width: 900px) {
  .lineage-details {
    border-top: 1px solid var(--border-default);
    border-left: 0;
  }
}
@media (max-width: 640px) {
  .lineage-toolbar {
    align-items: flex-start;
    flex-direction: column;
  }
  .lineage-toolbar__actions {
    flex-wrap: wrap;
  }
  .lineage-controls {
    align-items: stretch;
  }
  .lineage-controls label,
  .lineage-controls select,
  .lineage-controls__search input {
    width: 100%;
  }
  .lineage-graph-panel,
  .lineage-state {
    min-height: 420px;
  }
  .lineage-canvas {
    min-height: 460px;
    overflow-x: auto;
  }
  .lineage-lanes {
    width: max(100%, var(--lineage-content-width));
    justify-content: start;
    padding-inline: var(--lineage-side-padding);
  }
  .lineage-lane h3 {
    font-size: var(--font-size-badge);
  }
  .lineage-flow {
    width: max(100%, var(--lineage-content-width));
    height: 420px;
  }
}
</style>

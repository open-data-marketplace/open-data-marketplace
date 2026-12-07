<script setup lang="ts">
import { computed, markRaw, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue';
import {
  VueFlow,
  MarkerType,
  type Node,
  type Edge,
  type VueFlowStore,
  type ViewportTransform,
} from '@vue-flow/core';
import ELK, { type ElkNode } from 'elkjs/lib/elk-api.js';
import elkWorkerUrl from 'elkjs/lib/elk-worker.min.js?url';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import { routedEdgeGeometry } from './routedEdge';
import type { ExplorerGraph, LineageView } from '../../services/dataExplorer';
import ExplorerNode from './ExplorerNode.vue';
import ExplorerEdge from './ExplorerEdge.vue';
import ExplorerCard from './ExplorerCard.vue';
import ExplorerInspector from './ExplorerInspector.vue';
import {
  lanes,
  summaryTypes,
  workspaceLane,
  pathsTo,
  relationshipLabels,
  visibleGraph,
  nodeNote,
  kindLabel,
  alignSemanticRanks,
  lineageEdgeRoute,
  type ExplorerNodeData,
  type ExplorerEdgeData,
} from './explorerGraph';

const props = defineProps<{
  rootId: number;
  adapter: (id: number, signal?: AbortSignal, view?: LineageView) => Promise<ExplorerGraph>;
  referenceLineage?: boolean;
}>();
// The route owns the subject; this reusable workspace owns its one request, layout and selection.
const graph = shallowRef<ExplorerGraph | null>(null),
  selectedId = ref(''),
  error = ref(''),
  loading = ref(false);
const view = ref<LineageView>('local');
const layers = ref(new Set<string>(lanes.map((lane) => lane.id)));
const focusedBranch = ref('');
const inspecting = ref(false);
const presented = computed(() =>
  graph.value ? visibleGraph(graph.value, layers.value, focusedBranch.value) : null,
);
const summary = computed(() => {
  const current = presented.value;
  if (!current) return [];
  if (!props.referenceLineage)
    return summaryTypes.map((lane) => `${current.counts[lane.id] ?? 0} ${lane.label}`);
  const authorities = current.nodes.filter((node) => node.collection && !node.is_imported).length;
  const imports = current.nodes.filter((node) => node.is_imported).length;
  return [
    `${authorities} authoritative concept${authorities === 1 ? '' : 's'}`,
    `${imports} imported concept${imports === 1 ? '' : 's'}`,
    ...summaryTypes
      .filter((lane) => lane.id !== 'business')
      .flatMap((lane) => {
        const kinds = Object.entries(current.counts_by_kind).filter(([kind]) =>
          current.nodes.some((node) => node.kind === kind && node.lane === lane.id),
        );
        return kinds.length
          ? kinds.map(([kind, count]) => {
              const label = kindLabel({ kind });
              return `${count} ${count === 1 ? label : label.endsWith('Entity') ? `${label.slice(0, -1)}ies` : `${label}s`}`;
            })
          : [`0 ${lane.id === 'logical' ? 'Logical concepts' : lane.label}`];
      }),
  ];
});
const measure = ref<HTMLElement | null>(null),
  flow = shallowRef<VueFlowStore | null>(null);
const nodes = shallowRef<Node<ExplorerNodeData>[]>([]);
const edges = shallowRef<Edge<ExplorerEdgeData>[]>([]);
const bands = ref<{ id: string; y: number; height: number }[]>([]);
const world = ref({ width: 1, height: 1 });
const viewport = ref<ViewportTransform>({ x: 0, y: 0, zoom: 1 });
const bandViewport = computed(() => ({
  left: -viewport.value.x / viewport.value.zoom,
  width: Math.max(
    world.value.width,
    (flow.value?.dimensions.value.width ?? 0) / viewport.value.zoom,
  ),
}));
const minimapViewport = computed(() => ({
  x: -viewport.value.x / viewport.value.zoom,
  y: -viewport.value.y / viewport.value.zoom,
  width: (flow.value?.dimensions.value.width ?? 0) / viewport.value.zoom,
  height: (flow.value?.dimensions.value.height ?? 0) / viewport.value.zoom,
}));
const selected = computed(() =>
  presented.value?.nodes.find((node) => node.id === selectedId.value),
);
const nodeTypes = { explorer: markRaw(ExplorerNode) },
  edgeTypes = { explorer: markRaw(ExplorerEdge) };
const elk = new ELK({ workerUrl: elkWorkerUrl });
let visit = 0,
  controller: AbortController | undefined;
let inspectRouteSubject = true;

async function fit() {
  // Fit the complete graph, then align its Business band with the existing canvas gutter.
  const store = flow.value;
  const firstBand = bands.value[0];
  const canvas = store?.vueFlowRef.value?.parentElement;
  if (!store || !firstBand || !canvas) return;
  const current = visit;
  const inset = Number.parseFloat(getComputedStyle(canvas).paddingInlineStart);
  await store.fitBounds({ x: 0, y: 0, ...world.value }, { padding: 0.04 });
  if (current !== visit || store !== flow.value) return;
  const fitted = store.getViewport();
  // Selection leaves this viewport intact; only opening a graph or choosing Fit repositions it.
  await store.setViewport({ ...fitted, y: inset - firstBand.y * fitted.zoom });
}
function select(id: string) {
  // Update emphasis without changing any coordinates or viewport state.
  selectedId.value = id;
  inspecting.value = true;
  if (!graph.value) return;
  const paths =
    id === graph.value.root_id
      ? {
          nodes: new Set(graph.value.nodes.map((node) => node.id)),
          edges: new Set(graph.value.edges.map((edge) => edge.id)),
        }
      : pathsTo(graph.value, id);
  nodes.value = nodes.value.map((node) => ({
    ...node,
    selected: node.id === id,
    data:
      node.data && 'node' in node.data
        ? { ...node.data, dimmed: !paths.nodes.has(node.id) }
        : node.data,
  }));
  edges.value = edges.value.map((edge) => ({
    ...edge,
    data: edge.data ? { ...edge.data, dimmed: !paths.edges.has(edge.id) } : undefined,
  }));
}
async function relayout() {
  // Presentation changes retain facts but invalidate pending worker results.
  if (!presented.value) return;
  const current = ++visit;
  inspecting.value = false;
  try {
    await layout(presented.value, current);
  } catch (caught) {
    if (current === visit)
      error.value = caught instanceof Error ? caught.message : 'Data Explorer layout failed.';
  }
}
function toggleLayer(id: string) {
  const next = new Set(layers.value);
  if (next.has(id)) next.delete(id);
  else next.add(id);
  layers.value = next;
  void relayout();
}
function focusBranch(id: string) {
  focusedBranch.value = id;
  void relayout();
}
async function layoutReference(
  snapshot: ExplorerGraph,
  current: number,
  sizes: Map<string, DOMRect>,
) {
  // ELK partitions preserve semantic depth; stable domain order keeps adoption branches together.
  const contains = new Set(
    snapshot.edges.filter((edge) => edge.relationship === 'column_of').map((edge) => edge.target),
  );
  const depth = (node: ExplorerNodeData['node']) =>
    node.lane === 'business'
      ? Number(node.is_imported)
      : node.lane === 'logical'
        ? 2
        : node.lane === 'physical'
          ? 3 + Number(contains.has(node.id))
          : node.lane === 'product'
            ? 5
            : 6;
  const branchOrder = new Map(
    (graph.value?.nodes ?? [])
      .filter((node) => node.lane === 'business')
      .sort(
        (a, b) =>
          (a.domain ?? '').localeCompare(b.domain ?? '') ||
          (a.context ?? '').localeCompare(b.context ?? '') ||
          a.id.localeCompare(b.id),
      )
      .map((node, index) => [node.id, index]),
  );
  const order = (node: ExplorerNodeData['node']) =>
    Math.min(
      ...(node.branch_ids ?? []).map((id) => branchOrder.get(id) ?? 0),
      branchOrder.get(node.id) ?? Infinity,
    );
  const ordered = [...snapshot.nodes].sort(
    (a, b) =>
      depth(a) - depth(b) ||
      order(a) - order(b) ||
      a.id.localeCompare(b.id, undefined, { numeric: true }),
  );
  const imported = snapshot.edges.filter((edge) => edge.relationship === 'imported_into');
  const collectionCount = new Set(
    snapshot.nodes.filter((node) => node.is_imported).map((node) => node.collection?.id),
  ).size;
  const edgeLabel = (edge: ExplorerGraph['edges'][number]) =>
    edge.relationship === 'imported_into' && imported.length > 1
      ? edge.id === imported[Math.floor(imported.length / 2)].id
        ? `Imported into (${collectionCount} collections)`
        : ''
      : relationshipLabels[edge.relationship];
  const result = await elk.layout<ElkNode>({
    id: 'reference-lineage',
    layoutOptions: {
      'elk.algorithm': 'layered',
      'elk.direction': 'DOWN',
      'elk.edgeRouting': 'ORTHOGONAL',
      'elk.partitioning.activate': 'true',
      'elk.separateConnectedComponents': 'false',
      'elk.layered.considerModelOrder.strategy': 'NODES_AND_EDGES',
      'elk.layered.crossingMinimization.forceNodeModelOrder': 'true',
      'elk.layered.spacing.nodeNodeBetweenLayers': '52',
      'elk.spacing.nodeNode': '40',
      'elk.padding': '[top=16,left=194,bottom=16,right=24]',
    },
    children: ordered.map((node) => {
      const box = sizes.get(node.id);
      return {
        id: node.id,
        width: box?.width ?? 280,
        height: box?.height ?? 100,
        layoutOptions: {
          'elk.partitioning.partition': String(depth(node)),
          'elk.portConstraints': 'FIXED_SIDE',
        },
        ports: [
          { id: `${node.id}:in`, layoutOptions: { 'elk.port.side': 'NORTH' } },
          { id: `${node.id}:out`, layoutOptions: { 'elk.port.side': 'SOUTH' } },
        ],
      };
    }),
    edges: snapshot.edges.map((edge) => ({
      id: edge.id,
      sources: [`${edge.source}:out`],
      targets: [`${edge.target}:in`],
      labels: edgeLabel(edge)
        ? [{ text: edgeLabel(edge), width: edgeLabel(edge).length * 6 + 16, height: 20 }]
        : [],
    })),
  });
  if (current !== visit) return;
  const positions = new Map((result.children ?? []).map((node) => [node.id, node]));
  // Align equal semantic depths after ELK's crossing minimization, including label dummy ranks.
  let nextY = alignSemanticRanks(ordered, snapshot.edges, positions, depth);
  const authority = ordered.find((node) => node.collection && !node.is_imported);
  const adoptions = ordered
    .filter((node) => node.is_imported)
    .map((node) => positions.get(node.id)!);
  if (authority && adoptions.length) {
    const top = positions.get(authority.id)!;
    top.x =
      (Math.min(...adoptions.map((node) => node.x ?? 0)) +
        Math.max(...adoptions.map((node) => (node.x ?? 0) + (node.width ?? 280))) -
        (top.width ?? 280)) /
      2;
  }
  bands.value = lanes
    .filter((lane) => ordered.some((node) => workspaceLane(node) === lane.id))
    .map((lane) => {
      const items = ordered
        .filter((node) => workspaceLane(node) === lane.id)
        .map((node) => positions.get(node.id)!);
      const y = Math.min(...items.map((node) => node.y ?? 0)) - 12;
      return {
        id: lane.id,
        y,
        height: Math.max(...items.map((node) => (node.y ?? 0) + (node.height ?? 100))) - y + 12,
      };
    });
  // Empty lanes remain recognizable without manufacturing graph nodes or counts.
  for (const lane of lanes) {
    if (!layers.value.has(lane.id) || bands.value.some((band) => band.id === lane.id)) continue;
    bands.value.push({ id: lane.id, y: nextY, height: 84 });
    nextY += 108;
  }
  bands.value.sort(
    (a, b) =>
      lanes.findIndex((lane) => lane.id === a.id) - lanes.findIndex((lane) => lane.id === b.id),
  );
  world.value = {
    width: Math.max(
      850,
      result.width ?? 0,
      ...[...positions.values()].map((node) => (node.x ?? 0) + (node.width ?? 280) + 24),
    ),
    height: nextY,
  };
  nodes.value = ordered.map((node) => {
    const position = positions.get(node.id)!;
    return {
      id: node.id,
      type: 'explorer',
      position: { x: position.x ?? 0, y: position.y ?? 0 },
      width: position.width,
      height: position.height,
      draggable: false,
      selectable: false,
      style: { pointerEvents: 'all' },
      data: {
        node,
        dimmed: false,
        vertical: true,
        note: nodeNote(graph.value ?? snapshot, node),
        highlighted: node.id === graph.value?.selected_business_id && node.is_imported,
        select: () => select(node.id),
      },
    };
  });
  edges.value = snapshot.edges.map((edge) => {
    const route = lineageEdgeRoute(edge, edgeLabel(edge), positions);
    const geometry = routedEdgeGeometry([], route.points);
    return {
      id: edge.id,
      source: edge.source,
      target: edge.target,
      type: 'explorer',
      markerEnd: {
        type: MarkerType.ArrowClosed,
        color: edge.relationship === 'imported_into' ? 'var(--status-success)' : undefined,
      },
      selectable: false,
      data: {
        path: geometry.path,
        label: edgeLabel(edge),
        x:
          edge.relationship === 'imported_into' && imported.length > 1
            ? route.points[0].x
            : route.x,
        y: route.y,
        dimmed: false,
        imported: edge.relationship === 'imported_into',
      },
    };
  });
  selectedId.value = '';
  inspecting.value = false;
  await nextTick();
  if (current === visit)
    requestAnimationFrame(() => {
      if (current === visit) void fit();
    });
}
async function layout(snapshot: ExplorerGraph, current: number) {
  // Measure real card dimensions, then let ELK order fan-out and convergence deterministically.
  await nextTick();
  await document.fonts?.ready;
  if (current !== visit) return;
  const sizes = new Map(
    [...(measure.value?.querySelectorAll<HTMLElement>('[data-measure]') ?? [])].map((el) => [
      el.dataset.measure!,
      (el.firstElementChild ?? el).getBoundingClientRect(),
    ]),
  );
  if (props.referenceLineage) return layoutReference(snapshot, current, sizes);
  const ordered = [...snapshot.nodes].sort((a, b) =>
    a.id.localeCompare(b.id, undefined, { numeric: true }),
  );
  // Lay out registered consumption horizontally, retaining shared Use Cases and all incoming paths.
  const consumptionItems = ordered.filter((node) => workspaceLane(node) === 'product');
  const consumption: ElkNode = await elk.layout<ElkNode>({
    id: 'lane:product',
    layoutOptions: {
      'elk.algorithm': 'layered',
      'elk.direction': 'RIGHT',
      'elk.edgeRouting': 'ORTHOGONAL',
      'elk.partitioning.activate': 'true',
      'elk.separateConnectedComponents': 'false',
      'elk.padding': `[top=12,left=${194 + Math.max(0, consumptionItems.filter((node) => node.lane === 'product').length - 1) * 20},bottom=12,right=24]`,
      'elk.layered.spacing.nodeNodeBetweenLayers': '64',
      'elk.spacing.nodeNode': '32',
      'elk.layered.considerModelOrder.strategy': 'NODES_AND_EDGES',
    },
    children: consumptionItems.length
      ? consumptionItems.map((node) => {
          const width = sizes.get(node.id)?.width ?? 238,
            height = sizes.get(node.id)?.height ?? 84;
          const product = node.lane === 'product';
          return {
            id: node.id,
            width,
            height,
            layoutOptions: {
              'elk.portConstraints': 'FIXED_POS',
              'elk.partitioning.partition': product ? '0' : '1',
            },
            ports: [
              {
                id: `${node.id}:in`,
                x: 0,
                y: height / 2,
                layoutOptions: { 'elk.port.side': 'WEST' },
              },
              {
                id: `${node.id}:out`,
                x: width,
                y: height / 2,
                layoutOptions: { 'elk.port.side': 'EAST' },
              },
            ],
          };
        })
      : [{ id: 'empty:product', width: 238, height: 84 }],
    edges: snapshot.edges
      .filter((edge) => edge.relationship === 'consumed_by')
      .map((edge) => ({
        id: edge.id,
        sources: [`${edge.source}:out`],
        targets: [`${edge.target}:in`],
        labels: [{ text: relationshipLabels[edge.relationship], width: 154, height: 20 }],
      })),
  });
  if (current !== visit) return;
  const result: ElkNode = await elk.layout<ElkNode>({
    id: 'explorer',
    layoutOptions: {
      'elk.algorithm': 'layered',
      'elk.direction': 'DOWN',
      'elk.edgeRouting': 'ORTHOGONAL',
      'elk.hierarchyHandling': 'INCLUDE_CHILDREN',
      'elk.partitioning.activate': 'true',
      'elk.separateConnectedComponents': 'false',
      'elk.layered.considerModelOrder.strategy': 'NODES_AND_EDGES',
      'elk.layered.spacing.nodeNodeBetweenLayers': '24',
      'elk.spacing.nodeNode': '40',
      'elk.layered.spacing.edgeNodeBetweenLayers': '8',
      'elk.layered.spacing.edgeEdgeBetweenLayers': '8',
      'elk.spacing.edgeNode': '8',
      'elk.spacing.edgeEdge': '8',
    },
    children: lanes.map((lane, index): ElkNode => {
      const items = ordered.filter((node) => workspaceLane(node) === lane.id);
      if (lane.id === 'product') {
        // The outer layout routes physical implementations to exact entry points in the Consumption band.
        return {
          id: 'lane:product',
          width: consumption.width,
          height: consumption.height,
          layoutOptions: {
            'elk.partitioning.partition': String(index),
            'elk.portConstraints': 'FIXED_POS',
          },
          ports: (consumption.children ?? [])
            .filter((node) => node.id.startsWith('product:'))
            .map((node, entry) => ({
              id: `${node.id}:in`,
              x: (node.x ?? 0) - 32 - entry * 20,
              y: 0,
              layoutOptions: { 'elk.port.side': 'NORTH' },
            })),
        };
      }
      return {
        id: `lane:${lane.id}`,
        layoutOptions: {
          'elk.partitioning.partition': String(index),
          'elk.padding': '[top=12,left=174,bottom=12,right=24]',
          'elk.layered.spacing.nodeNodeBetweenLayers': '24',
        },
        children: items.length
          ? items.map((node) => {
              const width = sizes.get(node.id)?.width ?? 238,
                height = sizes.get(node.id)?.height ?? 84;
              return {
                id: node.id,
                width,
                height,
                layoutOptions: { 'elk.portConstraints': 'FIXED_POS' },
                ports: [
                  {
                    id: `${node.id}:in`,
                    x: width / 2,
                    y: 0,
                    layoutOptions: { 'elk.port.side': 'NORTH' },
                  },
                  {
                    id: `${node.id}:out`,
                    x: width / 2,
                    y: height,
                    layoutOptions: { 'elk.port.side': 'SOUTH' },
                  },
                ],
              };
            })
          : [{ id: `empty:${lane.id}`, width: 238, height: 84 }],
      };
    }),
    edges: [
      ...snapshot.edges
        .filter((edge) => edge.relationship !== 'consumed_by')
        .map((edge) => ({
          id: edge.id,
          sources: [`${edge.source}:out`],
          targets: [`${edge.target}:in`],
          labels: [
            {
              text: relationshipLabels[edge.relationship],
              width: relationshipLabels[edge.relationship].length * 6 + 16,
              height: 20,
            },
          ],
        })),
      ...lanes.slice(1).flatMap((lane, index) =>
        snapshot.nodes.some((node) => workspaceLane(node) === lane.id) &&
        snapshot.nodes.some((node) => workspaceLane(node) === lanes[index].id)
          ? []
          : {
              id: `lane-order:${index}`,
              sources: [`lane:${lanes[index].id}`],
              targets: [`lane:${lane.id}`],
            },
      ),
    ],
  });
  if (current !== visit) return;
  // Compound lanes retain terminal Assets and parent Tables while ELK routes across their boundaries.
  const groups = (result.children ?? []).map((group) =>
    group.id === 'lane:product'
      ? { ...group, children: consumption.children, edges: consumption.edges }
      : group,
  );
  const positioned = new Map(
    groups.flatMap((group) =>
      (group.children ?? []).map(
        (node) =>
          [
            node.id,
            {
              ...node,
              x: (node.x ?? 0) + (group.x ?? 0),
              y: (node.y ?? 0) + (group.y ?? 0),
            },
          ] as const,
      ),
    ),
  );
  bands.value = lanes.map((lane) => {
    const group = groups.find((group) => group.id === `lane:${lane.id}`)!;
    return { id: lane.id, y: group.y ?? 0, height: group.height ?? 124 };
  });
  world.value = { width: Math.max(850, result.width ?? 0), height: result.height ?? 600 };
  nodes.value = ordered.map((node) => {
    const position = positioned.get(node.id)!;
    return {
      id: node.id,
      type: 'explorer',
      position: { x: position.x, y: position.y },
      width: position.width,
      height: position.height,
      draggable: false,
      selectable: false,
      style: { pointerEvents: 'all' },
      data: { node, dimmed: false, select: () => select(node.id) },
    };
  });
  const allEdges = [...(result.edges ?? []), ...groups.flatMap((group) => group.edges ?? [])];
  edges.value = snapshot.edges.map((edge) => {
    const route = allEdges.find((item) => item.id === edge.id);
    const group = groups.find(
      (group) => group.id === route?.container || group.edges?.some((item) => item.id === edge.id),
    );
    const offset = { x: group?.x ?? 0, y: group?.y ?? 0 };
    const sections = route?.sections?.map((section) => ({
      ...section,
      startPoint: { x: section.startPoint.x + offset.x, y: section.startPoint.y + offset.y },
      endPoint: { x: section.endPoint.x + offset.x, y: section.endPoint.y + offset.y },
      bendPoints: section.bendPoints?.map((point) => ({
        x: point.x + offset.x,
        y: point.y + offset.y,
      })),
    }));
    if (edge.relationship === 'included_in' && sections?.length) {
      // Route each physical membership through its own clear corridor to the exact Product version.
      const target = positioned.get(edge.target)!;
      const end = sections[sections.length - 1];
      const center = target.y + (target.height ?? 84) / 2;
      end.bendPoints = [...(end.bendPoints ?? []), end.endPoint, { x: end.endPoint.x, y: center }];
      end.endPoint = { x: target.x, y: center };
    }
    const geometry = routedEdgeGeometry(sections, [
      { x: 0, y: 0 },
      { x: 0, y: 0 },
    ]);
    const label = route?.labels?.[0];
    return {
      id: edge.id,
      source: edge.source,
      target: edge.target,
      type: 'explorer',
      markerEnd: { type: MarkerType.ArrowClosed },
      selectable: false,
      data: {
        path: geometry.path,
        label: relationshipLabels[edge.relationship],
        x:
          label?.x !== undefined
            ? label.x + (label.width ?? 0) / 2 + offset.x
            : geometry.labelPosition.x,
        y:
          label?.y !== undefined
            ? label.y + (label.height ?? 0) / 2 + offset.y
            : geometry.labelPosition.y,
        dimmed: false,
      },
    };
  });
  select(snapshot.root_id);
  await nextTick();
  if (current === visit)
    requestAnimationFrame(() => {
      if (current === visit) void fit();
    });
}
async function load() {
  // Root changes invalidate pending requests and layout before clearing the old inspection state.
  const current = ++visit;
  controller?.abort();
  controller = new AbortController();
  graph.value = null;
  nodes.value = [];
  edges.value = [];
  bands.value = [];
  selectedId.value = '';
  inspecting.value = false;
  error.value = '';
  loading.value = true;
  try {
    const snapshot = await props.adapter(props.rootId, controller.signal, view.value);
    if (current !== visit) return;
    graph.value = snapshot;
    await layout(presented.value ?? snapshot, current);
    if (current === visit && props.referenceLineage && inspectRouteSubject) {
      // The URL may name an imported reference even though lineage starts at its authority.
      const subject = snapshot.selected_business_id;
      if (subject && nodes.value.some((node) => node.id === subject)) {
        select(subject);
        inspectRouteSubject = false;
      }
    }
  } catch (caught) {
    if (current === visit)
      error.value = caught instanceof Error ? caught.message : 'Data Explorer could not be loaded.';
  } finally {
    if (current === visit) loading.value = false;
  }
}
function ready(store: VueFlowStore) {
  // Capture graph controls once; initialization does not initiate another API request.
  flow.value = store;
}
function miniSelect(node: Node) {
  // The compact overview can center the canvas on a card without changing its selection.
  void flow.value?.setCenter(
    node.position.x + Number(node.width) / 2,
    node.position.y + Number(node.height) / 2,
    {
      zoom: viewport.value.zoom,
    },
  );
}
watch(
  () => props.rootId,
  () => {
    inspectRouteSubject = true;
    focusedBranch.value = '';
    layers.value = new Set(lanes.map((lane) => lane.id));
    if (view.value === 'local') void load();
    else view.value = 'local';
  },
  { immediate: true },
);
watch(view, () => {
  focusedBranch.value = '';
  void load();
});
onBeforeUnmount(() => {
  visit++;
  controller?.abort();
  elk.terminateWorker();
});
</script>
<template>
  <section class="data-explorer" aria-labelledby="data-explorer-title">
    <header class="data-explorer__header">
      <div>
        <h2 id="data-explorer-title">Data Explorer</h2>
        <p>
          Follow business meaning through logical models and physical assets to Data Products and
          their registered Use Cases.
        </p>
      </div>
      <button class="button" type="button" :disabled="loading || !!error" @click="fit">
        <MarketplaceIcon name="fit" />Fit to view
      </button>
    </header>
    <p v-if="loading" role="status">Loading Data Explorer…</p>
    <div v-if="error" role="alert">
      <p>{{ error }}</p>
      <button class="button" type="button" @click="load">Retry</button>
    </div>
    <template v-else-if="graph">
      <p v-if="graph.complete === false" role="status">
        Incomplete result. {{ (graph.warnings ?? []).join(' ') }}
      </p>
      <div
        class="data-explorer__workspace"
        :class="{ 'data-explorer__workspace--lineage': referenceLineage }"
        :aria-busy="loading"
      >
        <div class="data-explorer__canvas" aria-label="Data Explorer graph">
          <div v-if="referenceLineage" class="explorer-toolbar">
            <label
              >View
              <select v-model="view" :disabled="loading" aria-label="View">
                <option value="local">Local lineage</option>
                <option value="cross_domain">Cross-domain lineage</option>
              </select>
            </label>
            <fieldset :disabled="loading">
              <legend>Show layers</legend>
              <label v-for="lane in lanes" :key="lane.id">
                <input
                  type="checkbox"
                  :checked="layers.has(lane.id)"
                  @change="toggleLayer(lane.id)"
                />
                {{
                  lane.id === 'product'
                    ? 'Consumption'
                    : lane.id.charAt(0).toUpperCase() + lane.id.slice(1)
                }}
              </label>
            </fieldset>
          </div>
          <div v-if="focusedBranch" class="explorer-focus-context">
            <button type="button" class="button" @click="focusBranch('')">
              Back to cross-domain view
            </button>
            <span>{{ graph.nodes.find((node) => node.id === focusedBranch)?.context }}</span>
          </div>
          <p
            v-if="referenceLineage && !presented?.nodes.length"
            class="explorer-presentation-empty"
            role="status"
          >
            No layers selected. Show a layer to explore the recorded graph.
          </p>
          <p
            v-else-if="
              referenceLineage &&
              view === 'cross_domain' &&
              !graph.nodes.some((node) => node.is_imported)
            "
            class="explorer-empty-adoptions"
            role="status"
          >
            No virtual-reference implementations found.
          </p>
          <VueFlow
            :nodes="nodes"
            :edges="edges"
            :node-types="nodeTypes"
            :edge-types="edgeTypes"
            :nodes-draggable="false"
            :nodes-connectable="false"
            :edges-updatable="false"
            :elements-selectable="false"
            :delete-key-code="null"
            :min-zoom="0.1"
            :max-zoom="2"
            :zoom-on-double-click="false"
            @init="ready"
            @viewport-change="viewport = $event"
          >
            <template #zoom-pane
              ><div
                v-for="band in bands"
                :key="band.id"
                class="explorer-band"
                :class="`explorer-tone--${band.id}`"
                :style="{
                  top: `${band.y}px`,
                  left: `${bandViewport.left}px`,
                  width: `${bandViewport.width}px`,
                  height: `${band.height}px`,
                }"
              >
                <strong>{{ lanes.find((lane) => lane.id === band.id)?.label }}</strong>
              </div></template
            >
          </VueFlow>
          <div class="explorer-controls">
            <button type="button" aria-label="Zoom out" @click="flow?.zoomOut()">
              <MarketplaceIcon name="zoom-out" /></button
            ><output aria-label="Current zoom">{{ Math.round(viewport.zoom * 100) }}%</output
            ><button type="button" aria-label="Zoom in" @click="flow?.zoomIn()">
              <MarketplaceIcon name="zoom-in" />
            </button>
            <svg
              class="explorer-minimap"
              :viewBox="`0 0 ${world.width} ${world.height}`"
              aria-label="Graph minimap"
              role="group"
            >
              <rect
                v-for="band in bands"
                :key="band.id"
                :y="band.y"
                :width="world.width"
                :height="band.height"
                :class="`explorer-tone--${band.id}`"
                class="explorer-minimap__band"
              />
              <rect
                v-for="node in nodes"
                :key="node.id"
                :x="node.position.x"
                :y="node.position.y"
                :width="Number(node.width)"
                :height="Number(node.height)"
                tabindex="0"
                role="button"
                :aria-label="`Center on ${node.data?.node.name ?? node.id}`"
                @click="miniSelect(node)"
                @keydown.enter.prevent="miniSelect(node)"
                @keydown.space.prevent="miniSelect(node)"
              />
              <rect
                class="explorer-minimap__viewport"
                :x="minimapViewport.x"
                :y="minimapViewport.y"
                :width="minimapViewport.width"
                :height="minimapViewport.height"
              />
            </svg>
          </div>
          <div v-if="referenceLineage" class="explorer-legend" aria-label="Graph legend">
            <span v-for="lane in lanes" :key="lane.id" :class="`explorer-tone--${lane.id}`"
              ><i />{{
                lane.id === 'product'
                  ? 'Consumption'
                  : lane.id.charAt(0).toUpperCase() + lane.id.slice(1)
              }}</span
            >
            <span class="explorer-legend__import">⇢ Imported into</span>
            <span>— Recorded mapping / containment / consumption</span>
          </div>
          <div
            v-if="referenceLineage && selected && inspecting"
            class="explorer-inspection-overlay"
          >
            <button
              type="button"
              class="button button-secondary explorer-inspection-overlay__close"
              aria-label="Close node details"
              @click="inspecting = false"
            >
              Close
            </button>
            <div class="explorer-inspection-overlay__content">
              <ExplorerInspector :graph="presented!" :node="selected" />
              <button
                v-for="branch in view === 'cross_domain' ? (selected.branch_ids ?? []) : []"
                :key="branch"
                type="button"
                class="button"
                @click="focusBranch(branch)"
              >
                Focus branch: {{ graph.nodes.find((node) => node.id === branch)?.context }}
              </button>
            </div>
          </div>
        </div>
        <ExplorerInspector v-if="!referenceLineage && selected" :graph="graph" :node="selected" />
      </div>
      <p class="data-explorer__summary">
        <span v-for="count in summary" :key="count">{{ count }}</span>
      </p>
    </template>
    <div ref="measure" class="explorer-measure" aria-hidden="true" inert>
      <div v-for="node in graph?.nodes" :key="node.id" :data-measure="node.id">
        <ExplorerCard
          :node="node"
          :note="referenceLineage && graph ? nodeNote(graph, node) : undefined"
          measuring
        />
      </div>
    </div>
  </section>
</template>
<style>
@import '@vue-flow/core/dist/style.css';
@import '@vue-flow/core/dist/theme-default.css';
/* These semantic colors reuse the existing Marketplace registry tokens in both themes. */
.explorer-tone--business {
  --explorer-color: var(--status-success);
  --explorer-background: var(--status-success-bg);
}
.explorer-tone--logical {
  --explorer-color: var(--entity-logical-data-model-color);
  --explorer-background: var(--entity-logical-data-model-background);
}
.explorer-tone--physical {
  --explorer-color: var(--entity-data-asset-color);
  --explorer-background: var(--entity-data-asset-background);
}
.explorer-tone--product {
  --explorer-color: var(--entity-data-product-color);
  --explorer-background: var(--entity-data-product-background);
}
.explorer-tone--use_case {
  --explorer-color: var(--entity-use-case-color);
  --explorer-background: var(--entity-use-case-background);
}
.explorer-dimmed {
  opacity: var(--disabled-opacity);
}
</style>
<style scoped>
.data-explorer {
  min-width: 0;
}
.data-explorer__header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
  margin: var(--space-4) 0;
}
.data-explorer__header h2 {
  margin: 0 0 var(--space-2);
  font-size: var(--font-size-section-title);
}
.data-explorer__header p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.data-explorer__workspace {
  display: grid;
  grid-template-columns: minmax(0, 3fr) minmax(260px, 1fr);
  align-items: start;
  gap: var(--space-3);
}
.data-explorer__workspace--lineage {
  display: block;
}
.data-explorer__workspace--lineage .data-explorer__canvas {
  display: flex;
  flex-direction: column;
  height: max(var(--relationship-workspace-max-height), 38rem);
}
.data-explorer__workspace--lineage :deep(.vue-flow) {
  flex: 1;
  min-height: 0;
}
.explorer-toolbar {
  z-index: 1;
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3) 0;
  font-size: var(--font-size-caption);
}
.explorer-toolbar > label {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.explorer-toolbar select {
  min-height: var(--space-8);
  padding-inline: var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
}
.explorer-toolbar fieldset {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  padding: var(--space-1) var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.explorer-toolbar fieldset label {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
}
.explorer-toolbar input {
  accent-color: var(--status-success);
}
.explorer-toolbar legend {
  color: var(--fg-secondary);
}
.explorer-legend {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-2) var(--space-4);
  padding: var(--space-3);
  padding-left: calc(var(--space-9) * 6);
  border-top: var(--border-width) solid var(--border-subtle);
  font-size: var(--font-size-badge);
  color: var(--fg-secondary);
}
.explorer-legend span {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
}
.explorer-legend i {
  width: var(--space-2);
  height: var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--explorer-color);
}
.explorer-legend__import {
  color: var(--status-success);
}
.explorer-inspection-overlay {
  position: absolute;
  z-index: 5;
  top: var(--space-10);
  right: var(--space-3);
  display: flex;
  flex-direction: column;
  width: min(22rem, calc(100% - var(--space-6)));
  max-height: calc(100% - var(--space-10) * 2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);
}
.explorer-inspection-overlay__close {
  flex: none;
  align-self: flex-end;
  min-height: var(--space-7);
  margin: var(--space-3) var(--space-3) var(--space-2);
  padding: var(--space-1) var(--space-3);
}
.explorer-inspection-overlay__content {
  display: grid;
  justify-items: start;
  gap: var(--space-3);
  min-height: 0;
  padding: var(--space-1) var(--space-4) var(--space-4);
  overflow: auto;
  border-end-start-radius: inherit;
  border-end-end-radius: inherit;
}
.explorer-inspection-overlay__content :deep(.explorer-inspector) {
  justify-self: stretch;
  padding: 0;
  border: 0;
}
.explorer-inspection-overlay__content :deep(.explorer-inspector__body) {
  overflow: visible;
}
.explorer-focus-context {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
  font-size: var(--font-size-caption);
}
.explorer-empty-adoptions,
.explorer-presentation-empty {
  margin: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
@media (max-width: 600px) {
  .explorer-legend {
    padding-left: var(--space-3);
    padding-bottom: var(--space-10);
  }
}
.data-explorer__canvas {
  position: relative;
  height: var(--relationship-workspace-max-height);
  min-width: 0;
  /* Keep every lane inset from the workspace border, including while panning and zooming. */
  padding-inline: var(--space-3);
  overflow: hidden;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.data-explorer__canvas :deep(.vue-flow) {
  /* The inset can briefly consume the available width during a responsive resize. */
  min-width: 1px;
}
.explorer-band {
  position: absolute;
  left: 0;
  z-index: -1;
  border-radius: var(--radius-sm);
  background: var(--explorer-background);
  pointer-events: none;
}
.explorer-band strong {
  display: block;
  width: 150px;
  padding: var(--space-4);
  color: var(--explorer-color);
  font-size: var(--font-size-small);
}
.explorer-controls {
  position: absolute;
  bottom: var(--space-3);
  left: var(--space-3);
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-1);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
}
.explorer-controls button {
  display: flex;
  align-items: center;
  justify-content: center;
  width: var(--space-6);
  height: var(--space-6);
  padding: var(--space-1);
  border: 0;
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-primary);
  cursor: pointer;
}
.explorer-controls button:hover {
  background: var(--bg-hover);
}
.explorer-controls svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.explorer-controls output {
  min-width: var(--space-7);
  text-align: center;
  font-size: var(--font-size-caption);
}
.explorer-controls .explorer-minimap {
  width: 96px;
  height: 48px;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
}
.explorer-minimap rect {
  fill: var(--fg-secondary);
  cursor: pointer;
}
.explorer-minimap .explorer-minimap__band {
  fill: var(--explorer-background);
  cursor: default;
}
.explorer-minimap .explorer-minimap__viewport {
  fill: none;
  stroke: var(--fg-primary);
  stroke-width: 3;
  pointer-events: none;
}
.data-explorer__summary {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-4);
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  font-size: var(--font-size-small);
}
.explorer-measure {
  position: fixed;
  top: 0;
  left: 0;
  width: 0;
  height: 0;
  overflow: hidden;
  visibility: hidden;
}
.data-explorer :deep(.vue-flow__node) {
  border: 0;
  background: transparent;
}
.data-explorer :deep(.vue-flow__edge-path) {
  stroke: var(--fg-secondary);
  stroke-width: 1.5;
}
.data-explorer :deep(.vue-flow__handle) {
  visibility: hidden;
}
@media (min-width: 1001px) {
  .data-explorer__workspace > :deep(.explorer-inspector) {
    max-height: var(--relationship-workspace-max-height);
    overflow: auto;
  }
}
@media (max-width: 1000px) {
  .data-explorer__workspace {
    grid-template-columns: minmax(0, 1fr);
  }
  .data-explorer__canvas {
    height: 480px;
  }
}
@media (max-width: 600px) {
  .data-explorer__header {
    align-items: start;
    flex-direction: column;
  }
}
</style>

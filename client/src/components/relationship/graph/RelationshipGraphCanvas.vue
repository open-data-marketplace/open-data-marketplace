<script setup lang="ts">
import { drag } from 'd3-drag';
import {
  forceCollide,
  forceLink,
  forceManyBody,
  forceSimulation,
  forceX,
  forceY,
  type Simulation,
  type SimulationLinkDatum,
  type SimulationNodeDatum,
} from 'd3-force';
import { select, type Selection } from 'd3-selection';
import { zoom, zoomIdentity, type ZoomBehavior, type ZoomTransform } from 'd3-zoom';
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { entitySvgPaths } from '../../shared/entitySvg';
import { entityVisual, entityVisualTokens } from '../../shared/entityVisuals';
import type { DisplayNode, DisplaySegment, GraphDisplay, PredicateHub } from './graphModel';
import { measureText, wrapLabel } from './textLayout';

const props = defineProps<{
  display: GraphDisplay;
  mode: 'glossary_model' | 'term_neighborhood';
  selectedTermId: number | null;
  matchedTermIds: ReadonlySet<number>;
}>();
const emit = defineEmits<{ select: [termId: number | null] }>();

interface SimNode extends SimulationNodeDatum {
  key: string;
  kind: 'term' | 'hub';
  width: number;
  height: number;
  lines: string[];
  term?: DisplayNode;
  hub?: PredicateHub;
}
interface SimLink extends SimulationLinkDatum<SimNode> {
  segment: DisplaySegment;
}
interface PredicateLabel {
  key: string;
  text: string;
  width: number;
  criticality?: boolean;
  position: () => [number, number];
}

const MAX_LABEL_WIDTH = 168;
const ICON_BLOCK = 30;
const PREDICATE_HEIGHT = 20;
const MINIMAP = { width: 160, height: 110 };
const uid = Math.random().toString(36).slice(2, 8);
const badgeGlyph = { more: '+', complete: '✓', loading: '…', failed: '!' } as const;

const container = ref<HTMLDivElement | null>(null);
const graphSvg = ref<SVGSVGElement | null>(null);
const minimapSvg = ref<SVGSVGElement | null>(null);

let simulation: Simulation<SimNode, SimLink> | null = null;
let zoomBehavior: ZoomBehavior<SVGSVGElement, unknown> | null = null;
let transform: ZoomTransform = zoomIdentity;
let simNodes: SimNode[] = [];
let simLinks: SimLink[] = [];
let labels: PredicateLabel[] = [];
let viewport: Selection<SVGGElement, unknown, null, undefined>;
let edgeLayer: Selection<SVGGElement, unknown, null, undefined>;
let predicateLayer: Selection<SVGGElement, unknown, null, undefined>;
let nodeLayer: Selection<SVGGElement, unknown, null, undefined>;
let resizeObserver: ResizeObserver | null = null;
let fitted = false;
// Automatic views follow tab/viewport resizing until the reader pans, zooms or focuses a term.
let automaticView: 'readable' | 'overview' | null = 'readable';
const positions = new Map<string, { x: number; y: number }>();

const reducedMotion = () =>
  typeof window.matchMedia === 'function' &&
  window.matchMedia('(prefers-reduced-motion: reduce)').matches;

const size = () => ({
  width: container.value?.clientWidth || 800,
  height: container.value?.clientHeight || 640,
});
const hasArea = () =>
  !!container.value && container.value.clientWidth > 0 && container.value.clientHeight > 0;

function toSimNodes(display: GraphDisplay): SimNode[] {
  const terms = display.nodes.map((term): SimNode => {
    const wrapped = wrapLabel(term.label, MAX_LABEL_WIDTH);
    const known = positions.get(term.key);
    return {
      key: term.key,
      kind: 'term',
      term,
      lines: wrapped.lines,
      width: ICON_BLOCK + wrapped.width + 26,
      height: wrapped.lines.length > 1 ? 50 : 38,
      x: known?.x,
      y: known?.y,
      ...(term.isRoot && !known ? { fx: 0, fy: 0, x: 0, y: 0 } : {}),
    };
  });
  const hubs = display.hubs.map((hub): SimNode => {
    const known = positions.get(hub.key);
    return {
      key: hub.key,
      kind: 'hub',
      hub,
      lines: [],
      width: 8,
      height: 8,
      x: known?.x,
      y: known?.y,
    };
  });
  const all = [...terms, ...hubs];
  const byKey = new Map(all.map((node) => [node.key, node]));
  // Place newcomers beside an already-positioned neighbour so expansions do not jump.
  for (const segment of display.segments) {
    const a = byKey.get(segment.sourceKey);
    const b = byKey.get(segment.targetKey);
    if (!a || !b) continue;
    for (const [fresh, anchor] of [
      [a, b],
      [b, a],
    ] as const) {
      if (fresh.x === undefined && anchor.x !== undefined && anchor.y !== undefined) {
        const angle =
          (fresh.key.length * 2.4 + (fresh.key.charCodeAt(fresh.key.length - 1) || 0)) %
          (Math.PI * 2);
        fresh.x = anchor.x + Math.cos(angle) * 120;
        fresh.y = anchor.y + Math.sin(angle) * 120;
      }
    }
  }
  return all;
}

// Point where the line from the node centre towards (tx, ty) leaves its rectangle.
function clip(node: SimNode, tx: number, ty: number): [number, number] {
  const x = node.x ?? 0;
  const y = node.y ?? 0;
  if (node.kind === 'hub') return [x, y];
  const dx = tx - x;
  const dy = ty - y;
  if (dx === 0 && dy === 0) return [x, y];
  const scale = Math.min(
    dx === 0 ? Infinity : node.width / 2 / Math.abs(dx),
    dy === 0 ? Infinity : node.height / 2 / Math.abs(dy),
  );
  return [x + dx * scale, y + dy * scale];
}

function linkPath(link: SimLink): string {
  const source = link.source as SimNode;
  const target = link.target as SimNode;
  if (source === target) {
    const x = source.x ?? 0;
    const top = (source.y ?? 0) - source.height / 2;
    return `M${x - 12},${top} C${x - 30},${top - 34} ${x + 30},${top - 34} ${x + 12},${top - 2}`;
  }
  const [x1, y1] = clip(source, target.x ?? 0, target.y ?? 0);
  const [x2, y2] = clip(target, source.x ?? 0, source.y ?? 0);
  return `M${x1},${y1} L${x2},${y2}`;
}

function isActive(segment: DisplaySegment): boolean {
  if (props.selectedTermId === null) return false;
  const key = `term:${props.selectedTermId}`;
  return segment.sourceKey === key || segment.targetKey === key;
}

function tick() {
  edgeLayer.selectAll<SVGPathElement, SimLink>('path.graph-edge').attr('d', linkPath);
  nodeLayer
    .selectAll<SVGGElement, SimNode>('g.graph-item')
    .attr('transform', (node) => `translate(${node.x ?? 0},${node.y ?? 0})`);
  predicateLayer
    .selectAll<SVGGElement, PredicateLabel>('g.graph-predicate')
    .attr('transform', (label) => {
      const [x, y] = label.position();
      return `translate(${x},${y})`;
    });
  for (const node of simNodes) positions.set(node.key, { x: node.x ?? 0, y: node.y ?? 0 });
  drawMinimap();
}

function applyStyles() {
  nodeLayer
    .selectAll<SVGGElement, SimNode>('g.graph-node')
    .classed('is-selected', (node) => node.term?.termId === props.selectedTermId)
    .classed('is-match', (node) => props.matchedTermIds.has(node.term?.termId ?? -1));
  edgeLayer
    .selectAll<SVGPathElement, SimLink>('path.graph-edge')
    .classed('is-active', (link) => isActive(link.segment))
    .classed('is-critical', (link) => link.segment.criticality === true)
    .attr('marker-end', (link) =>
      link.segment.arrow
        ? `url(#arrow-${link.segment.criticality ? 'critical' : isActive(link.segment) ? 'active' : 'default'}-${uid})`
        : null,
    );
}

// Synthetic predicate hubs have no concept, so callers use this only for term nodes.
const conceptKind = (node: SimNode) => node.term!.conceptKind;

function renderNode(group: Selection<SVGGElement, SimNode, SVGGElement, unknown>) {
  group.append('title');
  group.append('rect').attr('class', 'graph-node__box');
  group.append('rect').attr('class', 'graph-node__icon-block');
  group.append('svg').attr('class', 'icon graph-node__icon').attr('viewBox', '0 0 24 24');
  group.append('text').attr('class', 'graph-node__label');
  group
    .append('g')
    .attr('class', 'graph-node__badge')
    .call((badge) => {
      badge.append('circle').attr('r', 9);
      badge.append('text').attr('class', 'graph-node__badge-text');
    });
}

function updateNode(group: Selection<SVGGElement, SimNode, SVGGElement, unknown>) {
  // The graph uses the same published concept identity and theme tokens as its detail page.
  group
    .attr('data-term-id', (node) => node.term?.termId ?? null)
    .style('--graph-entity-color', (node) => entityVisualTokens(conceptKind(node)).color)
    .style('--graph-entity-background', (node) => entityVisualTokens(conceptKind(node)).background);
  group.select('title').text((node) => {
    const term = node.term;
    return term
      ? `${term.label} (${entityVisual(term.conceptKind).label}, ${term.glossaryName})${term.isRoot ? ' – current concept' : ''}${term.isExternalContext ? ' – external context' : ''}`
      : '';
  });
  group
    .select<SVGRectElement>('rect.graph-node__box')
    .attr('x', (node) => -node.width / 2)
    .attr('y', (node) => -node.height / 2)
    .attr('width', (node) => node.width)
    .attr('height', (node) => node.height)
    .attr('rx', 8);
  group
    .select<SVGRectElement>('rect.graph-node__icon-block')
    .attr('x', (node) => -node.width / 2 + 5)
    .attr('y', (node) => -node.height / 2 + 5)
    .attr('width', ICON_BLOCK - 6)
    .attr('height', (node) => node.height - 10)
    .attr('rx', 5);
  group
    .select<SVGSVGElement>('svg.graph-node__icon')
    .attr('data-entity-type', conceptKind)
    .attr('data-entity-icon', (node) => entityVisual(conceptKind(node)).icon)
    // Only the shared registry supplies the cached SVG paths.
    .html((node) => entitySvgPaths(conceptKind(node)))
    .attr('x', (node) => -node.width / 2 + 5 + (ICON_BLOCK - 6) / 2 - 8)
    .attr('y', -8)
    .attr('width', 16)
    .attr('height', 16);
  group.select<SVGTextElement>('text.graph-node__label').each(function (node) {
    const text = select(this);
    text.selectAll('tspan').remove();
    const lineHeight = 15;
    const first = -((node.lines.length - 1) * lineHeight) / 2;
    node.lines.forEach((line, index) => {
      text
        .append('tspan')
        .attr('x', -node.width / 2 + ICON_BLOCK + 8)
        .attr('y', first + index * lineHeight)
        .attr('dominant-baseline', 'central')
        .text(line);
    });
  });
  group
    .select<SVGGElement>('g.graph-node__badge')
    .attr(
      'class',
      (node) => `graph-node__badge graph-node__badge--${node.term?.expansion ?? 'complete'}`,
    )
    .attr('transform', (node) => `translate(${node.width / 2 - 4},${-node.height / 2 + 2})`)
    .select('text')
    .attr('dominant-baseline', 'central')
    .text((node) => badgeGlyph[node.term?.expansion ?? 'complete']);
}

function renderHub(group: Selection<SVGGElement, SimNode, SVGGElement, unknown>) {
  group.append('circle').attr('class', 'graph-hub').attr('r', 4);
}

function render() {
  if (!graphSvg.value) return;
  const nodeData = simNodes;
  nodeLayer
    .selectAll<SVGGElement, SimNode>('g.graph-item')
    .data(nodeData, (node) => node.key)
    .join((enter) => {
      const slot = enter.append('g').attr('class', 'graph-item');
      slot.each(function (node) {
        const group = select(this) as unknown as Selection<
          SVGGElement,
          SimNode,
          SVGGElement,
          unknown
        >;
        if (node.kind === 'term') renderNode(group);
        else renderHub(group);
      });
      return slot;
    })
    .each(function (node) {
      const group = select(this) as unknown as Selection<
        SVGGElement,
        SimNode,
        SVGGElement,
        unknown
      >;
      group.attr(
        'class',
        `graph-item ${node.kind === 'term' ? 'graph-node' : 'graph-hub-slot'}${node.term?.isRoot ? ' graph-node--root' : ''}${node.term?.isExternalContext ? ' graph-node--external' : ''}`,
      );
      if (node.kind === 'term') updateNode(group);
    })
    .call((selection) => {
      selection.filter((node) => node.kind === 'term').call(bindInteractions);
    });

  edgeLayer
    .selectAll<SVGPathElement, SimLink>('path.graph-edge')
    .data(simLinks, (link) => link.segment.key)
    .join('path')
    .attr('class', 'graph-edge')
    .attr('fill', 'none');

  predicateLayer
    .selectAll<SVGGElement, PredicateLabel>('g.graph-predicate')
    .data(labels, (label) => label.key)
    .join((enter) => {
      const group = enter.append('g').attr('class', 'graph-predicate');
      group.append('rect');
      group.append('text');
      return group;
    })
    .each(function (label) {
      const group = select(this);
      group
        .classed('graph-predicate--critical', label.criticality === true)
        .classed('graph-predicate--neutral', label.criticality === false);
      group
        .select('rect')
        .attr('x', -label.width / 2)
        .attr('y', -PREDICATE_HEIGHT / 2)
        .attr('width', label.width)
        .attr('height', PREDICATE_HEIGHT)
        .attr('rx', label.criticality === undefined ? 4 : PREDICATE_HEIGHT / 2);
      group.select('text').attr('dominant-baseline', 'central').text(label.text);
    });
  applyStyles();
}

const dragBehavior = drag<SVGGElement, SimNode>()
  .on('start', (event, node) => {
    if (!event.active) simulation?.alphaTarget(0.25).restart();
    node.fx = node.x;
    node.fy = node.y;
  })
  .on('drag', (event, node) => {
    node.fx = event.x;
    node.fy = event.y;
  })
  .on('end', (event, node) => {
    if (!event.active) simulation?.alphaTarget(0);
    if (!node.term?.isRoot) {
      node.fx = null;
      node.fy = null;
    }
  });

function bindInteractions(selection: Selection<SVGGElement, SimNode, SVGGElement, unknown>) {
  selection
    .on('click', (event: MouseEvent, node) => {
      event.stopPropagation();
      emit('select', node.term?.termId ?? null);
    })
    .call(dragBehavior);
}

function buildSimulation() {
  simulation?.stop();
  const byKey = new Map(simNodes.map((node) => [node.key, node]));
  simLinks = props.display.segments
    .filter((segment) => byKey.has(segment.sourceKey) && byKey.has(segment.targetKey))
    .map((segment) => ({ segment, source: segment.sourceKey, target: segment.targetKey }));

  const hubPosition = (hub: SimNode): [number, number] => [hub.x ?? 0, hub.y ?? 0];
  // Relationship names reserve the full caption width so larger readable labels stay inside their surface.
  labels = [
    ...props.display.hubs.map((hub) => ({
      key: hub.key,
      text: hub.label,
      width: measureText(hub.label) + 14,
      position: () => hubPosition(byKey.get(hub.key) as SimNode),
    })),
    ...simLinks
      .filter((link) => link.segment.label)
      .flatMap(({ segment }) => {
        const text = segment.label ?? '';
        const width = measureText(text) + 14;
        const source = byKey.get(segment.sourceKey)!;
        const target = byKey.get(segment.targetKey)!;
        const position = (): [number, number] => {
          if (source === target) return [source.x ?? 0, (source.y ?? 0) - source.height / 2 - 30];
          const [sx, sy] = clip(source, target.x ?? 0, target.y ?? 0);
          const [tx, ty] = clip(target, source.x ?? 0, source.y ?? 0);
          return [(sx + tx) / 2, (sy + ty) / 2];
        };
        if (segment.criticality === undefined) return [{ key: segment.key, text, width, position }];

        // Keep the status next to its predicate and centered together on their own arrow.
        const status = segment.criticality ? 'Critical' : 'Not designated critical';
        const statusWidth = measureText(status) + 14;
        return [
          {
            key: segment.key,
            text,
            width,
            position: (): [number, number] => {
              const [x, y] = position();
              return [x - (statusWidth + 4) / 2, y];
            },
          },
          {
            key: `${segment.key}:status`,
            text: status,
            width: statusWidth,
            criticality: segment.criticality,
            position: (): [number, number] => {
              const [x, y] = position();
              return [x + (width + 4) / 2, y];
            },
          },
        ];
      }),
  ];

  // Wide, shallow desktop workspaces spread terms horizontally rather than fitting a tall cluster into tiny text.
  const { width, height } = size();
  const aspect = Math.max(1, Math.min(4, width / height));
  simulation = forceSimulation<SimNode>(simNodes)
    .force(
      'link',
      forceLink<SimNode, SimLink>(simLinks)
        .id((node) => node.key)
        .distance((link) =>
          (link.target as SimNode | string) === (link.source as SimNode | string)
            ? 1
            : link.segment.sourceKey.startsWith('hub:') || link.segment.targetKey.startsWith('hub:')
              ? 110
              : 230,
        )
        .strength(0.5),
    )
    .force(
      'charge',
      forceManyBody<SimNode>().strength((node) => (node.kind === 'hub' ? -60 : -700)),
    )
    .force(
      'collide',
      forceCollide<SimNode>((node) => (node.kind === 'hub' ? 10 : node.width / 2 + 14)),
    )
    .force('x', forceX<SimNode>(0).strength(0.03 / aspect))
    .force('y', forceY<SimNode>(0).strength(0.04 * aspect * aspect))
    .on('tick', tick);
}

function layout() {
  simNodes = toSimNodes(props.display);
  buildSimulation();
  render();
  if (!simulation) return;
  if (reducedMotion() || !fitted) {
    simulation.alpha(1).stop();
    simulation.tick(260);
    tick();
    if (!fitted) readableView();
    fitted = true;
    if (!reducedMotion()) simulation.alpha(0.1).restart();
  } else {
    simulation.alpha(0.7).restart();
  }
}

function bounds() {
  const xs = simNodes.flatMap((node) => [
    (node.x ?? 0) - node.width / 2,
    (node.x ?? 0) + node.width / 2,
  ]);
  const ys = simNodes.flatMap((node) => [
    (node.y ?? 0) - node.height / 2,
    (node.y ?? 0) + node.height / 2,
  ]);
  if (!xs.length) return { x0: -100, y0: -60, x1: 100, y1: 60 };
  return { x0: Math.min(...xs), y0: Math.min(...ys), x1: Math.max(...xs), y1: Math.max(...ys) };
}

function setTransform(next: ZoomTransform) {
  if (!graphSvg.value || !zoomBehavior) return;
  select(graphSvg.value).call(zoomBehavior.transform, next);
}

// Fit all is an explicit overview; the default instead preserves full-size term labels.
function frameGraph(view: 'readable' | 'overview') {
  automaticView = view;
  const { width, height } = size();
  const box = bounds();
  const padding = 48;
  const scale = Math.min(
    1.4,
    (width - padding * 2) / Math.max(1, box.x1 - box.x0),
    (height - padding * 2) / Math.max(1, box.y1 - box.y0),
  );
  const fitScale = Math.max(Number.EPSILON, scale);
  const k = view === 'readable' ? Math.max(1, fitScale) : fitScale;
  zoomBehavior?.scaleExtent([Math.min(0.2, fitScale), 3]);
  // A clipped network opens around a real term, rather than potentially empty space between clusters.
  const focus =
    simNodes.find((node) => node.term?.termId === props.selectedTermId) ??
    simNodes.find((node) => node.term?.isRoot) ??
    simNodes.find((node) => node.kind === 'term');
  const centre =
    view === 'readable' && fitScale < 1 && focus
      ? { x: focus.x ?? 0, y: focus.y ?? 0 }
      : { x: (box.x0 + box.x1) / 2, y: (box.y0 + box.y1) / 2 };
  setTransform(
    zoomIdentity.translate(width / 2 - centre.x * k, height / 2 - centre.y * k).scale(k),
  );
}

// Readers can return to readable labels after using Fit all to inspect the whole network.
function readableView() {
  frameGraph('readable');
}

// Overview mode keeps the complete network inside the canvas, including after a resize.
function fit() {
  frameGraph('overview');
}

function zoomBy(factor: number) {
  if (!graphSvg.value || !zoomBehavior) return;
  automaticView = null;
  const { width, height } = size();
  const k = Math.min(3, Math.max(zoomBehavior.scaleExtent()[0], transform.k * factor));
  const centre = transform.invert([width / 2, height / 2]);
  setTransform(
    zoomIdentity.translate(width / 2 - centre[0] * k, height / 2 - centre[1] * k).scale(k),
  );
}

function focusNode(termId: number) {
  const node = simNodes.find((candidate) => candidate.term?.termId === termId);
  if (!node) return;
  automaticView = null;
  const { width, height } = size();
  const k = Math.max(transform.k, 1);
  setTransform(
    zoomIdentity.translate(width / 2 - (node.x ?? 0) * k, height / 2 - (node.y ?? 0) * k).scale(k),
  );
}

function drawMinimap() {
  if (!minimapSvg.value) return;
  const box = bounds();
  const { width, height } = size();
  const pad = 40;
  const worldWidth = box.x1 - box.x0 + pad * 2;
  const worldHeight = box.y1 - box.y0 + pad * 2;
  const scale = Math.min(MINIMAP.width / worldWidth, MINIMAP.height / worldHeight);
  const ox = (MINIMAP.width - worldWidth * scale) / 2 - (box.x0 - pad) * scale;
  const oy = (MINIMAP.height - worldHeight * scale) / 2 - (box.y0 - pad) * scale;
  const root = select(minimapSvg.value);
  root
    .selectAll<SVGRectElement, SimNode>('rect.minimap-node')
    .data(
      simNodes.filter((node) => node.kind === 'term'),
      (node) => node.key,
    )
    .join('rect')
    .attr('class', (node) => `minimap-node${node.term?.isRoot ? ' minimap-node--root' : ''}`)
    .style('fill', (node) => entityVisualTokens(conceptKind(node)).color)
    .attr('x', (node) => ox + ((node.x ?? 0) - node.width / 2) * scale)
    .attr('y', (node) => oy + ((node.y ?? 0) - node.height / 2) * scale)
    .attr('width', (node) => Math.max(3, node.width * scale))
    .attr('height', (node) => Math.max(2, node.height * scale));
  const topLeft = transform.invert([0, 0]);
  const bottomRight = transform.invert([width, height]);
  root
    .selectAll('rect.minimap-viewport')
    .data([null])
    .join('rect')
    .attr('class', 'minimap-viewport')
    .attr('x', ox + topLeft[0] * scale)
    .attr('y', oy + topLeft[1] * scale)
    .attr('width', (bottomRight[0] - topLeft[0]) * scale)
    .attr('height', (bottomRight[1] - topLeft[1]) * scale);
  minimapMapping = { ox, oy, scale };
}
let minimapMapping = { ox: 0, oy: 0, scale: 1 };

function onMinimapClick(event: MouseEvent) {
  const rect = minimapSvg.value?.getBoundingClientRect();
  if (!rect) return;
  automaticView = null;
  const x = (event.clientX - rect.left - minimapMapping.ox) / minimapMapping.scale;
  const y = (event.clientY - rect.top - minimapMapping.oy) / minimapMapping.scale;
  const { width, height } = size();
  setTransform(
    zoomIdentity
      .translate(width / 2 - x * transform.k, height / 2 - y * transform.k)
      .scale(transform.k),
  );
}

onMounted(() => {
  if (!graphSvg.value) return;
  const svg = select(graphSvg.value);
  const defs = svg.append('defs');
  for (const kind of ['default', 'active', 'critical']) {
    defs
      .append('marker')
      .attr('id', `arrow-${kind}-${uid}`)
      .attr('viewBox', '0 0 10 10')
      .attr('refX', 9)
      .attr('refY', 5)
      .attr('markerWidth', 8)
      .attr('markerHeight', 8)
      .attr('orient', 'auto-start-reverse')
      .append('path')
      .attr('d', 'M0,0 L10,5 L0,10 z')
      .attr('class', `graph-arrow graph-arrow--${kind}`);
  }
  viewport = svg.append('g').attr('class', 'graph-viewport');
  edgeLayer = viewport.append('g').attr('class', 'graph-edges');
  predicateLayer = viewport.append('g').attr('class', 'graph-predicates');
  nodeLayer = viewport.append('g').attr('class', 'graph-nodes');

  zoomBehavior = zoom<SVGSVGElement, unknown>()
    .scaleExtent([0.2, 3])
    .extent(() => {
      const { width, height } = size();
      return [
        [0, 0],
        [width, height],
      ];
    })
    .on('zoom', (event) => {
      if (event.sourceEvent) automaticView = null;
      transform = event.transform;
      viewport.attr('transform', transform.toString());
      drawMinimap();
    });
  svg.call(zoomBehavior).on('dblclick.zoom', null);
  svg.on('click', () => emit('select', null));

  if (typeof ResizeObserver !== 'undefined' && container.value) {
    resizeObserver = new ResizeObserver(() => {
      if (automaticView && hasArea()) frameGraph(automaticView);
      else drawMinimap();
    });
    resizeObserver.observe(container.value);
  }
  layout();
});

onBeforeUnmount(() => {
  simulation?.on('tick', null).stop();
  simulation = null;
  resizeObserver?.disconnect();
  resizeObserver = null;
  if (nodeLayer) nodeLayer.selectAll('g.graph-item').on('.drag', null).on('click', null);
  if (graphSvg.value) select(graphSvg.value).on('.zoom', null).on('click', null);
  zoomBehavior = null;
});

watch(() => props.display, layout);
watch(
  () => [props.selectedTermId, props.matchedTermIds] as const,
  () => {
    if (viewport) applyStyles();
  },
);

defineExpose({
  fit,
  readableView,
  zoomIn: () => zoomBy(1.3),
  zoomOut: () => zoomBy(1 / 1.3),
  focusNode,
});
</script>

<template>
  <div ref="container" class="relationship-graph">
    <svg ref="graphSvg" class="relationship-graph__svg" aria-hidden="true" />
    <svg
      ref="minimapSvg"
      class="relationship-graph__minimap"
      :viewBox="`0 0 ${MINIMAP.width} ${MINIMAP.height}`"
      :width="MINIMAP.width"
      :height="MINIMAP.height"
      aria-hidden="true"
      @click="onMinimapClick"
    />
  </div>
</template>

<style scoped>
.relationship-graph {
  position: relative;
  width: 100%;
  height: 100%;
  min-height: 620px;
  overflow: hidden;
  background: var(--bg-canvas);
}
.relationship-graph__svg {
  display: block;
  width: 100%;
  height: 100%;
  min-height: inherit;
  cursor: grab;
  touch-action: none;
}
.relationship-graph__svg:active {
  cursor: grabbing;
}
.relationship-graph__minimap {
  position: absolute;
  right: var(--space-3);
  bottom: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);
  cursor: pointer;
}
.relationship-graph__minimap :deep(.minimap-node) {
  fill: var(--link-color);
  opacity: 0.35;
}
.relationship-graph__minimap :deep(.minimap-node--root) {
  opacity: 1;
}
.relationship-graph__minimap :deep(.minimap-viewport) {
  fill: none;
  stroke: var(--link-color);
  stroke-width: 1.5;
}

.relationship-graph :deep(.graph-edge) {
  stroke: var(--border-hover);
  stroke-width: 1.2;
  opacity: 0.85;
}
.relationship-graph :deep(.graph-edge.is-active) {
  stroke: var(--link-color);
  stroke-width: 2;
  opacity: 1;
}
.relationship-graph :deep(.graph-edge.is-critical) {
  stroke: var(--status-danger);
  stroke-width: 2;
}
.relationship-graph :deep(.graph-arrow--critical) {
  fill: var(--status-danger);
}
.relationship-graph :deep(.graph-arrow--default) {
  fill: var(--border-hover);
}
.relationship-graph :deep(.graph-arrow--active) {
  fill: var(--link-color);
}
.relationship-graph :deep(.graph-hub) {
  fill: var(--bg-surface);
  stroke: var(--border-hover);
  stroke-width: 1.5;
}

.relationship-graph :deep(.graph-predicate) {
  pointer-events: none;
}
.relationship-graph :deep(.graph-predicate rect) {
  fill: var(--bg-surface);
  stroke: var(--border-default);
}
.relationship-graph :deep(.graph-predicate text) {
  fill: var(--fg-secondary);
  font-size: var(--font-size-caption);
  text-anchor: middle;
}

.relationship-graph :deep(.graph-predicate--critical rect) {
  fill: var(--status-danger-bg);
  stroke: var(--status-danger-bg);
}
.relationship-graph :deep(.graph-predicate--critical text) {
  fill: var(--status-danger);
  font-weight: var(--font-weight-semibold);
}
.relationship-graph :deep(.graph-predicate--neutral rect) {
  fill: var(--status-neutral-bg);
}
.relationship-graph :deep(.graph-node) {
  cursor: pointer;
}
.relationship-graph :deep(.graph-node__box) {
  fill: var(--graph-entity-background);
  stroke: var(--graph-entity-color);
  stroke-width: 1.2;
}
.relationship-graph :deep(.graph-node--external .graph-node__box) {
  stroke-dasharray: 5 3;
}
.relationship-graph :deep(.graph-node__icon-block) {
  fill: var(--graph-entity-background);
}
.relationship-graph :deep(.graph-node__icon) {
  color: var(--graph-entity-color);
  overflow: visible;
}
.relationship-graph :deep(.graph-node__label) {
  fill: var(--fg-primary);
  font-size: var(--font-size-caption);
  font-weight: 600;
}
.relationship-graph :deep(.graph-node--root .graph-node__box) {
  stroke-opacity: 1;
  stroke-width: 2.5;
  filter: drop-shadow(0 2px 4px rgb(0 0 0 / 0.25));
}
.relationship-graph :deep(.graph-node.is-selected .graph-node__box) {
  stroke: var(--link-color);
  stroke-opacity: 1;
  stroke-width: 3;
}
.relationship-graph :deep(.graph-node.is-match .graph-node__box) {
  stroke: var(--status-warning);
  stroke-opacity: 1;
  stroke-width: 3;
  stroke-dasharray: 5 3;
}
.relationship-graph :deep(.graph-node__badge circle) {
  stroke: var(--bg-surface);
  stroke-width: 2;
}
.relationship-graph :deep(.graph-node__badge-text) {
  fill: var(--bg-surface);
  font-size: var(--font-size-caption);
  font-weight: 700;
  text-anchor: middle;
}
.relationship-graph :deep(.graph-node__badge--more circle) {
  fill: var(--status-warning);
}
.relationship-graph :deep(.graph-node__badge--complete circle) {
  fill: var(--status-success);
}
.relationship-graph :deep(.graph-node__badge--loading circle) {
  fill: var(--fg-secondary);
}
.relationship-graph :deep(.graph-node__badge--failed circle) {
  fill: var(--status-danger);
}
@media (prefers-reduced-motion: no-preference) {
  .relationship-graph :deep(.graph-node__badge--loading circle) {
    animation: graph-pulse 1s ease-in-out infinite;
  }
}
@keyframes graph-pulse {
  50% {
    opacity: 0.4;
  }
}
/* Phone canvases use the existing Fit controls instead of a minimap covering their nodes. */
@media (max-width: 540px) {
  .relationship-graph__minimap {
    display: none;
  }
}
</style>

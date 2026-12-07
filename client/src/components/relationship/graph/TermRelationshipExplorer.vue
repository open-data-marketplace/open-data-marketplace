<script setup lang="ts">
import MarketplaceDetailLayout from '../../shared/MarketplaceDetailLayout.vue';
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { ApiError } from '../../../services/auth';
import { getTermGraph, loadCompleteGraph, type GlossaryGraph } from '../../../services/termGraph';
import MarketplaceIconAction from '../../shared/MarketplaceIconAction.vue';
import GraphFilterPanel from './GraphFilterPanel.vue';
import GraphLegend from './GraphLegend.vue';
import GraphList from './GraphList.vue';
import RelationshipGraphCanvas from './RelationshipGraphCanvas.vue';
import {
  appendPage,
  buildDisplay,
  createExpansion,
  expansionState,
  filterGraph,
  glossaryModel,
  glossariesInGraph,
  mergeExpansions,
  typesInGraph,
  type DirectionFilter,
  type Expansion,
  type ExpansionState,
} from './graphModel';

const props = defineProps<{ termId?: number; glossaryId?: number }>();
const mode = computed(() =>
  props.glossaryId !== undefined ? 'glossary_model' : 'term_neighborhood',
);
const glossaryPage = ref<GlossaryGraph | null>(null);
const progress = ref({ nodes: 0, edges: 0 });
let controller: AbortController | null = null;

const expansions = ref(new Map<number, Expansion>());
const loading = ref(new Set<number>());
const failed = ref(new Set<number>());
const rootLoading = ref(true);
// 'unavailable' is the API's not-found policy (draft, archived, missing or unreadable
// root); it is not a load failure and retrying cannot change it.
const rootError = ref<'failed' | 'unavailable' | null>(null);
const selectedTermId = ref<number | null>(null);
const direction = ref<DirectionFilter>('both');
const hiddenTypeIds = ref(new Set<number>());
const hiddenGlossaryIds = ref(new Set<number>());
const search = ref('');
const view = ref<'graph' | 'list'>('graph');
const canvas = ref<InstanceType<typeof RelationshipGraphCanvas> | null>(null);
let generation = 0;
const stage = ref<HTMLElement | null>(null);
let resizeObserver: ResizeObserver | undefined;
let resizeFrame = 0;
function sizeWorkspace() {
  // Use the document position, not scroll position, so reading or selecting a node never shrinks the canvas.
  if (!stage.value?.isConnected) return;
  const top = stage.value.getBoundingClientRect().top + window.scrollY;
  const gutter = parseFloat(getComputedStyle(stage.value).getPropertyValue('--space-4')) || 16;
  stage.value.style.setProperty(
    '--relationship-workspace-available-height',
    `${window.innerHeight - top - gutter}px`,
  );
}
function scheduleWorkspaceSize() {
  // Coalesce wrapping/resize notifications; D3 retains the user's zoom/pan once they interact.
  cancelAnimationFrame(resizeFrame);
  resizeFrame = requestAnimationFrame(sizeWorkspace);
}
onMounted(() => {
  sizeWorkspace();
  if (typeof ResizeObserver !== 'undefined' && stage.value) {
    resizeObserver = new ResizeObserver(scheduleWorkspaceSize);
    resizeObserver.observe(stage.value);
    const header = stage.value.previousElementSibling;
    if (header) resizeObserver.observe(header);
  }
  window.addEventListener('resize', scheduleWorkspaceSize);
});
watch([rootLoading, view], () => void nextTick(sizeWorkspace));

const fullGraph = computed(() =>
  mode.value === 'glossary_model'
    ? glossaryModel(glossaryPage.value)
    : mergeExpansions(props.termId!, expansions.value),
);
const graph = computed(() =>
  filterGraph(fullGraph.value, {
    direction: direction.value,
    hiddenTypeIds: hiddenTypeIds.value,
    hiddenGlossaryIds: hiddenGlossaryIds.value,
  }),
);
const types = computed(() => typesInGraph(fullGraph.value));
// Derive filter options before filtering so unchecked choices never disappear.
const glossaries = computed(() => glossariesInGraph(fullGraph.value));
const display = computed(() => {
  const states = new Map<number, ExpansionState>();
  for (const node of graph.value.nodes.values()) {
    states.set(
      node.id,
      mode.value === 'glossary_model'
        ? 'complete'
        : expansionState(node, expansions.value, loading.value, failed.value),
    );
  }
  return buildDisplay(graph.value, states);
});
const matchedTermIds = computed(() => {
  const query = search.value.trim().toLowerCase();
  return new Set(
    query
      ? [...graph.value.nodes.values()]
          .filter((node) => node.name.toLowerCase().includes(query))
          .map((node) => node.id)
      : [],
  );
});
const selected = computed(() =>
  selectedTermId.value === null ? null : (graph.value.nodes.get(selectedTermId.value) ?? null),
);
const selectedState = computed(() =>
  selected.value
    ? expansionState(selected.value, expansions.value, loading.value, failed.value)
    : null,
);
const selectedExpanded = computed(
  () => selected.value !== null && expansions.value.has(selected.value.id),
);
const truncated = computed(() => [...expansions.value.values()].some((item) => item.nextCursor));

const setOf = (source: Set<number>, id: number, present: boolean) => {
  const next = new Set(source);
  if (present) next.add(id);
  else next.delete(id);
  return next;
};

async function loadRoot() {
  const run = ++generation;
  controller?.abort();
  controller = new AbortController();
  const signal = controller.signal;
  rootLoading.value = true;
  rootError.value = null;
  expansions.value = new Map();
  glossaryPage.value = null;
  progress.value = { nodes: 0, edges: 0 };
  resetFilters();
  // A different graph root starts a fresh term lookup; clearing its filters does not.
  search.value = '';
  loading.value = new Set();
  failed.value = new Set();
  selectedTermId.value = mode.value === 'glossary_model' ? null : (props.termId ?? null);
  let receivedPage = false;
  try {
    const id = props.glossaryId ?? props.termId;
    if (id === undefined) throw new Error('Graph scope is required');
    const response = await loadCompleteGraph({ mode: mode.value, id }, signal, (nodes, edges) => {
      receivedPage = true;
      if (run === generation) progress.value = { nodes, edges };
    });
    if (run !== generation) return;
    if ('glossary_id' in response) glossaryPage.value = response;
    else expansions.value = new Map([[response.root_id, createExpansion(response)]]);
  } catch (error) {
    if (run === generation)
      rootError.value =
        !receivedPage && error instanceof ApiError && error.status === 404
          ? 'unavailable'
          : 'failed';
  } finally {
    if (run === generation) rootLoading.value = false;
  }
}

async function expand(termId: number, loadMore = false) {
  const run = generation;
  loading.value = setOf(loading.value, termId, true);
  failed.value = setOf(failed.value, termId, false);
  try {
    const existing = expansions.value.get(termId);
    const response = await getTermGraph(
      termId,
      loadMore ? existing?.nextCursor : null,
      controller?.signal,
      1,
    );
    if (run !== generation) return;
    const next = new Map(expansions.value);
    next.set(
      termId,
      loadMore && existing ? appendPage(existing, response) : createExpansion(response),
    );
    expansions.value = next;
  } catch {
    if (run === generation) failed.value = setOf(failed.value, termId, true);
  } finally {
    if (run === generation) loading.value = setOf(loading.value, termId, false);
  }
}

function collapse(termId: number) {
  if (termId === props.termId) return;
  const next = new Map(expansions.value);
  next.delete(termId);
  expansions.value = next;
}

function toggleType(typeId: number) {
  hiddenTypeIds.value = setOf(hiddenTypeIds.value, typeId, !hiddenTypeIds.value.has(typeId));
}

function toggleGlossary(glossaryId: number) {
  hiddenGlossaryIds.value = setOf(
    hiddenGlossaryIds.value,
    glossaryId,
    !hiddenGlossaryIds.value.has(glossaryId),
  );
}

function resetFilters() {
  // Restore graph choices while retaining the current term lookup.
  direction.value = 'both';
  hiddenTypeIds.value = new Set();
  hiddenGlossaryIds.value = new Set();
}

watch(matchedTermIds, (ids) => {
  const first = [...ids][0];
  if (first !== undefined) {
    selectedTermId.value = first;
    canvas.value?.focusNode(first);
  }
});
watch(() => [props.termId, props.glossaryId], loadRoot, { immediate: true });
onBeforeUnmount(() => {
  ++generation;
  controller?.abort();
  resizeObserver?.disconnect();
  cancelAnimationFrame(resizeFrame);
  window.removeEventListener('resize', scheduleWorkspaceSize);
});
</script>

<template>
  <MarketplaceDetailLayout sidebar="tools" collapse="navigation" class="relationship-explorer">
    <section class="graph-card" aria-labelledby="relationship-graph-title">
      <header class="graph-card__header">
        <div>
          <h2 id="relationship-graph-title">
            {{ mode === 'glossary_model' ? 'Glossary model' : 'Term relationships' }}
          </h2>
          <p>
            {{
              mode === 'glossary_model'
                ? 'All published terms in this glossary and their relationships, including external context.'
                : 'Explore three relationship hops from this business term. Select a term to see more details.'
            }}
          </p>
        </div>
        <div class="graph-controls" role="toolbar" aria-label="Graph controls">
          <button
            class="graph-view-toggle"
            type="button"
            :aria-pressed="view === 'list'"
            @click="view = view === 'graph' ? 'list' : 'graph'"
          >
            {{ view === 'graph' ? 'Show as list' : 'Show as graph' }}
          </button>
          <template v-if="view === 'graph'">
            <button class="graph-view-toggle" type="button" @click="canvas?.readableView()">
              Readable view
            </button>
            <MarketplaceIconAction name="fit" label="Fit graph to view" @click="canvas?.fit()" />
            <MarketplaceIconAction name="zoom-in" label="Zoom in" @click="canvas?.zoomIn()" />
            <MarketplaceIconAction name="zoom-out" label="Zoom out" @click="canvas?.zoomOut()" />
          </template>
        </div>
      </header>

      <div
        ref="stage"
        class="graph-stage"
        :class="{ 'graph-stage--canvas': view === 'graph' || rootLoading || rootError }"
      >
        <div v-if="rootLoading" class="graph-state" role="status">
          Loading relationship graph... {{ progress.nodes }} terms and
          {{ progress.edges }} relationships received.
        </div>
        <div v-else-if="rootError === 'unavailable'" class="graph-state" role="status">
          <p>
            The relationship graph only shows published business terms that you can access. This
            scope is unavailable.
          </p>
        </div>
        <div v-else-if="rootError" class="graph-state">
          <p role="alert">
            The relationship graph could not be loaded. Loading is incomplete; retry to retrieve the
            complete graph.
          </p>
          <button type="button" @click="loadRoot">Retry</button>
        </div>
        <template v-else>
          <p class="graph-notice" role="status">
            Loading complete: {{ fullGraph.nodes.size }} terms and
            {{ fullGraph.edges.length }} relationships.
          </p>
          <p
            v-if="mode === 'glossary_model' && !fullGraph.nodes.size"
            class="graph-notice"
            role="status"
          >
            This glossary has no published business terms to show in a graph yet.
          </p>
          <p v-if="fullGraph.edges.length === 0" class="graph-notice" role="status">
            No published relationships to display.
          </p>
          <p v-else-if="graph.edges.length === 0" class="graph-notice" role="status">
            No relationships match the current filters.
          </p>
          <p v-if="truncated" class="graph-notice" role="status">
            Some relationships are not shown yet. Select a term and choose Load more.
          </p>
          <RelationshipGraphCanvas
            v-show="view === 'graph'"
            ref="canvas"
            :key="`${mode}:${glossaryId ?? termId}`"
            :mode="mode"
            :display="display"
            :selected-term-id="selectedTermId"
            :matched-term-ids="matchedTermIds"
            @select="selectedTermId = $event"
          />
          <GraphList
            v-if="view === 'list'"
            :graph="graph"
            :selected-term-id="selectedTermId"
            @select="selectedTermId = $event"
          />
        </template>
      </div>
      <section
        v-if="selected"
        class="graph-selection"
        aria-labelledby="graph-selection-title"
        aria-live="polite"
      >
        <h3 id="graph-selection-title">
          {{ selected.name }}
        </h3>
        <p class="graph-selection__meta">
          {{ selected.glossary_name
          }}<span v-if="selected.is_external_context"> - External context</span>
        </p>
        <p>{{ selected.definition_preview }}</p>
        <p v-if="selectedState === 'failed'" role="alert" class="graph-selection__error">
          Relationships for this term could not be loaded.
        </p>
        <p
          v-else-if="mode === 'glossary_model' || selectedState === 'complete'"
          class="graph-selection__meta"
        >
          {{
            mode === 'glossary_model'
              ? 'All relationships incident to this glossary loaded'
              : 'All available relationships loaded'
          }}
        </p>
        <div class="graph-selection__actions">
          <a :href="`#business-terms/${selected.id}`">View business term</a>
          <button
            v-if="mode === 'term_neighborhood' && (!selectedExpanded || selectedState === 'failed')"
            type="button"
            :disabled="selectedState === 'loading'"
            @click="expand(selected.id)"
          >
            {{ selectedState === 'failed' ? 'Retry' : 'Expand relationships' }}
          </button>
          <button
            v-else-if="mode === 'term_neighborhood' && selectedState === 'more'"
            type="button"
            @click="expand(selected.id, true)"
          >
            Load more
          </button>
          <button
            v-if="mode === 'term_neighborhood' && selectedExpanded && selected.id !== termId"
            type="button"
            @click="collapse(selected.id)"
          >
            Collapse
          </button>
        </div>
      </section>
    </section>

    <aside class="graph-side" aria-label="Graph filters and legend">
      <GraphFilterPanel
        v-model:direction="direction"
        v-model:search="search"
        :types="types"
        :hidden-type-ids="hiddenTypeIds"
        :glossaries="glossaries"
        :hidden-glossary-ids="hiddenGlossaryIds"
        :match-count="matchedTermIds.size"
        @toggle-type="toggleType"
        @toggle-glossary="toggleGlossary"
        @reset="resetFilters"
      />
      <GraphLegend :mode="mode" />
    </aside>
  </MarketplaceDetailLayout>
</template>

<style scoped>
.graph-card {
  min-width: 0;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.graph-card__header {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-4) var(--space-5);
}
.graph-card__header h2 {
  margin: 0 0 var(--space-1);
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-card-title);
}
.graph-card__header p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.graph-controls {
  /* View choices remain available when the graph toolbar wraps on narrow screens. */
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1);
}
.graph-controls :deep(.icon) {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.graph-view-toggle,
.graph-state button,
.graph-selection__actions button {
  min-height: 36px;
  padding: 0 var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-small);
  cursor: pointer;
}
.graph-view-toggle[aria-pressed='true'] {
  border-color: var(--link-color);
}
.graph-stage--canvas {
  display: flex;
  height: clamp(
    var(--relationship-workspace-min-height),
    var(--relationship-workspace-available-height, 55dvh),
    var(--relationship-workspace-max-height)
  );
  flex-direction: column;
}
.graph-stage--canvas > .graph-notice {
  flex-shrink: 0;
}
.graph-state {
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--space-3);
  color: var(--fg-secondary);
}
.graph-state p {
  max-width: 36rem;
  margin: 0;
  padding: 0 var(--space-5);
  text-align: center;
}
.graph-state [role='alert'] {
  color: var(--status-danger);
}
.graph-notice {
  margin: 0;
  padding: var(--space-2) var(--space-5);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.relationship-explorer :deep(.relationship-graph) {
  /* Canvas, loading and empty messages share one viewport budget; selected details stay below it. */
  height: 0;
  min-height: 0;
  flex: 1;
}
.graph-selection {
  padding: var(--space-4) var(--space-5);
  border-top: 1px solid var(--border-default);
}
.graph-selection h3 {
  margin: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-body);
}
.graph-selection p {
  margin: var(--space-2) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  overflow-wrap: anywhere;
}
.graph-selection .graph-selection__error {
  color: var(--status-danger);
}
.graph-selection__actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
  margin-top: var(--space-3);
}
.graph-selection__actions a {
  color: var(--link-color);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.graph-side {
  display: grid;
  gap: var(--space-4);
  min-width: 0;
}
</style>

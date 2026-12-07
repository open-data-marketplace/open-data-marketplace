<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue';
import { Download, Maximize, ScanText } from '@lucide/vue';
import { ApiError } from '../../services/auth';
import {
  downloadLogicalModelDbml,
  getLogicalDataModelDiagram,
} from '../../services/logicalDataModels';
import type { LogicalDataModelDiagram } from '../../services/generated/logical_data_model_diagram';
import LogicalModelWorkspace from './LogicalModelWorkspace.vue';
import MarketplaceActionsMenu from '../shared/MarketplaceActionsMenu.vue';
import LogicalDiagramCanvas from './LogicalDiagramCanvas.vue';
import { buildLogicalDiagramGraph, type DiagramGraph } from './logicalDiagramGraph';

const props = defineProps<{ modelId: number }>();
const diagram = shallowRef<LogicalDataModelDiagram | null>(null);
const graph = shallowRef<DiagramGraph | null>(null);
const canvas = ref<InstanceType<typeof LogicalDiagramCanvas> | null>(null);
const loading = ref(true);
const ready = ref(false);
const error = ref('');
const exporting = ref(false);
const exportError = ref('');
let exportController: AbortController | undefined;
const exportFormats: { id: 'dbml'; label: string }[] = [{ id: 'dbml', label: 'DBML (.dbml)' }];
let requestNumber = 0;
let controller: AbortController | undefined;
const modelContext = computed(() =>
  diagram.value
    ? {
        name: diagram.value.model.name,
        status: diagram.value.model.status,
        entity_count: diagram.value.summary.model_entity_count,
        attribute_count: diagram.value.summary.model_attribute_count,
      }
    : null,
);
async function load() {
  exportController?.abort();
  exporting.value = false;
  exportError.value = '';
  const request = ++requestNumber;
  controller?.abort();
  controller = new AbortController();
  loading.value = true;
  ready.value = false;
  error.value = '';
  diagram.value = null;
  graph.value = null;
  try {
    const response = await getLogicalDataModelDiagram(props.modelId, false, controller.signal);
    if (request !== requestNumber) return;
    diagram.value = response;
    graph.value = buildLogicalDiagramGraph(response);
  } catch (caught) {
    if (request !== requestNumber) return;
    error.value =
      caught instanceof ApiError
        ? caught.status === 401
          ? 'Sign in to explore this Logical Data Model.'
          : caught.status === 403
            ? 'You do not have permission to view this diagram.'
            : caught.status === 404
              ? 'This Logical Data Model is not available.'
              : caught.status === 413
                ? 'This model exceeds the supported diagram size. Browse its entities instead.'
                : 'The diagram could not be loaded. Please try again.'
        : caught instanceof Error
          ? caught.message
          : 'The diagram could not be loaded. Please try again.';
  } finally {
    if (request === requestNumber) loading.value = false;
  }
}
async function exportModel(format: 'dbml') {
  if (exporting.value || !diagram.value || format !== 'dbml') return;
  const request = new AbortController();
  exportController = request;
  exporting.value = true;
  exportError.value = '';
  try {
    // Export scope comes from the semantic API response, never the canvas viewport.
    await downloadLogicalModelDbml(
      props.modelId,
      diagram.value.scope === 'one_hop',
      request.signal,
    );
  } catch (caught) {
    if (!request.signal.aborted) {
      exportError.value =
        caught instanceof Error ? caught.message : 'DBML export failed. Please try again.';
    }
  } finally {
    if (exportController === request) exporting.value = false;
  }
}
watch(
  () => props.modelId,
  () => void load(),
  { immediate: true },
);
onBeforeUnmount(() => {
  requestNumber++;
  controller?.abort();
  exportController?.abort();
});
</script>

<template>
  <LogicalModelWorkspace
    class="logical-model-diagram"
    :model-id="modelId"
    :model="modelContext"
    active="diagram"
    title-id="logical-diagram-title"
  >
    <template #actions>
      <div class="logical-model-diagram__actions">
        <button
          type="button"
          class="button button-secondary"
          :disabled="!ready"
          @click="canvas?.readableView()"
        >
          <ScanText :size="16" aria-hidden="true" />Readable view
        </button>
        <button
          type="button"
          class="button button-secondary logical-model-diagram__fit"
          :disabled="!ready"
          @click="canvas?.fit()"
        >
          <Maximize :size="16" aria-hidden="true" />Fit to view
        </button>
        <MarketplaceActionsMenu
          label="Export formats"
          class="logical-model-diagram__export"
          :disabled="loading || !!error || !diagram || exporting"
        >
          <template #icon><Download :size="16" aria-hidden="true" /></template>
          <template #label>{{ exporting ? 'Exporting…' : 'Export' }}</template>
          <button
            v-for="format in exportFormats"
            :key="format.id"
            type="button"
            role="menuitem"
            class="action-item"
            @click="exportModel(format.id)"
          >
            {{ format.label }}
          </button>
        </MarketplaceActionsMenu>
      </div>
      <p v-if="exporting" class="logical-model-diagram__notice" role="status">
        Preparing DBML download…
      </p>
      <p v-if="exportError" class="logical-model-diagram__notice" role="alert">
        {{ exportError }}
      </p>
    </template>
    <p v-if="loading" class="logical-model-diagram__state" role="status">Loading diagram…</p>
    <div v-else-if="error" class="logical-model-diagram__state" role="alert">
      <h2>Diagram unavailable</h2>
      <p>{{ error }}</p>
      <button type="button" @click="load">Retry</button>
    </div>
    <template v-else-if="diagram && graph">
      <aside
        v-if="!diagram.completeness.is_complete"
        class="logical-model-diagram__notice"
        role="status"
      >
        <strong>This diagram is incomplete.</strong>
        <p v-for="warning in diagram.completeness.warnings" :key="warning.code">
          {{ warning.message }}
        </p>
      </aside>
      <details v-if="diagram.boundary_references.length" class="logical-model-diagram__boundaries">
        <summary>
          {{ diagram.boundary_references.length }} cross-model relationships are outside this view
        </summary>
        <ul>
          <li v-for="boundary in diagram.boundary_references" :key="boundary.id">
            {{ boundary.label }} — {{ boundary.external_endpoint.logical_entity_name }} in
            {{ boundary.external_endpoint.logical_data_model_name }}
          </li>
        </ul>
      </details>
      <p v-if="!graph.nodes.length" class="logical-model-diagram__state" role="status">
        This model has no published entities yet.
      </p>
      <LogicalDiagramCanvas
        v-else
        ref="canvas"
        :key="diagram.model.id"
        :graph="graph"
        @ready="ready = $event"
      />
    </template>
    <footer class="logical-model-diagram__legend" aria-label="Diagram legend">
      <span><span class="logical-identifier">PK</span>Primary identifier</span>
      <span><span class="logical-identifier">FK</span>Foreign identifier</span>
      <span><span class="logical-identifier">1:N</span>One-to-many</span>
      <span>0..N / 0..1 — Optional</span>
      <span>N — Many, bounds unknown</span>
      <span>Square port — Entity-level connection</span>
    </footer>
  </LogicalModelWorkspace>
</template>

<style>
.logical-identifier {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding-inline: var(--space-1);
  border: 1px solid var(--entity-logical-data-model-color);
  border-radius: var(--space-1);
  background: var(--entity-logical-data-model-background);
  color: var(--entity-logical-data-model-color);
  font-size: var(--font-size-badge);
  font-weight: 600;
  line-height: 1.25;
}
</style>
<style scoped>
.logical-model-diagram__actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-3);
}
.logical-model-diagram__export :deep(.actions-trigger) {
  display: inline-flex;
  justify-content: center;
  align-items: center;
  gap: var(--space-2);
  min-height: var(--form-control-height);
  padding: var(--space-3) var(--space-4);
  border: var(--border-width) solid var(--brand-action);
  border-radius: var(--radius-md);
  font-size: var(--font-size-small);
  line-height: 1.5;
  background: var(--brand-action);
  border-color: var(--brand-action);
  color: var(--neutral-000);
}
.logical-model-diagram__export :deep(.actions-dropdown) {
  min-width: max-content;
}
.logical-model-diagram__export :deep(.actions-trigger:disabled) {
  opacity: 0.55;
  cursor: not-allowed;
}
.logical-model-diagram__export :deep(.actions-trigger:hover:not(:disabled)),
.logical-model-diagram__export :deep(.actions-trigger:focus-visible) {
  background: var(--brand-action-hover);
  border-color: var(--brand-action-hover);
  color: var(--neutral-000);
}
.logical-model-diagram__state {
  padding: var(--space-9) var(--space-5);
  text-align: center;
}
.logical-model-diagram__notice,
.logical-model-diagram__boundaries {
  padding: var(--space-2) var(--space-4);
  border-bottom: 1px solid var(--border-default);
  font-size: var(--font-size-caption);
}
.logical-model-diagram__notice {
  background: var(--status-warning-bg);
  color: var(--fg-primary);
}
.logical-model-diagram__notice p {
  margin: var(--space-1) 0 0;
}
.logical-model-diagram__boundaries {
  color: var(--fg-secondary);
}
.logical-model-diagram__boundaries summary {
  cursor: pointer;
}
.logical-model-diagram__legend {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-4);
  padding: var(--space-3) var(--space-4);
  border-top: 1px solid var(--border-default);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.logical-model-diagram__legend > span {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
</style>

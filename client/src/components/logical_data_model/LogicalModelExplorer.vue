<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, shallowRef } from 'vue';
import { lazyComponent } from '../shared/lazyComponent';
import { listLogicalEntities, listLogicalModelAttributes } from '../../services/logicalDataModels';
import { getLogicalExplorer } from '../../services/dataExplorer';
import type { LogicalDataModelBrowseContext } from '../../services/generated/logical_data_model_browse_context';
import type { LogicalEntityBrowseReference } from '../../services/generated/logical_entity_browse_reference';
import LogicalModelWorkspace from './LogicalModelWorkspace.vue';
import LogicalEntityFilter from './LogicalEntityFilter.vue';
const props = defineProps<{ modelId: number }>();
const DataExplorer = lazyComponent(() => import('../explorer/DataExplorer.vue'));
const query = new URLSearchParams(window.location.hash.split('?')[1] ?? '');
const entityId = query.get('entity') ?? '';
const attributeId = query.get('attribute') ?? '';
const model = shallowRef<LogicalDataModelBrowseContext | null>(null);
const entity = shallowRef<LogicalEntityBrowseReference | null>(null);
const selectedEntity = ref(entityId);
const rootId = ref(0);
const error = ref('');
const loading = ref(true);
const controller = new AbortController();
const kind = attributeId ? 'logical_attribute' : 'logical_entity';
function adapter(id: number, signal?: AbortSignal) {
  // Logical roots use the same checked graph contract as Business Layer exploration.
  return getLogicalExplorer(props.modelId, kind, id, signal);
}
function changeEntity(value: string) {
  // A fresh visit prevents late responses from displaying the previously selected concept.
  window.location.hash = `logical-data-models/${props.modelId}/explorer${value ? `?entity=${value}` : ''}`;
}
async function load() {
  // Browse calls provide lightweight header context; the Explorer API supplies the complete graph.
  loading.value = true;
  error.value = '';
  try {
    for (const value of [entityId, attributeId]) {
      if (
        value &&
        (!/^\d+$/.test(value) || !Number.isSafeInteger(Number(value)) || Number(value) < 1)
      )
        throw new Error('Choose a valid Logical Entity or Attribute.');
    }
    if (entityId) {
      const result = await listLogicalModelAttributes(
        props.modelId,
        { entityId: Number(entityId), limit: 1 },
        controller.signal,
      );
      model.value = result.model;
      entity.value = result.selected_entity ?? null;
    } else {
      const result = await listLogicalEntities(props.modelId, { limit: 1 }, controller.signal);
      model.value = result.model;
      const first = result.items[0];
      if (first && !attributeId) {
        selectedEntity.value = String(first.id);
        entity.value = {
          id: first.id,
          name: first.name,
          code: first.code,
          logical_data_model_id: props.modelId,
        };
      }
    }
    if (!controller.signal.aborted) rootId.value = Number(attributeId || selectedEntity.value);
  } catch (cause) {
    if (!controller.signal.aborted)
      error.value =
        cause instanceof Error ? cause.message : 'The logical concept could not be loaded.';
  } finally {
    if (!controller.signal.aborted) loading.value = false;
  }
}
onMounted(load);
onBeforeUnmount(() => controller.abort());
</script>
<template>
  <LogicalModelWorkspace
    :model-id="modelId"
    :model="model"
    active="explorer"
    title-id="logical-explorer-title"
  >
    <section class="logical-model-explorer" aria-label="Logical Data Explorer">
      <p v-if="loading" role="status">Loading logical concept…</p>
      <div v-else-if="error" role="alert">
        <p>{{ error }}</p>
        <button class="button" type="button" @click="load">Retry</button>
      </div>
      <template v-else>
        <div class="logical-model-explorer__subject">
          <LogicalEntityFilter
            :allow-all="false"
            :model-id="modelId"
            :model-value="selectedEntity"
            :selected="entity"
            @update:model-value="changeEntity"
          />
          <a
            :href="`#logical-data-models/${modelId}/attributes${selectedEntity ? `?entity=${selectedEntity}` : ''}`"
            >Choose an Attribute to explore</a
          >
        </div>
        <DataExplorer
          v-if="rootId"
          :key="`${kind}:${rootId}`"
          :root-id="rootId"
          :adapter="adapter"
        />
        <p v-else role="status">No published Entities are visible in this model.</p>
      </template>
    </section>
  </LogicalModelWorkspace>
</template>
<style scoped>
.logical-model-explorer {
  min-width: 0;
  padding: var(--space-4);
}
.logical-model-explorer__subject {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-4);
}
</style>

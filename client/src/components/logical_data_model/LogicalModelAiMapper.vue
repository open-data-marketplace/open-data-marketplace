<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, shallowRef } from 'vue';
import { listLogicalEntities } from '../../services/logicalDataModels';
import { getPhysicalMappingAccess } from '../../services/physicalMapping';
import type { LogicalDataModelBrowseContext } from '../../services/generated/logical_data_model_browse_context';
import LogicalModelWorkspace from './LogicalModelWorkspace.vue';
import AiMapperPanel from '../business_glossary/AiMapperPanel.vue';

const props = defineProps<{ modelId: number }>();
const model = shallowRef<LogicalDataModelBrowseContext | null>(null);
const canManage = ref(false);
const canRead = ref(false);
const loading = ref(true);
const error = ref('');
const controller = new AbortController();
async function load() {
  loading.value = true;
  error.value = '';
  try {
    const [context, access] = await Promise.all([
      listLogicalEntities(props.modelId, { limit: 1 }, controller.signal),
      getPhysicalMappingAccess(props.modelId, controller.signal),
    ]);
    if (controller.signal.aborted) return;
    model.value = context.model;
    canManage.value = access.can_manage;
    canRead.value = access.can_read === true;
  } catch (cause) {
    if (!controller.signal.aborted)
      error.value = cause instanceof Error ? cause.message : 'The AI mapper could not be loaded.';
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
    active="ai-mapper"
    title-id="logical-ai-mapper-title"
  >
    <p v-if="loading" role="status">Loading logical model…</p>
    <div v-else-if="error" role="alert">
      <p>{{ error }}</p>
      <button type="button" class="button button-secondary" @click="load">Retry</button>
    </div>
    <AiMapperPanel
      v-else
      :owner-id="modelId"
      :can-manage="canManage"
      :can-read="canRead"
      physical-context
    />
  </LogicalModelWorkspace>
</template>

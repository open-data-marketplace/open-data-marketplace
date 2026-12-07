<script setup lang="ts">
import { computed } from 'vue';
import { lazyComponent } from '../shared/lazyComponent';
import LogicalEntitiesOverview from './LogicalEntitiesOverview.vue';

// All model-detail routes share the same entry without loading the diagram engine for table browsing.
const LogicalConceptDetailPage = lazyComponent(() => import('./LogicalConceptDetailPage.vue'));
const LogicalDataModelDiagram = lazyComponent(() => import('./LogicalDataModelDiagram.vue'));
const LogicalModelExplorer = lazyComponent(() => import('./LogicalModelExplorer.vue'));
const LogicalModelAiMapper = lazyComponent(() => import('./LogicalModelAiMapper.vue'));
const props = defineProps<{
  modelId: number;
  route?: string;
  view: 'entities' | 'diagram' | 'attributes' | 'explorer' | 'ai-mapper';
}>();
// The route entry supplies the full selection while existing model-only callers retain their views.
const conceptId = computed(() => Number(props.route?.split('/')[3]));
</script>

<template>
  <LogicalConceptDetailPage
    v-if="conceptId && (view === 'entities' || view === 'attributes')"
    :model-id="modelId"
    :concept-id="conceptId"
    :kind="view"
    :editing="route?.endsWith('/edit')"
  />
  <LogicalModelExplorer v-else-if="view === 'explorer'" :model-id="modelId" />
  <LogicalModelAiMapper v-else-if="view === 'ai-mapper'" :model-id="modelId" />
  <LogicalDataModelDiagram v-else-if="view === 'diagram'" :model-id="modelId" />
  <LogicalEntitiesOverview
    v-else
    :model-id="modelId"
    :choose-for-attributes="view === 'attributes'"
  />
</template>

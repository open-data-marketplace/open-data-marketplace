<script setup lang="ts">
import { computed } from 'vue';
import { lazyComponent } from '../shared/lazyComponent';
const props = defineProps<{ route: string; query: string }>();
// Business Rule routes load the catalogue or editor on demand, keeping discovery's entry payload small.
const Overview = lazyComponent(() => import('./BusinessRulesOverview.vue'));
const Editor = lazyComponent(() => import('./BusinessRuleEditor.vue'));
const Detail = lazyComponent(() => import('./BusinessRuleDetailPage.vue'));
const detail = computed(() => /^business-rules\/(\d+)$/.exec(props.route));
const editing = computed(() => /^business-rules\/(\d+)\/edit$/.exec(props.route));
const initialDomain = computed(
  () => Number(new URLSearchParams(props.query).get('domain')) || undefined,
);
</script>
<template>
  <Overview v-if="route === 'business-rules'" />
  <Detail v-else-if="detail" :rule-id="Number(detail[1])" />
  <Editor
    v-else-if="route === 'business-rules/create' || editing"
    :rule-id="editing ? Number(editing[1]) : undefined"
    :initial-domain-id="initialDomain"
  />
  <div v-else class="app-container">
    <h1>Business Rule page not found</h1>
    <a href="#business-rules">Return to Business Rules</a>
  </div>
</template>

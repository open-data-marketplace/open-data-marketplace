<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue';
import type { User } from '../../services/auth';
import { getBusinessTerm, type BusinessTerm } from '../../services/businessTerms';
import { getGlossary, type Glossary } from '../../services/glossaries';
import { getEffectiveCapabilities } from '../../services/authorization';
import TermRelationshipExplorer from '../relationship/graph/TermRelationshipExplorer.vue';
import BusinessTermHero from './BusinessTermHero.vue';

const props = defineProps<{ termId: number; currentUser?: User }>();
const emit = defineEmits<{ edit: [termId: number] }>();
const term = ref<BusinessTerm | null>(null);
const glossary = ref<Glossary | null>(null);
const loading = ref(true);
const error = ref('');
let controller: AbortController | null = null;
let generation = 0;

const canEdit = ref(false);

async function load() {
  const run = ++generation;
  controller?.abort();
  controller = new AbortController();
  const signal = controller.signal;
  loading.value = true;
  error.value = '';
  term.value = null;
  glossary.value = null;
  canEdit.value = false;
  try {
    const loadedTerm = await getBusinessTerm(props.termId, signal);
    const [loadedGlossary, capabilities] = await Promise.all([
      getGlossary(loadedTerm.glossary_id, signal),
      getEffectiveCapabilities('business_term', { resourceId: loadedTerm.id }),
    ]);
    if (run !== generation) return;
    term.value = loadedTerm;
    glossary.value = loadedGlossary;
    canEdit.value = capabilities.edit === true;
  } catch {
    if (run === generation) error.value = 'Business term could not be loaded. Please try again.';
  } finally {
    if (run === generation) loading.value = false;
  }
}

watch(() => props.termId, load, { immediate: true });
onBeforeUnmount(() => {
  ++generation;
  controller?.abort();
});
</script>

<template>
  <BusinessTermHero
    :term="term"
    :glossary="glossary"
    :loading="loading"
    :can-edit="canEdit"
    active-tab="relationships"
    title-id="business-term-relationships-title"
    sidebar-label="Business term relationship explorer"
    full-width
    @edit="emit('edit', $event)"
  >
    <p v-if="error" role="alert">
      {{ error }}
    </p>
    <TermRelationshipExplorer v-else-if="term" :term-id="term.id" />
  </BusinessTermHero>
</template>

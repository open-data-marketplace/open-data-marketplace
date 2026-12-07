<script setup lang="ts">
import { computed } from 'vue';
import { Network } from '@lucide/vue';
import {
  classificationEntityLabels,
  classificationHref,
  classificationLabels,
  classificationSourceLabel,
  type ImpactResponse,
} from '../../services/classifications';
const props = defineProps<{ preview: ImpactResponse | null; loading: boolean; error: string }>();
// Exact counts describe all affected targets; grouped examples remain explicitly bounded by the API.
const groups = computed(() =>
  Object.entries(classificationEntityLabels)
    .map(([kind, label]) => ({
      kind,
      label,
      count: props.preview?.counts_by_type[kind] ?? 0,
      items: props.preview?.sample.filter((item) => item.target_type === kind) ?? [],
    }))
    .filter((group) => group.count > 0),
);
defineEmits<{ retry: [] }>();
</script>
<template>
  <section
    class="classification-impact"
    aria-label="Classification impact preview"
    :aria-busy="loading"
  >
    <h3><Network aria-hidden="true" />Impact preview</h3>
    <p v-if="loading" role="status">Calculating impact…</p>
    <p v-else-if="error" class="tag-error" role="alert">
      {{ error }}
      <button type="button" class="classification-link" @click="$emit('retry')">
        Retry preview
      </button>
    </p>
    <template v-else-if="preview">
      <p>
        {{ preview.total }}
        {{ preview.total === 1 ? 'entity would change' : 'entities would change' }} effective
        classification.
      </p>
      <ul v-if="groups.length" aria-label="Affected entity counts">
        <li v-for="group in groups" :key="group.kind">{{ group.label }}: {{ group.count }}</li>
      </ul>
      <details v-if="preview.sample.length">
        <summary>View affected entities</summary>
        <section v-for="group in groups" :key="group.kind">
          <h4>{{ group.label }} ({{ group.count }})</h4>
          <ul v-if="group.items.length">
            <li v-for="item in group.items" :key="`${item.target_type}:${item.target_id}`">
              <a :href="classificationHref(item)">{{ classificationSourceLabel(item) }}</a
              >: {{ classificationLabels[item.previous.code] }} →
              {{ classificationLabels[item.proposed.code] }}
            </li>
          </ul>
          <p v-else>No examples of this type are included in the current sample.</p>
        </section>
        <p v-if="preview.sample_truncated">Showing a sample of affected entities.</p>
      </details>
    </template>
    <p v-else>Select a direct classification to preview its impact.</p>
  </section>
</template>
<style scoped>
.classification-impact {
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  padding: var(--space-4);
  font-size: var(--font-size-small);
}
.classification-impact h3 {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: 0 0 var(--space-2);
  font-size: var(--font-size-small);
}
.classification-impact h3 svg {
  width: var(--space-5);
  height: var(--space-5);
  color: var(--link-color);
}
.classification-impact p {
  margin: 0;
  color: var(--fg-secondary);
}
.classification-impact summary {
  margin-top: var(--space-3);
  color: var(--link-color);
  cursor: pointer;
}
.classification-impact ul {
  padding-left: var(--space-4);
  overflow-wrap: anywhere;
}
</style>

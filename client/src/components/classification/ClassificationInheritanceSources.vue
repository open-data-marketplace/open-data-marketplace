<script setup lang="ts">
import { computed, ref } from 'vue';
import {
  classificationHref,
  classificationSourceLabel,
  type EffectiveClassification,
} from '../../services/classifications';
const props = defineProps<{ result: EffectiveClassification }>();
const expanded = ref(false);
// Only winning, readable sources returned by the backend are shown; no relationships are synthesized.
const visible = computed(() =>
  expanded.value ? props.result.inherited_from : props.result.inherited_from.slice(0, 2),
);
</script>
<template>
  <div class="classification-sources">
    <p
      v-if="result.inherited_from.length || result.sources_redacted"
      class="classification-caption"
    >
      Inherited from
    </p>
    <ul v-if="visible.length" class="classification-sources__list">
      <li v-for="source in visible" :key="`${source.target_type}:${source.target_id}`">
        <a :href="classificationHref(source)">{{ classificationSourceLabel(source) }}</a>
        <ol v-if="expanded" class="classification-sources__path" aria-label="Inheritance path">
          <li v-for="(step, index) in source.path" :key="`${step.target_type}:${step.target_id}`">
            <span v-if="index" aria-hidden="true"> → </span
            ><a :href="classificationHref(step)">{{ classificationSourceLabel(step) }}</a>
          </li>
        </ol>
      </li>
    </ul>
    <button
      v-if="result.inherited_from.length"
      class="classification-link"
      type="button"
      :aria-expanded="expanded"
      @click="expanded = !expanded"
    >
      {{ expanded ? 'Hide inheritance' : 'View inheritance' }}
    </button>
    <p v-if="result.sources_redacted" class="classification-caption">
      Some inheritance sources are not available to you.
    </p>
    <p v-if="result.sources_truncated" class="classification-caption">
      The highest-ranked sources are shown; additional sources were omitted by the server.
    </p>
  </div>
</template>
<style scoped>
.classification-sources__list,
.classification-sources__path {
  list-style: none;
  margin: 0;
  padding: 0;
}
.classification-sources__list {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-bottom: var(--space-2);
}
.classification-sources__list > li > a {
  display: inline-block;
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  color: var(--link-color);
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
}
.classification-sources__list > li {
  min-width: 0;
  max-width: 100%;
}
.classification-sources__path {
  display: flex;
  flex-wrap: wrap;
  padding: var(--space-2) 0;
  gap: var(--space-1);
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
}
</style>

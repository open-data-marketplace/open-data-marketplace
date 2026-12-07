<script setup lang="ts">
import MarketplacePage from '../shared/MarketplacePage.vue';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import { onBeforeUnmount, onMounted, ref } from 'vue';
import { ArrowRight } from '@lucide/vue';
import ClassificationBadge from './ClassificationBadge.vue';
import {
  classificationPageHref,
  getClassificationStatistics,
} from '../../services/classifications';
import type { ClassificationStatistic } from '../../services/generated/classification_statistic';
import './classification.css';
const rows = ref<ClassificationStatistic[]>([]);
const loading = ref(true);
const error = ref('');
let controller: AbortController | undefined;
async function load() {
  // Definitions are application-managed; browsing never offers catalogue mutation controls.
  controller?.abort();
  controller = new AbortController();
  const request = controller;
  loading.value = true;
  error.value = '';
  try {
    const result = await getClassificationStatistics(request.signal);
    if (!request.signal.aborted) rows.value = result;
  } catch (caught) {
    if (!request.signal.aborted)
      error.value =
        caught instanceof Error ? caught.message : 'Classifications could not be loaded.';
  } finally {
    if (!request.signal.aborted) loading.value = false;
  }
}
onMounted(load);
onBeforeUnmount(() => controller?.abort());
</script>
<template>
  <MarketplacePage
    as="section"
    class="classification-overview"
    hero-family="classification"
    background="image"
    title-id="classification-overview-title"
    hero-class="classification-overview__hero"
    breadcrumb-route="classifications"
    ><template #header
      ><MarketplacePageHeader
        hero-family="classification"
        embedded
        variant="banner"
        title="Data classifications"
        description="Explore enterprise confidentiality and its application across Marketplace."
        title-id="classification-overview-title"
        :show-brand-statement="true"
    /></template>
    <div class="classification-overview__content">
      <p class="classification-caption">
        Four fixed levels, ordered from least to most restrictive. The highest applicable
        classification determines an entity’s effective confidentiality.
      </p>
      <p v-if="loading" role="status">Loading classifications…</p>
      <p v-else-if="error" role="alert" class="tag-error">
        {{ error }}
        <button class="classification-link" type="button" @click="load">
          Retry classifications
        </button>
      </p>
      <div v-else class="classification-definition-grid">
        <a
          v-for="row in rows"
          :key="row.id"
          class="classification-card classification-definition"
          :href="classificationPageHref(row.code)"
        >
          <div class="classification-heading">
            <h2>{{ row.name }}</h2>
            <ClassificationBadge :code="row.code" />
          </div>
          <p>{{ row.description }}</p>
          <div class="classification-definition__footer">
            <span>Priority {{ row.rank }}</span
            ><strong
              >{{ row.effective_count }} effectively classified
              {{ row.effective_count === 1 ? 'entity' : 'entities' }}</strong
            ><ArrowRight aria-hidden="true" />
          </div>
        </a>
      </div>
      <p class="classification-caption">
        Unclassified means no applicable confidentiality designation. It does not mean Public. These
        labels describe governance metadata and do not grant or revoke data access.
      </p>
    </div></MarketplacePage
  >
</template>
<style scoped>
.classification-overview__hero {
  border-bottom: var(--border-width) solid var(--hero-border);
}
.classification-overview__content {
  padding-block: var(--space-5) var(--space-8);
}
.classification-definition-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-4);
  margin-block: var(--space-5);
}
.classification-definition {
  display: grid;
  gap: var(--space-3);
  text-decoration: none;
  color: var(--fg-primary);
}
.classification-definition:hover {
  background: var(--bg-hover);
  border-color: var(--link-color);
}
.classification-definition:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.classification-definition p {
  margin: 0;
  color: var(--fg-secondary);
}
.classification-definition__footer {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
  font-size: var(--font-size-caption);
  color: var(--fg-secondary);
}
.classification-definition__footer strong {
  margin-left: auto;
  color: var(--link-color);
}
.classification-definition__footer svg {
  width: var(--space-4);
  height: var(--space-4);
  color: var(--link-color);
}
@media (max-width: 640px) {
  .classification-definition-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

/* Related catalogue controls share the Product reference hierarchy. */
.classification-definition .classification-heading h2 {
  font-weight: var(--font-weight-semibold);
}
</style>

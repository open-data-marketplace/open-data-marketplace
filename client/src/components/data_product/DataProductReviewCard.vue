<script setup lang="ts">
import { ref, watch } from 'vue';
import {
  formatReviewDate,
  getDataProductReviews,
  reviewStatus,
} from '../../services/dataProductReviews';
import type { ProductReviewPage } from '../../services/generated/product_review_page';

const props = defineProps<{ productId: number }>();
const data = ref<ProductReviewPage | null>(null);

// A late sidebar response must never appear on a different Product.
watch(
  () => props.productId,
  async (id, _, onCleanup) => {
    data.value = null;
    const abort = new AbortController();
    onCleanup(() => abort.abort());
    try {
      const result = await getDataProductReviews(id, { summaryOnly: true, signal: abort.signal });
      if (!abort.signal.aborted) data.value = result;
    } catch {
      // Related dashboard data can be unavailable while the Product detail remains usable.
    }
  },
  { immediate: true },
);
</script>

<template>
  <section
    v-if="data?.latest_submission"
    class="review-card"
    aria-labelledby="product-review-card-title"
  >
    <div class="review-card__header">
      <h2 id="product-review-card-title">Data Product review</h2>
      <a :href="`#products/${productId}/review`">View review <span aria-hidden="true">→</span></a>
    </div>
    <template v-if="data.latest_completed?.average_score != null">
      <div class="review-card__score">
        <strong>{{ data.latest_completed.average_score.toFixed(1) }}</strong
        ><span> / 10</span>
        <span class="review-card__advisory">{{
          data.latest_completed.provisional ? 'Provisional' : 'Advisory'
        }}</span>
      </div>
      <p class="review-card__meta">
        {{ data.latest_completed.dimensions_completed }} dimensions assessed<span
          v-if="data.latest_completed.completed_at"
        >
          · {{ formatReviewDate(data.latest_completed.completed_at) }}</span
        >
      </p>
      <p
        v-if="data.latest_completed.product_revision !== data.product_revision"
        class="review-card__meta"
      >
        Previous revision
      </p>
    </template>
    <p v-if="data.latest_submission.id !== data.latest_completed?.id" class="review-card__meta">
      {{ reviewStatus(data.latest_submission) }}
    </p>
  </section>
</template>

<style scoped>
.review-card {
  min-width: 0;
  padding: var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.review-card__header,
.review-card__score {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: var(--space-2);
}
.review-card__header {
  justify-content: space-between;
}
.review-card h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
  font-weight: 600;
}
.review-card__header a,
.review-card__meta {
  font-size: var(--font-size-small);
}
.review-card__score {
  margin-top: var(--space-2);
  color: var(--fg-secondary);
}
.review-card__score strong {
  color: var(--fg-heading);
  font-size: var(--font-size-section-title);
}
.review-card__advisory {
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--status-info-bg);
  color: var(--status-info);
  font-size: var(--font-size-small);
}
.review-card__meta {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
}
</style>

<script setup lang="ts">
import { ChevronDown, Database, Info, Network, Route, Table2, Target } from '@lucide/vue';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import DataProductReviewHistory from './DataProductReviewHistory.vue';
import DataProductReviewScore from './DataProductReviewScore.vue';
import { REVIEW_SCORE_STATES, reviewScorePresentation } from './reviewScore';
import EntityIcon from '../shared/EntityIcon.vue';
import MarketplacePage from '../shared/MarketplacePage.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import { ApiError } from '../../services/auth';
import {
  formatReviewDate,
  getDataProductReviews,
  REVIEW_DIMENSIONS,
  reviewStatus,
  retryDataProductReview,
} from '../../services/dataProductReviews';
import type { ProductReviewPage } from '../../services/generated/product_review_page';
import type { ProductReviewSummary } from '../../services/generated/product_review_summary';

const props = defineProps<{ productId: number; routeQuery?: string }>();
const data = ref<ProductReviewPage | null>(null);
const loading = ref(true);
const error = ref(false);
const offset = ref(0);
let pending: AbortController | undefined;
let retryRequest: AbortController | undefined;
const retrying = ref(false);
const retryError = ref(false);

const routeReviewId = computed(() => {
  // Keep retries on the same immutable review when arriving from the progress pop-up.
  const id = Number(new URLSearchParams(props.routeQuery).get('review'));
  return Number.isSafeInteger(id) && id > 0 ? id : undefined;
});

const dimensionIcons = [Target, Database, Network, Route, Table2];

function dimensionPresentation(identifier: string) {
  // Keep the review explanations and progress list in the same business language.
  const index = REVIEW_DIMENSIONS.findIndex((dimension) => dimension.id === identifier);
  return {
    label: REVIEW_DIMENSIONS[index]?.label ?? criterionLabel(identifier),
    icon: dimensionIcons[index] ?? Target,
  };
}
const improvements = computed(() => [
  ...new Set(data.value?.dimensions.flatMap((dimension) => dimension.suggested_improvements)),
]);

// Scope the selection and history page to the Product and discard stale responses.
async function load(reviewId = routeReviewId.value, pageOffset = offset.value, quietly = false) {
  pending?.abort();
  const request = new AbortController();
  pending = request;
  if (!quietly) {
    loading.value = true;
    error.value = false;
    retryError.value = false;
  }
  try {
    const result = await getDataProductReviews(props.productId, {
      reviewId,
      offset: pageOffset,
      signal: request.signal,
    });
    if (!request.signal.aborted) {
      data.value = result;
      offset.value = pageOffset;
    }
  } catch {
    if (!request.signal.aborted && !quietly) error.value = true;
  } finally {
    if (pending === request) {
      pending = undefined;
      loading.value = false;
    }
  }
}

watch(
  () => [props.productId, props.routeQuery],
  () => {
    retryRequest?.abort();
    retrying.value = false;
    data.value = null;
    offset.value = 0;
    void load();
  },
  { immediate: true },
);
onBeforeUnmount(() => {
  pending?.abort();
  retryRequest?.abort();
});

watch(
  [() => data.value?.selected?.id, () => data.value?.selected?.status],
  ([id, status], _, cleanup) => {
    // Refresh queued or running reviews in place so completed findings remain readable.
    if (!id || (status !== 'queued' && status !== 'running')) return;
    const timer = window.setInterval(() => {
      if (!pending) void load(id, offset.value, true);
    }, 2000);
    cleanup(() => window.clearInterval(timer));
  },
);

async function retrySelected() {
  // Keep the existing findings visible and refresh the same review after the worker is requeued.
  const selected = data.value?.selected;
  if (!selected || !data.value?.can_retry || retrying.value || loading.value) return;
  const request = new AbortController();
  retryRequest = request;
  retrying.value = true;
  retryError.value = false;
  try {
    await retryDataProductReview(props.productId, selected.id, request.signal);
    const current = data.value;
    if (request.signal.aborted || current?.selected?.id !== selected.id) return;
    data.value = { ...current, selected: { ...selected, status: 'queued' }, can_retry: false };
    void load(selected.id, offset.value, true);
  } catch (caught) {
    if (!request.signal.aborted && data.value?.selected?.id === selected.id) {
      // Another eligible reader may already have queued this revision.
      if (caught instanceof ApiError && caught.status === 409) void load(selected.id);
      else retryError.value = true;
    }
  } finally {
    if (retryRequest === request) {
      retryRequest = undefined;
      retrying.value = false;
    }
  }
}

function revisionLabel(review: ProductReviewSummary) {
  // A release version and timestamp distinguish reviews even when completions arrive out of order.
  const version = review.published_version ? `v${review.published_version}` : review.product_status;
  return `${version} · ${formatReviewDate(review.product_revision, true)}`;
}

function criterionLabel(identifier: string) {
  // Rubric identifiers are stable API keys; render their words as a reader-facing label.
  return identifier.replace(/_/g, ' ').replace(/^./, (first) => first.toUpperCase());
}
</script>

<template>
  <MarketplacePage
    hero-family="product"
    title="Data Product review"
    title-id="product-review-title"
    :eyebrow="data?.product_name ?? 'Data product'"
    :breadcrumbs="[
      { label: 'Data products', href: '#products' },
      { label: data?.product_name ?? 'Data product', href: `#products/${productId}` },
      { label: 'Review' },
    ]"
  >
    <template #leading><EntityIcon entity-type="data_product" size="xl" variant="soft" /></template>
    <template #actions>
      <a class="button button-secondary" :href="`#products/${productId}`">Back to data product</a>
    </template>
    <div v-if="loading && !data" class="review-panel" role="status">Loading review…</div>
    <div v-else-if="error && !data" class="review-panel">
      <p role="alert">The review could not be loaded.</p>
      <button class="button button-secondary" type="button" @click="load()">Retry</button>
    </div>
    <div v-else-if="data" class="review-content" :aria-busy="loading">
      <p v-if="error" role="alert">The selected review could not be loaded. Try again.</p>
      <p
        v-if="
          data.latest_submission &&
          data.latest_submission.id !== data.latest_completed?.id &&
          data.latest_submission.id !== data.selected?.id
        "
        class="review-notice"
      >
        Latest submission · {{ reviewStatus(data.latest_submission) }}
        <button
          class="button button-secondary"
          type="button"
          :disabled="loading"
          @click="load(data.latest_submission.id)"
        >
          View latest submission
        </button>
      </p>
      <div v-if="!data.selected" class="review-panel">
        <h2>Review history</h2>
        <p>No Data Product reviews are available yet.</p>
      </div>
      <section v-else class="review-panel review-summary" aria-labelledby="review-scores-title">
        <DataProductReviewScore
          :score="data.selected.average_score"
          label="Overall review score"
          variant="overall"
        >
          <template #heading>
            <div class="review-title">
              <h2 id="review-scores-title">Agent review</h2>
              <MarketplaceStatusBadge
                :label="data.selected.provisional ? 'Provisional' : 'Advisory'"
                tone="info"
              />
            </div>
            <p class="review-meta">
              {{ revisionLabel(data.selected) }}
              <span v-if="data.selected.completed_at">
                · Assessed {{ formatReviewDate(data.selected.completed_at) }}
              </span>
            </p>
            <p v-if="data.selected.product_revision !== data.product_revision" class="review-meta">
              Previous Product revision
            </p>
            <div v-if="data.selected.status !== 'completed'" class="review-retry">
              <p role="status">{{ reviewStatus(data.selected) }}</p>
              <button
                v-if="data.can_retry"
                class="button button-secondary"
                type="button"
                :disabled="retrying || loading"
                @click="retrySelected"
              >
                {{ retrying ? 'Retrying…' : 'Retry review' }}
              </button>
            </div>
            <p v-if="retryError" role="alert">
              The review could not be retried. Refresh to check its status.
            </p>
          </template>
        </DataProductReviewScore>
      </section>
      <div v-if="data.selected" class="review-grid">
        <section class="review-panel" aria-labelledby="review-dimensions-title">
          <header class="review-section-heading">
            <div>
              <h2 id="review-dimensions-title">Review dimensions</h2>
              <p class="review-meta">Scores and supporting evidence</p>
            </div>
            <div class="review-legend" aria-label="Score states">
              <MarketplaceStatusBadge
                v-for="state in REVIEW_SCORE_STATES"
                :key="state.tone"
                :label="state.label"
                :tone="state.tone"
                with-indicator
              />
            </div>
          </header>
          <div class="review-dimensions" :key="data.selected.id">
            <details
              v-for="dimension in data.dimensions"
              :key="dimension.dimension"
              class="review-dimension"
              :class="`review-dimension--${reviewScorePresentation(dimension.score)?.tone ?? 'unavailable'}`"
            >
              <summary>
                <component
                  :is="dimensionPresentation(dimension.dimension).icon"
                  class="review-dimension__icon"
                  aria-hidden="true"
                />
                <DataProductReviewScore
                  :score="dimension.score"
                  :label="`${dimensionPresentation(dimension.dimension).label} review score`"
                >
                  <template #heading>
                    <strong class="review-dimension__label">
                      {{ dimensionPresentation(dimension.dimension).label }}
                    </strong>
                  </template>
                </DataProductReviewScore>
                <ChevronDown aria-hidden="true" />
              </summary>
              <div class="review-explanation">
                <p class="review-motivation">{{ dimension.motivation }}</p>
                <h3>Score explanation</h3>
                <p class="review-meta">
                  Confidence: {{ dimension.confidence
                  }}<span v-if="dimension.provisional"> · Provisional score</span>
                </p>
                <dl>
                  <div v-for="criterion in dimension.criteria" :key="criterion.id">
                    <dt>
                      {{ criterionLabel(criterion.id) }} ·
                      {{
                        criterion.score === null
                          ? criterion.assessment
                          : `${criterion.score.toFixed(1)} / 10`
                      }}
                    </dt>
                    <dd>{{ criterion.finding }}</dd>
                  </div>
                </dl>
                <template v-if="dimension.evidence_gaps.length">
                  <h3>Evidence gaps</h3>
                  <ul>
                    <li v-for="(gap, index) in dimension.evidence_gaps" :key="index">{{ gap }}</li>
                  </ul>
                </template>
              </div>
            </details>
          </div>
        </section>
        <aside class="review-sidebar">
          <section class="review-panel" aria-labelledby="review-improvements-title">
            <h2 id="review-improvements-title">Suggested improvements</h2>
            <p class="review-meta">Recommendations for the next review</p>
            <ol v-if="improvements.length" class="review-improvements">
              <li v-for="(item, index) in improvements" :key="item">
                <span class="review-improvements__number" aria-hidden="true">{{ index + 1 }}</span>
                <p>{{ item }}</p>
              </li>
            </ol>
            <p v-else class="review-meta">No suggested improvements recorded.</p>
            <div class="review-notice review-guidance">
              <Info aria-hidden="true" />
              <p>
                Addressing these recommendations can help improve the next review. Agent scores are
                advisory. Publication requirements still apply.
              </p>
            </div>
          </section>
        </aside>
      </div>
      <DataProductReviewHistory
        v-if="data.selected"
        :rows="data.history"
        :selected-id="data.selected.id"
        :total="data.total"
        :offset="offset"
        :loading="loading"
        @select="load($event)"
        @paginate="load(data.selected.id, $event)"
      />
    </div>
  </MarketplacePage>
</template>

<style scoped>
.review-content,
.review-sidebar {
  display: grid;
  align-content: start;
  gap: var(--layout-card-gap);
}
.review-grid {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(0, 1fr);
  align-items: start;
  gap: var(--layout-card-gap);
}
.review-panel {
  min-width: 0;
  padding: var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  overflow-wrap: anywhere;
}
.review-panel h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
.review-panel h3 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-small);
}
.review-title,
.review-retry {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}
.review-notice {
  margin-block: 0;
  padding: var(--space-3);
  border-radius: var(--radius-card);
  background: var(--status-info-bg);
  color: var(--status-info);
  font-size: var(--font-size-small);
}
.review-notice button {
  margin-inline-start: var(--space-2);
}
.review-meta {
  margin: var(--space-1) 0 var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.review-section-heading {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2) var(--space-3);
}
.review-section-heading .review-meta {
  margin-bottom: 0;
}
.review-legend {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.review-legend :deep(.marketplace-status-badge) {
  padding-inline: 0;
  background: transparent;
  font-weight: var(--font-weight-medium);
}
.review-legend :deep(.marketplace-status-badge__indicator) {
  width: var(--space-3);
  height: var(--space-3);
}
.review-dimensions {
  margin-top: var(--space-4);
}
.review-dimension {
  border-top: 1px solid var(--border-default);
}
.review-dimension--danger {
  --review-dimension-color: var(--status-danger);
  --review-dimension-background: var(--status-danger-bg);
}
.review-dimension--warning {
  --review-dimension-color: var(--status-warning);
  --review-dimension-background: var(--status-warning-bg);
}
.review-dimension--success {
  --review-dimension-color: var(--status-success);
  --review-dimension-background: var(--status-success-bg);
}
.review-dimension summary {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: start;
  gap: var(--space-3);
  padding-block: var(--space-5);
  cursor: pointer;
}
.review-dimension summary::-webkit-details-marker {
  display: none;
}
.review-dimension summary > svg {
  width: var(--space-4);
  height: var(--space-4);
}
.review-dimension[open] summary > svg:last-child {
  transform: rotate(180deg);
}
/* Category icons reinforce the textual score state without replacing it. */
.review-dimension summary > .review-dimension__icon {
  box-sizing: content-box;
  padding: var(--space-3);
  border-radius: var(--radius-card);
  background: var(--review-dimension-background, var(--status-info-bg));
  color: var(--review-dimension-color, var(--status-info));
}
.review-dimension__label {
  color: var(--fg-heading);
}
.review-motivation,
.review-explanation dd {
  color: var(--fg-secondary);
}
.review-explanation {
  padding: 0 0 var(--space-5) calc(var(--space-4) + var(--space-5) + var(--space-3));
  line-height: var(--line-height-body);
}
.review-motivation {
  margin-top: 0;
  max-width: var(--editor-form-max-width);
}
.review-explanation dl {
  display: grid;
  gap: var(--space-2);
}
.review-explanation dt {
  font-weight: 600;
}
.review-explanation dd {
  margin-inline-start: 0;
}
.review-explanation ul {
  padding-inline-start: var(--space-5);
}
.review-improvements {
  padding: 0;
  margin: 0 0 var(--space-4);
  list-style: none;
}
.review-improvements li {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  align-items: start;
  gap: var(--space-3);
  padding-block: var(--space-4);
  border-top: var(--border-width) solid var(--border-default);
}
.review-improvements li:first-child {
  border-top: 0;
  padding-top: var(--space-2);
}
.review-improvements p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.review-improvements__number {
  display: grid;
  width: var(--space-6);
  height: var(--space-6);
  place-items: center;
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  color: var(--brand-text);
  font-weight: var(--font-weight-semibold);
}
.review-guidance {
  display: flex;
  align-items: start;
  gap: var(--space-2);
  line-height: var(--line-height-body);
}
.review-guidance svg {
  width: var(--space-4);
  height: var(--space-4);
  flex-shrink: 0;
}
.review-guidance p {
  margin: 0;
}
@media (width <= 480px) {
  .review-dimension summary {
    grid-template-columns: minmax(0, 1fr) auto;
    gap: var(--space-2);
  }
  .review-dimension summary > .review-dimension__icon {
    display: none;
  }
  .review-panel {
    padding: var(--space-4);
  }
  .review-explanation {
    padding-inline-start: 0;
  }
}
@media (width <= 800px) {
  .review-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

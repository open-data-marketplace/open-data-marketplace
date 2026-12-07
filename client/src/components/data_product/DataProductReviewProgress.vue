<script setup lang="ts">
import { CheckCircle2, Circle, Clock, LoaderCircle, X } from '@lucide/vue';
import { computed, nextTick, ref, watch } from 'vue';
import { useTrackedProductReview } from '../../composables/useProductReviewProgress';
import { getDataProductReviews, REVIEW_DIMENSIONS } from '../../services/dataProductReviews';
import type { ProductReviewSummary } from '../../services/generated/product_review_summary';

const submission = useTrackedProductReview();
const review = ref<ProductReviewSummary | null>(null);
const productName = ref('');
const unavailable = ref(false);
const expanded = ref(false);
const trigger = ref<HTMLButtonElement | null>(null);
const panel = ref<HTMLElement | null>(null);
const closeButton = ref<HTMLButtonElement | null>(null);
const panelTop = ref(0);
const active = computed(
  () => review.value?.status === 'queued' || review.value?.status === 'running',
);
const reviewed = computed(() => review.value?.dimensions_completed ?? 0);

function updatePosition() {
  // Match the header's current height and keep the pop-up below the toolbar after scrolling.
  panelTop.value = Math.max(0, trigger.value?.getBoundingClientRect().bottom ?? 0);
}

async function open(focus = false) {
  // A background update may announce itself without moving focus away from the current task.
  expanded.value = true;
  await nextTick();
  if (!expanded.value || !panel.value) return;
  updatePosition();
  if (!panel.value.matches(':popover-open')) panel.value.showPopover?.();
  if (focus) closeButton.value?.focus();
}

function hide(restoreFocus = false) {
  // Hide the panel while retaining progress and the user's ability to reopen it.
  expanded.value = false;
  panel.value?.hidePopover?.();
  if (restoreFocus) trigger.value?.focus();
}

function toggle() {
  // Keep the launcher available after dismissal and at terminal states.
  if (expanded.value) hide();
  else void open(true);
}

function escape(event: KeyboardEvent) {
  // The manual popover owns Escape only while focus is within its controls.
  if (!expanded.value) return;
  event.preventDefault();
  event.stopPropagation();
  hide(true);
}

watch(
  submission ?? ref(null),
  (target, _, onCleanup) => {
    hide();
    review.value = null;
    productName.value = '';
    unavailable.value = false;
    if (!target) return;
    const controller = new AbortController();
    let timer: number | undefined;
    let reviewId: number | undefined;

    async function poll() {
      // Once resolved, a stable review ID fences polling from newer submissions of the same Product.
      if (!target) return;
      try {
        const result = await getDataProductReviews(target.productId, {
          summaryOnly: true,
          ...(reviewId ? { reviewId } : target),
          signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        unavailable.value = false;
        if (!result.selected) {
          if (reviewId) {
            // The reviewed entry was removed while the panel was open.
            hide();
            review.value = null;
          }
          return;
        }
        review.value = result.selected;
        productName.value = result.product_name;
        if (!reviewId) {
          reviewId = result.selected.id;
          void open();
        }
        if (!active.value) return;
      } catch {
        if (controller.signal.aborted) return;
        unavailable.value = true;
      }
      timer = window.setTimeout(poll, 2000);
    }

    // Session changes cancel both the active read and any scheduled request.
    window.addEventListener('resize', updatePosition);
    window.addEventListener('scroll', updatePosition, { passive: true });
    onCleanup(() => {
      controller.abort();
      window.clearTimeout(timer);
      window.removeEventListener('resize', updatePosition);
      window.removeEventListener('scroll', updatePosition);
    });
    void poll();
  },
  { immediate: true },
);
</script>

<template>
  <div v-if="review && submission" class="review-progress">
    <button
      ref="trigger"
      class="icon-button review-progress__trigger"
      type="button"
      aria-label="Data Product review progress"
      aria-controls="review-progress-panel"
      :aria-expanded="expanded"
      title="Data Product review progress"
      @click="toggle"
      @keydown.esc="escape"
    >
      <Clock aria-hidden="true" />
      <span v-if="active" class="review-progress__indicator" aria-hidden="true" />
    </button>

    <section
      id="review-progress-panel"
      ref="panel"
      popover="manual"
      class="review-progress__panel"
      aria-labelledby="review-progress-title"
      :style="{ '--review-progress-top': `${panelTop}px` }"
      :hidden="!expanded"
      @keydown.esc="escape"
    >
      <header class="review-progress__header">
        <div>
          <h2 id="review-progress-title">Data Product review</h2>
          <p>{{ productName }}</p>
        </div>
        <button
          ref="closeButton"
          class="icon-button review-progress__close"
          type="button"
          aria-label="Hide review progress"
          @click="hide(true)"
        >
          <X aria-hidden="true" />
        </button>
      </header>
      <p class="review-progress__count" role="status">
        {{ reviewed }} of {{ REVIEW_DIMENSIONS.length }} prompts complete
      </p>
      <progress
        class="review-progress__bar"
        :value="reviewed"
        :max="REVIEW_DIMENSIONS.length"
        aria-label="Review prompts completed"
      />
      <ol class="review-progress__steps">
        <li v-for="(dimension, index) in REVIEW_DIMENSIONS" :key="dimension.id">
          <CheckCircle2
            v-if="index < reviewed"
            class="review-progress__complete"
            aria-hidden="true"
          />
          <LoaderCircle
            v-else-if="index === reviewed && review.status === 'running'"
            class="review-progress__running"
            aria-hidden="true"
          />
          <Circle v-else class="review-progress__waiting" aria-hidden="true" />
          <span>{{ dimension.label }}</span>
          <span v-if="index < reviewed" class="sr-only">Complete</span>
          <span
            v-else-if="index === reviewed && review.status === 'running'"
            class="review-progress__step-status"
            >Running</span
          >
          <span v-else-if="active" class="sr-only">Queued</span>
        </li>
      </ol>
      <footer class="review-progress__footer">
        <p v-if="unavailable" role="status">Progress is temporarily unavailable.</p>
        <p v-else-if="review.status === 'failed'" role="status">
          The review could not be completed.
        </p>
        <p v-else-if="review.status === 'completed'" role="status">Review complete.</p>
        <p v-else>Review continues in the background.</p>
        <a
          v-if="!active"
          :href="`#products/${submission.productId}/review?review=${review.id}`"
          @click="hide()"
          >View review</a
        >
        <button v-else class="review-progress__hide" type="button" @click="hide(true)">Hide</button>
      </footer>
    </section>
  </div>
</template>

<style scoped>
.review-progress {
  display: flex;
}
.review-progress__trigger {
  position: relative;
}
.review-progress__trigger svg,
.review-progress__header svg,
.review-progress__steps svg {
  width: var(--space-4);
  height: var(--space-4);
}
.review-progress__indicator {
  position: absolute;
  inset-block-start: var(--space-2);
  inset-inline-end: var(--space-2);
  width: var(--space-2);
  height: var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--brand-orange);
}
.review-progress__panel {
  position: fixed;
  inset: calc(var(--review-progress-top) + var(--space-1)) var(--app-page-padding) auto auto;
  width: min(var(--review-progress-width), calc(100vw - 2 * var(--app-page-padding)));
  max-height: calc(100dvh - var(--review-progress-top) - var(--space-3));
  padding: var(--space-4);
  margin: 0;
  overflow: auto;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-heading);
  box-shadow: var(--typeahead-shadow);

  /* Keep this anchored utility compact while leaving room for the longest dimension. */
  --review-progress-width: 24rem;
}
.review-progress__header,
.review-progress__footer {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-2);
}
.review-progress__header h2,
.review-progress__header p,
.review-progress__footer p {
  margin: 0;
}
.review-progress__header h2 {
  font-size: var(--font-size-card-title);
}
.review-progress__header p,
.review-progress__footer {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.review-progress__count {
  margin: var(--space-3) 0 var(--space-1);
  font-size: var(--font-size-small);
  font-weight: 600;
}
.review-progress__bar {
  display: block;
  width: 100%;
  height: var(--space-2);
  overflow: hidden;
  border: 0;
  border-radius: var(--radius-pill);
  background: var(--border-default);
  accent-color: var(--brand-orange);
}
.review-progress__bar::-webkit-progress-bar {
  border-radius: var(--radius-pill);
  background: var(--border-default);
}
.review-progress__bar::-webkit-progress-value {
  border-radius: var(--radius-pill);
  background: var(--brand-orange);
}
.review-progress__bar::-moz-progress-bar {
  border-radius: var(--radius-pill);
  background: var(--brand-orange);
}
.review-progress__steps {
  padding: 0;
  margin: var(--space-2) 0;
  list-style: none;
}
.review-progress__steps li {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
  padding-block: var(--space-2);
  border-bottom: 1px solid var(--border-default);
  font-size: var(--font-size-small);
}
.review-progress__steps svg {
  flex: 0 0 auto;
}
.review-progress__complete {
  color: var(--status-success);
}
.review-progress__running {
  color: var(--brand-orange);
}
.review-progress__waiting,
.review-progress__step-status {
  color: var(--fg-secondary);
}
.review-progress__step-status {
  margin-inline-start: auto;
}
.review-progress__footer {
  align-items: baseline;
}
.review-progress__footer a,
.review-progress__hide {
  flex: 0 0 auto;
  color: var(--link-color);
}
.review-progress__hide {
  padding: 0;
  border: 0;
  background: transparent;
  font: inherit;
  text-decoration: underline;
  cursor: pointer;
}
@media (width <= 540px) {
  .review-progress .icon-button.review-progress__trigger,
  .review-progress .icon-button.review-progress__close {
    display: inline-grid;
  }
}
@media (prefers-reduced-motion: no-preference) {
  .review-progress__running {
    animation: review-prompt-spin 1.2s linear infinite;
  }
}
@keyframes review-prompt-spin {
  to {
    transform: rotate(1turn);
  }
}
</style>

<script setup lang="ts">
import { computed } from 'vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import { reviewScorePresentation } from './reviewScore';

const props = withDefaults(
  defineProps<{
    score: number | null | undefined;
    label: string;
    variant?: 'overall' | 'dimension';
  }>(),
  { variant: 'dimension' },
);
const presentation = computed(() => reviewScorePresentation(props.score));
</script>

<template>
  <div
    class="review-score"
    :class="[
      `review-score--${variant}`,
      presentation ? `review-score--${presentation.tone}` : 'review-score--unavailable',
    ]"
  >
    <div v-if="$slots.heading" class="review-score__heading"><slot name="heading" /></div>
    <div v-if="presentation" class="review-score__reading">
      <strong :class="variant === 'overall' ? 'review-average' : 'review-dimension__score'">
        {{ presentation.display }} / 10
      </strong>
      <MarketplaceStatusBadge :label="presentation.label" :tone="presentation.tone" />
    </div>
    <span v-else class="review-score__unavailable">Not assessed</span>
    <div v-if="presentation" class="review-score__bar">
      <span v-if="variant === 'overall'" class="review-score__label">Overall review score</span>
      <div class="review-score__track">
        <span
          class="review-score__progress"
          role="progressbar"
          :aria-label="label"
          aria-valuemin="0"
          aria-valuemax="10"
          :aria-valuenow="presentation.value"
          :aria-valuetext="`${presentation.display} out of 10: ${presentation.label}`"
        >
          <span :style="{ width: `${presentation.percentage}%` }" />
        </span>
        <div v-if="variant === 'overall'" class="review-score__scale" aria-hidden="true">
          <span>0</span><span>5</span><span>10</span>
        </div>
      </div>
      <span v-if="variant === 'dimension'" class="review-score__percentage" aria-hidden="true">
        {{ presentation.percentage }}%
      </span>
    </div>
  </div>
</template>

<style scoped>
.review-score {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-2) var(--space-3);
  min-width: 0;
}
.review-score--danger {
  --review-score-color: var(--status-danger);
  --review-score-background: var(--status-danger-bg);
  --review-score-fill: color-mix(in srgb, var(--status-danger) 80%, var(--bg-surface));
}
.review-score--warning {
  --review-score-color: var(--status-warning);
  --review-score-background: var(--status-warning-bg);
  --review-score-fill: color-mix(in srgb, var(--status-warning) 80%, var(--bg-surface));
}
.review-score--success {
  --review-score-color: var(--status-success);
  --review-score-background: var(--status-success-bg);
  --review-score-fill: color-mix(in srgb, var(--status-success) 70%, var(--status-info));
}
.review-score__heading {
  grid-column: 1;
  min-width: 0;
}
.review-score__reading {
  display: flex;
  grid-column: 2;
  grid-row: 1;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: var(--space-2);
}
.review-dimension__score {
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-sm);
  background: var(--review-score-background);
  color: var(--review-score-color);
  font-size: var(--font-size-small);
  white-space: nowrap;
}
.review-score__bar {
  display: flex;
  grid-column: 1 / -1;
  align-items: start;
  gap: var(--space-3);
  min-width: 0;
}
.review-score__track {
  min-width: 0;
  flex: 1;
}
.review-score__progress,
.review-score__progress > span {
  display: block;
  height: var(--space-3);
  border-radius: var(--radius-pill);
}
.review-score__progress {
  margin-top: var(--space-1);
  overflow: hidden;
  background: var(--border-subtle);
}
.review-score__progress > span {
  background: var(--review-score-fill);
}
.review-score__percentage,
.review-score__scale {
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.review-score__scale {
  display: flex;
  justify-content: space-between;
  margin-top: var(--space-1);
}
.review-score__label {
  color: var(--fg-heading);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.review-score--overall {
  align-items: start;
  column-gap: var(--space-5);
}
.review-score--overall .review-score__reading {
  display: grid;
  grid-row: 1 / span 2;
  justify-items: end;
}
.review-average {
  color: var(--review-score-color);
  font-size: var(--font-size-hero);
  line-height: var(--line-height-page-title);
  white-space: nowrap;
}
.review-score--overall .review-score__bar {
  grid-column: 1;
  margin-top: var(--space-2);
}
.review-score__unavailable {
  grid-column: 2;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
@media (width <= 600px) {
  .review-score {
    grid-template-columns: minmax(0, 1fr);
  }
  .review-score__reading,
  .review-score--overall .review-score__reading {
    grid-column: 1;
    grid-row: auto;
    justify-content: start;
    justify-items: start;
  }
  .review-score--overall .review-score__reading {
    display: flex;
  }
  .review-score__unavailable {
    grid-column: 1;
  }
  .review-score__bar {
    flex-wrap: wrap;
  }
  .review-score__label {
    width: 100%;
  }
}
</style>

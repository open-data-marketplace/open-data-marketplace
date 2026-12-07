<script setup lang="ts">
import { computed } from 'vue';
import type { DataQualityScoreSummary } from '../../services/generated/data_quality_score_summary';
import { qualityScore } from './qualityPresentation';
import './qualitySummary.css';

// Product and Asset wrappers own fetching and navigation; this card only presents evidence.
const props = withDefaults(
  defineProps<{
    assessment: Pick<
      DataQualityScoreSummary,
      | 'score'
      | 'coverage'
      | 'rag_status'
      | 'total_checks'
      | 'passed_checks'
      | 'warned_checks'
      | 'failed_checks'
    > | null;
    loading: boolean;
    error: string;
    detailsHref?: string;
    showUnknownMetrics?: boolean;
    compactWhenEmpty?: boolean;
    compact?: boolean;
  }>(),
  { showUnknownMetrics: false, compactWhenEmpty: false, compact: false },
);
defineEmits<{ retry: []; details: [] }>();
// Assets with no configured checks keep a concise status while evidence gaps remain visible.
const compactEmpty = computed(
  () =>
    props.compactWhenEmpty &&
    (!props.assessment || (props.assessment.total_checks === 0 && props.assessment.score === null)),
);
const statusLabel = computed(() => {
  switch (props.assessment?.rag_status) {
    case 'green':
      return 'Healthy';
    case 'amber':
      return 'Needs attention';
    case 'red':
      return 'Critical';
    default:
      return props.assessment?.score == null ? 'Not assessed' : 'Insufficient coverage';
  }
});
</script>
<template>
  <article class="data-quality-card" :class="{ 'data-quality-card--compact': compact }">
    <header class="data-quality-card__header">
      <h2><slot name="heading-icon" />Data quality</h2>
      <a
        v-if="detailsHref"
        class="data-quality-card__link"
        :href="detailsHref"
        aria-label="View quality details"
        @click="$emit('details')"
        >{{ compact ? 'Details' : 'View quality details' }} <span aria-hidden="true">→</span></a
      >
      <button
        v-else
        class="data-quality-card__link"
        aria-label="View quality details"
        type="button"
        @click="$emit('details')"
      >
        {{ compact ? 'Details' : 'View quality details' }} <span aria-hidden="true">→</span>
      </button>
    </header>
    <div v-if="loading" class="data-quality-card__state" role="status">
      <span class="sr-only">Loading quality assessment</span>
      <span class="data-quality-card__skeleton data-quality-card__skeleton--score" />
      <span class="data-quality-card__skeleton data-quality-card__skeleton--metrics" />
    </div>
    <div v-else-if="error" class="data-quality-card__state" role="alert">
      <span>{{ error }}</span
      ><button class="data-quality-card__retry" type="button" @click="$emit('retry')">Retry</button>
    </div>
    <template v-else-if="assessment">
      <div class="data-quality-card__score">
        <!-- Without a score, the status badge already explains that quality is not assessed. -->
        <strong v-if="assessment.score != null">{{ qualityScore(assessment.score) }}</strong>
        <span
          class="data-quality-card__badge"
          :class="`data-quality-card__badge--${assessment.rag_status}`"
        >
          <span class="data-quality-card__dot" aria-hidden="true" />{{ statusLabel }}
        </span>
      </div>
      <div
        v-if="assessment.score !== null"
        class="data-quality-card__progress"
        role="progressbar"
        :aria-label="`Data quality score ${qualityScore(assessment.score)}`"
        aria-valuemin="0"
        aria-valuemax="100"
        :aria-valuenow="Number(assessment.score)"
      >
        <span
          :class="`data-quality-card__progress-fill data-quality-card__progress-fill--${assessment.rag_status}`"
          :style="{ width: `${Math.min(100, Math.max(0, Number(assessment.score)))}%` }"
        />
      </div>
      <div
        v-if="!compactEmpty && (assessment.score !== null || showUnknownMetrics)"
        class="data-quality-card__metrics"
        aria-label="Data quality metrics"
      >
        <div>
          <strong>{{ assessment.total_checks }}</strong
          ><span>{{ compact && assessment.total_checks === 1 ? 'check' : 'checks' }}</span>
        </div>
        <div>
          <strong>{{ assessment.passed_checks }}</strong
          ><span>passed</span>
        </div>
        <div>
          <strong>{{ assessment.warned_checks }}</strong
          ><span>{{ compact && assessment.warned_checks === 1 ? 'warning' : 'warnings' }}</span>
        </div>
        <div>
          <strong>{{ assessment.failed_checks }}</strong
          ><span>failed</span>
        </div>
        <div v-if="!compact">
          <strong>{{ qualityScore(assessment.coverage) }}</strong
          ><span>coverage</span>
        </div>
      </div>
      <slot v-if="assessment.score !== null" name="footnote" />
      <slot v-else-if="!compactEmpty" name="empty"
        ><p class="data-quality-card__empty">Quality assessments are unavailable.</p></slot
      >
      <slot v-if="!compactEmpty" name="context" />
    </template>
    <div v-else class="data-quality-card__state">
      <strong>Not assessed</strong
      ><span v-if="!compactEmpty">Quality assessments are unavailable.</span>
    </div>
    <slot />
  </article>
</template>

<script setup lang="ts">
import type { DataQualityAssetAggregate } from '../../services/dataQuality';
import DataQualitySummaryCard from './DataQualitySummaryCard.vue';
import { computed } from 'vue';
import { ShieldCheck } from '@lucide/vue';
import { qualityDate, qualityScore } from './qualityPresentation';
const props = defineProps<{
  assetId: number;
  assessment: DataQualityAssetAggregate | null;
  loading: boolean;
  error: string;
}>();
defineEmits<{ retry: []; details: [] }>();
// Keep the scan timestamp exact in the tooltip while the compact row presents its calendar date.
const executionDay = computed(() => {
  const value = props.assessment?.latest_execution_at;
  if (!value) return '';
  const date = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`);
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(date);
});
</script>
<template>
  <DataQualitySummaryCard
    :assessment="assessment"
    :loading="loading"
    :error="error"
    :details-href="`#assets/${assetId}?tab=data-quality`"
    :compact="assessment?.score != null"
    compact-when-empty
    show-unknown-metrics
    @retry="$emit('retry')"
    @details="$emit('details')"
  >
    <template v-if="assessment?.score != null" #heading-icon
      ><ShieldCheck class="data-quality-card__icon" aria-hidden="true"
    /></template>
    <template #empty>
      <p class="data-quality-card__empty">
        {{
          assessment?.total_checks
            ? 'Checks are configured, but usable current evidence is unavailable.'
            : 'No active checks in this physical hierarchy.'
        }}
      </p>
    </template>
    <template #context>
      <div :class="{ 'data-quality-card__compact-context': assessment?.score != null }">
        <!-- Coverage and execution share a quiet metadata row on scored Asset summaries. -->
        <p
          v-if="assessment?.score != null"
          class="data-quality-card__footnote data-quality-card__meta"
        >
          <span>{{ qualityScore(assessment.coverage) }} coverage</span>
          <span v-if="assessment.latest_execution_at">
            ·
            <time
              :datetime="assessment.latest_execution_at"
              :title="`Last execution ${qualityDate(assessment.latest_execution_at)}`"
              :aria-label="`Last execution ${qualityDate(assessment.latest_execution_at)}`"
              >{{ executionDay }}</time
            ></span
          >
        </p>
        <p v-if="assessment" class="data-quality-card__footnote">
          {{
            assessment.aggregation_type === 'aggregated'
              ? `Aggregated from ${assessment.contributing_descendant_assets} descendant physical assets${assessment.direct.total_checks ? ' and this asset' : ''}`
              : 'Based on checks on this asset'
          }}
        </p>
        <p
          v-if="assessment && (assessment.error_checks || assessment.missing_checks)"
          class="data-quality-card__footnote"
        >
          {{ assessment.error_checks }} errors · {{ assessment.missing_checks }} missing/stale
          results
        </p>
        <p
          v-if="assessment?.latest_execution_at && assessment.score == null"
          class="data-quality-card__footnote"
        >
          Last execution {{ qualityDate(assessment.latest_execution_at) }}
        </p>
      </div>
    </template>
  </DataQualitySummaryCard>
</template>

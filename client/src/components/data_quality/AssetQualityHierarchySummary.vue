<script setup lang="ts">
import { computed } from 'vue';
import type { DataQualityAssetAggregate } from '../../services/dataQuality';
import type { DataQualityAssessmentRead } from '../../services/generated/data_quality_assessment_read';
import MarketplaceLoadingRows from '../shared/MarketplaceLoadingRows.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import { qualityDate, qualityScore, qualityStatus, qualityTone } from './qualityPresentation';
const props = defineProps<{
  assetId: number;
  assessment: DataQualityAssetAggregate | null;
  directAssessment?: DataQualityAssessmentRead | null;
  assetType?: string;
  latestExecutionAt?: string | null;
  loading: boolean;
  error: string;
}>();
defineEmits<{ retry: []; page: [offset: number] }>();
const quality = computed(() => props.assessment ?? props.directAssessment);
const direct = computed(() => props.assessment?.direct ?? props.directAssessment);
const equalScores = computed(
  () =>
    quality.value?.score != null &&
    direct.value?.score != null &&
    Number(quality.value.score) === Number(direct.value.score),
);
const statusLabel = computed(() =>
  quality.value?.rag_status === 'unknown' && quality.value.score != null
    ? 'Insufficient coverage'
    : qualityStatus(quality.value?.rag_status ?? 'unknown'),
);
const showContributors = computed(
  () =>
    props.assessment &&
    props.assessment.contributing_assets > 0 &&
    (props.assetType !== 'column' || props.assessment.contributing_descendant_assets > 0),
);
</script>
<template>
  <section class="asset-quality__card asset-quality__hierarchy" aria-label="Data quality summary">
    <header>
      <div>
        <h2>Data quality</h2>
        <p class="asset-quality__muted">
          {{
            assetType === 'column' && !assessment?.contributing_descendant_assets
              ? 'Direct quality for this column.'
              : assessment
                ? 'Effective quality across physical containment.'
                : 'Direct quality for this asset.'
          }}
        </p>
      </div>
    </header>
    <MarketplaceLoadingRows v-if="loading" label="Loading current quality…" :rows="3" compact />
    <div v-else-if="error" role="alert">
      {{ error }}
      <button class="button button-secondary" @click="$emit('retry')">Retry current quality</button>
    </div>
    <template v-else>
      <!-- Place the current score, coverage and execution context in one scannable band. -->
      <div class="asset-quality__snapshot">
        <div class="asset-quality__score">
          <strong>{{ qualityScore(quality?.score) }}</strong>
          <MarketplaceStatusBadge
            :label="statusLabel"
            :tone="qualityTone(quality?.rag_status)"
            with-indicator
          />
        </div>
        <dl class="asset-quality__metrics">
          <div v-if="quality">
            <dt>Coverage</dt>
            <dd>{{ qualityScore(quality.coverage) }}</dd>
          </div>
          <div>
            <dt>Active checks</dt>
            <dd>{{ quality?.total_checks ?? 0 }}</dd>
          </div>
          <div>
            <dt>Passed</dt>
            <dd>{{ quality?.passed_checks ?? 0 }}</dd>
          </div>
          <div>
            <dt>Warnings</dt>
            <dd>{{ quality?.warned_checks ?? 0 }}</dd>
          </div>
          <div>
            <dt>Failed</dt>
            <dd>{{ quality?.failed_checks ?? 0 }}</dd>
          </div>
        </dl>
        <p class="asset-quality__timestamp">
          <span>Last execution</span>
          <strong>{{
            qualityDate(assessment ? assessment.latest_execution_at : latestExecutionAt)
          }}</strong>
        </p>
      </div>
      <div
        v-if="quality?.score != null"
        class="asset-quality__progress"
        :class="`asset-quality__progress--${quality.rag_status}`"
        role="progressbar"
        aria-label="Current data quality score"
        :aria-valuenow="Number(quality.score)"
        aria-valuemin="0"
        aria-valuemax="100"
      >
        <span :style="{ width: `${quality.score}%` }" />
      </div>
      <p v-if="!quality?.total_checks" class="asset-quality__muted">
        No active quality checks are configured in this physical scope.
      </p>
      <p v-else-if="quality.score == null" class="asset-quality__muted">
        Checks are configured, but no usable current assessment is available.
      </p>
      <p
        v-if="quality && (quality.error_checks || quality.missing_checks)"
        class="asset-quality__muted"
      >
        {{ quality.error_checks }} technical errors · {{ quality.missing_checks }} missing or stale
        results. These are not passing checks.
      </p>
      <p
        v-if="quality?.total_checks && Number(quality.coverage) < 100"
        class="asset-quality__muted"
      >
        Partial coverage: some active checks do not have usable current evidence.
      </p>
      <p v-if="assessment && equalScores" class="asset-quality__comparison">
        Effective and direct scores are identical:
        {{
          assessment.contributing_descendant_assets
            ? 'contained evidence is included in the effective scope.'
            : `all contributing checks are on this ${assetType === 'column' ? 'column' : 'asset'}.`
        }}
      </p>
      <p
        v-else-if="assessment && (assessment.score !== null || assessment.direct.score !== null)"
        class="asset-quality__comparison"
      >
        Effective quality: <strong>{{ qualityScore(assessment.score) }}</strong> · Direct quality:
        <strong>{{ qualityScore(assessment.direct.score) }}</strong
        >. The effective result includes valid physical descendants.
      </p>
    </template>
    <div v-if="assessment && !error" class="asset-quality__summary-actions">
      <details class="asset-quality__explanation">
        <summary>
          <span class="asset-quality__explanation-show">How is this score calculated?</span>
          <span class="asset-quality__explanation-hide">Hide score explanation</span>
        </summary>
        <div class="asset-quality__explanation-content">
          <h3>This asset's results</h3>
          <p>
            <template v-if="assessment.direct.score !== null">
              This asset's own quality score is
              <strong>{{ qualityScore(assessment.direct.score) }}</strong
              >.
            </template>
            <template v-else
              >This asset has no score because usable evidence is unavailable.</template
            >
            Of {{ assessment.direct.total_checks }} active checks on this asset,
            {{ assessment.direct.passed_checks }} passed,
            {{ assessment.direct.warned_checks }} raised a warning and
            {{ assessment.direct.failed_checks }} failed.
          </p>
          <h3>How the calculation works</h3>
          <p>Each usable check earns points: <strong>Pass = 100, Warn = 50, Fail = 0</strong>.</p>
          <p class="asset-quality__formula">
            The score is a weighted average:
            <strong
              >add up each check's points multiplied by its weight, then divide by the total weight
              of those checks</strong
            >.
          </p>
          <ul>
            <li>A larger weight gives a check more influence; severity is a separate setting.</li>
            <li>
              This is not the percentage of records that are correct or the percentage of checks
              that passed.
            </li>
            <li>
              Measurements determine a check's outcome against its thresholds; they are not averaged
              directly. For example, a completeness measurement in the warning range earns 50
              points, not its measured percentage. Zero duplicate records can earn a Pass.
            </li>
          </ul>
          <h3>What coverage means</h3>
          <p>
            Evidence coverage on this asset is
            <strong>{{ qualityScore(assessment.direct.coverage) }}</strong
            >: the share of active checks with usable, fresh Pass, Warn or Fail results from
            completed executions. Errors and missing or stale results are excluded from the score
            and reduce coverage. Coverage does not describe how many records or fields have been
            checked.
          </p>
          <h3>Which assets contribute?</h3>
          <p>
            <template v-if="assessment.contributing_descendant_assets">
              The effective score above also includes weighted checks from
              {{ assessment.contributing_descendant_assets }} descendant assets out of
              {{ assessment.descendant_assets }} descendants in scope; it does not average asset
              scores.
            </template>
            <template v-else>
              None of the {{ assessment.descendant_assets }} descendants in scope contribute active
              checks, so the effective score above is based only on this asset's checks.
            </template>
          </p>
          <p class="asset-quality__muted">
            The persisted score trend remains direct evidence for this asset. Table checks and
            execution outcomes include the valid contained scope; lineage and dependencies are
            excluded.
          </p>
        </div>
      </details>
      <details v-if="showContributors" class="asset-quality__explanation">
        <summary>Contributing asset evidence</summary>
        <MarketplaceLoadingRows v-if="loading" label="Loading contributors…" :rows="2" compact />
        <p v-else-if="!assessment.contributing_assets">
          No active checks in this physical hierarchy.
        </p>
        <div v-else class="asset-quality__table-wrap">
          <table>
            <caption class="sr-only">
              Assets with active checks contributing to effective quality
            </caption>
            <thead>
              <tr>
                <th>Data asset</th>
                <th>Type</th>
                <th>Direct score</th>
                <th>Status</th>
                <th>Checks</th>
                <th>Coverage</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in assessment.assets" :key="item.asset_id">
                <td>
                  <a :href="`#assets/${item.asset_id}?tab=data-quality`">{{ item.name }}</a
                  ><span v-if="item.asset_id === assetId"> (this asset)</span>
                </td>
                <td>{{ item.asset_type_name }}</td>
                <td>{{ qualityScore(item.quality.score) }}</td>
                <td>
                  <MarketplaceStatusBadge
                    :label="qualityStatus(item.quality.rag_status)"
                    :tone="qualityTone(item.quality.rag_status)"
                    with-indicator
                  />
                </td>
                <td>{{ item.quality.total_checks }}</td>
                <td>{{ qualityScore(item.quality.coverage) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <nav
          v-if="assessment.contributing_assets > assessment.limit"
          class="asset-quality__pagination"
          aria-label="Contributing Asset pages"
        >
          <button
            class="button button-secondary"
            :disabled="loading || assessment.offset === 0"
            @click="$emit('page', assessment.offset - assessment.limit)"
          >
            Previous Assets
          </button>
          <span
            >{{ assessment.offset + 1 }}–{{
              Math.min(assessment.offset + assessment.limit, assessment.contributing_assets)
            }}
            of {{ assessment.contributing_assets }}</span
          >
          <button
            class="button button-secondary"
            :disabled="
              loading || assessment.offset + assessment.limit >= assessment.contributing_assets
            "
            @click="$emit('page', assessment.offset + assessment.limit)"
          >
            Next Assets
          </button>
        </nav>
      </details>
    </div>
  </section>
</template>
<style scoped>
.asset-quality__hierarchy {
  display: grid;
  gap: var(--space-3);
}
.asset-quality__snapshot {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2) var(--space-4);
}
.asset-quality__hierarchy .asset-quality__score,
.asset-quality__hierarchy .asset-quality__progress,
.asset-quality__hierarchy .asset-quality__metrics,
.asset-quality__hierarchy header,
.asset-quality__hierarchy header p {
  margin: 0;
}
.asset-quality__hierarchy .asset-quality__metrics {
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 5rem), 1fr));
  flex: 1 1 28rem;
  gap: var(--space-1);
}
.asset-quality__snapshot .asset-quality__timestamp {
  display: grid;
  gap: var(--space-1);
  margin: 0;
}
.asset-quality__timestamp strong {
  color: var(--fg-heading);
}
.asset-quality__summary-actions {
  display: flex;
  flex-wrap: wrap;
  column-gap: var(--space-5);
}
.asset-quality__summary-actions > details[open] {
  flex-basis: 100%;
  min-width: 0;
}
.asset-quality__hierarchy .asset-quality__metrics > div {
  text-align: center;
  border-inline-start: var(--border-width) solid var(--border-subtle);
}
.asset-quality__hierarchy .asset-quality__metrics > div:first-child {
  border-inline-start: 0;
}
.asset-quality__comparison {
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  background: var(--entity-data-asset-background);
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
}
.asset-quality__hierarchy > h2,
.asset-quality__hierarchy > h3,
.asset-quality__hierarchy > p {
  margin: 0;
}
.asset-quality__explanation > summary {
  padding-block: var(--space-1);
  color: var(--link-color);
  font-size: var(--font-size-small);
  cursor: pointer;
  font-weight: var(--font-weight-semibold);
}
.asset-quality__explanation > summary:hover {
  color: var(--link-hover);
}
.asset-quality__explanation > summary:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--space-1);
}
.asset-quality__explanation-hide,
.asset-quality__explanation[open] .asset-quality__explanation-show {
  display: none;
}
.asset-quality__explanation[open] .asset-quality__explanation-hide {
  display: inline;
}
.asset-quality__explanation-content {
  display: grid;
  gap: var(--space-3);
  padding-block: var(--space-3);
}
.asset-quality__explanation-content > h3,
.asset-quality__explanation-content > p,
.asset-quality__explanation-content > ul {
  margin: 0;
}
.asset-quality__explanation-content > ul {
  display: grid;
  gap: var(--space-2);
  padding-inline-start: var(--space-5);
}
.asset-quality__formula {
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
</style>

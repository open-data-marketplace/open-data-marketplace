<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue';
import type { DataProductAsset } from '../../services/dataProductAssets';
import {
  getDataQualityScoreDetails,
  type DataQualityScoreDetails,
} from '../../services/dataQuality';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import MarketplaceLoadingRows from '../shared/MarketplaceLoadingRows.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import QualityMeasurement from './QualityMeasurement.vue';
import {
  qualityDate,
  qualityMeasurement,
  qualityScore,
  qualityStatus,
  qualityThreshold,
  qualityTone,
} from './qualityPresentation';

const props = defineProps<{ asset: DataProductAsset }>();
defineEmits<{ close: [] }>();
const details = ref<DataQualityScoreDetails | null>(null);
const offset = ref(0);
const loading = ref(true);
const error = ref('');
let sequence = 0;
const pageSize = 5;

async function load() {
  const request = ++sequence;
  const assetId = props.asset.asset.id;
  loading.value = true;
  error.value = '';
  try {
    const result = await getDataQualityScoreDetails(assetId, offset.value);
    if (request === sequence && assetId === props.asset.asset.id) details.value = result;
  } catch {
    if (request === sequence)
      error.value = 'Asset quality details could not be loaded. Please try again.';
  } finally {
    if (request === sequence) loading.value = false;
  }
}
watch(
  () => props.asset.asset.id,
  () => {
    // Each selection starts a new evidence session; a previous Asset must never flash in the dialog.
    sequence += 1;
    details.value = null;
    offset.value = 0;
    void load();
  },
  { immediate: true },
);
function changePage(nextOffset: number) {
  offset.value = nextOffset;
  void load();
}
onBeforeUnmount(() => {
  sequence += 1;
});
</script>
<template>
  <MarketplaceDialog
    class="asset-quality-modal"
    :title="asset.asset.display_name || asset.asset.name"
    :description="`${asset.asset_type_name} · ${asset.asset.external_qualified_name || 'Physical path unavailable'}`"
    wide
    @close="$emit('close')"
  >
    <MarketplaceLoadingRows
      v-if="loading && !details"
      label="Loading Asset quality details…"
      :rows="4"
    />
    <div v-if="error" class="asset-quality-modal__error" role="alert">
      <p>{{ error }}</p>
      <button class="tag-button" type="button" @click="load">Retry Asset quality</button>
    </div>
    <template v-else-if="details">
      <section class="asset-quality-modal__summary" aria-label="Selected Asset quality summary">
        <div class="asset-quality-modal__score" :data-rag="details.rag_status">
          <strong>{{ qualityScore(details.score) }}</strong>
          <MarketplaceStatusBadge
            v-if="details.score !== null"
            :label="qualityStatus(details.rag_status)"
            :tone="qualityTone(details.rag_status)"
            with-indicator
          />
        </div>
        <div
          v-if="details.score !== null"
          class="asset-quality-modal__progress"
          :data-rag="details.rag_status"
          role="progressbar"
          aria-label="Selected Asset quality score"
          aria-valuemin="0"
          aria-valuemax="100"
          :aria-valuenow="Number(details.score)"
        >
          <span :style="{ width: `${Number(details.score)}%` }" />
        </div>
        <dl class="asset-quality-modal__metrics">
          <div>
            <dd>{{ details.total_checks }}</dd>
            <dt>checks</dt>
          </div>
          <div>
            <dd>{{ details.passed_checks }}</dd>
            <dt>passed</dt>
          </div>
          <div>
            <dd>{{ details.warned_checks }}</dd>
            <dt>warnings</dt>
          </div>
          <div>
            <dd>{{ details.failed_checks }}</dd>
            <dt>failed</dt>
          </div>
          <div>
            <dd>{{ qualityScore(details.coverage) }}</dd>
            <dt>coverage</dt>
          </div>
          <div class="asset-quality-modal__last">
            <dt>Last checked</dt>
            <dd>{{ qualityDate(details.latest_execution_at) }}</dd>
          </div>
        </dl>
        <p v-if="details.error_checks || details.missing_checks" class="asset-quality-modal__note">
          {{ details.error_checks }} technical execution errors ·
          {{ details.missing_checks }} missing or stale results. These are not failed checks.
        </p>
        <p v-if="details.score === null" class="asset-quality-modal__note">
          {{
            details.total_checks
              ? 'Checks are configured, but no usable current assessment is available.'
              : 'Quality has not yet been assessed.'
          }}
        </p>
        <p v-else-if="details.rag_status === 'unknown'" class="asset-quality-modal__note">
          Current evidence has insufficient coverage for a quality status.
        </p>
      </section>
      <section aria-labelledby="asset-quality-modal-checks">
        <h3 id="asset-quality-modal-checks">Data quality checks</h3>
        <p class="asset-quality-modal__subtitle">Latest results for this asset only.</p>
        <MarketplaceLoadingRows v-if="loading" label="Loading current checks…" :rows="3" compact />
        <p v-else-if="!details.total_checks" class="asset-quality-modal__note">
          No Data Quality Checks configured.
        </p>
        <div v-else class="asset-quality-modal__table-wrap">
          <table>
            <caption class="sr-only">
              Current quality checks for
              {{
                asset.asset.display_name || asset.asset.name
              }}
            </caption>
            <thead>
              <tr>
                <th scope="col">Check name</th>
                <th scope="col">Severity</th>
                <th scope="col">Result</th>
                <th scope="col">Measurement</th>
                <th scope="col">Last run</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="check in details.checks" :key="check.id">
                <td :title="check.result?.message ?? undefined">{{ check.name }}</td>
                <td>
                  <MarketplaceStatusBadge
                    :label="check.severity.charAt(0).toUpperCase() + check.severity.slice(1)"
                    :tone="
                      check.severity === 'critical'
                        ? 'danger'
                        : check.severity === 'low'
                          ? 'neutral'
                          : 'warning'
                    "
                  />
                </td>
                <td>
                  <MarketplaceStatusBadge
                    :label="qualityStatus(check.outcome)"
                    :tone="qualityTone(check.outcome)"
                    with-indicator
                  />
                </td>
                <td>
                  <QualityMeasurement
                    v-if="
                      check.result?.measured_value == null &&
                      check.result?.measured_value_json != null
                    "
                    :result="check.result"
                  />
                  <span v-else>{{ qualityMeasurement(check.result) }}</span>
                  <small v-if="check.result?.threshold_json != null">{{
                    qualityThreshold(check.result.threshold_json)
                  }}</small>
                </td>
                <td>{{ qualityDate(check.result?.executed_at) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <nav
          v-if="details.total_checks > pageSize"
          class="asset-quality-modal__pagination"
          aria-label="Asset quality check pages"
        >
          <button
            class="tag-button"
            type="button"
            :disabled="loading || offset === 0"
            @click="changePage(offset - pageSize)"
          >
            Previous checks
          </button>
          <span
            >{{ offset + 1 }}–{{ Math.min(offset + pageSize, details.total_checks) }} of
            {{ details.total_checks }}</span
          >
          <button
            class="tag-button"
            type="button"
            :disabled="loading || offset + pageSize >= details.total_checks"
            @click="changePage(offset + pageSize)"
          >
            Next checks
          </button>
        </nav>
      </section>
    </template>
    <template #footer>
      <span class="asset-quality-modal__note">Scores are based on current check results.</span>
      <a
        class="tag-button"
        :href="`#assets/${asset.asset.id}?tab=data-quality`"
        @click="$emit('close')"
        >Open asset Data Quality tab →</a
      >
    </template>
  </MarketplaceDialog>
</template>
<style scoped>
.asset-quality-modal {
  width: min(850px, calc(100vw - var(--space-6)));
  max-width: 850px;
}
.asset-quality-modal :deep(.tag-dialog__heading > div)::before {
  display: block;
  margin-bottom: var(--space-2);
  color: var(--fg-muted);
  content: 'DATA ASSET QUALITY';
  font-size: var(--font-size-badge);
}
.asset-quality-modal :deep(.tag-dialog__heading > div) {
  min-width: 0;
}
.asset-quality-modal :deep(.tag-dialog__heading h2) {
  overflow-wrap: anywhere;
}
.asset-quality-modal :deep(.tag-dialog__heading p) {
  color: var(--fg-secondary);
  overflow-wrap: anywhere;
}
.asset-quality-modal :deep(.tag-dialog__footer) {
  align-items: center;
  justify-content: space-between;
}
.asset-quality-modal section {
  min-width: 0;
}
.asset-quality-modal__summary {
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
}
.asset-quality-modal__score {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}
.asset-quality-modal__score strong {
  color: var(--fg-heading);
  font-size: var(--font-size-page-heading);
}
.asset-quality-modal__score[data-rag='green'] strong {
  color: var(--status-success);
}
.asset-quality-modal__score[data-rag='amber'] strong {
  color: var(--status-warning);
}
.asset-quality-modal__score[data-rag='red'] strong {
  color: var(--status-danger);
}
.asset-quality-modal__progress {
  height: var(--space-2);
  overflow: hidden;
  margin-block: var(--space-3);
  border-radius: var(--radius-pill);
  background: var(--border-subtle);
}
.asset-quality-modal__progress span {
  display: block;
  height: 100%;
  background: var(--fg-muted);
}
.asset-quality-modal__progress[data-rag='green'] span {
  background: var(--status-success);
}
.asset-quality-modal__progress[data-rag='amber'] span {
  background: var(--status-warning);
}
.asset-quality-modal__progress[data-rag='red'] span {
  background: var(--status-danger);
}
.asset-quality-modal__metrics {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr)) minmax(0, 2fr);
  margin: var(--space-3) 0 0;
}
.asset-quality-modal__metrics > div {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding-inline: var(--space-2);
  border-right: var(--border-width) solid var(--border-subtle);
  text-align: center;
}
.asset-quality-modal__metrics dt {
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
}
.asset-quality-modal__metrics dd {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-caption);
  font-weight: 600;
}
.asset-quality-modal__metrics > div:nth-child(2) dd {
  color: var(--status-success);
}
.asset-quality-modal__metrics > div:nth-child(3) dd {
  color: var(--status-warning);
}
.asset-quality-modal__metrics > div:nth-child(4) dd {
  color: var(--status-danger);
}
.asset-quality-modal__metrics .asset-quality-modal__last {
  border: 0;
  text-align: left;
}
.asset-quality-modal__last dd {
  font-weight: 400;
}
.asset-quality-modal h3 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
.asset-quality-modal__subtitle {
  margin: var(--space-1) 0 var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.asset-quality-modal__note {
  margin-block: var(--space-2) 0;
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
}
.asset-quality-modal__table-wrap {
  position: relative;
  overflow-x: auto;
}
.asset-quality-modal table {
  width: 100%;
  min-width: 650px;
  border-collapse: collapse;
  text-align: left;
}
.asset-quality-modal th {
  background: var(--bg-canvas);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.asset-quality-modal th,
.asset-quality-modal td {
  padding: var(--space-2) var(--space-3);
  border-bottom: var(--border-width) solid var(--border-subtle);
  vertical-align: middle;
}
.asset-quality-modal td {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
}
.asset-quality-modal td:first-child {
  width: 30%;
}
.asset-quality-modal td:last-child {
  min-width: 8rem;
}
.asset-quality-modal td small {
  display: block;
  margin-top: var(--space-1);
  font-size: inherit;
}
.asset-quality-modal td :deep(pre) {
  max-width: 14rem;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font-size: var(--font-size-badge);
}
.asset-quality-modal__pagination {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-top: var(--space-3);
  font-size: var(--font-size-caption);
}
.asset-quality-modal__error {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
@media (max-width: 700px) {
  .asset-quality-modal :deep(.tag-dialog__footer) {
    flex-direction: column;
    align-items: stretch;
  }
  .asset-quality-modal__metrics {
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: var(--space-3);
  }
  .asset-quality-modal__metrics > div:nth-child(3) {
    border-right: 0;
  }
  .asset-quality-modal__metrics .asset-quality-modal__last {
    grid-column: 1 / -1;
    flex-direction: row;
    justify-content: center;
    gap: var(--space-2);
  }
}
</style>

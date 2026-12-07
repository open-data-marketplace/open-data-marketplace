<script setup lang="ts">
import { nextTick, ref } from 'vue';
import type { DataQualityProductAssessment } from '../../services/dataQuality';
import DataQualitySummaryCard from '../data_quality/DataQualitySummaryCard.vue';

defineProps<{
  assessment: DataQualityProductAssessment | null;
  loading: boolean;
  error: string;
}>();
const emit = defineEmits<{ retry: [] }>();
const detailsDialog = ref<HTMLDialogElement | null>(null);
const selectedAssetId = ref<number | null>(null);

function formatScore(value: string | null): string {
  if (value === null) return 'Not assessed';
  const score = Number(value);
  return Number.isFinite(score)
    ? `${new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(score)}%`
    : 'Not assessed';
}

function formatDate(value: string | null): string {
  return value
    ? new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(new Date(value))
    : '—';
}

function openDetails(assetId: number | null = null) {
  selectedAssetId.value = assetId;
  const dialog = detailsDialog.value;
  if (!dialog) return;
  if (typeof dialog.showModal === 'function') dialog.showModal();
  else dialog.setAttribute('open', '');
  if (assetId !== null) {
    void nextTick(() => {
      const row = dialog.querySelector<HTMLTableRowElement>(`#data-quality-asset-${assetId}`);
      row?.scrollIntoView?.({ block: 'nearest' });
      row?.focus();
    });
  }
}

function closeDetails() {
  const dialog = detailsDialog.value;
  if (!dialog) return;
  if (typeof dialog.close === 'function') dialog.close();
  else dialog.removeAttribute('open');
}

function openAssetDetails(assetId: number) {
  openDetails(assetId);
}

defineExpose({ openAssetDetails });
</script>

<template>
  <DataQualitySummaryCard
    :assessment="assessment"
    :loading="loading"
    :error="error"
    @retry="emit('retry')"
    @details="openDetails()"
  >
    <template #footnote>
      <p
        v-if="
          assessment &&
          (assessment.assets_with_valid_assessments < assessment.total_assets ||
            assessment.error_checks ||
            assessment.missing_checks)
        "
        class="data-quality-card__footnote"
      >
        {{ assessment.assets_with_valid_assessments }} of {{ assessment.total_assets }} Assets
        assessed<span v-if="assessment.error_checks || assessment.missing_checks">
          · {{ assessment.error_checks }} errors · {{ assessment.missing_checks }} missing</span
        >
      </p>
    </template>
    <template #empty>
      <p class="data-quality-card__empty">
        Quality assessments are unavailable<span v-if="assessment?.total_assets">
          · {{ assessment.total_assets }} Assets not assessed</span
        >.
      </p>
    </template>

    <dialog
      ref="detailsDialog"
      class="data-quality-details"
      aria-labelledby="data-quality-details-title"
    >
      <header class="data-quality-details__header">
        <div>
          <p>Data Product</p>
          <h2 id="data-quality-details-title">Data quality details</h2>
        </div>
        <button
          class="data-quality-details__close"
          type="button"
          aria-label="Close quality details"
          @click="closeDetails"
        >
          ×
        </button>
      </header>
      <p v-if="loading" class="data-quality-details__empty" role="status">
        Loading quality details…
      </p>
      <div v-else-if="error" class="data-quality-details__empty" role="alert">
        <p>{{ error }}</p>
        <button class="data-quality-card__retry" type="button" @click="emit('retry')">Retry</button>
      </div>
      <p v-else-if="!assessment?.total_assets" class="data-quality-details__empty">
        No Data Assets are associated with this Data Product.
      </p>
      <div v-else-if="assessment" class="data-quality-details__table-wrap">
        <table class="data-quality-details__table">
          <caption class="sr-only">
            Quality assessment for each associated Data Asset
          </caption>
          <thead>
            <tr>
              <th scope="col">Data Asset</th>
              <th scope="col">Score</th>
              <th scope="col">Coverage</th>
              <th scope="col">Checks</th>
              <th scope="col">Assessed</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="item in assessment?.assets"
              :id="`data-quality-asset-${item.asset.id}`"
              :key="item.asset.id"
              :class="{
                'data-quality-details__table-row--selected': item.asset.id === selectedAssetId,
              }"
              :tabindex="item.asset.id === selectedAssetId ? -1 : undefined"
            >
              <td>
                <a :href="`#assets/${item.asset.id}?tab=data-quality`">{{ item.asset.name }}</a>
              </td>
              <td>
                <span
                  class="data-quality-card__badge"
                  :class="`data-quality-card__badge--${item.rag_status}`"
                >
                  <span class="data-quality-card__dot" aria-hidden="true" />
                  {{ formatScore(item.score) }}
                </span>
              </td>
              <td>{{ item.coverage === null ? '—' : `${item.coverage}%` }}</td>
              <td>{{ item.passed_checks }}/{{ item.total_checks }}</td>
              <td>{{ formatDate(item.assessed_at) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </dialog>
  </DataQualitySummaryCard>
</template>

<style scoped>
.data-quality-details__header h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
  font-weight: 600;
}
.data-quality-details {
  width: min(900px, calc(100vw - var(--space-6)));
  max-width: 900px;
  max-height: min(80vh, 700px);
  padding: var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
}
.data-quality-details__header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-4);
  margin-bottom: var(--space-4);
}
.data-quality-details__header p {
  margin: 0 0 var(--space-1);
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.data-quality-details__close {
  min-width: 36px;
  min-height: 36px;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-primary);
  cursor: pointer;
  font-size: var(--font-size-section-heading);
}
.data-quality-details__table-wrap {
  overflow-x: auto;
}
.data-quality-details__table {
  width: 100%;
  border-collapse: collapse;
  text-align: left;
}
.data-quality-details__table th,
.data-quality-details__table td {
  padding: var(--space-2) var(--space-3);
  border-bottom: 1px solid var(--border-subtle);
  font-size: var(--font-size-caption);
  white-space: nowrap;
}
.data-quality-details__table th {
  color: var(--fg-secondary);
}
.data-quality-details__table-row--selected {
  background: var(--bg-hover);
}
.data-quality-details__table a {
  color: var(--link-color);
}
.data-quality-details__empty {
  color: var(--fg-secondary);
}
</style>

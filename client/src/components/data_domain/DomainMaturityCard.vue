<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue';
import { anonymousVisitor } from '../../services/accessState';
import {
  getDomainMaturity,
  getDomainMaturityRecords,
  type DomainMaturityMetric,
} from '../../services/domainMaturity';
import MaturityProgress from '../data_management_maturity/MaturityProgress.vue';
import { resolveMaturityStatus } from '../data_management_maturity/maturityStatus';
import TagDialogShell from '../tags/TagDialogShell.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';

const props = defineProps<{ domainId: number; domainName: string }>();
const items = ref<DomainMaturityMetric[]>([]);
const loading = ref(true);
const error = ref('');
const selected = ref<DomainMaturityMetric['key'] | null>(null);
const records = ref<Awaited<ReturnType<typeof getDomainMaturityRecords>> | null>(null);
const recordsError = ref('');
const recordsLoading = ref(false);
const offset = ref(0);
let generation = 0;
let recordGeneration = 0;
// Labels describe the exact established populations, using the Domain-wide populations requested for these indicators.
const labels = {
  product_reuse: 'Data Product reuse %',
  cde_coverage: 'CDEs with Data Quality coverage %',
  missing_business_value: 'Active Use Cases missing recorded Business Value %',
};
const descriptions = {
  product_reuse: 'published Products associated with 2+ distinct active Use Cases',
  cde_coverage: 'approved CDEs with a direct mapped Asset having an active check',
  missing_business_value: 'active Use Cases without a valid recorded benefit',
};
function progressMetric(metric: DomainMaturityMetric) {
  // Share maturity thresholds and progress rendering without recalculating the API percentage.
  const kpi_key =
    metric.key === 'missing_business_value'
      ? 'use_cases_without_meaningful_business_value'
      : metric.key === 'cde_coverage'
        ? 'domain_cde_coverage'
        : 'domain_product_reuse';
  return {
    kpi_key,
    numerator: metric.numerator,
    denominator: metric.denominator,
    percentage: metric.percentage === null ? null : Number(metric.percentage),
    percentage_status: metric.denominator ? ('available' as const) : ('not_applicable' as const),
  };
}
function status(metric: DomainMaturityMetric) {
  // An empty eligible population has a distinct not-applicable state.
  return resolveMaturityStatus(progressMetric(metric));
}

async function load() {
  // Anonymous catalogue views do not request signed-in maturity evidence.
  if (anonymousVisitor.value) {
    loading.value = false;
    return;
  }
  const request = ++generation;
  loading.value = true;
  error.value = '';
  try {
    const result = await getDomainMaturity(props.domainId);
    if (request === generation) items.value = result.items;
  } catch {
    if (request === generation) error.value = 'Maturity indicators could not be loaded.';
  } finally {
    if (request === generation) loading.value = false;
  }
}
async function openRecords(key: DomainMaturityMetric['key'], nextOffset = 0) {
  // Re-fetch the same numerator on each page instead of approximating filters in the catalogue.
  selected.value = key;
  offset.value = nextOffset;
  records.value = null;
  recordsError.value = '';
  recordsLoading.value = true;
  const request = ++recordGeneration;
  try {
    const result = await getDomainMaturityRecords(props.domainId, key, nextOffset);
    if (request === recordGeneration) records.value = result;
  } catch {
    if (request === recordGeneration) recordsError.value = 'Indicator records could not be loaded.';
  } finally {
    if (request === recordGeneration) recordsLoading.value = false;
  }
}
function closeRecords() {
  /* Discard pending evidence when its dialog closes. */ recordGeneration++;
  selected.value = null;
}
void load();
onBeforeUnmount(() => {
  generation++;
  recordGeneration++;
});
</script>

<template>
  <aside class="domain-maturity-card" aria-label="Data management maturity">
    <h2>Data management maturity</h2>
    <p>{{ domainName }} · key indicators</p>
    <p v-if="anonymousVisitor">Sign in to view maturity indicators.</p>
    <p v-else-if="loading" role="status">Loading maturity indicators…</p>
    <p v-else-if="error" role="alert">
      {{ error }} <button class="text-link" type="button" @click="load">Retry maturity</button>
    </p>
    <button
      v-for="metric in items"
      :key="metric.key"
      class="domain-maturity-metric"
      :class="[
        `domain-maturity-metric--${status(metric)}`,
        { 'domain-maturity-metric--without-value': metric.percentage === null },
      ]"
      type="button"
      @click="openRecords(metric.key)"
    >
      <strong>{{ labels[metric.key] }}</strong>
      <span class="domain-maturity-metric__value">{{
        metric.percentage === null
          ? 'Not applicable — no eligible entities'
          : `${metric.percentage}%`
      }}</span>
      <MaturityProgress :metric="progressMetric(metric)" :label="labels[metric.key]" />
      <small
        >{{ metric.numerator }} of {{ metric.denominator }} {{ descriptions[metric.key] }}</small
      >
    </button>
    <a v-if="!anonymousVisitor" :href="`#data-management-maturity?domains=${domainId}`"
      >View full maturity assessment →</a
    >
    <TagDialogShell
      v-if="selected"
      :title="labels[selected]"
      :description="`${domainName} · indicator numerator`"
      @close="closeRecords"
    >
      <p v-if="recordsLoading" role="status">Loading records…</p>
      <p v-else-if="recordsError" role="alert">
        {{ recordsError }}
        <button type="button" class="text-link" @click="openRecords(selected, offset)">
          Retry records
        </button>
      </p>
      <p v-else-if="!records?.total">No records match this indicator.</p>
      <ul v-else>
        <li v-for="record in records.items" :key="record.id">
          <a :href="record.href" @click="closeRecords">{{ record.name }}</a>
        </li>
      </ul>
      <TechnicalMetadataPagination
        v-if="records?.total"
        :offset="offset"
        :count="records.items.length"
        :total="records.total"
        :page-size="10"
        singular="record"
        plural="records"
        :loading="recordsLoading"
        @page="openRecords(selected, ($event - 1) * 10)"
      />
    </TagDialogShell>
  </aside>
</template>

<style scoped>
.domain-maturity-card {
  padding: var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.domain-maturity-card h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
.domain-maturity-card > p {
  margin: var(--space-1) 0 var(--space-4);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.domain-maturity-metric {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  width: 100%;
  gap: var(--space-2) var(--space-3);
  padding: var(--space-4) 0;
  border: 0;
  border-bottom: 1px solid var(--border-subtle);
  background: transparent;
  color: var(--fg-primary);
  text-align: left;
}
.domain-maturity-metric > strong {
  grid-column: 1 / -1;
  font-size: var(--font-size-caption);
}
.domain-maturity-metric__value {
  grid-row: 2 / 4;
  align-self: start;
  color: var(--fg-heading);
  font-size: var(--font-size-section-title);
  font-weight: 700;
}
.domain-maturity-metric--without-value {
  grid-template-columns: minmax(0, 1fr);
}
.domain-maturity-metric--without-value .domain-maturity-metric__value {
  grid-row: auto;
}
.domain-maturity-metric small {
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.domain-maturity-metric :deep(.maturity-progress) {
  width: 100%;
  margin-top: var(--space-2);
}
.domain-maturity-metric:hover {
  background: var(--bg-subtle);
}
.domain-maturity-card > a {
  display: block;
  margin-top: var(--space-4);
  color: var(--link-color);
  font-size: var(--font-size-caption);
}
</style>

<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue';
import {
  getDataQualityOverview,
  getDataQualityDomainOverview,
  getDataQualityTrend,
  type DataQualityOverviewSummary,
  type DataQualityDomainOverviewItem,
  type DataQualityTrend,
} from '../../services/dataQuality';
import DataQualityOverview from '../data_quality/DataQualityOverview.vue';
import DataQualityChecksInventory from '../data_quality/DataQualityChecksInventory.vue';
import AssetQualityTrend from '../data_quality/AssetQualityTrend.vue';
import { qualityStatus } from '../data_quality/qualityPresentation';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import DomainMaturityCard from './DomainMaturityCard.vue';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';

const props = defineProps<{ domainId: number; domainName: string }>();
const view = ref<'assets' | 'checks'>('assets');
const summary = ref<DataQualityOverviewSummary | null>(null);
const rollup = ref<DataQualityDomainOverviewItem | null>(null);
const trend = ref<DataQualityTrend | null>(null);
const error = ref('');
const loading = ref(true);
let sequence = 0;
// Domain totals stay independent of the inventory's search, filters and page.
async function load() {
  const request = ++sequence;
  loading.value = true;
  error.value = '';
  try {
    const [assets, domains, history] = await Promise.all([
      getDataQualityOverview({ dataDomainId: props.domainId, limit: 1 }),
      getDataQualityDomainOverview({ search: props.domainName, limit: 1000 }),
      getDataQualityTrend({ dataDomainId: props.domainId }).catch(() => null),
    ]);
    if (request !== sequence) return;
    summary.value = assets.summary;
    rollup.value = domains.items.find((domain) => domain.domain_id === props.domainId) ?? null;
    trend.value = history;
  } catch {
    if (request === sequence) error.value = 'Domain quality summary could not be loaded.';
  } finally {
    if (request === sequence) loading.value = false;
  }
}
void load();
onBeforeUnmount(() => {
  sequence++;
});
</script>

<template>
  <!-- Reuse the quality inventories and their evidence dialogs inside the existing Domain shell. -->
  <MarketplaceDetailLayout class="domain-quality-layout" sidebar="compact">
    <section class="domain-quality-card" aria-label="Domain Data Quality">
      <header class="domain-quality-heading">
        <div>
          <h2>Data quality · {{ domainName }}</h2>
          <p>Quality of physical assets in this domain</p>
        </div>
        <div class="domain-quality-trend">
          <span>Quality score (30 days)</span
          ><AssetQualityTrend v-if="trend" :trend="trend" compact /><span v-else
            >Trend history unavailable</span
          >
        </div>
      </header>
      <p v-if="error" role="alert">
        {{ error }} <button type="button" class="text-link" @click="load">Retry summary</button>
      </p>
      <div class="domain-quality-metrics" :aria-busy="loading">
        <div>
          <strong>{{ loading ? '—' : (summary?.total_assets ?? '—') }}</strong
          ><span>Total assets</span>
        </div>
        <div>
          <strong>{{ loading ? '—' : (rollup?.monitored_assets ?? '—') }}</strong
          ><span>Monitored assets</span>
        </div>
        <div>
          <strong>{{
            loading ? '—' : rollup?.score == null ? 'Not assessed' : `${rollup.score}%`
          }}</strong
          ><MarketplaceStatusBadge
            v-if="rollup"
            :label="qualityStatus(rollup.rag_status)"
            :tone="
              rollup.rag_status === 'green'
                ? 'success'
                : rollup.rag_status === 'amber'
                  ? 'warning'
                  : rollup.rag_status === 'red'
                    ? 'danger'
                    : 'neutral'
            "
          /><span>Quality score</span>
        </div>
      </div>
      <div class="domain-quality-inventory">
        <component
          :is="view === 'assets' ? DataQualityOverview : DataQualityChecksInventory"
          :domain-id="domainId"
          :page-size="10"
        >
          <template #filters-leading>
            <div class="domain-quality-switch" role="group" aria-label="Quality inventory view">
              <button type="button" :aria-pressed="view === 'assets'" @click="view = 'assets'">
                Assets <span>{{ summary?.total_assets ?? '—' }}</span>
              </button>
              <button type="button" :aria-pressed="view === 'checks'" @click="view = 'checks'">
                Checks <span>{{ summary?.total_active_checks ?? '—' }}</span>
              </button>
            </div>
          </template>
        </component>
      </div>
    </section>
    <DomainMaturityCard :domain-id="domainId" :domain-name="domainName" />
  </MarketplaceDetailLayout>
</template>

<style scoped>
.domain-quality-layout {
  --layout-sidebar-width: 28%;
  gap: var(--space-3);
}
.domain-quality-card {
  min-width: 0;
  padding: var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.domain-quality-heading {
  display: flex;
  justify-content: space-between;
  gap: var(--space-4);
}
.domain-quality-heading h2 {
  margin: 0;
  font-size: var(--font-size-section-title);
  color: var(--fg-heading);
}
.domain-quality-heading p,
.domain-quality-trend {
  margin: var(--space-1) 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.domain-quality-trend {
  width: 32%;
}
.domain-quality-metrics {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-3);
  margin-block: var(--space-4);
}
.domain-quality-metrics > div {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1);
  padding: var(--space-2);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
}
.domain-quality-metrics strong {
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
.domain-quality-metrics > div > span:last-child {
  width: 100%;
  font-size: var(--font-size-caption);
  color: var(--fg-secondary);
}
.domain-quality-switch {
  display: inline-flex;
  gap: var(--space-1);
  padding: var(--space-1);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
}
.domain-quality-switch button {
  min-height: calc(var(--form-control-height) - 2 * var(--space-1));
  padding: var(--space-1) var(--space-3);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-secondary);
  white-space: nowrap;
}
.domain-quality-switch button[aria-pressed='true'] {
  background: var(--bg-surface);
  color: var(--fg-heading);
  box-shadow: var(--shadow-sm);
}
.domain-quality-switch span {
  margin-left: var(--space-2);
  font-variant-numeric: tabular-nums;
}
/* Embedded inventories keep their data, filters and dialogs; the Domain supplies the page introduction. */
.domain-quality-inventory :deep(.marketplace-page-composition__hero),
.domain-quality-inventory :deep(.marketplace-page-navigation),
.domain-quality-inventory :deep(.data-quality-view-navigation),
.domain-quality-inventory :deep(.data-quality__metrics),
.domain-quality-inventory :deep(.data-quality__inventory-heading),
.domain-quality-inventory :deep(.data-quality__monitoring-filter),
.domain-quality-inventory :deep(.data-quality__scope) {
  display: none;
}
.domain-quality-inventory :deep(.app-container) {
  width: 100%;
  max-width: none;
  padding: 0;
  margin: 0;
}
.domain-quality-inventory :deep(.marketplace-detail-layout) {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}
.domain-quality-inventory :deep(.data-quality__filters) {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-3) 0;
  width: 100%;
  border: 0;
  box-shadow: none;
  background: transparent;
}
/* Flatten the filter rail's presentation wrappers into the embedded toolbar. */
.domain-quality-inventory :deep(.marketplace-filter-panel__body) {
  display: contents;
}
.domain-quality-inventory :deep(.marketplace-filter-panel__search) {
  flex: 0 1 var(--layout-sidebar-filter-narrow);
  min-width: 0;
  max-width: 100%;
  margin: 0;
}
.domain-quality-inventory :deep(.marketplace-filter-panel__heading) {
  order: 5;
  flex: 0 0 auto;
  margin: 0;
}
.domain-quality-inventory :deep(.marketplace-filter-panel__heading button) {
  min-height: var(--form-control-height);
  white-space: nowrap;
}
.domain-quality-inventory :deep(.data-quality__filters label) {
  flex: 1 1 10rem;
  min-width: 0;
  margin: 0;
}
.domain-quality-inventory :deep(.data-quality__inventory) {
  width: 100%;
  padding: 0;
  border: 0;
  box-shadow: none;
}
.domain-quality-inventory :deep(.data-quality__table) {
  min-width: 650px;
}
/* Keep Asset names readable while the narrow inventory scrolls its remaining columns. */
.domain-quality-inventory :deep(.data-quality__asset-link) {
  min-width: max-content;
}
.domain-quality-inventory :deep(.data-quality__table th),
.domain-quality-inventory :deep(.data-quality__table td) {
  padding: var(--space-2);
}
@media (max-width: 900px) {
  .domain-quality-inventory :deep(.marketplace-filter-panel__search) {
    flex-basis: 100%;
  }
}
@media (max-width: 700px) {
  .domain-quality-heading {
    flex-direction: column;
  }
  .domain-quality-trend {
    width: 100%;
  }
  .domain-quality-metrics {
    grid-template-columns: 1fr;
  }
}
</style>

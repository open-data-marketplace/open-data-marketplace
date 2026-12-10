<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { BadgeCheck, AlertTriangle, CircleAlert, Database, Search, ArrowRight } from '@lucide/vue';
import { useDataQualityFilterOptions } from '../../composables/useDataQualityFilterOptions';
import { usePersistentViewState } from '../../composables/usePersistentViewState';
import {
  getQualityChecks,
  getCheckTrends,
  type DataQualityCheckPage,
  type DataQualityCheckRead,
  type DataQualityCheckTrends,
  type CheckOutcome,
  type CheckSort,
  type CheckInventoryOptions,
} from '../../services/dataQuality';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import MarketplaceFilterPanel from '../shared/MarketplaceFilterPanel.vue';
import DomainFilterDropdown from '../shared/DomainFilterDropdown.vue';
import { domainFilterOptions as buildDomainOptions } from '../data_domain/domainFilterOptions';
import MarketplaceLoadingRows from '../shared/MarketplaceLoadingRows.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import AssetQualityCheckDialog from './AssetQualityCheckDialog.vue';
import CheckMeasurementTrend from './CheckMeasurementTrend.vue';
import QualityMeasurement from './QualityMeasurement.vue';
import {
  qualityDate,
  qualityMeasurement,
  qualityStatus,
  qualityTone,
  qualityThreshold,
} from './qualityPresentation';

const props = defineProps<{ domainId?: number; pageSize?: number }>();

const { assetTypes, domains, sourceSystems, optionsError, loadOptions } =
  useDataQualityFilterOptions();
const pageSize = props.pageSize ?? 25;
const inventory = ref<DataQualityCheckPage | null>(null);
const trends = ref<DataQualityCheckTrends | null>(null);
const selectedCheck = ref<DataQualityCheckRead | null>(null);
const searchText = ref('');
const search = ref('');
const domainFilterId = ref<string[]>([]);
const domainOptions = computed(() => buildDomainOptions(domains.value));
const sourceId = ref('');
const typeId = ref('');
const checkType = ref('');
const severity = ref<NonNullable<CheckInventoryOptions['severity']> | ''>('');
const outcome = ref<CheckOutcome | ''>('');
const lifecycle = ref<NonNullable<CheckInventoryOptions['status']>>('active');
// Keep the default inventory scope when identifying a user-filtered result.
const hasFilters = computed(() =>
  [
    search.value,
    domainFilterId.value.length,
    sourceId.value,
    typeId.value,
    checkType.value,
    severity.value,
    outcome.value,
    lifecycle.value !== 'active',
  ].some(Boolean),
);
const sortBy = ref<CheckSort>('last_execution_at');
const direction = ref<'asc' | 'desc'>('desc');
const offset = ref(0);
const loading = ref(true);
const error = ref('');
const trendError = ref('');
const trendLoading = ref(false);
let sequence = 0;
let trendSequence = 0;
let timer: ReturnType<typeof setTimeout>;
usePersistentViewState(
  'data-quality/checks',
  {
    q: searchText,
    domain: domainFilterId,
    source: sourceId,
    type: typeId,
    check: checkType,
    severity,
    outcome,
    status: lifecycle,
    sort: sortBy,
    direction,
    offset,
  },
  {
    domain: { pattern: /^[1-9]\d*$/ },
    severity: { values: ['', 'low', 'medium', 'high', 'critical'] },
    outcome: { values: ['', 'pass', 'warn', 'fail', 'error', 'not_evaluated'] },
    status: { values: ['active', 'inactive', 'deprecated'] },
    sort: { values: ['name', 'outcome', 'severity', 'last_execution_at', 'asset', 'domain'] },
    direction: { values: ['asc', 'desc'] },
    offset: { step: pageSize },
  },
);
search.value = searchText.value.trim();
const summary = computed(() => (error.value ? null : inventory.value?.summary));
const metrics = computed(() => [
  {
    label: 'Active checks',
    count: summary.value?.active_checks,
    icon: Database,
    tone: '',
    result: '' as const,
    note: summary.value
      ? `${(summary.value.error_checks ?? 0) + (summary.value.missing_checks ?? 0)} errors / not evaluated`
      : 'Current authorized scope',
  },
  {
    label: 'Passed',
    count: summary.value?.passed_checks,
    icon: BadgeCheck,
    tone: 'healthy',
    result: 'pass' as const,
  },
  {
    label: 'Warnings',
    count: summary.value?.warned_checks,
    icon: AlertTriangle,
    tone: 'attention',
    result: 'warn' as const,
  },
  {
    label: 'Failed',
    count: summary.value?.failed_checks,
    icon: CircleAlert,
    tone: 'critical',
    result: 'fail' as const,
  },
]);
const pages = computed(() => Math.max(1, Math.ceil((inventory.value?.total ?? 0) / pageSize)));
const page = computed(() => offset.value / pageSize + 1);
const pointsByCheck = computed(
  () => new Map(trends.value?.items.map((item) => [item.check_id, item.points]) ?? []),
);
async function loadTrends() {
  const request = ++trendSequence;
  const ids = inventory.value?.items.map((item) => item.id) ?? [];
  trends.value = null;
  trendError.value = '';
  if (!ids.length) {
    trendLoading.value = false;
    return;
  }
  trendLoading.value = true;
  try {
    const result = await getCheckTrends(ids);
    if (request === trendSequence) trends.value = result;
  } catch {
    if (request === trendSequence) trendError.value = 'Measurement trends are unavailable.';
  } finally {
    if (request === trendSequence) trendLoading.value = false;
  }
}
async function load() {
  const request = ++sequence;
  trendSequence++;
  loading.value = true;
  error.value = '';
  selectedCheck.value = null;
  trends.value = null;
  try {
    const result = await getQualityChecks({
      search: search.value || undefined,
      // Fixed ownership scope also applies after clearing filters.
      dataDomainId:
        props.domainId ??
        (domainFilterId.value.length === 1 ? Number(domainFilterId.value[0]) : undefined),
      ...(!props.domainId && domainFilterId.value.length > 1
        ? { dataDomainIds: domainFilterId.value.map(Number) }
        : {}),
      sourceSystemId: sourceId.value ? Number(sourceId.value) : undefined,
      assetTypeId: typeId.value ? Number(typeId.value) : undefined,
      checkType: checkType.value || undefined,
      severity: severity.value || undefined,
      outcome: outcome.value || undefined,
      status: lifecycle.value,
      sortBy: sortBy.value,
      sortDirection: direction.value,
      offset: offset.value,
      ...(props.pageSize ? { limit: pageSize } : {}),
    });
    if (request !== sequence) return;
    inventory.value = result;
    if (offset.value >= result.total && offset.value > 0) {
      offset.value = Math.max(0, Math.floor((result.total - 1) / pageSize) * pageSize);
      return;
    }
    void loadTrends();
  } catch {
    if (request === sequence) error.value = 'Data Quality Checks could not be loaded.';
  } finally {
    if (request === sequence) loading.value = false;
  }
}
function clearFilters() {
  // Clear sidebar choices while preserving the current search and table ordering.
  sourceId.value = typeId.value = checkType.value = severity.value = outcome.value = '';
  domainFilterId.value = [];
  lifecycle.value = 'active';
}
function chooseSort(column: CheckSort) {
  if (sortBy.value === column) direction.value = direction.value === 'asc' ? 'desc' : 'asc';
  else {
    sortBy.value = column;
    direction.value = column === 'last_execution_at' ? 'desc' : 'asc';
  }
}
function ariaSort(column: CheckSort): 'none' | 'ascending' | 'descending' {
  return sortBy.value !== column ? 'none' : direction.value === 'asc' ? 'ascending' : 'descending';
}
watch(searchText, () => {
  clearTimeout(timer);
  timer = setTimeout(() => {
    search.value = searchText.value.trim();
  }, 250);
});
watch(
  [
    search,
    domainFilterId,
    sourceId,
    typeId,
    checkType,
    severity,
    outcome,
    lifecycle,
    sortBy,
    direction,
  ],
  () => {
    if (offset.value) offset.value = 0;
    else void load();
  },
);
watch(offset, () => void load());
void loadOptions();
void load();
onBeforeUnmount(() => {
  sequence++;
  trendSequence++;
  clearTimeout(timer);
});
</script>
<template>
  <section class="data-quality__content quality-checks" aria-label="Data Quality Checks overview">
    <div class="data-quality__metrics" aria-label="Quality Checks summary" :aria-busy="loading">
      <button
        v-for="metric in metrics"
        :key="metric.label"
        type="button"
        class="data-quality__metric"
        :class="metric.tone ? `data-quality__metric--${metric.tone}` : ''"
        :aria-pressed="metric.result ? outcome === metric.result : undefined"
        :disabled="!summary"
        @click="outcome = outcome === metric.result ? '' : metric.result"
      >
        <span class="data-quality__metric-icon" aria-hidden="true"
          ><component :is="metric.icon"
        /></span>
        <span
          ><span class="data-quality__metric-label">{{ metric.label }}</span
          ><strong>{{ loading ? '—' : (metric.count ?? '—') }}</strong
          ><small>{{
            metric.note ||
            (summary?.active_checks
              ? `${Math.round(((metric.count ?? 0) / summary.active_checks) * 100)}% of active checks`
              : 'No active checks in scope')
          }}</small></span
        >
      </button>
    </div>
    <p v-if="optionsError" class="data-quality__notice" role="alert">
      {{ optionsError }}
      <button class="text-link" type="button" @click="loadOptions">Retry filters</button>
    </p>
    <MarketplaceDetailLayout sidebar="filter" position="left" collapse="navigation">
      <MarketplaceFilterPanel
        :active-count="
          [
            sourceId,
            props.domainId ? 0 : domainFilterId.length,
            typeId,
            checkType,
            severity,
            outcome,
            lifecycle !== 'active',
          ].filter(Boolean).length
        "
        class="data-quality__filters"
        aria-label="Quality Check filters"
        @clear="clearFilters"
      >
        <template #search>
          <label class="data-quality__search marketplace-filter-panel__field" for="checks-search"
            ><span :class="{ 'sr-only': props.domainId }">Search checks</span
            ><span class="data-quality__search-control marketplace-filter-panel__search-control"
              ><Search aria-hidden="true" /><input
                id="checks-search"
                v-model="searchText"
                type="search"
                placeholder="Search checks..." /></span
          ></label>
        </template>
        <slot name="filters-leading" />
        <DomainFilterDropdown
          v-if="!props.domainId"
          id="checks-domain"
          v-model="domainFilterId"
          :options="domainOptions"
        />
        <label
          class="data-quality__select-label marketplace-filter-panel__field"
          for="checks-outcome"
          ><span :class="{ 'sr-only': props.domainId }">Result</span
          ><select id="checks-outcome" v-model="outcome">
            <option value="">All results</option>
            <option value="pass">Passed</option>
            <option value="warn">Warnings</option>
            <option value="fail">Failed</option>
            <option value="error">Errors</option>
            <option value="not_evaluated">Not evaluated</option>
          </select></label
        >
        <label class="data-quality__select-label marketplace-filter-panel__field" for="checks-kind"
          ><span :class="{ 'sr-only': props.domainId }">Check type</span
          ><select id="checks-kind" v-model="checkType">
            <option value="">All check types</option>
            <option v-for="kind in inventory?.check_types" :key="kind" :value="kind">
              {{ kind }}
            </option>
          </select></label
        >
        <label
          class="data-quality__select-label marketplace-filter-panel__field"
          for="checks-severity"
          ><span :class="{ 'sr-only': props.domainId }">Severity</span
          ><select id="checks-severity" v-model="severity">
            <option value="">All severities</option>
            <option
              v-for="level in ['low', 'medium', 'high', 'critical']"
              :key="level"
              :value="level"
            >
              {{ level }}
            </option>
          </select></label
        >
        <label
          class="data-quality__select-label marketplace-filter-panel__field"
          for="checks-source"
          ><span :class="{ 'sr-only': props.domainId }">Source System</span
          ><select id="checks-source" v-model="sourceId">
            <option value="">All source systems</option>
            <option v-for="source in sourceSystems" :key="source.id" :value="String(source.id)">
              {{ source.name }}
            </option>
          </select></label
        >
        <label class="data-quality__select-label marketplace-filter-panel__field" for="checks-type"
          ><span :class="{ 'sr-only': props.domainId }">Asset Type</span
          ><select id="checks-type" v-model="typeId">
            <option value="">All asset types</option>
            <option v-for="type in assetTypes" :key="type.id" :value="String(type.id)">
              {{ type.name }}
            </option>
          </select></label
        >
        <label
          class="data-quality__select-label marketplace-filter-panel__field"
          for="checks-status"
          ><span :class="{ 'sr-only': props.domainId }">Check status</span
          ><select id="checks-status" v-model="lifecycle">
            <option value="active">Active checks</option>
            <option value="inactive">Inactive checks</option>
            <option value="deprecated">Deprecated checks</option>
          </select></label
        >
        <template #footer
          ><p v-if="inventory && !loading && !error">
            {{ inventory.total }} checks in scope
          </p></template
        >
      </MarketplaceFilterPanel>
      <section class="data-quality__inventory" aria-label="Data Quality Checks inventory">
        <header class="data-quality__inventory-heading">
          <div>
            <p class="data-quality__eyebrow">Data quality checks</p>
            <h2>Data quality checks</h2>
            <p>Latest outcomes and historical performance for monitored assets.</p>
          </div>
          <div class="quality-checks__sort">
            <span>{{ inventory?.total ?? '—' }} checks</span
            ><label for="checks-sort" class="sr-only">Sort checks</label
            ><select id="checks-sort" v-model="sortBy">
              <option value="last_execution_at">Last evaluated</option>
              <option value="name">Check name</option>
              <option value="outcome">Latest outcome</option>
              <option value="severity">Severity</option>
              <option value="asset">Data Asset</option>
              <option value="domain">Data Domain</option></select
            ><button
              type="button"
              class="text-link"
              :aria-label="direction === 'asc' ? 'Sort descending' : 'Sort ascending'"
              @click="direction = direction === 'asc' ? 'desc' : 'asc'"
            >
              {{ direction === 'asc' ? '↑' : '↓' }}
            </button>
          </div>
        </header>
        <MarketplaceLoadingRows v-if="loading" label="Loading quality checks…" :rows="6" />
        <p v-else-if="error" class="data-quality__message" role="alert">
          {{ error }} <button class="text-link" type="button" @click="load">Retry checks</button>
        </p>
        <p v-else-if="!inventory?.items.length" class="data-quality__message marketplace-empty-row">
          <span class="marketplace-empty-message">{{
            hasFilters
              ? 'No quality checks match your filters.'
              : 'No active quality checks yet. Checks appear here when they are configured and active.'
          }}</span>
          <button
            v-if="hasFilters"
            class="text-link"
            type="button"
            @click="
              searchText = '';
              clearFilters();
            "
          >
            Clear filters
          </button>
        </p>
        <template v-else>
          <p v-if="trendError" class="data-quality__message" role="alert">
            {{ trendError }}
            <button type="button" class="text-link" @click="loadTrends">Retry trends</button>
          </p>
          <div
            class="data-quality__table-wrap quality-checks__table-wrap"
            tabindex="0"
            role="region"
            aria-label="Data Quality Checks table"
          >
            <table
              class="data-quality__table quality-checks__table"
              :class="{ 'data-quality__inventory-table': !props.domainId }"
            >
              <caption class="sr-only">
                Data Quality Checks with current outcomes and actual 30-day measurements
              </caption>
              <colgroup>
                <col class="quality-checks__column--name" />
                <col class="quality-checks__column--asset" />
                <col v-if="!props.domainId" class="quality-checks__column--domain" />
                <col class="quality-checks__column--result" />
                <col v-if="props.domainId" class="quality-checks__column--domain" />
                <col class="quality-checks__column--measurement" />
                <col class="quality-checks__column--trend" />
                <col class="quality-checks__column--date" />
                <col class="quality-checks__column--actions" />
              </colgroup>
              <thead>
                <tr>
                  <th scope="col" :aria-sort="ariaSort('name')">
                    <button @click="chooseSort('name')">Check name</button>
                  </th>
                  <th scope="col" :aria-sort="ariaSort('asset')">
                    <button @click="chooseSort('asset')">Data Asset</button>
                  </th>
                  <th v-if="!props.domainId" scope="col" :aria-sort="ariaSort('domain')">
                    <button @click="chooseSort('domain')">Domain</button>
                  </th>
                  <th scope="col" :aria-sort="ariaSort('outcome')">
                    <button @click="chooseSort('outcome')">Latest result</button>
                  </th>
                  <th v-if="props.domainId" scope="col">Score</th>
                  <th scope="col">Measurement</th>
                  <th scope="col">30-day trend</th>
                  <th scope="col" :aria-sort="ariaSort('last_execution_at')">
                    <button @click="chooseSort('last_execution_at')">Last run</button>
                  </th>
                  <th scope="col"><span class="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="check in inventory.items" :key="check.id">
                  <td>
                    <div class="quality-checks__name">
                      <EntityIcon entity-type="data-quality" variant="soft" /><span
                        ><button
                          type="button"
                          class="quality-checks__check-link"
                          :title="check.description || undefined"
                          @click="selectedCheck = check"
                        >
                          {{ check.name }}</button
                        ><small
                          >{{ check.check_type || 'Unspecified type' }} ·
                          {{ check.severity }}</small
                        ></span
                      >
                    </div>
                  </td>
                  <td>
                    <a :href="`#assets/${check.asset_id}?tab=data-quality`">{{
                      check.asset?.name
                    }}</a
                    ><small
                      v-if="check.asset_qualified_name"
                      class="quality-checks__path"
                      :title="check.asset_qualified_name"
                      >{{ check.asset_qualified_name }}</small
                    >
                  </td>
                  <td v-if="!props.domainId">
                    <a
                      v-if="check.asset?.data_domain_id"
                      :href="`#domains/${check.asset.data_domain_id}`"
                      >{{ check.asset.data_domain_name }}</a
                    >
                    <span v-else class="data-quality__muted">{{
                      check.asset?.source_system_id ? 'Enterprise shared' : 'Unassigned'
                    }}</span>
                  </td>
                  <td>
                    <MarketplaceStatusBadge
                      :label="qualityStatus(check.current_outcome)"
                      :tone="qualityTone(check.current_outcome)"
                      with-indicator
                    />
                  </td>
                  <td v-if="props.domainId">
                    {{ check.score == null ? 'Not assessed' : `${check.score}%` }}
                  </td>
                  <td>
                    <QualityMeasurement
                      v-if="
                        check.latest_result?.measured_value == null &&
                        check.latest_result?.measured_value_json != null
                      "
                      :result="check.latest_result"
                    />
                    <span v-else>{{ qualityMeasurement(check.latest_result) }}</span
                    ><small
                      v-if="check.latest_result?.threshold_json != null"
                      class="quality-checks__threshold"
                      >{{ qualityThreshold(check.latest_result.threshold_json) }}</small
                    >
                  </td>
                  <td>
                    <span v-if="trendLoading" role="status">Loading trend…</span
                    ><span v-else-if="trendError" class="data-quality__muted">Unavailable</span
                    ><CheckMeasurementTrend v-else :points="pointsByCheck.get(check.id) ?? []" />
                  </td>
                  <td>{{ qualityDate(check.latest_result?.executed_at) }}</td>
                  <td>
                    <button
                      class="text-link quality-checks__history"
                      type="button"
                      :aria-label="`View history for ${check.name}`"
                      @click="selectedCheck = check"
                    >
                      View history <ArrowRight aria-hidden="true" />
                    </button>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <footer class="data-quality__pagination">
            <span
              >{{ offset + 1 }}–{{ Math.min(offset + pageSize, inventory.total) }} of
              {{ inventory.total }} checks</span
            >
            <div>
              <button :disabled="offset === 0" @click="offset -= pageSize">Previous</button
              ><span>Page {{ page }} of {{ pages }}</span
              ><button :disabled="offset + pageSize >= inventory.total" @click="offset += pageSize">
                Next
              </button>
            </div>
          </footer>
        </template>
      </section>
    </MarketplaceDetailLayout>
    <AssetQualityCheckDialog
      v-if="selectedCheck"
      :key="selectedCheck.id"
      :check="selectedCheck"
      @close="selectedCheck = null"
    />
  </section>
</template>
<style scoped>
.quality-checks__sort {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  flex-shrink: 0;
}
.quality-checks__sort select {
  min-height: var(--form-control-height);
  padding: var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
}
.quality-checks__table-wrap {
  position: relative;
}
.quality-checks__table-wrap:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: calc(-1 * var(--focus-width));
}
.quality-checks__table {
  min-width: 980px;
  table-layout: fixed;
}
.quality-checks__column--name {
  width: 20%;
}
.quality-checks__column--asset {
  width: 14%;
}
.quality-checks__column--domain {
  width: 8%;
}
.quality-checks__column--result {
  width: 15%;
}
.quality-checks__column--measurement {
  width: 9%;
}
.quality-checks__column--trend {
  width: 11%;
}
.quality-checks__column--date {
  width: 10%;
}
.quality-checks__column--actions {
  width: 13%;
}
.quality-checks__table:not(.data-quality__inventory-table) th {
  background: var(--bg-subtle);
  padding: var(--space-2);
}
.quality-checks__table th button {
  min-height: var(--space-6);
}
.quality-checks__table td :deep(details) {
  max-width: 10rem;
}
.quality-checks__table td :deep(pre) {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.quality-checks .data-quality__metric {
  min-height: calc(var(--space-6) * 3);
}
.quality-checks__table td {
  overflow-wrap: anywhere;
}
.quality-checks__table:not(.data-quality__inventory-table) td {
  font-size: var(--font-size-caption);
  padding: var(--space-2);
}
.quality-checks__name {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.quality-checks__name > span {
  min-width: 0;
}
.quality-checks__name small,
.quality-checks__threshold,
.quality-checks__path {
  display: block;
  margin-top: var(--space-1);
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
}
.quality-checks__path {
  max-width: 100%;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.data-quality__inventory-table .quality-checks__name small {
  margin-top: 0;
  font-size: var(--font-size-caption);
}
.quality-checks__check-link {
  padding: 0;
  border: 0;
  background: none;
  color: var(--fg-primary);
  font: inherit;
  font-weight: 700;
  text-align: left;
  cursor: pointer;
}
.quality-checks__check-link:hover {
  text-decoration: underline;
}
.quality-checks__history {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  white-space: nowrap;
}
.quality-checks__history svg {
  width: var(--space-4);
  height: var(--space-4);
}
.quality-checks__table a {
  color: var(--link-color);
  text-decoration: none;
}
.quality-checks__table a:hover {
  text-decoration: underline;
}
</style>

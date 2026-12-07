<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import type { CoverageOverview } from '../../services/generated/coverage_overview';
import type { CoverageMetric } from '../../services/generated/coverage_metric';
import type { CoveragePage } from '../../services/generated/coverage_page';
import type { CoverageAssetPage } from '../../services/generated/coverage_asset_page';
import type { Attribution } from '../../services/generated/attribution';
import type { MaturityOverviewOptions } from '../../services/dataManagementMaturity';
import { getCoverageParentAssets, getCoverageRecords } from '../../services/dataManagementMaturity';
import { resolveMaturityStatus } from './maturityStatus';
import MaturityStatusIndicator from './MaturityStatusIndicator.vue';
import EntityIcon from '../shared/EntityIcon.vue';

const props = defineProps<{
  coverage: CoverageOverview | null;
  error: string;
  options: MaturityOverviewOptions;
}>();
const items = [
  {
    key: 'approved_cdes_with_data_quality_coverage_gaps',
    title: 'Approved CDEs with coverage gaps',
    icon: 'critical_data_element',
  },
  {
    key: 'data_products_with_data_quality_coverage_gaps',
    title: 'Data Products with coverage gaps',
    icon: 'data_product',
  },
  {
    key: 'source_systems_with_data_quality_coverage_gaps',
    title: 'Source Systems with coverage gaps',
    icon: 'source_system',
  },
] as const;
const assetKey = 'data_assets_without_active_checks' as const;
const assetMetric = computed(() =>
  props.coverage?.summary.find((metric) => metric.key === assetKey),
);
const domainRows = computed(() => props.coverage?.rows ?? []);
const drillKey = ref<CoveragePage['key'] | null>(null);
const drillClassification = ref<CoveragePage['classification']>(null);
const drillAttribution = ref<Attribution | null>(null);
const drillPage = ref(1);
const drillData = ref<CoveragePage | null>(null);
const drillError = ref('');
const drillLoading = ref(false);
const selectedParent = ref<CoveragePage['records'][number] | null>(null);
const assetPage = ref(1);
const assetData = ref<CoverageAssetPage | null>(null);
const drawerPanel = ref<HTMLElement | null>(null);
const closeButton = ref<HTMLButtonElement | null>(null);
let previousFocus: HTMLElement | null = null;
let controller: AbortController | undefined;
let requestId = 0;
const numberFormat = new Intl.NumberFormat();
const metric = (key: CoverageMetric['key']) =>
  props.coverage?.summary.find((value) => value.key === key);
const rowMetric = (row: CoverageOverview['rows'][number], key: CoverageMetric['key']) =>
  row.metrics.find((value) => value.key === key);
// Show the complement of the API's rounded gap percentage so charts agree with table cells.
function coveredPercentage(metric: CoverageMetric) {
  return metric.percentage === null ? 'Not applicable' : `${(100 - metric.percentage).toFixed(1)}%`;
}
function attributionName(value: Attribution) {
  // Name direct domains and special buckets the same way as the maturity table.
  return value.kind === 'domain'
    ? (value.domain_name ?? 'Data Domain')
    : value.kind === 'unassigned'
      ? 'Unassigned'
      : 'Enterprise / shared';
}
function distribution(metric: CoverageMetric | undefined) {
  // Keep full, partial and absent check coverage legible without relying on color.
  if (!metric?.denominator) return [];
  return [
    { label: 'Fully covered', count: metric.fully_covered, className: 'full' },
    { label: 'Partially covered', count: metric.partially_covered, className: 'partial' },
    { label: 'No coverage', count: metric.uncovered, className: 'none' },
  ];
}
function openDrill(
  key: CoveragePage['key'],
  classification: CoveragePage['classification'] = null,
  attribution: Attribution | null = null,
) {
  // A card, chart segment or table cell opens its exact server-side population.
  previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  drillKey.value = key;
  drillClassification.value = classification;
  drillAttribution.value = attribution;
  drillPage.value = 1;
  selectedParent.value = null;
  void loadDrill();
  void nextTick(() => closeButton.value?.focus());
}
defineExpose({ openDrill });
function closeDrill() {
  // Restore focus to the control that opened the evidence dialog.
  controller?.abort();
  drillKey.value = null;
  drillData.value = null;
  assetData.value = null;
  selectedParent.value = null;
  void nextTick(() => previousFocus?.focus());
}
// Keep keyboard movement inside the evidence dialog until the visitor closes it.
function handleDrawerKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    event.preventDefault();
    closeDrill();
    return;
  }
  if (event.key !== 'Tab' || !drawerPanel.value) return;
  const controls = [
    ...drawerPanel.value.querySelectorAll<HTMLElement>('button:not(:disabled), a[href]'),
  ];
  if (!controls.length) return;
  const first = controls[0];
  const last = controls[controls.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}
async function loadDrill() {
  // Cancel the previous page so rapid scope or category changes cannot show stale records.
  if (!drillKey.value) return;
  controller?.abort();
  controller = new AbortController();
  const current = ++requestId;
  drillLoading.value = true;
  drillError.value = '';
  drillData.value = null;
  try {
    const target = drillAttribution.value;
    const result = await getCoverageRecords(
      drillKey.value,
      {
        ...props.options,
        classification: drillClassification.value,
        gapsOnly: drillClassification.value === null,
        domainId: target?.kind === 'domain' ? (target.domain_id ?? undefined) : undefined,
        bucket:
          target?.kind === 'enterprise_shared' || target?.kind === 'unassigned'
            ? target.kind
            : undefined,
        page: drillPage.value,
      },
      controller.signal,
    );
    if (current === requestId) drillData.value = result;
  } catch {
    if (current === requestId && !controller.signal.aborted)
      drillError.value = 'Coverage records could not be loaded.';
  } finally {
    if (current === requestId) drillLoading.value = false;
  }
}
async function openParent(record: CoveragePage['records'][number]) {
  // Parent records lead to bounded Asset evidence; Asset records lead to their detail page.
  if (!drillKey.value || drillKey.value === assetKey) return;
  selectedParent.value = record;
  assetPage.value = 1;
  await loadParent();
}
async function loadParent() {
  // Fetch one page of linked eligible Assets for the selected parent.
  if (!drillKey.value || drillKey.value === assetKey || !selectedParent.value) return;
  controller?.abort();
  controller = new AbortController();
  const current = ++requestId;
  drillLoading.value = true;
  drillError.value = '';
  assetData.value = null;
  try {
    const result = await getCoverageParentAssets(
      drillKey.value,
      selectedParent.value.id,
      assetPage.value,
      undefined,
      controller.signal,
    );
    if (current === requestId) assetData.value = result;
  } catch {
    if (current === requestId && !controller.signal.aborted)
      drillError.value = 'Linked Assets could not be loaded.';
  } finally {
    if (current === requestId) drillLoading.value = false;
  }
}
function changePage(next: number) {
  // Page the current evidence level without fetching unrelated records.
  if (selectedParent.value) {
    assetPage.value = next;
    void loadParent();
  } else {
    drillPage.value = next;
    void loadDrill();
  }
}
watch(
  () => props.options,
  () => closeDrill(),
  { deep: true },
);
onBeforeUnmount(() => controller?.abort());
</script>

<template>
  <section class="maturity-coverage" aria-labelledby="dq-coverage-heading">
    <div class="maturity-coverage__heading">
      <h2 id="dq-coverage-heading">Data Quality coverage</h2>
      <p>Active checks establish coverage; execution results show quality.</p>
    </div>
    <div v-if="error" role="alert" class="maturity-coverage__message">
      Data Quality coverage is unavailable. {{ error }}
    </div>
    <div v-else-if="!coverage" role="status" class="maturity-coverage__message">
      Loading Data Quality coverage…
    </div>
    <template v-else>
      <div class="maturity-coverage__cards">
        <article v-for="item in items" :key="item.key" class="maturity-coverage-card">
          <header class="maturity-coverage-card__header">
            <EntityIcon :entity-type="item.icon" size="md" variant="soft" />
            <h3>{{ item.title }}</h3>
          </header>
          <template
            v-for="coverageMetric in [metric(item.key)]"
            :key="coverageMetric?.key ?? item.key"
            ><template v-if="coverageMetric">
              <button
                type="button"
                class="maturity-coverage-card__value"
                :disabled="!coverageMetric.numerator"
                :aria-label="`${item.title}: ${coverageMetric.numerator} of ${coverageMetric.denominator} mapped, show gaps`"
                @click="openDrill(item.key)"
              >
                {{ numberFormat.format(coverageMetric.numerator) }} /
                {{ numberFormat.format(coverageMetric.denominator) }}
              </button>
              <p class="maturity-coverage-card__support">
                {{
                  coverageMetric.percentage === null
                    ? 'Not applicable'
                    : `${coverageMetric.percentage}% of mapped eligible records`
                }}
              </p>
              <MaturityStatusIndicator :status="resolveMaturityStatus(coverageMetric, item.key)" />
              <div
                class="maturity-coverage-card__distribution"
                :aria-label="`${coverageMetric.fully_covered} fully covered, ${coverageMetric.partially_covered} partially covered, ${coverageMetric.uncovered} uncovered`"
              >
                <button
                  v-for="part in distribution(coverageMetric)"
                  :key="part.className"
                  type="button"
                  :class="`maturity-coverage-bar--${part.className}`"
                  :style="{ width: `${(100 * part.count) / coverageMetric.denominator}%` }"
                  :disabled="!part.count"
                  :aria-label="`${part.count} ${part.label.toLowerCase()} ${item.title.toLowerCase()}; show records`"
                  @click="
                    openDrill(
                      item.key,
                      part.className === 'full'
                        ? 'fully_covered'
                        : part.className === 'partial'
                          ? 'partially_covered'
                          : 'uncovered',
                    )
                  "
                />
              </div>
              <ul class="maturity-coverage-card__legend">
                <li v-for="part in distribution(coverageMetric)" :key="part.className">
                  <span :class="`maturity-coverage-dot--${part.className}`" /> {{ part.count }}
                  {{ part.label.toLowerCase() }}
                </li>
              </ul>
              <button
                v-if="
                  item.key !== 'source_systems_with_data_quality_coverage_gaps' &&
                  coverageMetric.unmapped
                "
                type="button"
                class="maturity-coverage-link"
                @click="openDrill(item.key, 'unmapped')"
              >
                {{ coverageMetric.unmapped }} unmapped
                {{
                  item.key === 'approved_cdes_with_data_quality_coverage_gaps'
                    ? 'approved CDEs'
                    : 'Data Products'
                }}
                →
              </button>
            </template></template
          >
        </article>
      </div>
      <div class="maturity-coverage__charts">
        <section class="maturity-coverage-chart" aria-labelledby="asset-coverage-heading">
          <h3 id="asset-coverage-heading">Asset check coverage</h3>
          <template v-if="assetMetric">
            <p>
              <strong>{{
                assetMetric.denominator ? coveredPercentage(assetMetric) : 'Not applicable'
              }}</strong>
              of {{ numberFormat.format(assetMetric.denominator) }} eligible Assets covered by
              active checks.
            </p>
            <div
              class="maturity-coverage-card__distribution"
              :aria-label="`${assetMetric.fully_covered} covered Assets, ${assetMetric.uncovered} uncovered Assets`"
            >
              <button
                v-if="assetMetric.fully_covered"
                type="button"
                class="maturity-coverage-bar--full"
                :style="{
                  width: `${(100 * assetMetric.fully_covered) / assetMetric.denominator}%`,
                }"
                aria-label="Show covered Assets"
                @click="openDrill(assetKey, 'fully_covered')"
              />
              <button
                v-if="assetMetric.uncovered"
                type="button"
                class="maturity-coverage-bar--none"
                :style="{ width: `${(100 * assetMetric.uncovered) / assetMetric.denominator}%` }"
                aria-label="Show uncovered Assets"
                @click="openDrill(assetKey, 'uncovered')"
              />
            </div>
            <p class="maturity-coverage-chart__legend">
              {{ numberFormat.format(assetMetric.fully_covered) }} covered ·
              {{ numberFormat.format(assetMetric.uncovered) }} uncovered
            </p>
          </template>
        </section>
        <section class="maturity-coverage-chart" aria-labelledby="domain-coverage-heading">
          <h3 id="domain-coverage-heading">Coverage by domain</h3>
          <div
            v-for="row in domainRows"
            :key="`${row.attribution.kind}:${row.attribution.domain_id}`"
            class="maturity-coverage-chart__row"
          >
            <span>{{ attributionName(row.attribution) }}</span>
            <template
              v-for="domainMetric in [rowMetric(row, assetKey)]"
              :key="domainMetric?.key ?? assetKey"
              ><template v-if="domainMetric">
                <div
                  class="maturity-coverage-card__distribution"
                  :aria-label="`${attributionName(row.attribution)}: ${domainMetric.fully_covered} covered and ${domainMetric.uncovered} uncovered Assets`"
                >
                  <button
                    v-if="domainMetric.fully_covered"
                    type="button"
                    class="maturity-coverage-bar--full"
                    :style="{
                      width: `${(100 * domainMetric.fully_covered) / domainMetric.denominator}%`,
                    }"
                    :aria-label="`Show covered Assets in ${attributionName(row.attribution)}`"
                    @click="openDrill(assetKey, 'fully_covered', row.attribution)"
                  />
                  <button
                    v-if="domainMetric.uncovered"
                    type="button"
                    class="maturity-coverage-bar--none"
                    :style="{
                      width: `${(100 * domainMetric.uncovered) / domainMetric.denominator}%`,
                    }"
                    :aria-label="`Show uncovered Assets in ${attributionName(row.attribution)}`"
                    @click="openDrill(assetKey, 'uncovered', row.attribution)"
                  />
                </div>
                <strong>{{
                  domainMetric.denominator ? coveredPercentage(domainMetric) : '—'
                }}</strong>
                <small>({{ domainMetric.fully_covered }} / {{ domainMetric.denominator }})</small>
              </template></template
            >
          </div>
        </section>
      </div>
    </template>
    <div
      v-if="drillKey"
      class="maturity-coverage-drawer"
      role="dialog"
      aria-modal="true"
      aria-label="Coverage records"
      @keydown="handleDrawerKeydown"
    >
      <div ref="drawerPanel" class="maturity-coverage-drawer__panel">
        <header>
          <h2>{{ selectedParent ? selectedParent.display_name : 'Coverage records' }}</h2>
          <button
            ref="closeButton"
            type="button"
            class="maturity-coverage-link"
            @click="closeDrill"
          >
            Close
          </button>
        </header>
        <p v-if="selectedParent">
          {{ selectedParent.covered_assets }} covered and
          {{ selectedParent.uncovered_assets }} uncovered of
          {{ selectedParent.linked_assets }} linked eligible Assets.
        </p>
        <p v-if="drillLoading" role="status">Loading records…</p>
        <p v-else-if="drillError" role="alert">
          {{ drillError }}
          <button type="button" @click="selectedParent ? loadParent() : loadDrill()">Retry</button>
        </p>
        <template v-else-if="selectedParent && assetData">
          <button type="button" class="maturity-coverage-link" @click="selectedParent = null">
            ← Back to parents
          </button>
          <ul>
            <li v-for="asset in assetData.records" :key="asset.id">
              <a :href="`#assets/${asset.id}?tab=data-quality`" class="maturity-coverage-link">{{
                asset.display_name
              }}</a>
              — {{ asset.covered ? 'Covered' : 'Uncovered' }}
            </li>
          </ul>
        </template>
        <ul v-else-if="drillData">
          <li v-for="record in drillData.records" :key="record.id">
            <a
              v-if="drillKey === assetKey"
              :href="`#assets/${record.id}?tab=data-quality`"
              class="maturity-coverage-link"
              >{{ record.display_name }}</a
            >
            <button v-else type="button" class="maturity-coverage-link" @click="openParent(record)">
              {{ record.display_name }}
            </button>
            — {{ record.classification.replace('_', ' ') }}; {{ record.covered_assets }} /
            {{ record.linked_assets }} Assets covered
          </li>
        </ul>
        <p
          v-if="!drillLoading && (selectedParent ? assetData?.total === 0 : drillData?.total === 0)"
        >
          No records in this population.
        </p>
        <nav
          v-if="!drillLoading && (selectedParent ? assetData : drillData)"
          aria-label="Coverage records pagination"
        >
          <button
            type="button"
            :disabled="(selectedParent ? assetPage : drillPage) <= 1"
            @click="changePage((selectedParent ? assetPage : drillPage) - 1)"
          >
            Previous</button
          ><span>Page {{ selectedParent ? assetPage : drillPage }}</span
          ><button
            type="button"
            :disabled="
              (selectedParent ? (assetData?.total ?? 0) : (drillData?.total ?? 0)) <=
              (selectedParent ? assetPage : drillPage) * 25
            "
            @click="changePage((selectedParent ? assetPage : drillPage) + 1)"
          >
            Next
          </button>
        </nav>
      </div>
    </div>
  </section>
</template>

<style scoped>
.maturity-coverage {
  margin-block: var(--space-2);
}
.maturity-coverage__heading {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-2);
}
.maturity-coverage h2 {
  margin: 0;
  font-size: var(--font-size-section-heading);
}
.maturity-coverage__heading p,
.maturity-coverage-card__support,
.maturity-coverage-chart__legend {
  margin: 0;
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.maturity-coverage__cards {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-3);
}
.maturity-coverage-card,
.maturity-coverage-chart {
  min-width: 0;
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.maturity-coverage-card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--space-1);
}
.maturity-coverage-card__header {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
}
.maturity-coverage-card h3,
.maturity-coverage-chart h3 {
  margin: 0;
  font-size: var(--font-size-body);
}
.maturity-coverage-card__value {
  min-height: 0;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--status-danger);
  font: inherit;
  font-size: var(--font-size-section-heading);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  cursor: pointer;
}
.maturity-coverage-card__value:disabled {
  cursor: default;
}
.maturity-coverage-card__distribution {
  display: flex;
  width: 100%;
  min-height: var(--space-3);
  overflow: hidden;
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
}
.maturity-coverage-card__distribution button {
  min-width: 0;
  min-height: var(--space-3);
  height: var(--space-3);
  padding: 0;
  border: 0;
  cursor: pointer;
}
.maturity-coverage-card__distribution button:disabled {
  cursor: default;
}
.maturity-coverage-bar--full,
.maturity-coverage-dot--full {
  background: var(--status-success);
}
.maturity-coverage-bar--partial,
.maturity-coverage-dot--partial {
  background: var(--status-warning);
}
.maturity-coverage-bar--none,
.maturity-coverage-dot--none {
  background: var(--status-danger);
}
.maturity-coverage-card__legend {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin: 0;
  padding: 0;
  list-style: none;
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.maturity-coverage-card__legend li {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
}
.maturity-coverage-card__legend span {
  width: var(--space-2);
  height: var(--space-2);
  border-radius: var(--radius-pill);
}
.maturity-coverage-link {
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--link-color);
  font: inherit;
  text-decoration: underline;
  cursor: pointer;
}
.maturity-coverage__charts {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3);
  margin-top: var(--space-3);
}
.maturity-coverage-chart p {
  margin: var(--space-2) 0;
}
.maturity-coverage-chart p strong {
  font-size: var(--font-size-section-heading);
  color: var(--fg-primary);
}
.maturity-coverage-chart__row {
  display: grid;
  grid-template-columns: minmax(8rem, 1fr) minmax(5rem, 2fr) 3rem 5rem;
  align-items: center;
  gap: var(--space-2);
  margin-top: var(--space-2);
  font-size: var(--font-size-caption);
}
.maturity-coverage-chart__row small {
  text-align: end;
  color: var(--fg-muted);
}
.maturity-coverage__message {
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.maturity-coverage-drawer {
  position: fixed;
  z-index: 100;
  inset: 0;
  display: flex;
  justify-content: flex-end;
  background: color-mix(in srgb, var(--fg-primary) 30%, transparent);
}
.maturity-coverage-drawer__panel {
  width: min(100%, 34rem);
  height: 100%;
  overflow: auto;
  padding: var(--space-5);
  background: var(--bg-surface);
  box-shadow: var(--navigation-panel-shadow);
}
.maturity-coverage-drawer__panel header,
.maturity-coverage-drawer__panel nav {
  display: flex;
  justify-content: space-between;
  gap: var(--space-3);
  align-items: center;
}
.maturity-coverage-drawer__panel li {
  margin-block: var(--space-2);
}
.maturity-coverage :is(button, [tabindex]):focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
@media (max-width: 75rem) {
  .maturity-coverage__cards {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 56rem) {
  .maturity-coverage__cards,
  .maturity-coverage__charts {
    grid-template-columns: 1fr;
  }
  .maturity-coverage__heading {
    display: block;
  }
}
@media (max-width: 36rem) {
  .maturity-coverage-chart__row {
    grid-template-columns: minmax(6rem, 1fr) minmax(4rem, 2fr) 3rem;
  }
  .maturity-coverage-chart__row small {
    grid-column: 2 / -1;
  }
}
</style>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { AlertTriangle, BadgeCheck, CircleAlert, ExternalLink } from '@lucide/vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import AppSelect from '../shared/AppSelect.vue';
import MarketplaceLoadingRows from '../shared/MarketplaceLoadingRows.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import QualityMeasurement from './QualityMeasurement.vue';
import {
  getCheckResultHistory,
  getCheckHistoryInPeriod,
  getCheckTrends,
  type DataQualityCheckRead,
  type DataQualityResultRead,
} from '../../services/dataQuality';
import { qualityDate, qualityStatus, qualityTone, qualityThreshold } from './qualityPresentation';
import CheckMeasurementTrend from './CheckMeasurementTrend.vue';
import CheckBusinessRuleCard from './CheckBusinessRuleCard.vue';
import './assetQuality.css';

const props = defineProps<{ check: DataQualityCheckRead }>();
defineEmits<{ close: [] }>();
const history = ref<Awaited<ReturnType<typeof getCheckResultHistory>> | null>(null);
const offset = ref(0);
const loading = ref(false);
const error = ref('');
const period = ref<7 | 30 | 90 | 'all'>('all');
const trendDays = ref<7 | 30 | 90>(30);
const points = ref<DataQualityResultRead[]>([]);
const trendError = ref('');
const trendLoading = ref(false);
const periodEnd = new Date();
const content = ref<HTMLDivElement | null>(null);
const activeSection = ref('overview');
let requestNumber = 0;
let trendRequest = 0;
async function loadHistory() {
  const request = ++requestNumber;
  loading.value = true;
  error.value = '';
  try {
    const result = await (period.value === 'all'
      ? getCheckResultHistory(props.check.id, offset.value)
      : getCheckHistoryInPeriod(
          props.check.id,
          offset.value,
          new Date(periodEnd.getTime() - period.value * 86400000).toISOString(),
          periodEnd.toISOString(),
        ));
    if (request === requestNumber) history.value = result;
  } catch {
    if (request === requestNumber) error.value = 'Check history could not be loaded.';
  } finally {
    if (request === requestNumber) loading.value = false;
  }
}
async function loadTrend() {
  const request = ++trendRequest;
  trendLoading.value = true;
  trendError.value = '';
  points.value = [];
  try {
    const result = await getCheckTrends([props.check.id], trendDays.value);
    if (request === trendRequest) points.value = result.items[0]?.points ?? [];
  } catch {
    if (request === trendRequest) trendError.value = 'Measurement trend could not be loaded.';
  } finally {
    if (request === trendRequest) trendLoading.value = false;
  }
}
watch([() => props.check.id, offset], loadHistory, { immediate: true });
watch([() => props.check.id, trendDays], loadTrend, { immediate: true });
watch(period, () => {
  if (offset.value) offset.value = 0;
  else void loadHistory();
});
onBeforeUnmount(() => {
  requestNumber++;
  trendRequest++;
});
const currentOutcome = computed(
  () => props.check.current_outcome ?? props.check.latest_result?.outcome,
);
const currentStatus = computed(() => qualityStatus(currentOutcome.value));
const currentTone = computed(() => qualityTone(currentOutcome.value));
const currentStatusIcon = computed(() => {
  if (currentTone.value === 'warning') return AlertTriangle;
  if (currentTone.value === 'success') return BadgeCheck;
  return CircleAlert;
});
const historyPageSize = computed(() => history.value?.limit ?? 10);
const historyPage = computed(() =>
  history.value ? Math.floor(offset.value / historyPageSize.value) + 1 : 1,
);
const historyPages = computed(() =>
  history.value ? Math.ceil(history.value.total / historyPageSize.value) : 1,
);
const historyStart = computed(() => (history.value?.items.length ? offset.value + 1 : 0));
const historyEnd = computed(() =>
  history.value ? Math.min(offset.value + history.value.items.length, history.value.total) : 0,
);
const thresholdRows = computed(() => {
  const threshold = props.check.latest_result?.threshold_json;
  if (!isJsonObject(threshold)) return [];
  const unit = typeof threshold.unit === 'string' ? threshold.unit : null;
  const rows: { label: string; value: string }[] = [];
  const format = (value: unknown, operator: '>=' | '<=') => {
    if (typeof value !== 'number' && typeof value !== 'string') return null;
    const suffix = unit === 'percent' ? '%' : unit ? ` ${unit}` : '';
    return `${operator} ${value}${suffix}`;
  };
  const pass = format(threshold.pass_at_least, '>=');
  const passMaximum = format(threshold.pass_at_most, '<=');
  const warn = format(threshold.warn_at_least, '>=');
  const warnMaximum = format(threshold.warn_at_most, '<=');
  const minimum = format(threshold.minimum, '>=');
  const maximum = format(threshold.maximum, '<=');
  if (pass) rows.push({ label: 'Pass', value: pass });
  else if (passMaximum) rows.push({ label: 'Pass', value: passMaximum });
  if (warn) rows.push({ label: 'Warn', value: warn });
  else if (warnMaximum) rows.push({ label: 'Warn', value: warnMaximum });
  if (!pass && !passMaximum && minimum) rows.push({ label: 'Minimum', value: minimum });
  if (!warn && !warnMaximum && maximum) rows.push({ label: 'Maximum', value: maximum });
  if (unit) rows.push({ label: 'Unit', value: unit });
  return rows;
});
function isJsonObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}
function goToSection(section: string) {
  activeSection.value = section;
  const target = content.value?.querySelector<HTMLElement>(`[data-section="${section}"]`);
  if (typeof target?.scrollIntoView !== 'function') return;
  const prefersReducedMotion =
    window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
  target.scrollIntoView({
    behavior: prefersReducedMotion ? 'auto' : 'smooth',
    block: 'start',
  });
}
const json = (value: unknown) => (value == null ? '—' : JSON.stringify(value, null, 2));
</script>
<template>
  <MarketplaceDialog
    class="quality-check-dialog"
    :title="check.name"
    widescreen
    @close="$emit('close')"
  >
    <template #heading="{ titleId }">
      <div class="quality-check-dialog__heading">
        <span
          class="quality-check-dialog__status-icon"
          :class="`quality-check-dialog__status-icon--${currentTone}`"
        >
          <component :is="currentStatusIcon" aria-hidden="true" />
        </span>
        <div class="quality-check-dialog__heading-copy">
          <h2 :id="titleId">{{ check.name }}</h2>
          <p :title="check.description || undefined">
            {{ check.description || 'No description available.' }}
          </p>
          <div class="quality-check-dialog__asset-context">
            <template v-if="check.asset">
              <a :href="`#assets/${check.asset_id}?tab=data-quality`" @click="$emit('close')">{{
                check.asset.name
              }}</a>
              <span aria-hidden="true">·</span>
              <span>{{ check.asset.asset_type_name }}</span>
            </template>
            <span class="quality-check-dialog__instance">{{
              check.external_instance || check.provider
            }}</span>
          </div>
        </div>
        <a
          v-if="check.external_url && /^https?:\/\//i.test(check.external_url)"
          class="button button-secondary quality-check-dialog__source"
          :href="check.external_url"
          target="_blank"
          rel="noopener noreferrer"
        >
          <ExternalLink :size="16" aria-hidden="true" />
          View in source system
        </a>
      </div>
    </template>

    <div ref="content" class="quality-check-dialog__body asset-quality">
      <dl class="quality-check-dialog__metadata" aria-label="Check details">
        <div>
          <dt>Check type</dt>
          <dd>{{ check.check_type || '—' }}</dd>
        </div>
        <div>
          <dt>Severity</dt>
          <dd>{{ check.severity }}</dd>
        </div>
        <div>
          <dt>Weight</dt>
          <dd>{{ check.weight }}</dd>
        </div>
        <div>
          <dt>Provider</dt>
          <dd>{{ check.provider }}</dd>
        </div>
        <div>
          <dt>Instance</dt>
          <dd>{{ check.external_instance || '—' }}</dd>
        </div>
        <div>
          <dt>External check ID</dt>
          <dd class="quality-check-dialog__metadata-id">
            <span :title="check.external_check_id || undefined">
              {{ check.external_check_id || '—' }}
            </span>
          </dd>
        </div>
      </dl>

      <div class="quality-check-dialog__layout">
        <nav class="quality-check-dialog__nav" aria-label="Check details sections">
          <button
            v-for="section in [
              { id: 'overview', label: 'Overview' },
              { id: 'business-rules', label: 'Business rules' },
              { id: 'definition', label: 'Definition' },
              { id: 'history-trends', label: 'Results & history' },
              { id: 'technical-details', label: 'Technical details' },
            ]"
            :key="section.id"
            type="button"
            :aria-current="activeSection === section.id ? 'location' : undefined"
            :class="{ 'is-active': activeSection === section.id }"
            @click="goToSection(section.id)"
          >
            {{ section.label }}
          </button>
        </nav>

        <div class="quality-check-dialog__content">
          <section
            class="quality-check-dialog__section quality-check-dialog__overview-grid"
            data-section="overview"
          >
            <article
              class="quality-check-dialog__card quality-check-dialog__current-result"
              data-section="current-result"
            >
              <header class="quality-check-dialog__card-header">
                <h3>Current result</h3>
                <span v-if="check.latest_result">
                  Executed {{ qualityDate(check.latest_result.executed_at) }}
                </span>
              </header>
              <div
                class="quality-check-dialog__outcome"
                :class="`quality-check-dialog__outcome--${currentTone}`"
              >
                <component :is="currentStatusIcon" aria-hidden="true" />
                <div>
                  <strong>{{ currentStatus }}</strong>
                  <p :title="check.latest_result?.message || undefined">
                    {{
                      check.latest_result?.message ||
                      (check.latest_result
                        ? 'No result message is available.'
                        : 'No current result is available for this check.')
                    }}
                  </p>
                </div>
              </div>
              <div class="quality-check-dialog__measurement">
                <span class="quality-check-dialog__eyebrow">Measurement</span>
                <strong><QualityMeasurement :result="check.latest_result" /></strong>
              </div>
            </article>

            <article class="quality-check-dialog__card quality-check-dialog__trend-card">
              <header class="quality-check-dialog__card-header">
                <h3>Measurement trend</h3>
                <AppSelect
                  id="quality-check-chart-period"
                  v-model="trendDays"
                  label="Chart period"
                  label-hidden
                  size="compact"
                  :options="[
                    { value: 7, label: 'Last 7 days' },
                    { value: 30, label: 'Last 30 days' },
                    { value: 90, label: 'Last 90 days' },
                  ]"
                />
              </header>
              <MarketplaceLoadingRows
                v-if="trendLoading"
                label="Loading measurement history…"
                :rows="2"
                compact
              />
              <p v-else-if="trendError" role="alert">
                {{ trendError }}
                <button type="button" class="text-link" @click="loadTrend">
                  Retry measurement history
                </button>
              </p>
              <CheckMeasurementTrend v-else :points="points" expanded />
            </article>

            <article class="quality-check-dialog__card quality-check-dialog__thresholds">
              <header class="quality-check-dialog__card-header">
                <h3>Thresholds</h3>
              </header>
              <dl v-if="thresholdRows.length" class="quality-check-dialog__threshold-list">
                <div v-for="row in thresholdRows" :key="row.label">
                  <dt>{{ row.label }}</dt>
                  <dd>{{ row.value }}</dd>
                </div>
              </dl>
              <p v-else class="quality-check-dialog__empty">
                No structured thresholds are available.
              </p>
            </article>

            <CheckBusinessRuleCard :check-id="check.id" @navigate="$emit('close')" />

            <article
              class="quality-check-dialog__card quality-check-dialog__history"
              data-section="history-trends"
            >
              <header class="quality-check-dialog__card-header">
                <h3>Recent results</h3>
                <AppSelect
                  id="quality-check-result-period"
                  v-model="period"
                  label="Result period"
                  label-hidden
                  size="compact"
                  :options="[
                    { value: 'all', label: 'All recorded results' },
                    { value: 7, label: 'Last 7 days' },
                    { value: 30, label: 'Last 30 days' },
                    { value: 90, label: 'Last 90 days' },
                  ]"
                />
              </header>
              <MarketplaceLoadingRows
                v-if="loading"
                label="Loading check history…"
                :rows="3"
                compact
              />
              <div v-else-if="error" role="alert">
                {{ error }}
                <button class="button button-secondary" type="button" @click="loadHistory">
                  Retry check history
                </button>
              </div>
              <p v-else-if="!history?.total" class="quality-check-dialog__empty">
                No historical results recorded.
              </p>
              <div v-else class="quality-check-dialog__table-wrap">
                <table>
                  <caption class="sr-only">
                    Historical results for
                    {{
                      check.name
                    }}
                  </caption>
                  <thead>
                    <tr>
                      <th scope="col">Executed</th>
                      <th scope="col">Outcome</th>
                      <th scope="col">Measurement</th>
                      <th scope="col">Threshold</th>
                      <th scope="col">Execution reference</th>
                      <th scope="col">Message</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="result in history.items" :key="result.id">
                      <td data-label="Executed">
                        <time
                          class="quality-check-dialog__timestamp"
                          :datetime="result.executed_at"
                          :title="qualityDate(result.executed_at)"
                        >
                          {{ qualityDate(result.executed_at) }}
                        </time>
                      </td>
                      <td data-label="Outcome">
                        <MarketplaceStatusBadge
                          :label="qualityStatus(result.outcome)"
                          :tone="qualityTone(result.outcome)"
                          with-indicator
                        />
                      </td>
                      <td data-label="Measurement">
                        <QualityMeasurement :result="result" />
                      </td>
                      <td data-label="Threshold">
                        {{
                          result.threshold_json == null
                            ? '—'
                            : qualityThreshold(result.threshold_json)
                        }}
                      </td>
                      <td data-label="Execution reference">
                        <span
                          class="quality-check-dialog__reference"
                          :title="result.execution_reference || String(result.execution_id)"
                        >
                          {{ result.execution_reference || result.execution_id }}
                        </span>
                      </td>
                      <td data-label="Message">
                        <div class="quality-check-dialog__message-wrap">
                          <span
                            class="quality-check-dialog__message"
                            :title="result.message || undefined"
                            >{{ result.message || '—' }}</span
                          >
                          <details class="quality-check-dialog__row-details">
                            <summary aria-label="Show record and execution status">Details</summary>
                            <p>Record status: {{ result.record_status }}</p>
                            <p v-if="result.execution_status">
                              Execution status: {{ result.execution_status }}
                            </p>
                          </details>
                        </div>
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <nav
                v-if="history && history.total > historyPageSize"
                class="quality-check-dialog__pagination"
                aria-label="Check result history pages"
              >
                <span>
                  {{ historyStart }}–{{ historyEnd }} of {{ history.total }} results
                  <span v-if="historyPages > 1">
                    · Page {{ historyPage }} of {{ historyPages }}
                  </span>
                </span>
                <div>
                  <button
                    class="button button-secondary"
                    type="button"
                    :disabled="loading || offset === 0"
                    @click="offset = Math.max(0, offset - historyPageSize)"
                  >
                    Newer
                  </button>
                  <button
                    class="button button-secondary"
                    type="button"
                    :disabled="loading || offset + historyPageSize >= history.total"
                    @click="offset += historyPageSize"
                  >
                    Older
                  </button>
                </div>
              </nav>
            </article>
          </section>

          <section
            class="quality-check-dialog__section quality-check-dialog__card"
            data-section="definition"
          >
            <header class="quality-check-dialog__card-header">
              <h3>Definition</h3>
            </header>
            <pre class="quality-check-dialog__definition">{{
              check.definition || 'No definition recorded.'
            }}</pre>
          </section>

          <section
            class="quality-check-dialog__section quality-check-dialog__card"
            data-section="technical-details"
          >
            <header class="quality-check-dialog__card-header">
              <h3>Technical details</h3>
            </header>
            <dl class="quality-check-dialog__technical-list">
              <div>
                <dt>Check lifecycle</dt>
                <dd>{{ check.status }}</dd>
              </div>
              <div>
                <dt>Asset qualified name</dt>
                <dd>{{ check.asset_qualified_name || '—' }}</dd>
              </div>
              <div>
                <dt>Provider</dt>
                <dd>{{ check.provider }}</dd>
              </div>
              <div>
                <dt>Instance</dt>
                <dd>{{ check.external_instance || '—' }}</dd>
              </div>
              <div>
                <dt>External check ID</dt>
                <dd>{{ check.external_check_id || '—' }}</dd>
              </div>
              <div>
                <dt>Freshness interval</dt>
                <dd>
                  {{
                    check.freshness_interval_hours == null
                      ? '—'
                      : `${check.freshness_interval_hours} hours`
                  }}
                </dd>
              </div>
              <div v-if="check.latest_result">
                <dt>Latest execution</dt>
                <dd>
                  {{ check.latest_result.execution_reference || check.latest_result.execution_id }}
                  <span v-if="check.latest_result.execution_status">
                    · {{ check.latest_result.execution_status }}
                  </span>
                  · {{ check.latest_result.record_status }}
                </dd>
              </div>
              <div>
                <dt>Created</dt>
                <dd>{{ qualityDate(check.created_at) }}</dd>
              </div>
              <div>
                <dt>Updated</dt>
                <dd>{{ qualityDate(check.updated_at) }}</dd>
              </div>
            </dl>
            <details
              v-if="check.latest_result?.threshold_json != null"
              class="quality-check-dialog__raw"
            >
              <summary>Full threshold data</summary>
              <pre>{{ json(check.latest_result.threshold_json) }}</pre>
            </details>
          </section>
        </div>
      </div>
    </div>

    <template #footer>
      <div class="quality-check-dialog__footer">
        <p>
          <span>Last updated</span>
          <strong>{{ qualityDate(check.latest_result?.executed_at) }}</strong>
        </p>
        <div>
          <button class="button button-secondary" type="button" @click="$emit('close')">
            Close
          </button>
          <a
            v-if="!check.asset && Number.isFinite(check.asset_id)"
            class="button button-secondary"
            :href="`#assets/${check.asset_id}?tab=data-quality`"
            @click="$emit('close')"
          >
            View asset
          </a>
        </div>
      </div>
    </template>
  </MarketplaceDialog>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { X } from '@lucide/vue';
import { ApiError } from '../../services/auth';
import { getMaturityRecords } from '../../services/dataManagementMaturity';
import type { AttributionScope } from '../../services/generated/attribution_scope';
import type { DrilldownPage } from '../../services/generated/drilldown_page';
import type { Metric } from '../../services/generated/metric';
import EntityIcon from '../shared/EntityIcon.vue';
import { maturityEntities, maturityEntityType, maturityEntityRoute } from './maturityPresentation';

const props = defineProps<{
  kpiKey: DrilldownPage['definition']['key'];
  population: DrilldownPage['population'];
  domainIds: number[];
  domainScope: 'direct' | 'descendants';
  includeEnterpriseShared: boolean;
  includeUnassigned: boolean;
  domainId?: number;
  bucket?: 'enterprise_shared' | 'unassigned';
  sourceSystemIds?: number[];
  sourceUnassigned?: boolean;
  page: number;
  pageSize?: number;
  overviewMetric?: Metric;
}>();
const emit = defineEmits<{
  close: [];
  navigate: [route: string];
  refresh: [];
  stateChange: [state: { population?: 'numerator' | 'denominator'; page?: number }];
  unauthorized: [status: 401 | 403];
}>();

const dialog = ref<HTMLDialogElement | null>(null);
const closeButton = ref<HTMLButtonElement | null>(null);
const result = ref<DrilldownPage | null>(null);
const error = ref('');
const loading = ref(true);
const unauthorized = ref(false);
const numberFormat = new Intl.NumberFormat();
const totalPages = computed(() =>
  Math.max(1, Math.ceil((result.value?.total ?? 0) / (result.value?.page_size ?? 25))),
);
const countChanged = computed(
  () =>
    props.overviewMetric !== undefined &&
    result.value !== null &&
    (props.overviewMetric.numerator !== result.value.metric.numerator ||
      props.overviewMetric.denominator !== result.value.metric.denominator),
);
const evaluatedAt = computed(() =>
  result.value ? formatEvaluationTime(result.value.evaluation.evaluation_completed_at) : '',
);
const currentScopeLabel = computed(() => {
  if (result.value) return attributionLabel(result.value.applied_scope);
  if (props.bucket === 'enterprise_shared') return 'Enterprise / shared';
  if (props.bucket === 'unassigned') return 'Unassigned';
  if (props.domainId !== undefined) return 'Selected Data Domain';
  return props.domainIds.length
    ? `${numberFormat.format(props.domainIds.length)} selected Data Domains`
    : 'All domains';
});

function formatEvaluationTime(value: string): string {
  return new Intl.DateTimeFormat(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZone: 'UTC',
    timeZoneName: 'short',
  }).format(new Date(value));
}

const reasonLabels: Readonly<Record<string, string>> = {
  no_business_values: 'No Business Value records.',
  no_meaningful_business_values: 'No meaningful Business Value recorded.',
  no_current_contracted_use_cases: 'No current contracted Use Cases.',
  blank_description: 'Description is blank.',
  no_owner_assignment: 'No owner assignment.',
  conflicting_inherited_owners: 'Conflicting inherited owners.',
  no_effective_business_term_link: 'No effective Business Term link.',
  approved: 'Approved CDE.',
};
const entityType = computed(() => maturityEntityType(result.value?.definition.entity_type ?? ''));

function attributionLabel(scope: AttributionScope): string {
  if (scope.kind === 'domain') return scope.domain_name ?? 'Selected Data Domain';
  if (scope.kind === 'enterprise_shared') return 'Enterprise / shared';
  if (scope.kind === 'unassigned') return 'Unassigned';
  const selected = scope.domain_name;
  if (selected) return selected;
  if (scope.resolved_domain_ids.length) {
    return `${numberFormat.format(scope.resolved_domain_ids.length)} selected Data Domains`;
  }
  return 'All domains';
}

function displayReason(reason: string | null | undefined, code: string | null | undefined) {
  return reason || (code ? reasonLabels[code] : undefined) || 'Eligible record.';
}

let controller: AbortController | undefined;
let requestNumber = 0;
async function loadRecords() {
  controller?.abort();
  controller = new AbortController();
  const requestId = ++requestNumber;
  result.value = null;
  error.value = '';
  unauthorized.value = false;
  loading.value = true;
  try {
    result.value = await getMaturityRecords(
      props.kpiKey,
      {
        domainIds: props.domainIds,
        domainScope: props.domainScope,
        includeEnterpriseShared: props.includeEnterpriseShared,
        includeUnassigned: props.includeUnassigned,
        population: props.population,
        page: props.page,
        pageSize: props.pageSize ?? 25,
        ...(props.domainId === undefined ? {} : { domainId: props.domainId }),
        ...(props.bucket === undefined ? {} : { bucket: props.bucket }),
        sourceSystemIds: props.sourceSystemIds,
        sourceUnassigned: props.sourceUnassigned,
      },
      controller.signal,
    );
  } catch (caught) {
    if (controller.signal.aborted || requestId !== requestNumber) return;
    if (caught instanceof ApiError && (caught.status === 401 || caught.status === 403)) {
      unauthorized.value = true;
      emit('unauthorized', caught.status);
    } else {
      error.value =
        caught instanceof ApiError
          ? caught.message
          : 'Records could not be loaded. Please try again.';
    }
  } finally {
    if (requestId === requestNumber) loading.value = false;
  }
}

watch(
  () =>
    [
      props.kpiKey,
      props.population,
      props.domainIds.join(','),
      props.domainScope,
      props.includeEnterpriseShared,
      props.includeUnassigned,
      props.domainId,
      props.bucket,
      props.sourceSystemIds?.join(','),
      props.sourceUnassigned,
      props.page,
      props.pageSize,
    ] as const,
  () => void loadRecords(),
  { immediate: true },
);
onMounted(() => {
  dialog.value?.showModal();
  closeButton.value?.focus();
});
onBeforeUnmount(() => {
  requestNumber++;
  controller?.abort();
  if (dialog.value?.open) dialog.value.close();
});

function close() {
  emit('close');
}
function setPopulation(population: 'numerator' | 'denominator') {
  emit('stateChange', { population, page: 1 });
}
function changePage(page: number) {
  emit('stateChange', { page });
}
</script>

<template>
  <dialog
    ref="dialog"
    class="maturity-drawer"
    aria-labelledby="maturity-drawer-title"
    aria-modal="true"
    @cancel.prevent="close"
    @click.self="close"
  >
    <header class="maturity-drawer__header">
      <div>
        <p class="maturity-drawer__eyebrow">
          {{ currentScopeLabel }}
          <span v-if="sourceSystemIds?.length">
            · Source System #{{ sourceSystemIds.join(', ') }}</span
          >
          <span v-else-if="sourceUnassigned"> · Assets without a Source System</span>
        </p>
        <h2 id="maturity-drawer-title">
          {{ result?.definition.label ?? kpiKey }}
        </h2>
      </div>
      <button
        ref="closeButton"
        class="maturity-drawer__close"
        type="button"
        aria-label="Close KPI records"
        @click="close"
      >
        <X aria-hidden="true" />
      </button>
    </header>

    <div v-if="result" class="maturity-drawer__summary">
      <strong>
        {{ numberFormat.format(result.metric.numerator) }} /
        {{ numberFormat.format(result.metric.denominator) }}
      </strong>
      <span>
        {{
          result.metric.percentage === null
            ? 'Not applicable'
            : `${result.metric.percentage.toFixed(1)}%`
        }}
        · evaluated {{ evaluatedAt }}
      </span>
      <p v-if="countChanged" role="status">
        This fresh drill-down differs from the overview because live data changed.
        <button type="button" @click="emit('refresh')">Refresh the overview</button>
      </p>
    </div>

    <div class="maturity-drawer__toolbar">
      <div class="maturity-drawer__populations" role="group" aria-label="Record population">
        <button
          type="button"
          :aria-pressed="population === 'numerator'"
          @click="setPopulation('numerator')"
        >
          {{ kpiKey === 'approved_cdes' ? 'Approved CDEs' : 'Gaps' }}
        </button>
        <button
          type="button"
          :aria-pressed="population === 'denominator'"
          @click="setPopulation('denominator')"
        >
          All eligible records
        </button>
      </div>
      <span v-if="result" class="maturity-drawer__total">
        {{ numberFormat.format(result.total) }} records
      </span>
    </div>

    <div v-if="loading" class="maturity-drawer__loading" role="status" aria-live="polite">
      <span class="maturity-skeleton" /><span class="maturity-skeleton" /><span
        class="maturity-skeleton"
      />
      Loading records…
    </div>
    <div v-else-if="unauthorized" class="maturity-drawer__message" role="alert">
      Your administrator access is no longer available. The records have been cleared.
    </div>
    <div v-else-if="error" class="maturity-drawer__message" role="alert">
      <p>{{ error }}</p>
      <button class="maturity-button" type="button" @click="void loadRecords()">Retry</button>
    </div>
    <div v-else-if="result?.records.length === 0" class="maturity-drawer__message">
      No records are available in this population and scope.
    </div>
    <ul v-else-if="result" class="maturity-records" aria-label="KPI records">
      <li v-for="record in result.records" :key="record.id">
        <EntityIcon
          v-if="entityType"
          :entity-type="maturityEntities[entityType].icon"
          size="md"
          variant="soft"
        />
        <div class="maturity-records__content">
          <a
            v-if="entityType"
            :href="`#${maturityEntityRoute(entityType, record.id)}`"
            @click.prevent="emit('navigate', maturityEntityRoute(entityType, record.id))"
          >
            {{ record.display_name }}
          </a>
          <strong v-else>{{ record.display_name }}</strong>
          <span class="maturity-records__metadata">
            {{ record.status }} ·
            {{
              record.attribution.domain_name ??
              (record.attribution.kind === 'enterprise_shared'
                ? 'Enterprise / shared'
                : record.attribution.kind === 'unassigned'
                  ? 'Unassigned'
                  : 'Data Domain')
            }}
          </span>
          <span v-if="population === 'denominator'" class="maturity-records__reason">
            {{
              record.matches_numerator
                ? displayReason(record.reason, record.reason_code)
                : 'No gap identified.'
            }}
          </span>
          <span v-else class="maturity-records__reason">
            {{ displayReason(record.reason, record.reason_code) }}
          </span>
          <span v-if="record.context" class="maturity-records__context">{{ record.context }}</span>
        </div>
      </li>
    </ul>

    <footer v-if="result && result.total > 0" class="maturity-drawer__footer">
      <span>Page {{ result.page }} of {{ totalPages }}</span>
      <div>
        <button
          class="maturity-button"
          type="button"
          :disabled="page <= 1 || loading"
          @click="changePage(page - 1)"
        >
          Previous
        </button>
        <button
          class="maturity-button"
          type="button"
          :disabled="page >= totalPages || loading"
          @click="changePage(page + 1)"
        >
          Next
        </button>
      </div>
    </footer>
  </dialog>
</template>

<style scoped>
.maturity-drawer {
  position: fixed;
  inset: 0 0 0 auto;
  width: min(100%, 42rem);
  max-width: none;
  height: 100dvh;
  max-height: none;
  margin: 0;
  padding: 0;
  overflow: auto;
  border: 0;
  border-left: var(--border-width) solid var(--border-default);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--shadow-xs);
}
.maturity-drawer__header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-4);
  padding: var(--space-5);
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.maturity-drawer__eyebrow,
.maturity-records__metadata,
.maturity-records__context {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.maturity-drawer__header h2 {
  margin: var(--space-1) 0 0;
  color: var(--fg-heading);
  font-size: var(--font-size-section-title);
}
.maturity-drawer__close,
.maturity-button {
  display: inline-flex;
  min-width: 44px;
  min-height: 44px;
  align-items: center;
  justify-content: center;
  gap: var(--space-1);
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--workspace-control-border, var(--border-default));
  border-radius: var(--radius-md);
  background: var(--standard-action-background);
  color: var(--standard-action-text);
}
.maturity-drawer__close:hover,
.maturity-button:hover:not(:disabled) {
  background: var(--standard-action-hover-background);
}
.maturity-drawer__close:focus-visible,
.maturity-button:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.maturity-drawer__summary,
.maturity-drawer__toolbar,
.maturity-drawer__footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-4) var(--space-5);
}
.maturity-drawer__summary {
  align-items: flex-start;
  flex-direction: column;
  background: var(--bg-subtle);
}
.maturity-drawer__summary > span,
.maturity-drawer__total {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.maturity-drawer__summary p {
  margin: 0;
}
.maturity-drawer__summary p button {
  padding: 0;
  background: transparent;
  color: var(--link-color);
  text-decoration: underline;
}
.maturity-drawer__populations {
  display: inline-flex;
  flex-wrap: wrap;
  gap: var(--space-1);
}
.maturity-drawer__populations button {
  min-height: 40px;
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
}
.maturity-drawer__populations button[aria-pressed='true'] {
  border-color: var(--workspace-slate);
  background: var(--bg-subtle);
  color: var(--fg-heading);
  font-weight: 600;
}
.maturity-records {
  display: grid;
  margin: 0;
  padding: 0 var(--space-5);
  list-style: none;
}
.maturity-records li {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding-block: var(--space-4);
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.maturity-records__content {
  display: grid;
  min-width: 0;
  gap: var(--space-1);
}
.maturity-records__content a {
  color: var(--link-color);
  font-weight: 600;
  overflow-wrap: anywhere;
}
.maturity-records__content a:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.maturity-records__reason {
  color: var(--fg-primary);
  font-size: var(--font-size-small);
}
.maturity-records__context {
  overflow-wrap: anywhere;
}
.maturity-drawer__footer {
  position: sticky;
  bottom: 0;
  border-top: var(--border-width) solid var(--border-default);
  background: var(--bg-surface);
}
.maturity-drawer__footer > div {
  display: flex;
  gap: var(--space-2);
}
.maturity-drawer__loading,
.maturity-drawer__message {
  display: grid;
  gap: var(--space-3);
  padding: var(--space-5);
}
.maturity-skeleton {
  display: block;
  height: 3rem;
  border-radius: var(--radius-card);
  background: var(--border-subtle);
}
.maturity-button:disabled {
  /* Preserve readable disabled pagination labels. */
  opacity: 1;
  cursor: not-allowed;
}
@media (max-width: 600px) {
  .maturity-drawer {
    width: 100%;
    border-left: 0;
  }
  .maturity-drawer__header,
  .maturity-drawer__summary,
  .maturity-drawer__toolbar,
  .maturity-drawer__footer {
    padding-inline: var(--space-3);
  }
  .maturity-drawer__toolbar {
    align-items: flex-start;
    flex-direction: column;
  }
}
</style>

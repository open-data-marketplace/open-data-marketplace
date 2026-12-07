<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue';
import { ChevronDown, ChevronRight, Clock, Database, Network } from '@lucide/vue';
import type { ScanScopeReportItem } from '../../services/generated/scan_scope_report_item';
import type { ScanScopeReportPage } from '../../services/generated/scan_scope_report_page';
import type { ScopeReportFilters } from '../../services/generated/scope_report_filters';
import { getScopeReport } from '../../services/sourceOperationHistory';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import SourceScanScopeTimeline from './SourceScanScopeTimeline.vue';
import { operationNumber, operationSeconds, operationTimestamp } from './operationHistory';

const props = defineProps<{
  row: ScanScopeReportItem;
  sourceId: number;
  operationId: number;
  filters: ScopeReportFilters;
  depth: number;
  path?: string;
}>();
const childrenOpen = ref(false);
const timelineOpen = ref(false);
const children = ref<ScanScopeReportPage | null>(null);
const loading = ref(false);
const error = ref('');
const offset = ref(0);
let controller: AbortController | undefined;
const fullName = computed(() =>
  props.path ? `${props.path} / ${props.row.name}` : props.row.name,
);
const label = computed(
  () =>
    ({
      completed: 'Completed',
      processing: 'Processing',
      warning: 'Needs attention',
      failed: 'Failed',
      cancelled: 'Cancelled',
      skipped: 'Skipped',
      unknown: 'Not recorded',
    })[props.row.status],
);
const tone = computed(() => {
  switch (props.row.status) {
    case 'completed':
      return 'success';
    case 'failed':
      return 'danger';
    case 'warning':
      return 'warning';
    case 'processing':
      return 'info';
    default:
      return 'neutral';
  }
});
async function loadChildren() {
  controller?.abort();
  const request = new AbortController();
  controller = request;
  loading.value = true;
  error.value = '';
  try {
    const result = await getScopeReport(
      props.sourceId,
      props.operationId,
      {
        ...props.filters,
        parent_scope_id: props.row.scope_id,
        offset: offset.value,
      },
      request.signal,
    );
    if (!request.signal.aborted) children.value = result;
  } catch (reason) {
    if (!request.signal.aborted)
      error.value = reason instanceof Error ? reason.message : 'Child scopes could not be loaded.';
  } finally {
    if (!request.signal.aborted) loading.value = false;
  }
}
function expand() {
  if (!props.row.children_count) {
    timelineOpen.value = !timelineOpen.value;
    return;
  }
  childrenOpen.value = !childrenOpen.value;
  if (childrenOpen.value && !children.value) void loadChildren();
}
function changePage(direction: number) {
  offset.value += direction * (props.filters.limit || 25);
  void loadChildren();
}
onBeforeUnmount(() => controller?.abort());
</script>
<template>
  <tr :class="{ 'scope-parent-row': row.children_count > 0 }">
    <th scope="row">
      <div class="scope-name" :style="{ '--scope-depth': String(depth) }">
        <button
          type="button"
          class="scope-icon-button"
          :aria-label="`${row.children_count ? 'Expand children of' : 'Show timeline for'} ${row.name}`"
          :aria-expanded="row.children_count ? childrenOpen : timelineOpen"
          @click="expand"
        >
          <component
            :is="(row.children_count ? childrenOpen : timelineOpen) ? ChevronDown : ChevronRight"
            :size="16"
            aria-hidden="true"
          />
        </button>
        <component :is="row.kind === 'schema' ? Network : Database" :size="16" aria-hidden="true" />
        <span :title="row.name"
          ><span class="sr-only">{{ row.kind }} </span>{{ row.name }}</span
        >
        <button
          v-if="row.children_count"
          type="button"
          class="scope-icon-button"
          :aria-label="`Show timeline for ${row.name}`"
          :aria-expanded="timelineOpen"
          @click="timelineOpen = !timelineOpen"
        >
          <Clock :size="14" aria-hidden="true" />
        </button>
      </div>
    </th>
    <td><MarketplaceStatusBadge :label="label" :tone="tone" /></td>
    <td class="scope-times">
      <time v-if="row.started_at" :datetime="row.started_at">{{
        operationTimestamp(row.started_at)
      }}</time
      ><span v-else>Not recorded</span>
      <time v-if="row.completed_at" :datetime="row.completed_at">{{
        operationTimestamp(row.completed_at)
      }}</time>
      <span v-else>{{ row.status === 'processing' ? 'In progress' : 'Not recorded' }}</span>
    </td>
    <td>
      {{ row.duration_seconds == null ? 'Not recorded' : operationSeconds(row.duration_seconds) }}
    </td>
    <td
      v-for="key in ['observed', 'created', 'updated', 'unchanged'] as const"
      :key="key"
      class="scope-number"
    >
      {{ row.counts[key] == null ? 'Not recorded' : operationNumber(row.counts[key])
      }}<span v-if="row.partial && row.counts[key] != null" title="Partial retained coverage"
        >*</span
      >
    </td>
    <td class="scope-number">
      {{
        row.counts.marked_missing == null
          ? 'Not assessed'
          : operationNumber(row.counts.marked_missing)
      }}<span
        v-if="row.missing_partial && row.counts.marked_missing != null"
        title="Known subtotal; assessment is partial"
        >*</span
      >
    </td>
    <td class="scope-information">
      {{ row.information }}<span v-if="row.partial"> · Partial rollup</span>
    </td>
  </tr>
  <tr v-if="timelineOpen" class="scope-detail-row">
    <td colspan="10"><SourceScanScopeTimeline :row="row" :path="fullName" /></td>
  </tr>
  <template v-if="childrenOpen">
    <tr v-if="loading">
      <td colspan="10" role="status">Loading child scopes…</td>
    </tr>
    <tr v-else-if="error">
      <td colspan="10" role="alert" class="scope-report-error">
        {{ error }}
        <button type="button" class="button button-secondary" @click="loadChildren">
          Retry child scopes
        </button>
      </td>
    </tr>
    <template v-else>
      <SourceScanScopeRow
        v-for="child in children?.items || []"
        :key="child.scope_id"
        :row="child"
        :source-id="sourceId"
        :operation-id="operationId"
        :filters="filters"
        :depth="depth + 1"
        :path="fullName"
      />
      <tr v-if="children && children.total > (filters.limit || 25)">
        <td colspan="10">
          <div class="scope-report-pagination">
            <span
              >{{ offset + 1 }}–{{ Math.min(offset + (filters.limit || 25), children.total) }} of
              {{ children.total }} child scopes</span
            >
            <button
              type="button"
              class="button button-secondary"
              :disabled="offset === 0"
              @click="changePage(-1)"
            >
              Previous children of {{ row.name }}
            </button>
            <button
              type="button"
              class="button button-secondary"
              :disabled="offset + (filters.limit || 25) >= children.total"
              @click="changePage(1)"
            >
              Next children of {{ row.name }}
            </button>
          </div>
        </td>
      </tr>
    </template>
  </template>
</template>

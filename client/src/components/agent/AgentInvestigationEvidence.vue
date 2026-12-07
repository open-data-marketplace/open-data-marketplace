<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import type { EvidenceEnvelope } from '../../services/generated/evidence_envelope';
import type { SharedMetricRecordPage } from '../../services/generated/shared_metric_record_page';
import type { SharedMetricResult } from '../../services/generated/shared_metric_result';
import { continueAgentInvestigation, selectAgentEvidenceRecord } from '../../services/agentChat';

const props = defineProps<{
  conversationId: string;
  receipt: EvidenceEnvelope;
  continuationRef: string | null;
}>();
const emit = defineEmits<{ navigate: [route: string]; question: [text: string] }>();
const page = ref<SharedMetricRecordPage | null>(null);
const nextRef = ref<string | null>(null);
const loading = ref(false);
const error = ref('');
const notice = ref('');
const selectedId = ref<number | null>(null);
const currentEvidenceId = ref(props.receipt.evidence_id);
const metric = computed(() =>
  props.receipt.source_capability === 'shared_metric'
    ? (props.receipt.payload.result as SharedMetricResult | undefined)
    : null,
);
const displaySummary = computed(() =>
  page.value && page.value.offset > 0
    ? `${page.value.total} matching records; ${page.value.records.length} shown on this page.`
    : props.receipt.summary,
);

watch(
  () => [props.receipt, props.continuationRef] as const,
  () => {
    // Restore only the authorized checked page returned by the server.
    page.value =
      props.receipt.source_capability === 'shared_metric_records'
        ? (props.receipt.payload.block as SharedMetricRecordPage)
        : null;
    nextRef.value = props.continuationRef;
    currentEvidenceId.value = props.receipt.evidence_id;
    error.value = '';
    notice.value = '';
  },
  { immediate: true },
);

async function showNext() {
  // A stored cursor advances directly through the checked service, without a provider turn.
  if (!nextRef.value || loading.value) return;
  loading.value = true;
  error.value = '';
  try {
    const result = await continueAgentInvestigation(props.conversationId, nextRef.value);
    if ('metric_id' in result.page) {
      page.value = result.page;
      nextRef.value = result.continuation_ref;
      currentEvidenceId.value = result.evidence_id ?? currentEvidenceId.value;
      selectedId.value = null;
      notice.value = result.notice ?? '';
    }
  } catch {
    error.value = 'This page is unavailable. Refresh the investigation.';
  } finally {
    loading.value = false;
  }
}

async function selectRecord(recordId: number) {
  // Selection is checked against the stored page before follow-up questions use its identity.
  try {
    await selectAgentEvidenceRecord(props.conversationId, currentEvidenceId.value, recordId);
    selectedId.value = recordId;
    error.value = '';
  } catch {
    error.value = 'This record could not be selected. Refresh the investigation.';
  }
}

function recordRoute(recordId: number): string {
  // The checked metric determines the entity type behind these record IDs.
  return page.value?.metric_id === 'data_product.registered_reuse_pct'
    ? `products/${recordId}`
    : `use-cases/${recordId}`;
}
</script>

<template>
  <section class="agent-investigation-evidence" aria-label="Checked investigation evidence">
    <p class="agent-investigation-evidence__summary">{{ displaySummary }}</p>
    <p v-if="metric" class="agent-investigation-evidence__detail">
      {{ metric.numerator }} of {{ metric.denominator }} eligible entities ·
      {{
        metric.percentage === null
          ? 'Not applicable — no eligible entities'
          : `${metric.percentage}%`
      }}
    </p>
    <button
      v-if="metric && metric.metric_id !== 'cde.configured_quality_coverage_pct'"
      type="button"
      class="button button-secondary agent-investigation-evidence__action"
      @click="
        emit(
          'question',
          metric.metric_id === 'data_product.registered_reuse_pct'
            ? 'Show those Products'
            : 'Show those Use Cases',
        )
      "
    >
      Show underlying records
    </button>
    <template v-if="page">
      <p class="agent-investigation-evidence__detail">
        {{ page.total }} matching records · {{ page.offset + 1 }}–{{
          page.offset + page.records.length
        }}
        shown
      </p>
      <ul>
        <li v-for="record in page.records" :key="record.entity_id">
          <button
            class="button button-secondary"
            type="button"
            @click="selectRecord(record.entity_id)"
          >
            {{ record.name }}
          </button>
          <span v-if="selectedId === record.entity_id" role="status">Selected</span>
          <button
            class="button button-secondary"
            type="button"
            @click="emit('navigate', recordRoute(record.entity_id))"
          >
            Open record
          </button>
        </li>
      </ul>
      <button
        v-if="selectedId"
        class="button button-secondary"
        type="button"
        @click="emit('question', 'Explain this one')"
      >
        Explain selected record
      </button>
      <button
        v-if="nextRef"
        type="button"
        class="button button-secondary agent-investigation-evidence__action"
        :disabled="loading"
        @click="showNext"
      >
        {{ loading ? 'Loading…' : 'Show next page' }}
      </button>
      <p v-if="notice" role="status">{{ notice }}</p>
    </template>
    <p v-if="error" role="alert">{{ error }}</p>
  </section>
</template>

<style scoped>
.agent-investigation-evidence {
  margin-block: var(--space-3);
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.agent-investigation-evidence__summary {
  font-weight: 600;
}
.agent-investigation-evidence__detail {
  color: var(--fg-muted);
}
.agent-investigation-evidence ul {
  padding-inline-start: var(--space-5);
}
.agent-investigation-evidence button {
  cursor: pointer;
}
.agent-investigation-evidence__action {
  margin-block-start: var(--space-2);
}
.agent-investigation-evidence button:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: 2px;
}
</style>

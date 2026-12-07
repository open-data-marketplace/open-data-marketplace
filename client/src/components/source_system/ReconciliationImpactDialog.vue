<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref, useId } from 'vue';
import { X, Layers } from '@lucide/vue';
import type { ReconciliationDecision } from '../../services/generated/reconciliation_decision';
import type { ReconciliationImpact } from '../../services/generated/reconciliation_impact';
import type { UnityReconciliationFinding } from '../../services/generated/unity_reconciliation_finding';
import { ApiError, request } from '../../services/auth';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';

const props = defineProps<{ sourceId: number; finding: UnityReconciliationFinding }>();
const emit = defineEmits<{ close: []; saved: [decision: ReconciliationDecision['decision']] }>();
const dialog = ref<HTMLDialogElement>();
const titleId = useId();
const impact = ref<ReconciliationImpact>();
const decision = ref<ReconciliationDecision['decision']>();
const evidence = ref('');
const pending = ref(false);
const error = ref('');
const stale = ref(false);
const controller = new AbortController();
const removal = computed(() => decision.value === 'confirm_source_removal');
const label = computed(() =>
  removal.value ? 'Confirm source removal' : 'Retire from Marketplace',
);
const endpoint = `/source-systems/${props.sourceId}/reconciliation/${props.finding.asset_id}`;
const kinds = ['catalog', 'schema', 'table', 'view', 'column', 'volume', 'directory', 'file'];
const counts = computed(() =>
  Object.entries(impact.value?.counts ?? {}).sort(
    ([left], [right]) => kinds.indexOf(left) - kinds.indexOf(right),
  ),
);

// Open a native modal so focus stays inside the review until the administrator leaves it.
onMounted(async () => {
  dialog.value?.showModal();
  try {
    impact.value = await request<ReconciliationImpact>(
      `${endpoint}/impact`,
      'GET',
      undefined,
      undefined,
      controller.signal,
    );
  } catch (problem) {
    if (!controller.signal.aborted) {
      error.value = problem instanceof ApiError ? problem.message : 'Could not load schema impact.';
    }
  }
});
onBeforeUnmount(() => {
  controller.abort();
  dialog.value?.close();
});

function close() {
  // A submitted confirmation completes before the dialog allows another decision.
  if (!pending.value) emit('close');
}

function choose(value: ReconciliationDecision['decision']) {
  // Confirmation evidence and retirement reasons belong to their respective decisions.
  decision.value = value;
  evidence.value = '';
}

async function submit() {
  if (!impact.value || !decision.value || !evidence.value.trim() || pending.value || stale.value)
    return;
  const body: ReconciliationDecision = {
    decision: decision.value,
    evidence: evidence.value,
    token: impact.value.token,
  };
  pending.value = true;
  error.value = '';
  try {
    await request<void>(`${endpoint}/decision`, 'POST', body, undefined, controller.signal);
    if (!controller.signal.aborted) emit('saved', body.decision);
  } catch (problem) {
    if (!controller.signal.aborted) {
      error.value = problem instanceof ApiError ? problem.message : 'Could not save this decision.';
      stale.value = problem instanceof ApiError && problem.status === 409;
    }
  } finally {
    pending.value = false;
  }
}
</script>

<template>
  <Teleport to="body">
    <dialog
      ref="dialog"
      class="reconciliation-impact"
      :aria-labelledby="titleId"
      @cancel.prevent="close"
    >
      <header class="reconciliation-impact-header">
        <div>
          <h2 :id="titleId">Review {{ finding.kind }} impact</h2>
          <p>{{ finding.path.join('.') }}</p>
        </div>
        <button
          type="button"
          class="button button-secondary"
          aria-label="Close review"
          :disabled="pending"
          @click="close"
        >
          <X aria-hidden="true" />
        </button>
      </header>

      <p v-if="error" role="alert" class="reconciliation-impact-error">{{ error }}</p>
      <p v-if="!impact && !error" role="status">Loading impact…</p>
      <form class="reconciliation-impact-form" @submit.prevent="submit">
        <template v-if="impact">
          <fieldset :disabled="pending || stale">
            <legend>Decision</legend>
            <label>
              <input
                type="radio"
                name="decision"
                :checked="removal"
                :disabled="!impact.can_confirm_removal"
                @change="choose('confirm_source_removal')"
              />
              Confirm source removal
            </label>
            <label>
              <input
                type="radio"
                name="decision"
                :checked="decision === 'retire_from_marketplace'"
                @change="choose('retire_from_marketplace')"
              />
              Retire from Marketplace
            </label>
          </fieldset>

          <p
            v-if="decision"
            class="reconciliation-impact-summary"
            :class="{ 'reconciliation-impact-summary--removal': removal }"
          >
            {{
              removal
                ? 'Marks active and deprecated assets in this branch Missing. Existing references and history are retained.'
                : 'Hides these assets from browsing and new selection. Existing references and history are retained.'
            }}
          </p>

          <section aria-label="Affected assets">
            <h3>{{ removal ? 'Assets in this branch' : 'Affected assets' }}</h3>
            <ul class="reconciliation-impact-counts">
              <li v-for="[kind, count] in counts" :key="kind">
                {{ count }} {{ kind }}{{ count === 1 ? '' : 's' }}
              </li>
            </ul>
          </section>

          <section aria-label="Published Data Products">
            <h3>Published Data Products</h3>
            <ul v-if="impact.products.length" class="reconciliation-impact-products">
              <li v-for="product in impact.products" :key="product.id">
                <Layers aria-hidden="true" />
                <span
                  ><strong>{{ product.name }}</strong> · {{ product.version }}</span
                >
                <MarketplaceStatusBadge
                  v-if="decision"
                  :label="
                    removal && product.promised_output
                      ? 'Compatibility review'
                      : 'Existing references retained'
                  "
                  :tone="removal && product.promised_output ? 'warning' : 'neutral'"
                />
              </li>
            </ul>
            <p v-else>No published Data Products are affected.</p>
          </section>

          <label v-if="decision" class="reconciliation-impact-evidence">
            <span
              >{{ removal ? 'Removal evidence' : 'Retirement reason' }}
              <span aria-hidden="true">*</span></span
            >
            <textarea
              v-if="removal"
              v-model="evidence"
              required
              maxlength="2000"
              rows="2"
              placeholder="Source owner confirmation or removal record"
              :disabled="pending || stale"
            />
            <select v-else v-model="evidence" required :disabled="pending || stale">
              <option value="" disabled>Select reason</option>
              <option>Access withdrawn</option>
              <option>Out of Marketplace scope</option>
            </select>
          </label>
        </template>

        <footer>
          <button
            type="button"
            class="button button-secondary"
            autofocus
            :disabled="pending"
            @click="close"
          >
            Cancel
          </button>
          <button
            v-if="decision"
            type="submit"
            class="button button-primary"
            :disabled="pending || stale || !evidence.trim()"
          >
            {{ pending ? 'Saving…' : label }}
          </button>
        </footer>
      </form>
    </dialog>
  </Teleport>
</template>

<style scoped>
.reconciliation-impact {
  width: min(calc(100vw - var(--space-6)), var(--tag-dialog-width) * 1.5);
  max-width: var(--editor-form-max-width);
  max-height: calc(100dvh - var(--space-6));
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  overflow-wrap: anywhere;
  background: var(--bg-surface);
  color: var(--fg-primary);
}

.reconciliation-impact :is(h2, h3, p, ul) {
  margin: 0;
}

.reconciliation-impact h2 {
  font-size: var(--font-size-section-heading);
}

.reconciliation-impact-header,
.reconciliation-impact-form footer {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: var(--space-2);
}

.reconciliation-impact-form {
  display: grid;
  gap: var(--space-3);
  margin-top: var(--space-3);
}

.reconciliation-impact fieldset {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  padding: 0;
  border: 0;
  margin: 0;
}

.reconciliation-impact :is(legend, h3) {
  margin-bottom: var(--space-1);
  font-weight: 700;
}

.reconciliation-impact-summary,
.reconciliation-impact-counts,
.reconciliation-impact-products li {
  padding: var(--space-2);
}

.reconciliation-impact-summary {
  border-radius: var(--radius-sm);
  background: var(--entity-data-domain-background);
}

.reconciliation-impact-summary--removal {
  background: var(--status-warning-bg);
}

.reconciliation-impact-counts,
.reconciliation-impact-products li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2) var(--space-3);
}

.reconciliation-impact-counts {
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  list-style: none;
  text-transform: capitalize;
}

.reconciliation-impact-products {
  padding: 0;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
}

.reconciliation-impact-products li + li {
  border-top: var(--border-width) solid var(--border-subtle);
}

.reconciliation-impact-products .marketplace-status-badge {
  margin-inline-start: auto;
}

.reconciliation-impact svg {
  width: var(--space-4);
  height: var(--space-4);
  flex: none;
}

.reconciliation-impact-evidence {
  display: grid;
  gap: var(--space-1);
}

.reconciliation-impact-evidence span[aria-hidden] {
  color: var(--status-danger);
}

.reconciliation-impact :is(textarea, select) {
  width: 100%;
  padding: var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: inherit;
  font: inherit;
}

.reconciliation-impact-form footer {
  justify-content: flex-end;
  flex-wrap: wrap;
}

.reconciliation-impact-error {
  color: var(--status-danger);
}
</style>

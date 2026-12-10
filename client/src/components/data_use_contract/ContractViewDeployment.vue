<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, useId, watch } from 'vue';
import { ChevronDown, Info } from '@lucide/vue';
import { formatExactDateTime } from '../../utils/relativeDateTime';
import {
  getDataUseContract,
  getDataUseContractDeployedViews,
  retryDataUseContractDeployment,
  type DataUseContractDetailResponse,
} from '../../services/dataUseContracts';
import type { DataUseContractDeployedViews } from '../../services/generated/data_use_contract_deployed_views';

const props = defineProps<{ contract: DataUseContractDetailResponse; isAdmin: boolean }>();
const emit = defineEmits<{ updated: [contract: DataUseContractDetailResponse] }>();
const labels = {
  queued: 'Deployment queued',
  deploying: 'Deploying views',
  retry_scheduled: 'Deployment retry scheduled',
  blocked: 'Deployment blocked',
  deployed: 'Views deployed',
} as const;
const reasons: Record<string, string> = {
  catalog_unreachable: 'Marketplace could not reach Unity Catalog.',
  catalog_unavailable: 'Unity Catalog could not complete the deployment.',
  catalog_permission: 'Unity Catalog denied permission to deploy the views.',
  invalid_destination: 'The destination or approved source metadata needs attention.',
  name_collision:
    'A generated schema or view name conflicts with another object. No conflicting object was overwritten.',
  missing_destination:
    'This scope needs an enabled Unity Catalog source and a valid catalog assignment.',
};
const bundleDeployment = computed(
  () => props.contract.deployment_error === 'okf_deployment_unsupported',
);
const state = computed(() => props.contract.deployment_state);
const retrying = ref(false);
const error = ref('');
const nextAttempt = computed(() => formatExactDateTime(props.contract.deployment_next_attempt_at));
const panelId = useId();
const card = ref<HTMLElement | null>(null);
const trigger = ref<HTMLButtonElement | null>(null);
const expanded = ref(false);
const pinned = ref(false);
const hovered = ref(false);
const inventory = ref<DataUseContractDeployedViews | null | undefined>();
const loading = ref(false);
const inventoryError = ref(false);
let lookup: AbortController | undefined;

async function loadInventory() {
  // Keep the overview independent of Unity Catalog and reuse the result for this revision.
  if (loading.value || inventory.value !== undefined) return;
  const controller = new AbortController();
  lookup = controller;
  loading.value = true;
  inventoryError.value = false;
  try {
    const result = await getDataUseContractDeployedViews(props.contract.id, controller.signal);
    if (!controller.signal.aborted) inventory.value = result;
  } catch {
    if (!controller.signal.aborted) inventoryError.value = true;
  } finally {
    if (!controller.signal.aborted) loading.value = false;
  }
}

function openInventory() {
  if (state.value !== 'deployed') return;
  expanded.value = true;
  void loadInventory();
}

function closeInventory() {
  expanded.value = false;
  pinned.value = false;
}

function pointerEnter(event: PointerEvent) {
  if (event.pointerType !== 'mouse') return;
  hovered.value = true;
  openInventory();
}

function pointerLeave() {
  hovered.value = false;
  if (!pinned.value && !card.value?.matches(':focus-within')) closeInventory();
}

function focusLeaves(event: FocusEvent) {
  const next = event.relatedTarget;
  if (!hovered.value && !pinned.value && !(next instanceof Node && card.value?.contains(next))) {
    closeInventory();
  }
}

function toggleInventory() {
  if (pinned.value) closeInventory();
  else {
    pinned.value = true;
    openInventory();
  }
}

function dismissOutside(event: PointerEvent) {
  if (event.target instanceof Node && !card.value?.contains(event.target)) closeInventory();
}

function dismissOnEscape(event: KeyboardEvent) {
  if (!expanded.value || event.key !== 'Escape' || event.defaultPrevented) return;
  if (card.value?.matches(':focus-within')) trigger.value?.focus();
  closeInventory();
}

watch([() => props.contract.id, () => props.contract.implemented_revision_id, state], () => {
  lookup?.abort();
  loading.value = false;
  inventory.value = undefined;
  inventoryError.value = false;
  if (expanded.value && state.value === 'deployed') void loadInventory();
  else closeInventory();
});
onMounted(() => {
  document.addEventListener('pointerdown', dismissOutside);
  document.addEventListener('keydown', dismissOnEscape);
});
onUnmounted(() => {
  lookup?.abort();
  document.removeEventListener('pointerdown', dismissOutside);
  document.removeEventListener('keydown', dismissOnEscape);
});

watch(
  [state, () => props.contract.effective_revision_id],
  ([value], _previous, onCleanup) => {
    // Refresh pending work without moving focus or replacing the rest of the contract page.
    if (!value || value === 'deployed' || value === 'blocked') return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const saved = await getDataUseContract(props.contract.id);
        if (active && !retrying.value) emit('updated', saved);
      } catch {
        // Keep the last verified state visible during a temporary Marketplace error.
      } finally {
        if (active) timer = setTimeout(refresh, 10000);
      }
    }
    timer = setTimeout(refresh, 10000);
    onCleanup(() => {
      active = false;
      clearTimeout(timer);
    });
  },
  { immediate: true },
);

async function retry() {
  // Reload the contract after the administrator has queued another attempt.
  if (retrying.value) return;
  retrying.value = true;
  error.value = '';
  try {
    await retryDataUseContractDeployment(props.contract.id);
    emit('updated', await getDataUseContract(props.contract.id));
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'Unable to retry deployment.';
  } finally {
    retrying.value = false;
  }
}
</script>

<template>
  <section
    ref="card"
    class="glossary-edit-card deployment-card"
    aria-label="View deployment"
    @pointerenter="pointerEnter"
    @pointerleave="pointerLeave"
    @focusout="focusLeaves"
  >
    <h2 v-if="state === 'deployed'" class="deployment-heading">
      <button
        ref="trigger"
        class="deployment-trigger"
        type="button"
        :aria-expanded="expanded"
        :aria-controls="panelId"
        @focus="openInventory"
        @click="toggleInventory"
      >
        <Info aria-hidden="true" />
        {{ labels.deployed }}
        <ChevronDown class="deployment-chevron" aria-hidden="true" />
      </button>
    </h2>
    <div v-else-if="state" class="deployment-status">
      <Info aria-hidden="true" />
      <div aria-live="polite">
        <h2>{{ labels[state] }}</h2>
        <template v-if="bundleDeployment">
          <p>Unstructured access deployment is unavailable.</p>
          <p
            v-if="
              contract.data_products.some((row) => row.data_product.data_format !== 'unstructured')
            "
          >
            Structured deployment has not started for this mixed-format contract.
          </p>
        </template>
        <p v-else-if="contract.deployment_error">
          {{
            reasons[contract.deployment_error] ??
            'Marketplace could not verify the view deployment.'
          }}
        </p>
        <p v-if="state === 'retry_scheduled' && contract.deployment_next_attempt_at">
          Next attempt {{ nextAttempt }}
        </p>
      </div>
    </div>
    <div v-if="state === 'deployed'" v-show="expanded" class="deployment-popover">
      <section :id="panelId" class="deployment-inventory" :aria-labelledby="`${panelId}-title`">
        <header class="deployment-inventory-header">
          <h3 :id="`${panelId}-title`">Deployment details</h3>
          <span v-if="inventory" class="deployment-count">
            {{ inventory.views.length }} {{ inventory.views.length === 1 ? 'view' : 'views' }}
          </span>
        </header>
        <p v-if="loading" role="status">Loading deployed views…</p>
        <template v-else-if="inventoryError">
          <p role="status">Unable to verify deployed views in Unity Catalog.</p>
          <button type="button" class="button button-secondary" @click="loadInventory">
            Try again
          </button>
        </template>
        <template v-else-if="inventory">
          <dl>
            <dt>Catalog</dt>
            <dd>
              <code>{{ inventory.catalog }}</code>
            </dd>
            <dt>Schema</dt>
            <dd>
              <code>{{ inventory.schema_name }}</code>
            </dd>
          </dl>
          <h4>Deployed views</h4>
          <ul v-if="inventory.views.length">
            <li v-for="name in inventory.views" :key="name">
              <code>{{ name }}</code>
            </li>
          </ul>
          <p v-else>No views were found for this revision.</p>
        </template>
        <p v-else>No deployment details were recorded for this contract.</p>
      </section>
    </div>
    <button
      v-if="isAdmin && !bundleDeployment && (state === 'blocked' || state === 'retry_scheduled')"
      type="button"
      class="button button-secondary"
      :disabled="retrying"
      @click="retry"
    >
      {{ retrying ? 'Queuing retry…' : 'Retry deployment' }}
    </button>
    <p v-if="error" role="alert">{{ error }}</p>
  </section>
</template>

<style scoped>
.deployment-card {
  position: relative;
  display: grid;
  padding: var(--space-3) var(--space-4);
  gap: var(--space-3);
}
.deployment-status {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
}
.deployment-card svg {
  width: var(--space-5);
  height: var(--space-5);
  flex-shrink: 0;
}
.deployment-status h2,
.deployment-heading,
.deployment-card p {
  margin: 0;
  font-size: var(--font-size-small);
}
.deployment-card .button {
  justify-self: start;
}
.deployment-trigger {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  width: 100%;
  padding: 0;
  text-align: left;
  color: inherit;
  font: inherit;
  cursor: pointer;
  background: none;
  border: none;
}
.deployment-trigger:hover {
  text-decoration: underline;
}
.deployment-trigger:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.deployment-chevron {
  margin-inline-start: auto;
}
.deployment-popover {
  position: absolute;
  z-index: 2;
  inset-block-start: 100%;
  inset-inline-end: 0;
  width: min(27rem, calc(100vw - var(--space-8)));
  padding-block-start: var(--space-2);
}
.deployment-inventory {
  max-height: 55vh;
  padding: var(--space-4);
  overflow: auto;
  background: var(--bg-surface);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  box-shadow: var(--navigation-panel-shadow);
}
.deployment-inventory-header {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  justify-content: space-between;
  margin-block-end: var(--space-2);
}
.deployment-inventory h3,
.deployment-inventory h4 {
  margin: 0;
  font-size: var(--font-size-small);
}
.deployment-count {
  padding: var(--space-1) var(--space-2);
  font-size: var(--font-size-small);
  white-space: nowrap;
  background: var(--bg-subtle);
  border-radius: var(--radius-pill);
}
.deployment-inventory dl {
  padding: var(--space-2) var(--space-3);
  margin: 0 0 var(--space-3);
  font-size: var(--font-size-small);
  background: var(--bg-subtle);
  border-radius: var(--radius-md);
}
.deployment-inventory dt {
  font-weight: 600;
}
.deployment-inventory dd {
  margin: 0;
}
.deployment-inventory dd + dt {
  margin-block-start: var(--space-2);
}
.deployment-inventory ul {
  padding: 0;
  margin: var(--space-2) 0 0;
  list-style: none;
}
.deployment-inventory li {
  padding-block: var(--space-2);
  border-block-start: 1px solid var(--border-default);
}
.deployment-inventory code {
  font-size: var(--font-size-small);
  overflow-wrap: anywhere;
}
</style>

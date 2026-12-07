<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import { Activity, BrainCircuit, Database, Layers, RefreshCw } from '@lucide/vue';
import { getSemanticServices, getSemanticSetup } from '../../services/semanticServices';
import type { SemanticServicesStatus } from '../../services/generated/semantic_services_status';
import type { SemanticSetupStatus } from '../../services/generated/semantic_setup_status';
import EnableSemanticIndexingDialog from './EnableSemanticIndexingDialog.vue';

// The panel owns its polling lifetime; changing settings sections stops those requests.
const snapshot = ref<SemanticServicesStatus | null>(null);
const loading = ref(true);
const refreshing = ref(false);
const setup = ref<SemanticSetupStatus | null>(null);
const setupOpen = ref(false);
const error = ref('');
const setupLabel = computed(() =>
  setup.value?.state === 'READY'
    ? 'Indexing enabled'
    : setup.value && ['PREPARED', 'STARTING'].includes(setup.value.state)
      ? 'Start indexing'
      : 'Enable semantic indexing',
);
let active = true;
let poll: ReturnType<typeof setTimeout> | undefined;
// Hosted providers run in the cloud, so local model loading does not apply.
const hosted = computed(() => snapshot.value?.embedding_backend === 'azure_openai');
const cards = computed(() =>
  snapshot.value
    ? [
        {
          key: 'indexing' as const,
          label: 'Semantic indexing',
          icon: Layers,
          status: snapshot.value.indexing,
          description:
            'A separate worker processes queued jobs, generates embeddings and writes vectors to Qdrant.',
        },
        {
          key: 'embedding' as const,
          label: hosted.value ? 'Azure OpenAI embedding model' : 'Qwen embedding model',
          icon: BrainCircuit,
          status: snapshot.value.embedding,
          description: hosted.value
            ? 'Runs in the cloud on Azure OpenAI. Nothing is loaded locally; the API and indexing worker call the hosted deployment.'
            : 'Runs inside Python. The API and indexing worker each load their own model instance.',
        },
      ]
    : [],
);
const counts = computed(() =>
  snapshot.value
    ? [
        { label: 'Data Products', value: snapshot.value.statistics.data_products },
        { label: 'Use Cases', value: snapshot.value.statistics.use_cases },
        { label: 'Business Terms', value: snapshot.value.statistics.business_terms },
        { label: 'Data Issues', value: snapshot.value.statistics.data_issues },
      ]
    : [],
);
const total = computed(() => counts.value.reduce((sum, item) => sum + item.value, 0));

onMounted(() => {
  void refresh();
});
onBeforeUnmount(() => {
  // Late responses must not revive a closed settings panel or start another poll.
  active = false;
  clearTimeout(poll);
});
function schedule() {
  // Poll only after the previous probe finishes, avoiding overlapping health requests.
  clearTimeout(poll);
  if (active)
    poll = setTimeout(() => {
      void refresh();
    }, 5000);
}
async function refresh() {
  // Keep the last snapshot visible on failure, but mark its service status as unverified.
  if (refreshing.value) return;
  refreshing.value = true;
  try {
    const [result, setupResult] = await Promise.all([getSemanticServices(), getSemanticSetup()]);
    if (!active) return;
    snapshot.value = result;
    setup.value = setupResult;
    error.value = '';
  } catch (caught) {
    if (active)
      error.value =
        caught instanceof Error
          ? caught.message
          : 'Service status could not be checked. Please retry.';
  } finally {
    if (active) {
      loading.value = false;
      refreshing.value = false;
      schedule();
    }
  }
}
function stateLabel(state: string) {
  // Text accompanies the red/green indicator so status never depends on colour alone.
  return (
    (
      {
        running: 'Running',
        configured: 'Configured',
        not_configured: 'Not configured',
        stopped: 'Stopped',
        starting: 'Starting…',
        unavailable: 'Unavailable',
        failed: 'Failed',
      } as Record<string, string>
    )[state] ?? 'Unknown'
  );
}
</script>

<template>
  <section aria-labelledby="semantic-services-title" class="semantic-panel">
    <header class="semantic-heading">
      <span class="semantic-heading-icon"><Activity aria-hidden="true" /></span>
      <div>
        <h3 id="semantic-services-title">Semantic services</h3>
        <p>Monitor semantic indexing, embeddings and the indexed catalogue.</p>
      </div>
      <button
        class="button button-secondary"
        type="button"
        :disabled="!setup"
        @click="setupOpen = true"
      >
        {{ setupLabel }}
      </button>
      <button
        class="button button-secondary semantic-refresh"
        type="button"
        :disabled="refreshing"
        @click="refresh"
      >
        <RefreshCw aria-hidden="true" /> Refresh status
      </button>
    </header>
    <p v-if="loading" role="status">Checking semantic services…</p>
    <div v-if="error" role="alert" class="semantic-error">
      <p>{{ error }}</p>
      <p v-if="snapshot">The last successful snapshot is shown. Service status is unverified.</p>
      <button class="button button-secondary" type="button" :disabled="refreshing" @click="refresh">
        Retry status check
      </button>
    </div>
    <template v-if="snapshot">
      <div class="semantic-service-grid">
        <article
          v-for="card in cards"
          :key="card.key"
          class="card semantic-service"
          :aria-label="card.label"
        >
          <header>
            <span class="semantic-service-icon"
              ><component :is="card.icon" aria-hidden="true"
            /></span>
            <h4>{{ card.label }}</h4>
            <span
              class="semantic-status"
              :class="!error && card.status.live ? 'semantic-status--live' : 'semantic-status--off'"
              ><span aria-hidden="true" class="semantic-dot" />{{
                error ? 'Unverified' : stateLabel(card.status.state)
              }}</span
            >
          </header>
          <p>{{ card.description }}</p>
          <p class="semantic-muted">{{ card.status.detail }}</p>
          <footer>
            <template v-if="card.key === 'indexing'">
              <span v-if="!card.status.live" class="semantic-muted">
                Use the setup action above to prepare and start indexing.
              </span>
              <span v-else class="semantic-muted"
                >{{ snapshot.active_workers }} live worker{{
                  snapshot.active_workers === 1 ? '' : 's'
                }}</span
              >
            </template>
            <span v-else-if="hosted" class="semantic-muted">Hosted by Azure OpenAI</span>
            <span v-else class="semantic-muted">{{
              error
                ? 'API model loading: unverified'
                : snapshot.embedding_loaded_in_api
                  ? 'Loaded in this API process'
                  : 'Not loaded in this API process'
            }}</span>
          </footer>
        </article>
      </div>
      <section class="semantic-statistics" aria-labelledby="indexed-items-title">
        <header class="semantic-statistics-heading">
          <div>
            <h4 id="indexed-items-title">Items in the semantic layer</h4>
            <p class="semantic-muted">
              {{ total.toLocaleString() }} indexed items for the active model
            </p>
          </div>
          <Database aria-hidden="true" />
        </header>
        <div class="semantic-counts">
          <article v-for="item in counts" :key="item.label" class="card card--compact">
            <p>{{ item.label }}</p>
            <strong>{{ item.value.toLocaleString() }}</strong
            ><span class="semantic-muted">Indexed items</span>
          </article>
        </div>
        <p class="semantic-muted">
          Each item is counted once across its core and context representations. Counts reflect
          indexing records for the active model. Data Issues include quality and non-quality issues
          at every lifecycle stage, including Closed. They are protected records used to find
          similar issues; results follow issue visibility permissions.
        </p>
      </section>
      <section class="card card--compact semantic-queue" aria-labelledby="indexing-queue-title">
        <header>
          <Layers aria-hidden="true" />
          <h4 id="indexing-queue-title">Indexing queue</h4>
        </header>
        <dl>
          <div>
            <dt>Pending</dt>
            <dd>{{ snapshot.statistics.pending_jobs.toLocaleString() }}</dd>
          </div>
          <div>
            <dt>Processing</dt>
            <dd>{{ snapshot.statistics.processing_jobs.toLocaleString() }}</dd>
          </div>
          <div>
            <dt>Failed</dt>
            <dd>{{ snapshot.statistics.failed_jobs.toLocaleString() }}</dd>
          </div>
        </dl>
      </section>
      <dl class="semantic-metadata">
        <div>
          <dt>Active indexing model</dt>
          <dd>{{ snapshot.active_model ?? 'Not configured' }}</dd>
        </div>
        <div>
          <dt>Model revision</dt>
          <dd>{{ snapshot.model_revision ?? 'Not configured' }}</dd>
        </div>
        <div>
          <dt>Vector store</dt>
          <dd>
            {{ error ? 'Unverified' : snapshot.vector_store_ready ? 'Ready' : 'Unavailable' }}
          </dd>
        </div>
        <div>
          <dt>Last worker heartbeat</dt>
          <dd>
            {{
              snapshot.last_heartbeat_at
                ? new Date(snapshot.last_heartbeat_at).toLocaleString()
                : 'No live heartbeat'
            }}
          </dd>
        </div>
      </dl>
      <p class="semantic-muted">
        Last checked {{ new Date(snapshot.checked_at).toLocaleTimeString() }}. Updates every 5
        seconds while this section is open.
      </p>
    </template>
    <EnableSemanticIndexingDialog v-if="setupOpen" @close="setupOpen = false" @changed="refresh" />
  </section>
</template>

<style scoped>
/* Extend the established settings shell with the shared Marketplace cards and status tokens. */
.semantic-panel {
  align-content: start;
}
h3,
h4,
p,
dl,
dd {
  margin: 0;
}
h3 {
  font-size: var(--font-size-card-title);
}
h4 {
  font-size: var(--font-size-body);
}
p {
  line-height: var(--line-height-body);
  font-size: var(--font-size-small);
}
.semantic-heading {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
}
.semantic-heading > div {
  flex: 1;
  min-width: 0;
}
.semantic-heading p {
  margin-top: var(--space-1);
  color: var(--fg-secondary);
}
.semantic-heading-icon {
  display: grid;
  place-items: center;
  flex-shrink: 0;
  width: var(--feature-icon-size);
  height: var(--feature-icon-size);
  border-radius: var(--radius-card);
  background: var(--bg-subtle);
  color: var(--link-color);
}
.semantic-refresh,
.semantic-queue header,
.semantic-service header {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.semantic-refresh svg,
.semantic-queue svg,
.semantic-service-icon svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  flex-shrink: 0;
}
.semantic-service-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-4);
}
.semantic-service header {
  flex-wrap: wrap;
}
.semantic-service h4 {
  flex: 1;
}
.semantic-service-icon {
  display: grid;
  place-items: center;
  color: var(--link-color);
}
.semantic-service footer {
  display: flex;
  align-items: center;
  margin-top: auto;
  min-height: var(--form-control-height);
}
.semantic-muted {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
}
.semantic-status {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-pill);
  font-size: var(--font-size-badge);
  font-weight: var(--font-weight-semibold);
}
.semantic-status--live {
  color: var(--status-success);
  background: var(--status-success-bg);
}
.semantic-status--off {
  color: var(--status-danger);
  background: var(--status-danger-bg);
}
.semantic-dot {
  width: var(--space-2);
  height: var(--space-2);
  flex-shrink: 0;
  border-radius: var(--radius-pill);
  background: currentcolor;
}
.semantic-statistics {
  display: grid;
  gap: var(--space-3);
}
.semantic-statistics-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}
.semantic-statistics-heading svg {
  color: var(--fg-secondary);
}
.semantic-counts {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-3);
}
.semantic-counts strong {
  font-size: var(--font-size-page-title);
  line-height: var(--line-height-heading);
  color: var(--fg-heading);
}
.semantic-counts .card {
  gap: var(--space-1);
}
.semantic-queue dl {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-4);
}
.semantic-queue dt,
.semantic-metadata dt {
  font-size: var(--font-size-caption);
  color: var(--fg-secondary);
}
.semantic-queue dd {
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-semibold);
}
.semantic-metadata {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3);
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.semantic-metadata dd {
  overflow-wrap: anywhere;
  font-size: var(--font-size-small);
}
.semantic-error {
  display: grid;
  justify-items: start;
  gap: var(--space-3);
  padding: var(--space-4);
  border: var(--border-width) solid var(--status-danger);
  border-radius: var(--radius-md);
  color: var(--status-danger);
  background: var(--status-danger-bg);
}
@media (width <= 1000px) {
  .semantic-counts {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .semantic-service-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (width <= 450px) {
  .semantic-counts,
  .semantic-metadata {
    grid-template-columns: minmax(0, 1fr);
  }
  .semantic-refresh {
    width: 100%;
    justify-content: center;
  }
}
</style>

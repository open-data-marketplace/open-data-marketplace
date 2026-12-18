<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import MarketplaceLoadingRows from '../shared/MarketplaceLoadingRows.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import {
  enableSemanticIndexing,
  getSemanticSetup,
  prepareSemanticModel,
} from '../../services/semanticServices';
import type { SemanticSetupStatus } from '../../services/generated/semantic_setup_status';

const emit = defineEmits<{ close: []; changed: [] }>();
const setup = ref<SemanticSetupStatus | null>(null);
const selected = ref('');
const confirmedSwitch = ref(false);
const loading = ref(true);
const action = ref<'prepare' | 'start' | null>(null);
const error = ref('');
const modelOptions = ref<HTMLFieldSetElement | null>(null);
const prepared = computed(
  () => !!setup.value && ['PREPARED', 'STARTING', 'READY'].includes(setup.value.state),
);
const busy = computed(() => action.value !== null);
let active = true;
let requestVersion = 0;
let poll: ReturnType<typeof setTimeout> | undefined;

function update(result: SemanticSetupStatus) {
  // Every control derives from server readiness, including after a delayed startup response.
  const previous = setup.value?.state;
  setup.value = result;
  if (!result.available_models.some((model) => model.configuration_id === selected.value))
    selected.value = result.available_models[0]?.configuration_id ?? '';
  if (result.state === 'READY') error.value = '';
  if (previous !== result.state) emit('changed');
}
function schedule() {
  // Poll sequentially while open so a late worker heartbeat can resolve a pending request.
  clearTimeout(poll);
  if (active && !busy.value && setup.value?.state !== 'READY')
    poll = setTimeout(() => {
      void load();
    }, 5000);
}
async function load() {
  const version = ++requestVersion;
  const initial = setup.value === null;
  try {
    const result = await getSemanticSetup();
    if (active && version === requestVersion) {
      update(result);
      loading.value = false;
      if (initial) {
        await nextTick();
        if (active && !prepared.value)
          modelOptions.value?.querySelector<HTMLInputElement>('input:checked')?.focus();
      }
    }
  } catch (caught) {
    if (active && version === requestVersion)
      error.value =
        caught instanceof Error ? caught.message : 'Setup status could not be checked. Retry.';
  } finally {
    if (active && version === requestVersion) {
      loading.value = false;
      schedule();
    }
  }
}
async function mutate(kind: 'prepare' | 'start') {
  // Do not allow duplicate writes, selection changes or dismissal during a mutation.
  if (busy.value || !setup.value || !selected.value) return;
  ++requestVersion;
  clearTimeout(poll);
  action.value = kind;
  error.value = '';
  try {
    const result =
      kind === 'prepare'
        ? await prepareSemanticModel({
            configuration_id: selected.value,
            confirm_model_switch: confirmedSwitch.value,
          })
        : await enableSemanticIndexing();
    if (active) {
      update(result);
      emit('changed');
    }
  } catch (caught) {
    if (active) {
      error.value =
        caught instanceof Error ? caught.message : 'The service could not be enabled. Retry.';
      // A lost response must not erase a preparation that the server already committed.
      await load();
    }
  } finally {
    if (active) {
      action.value = null;
      schedule();
    }
  }
}
onMounted(() => {
  void load();
});
onBeforeUnmount(() => {
  active = false;
  clearTimeout(poll);
});
</script>

<template>
  <Teleport to="body">
    <MarketplaceDialog
      class="semantic-enable-dialog"
      title="Enable semantic indexing"
      description="Select the configured model, prepare the vector store and start the indexing service."
      :busy="busy"
      @close="emit('close')"
    >
      <MarketplaceLoadingRows v-if="loading" label="Loading configured model…" :rows="2" compact />
      <div v-if="error" class="tag-error" role="alert">
        <p>{{ error }}</p>
        <button v-if="!setup" class="tag-button" :disabled="busy" @click="load">
          Retry setup status
        </button>
      </div>
      <template v-if="setup">
        <p v-if="!setup.available_models.length" class="tag-notice" role="status">
          {{ setup.detail }}
        </p>
        <fieldset
          v-else
          ref="modelOptions"
          class="semantic-model-options"
          :disabled="busy || prepared"
        >
          <legend class="sr-only">Configured embedding model</legend>
          <label
            v-for="model in setup.available_models"
            :key="model.configuration_id"
            class="semantic-model-option"
          >
            <input
              v-model="selected"
              type="radio"
              name="semantic-model"
              :value="model.configuration_id"
            />
            <span>
              <strong>{{ model.provider === 'azure_openai' ? 'Azure OpenAI' : 'Qwen' }}</strong>
              <span>Deployment: {{ model.deployment_name }}</span>
              <span>Dimensions: {{ model.embedding_dimensions.toLocaleString() }}</span>
            </span>
            <MarketplaceStatusBadge label="Configured" tone="success" />
          </label>
        </fieldset>
        <div v-if="setup.requires_model_switch" class="tag-notice">
          <p>
            Another model is active: {{ setup.active_model_name }}. Its model and vectors will be
            preserved. Stop existing workers before switching.
          </p>
          <label class="semantic-model-confirm">
            <input v-model="confirmedSwitch" type="checkbox" :disabled="busy" />
            Confirm switching the active model
          </label>
        </div>
        <div class="semantic-enable-progress" aria-live="polite">
          <p>
            <strong>{{ prepared ? 'Model prepared' : 'Prepare model' }}</strong>
            <span>Register the model and validate its vector collection.</span>
          </p>
          <p>
            <strong>{{
              setup.state === 'READY'
                ? 'Indexing service ready'
                : setup.state === 'STARTING' || action === 'start'
                  ? 'Waiting for the worker heartbeat…'
                  : 'Start indexing service'
            }}</strong>
            <span>Enable the existing worker. This does not rebuild the catalogue.</span>
          </p>
        </div>
        <p class="tag-message">
          Credentials remain in the application environment and are not displayed here.
        </p>
      </template>
      <template #footer>
        <button class="tag-button" :disabled="busy" @click="emit('close')">
          {{ setup?.state === 'READY' ? 'Done' : 'Cancel' }}
        </button>
        <button
          v-if="setup?.state !== 'READY'"
          class="tag-button"
          :disabled="
            loading ||
            busy ||
            !selected ||
            prepared ||
            (setup?.requires_model_switch && !confirmedSwitch)
          "
          @click="mutate('prepare')"
        >
          {{ action === 'prepare' ? 'Preparing…' : prepared ? 'Model prepared' : 'Prepare' }}
        </button>
        <button
          v-if="setup?.state !== 'READY'"
          class="tag-button tag-button--primary"
          :disabled="loading || busy || !prepared || setup?.state !== 'PREPARED'"
          @click="mutate('start')"
        >
          {{ action === 'start' || setup?.state === 'STARTING' ? 'Starting…' : 'Start indexing' }}
        </button>
      </template>
    </MarketplaceDialog>
  </Teleport>
</template>

<style scoped>
.semantic-enable-dialog {
  width: calc(var(--tag-dialog-width) + var(--space-6));
  max-width: calc(100vw - var(--space-6));
}
.semantic-model-options {
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
}
.semantic-model-option {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  cursor: pointer;
}
.semantic-model-option:has(input:checked) {
  border-color: var(--link-color);
  background: var(--bg-subtle);
}
.semantic-model-option:focus-within {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.semantic-model-option > span:not(.marketplace-status-badge) {
  display: grid;
  flex: 1;
  min-width: 0;
  gap: var(--space-1);
  overflow-wrap: anywhere;
}
.semantic-model-option span span,
.semantic-enable-progress span {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.semantic-enable-progress,
.semantic-enable-progress p {
  display: grid;
  gap: var(--space-2);
  margin: 0;
}
.semantic-enable-progress {
  gap: var(--space-4);
}
.semantic-model-confirm {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin-top: var(--space-3);
}
@media (width <= 450px) {
  .semantic-model-option {
    flex-wrap: wrap;
  }
}
</style>

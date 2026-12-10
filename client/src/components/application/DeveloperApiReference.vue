<script setup lang="ts">
import { Box, ChevronDown, Copy, Download, Layers3, Search, ShieldCheck } from '@lucide/vue';
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import {
  contractOperation,
  defaultReferenceOperation,
  fetchReferenceContract,
  jsonSchema,
  makeContractRequestExample,
  parameterDescription,
  parameterType,
  applicationReferenceGroups,
  referenceParameters,
  responseExample,
  scopedOpenApi,
  statusLabels,
} from '../../services/developerApiReference';

const props = defineProps<{ operationId?: string }>();
const emit = defineEmits<{ select: [id: string] }>();
const groups = computed(() => applicationReferenceGroups(contract.value));
const icons = {
  products: Layers3,
  quality: ShieldCheck,
  assets: Search,
  scanning: Box,
};
const query = ref('');
const openGroups = ref<string[]>([]);
const heading = ref<HTMLHeadingElement>();
const contract = ref<Awaited<ReturnType<typeof fetchReferenceContract>> | null>(null);
const loading = ref(true);
const error = ref(false);
const clipboard = ref<{ target: 'request' | 'response'; success: boolean }>();
let pending: AbortController | undefined;
let headingFocusRequested = false;

// Published guide links and method/path links resolve only against the deployed backend contract.
const activeGroup = computed(
  () =>
    groups.value.find((group) => group.operations.some(({ id }) => id === selected.value?.id)) ??
    groups.value[0],
);
const selected = computed(() => {
  const operation = props.operationId;
  if (operation?.startsWith('group:'))
    return groups.value.find((group) => group.id === operation.slice(6))?.operations[0];
  const operations = groups.value.flatMap((group) => group.operations);
  return (
    operations.find(
      (entry) =>
        entry.id === (operation ?? defaultReferenceOperation) ||
        `${entry.method}:${entry.path}` === operation,
    ) ?? (operation ? undefined : operations[0])
  );
});
watch(
  activeGroup,
  (group) => {
    if (group && !openGroups.value.includes(group.id))
      openGroups.value = [...openGroups.value, group.id];
  },
  { immediate: true },
);
watch(selected, async () => {
  clipboard.value = undefined;
  // A card can request focus before the backend operation list has arrived.
  if (headingFocusRequested) {
    await nextTick();
    focusHeading();
  }
});

const filteredGroups = computed(() => {
  // Match words across the capability, friendly name, method and path.
  const terms = query.value.trim().toLowerCase().split(/\s+/);
  return groups.value
    .map((group) => ({
      ...group,
      operations: group.operations.filter((entry) => {
        const search = `${group.title} ${entry.title} ${entry.method} ${entry.path}`.toLowerCase();
        return terms.every((term) => search.includes(term));
      }),
    }))
    .filter((group) => group.operations.length);
});
const definition = computed(() =>
  selected.value ? contractOperation(contract.value, selected.value) : undefined,
);
const parameters = computed(() => referenceParameters(definition.value));
const parameterGroups = [
  { id: 'query', title: 'Query parameters' },
  { id: 'path', title: 'Path parameters' },
  { id: 'header', title: 'Request headers' },
] as const;
const visibleParameters = computed(() =>
  parameterGroups
    .map((group) => ({
      ...group,
      items: parameters.value.filter((parameter) => parameter.in === group.id),
    }))
    .filter((group) => group.items.length),
);
const requestSchema = computed(() => jsonSchema(contract.value, definition.value?.requestBody));
const statuses = computed(() => Object.entries(definition.value?.responses ?? {}));
const sampleStatus = computed(
  () => selected.value?.status ?? statuses.value.find(([code]) => code.startsWith('2'))?.[0],
);
const responseSchema = computed(() =>
  sampleStatus.value
    ? jsonSchema(contract.value, definition.value?.responses[sampleStatus.value])
    : undefined,
);
const request = computed(() =>
  selected.value ? makeContractRequestExample(contract.value, selected.value) : '',
);
const response = computed(() => {
  if (!contract.value || !responseSchema.value) return '';
  return JSON.stringify(responseExample(contract.value, responseSchema.value), null, 2);
});
// Highlight placeholders and JSON literals without treating example text as markup.
const requestTokens = computed(() => request.value.split(/(\$[A-Z_]+)/));
const responseTokens = computed(() =>
  response.value.split(/("(?:[^"\\]|\\.)*"|\b\d+(?:\.\d+)?\b)/),
);
// Required grants come from the same server catalogue used by External Apps settings.
const requiredGrants = computed(() => {
  const codes =
    definition.value?.['x-access']?.alternatives.find(
      (access) => access.caller === 'external_application',
    )?.permissions ?? [];
  const permissions =
    contract.value?.['x-application-permission-groups']?.flatMap((group) => group.permissions) ??
    [];
  return codes.map((code) => permissions.find((item) => item.code === code)?.label ?? code);
});
const access = computed(() => definition.value?.['x-access']?.alternatives ?? []);
const callerLabels = {
  anonymous: 'Anonymous',
  human: 'Human browser session',
  external_agent: 'External agent',
  external_application: 'External application',
};
const authStatuses = [
  ['401', 'The application bearer token is missing, invalid or expired.'],
  ['403', 'The application does not have permission for this operation.'],
] as const;

function focusHeading() {
  // Opening the reference from a card moves focus to the selected operation.
  headingFocusRequested = !heading.value;
  heading.value?.focus();
}

function toggleGroup(id: string) {
  // Keep disclosure state when switching between operations.
  openGroups.value = openGroups.value.includes(id)
    ? openGroups.value.filter((group) => group !== id)
    : [...openGroups.value, id];
}

async function selectOperation(id: string, event: MouseEvent) {
  // Preserve ordinary link behaviors such as opening an operation in a new tab.
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  emit('select', id);
  await nextTick();
  focusHeading();
}

async function loadContract() {
  // Retry a failed schema load without resetting the user's current operation or search.
  pending?.abort();
  const controller = new AbortController();
  pending = controller;
  loading.value = true;
  error.value = false;
  try {
    contract.value = await fetchReferenceContract(controller.signal);
  } catch {
    if (!controller.signal.aborted) error.value = true;
  } finally {
    if (!controller.signal.aborted) loading.value = false;
  }
}

async function copy(target: 'request' | 'response', value: string) {
  // I/O may complete after navigation; keep feedback with the operation that initiated it.
  const entry = selected.value;
  const success =
    (await navigator.clipboard?.writeText(value).then(
      () => true,
      () => false,
    )) ?? false;
  if (selected.value === entry) clipboard.value = { target, success };
}

function download() {
  // Save the filtered contract as a standalone document for tooling and offline reading.
  if (!contract.value) return;
  const documentUrl = URL.createObjectURL(
    new Blob([JSON.stringify(scopedOpenApi(contract.value), null, 2)], {
      type: 'application/json',
    }),
  );
  const link = document.createElement('a');
  link.href = documentUrl;
  link.download = 'marketplace-external-application-openapi.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(documentUrl), 0);
}

onMounted(loadContract);
onBeforeUnmount(() => pending?.abort());
defineExpose({ focusHeading });
</script>

<template>
  <div class="developer-reference">
    <nav class="developer-reference__panel developer-reference__index" aria-label="API endpoints">
      <label class="developer-reference__search">
        <Search aria-hidden="true" />
        <span class="sr-only">Search API endpoints</span>
        <input v-model="query" type="search" placeholder="Search API endpoints…" />
      </label>
      <p v-if="!filteredGroups.length" role="status">No matching endpoints.</p>
      <div v-for="group in filteredGroups" :key="group.id" class="developer-reference__group">
        <button
          type="button"
          :aria-expanded="Boolean(query.trim()) || openGroups.includes(group.id)"
          :aria-controls="`reference-group-${group.id}`"
          :disabled="Boolean(query.trim())"
          @click="toggleGroup(group.id)"
        >
          <component :is="icons[group.id as keyof typeof icons] ?? Search" aria-hidden="true" />
          {{ group.title }}
          <ChevronDown aria-hidden="true" class="developer-reference__chevron" />
        </button>
        <ul
          :id="`reference-group-${group.id}`"
          v-show="query.trim() || openGroups.includes(group.id)"
        >
          <li v-for="entry in group.operations" :key="entry.id">
            <a
              :href="`#developer-portal?section=reference&operation=${entry.id}`"
              :aria-current="entry.id === selected?.id ? 'page' : undefined"
              @click="selectOperation(entry.id, $event)"
              >{{ entry.title }}</a
            >
          </li>
        </ul>
      </div>
      <button
        v-if="contract"
        class="button button-secondary developer-reference__download"
        type="button"
        @click="download"
      >
        <Download aria-hidden="true" /> Download OpenAPI
      </button>
    </nav>

    <article
      v-if="selected"
      class="developer-reference__panel"
      aria-labelledby="developer-reference-operation"
    >
      <h2 id="developer-reference-operation" ref="heading" tabindex="-1">{{ selected.title }}</h2>
      <div class="developer-reference__endpoint">
        <span
          class="badge"
          :class="selected.method === 'get' ? 'badge-success' : 'developer-reference__write'"
          >{{ selected.method.toUpperCase() }}</span
        >
        <code>{{ selected.path }}</code>
      </div>
      <p>{{ selected.description }}</p>
      <section class="developer-reference__section">
        <h3>Authentication</h3>
        <p>
          Requires an <strong>External application bearer token</strong
          ><template v-if="requiredGrants.length">
            with the <code>{{ requiredGrants.join(', ') }}</code> grant</template
          >.
        </p>
      </section>
      <section v-for="caller in access" :key="caller.caller" class="developer-reference__section">
        <h3>{{ callerLabels[caller.caller] }}</h3>
        <p>
          <strong>Required permissions:</strong>
          {{
            caller.permissions?.join(', ') ||
            'No fixed capability code; the operation conditions apply.'
          }}
        </p>
        <p><strong>Data Domain:</strong> {{ caller.domain_scope }}</p>
        <p v-for="condition in caller.conditions" :key="condition">{{ condition }}</p>
        <p>
          <strong>Human approval:</strong>
          {{
            caller.human_approval?.join(' ') ||
            'No separate human approval is documented for this operation; resource and workflow conditions still apply.'
          }}
        </p>
      </section>
      <p v-if="loading" role="status">Loading the API contract…</p>
      <div v-else-if="error" class="developer-reference__section">
        <p role="alert">The API contract could not be loaded.</p>
        <button class="button button-secondary" type="button" @click="loadContract">Retry</button>
      </div>
      <p v-else-if="!definition" role="status">This operation is unavailable in this deployment.</p>
      <template v-else>
        <section
          v-for="group in visibleParameters"
          :key="group.id"
          class="developer-reference__section"
        >
          <h3>{{ group.title }}</h3>
          <div
            class="developer-reference__table"
            tabindex="0"
            role="region"
            :aria-label="`${group.title} table`"
          >
            <table :aria-label="group.title">
              <thead>
                <tr>
                  <th scope="col">Parameter</th>
                  <th scope="col">Type</th>
                  <th scope="col">Required</th>
                  <th scope="col">Default</th>
                  <th scope="col">Description</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="parameter in group.items" :key="parameter.name">
                  <th scope="row">{{ parameter.name }}</th>
                  <td>{{ parameterType(parameter.schema) }}</td>
                  <td>{{ parameter.required ? 'Yes' : 'No' }}</td>
                  <td>
                    {{ parameter.schema.default === '' ? '""' : (parameter.schema.default ?? '—') }}
                  </td>
                  <td>{{ parameterDescription(parameter) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
        <details v-if="requestSchema" class="developer-reference__section">
          <summary>Request body schema</summary>
          <pre>{{ JSON.stringify(requestSchema, null, 2) }}</pre>
        </details>
        <section class="developer-reference__section">
          <h3>Response status</h3>
          <ul class="developer-reference__statuses">
            <li
              v-for="[code, status] in statuses.filter(([code]) => code.startsWith('2'))"
              :key="code"
            >
              <span class="badge badge-success">{{ code }} {{ statusLabels[code] }}</span>
              {{
                selected.id === defaultReferenceOperation
                  ? 'The request succeeded and returned a list of Data Products.'
                  : status.description
              }}
            </li>
          </ul>
          <details class="developer-reference__details">
            <summary>Error responses</summary>
            <ul class="developer-reference__statuses">
              <li v-for="[code, description] in authStatuses" :key="code">
                <strong>{{ code }} {{ statusLabels[code] }}</strong> {{ description }}
              </li>
              <li
                v-for="[code, status] in statuses.filter(
                  ([code]) =>
                    !code.startsWith('2') && !authStatuses.some(([authCode]) => authCode === code),
                )"
                :key="code"
              >
                <strong>{{ code }} {{ statusLabels[code] }}</strong> {{ status.description }}
              </li>
            </ul>
          </details>
          <details v-if="responseSchema" class="developer-reference__details">
            <summary>Response schema</summary>
            <pre>{{ JSON.stringify(responseSchema, null, 2) }}</pre>
          </details>
        </section>
      </template>
    </article>
    <section v-else class="developer-reference__panel" aria-live="polite">
      <p v-if="loading" role="status">Loading the API contract…</p>
      <template v-else-if="error">
        <p role="alert">The API contract could not be loaded.</p>
        <button class="button button-secondary" type="button" @click="loadContract">Retry</button>
      </template>
      <p v-else role="status">This operation is unavailable in this deployment.</p>
    </section>

    <section
      class="developer-reference__panel developer-reference__examples"
      aria-labelledby="developer-reference-examples"
    >
      <h3 id="developer-reference-examples">Example</h3>
      <p>Replace sample IDs, source codes and body values before using a request.</p>
      <template v-if="definition">
        <div class="developer-reference__code-heading">
          <h4>cURL</h4>
          <button
            type="button"
            class="button button-secondary"
            aria-label="Copy cURL request"
            @click="copy('request', request)"
          >
            <Copy aria-hidden="true" />
            {{ clipboard?.target === 'request' && clipboard.success ? 'Copied' : 'Copy' }}
          </button>
        </div>
        <pre
          data-reference-request
          tabindex="0"
          aria-label="cURL request"
        ><code><span v-for="(token, index) in requestTokens" :key="index" :class="{ 'developer-reference__variable': index % 2 }">{{ token }}</span></code></pre>
        <template v-if="response">
          <div class="developer-reference__code-heading developer-reference__response-heading">
            <h4>Sample response ({{ sampleStatus }} {{ statusLabels[sampleStatus ?? ''] }})</h4>
            <button
              type="button"
              class="button button-secondary"
              aria-label="Copy sample response"
              @click="copy('response', response)"
            >
              <Copy aria-hidden="true" />
              {{ clipboard?.target === 'response' && clipboard.success ? 'Copied' : 'Copy' }}
            </button>
          </div>
          <pre
            data-reference-response
            tabindex="0"
            aria-label="Sample response"
          ><code><span v-for="(token, index) in responseTokens" :key="index" :class="index % 2 ? (token.startsWith('&quot;') ? 'developer-reference__variable' : 'developer-reference__number') : undefined">{{ token }}</span></code></pre>
        </template>
        <p v-if="clipboard && !clipboard.success" role="alert">
          Could not copy. Select and copy the example text.
        </p>
        <p v-else-if="clipboard" role="status" class="sr-only">Example copied.</p>
      </template>
      <p v-else-if="loading">Examples will appear when the API contract loads.</p>
      <p v-else>Examples are unavailable.</p>
    </section>
  </div>
</template>

<style scoped>
.developer-reference {
  display: grid;
  grid-template-columns: minmax(0, 22fr) minmax(0, 43fr) minmax(0, 35fr);
  gap: var(--space-3);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.developer-reference__panel {
  min-width: 0;
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.developer-reference__panel h2,
.developer-reference__panel h3,
.developer-reference__panel h4 {
  margin: 0;
  color: var(--fg-heading);
  font-weight: var(--font-weight-semibold);
  line-height: var(--line-height-heading);
}
.developer-reference__panel h2,
.developer-reference__examples > h3 {
  font-size: var(--font-size-card-title);
}
.developer-reference__section h3 {
  font-size: var(--font-size-body);
}
.developer-reference__panel strong {
  font-weight: var(--font-weight-semibold);
}
.developer-reference__panel p {
  margin: var(--space-2) 0 0;
  color: var(--fg-secondary);
}
.developer-reference__index {
  padding: var(--space-4);
}
.developer-reference__search {
  position: relative;
  display: block;
  margin-bottom: var(--space-5);
}
.developer-reference__search svg {
  position: absolute;
  top: 50%;
  left: var(--space-3);
  width: var(--space-4);
  height: var(--space-4);
  color: var(--fg-secondary);
  transform: translateY(-50%);
  pointer-events: none;
}
.developer-reference__search input {
  width: 100%;
  min-height: var(--space-7);
  padding: var(--space-2) var(--space-3) var(--space-2) var(--space-7);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-small);
}
.developer-reference__group + .developer-reference__group {
  padding-top: var(--space-2);
  border-top: var(--border-width) solid var(--border-default);
  margin-top: var(--space-2);
}
.developer-reference__group button {
  display: flex;
  width: 100%;
  min-height: var(--space-8);
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-heading);
  font: inherit;
  font-weight: var(--font-weight-semibold);
  text-align: start;
  cursor: pointer;
}
.developer-reference__group button[aria-expanded='true'] {
  background: var(--bg-canvas);
}
.developer-reference__group button:disabled {
  cursor: default;
}
.developer-reference__group svg {
  width: var(--space-5);
  height: var(--space-5);
  flex: none;
}
.developer-reference__group .developer-reference__chevron {
  width: var(--space-4);
  height: var(--space-4);
  margin-inline-start: auto;
}
.developer-reference__group button[aria-expanded='true'] .developer-reference__chevron {
  transform: rotate(180deg);
}
.developer-reference__group ul,
.developer-reference__statuses {
  padding: 0;
  margin: var(--space-2) 0 0;
  list-style: none;
}
.developer-reference__group a {
  display: block;
  padding: var(--space-2) var(--space-3) var(--space-2) var(--space-6);
  border-inline-start: var(--space-1) solid transparent;
  border-radius: var(--radius-sm);
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  text-decoration: none;
}
.developer-reference__group a[aria-current='page'] {
  border-inline-start-color: var(--navigation-active-indicator);
  background: var(--entity-data-product-background);
  color: var(--fg-heading);
  font-weight: var(--font-weight-semibold);
}
.developer-reference__group a:hover,
.developer-reference__group button:hover:not(:disabled) {
  background: var(--bg-hover);
}
.developer-reference__download {
  margin-top: var(--space-5);
}
.developer-reference__endpoint {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
  margin: var(--space-4) 0;
}
.developer-reference__endpoint .badge,
.developer-reference__statuses .badge {
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.developer-reference__write {
  background: var(--status-info-bg);
  color: var(--status-info);
}
.developer-reference__endpoint code {
  min-width: 0;
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  background: var(--bg-canvas);
  color: var(--fg-heading);
  overflow-wrap: anywhere;
}
.developer-reference__section {
  padding-top: var(--space-4);
  border-top: var(--border-width) solid var(--border-default);
  margin-top: var(--space-5);
}
.developer-reference__table {
  overflow-x: auto;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  margin-top: var(--space-3);
}
.developer-reference__table table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--font-size-small);
  text-align: start;
}
.developer-reference__table :is(th, td) {
  padding: var(--space-2) var(--space-3);
  vertical-align: top;
  text-align: start;
}
.developer-reference__table thead {
  background: var(--bg-canvas);
}
.developer-reference__table tbody tr {
  border-top: var(--border-width) solid var(--border-default);
}
.developer-reference__statuses {
  display: grid;
  gap: var(--space-2);
  font-size: var(--font-size-small);
}
.developer-reference__statuses strong,
.developer-reference__statuses .badge {
  margin-inline-end: var(--space-2);
}
.developer-reference__details {
  margin-top: var(--space-3);
  font-size: var(--font-size-small);
}
.developer-reference__panel summary {
  font-weight: var(--font-weight-semibold);
  cursor: pointer;
}
.developer-reference__code-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  margin: var(--space-3) 0 var(--space-2);
}
.developer-reference__response-heading {
  margin-top: var(--space-6);
}
.developer-reference__code-heading .button {
  min-height: var(--space-6);
  padding: var(--space-1) var(--space-2);
  font-size: var(--font-size-small);
}
.developer-reference__panel .button svg {
  width: var(--space-4);
  height: var(--space-4);
}
.developer-reference__panel pre {
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  margin: 0;
  background: var(--bg-canvas);
  color: var(--fg-heading);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
  overflow-x: auto;
  white-space: pre;
}
.developer-reference__variable {
  color: var(--status-info);
}
.developer-reference__number {
  color: var(--status-success);
}
.developer-reference__panel details pre {
  margin-top: var(--space-2);
}
@media (width <= 1120px) {
  .developer-reference {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .developer-reference__index {
    grid-column: 1 / -1;
  }
  .developer-reference__panel pre {
    overflow-wrap: anywhere;
    white-space: pre-wrap;
  }
}
@media (width <= 730px) {
  .developer-reference {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

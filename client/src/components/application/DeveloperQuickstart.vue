<script setup lang="ts">
import { BadgeCheck, Copy } from '@lucide/vue';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import {
  applicationReferenceGroups,
  fetchReferenceContract,
  makeContractRequestExample,
  statusLabels,
} from '../../services/developerApiReference';
import { developerWalkthroughs } from '../../services/developerGuides';
import AppSelect from '../shared/AppSelect.vue';

const props = defineProps<{ requestExample: string; guideId: string }>();
const emit = defineEmits<{ select: [id: string] }>();

// The guide index doubles as the list of supported deep-link destinations.
const guides = [
  { id: 'quickstart', label: 'Quickstart', title: 'Make your first API call' },
  { id: 'publish-product', label: 'Publish a Data Product', title: 'Publish a Data Product' },
  { id: 'publish-quality', label: 'Publish a Quality Result', title: 'Publish a Quality Result' },
  ...developerWalkthroughs,
] as const;
const guide = computed(() => guides.find(({ id }) => id === props.guideId) ?? guides[0]);
const walkthrough = computed(() => developerWalkthroughs.find(({ id }) => id === guide.value.id));
// Request selection belongs to the current walkthrough and never submits a request.
const requestIndex = ref(0);
const requestSteps = computed(
  () => walkthrough.value?.steps.filter((step) => step.operation) ?? [],
);
const requestStep = computed(() => requestSteps.value[requestIndex.value]);
const requestOperation = computed(() =>
  operations.value.find(({ id }) => id === requestStep.value?.operation),
);

// Every workflow uses the deployed reference examples; the first-call guide needs no schema download.
const contract = ref<Awaited<ReturnType<typeof fetchReferenceContract>> | null>(null);
const loading = ref(false);
const contractError = ref(false);
let pending: AbortController | undefined;
const operations = computed(() =>
  applicationReferenceGroups(contract.value).flatMap((group) => group.operations),
);
const stage = computed(() => operations.value.find(({ id }) => id === 'stage-product'));
const publish = computed(() => operations.value.find(({ id }) => id === 'publish-result'));
const productRequest = computed(() =>
  stage.value ? makeContractRequestExample(contract.value, stage.value) : '',
);
const qualityRequest = computed(() =>
  publish.value
    ? makeContractRequestExample(
        contract.value,
        publish.value,
        publish.value.path.replace('{check_id}', '$CHECK_ID'),
      )
    : '',
);

async function loadGuideContract() {
  // A retry never executes an example request or falls back to retired frontend operation definitions.
  pending?.abort();
  const controller = new AbortController();
  pending = controller;
  loading.value = true;
  contractError.value = false;
  try {
    contract.value = await fetchReferenceContract(controller.signal);
  } catch {
    if (!controller.signal.aborted) contractError.value = true;
  } finally {
    if (!controller.signal.aborted) loading.value = false;
  }
}
watch(
  () => guide.value.id,
  (id) => {
    // Workflow guides share one contract download when the reader moves between topics.
    if (id !== 'quickstart' && !contract.value && !loading.value) void loadGuideContract();
  },
  { immediate: true },
);
onBeforeUnmount(() => pending?.abort());
const example = computed(() => {
  if (walkthrough.value) {
    const operation = requestOperation.value;
    const status = operation?.status ?? '200';
    return {
      request: operation
        ? makeContractRequestExample(
            contract.value,
            operation,
            operation.path.replace(/\{([^}]+)\}/g, (_, name: string) => `$${name.toUpperCase()}`),
            requestStep.value?.query,
          )
        : '',
      status: `${status} ${statusLabels[status] ?? ''}`.trim(),
      response: null,
    };
  }
  if (guide.value.id === 'publish-product')
    return {
      request: productRequest.value,
      status: '202 Accepted',
      response: {
        outcome: 'ownership_pending',
        data_product: { id: 123, status: 'build', ownership_acknowledged: false },
      },
    };
  if (guide.value.id === 'publish-quality')
    return {
      request: qualityRequest.value,
      status: '201 Created',
      response: { id: 456, check_id: 123, outcome: 'pass', external_result_id: 'pipeline-run-001' },
    };
  return {
    request: props.requestExample,
    status: '200 OK',
    response: { domain_id: 12, items: [], total: 0, offset: 0, limit: 50 },
  };
});

function selectGuide(id: string, event: MouseEvent) {
  // Let modified clicks open the same guide in another tab.
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  if (guide.value.id !== id) emit('select', id);
}
const heading = ref<HTMLHeadingElement>();
const copyState = ref<'idle' | 'copied' | 'failed'>('idle');
watch(
  () => guide.value.id,
  () => {
    requestIndex.value = 0;
    copyState.value = 'idle';
  },
);
watch(
  () => example.value.request,
  () => {
    copyState.value = 'idle';
  },
);

function focusHeading() {
  // Overview actions replace their own panel, so focus moves to the guide heading.
  heading.value?.focus();
}

async function copyRequest() {
  // Copy the runnable command with environment variable placeholders intact.
  const request = example.value.request;
  const guideId = guide.value.id;
  let success = false;
  try {
    await navigator.clipboard.writeText(request);
    success = true;
  } catch {
    /* The same guide offers manual copying when clipboard access fails. */
  }
  // A slow clipboard result belongs to the guide and request that initiated it.
  if (guide.value.id === guideId && example.value.request === request)
    copyState.value = success ? 'copied' : 'failed';
}

defineExpose({ focusHeading });
</script>

<template>
  <div class="developer-quickstart">
    <!-- Every guide link can be bookmarked or opened directly from the index. -->
    <nav class="developer-quickstart__panel developer-quickstart__index" aria-label="Guides">
      <ul>
        <li v-for="item in guides" :key="item.id">
          <a
            :href="`#developer-portal?section=guides&guide=${item.id}`"
            :aria-current="guide.id === item.id ? 'page' : undefined"
            @click="selectGuide(item.id, $event)"
            >{{ item.label }}</a
          >
        </li>
      </ul>
    </nav>

    <article class="developer-quickstart__panel" aria-labelledby="developer-quickstart-heading">
      <h2 id="developer-quickstart-heading" ref="heading" tabindex="-1">
        {{ guide.title }}
      </h2>
      <template v-if="guide.id === 'quickstart'">
        <p class="developer-quickstart__intro">
          Follow these steps to access the Marketplace APIs and retrieve a list of Data Products. A
          Marketplace <strong>administrator</strong> registers your External application, assigns
          its <strong>Data Domain</strong> and generates its token.
        </p>
        <ol class="developer-quickstart__steps">
          <li>
            <h3>Register an External application</h3>
            <p>
              In <strong>Settings → External apps</strong>, register an External application and
              select the Data Domain it should access. Select <strong>Read Data Products</strong>
              under API permissions. New applications start with no API permissions.
            </p>
          </li>
          <li>
            <h3>Get an application token</h3>
            <p>
              On the saved application, select <strong>Generate token</strong>. Copy the secret when
              it appears and set it as <code>APPLICATION_TOKEN</code> in your shell.
            </p>
          </li>
          <li>
            <h3>List Data Products</h3>
            <p>
              Set <code>BASE_URL</code> to your Marketplace API base URL and run the example request
              to list published Data Products in the assigned Data Domain.
            </p>
          </li>
        </ol>
      </template>
      <template v-else-if="guide.id === 'publish-product'">
        <p class="developer-quickstart__intro">
          Stage a new Data Product with an External application token. The Data Product Owner
          acknowledges ownership in Marketplace. Select <strong>Create Product drafts</strong> in
          External apps to prepare a draft, and add <strong>Publish Product releases</strong> for
          publication after acknowledgement. Required supporting permissions are selected together.
        </p>
        <ol class="developer-quickstart__steps">
          <li>
            <h3>Prepare the declaration</h3>
            <p>
              Use ODPS 1.1.0 and version <code>1.0.0</code>. Replace the placeholders with the exact
              Data Domain, owner username and table Qualified Name. Find that name with
              <a href="#developer-portal?section=reference&amp;operation=list-assets"
                >Asset discovery</a
              >. Omit the ODPS <code>id</code> so Marketplace can assign the family identity.
            </p>
          </li>
          <li>
            <h3>Stage the Data Product</h3>
            <p>
              Set <code>BASE_URL</code>, <code>APPLICATION_TOKEN</code> and a new
              <code>IDEMPOTENCY_KEY</code>, then run the example. Keep the same key and declaration
              for retries. A <code>202 Accepted</code> means ownership acknowledgement is pending.
              Save the numeric <code>data_product.id</code> from the response.
            </p>
          </li>
          <li>
            <h3>Confirm publication</h3>
            <p>
              The Data Product Owner accepts the task under <strong>My tasks</strong>. Marketplace
              publishes automatically only if the application has publication authority for the
              staged proposal. A draft-only integration keeps an acknowledged draft; grant
              publication separately and submit
              <a href="#developer-portal?section=reference&amp;operation=publish-product"
                >Publish a release</a
              >. Adding a grant alone does not publish an already acknowledged draft. Poll
              <a href="#developer-portal?section=reference&amp;operation=get-product"
                >Get a Data Product</a
              >
              with the saved ID until <code>status</code> is <code>published</code> and
              <code>current_published_version</code> is <code>1.0.0</code>.
            </p>
          </li>
          <li>
            <h3>Publish a later release</h3>
            <p>
              <a href="#developer-portal?section=reference&amp;operation=validate-product"
                >Validate the updated declaration</a
              >, then
              <a href="#developer-portal?section=reference&amp;operation=publish-product"
                >publish the release</a
              >
              with the current version as <code>expected_current_version</code>. Each new major
              creates a new Product entry and requires its own ownership acknowledgement.
            </p>
          </li>
        </ol>
      </template>
      <template v-else-if="guide.id === 'publish-quality'">
        <p class="developer-quickstart__intro">
          Publish an immutable Quality Result for an active Check your External application owns.
          The Check's Asset must be active or deprecated and belong to the application's Data
          Domain. Ask an administrator for the <code>data_quality_result_publish</code> grant before
          you start.
        </p>
        <ol class="developer-quickstart__steps">
          <li>
            <h3>Register or find the Check</h3>
            <p>
              Use
              <a href="#developer-portal?section=reference&amp;operation=register-check"
                >Register a Quality Check</a
              >
              with the Marketplace Asset ID, a stable external Check ID and a name. This requires
              <code>data_quality_check_create</code>. If the Check already exists, use
              <a href="#developer-portal?section=reference&amp;operation=list-checks"
                >List Quality Checks</a
              >
              with the <code>data_quality_check_read</code> grant and look for
              <code>can_publish_results: true</code>. Set <code>CHECK_ID</code> to the Check's
              numeric Marketplace ID.
            </p>
          </li>
          <li>
            <h3>Send the observation</h3>
            <p>
              Set <code>BASE_URL</code> and <code>APPLICATION_TOKEN</code>, then replace the
              example's <code>external_result_id</code>, <code>outcome</code> and timezone-aware
              <code>executed_at</code> with the values from your Check run.
            </p>
          </li>
          <li>
            <h3>Handle retries and verify the Result</h3>
            <p>
              A new observation returns <code>201 Created</code>. Retrying identical evidence with
              the same Result ID returns <code>200 OK</code>. Changed evidence under that ID returns
              <code>409 QUALITY_RESULT_CONFLICT</code>. Use a fresh ID for each new observation.
              Verify the Result in
              <a href="#developer-portal?section=reference&amp;operation=list-results"
                >List Quality Results</a
              >
              with the <code>data_quality_result_read</code> grant.
            </p>
          </li>
        </ol>
      </template>
      <template v-else-if="walkthrough">
        <p class="developer-quickstart__intro">{{ walkthrough.intro }}</p>
        <ol class="developer-quickstart__steps">
          <li v-for="step in walkthrough.steps" :key="step.title">
            <h3>{{ step.title }}</h3>
            <p v-for="paragraph in step.paragraphs" :key="paragraph">{{ paragraph }}</p>
            <p v-if="step.operation">
              <a :href="`#developer-portal?section=reference&operation=${step.operation}`"
                >API reference: {{ step.title }}</a
              >
            </p>
          </li>
        </ol>
      </template>
    </article>

    <!-- Show the request and a sample response side by side with the workflow. -->
    <section class="developer-quickstart__panel" aria-labelledby="developer-quickstart-example">
      <h2 id="developer-quickstart-example">Example request</h2>
      <AppSelect
        v-if="walkthrough"
        id="developer-guide-request"
        v-model="requestIndex"
        label="Request step"
        :options="requestSteps.map((step, index) => ({ value: index, label: step.title }))"
        helper-text="Set named shell variables and replace numeric IDs in JSON before running. Examples never execute from this page."
      />
      <p v-if="loading && guide.id !== 'quickstart'" role="status">Loading the API contract…</p>
      <div v-else-if="contractError && guide.id !== 'quickstart'">
        <p role="alert">The API contract could not be loaded.</p>
        <button class="button button-secondary" type="button" @click="loadGuideContract">
          Retry
        </button>
      </div>
      <p v-else-if="!example.request" role="status">
        This guide operation is unavailable in this deployment.
      </p>
      <div class="developer-quickstart__toolbar">
        <span class="developer-quickstart__language">cURL</span>
        <button
          class="button button-secondary developer-quickstart__copy"
          type="button"
          aria-label="Copy cURL request"
          :disabled="!example.request"
          @click="copyRequest"
        >
          <Copy aria-hidden="true" />
          {{ copyState === 'copied' ? 'Copied' : 'Copy' }}
        </button>
      </div>
      <pre
        class="developer-quickstart__code"
        :class="{
          'developer-quickstart__code--scroll': guide.id === 'publish-product',
        }"
        :tabindex="guide.id === 'publish-product' ? 0 : undefined"
        aria-label="cURL request"
      ><code>{{ example.request }}</code></pre>
      <p v-if="copyState === 'failed'" class="developer-quickstart__copy-error" role="alert">
        Could not copy the request. Select and copy the command above.
      </p>
      <p v-if="copyState === 'copied'" class="sr-only" role="status">Request copied.</p>
      <div
        v-if="example.request"
        class="developer-quickstart__response"
        aria-label="Example response"
        role="group"
      >
        <p>
          {{
            walkthrough
              ? 'Expected result; see the API reference for the complete schema.'
              : 'Response excerpt; see the API reference for the complete schema.'
          }}
        </p>
        <span class="badge badge-success developer-quickstart__status">
          <BadgeCheck aria-hidden="true" />
          {{ example.status }}
        </span>
        <p v-if="walkthrough">{{ requestStep?.expected }}</p>
        <p v-else-if="guide.id !== 'quickstart'">Selected response fields</p>
        <pre
          v-if="!walkthrough"
          class="developer-quickstart__code"
        ><code>{{ JSON.stringify(example.response, null, 2) }}</code></pre>
      </div>
    </section>
  </div>
</template>

<style scoped>
.developer-quickstart {
  display: grid;
  grid-template-columns: minmax(0, 19fr) minmax(0, 43fr) minmax(0, 38fr);
  gap: var(--space-3);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.developer-quickstart__panel {
  min-width: 0;
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.developer-quickstart__panel h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-semibold);
  line-height: var(--line-height-heading);
}
.developer-quickstart__panel strong {
  font-weight: var(--font-weight-semibold);
}
.developer-quickstart__index {
  padding-inline: var(--space-3);
}
.developer-quickstart__index ul {
  display: grid;
  gap: var(--space-1);
  padding: 0;
  margin: 0;
  list-style: none;
}
.developer-quickstart__index a {
  display: block;
  width: 100%;
  padding: var(--space-3) var(--space-4);
  border: 0;
  border-inline-start: var(--space-1) solid transparent;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-secondary);
  font: inherit;
  text-align: start;
  text-decoration: none;
}
.developer-quickstart__index a[aria-current='page'] {
  border-inline-start-color: var(--navigation-active-indicator);
  background: var(--entity-data-product-background);
  color: var(--fg-heading);
  font-weight: var(--font-weight-semibold);
}
.developer-quickstart__index a:hover {
  background: var(--bg-hover);
}
.developer-quickstart__intro {
  margin: var(--space-4) 0 var(--space-5);
  font-size: var(--font-size-small);
}
.developer-quickstart__steps {
  padding: 0;
  margin: 0;
  counter-reset: quickstart-step;
  list-style: none;
}
.developer-quickstart__steps li {
  padding: var(--space-5) 0;
  border-top: var(--border-width) solid var(--border-default);
  counter-increment: quickstart-step;
}
.developer-quickstart__steps h3 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-body);
  font-weight: var(--font-weight-semibold);
  line-height: var(--line-height-heading);
}
.developer-quickstart__steps h3::before {
  content: counter(quickstart-step) '. ';
}
.developer-quickstart__steps p {
  margin: var(--space-2) 0 0 var(--space-5);
  overflow-wrap: anywhere;
}
.developer-quickstart__toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  border-bottom: var(--border-width) solid var(--border-default);
  margin-top: var(--space-4);
}
.developer-quickstart__language {
  padding: var(--space-3) var(--space-2);
  border-bottom: var(--space-1) solid var(--navigation-active-indicator);
  color: var(--fg-heading);
  font-weight: var(--font-weight-semibold);
}
.developer-quickstart__copy.button {
  min-height: var(--space-7);
  padding: var(--space-2) var(--space-3);
  border-color: var(--border-default);
  font-weight: 400;
}
.developer-quickstart__copy svg,
.developer-quickstart__status svg {
  width: var(--space-4);
  height: var(--space-4);
}
.developer-quickstart__code {
  padding: var(--space-4);
  border-radius: var(--radius-md);
  margin: var(--space-5) 0 0;
  background: var(--bg-canvas);
  color: var(--fg-heading);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}
.developer-quickstart__steps a {
  color: var(--link-color);
  text-decoration: underline;
}
.developer-quickstart__code--scroll {
  max-block-size: calc(var(--space-10) * 5);
  overflow: auto;
}
.developer-quickstart__response {
  margin-top: var(--space-5);
}
.developer-quickstart__status {
  gap: var(--space-2);
  padding: var(--space-1) var(--space-3);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.developer-quickstart__response .developer-quickstart__code {
  margin-top: var(--space-4);
}
.developer-quickstart__copy-error {
  margin: var(--space-2) 0 0;
  color: var(--status-danger);
  font-size: var(--font-size-small);
}
@media (width <= 1024px) {
  .developer-quickstart {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .developer-quickstart__index {
    grid-column: 1 / -1;
  }
  .developer-quickstart__index ul {
    display: flex;
    flex-wrap: wrap;
  }
}
@media (width <= 700px) {
  .developer-quickstart {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

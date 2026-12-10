<script setup lang="ts">
import { defineAsyncComponent, onBeforeUnmount, ref, watch } from 'vue';
import { getAccessRequest, submitAccessRequest } from '../../services/accessRequests';
import type { AccessRequestResult } from '../../services/generated/access_request_result';
import KnowledgeBundleReview from './KnowledgeBundleReview.vue';
import { ApiError } from '../../services/auth';
import { revisionError } from '../../services/ducRevisions';
import AppBreadcrumb from '../shared/AppBreadcrumb.vue';
import { dataUseContractStatusLabels } from './dataUseContractStatuses';

// Submitted receipts do not need the request-scope guidance.
const DataMinimizationBanner = defineAsyncComponent(() => import('./DataMinimizationBanner.vue'));

const props = defineProps<{ reviewId: number }>();
const review = ref<AccessRequestResult | null>(null);
const loading = ref(false);
const submitting = ref(false);
const error = ref('');
let generation = 0;

async function load() {
  // Refreshing reopens the saved review or its existing contract receipt.
  const current = ++generation;
  loading.value = true;
  error.value = '';
  review.value = null;
  try {
    const response = await getAccessRequest(props.reviewId);
    if (current === generation) review.value = response;
  } catch {
    if (current === generation)
      error.value = 'The access request could not be loaded. Retry or ask for a new review.';
  } finally {
    if (current === generation) loading.value = false;
  }
}

async function submit() {
  // Only this explicit user action starts owner approval; model tool calls cannot submit here.
  if (!review.value || submitting.value || review.value.state === 'submitted') return;
  const current = generation;
  submitting.value = true;
  error.value = '';
  try {
    const response = await submitAccessRequest(review.value);
    if (current === generation) review.value = response;
  } catch (cause) {
    if (current === generation)
      error.value =
        cause instanceof ApiError && cause.status < 500
          ? revisionError(cause, 'Submission could not be confirmed.')
          : 'Submission could not be confirmed. Retry uses the same request. If its scope or owners changed, ask for a new review.';
  } finally {
    submitting.value = false;
  }
}
watch(() => props.reviewId, load, { immediate: true });
onBeforeUnmount(() => {
  // Late responses from a previous page cannot update the next review.
  generation++;
});
</script>

<template>
  <section class="container access-review" aria-labelledby="access-review-title">
    <AppBreadcrumb
      :items="[
        { label: 'Home', href: '#discover' },
        { label: 'Ask the agent', href: '#ask-the-agent' },
        { label: 'Review access request' },
      ]"
    />
    <h1 id="access-review-title" class="page-header__title">Review access request</h1>
    <p>Check the intended use, selected products and approval owners before submitting.</p>
    <p v-if="loading" role="status">Loading access request…</p>
    <div v-if="error" role="alert" class="access-review-notice">
      <p>{{ error }}</p>
      <button v-if="!review" class="button button-secondary" type="button" @click="load">
        Retry
      </button>
    </div>
    <template v-if="review">
      <DataMinimizationBanner
        v-if="review.state === 'review_required'"
        :bundles="!!review.scope_preview?.bundles?.length"
        :structured="
          !review.scope_preview?.bundles?.length || !!review.scope_preview?.bindings.length
        "
      />
      <section
        class="glossary-edit-card access-review-details"
        aria-labelledby="request-information-title"
      >
        <h2 id="request-information-title">Your request</h2>
        <dl>
          <dt>Use Case</dt>
          <dd>
            <a :href="`#use-cases/${review.summary.use_case_id}`">{{
              review.summary.use_case_name
            }}</a>
          </dd>
          <dt>Use Case Activity</dt>
          <dd>{{ review.summary.use_case_activity_name }}</dd>
          <dt>Purpose</dt>
          <dd>{{ review.information.purpose }}</dd>
          <dt>Justification</dt>
          <dd>{{ review.information.justification }}</dd>
          <dt>Start date</dt>
          <dd>{{ review.information.start_date }}</dd>
          <dt>End date</dt>
          <dd>{{ review.information.end_date || 'No end date' }}</dd>
        </dl>
        <h2>Data Products and approval owners</h2>
        <ul>
          <li v-for="product in review.summary.products" :key="product.id">
            <a :href="`#products/${product.id}`">{{ product.name }}</a>
            <span>Approval owner: {{ product.owner_name }}</span>
          </li>
        </ul>
      </section>
      <section
        v-for="product in review.summary.products.filter((row) =>
          review?.scope_preview?.bundles?.some((bundle) => bundle.data_product_id === row.id),
        )"
        :key="product.id"
        class="glossary-edit-card access-review-details"
      >
        <h2>{{ product.name }} · Unstructured</h2>
        <KnowledgeBundleReview
          :bundles="
            review.scope_preview?.bundles?.filter((row) => row.data_product_id === product.id) ?? []
          "
          :decisions="review.information.reviewed_scope?.policies.bundles ?? []"
          :editable="false"
        />
      </section>
      <section
        v-if="review.state === 'submitted'"
        class="glossary-edit-card access-review-details"
        role="status"
      >
        <h2>Request submitted: {{ review.reference }}</h2>
        <p>
          Status: {{ review.status ? dataUseContractStatusLabels[review.status] : 'Unavailable' }}.
          Each Data Product Owner reviews the requested use.
        </p>
        <a class="button" :href="review.contract_url ?? undefined">View Data Use Contract</a>
      </section>
      <div v-else class="access-review-actions" :aria-busy="submitting">
        <a
          v-if="review.scope_preview"
          class="button button-secondary"
          :href="`#data-use-contracts/request?draftId=${review.id}`"
          >Edit saved request</a
        >
        <a v-else class="button button-secondary" href="#ask-the-agent">Back to agent</a>
        <button class="button button-primary" type="button" :disabled="submitting" @click="submit">
          {{ submitting ? 'Submitting…' : 'Submit request' }}
        </button>
      </div>
      <p class="access-review-notice">
        Submission starts governed owner approval. It does not provision source-system access.
      </p>
    </template>
  </section>
</template>

<style scoped>
@import '../shared/editor-form.css';
.access-review {
  display: grid;
  gap: var(--space-4);
  padding-block: var(--space-6);
}
.access-review-details {
  display: grid;
  gap: var(--space-4);
}
.access-review dl {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 3fr);
  gap: var(--space-3) var(--space-4);
  margin: 0;
}
.access-review dt {
  color: var(--fg-secondary);
}
.access-review dd {
  margin: 0;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}
.access-review ul {
  display: grid;
  gap: var(--space-4);
  padding: 0;
  margin: 0;
  list-style: none;
}
.access-review li {
  display: grid;
  gap: var(--space-1);
  overflow-wrap: anywhere;
}
.access-review-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-3);
}
.access-review-notice {
  color: var(--fg-secondary);
}
@media (max-width: 760px) {
  .access-review dl {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-2);
  }
  .access-review dd {
    margin-bottom: var(--space-3);
  }
}
</style>

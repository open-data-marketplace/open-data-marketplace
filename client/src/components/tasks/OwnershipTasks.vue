<script setup lang="ts">
import { useProductReviewProgress } from '../../composables/useProductReviewProgress';
import { getEffectiveCapabilitiesForResources } from '../../services/authorization';
import { useContributionAccess } from '../../composables/useContributionAccess';
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { acknowledgeOwnership, listOwnershipTasks } from '../../services/dataProducts';
import { ApiError } from '../../services/auth';
import type { DataProductOwnershipTask } from '../../services/generated/data_product_ownership_task';
import type { DataProductOwnershipTaskPage } from '../../services/generated/data_product_ownership_task_page';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import { formatDate } from '../use_case/useCasePresentation';
import OwnershipAcknowledgementDialog from './OwnershipAcknowledgementDialog.vue';
import TaskEmptyState from './TaskEmptyState.vue';

const reviewProgress = useProductReviewProgress();
const props = withDefaults(defineProps<{ status?: 'open' | 'completed' }>(), {
  status: 'open',
});

const emit = defineEmits<{
  loadError: [message: string];
  taskCompleted: [];
}>();
const result = ref<DataProductOwnershipTaskPage | null>(null);
const offset = ref(0);
const loading = ref(true);
const saving = ref<number | null>(null);
const error = ref('');
const notice = ref('');
// The ownership request whose motivation dialog is open, if any.
const pending = ref<DataProductOwnershipTask | null>(null);
const dialogError = ref('');
const eligible = ref(new Set<number>());
const heading = ref<HTMLHeadingElement | null>(null);
let requestId = 0;
const message = (caught: unknown) =>
  caught instanceof Error ? caught.message : 'Unable to load ownership requests.';

async function load() {
  // Discard late responses after navigation or a newer queue refresh.
  const current = ++requestId;
  loading.value = true;
  error.value = '';
  emit('loadError', '');
  try {
    const data = await listOwnershipTasks(offset.value, 5, props.status);
    if (current !== requestId) return;
    if (!data.items.length && offset.value > 0) {
      offset.value = Math.max(0, Math.ceil(data.total / 5) - 1) * 5;
      await load();
      return;
    }
    result.value = data;
    // Preserve every task and count; only acknowledgement actions depend on contribution availability.
    eligible.value = new Set();
    const rights = await getEffectiveCapabilitiesForResources(
      'data_product',
      data.items.map((task) => task.id),
    );
    if (current === requestId)
      eligible.value = new Set(
        rights.items
          .filter((item) => !item.capabilities.contribution_restriction)
          .map((item) => item.resource_id),
      );
  } catch (caught) {
    if (current === requestId) {
      error.value = message(caught);
      emit('loadError', error.value);
    }
  } finally {
    if (current === requestId) loading.value = false;
  }
}

async function acknowledge(motivation: string) {
  // Disable duplicate actions and refresh the authoritative owner assignment.
  const task = pending.value;
  if (!task || saving.value !== null) return;
  saving.value = task.id;
  error.value = '';
  dialogError.value = '';
  notice.value = '';
  try {
    if (!(await contributions.check())) {
      dialogError.value = contributions.message.value;
      return;
    }
    const product = await acknowledgeOwnership(task.id, { motivation });
    // Acceptance can publish a staged major in the same transaction.
    if (product?.status === 'published') reviewProgress.trackProduct(product);
    pending.value = null;
    notice.value = 'Ownership acknowledged. You are the confirmed Data Product Owner.';
    await load();
    emit('taskCompleted');
    await nextTick();
    heading.value?.focus();
  } catch (caught) {
    const feedback = message(caught);
    if (
      caught instanceof ApiError &&
      caught.status === 403 &&
      typeof caught.detail === 'object' &&
      caught.detail !== null &&
      'code' in caught.detail &&
      caught.detail.code === 'DOMAIN_CONTRIBUTION_DISABLED'
    ) {
      // Restricting the group does not discard the person's explanation or complete their task.
      dialogError.value = feedback;
      await contributions.check();
    } else if (caught instanceof ApiError && [403, 404, 409].includes(caught.status)) {
      // The assignment changed meanwhile: close the dialog and refresh the stale queue.
      pending.value = null;
      await load();
      error.value = feedback;
    } else {
      // Keep the typed motivation so the owner can retry after a temporary failure.
      dialogError.value = feedback;
    }
  } finally {
    saving.value = null;
  }
}

function openDialog(task: DataProductOwnershipTask) {
  // Ask for the owner's motivation before anything is saved.
  dialogError.value = '';
  notice.value = '';
  pending.value = task;
}

function closeDialog() {
  // Cancelling leaves the ownership request pending in the queue.
  pending.value = null;
  dialogError.value = '';
}

function changePage(page: number) {
  // Ownership pagination stays separate from the contract queue's URL filters.
  offset.value = (page - 1) * 5;
  void load();
}
watch(
  () => props.status,
  () => {
    offset.value = 0;
    result.value = null;
    void load();
  },
);
onMounted(load);
onBeforeUnmount(() => {
  requestId++;
});
defineExpose({ load });
const contributions = useContributionAccess(
  'data_product',
  () => ({ resourceId: pending.value?.id }),
  'contribute',
  () => !!pending.value,
);
</script>

<template>
  <section class="ownership-tasks" aria-labelledby="ownership-heading" :aria-busy="loading">
    <header>
      <h2 id="ownership-heading" ref="heading" tabindex="-1">Ownership acknowledgements</h2>
      <p>
        {{
          props.status === 'open'
            ? 'Acknowledge ownership to confirm your responsibility for assigned Data Products.'
            : 'Previously acknowledged Data Products assigned to you.'
        }}
      </p>
    </header>
    <p v-if="notice" class="ownership-feedback" role="status">{{ notice }}</p>
    <p v-if="error" class="ownership-feedback ownership-feedback--error" role="alert">
      {{ error }}
      <button type="button" class="text-link" :disabled="loading || saving !== null" @click="load">
        Refresh ownership requests
      </button>
    </p>
    <p v-if="loading" class="ownership-feedback" role="status">
      Loading {{ props.status === 'open' ? 'ownership requests' : 'completed acknowledgements' }}...
    </p>
    <template v-else-if="result?.items.length">
      <MarketplaceTableSurface
        :label="
          props.status === 'open'
            ? 'Pending ownership acknowledgements'
            : 'Completed ownership acknowledgements'
        "
        compact
      >
        <thead>
          <tr>
            <th scope="col">Data product</th>
            <th scope="col">Domain</th>
            <template v-if="props.status === 'open'">
              <th scope="col">Action</th>
            </template>
            <template v-else>
              <th scope="col">Assigned on</th>
              <th scope="col">Completed on</th>
              <th scope="col">Status</th>
            </template>
          </tr>
        </thead>
        <tbody>
          <tr v-for="task in result.items" :key="task.task_id">
            <td>
              <span class="ownership-product">
                <EntityIconBadge entity-type="data_product" size="small" />
                <a :href="`#products/${task.id}`">{{ task.name }}</a>
              </span>
            </td>
            <td>{{ task.domain_name }}</td>
            <td v-if="props.status === 'open'">
              <button
                type="button"
                class="button button-primary"
                v-if="eligible.has(task.id)"
                :aria-label="`Acknowledge ownership of ${task.name}`"
                :disabled="saving !== null"
                @click="openDialog(task)"
              >
                Acknowledge
              </button>
              <span v-else>Contributions restricted</span>
            </td>
            <template v-else>
              <td>
                <time v-if="task.assigned_at" :datetime="task.assigned_at">
                  {{ formatDate(task.assigned_at) }}
                </time>
                <span v-else>Not recorded</span>
              </td>
              <td>
                <time v-if="task.completed_at" :datetime="task.completed_at">
                  {{ formatDate(task.completed_at) }}
                </time>
                <span v-else>Not recorded</span>
              </td>
              <td>Acknowledged</td>
            </template>
          </tr>
        </tbody>
      </MarketplaceTableSurface>
      <TechnicalMetadataPagination
        :offset="offset"
        :count="result.items.length"
        :total="result.total"
        :page-size="5"
        singular="ownership request"
        plural="ownership requests"
        :loading="saving !== null"
        @page="changePage"
      />
    </template>
    <div v-else-if="result">
      <TaskEmptyState
        v-if="props.status === 'open'"
        description="There are no ownership acknowledgements waiting for your action."
      />
      <TaskEmptyState
        v-else
        title="No completed actions yet"
        description="You have not completed any ownership acknowledgements yet."
      />
    </div>
    <OwnershipAcknowledgementDialog
      v-if="pending"
      :product-name="pending.name"
      :submitting="saving !== null"
      :error="contributions.message.value || dialogError"
      :restricted="!contributions.allowed.value"
      @cancel="closeDialog"
      @confirm="acknowledge"
    />
  </section>
</template>

<style scoped>
.ownership-tasks {
  min-width: 0;
  overflow: hidden;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.ownership-tasks header {
  padding: var(--space-4) var(--space-4) var(--space-3);
}
.ownership-tasks h2 {
  margin: 0;
  font-size: var(--font-size-card-title);
}
.ownership-tasks header p {
  margin: var(--space-2) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.ownership-tasks :deep(.marketplace-table-scroll) {
  border-inline: 0;
  border-radius: 0;
}
.ownership-tasks :deep(.marketplace-table) {
  min-width: 560px;
}
.ownership-tasks :deep(.marketplace-table th:last-child) {
  width: 20%;
}
.ownership-product {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-2);
}
.ownership-product :deep(.entity-icon-badge) {
  flex: 0 0 auto;
  border-radius: var(--radius-pill);
  background: var(--status-info-bg);
  color: var(--status-info);
}
.ownership-product a {
  min-width: 0;
}
.ownership-tasks :deep(.metadata-pagination),
.ownership-feedback {
  padding: var(--space-3) var(--space-4);
}
.ownership-feedback {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.ownership-feedback--error {
  color: var(--status-danger);
}
</style>

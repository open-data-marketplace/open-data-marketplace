<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import { ApiError } from '../../services/auth';
import { requestUnsavedAction } from '../../composables/useUnsavedChanges';
import UserLink from '../shared/UserLink.vue';
import OwnerScopeReview from '../data_use_contract/OwnerScopeReview.vue';
import type { ApprovalScope } from '../../services/ducRevisions';
import {
  approveDataUseContractProduct,
  rejectDataUseContractProduct,
  type DataUseContractMyPendingReview,
} from '../../services/dataUseContracts';

const props = defineProps<{
  task: DataUseContractMyPendingReview;
  decision: 'approve' | 'reject';
}>();
const emit = defineEmits<{
  close: [];
  completed: [message: string];
  conflict: [message: string];
}>();
const dialog = ref<HTMLDialogElement | null>(null);
const comment = ref('');
const scope = ref<ApprovalScope | null>(null);
const scopeReview = ref<InstanceType<typeof OwnerScopeReview> | null>(null);
// A single dialog retry retains its decision identity; changed intentions get another key.
let decisionKey = crypto.randomUUID();
let lastDecision = '';
const revisionReady = computed(() => !props.task.current_revision_id || scope.value !== null);
const submitting = ref(false);
const error = ref('');
const rejecting = computed(() => props.decision === 'reject');
const title = computed(() => (rejecting.value ? 'Reject data usage?' : 'Approve data usage?'));
let active = true;
onMounted(() => {
  dialog.value?.showModal();
  // Keep the review context visible while the immutable table and column scope loads.
  dialog.value?.querySelector<HTMLHeadingElement>('h2')?.focus({ preventScroll: true });
});
onBeforeUnmount(() => {
  active = false;
  dialog.value?.close();
});

async function submit() {
  if (!revisionReady.value || submitting.value || (rejecting.value && !comment.value.trim()))
    return;
  submitting.value = true;
  error.value = '';
  try {
    const text = comment.value.trim();
    const fields = !rejecting.value && scope.value ? scopeReview.value?.approvalFields() : {};
    const intent = JSON.stringify({ scope: scope.value, text, fields });
    if (lastDecision !== intent) {
      decisionKey = crypto.randomUUID();
      lastDecision = intent;
    }
    const confirmation = scope.value
      ? {
          expected_revision_id: scope.value.revision_id,
          approved_scope_hash: scope.value.scope_hash,
          idempotency_key: decisionKey,
        }
      : {};
    if (rejecting.value)
      await rejectDataUseContractProduct(props.task.contract_id, props.task.data_product.id, {
        ...confirmation,
        approval_comment: text,
      });
    else
      await approveDataUseContractProduct(props.task.contract_id, props.task.data_product.id, {
        ...confirmation,
        ...fields,
        approval_comment: text || null,
      });
    if (!active) return;
    dialog.value?.close();
    emit(
      'completed',
      `${props.task.data_product.name} usage for ${props.task.use_case.name} ${rejecting.value ? 'rejected' : 'approved'}.`,
    );
  } catch (caught) {
    if (!active) return;
    if (caught instanceof ApiError && (caught.status === 409 || caught.status === 404)) {
      dialog.value?.close();
      emit(
        'conflict',
        'This task has changed or is no longer available. Your decision was not saved; the queue has been refreshed.',
      );
    } else {
      error.value =
        caught instanceof Error
          ? caught.message
          : 'Unable to save your decision. Please try again.';
      await nextTick();
      dialog.value?.querySelector<HTMLElement>('[role="alert"]')?.focus();
    }
  } finally {
    if (active) submitting.value = false;
  }
}
function cancel(event?: Event) {
  event?.preventDefault();
  if (submitting.value) return;
  // Closing a task must protect any owner-scope policy edits inside its existing review panel.
  void requestUnsavedAction(() => {
    dialog.value?.close();
    emit('close');
  }, dialog.value ?? undefined);
}
</script>

<template>
  <dialog
    ref="dialog"
    class="task-decision"
    aria-labelledby="task-decision-title"
    aria-describedby="task-decision-description"
    :aria-busy="submitting"
    @cancel="cancel"
  >
    <form @submit.prevent="submit">
      <header>
        <h2 id="task-decision-title" tabindex="-1">
          {{ title }}
        </h2>
        <p id="task-decision-description">
          {{
            rejecting
              ? 'Explain why this Data Product cannot be used for the requested Use Case.'
              : `You are approving the use of ${task.data_product.name} for ${task.use_case.name}.`
          }}
        </p>
      </header>
      <dl>
        <!-- Keep the requester and business rationale visible when an owner makes a decision. -->
        <div>
          <dt>Requested by</dt>
          <dd>
            <UserLink
              :user-id="task.submitted_by.id"
              :display-name="task.submitted_by.display_name"
              :is-agent="task.submitted_by.kind === 'agent'"
              show-avatar
            />
          </dd>
        </div>
        <div>
          <dt>Contract</dt>
          <dd>{{ task.reference }}</dd>
        </div>
        <div>
          <dt>Use case</dt>
          <dd>{{ task.use_case.name }}</dd>
        </div>
        <div v-if="task.use_case_activity_name">
          <dt>Use Case Activity</dt>
          <dd>{{ task.use_case_activity_name }}</dd>
        </div>
        <div>
          <dt>Data product</dt>
          <dd>{{ task.data_product.name }}</dd>
        </div>
        <div>
          <dt>Purpose</dt>
          <dd>{{ task.purpose }}</dd>
        </div>
        <div>
          <dt>Justification</dt>
          <dd>{{ task.justification }}</dd>
        </div>
      </dl>
      <OwnerScopeReview
        v-if="task.current_revision_id"
        ref="scopeReview"
        :contract-id="task.contract_id"
        :product-id="task.data_product.id"
        :show-decisions="false"
        :disabled="submitting"
        :inert="submitting"
        @ready="scope = $event"
      />
      <p v-else>
        This historical contract has no ODCS revision. Column addendums and row filters require a
        submitted ODCS request with captured tables and columns; historical scope is not inferred.
      </p>
      <label for="task-decision-comment">{{
        rejecting ? 'Rejection reason (required)' : 'Comment (optional)'
      }}</label>
      <textarea
        id="task-decision-comment"
        v-model="comment"
        :required="rejecting"
        :disabled="submitting"
        rows="4"
      />
      <p v-if="error" role="alert" tabindex="-1" class="task-decision__error">
        {{ error }}
      </p>
      <footer>
        <button
          class="button button-secondary"
          type="button"
          autofocus
          :disabled="submitting"
          @click="cancel"
        >
          Cancel
        </button>
        <button
          class="button"
          :class="{
            'button-primary': !rejecting,
            'button-danger': rejecting,
            'task-decision__reject': rejecting,
          }"
          type="submit"
          :disabled="!revisionReady || submitting || (rejecting && !comment.trim())"
        >
          {{ submitting ? 'Saving decision...' : rejecting ? 'Reject request' : 'Approve usage' }}
        </button>
      </footer>
    </form>
  </dialog>
</template>

<style scoped>
.task-decision {
  /* Owner decisions need the same readable policy workspace as administrator approvals. */
  width: min(calc(100% - var(--space-6)), var(--usage-review-dialog-width));
  max-width: calc(100vw - var(--space-6));
  max-height: 90dvh;
  padding: 0;
  overflow-y: auto;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--shadow-xs);
}
.task-decision form {
  display: grid;
  gap: var(--space-3);
  padding: var(--space-5);
}
.task-decision h2 {
  margin: 0;
  font-size: var(--font-size-section-title);
}
.task-decision header p {
  margin-block: var(--space-2) 0;
  color: var(--fg-secondary);
}
.task-decision dl {
  display: grid;
  gap: var(--space-3);
  margin: 0;
  padding: var(--space-4);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
}
@media (min-width: 700px) {
  /* Use the wider review surface for context so policy choices appear sooner without extra scrolling. */
  .task-decision dl {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
.task-decision dt {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.task-decision dd {
  margin: 0;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}
.task-decision label {
  font-weight: var(--font-weight-semibold);
  font-size: var(--font-size-small);
}
.task-decision textarea {
  width: 100%;
  min-height: var(--form-textarea-height);
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  resize: vertical;
}
.task-decision textarea:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.task-decision footer {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-2);
}
.task-decision__error {
  margin: 0;
  color: var(--status-danger);
}
.task-decision__reject {
  /* Confirm destructive changes with the dedicated filled-action palette. */
  border-color: var(--action-danger-bg);
  background: var(--action-danger-bg);
  color: var(--action-text);
}
.task-decision button:disabled {
  opacity: var(--disabled-opacity);
  cursor: not-allowed;
}
</style>

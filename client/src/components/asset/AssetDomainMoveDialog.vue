<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue';
import AppSelect from '../shared/AppSelect.vue';
import type { Asset } from '../../services/assets';
import type { Domain } from '../../services/domains';
import type { AssetDomainMovePreview } from '../../services/generated/asset_domain_move_preview';
import { confirmAssetDomainMove, previewAssetDomainMove } from '../../services/assetDomainMove';
import { ApiError } from '../../services/auth';
import { domainFilterOptions } from '../data_domain/domainFilterOptions';

const props = defineProps<{ asset: Asset; branch: Domain; subdomains: Domain[] }>();
const emit = defineEmits<{ close: []; moved: [destination: string] }>();
const dialog = ref<HTMLDialogElement | null>(null);
const trigger = document.activeElement;
const titleId = useId();
const destination = ref('');
const review = ref<AssetDomainMovePreview | null>(null);
const checking = ref(false);
const saving = ref(false);
const error = ref('');
const currentId = computed(
  () => props.asset.data_domain_id ?? props.asset.effective_data_domain_id,
);
let previewRequest: AbortController | undefined;

// Direct subdomains appear at the top of the picker. Their descendants retain their place in the tree.
const branchOptions = computed(() => domainFilterOptions([props.branch, ...props.subdomains]));
const options = computed(() =>
  branchOptions.value
    .filter((option) => Number(option.value) !== props.branch.id)
    .map((option) => ({
      ...option,
      parentValue: Number(option.parentValue) === props.branch.id ? null : option.parentValue,
      disabled: Number(option.value) === currentId.value,
    })),
);
const currentPath = computed(() => {
  const segments: string[] = [];
  let option = branchOptions.value.find((item) => Number(item.value) === currentId.value);
  while (option && segments.length < branchOptions.value.length) {
    segments.unshift(option.label);
    const parent = option.parentValue;
    option = branchOptions.value.find((item) => item.value === parent);
  }
  return segments.join(' / ');
});

// Selecting a different destination immediately invalidates the previous review.
async function checkMove() {
  previewRequest?.abort();
  review.value = null;
  error.value = '';
  checking.value = false;
  if (!destination.value) return;
  const controller = new AbortController();
  previewRequest = controller;
  checking.value = true;
  try {
    const result = await previewAssetDomainMove(
      props.branch.id,
      props.asset.id,
      { destination_id: Number(destination.value) },
      controller.signal,
    );
    if (!controller.signal.aborted) review.value = result;
  } catch (failure) {
    if (!controller.signal.aborted)
      error.value = failure instanceof Error ? failure.message : 'Unable to review this move.';
  } finally {
    if (!controller.signal.aborted) checking.value = false;
  }
}
watch(destination, checkMove);

// Keep the dialog available on a conflict so the user can refresh the review or change destination.
async function confirmMove() {
  const handover = review.value;
  if (!handover?.token || saving.value) return;
  saving.value = true;
  try {
    await confirmAssetDomainMove(props.branch.id, props.asset.id, {
      destination_id: Number(destination.value),
      token: handover.token,
    });
    emit('moved', handover.destination_path);
  } catch (failure) {
    if (failure instanceof ApiError && failure.status === 409) {
      await checkMove();
      error.value ||= failure.message;
    } else {
      error.value = failure instanceof Error ? failure.message : 'Unable to move these assets.';
    }
  } finally {
    saving.value = false;
  }
}

// Native modal focus and Escape keep the handover operable from the row menu by keyboard.
function cancel() {
  if (!saving.value) emit('close');
}
onMounted(() => dialog.value?.showModal());
onBeforeUnmount(() => {
  previewRequest?.abort();
  dialog.value?.close();
  if (trigger instanceof HTMLElement) trigger.focus({ preventScroll: true });
});
</script>

<template>
  <Teleport to="body">
    <dialog ref="dialog" class="domain-move" :aria-labelledby="titleId" @cancel.prevent="cancel">
      <form class="domain-move__form" @submit.prevent="confirmMove">
        <h2 :id="titleId">Move to subdomain</h2>
        <strong>{{ asset.display_name || asset.name }}</strong>
        <p v-if="review?.current_path || currentPath">
          Current Data Domain <strong>{{ review?.current_path ?? currentPath }}</strong>
        </p>
        <AppSelect
          :id="`${titleId}-destination`"
          v-model="destination"
          label="Destination subdomain"
          placeholder="Choose a subdomain"
          :options="options"
          :disabled="saving"
          mode="tree"
          searchable
        />
        <p v-if="checking" role="status">Reviewing governance handover…</p>
        <p v-if="error" role="alert">{{ error }}</p>
        <section v-if="review" class="domain-move__review" aria-label="Governance handover">
          <h3>Governance handover</h3>
          <p>
            1 table and {{ review.column_count }}
            {{ review.column_count === 1 ? 'column' : 'columns' }}
          </p>
          <template v-if="review.blockers.length">
            <p>This move is blocked by the following records.</p>
            <ul>
              <li v-for="blocker in review.blockers" :key="`${blocker.kind}-${blocker.id}`">
                <template v-if="blocker.kind === 'product'">
                  Data Product
                  <a class="text-link" :href="`#products/${blocker.id}`" @click="cancel">{{
                    blocker.name
                  }}</a>
                </template>
                <template v-else-if="blocker.kind === 'term'">
                  Business Term
                  <a class="text-link" :href="`#business-terms/${blocker.id}`" @click="cancel">{{
                    blocker.name
                  }}</a>
                </template>
                <template v-else>
                  Column {{ blocker.name }} has a different governing Data Domain or Source System.
                </template>
              </li>
            </ul>
          </template>
          <p v-else>{{ review.destination_path }} will govern these assets.</p>
        </section>
        <footer class="domain-move__actions">
          <button
            type="button"
            class="button button-secondary"
            :disabled="saving"
            autofocus
            @click="cancel"
          >
            Cancel
          </button>
          <button
            v-if="error && !review"
            type="button"
            class="button button-secondary"
            :disabled="checking || saving"
            @click="checkMove"
          >
            Retry review
          </button>
          <button
            type="submit"
            class="button button-primary"
            :disabled="!review?.token || checking || saving"
          >
            {{ saving ? 'Moving…' : 'Move to subdomain' }}
          </button>
        </footer>
      </form>
    </dialog>
  </Teleport>
</template>

<style scoped>
.domain-move {
  width: min(calc(100vw - var(--space-8)), var(--tag-dialog-width));
  max-height: calc(100dvh - var(--space-8));
  padding: var(--space-6);
  overflow-wrap: anywhere;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--shadow-xs);
}

.domain-move__form,
.domain-move__review {
  display: grid;
  gap: var(--space-3);
}

.domain-move__form :is(h2, h3, p, ul) {
  margin-block: 0;
}

.domain-move__review {
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
}

.domain-move__actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-3);
}
</style>

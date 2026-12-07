<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, watch } from 'vue';
import { unsavedDecision, resolveUnsavedDecision } from '../../composables/useUnsavedChanges';
import { actionDecision, resolveActionDecision } from '../../composables/useActionConfirmation';
import { lazyComponent } from './lazyComponent';
const MarketplaceConfirmationDialog = lazyComponent(
  () => import('./MarketplaceConfirmationDialog.vue'),
);
// Keep the existing application host and draft contract; a single native modal presents either decision.
const draft = computed(() => unsavedDecision.value !== null);
watch(
  unsavedDecision,
  (value) => {
    // Protect work first when browser navigation interrupts an unrelated action confirmation.
    if (value) resolveActionDecision(false);
  },
  { flush: 'sync' },
);
function decide(accepted: boolean) {
  // Closing precedes the owning workflow's continuation through the shared modal's reactive open state.
  if (draft.value) resolveUnsavedDecision(accepted);
  else resolveActionDecision(accepted);
}
function cancelAction() {
  // A departed page must never retain a pending destructive continuation.
  resolveActionDecision(false);
}
onMounted(() => window.addEventListener('hashchange', cancelAction));
onBeforeUnmount(() => {
  window.removeEventListener('hashchange', cancelAction);
  cancelAction();
});
</script>
<template>
  <MarketplaceConfirmationDialog
    v-if="draft || !!actionDecision"
    :open="draft || !!actionDecision"
    :title="draft ? 'Discard unsaved changes?' : `${actionDecision?.label ?? 'Confirm action'}?`"
    :message="
      draft
        ? 'Your changes have not been saved. Continue editing to keep your work, or discard them to leave.'
        : (actionDecision?.message ?? '')
    "
    :confirm-label="draft ? 'Discard changes' : (actionDecision?.label ?? 'Confirm')"
    :cancel-label="draft ? 'Continue editing' : 'Cancel'"
    :danger="!draft && actionDecision?.danger !== false"
    :dialog-class="draft ? 'unsaved-changes-dialog' : 'action-confirmation-dialog'"
    @decide="decide"
  />
</template>

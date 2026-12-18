<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import { FileText, Plus } from '@lucide/vue';
import { useConfirmedDeletion } from '../../composables/useConfirmedDeletion';
import { getEffectiveCapabilities } from '../../services/authorization';
import {
  deleteUseCaseActivity,
  listUseCaseActivities,
  type UseCaseActivityResponse,
} from '../../services/useCaseActivities';
import type { UseCaseDetailResponse } from '../../services/useCases';
import MarketplaceIconAction from '../shared/MarketplaceIconAction.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import UserLink from '../shared/UserLink.vue';
import UseCaseActivityDialog from './UseCaseActivityDialog.vue';
import { activityTypes } from './activityTypes';
import { userName } from '../../utils/presentation';

const props = defineProps<{ useCase: UseCaseDetailResponse }>();
const items = ref<UseCaseActivityResponse[]>([]);
const loading = ref(true);
const error = ref('');
const canManage = ref(false);
const open = ref(false);
const addButton = ref<HTMLButtonElement>();
const controller = new AbortController();
const editing = ref<UseCaseActivityResponse>();
let editorTrigger: HTMLElement | undefined;
const { deletingId, deleteError, deleteSuccess, remove } = useConfirmedDeletion(
  items,
  (activityId) => deleteUseCaseActivity(props.useCase.id, activityId),
  (activity) => activity.name,
);

async function load() {
  // Load Activities only when the tab is open and retain the retry action on failure.
  loading.value = true;
  error.value = '';
  try {
    items.value = await listUseCaseActivities(props.useCase.id, controller.signal);
  } catch (caught) {
    if (!controller.signal.aborted)
      error.value = caught instanceof Error ? caught.message : 'Unable to load Activities.';
  } finally {
    loading.value = false;
  }
}

onMounted(async () => {
  // A permission lookup failure still allows the read-only list to be used.
  void load();
  try {
    const capability = await getEffectiveCapabilities('use_case', { resourceId: props.useCase.id });
    canManage.value = capability.edit === true;
  } catch {
    canManage.value = false;
  }
});
onBeforeUnmount(() => {
  // Cancel reads when leaving this Use Case or switching tabs.
  controller.abort();
});

function openEditor(activity?: UseCaseActivityResponse) {
  // Both row edits and new Activities use the same modal and restore their initiating control.
  editorTrigger =
    document.activeElement instanceof HTMLButtonElement ? document.activeElement : addButton.value;
  editing.value = activity;
  open.value = true;
}

async function close() {
  // Restore focus after the native dialog has been removed from the page.
  open.value = false;
  await nextTick();
  editorTrigger?.focus();
}

function activitySaved(activity: UseCaseActivityResponse) {
  // Replace the edited row in place and append only newly created Activities.
  const index = items.value.findIndex((item) => item.id === activity.id);
  if (index === -1) items.value.push(activity);
  else items.value[index] = activity;
  void close();
}

async function deleteActivity(activity: UseCaseActivityResponse) {
  // The shared confirmation handles cancellation. After removal, focus returns to a surviving action.
  await remove(activity);
  if (deleteSuccess.value) {
    await nextTick();
    addButton.value?.focus();
  }
}
</script>

<template>
  <section class="uc-card" aria-labelledby="uc-activities-heading" :aria-busy="loading">
    <header class="uc-section-header activities-header">
      <FileText aria-hidden="true" />
      <h2 id="uc-activities-heading">Activities</h2>
      <button
        v-if="canManage"
        ref="addButton"
        type="button"
        class="button button-secondary"
        :disabled="loading || !!error || deletingId !== null"
        @click="openEditor()"
      >
        <Plus aria-hidden="true" /> Add activity
      </button>
    </header>
    <p v-if="loading" class="uc-inline-state" role="status">Loading activities…</p>
    <div v-else-if="error" class="uc-inline-state">
      <p role="alert">{{ error }}</p>
      <button type="button" class="text-link" @click="load">Retry activities</button>
    </div>
    <p v-else-if="!items.length" class="uc-inline-state">No activities yet.</p>
    <MarketplaceTableSurface v-else label="Use Case activities" class="activities-table" compact>
      <colgroup>
        <col class="activities-name" />
        <col />
        <col class="activities-type" />
        <col class="activities-owner" />
        <col v-if="canManage" class="activities-actions-column" />
      </colgroup>
      <thead>
        <tr>
          <th scope="col">Name</th>
          <th scope="col">Description</th>
          <th scope="col">Activity Type</th>
          <th scope="col">Owner</th>
          <th v-if="canManage" class="activities-actions-heading" scope="col">Actions</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="activity in items" :key="activity.id">
          <td>
            <strong>{{ activity.name }}</strong>
          </td>
          <td class="activities-description-cell">{{ activity.description }}</td>
          <td>
            <MarketplaceStatusBadge
              v-if="activity.activity_type"
              :label="activityTypes[activity.activity_type].label"
            />
            <span v-else>Not specified</span>
          </td>
          <td>
            <UserLink
              :user-id="activity.owner.id"
              :display-name="userName(activity.owner)"
              show-avatar
            />
            <small v-if="activity.inherits_owner">Inherited from Use Case</small>
          </td>
          <td v-if="canManage">
            <div class="activities-actions">
              <MarketplaceIconAction
                name="pencil"
                :label="`Edit ${activity.name}`"
                :disabled="deletingId !== null"
                @click="openEditor(activity)"
              />
              <MarketplaceIconAction
                name="trash"
                :label="`Delete ${activity.name}`"
                :disabled="deletingId !== null"
                danger
                @click="deleteActivity(activity)"
              />
            </div>
          </td>
        </tr>
      </tbody>
    </MarketplaceTableSurface>
    <p v-if="deleteError" class="uc-inline-state" role="alert">{{ deleteError }}</p>
    <p v-if="deleteSuccess" class="sr-only" role="status">{{ deleteSuccess }}</p>
    <UseCaseActivityDialog
      v-if="open"
      :use-case="useCase"
      :activities="items"
      @close="close"
      :activity="editing"
      @saved="activitySaved"
    />
  </section>
</template>

<style scoped>
.activities-header {
  align-items: center;
}
.activities-header h2 {
  flex: 1;
}
.activities-table {
  margin-inline: var(--space-4);
}
.activities-table :deep(thead) {
  background: var(--bg-subtle);
}
.activities-name,
.activities-owner {
  width: 22%;
}
.activities-type {
  width: 14%;
}
.activities-actions-column {
  width: var(--table-actions-pair-width);
}
.activities-actions-heading {
  text-align: right;
}
.activities-actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-1);
}
.activities-description-cell {
  white-space: pre-line;
}
.activities-table small {
  display: block;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
</style>

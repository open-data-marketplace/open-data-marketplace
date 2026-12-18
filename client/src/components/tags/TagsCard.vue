<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import { onBeforeUnmount, ref, watch } from 'vue';
import { Plus } from '@lucide/vue';
import {
  getEntityTags,
  getTagPermissions,
  type EntityType,
  type Tag,
  type TagPermissions,
} from '../../services/tags';
import { lazyComponent } from '../shared/lazyComponent';
import TagPill from './TagPill.vue';
import '../shared/dialog-controls.css';
const AssignTagsDialog = lazyComponent(() => import('./AssignTagsDialog.vue'));
const emit = defineEmits<{ saved: [] }>();
const props = defineProps<{ entityType: EntityType; entityId: number; entityName: string }>();
const tags = ref<Tag[]>([]);
const permissions = ref<TagPermissions>({ can_assign: false, contexts: [] });
const loading = ref(true);
const error = ref('');
const permissionError = ref('');
const notice = ref('');
const editing = ref(false);
let controller: AbortController | undefined;
let requestId = 0;
async function load() {
  // Resource changes cancel old requests so labels and permissions never bleed between entities.
  controller?.abort();
  controller = new AbortController();
  const current = ++requestId;
  loading.value = true;
  error.value = '';
  permissionError.value = '';
  notice.value = '';
  editing.value = false;
  tags.value = [];
  permissions.value = { can_assign: false, contexts: [] };
  const [assigned, authority] = await Promise.allSettled([
    getEntityTags(props.entityType, props.entityId, controller.signal),
    getTagPermissions(props.entityType, props.entityId, controller.signal),
  ]);
  if (current !== requestId) return;
  if (assigned.status === 'fulfilled') tags.value = assigned.value;
  else
    error.value =
      assigned.reason instanceof Error ? assigned.reason.message : 'Unable to load tags.';
  if (authority.status === 'fulfilled') permissions.value = authority.value;
  else permissionError.value = 'Editing permissions could not be checked. Tags are read-only.';
  loading.value = false;
}
function saved(updated: Tag[], total?: number) {
  // Large selections use the same paginated reader as the initial view.
  tags.value = updated;
  const current = requestId;
  if (total !== undefined && updated.length < total) {
    void getEntityTags(props.entityType, props.entityId, controller?.signal)
      .then((items) => {
        if (current === requestId) tags.value = items;
      })
      .catch(() => {
        if (current === requestId) error.value = 'Unable to refresh all tags.';
      });
  }
  editing.value = false;
  notice.value = 'Tags updated.';
  // A new Tag selection can change inherited confidentiality on this entity and its descendants.
  emit('saved');
}
watch(
  () => [props.entityType, props.entityId],
  () => void load(),
  { immediate: true },
);
onBeforeUnmount(() => {
  ++requestId;
  controller?.abort();
});
const contributions = useContributionAccess(
  () => props.entityType,
  () => ({ resourceId: props.entityId }),
  'contribute',
  () => permissions.value.can_assign,
);
</script>
<template>
  <section class="tags-card" aria-label="Tags" :aria-busy="loading">
    <h2>Tags</h2>
    <p v-if="loading" class="tag-message" role="status">Loading tags…</p>
    <div v-else-if="error" class="tag-error" role="alert">
      {{ error }} <button type="button" class="tag-button" @click="load()">Retry</button>
    </div>
    <template v-else
      ><div v-if="tags.length" class="tag-pills">
        <template v-for="tag in tags" :key="tag.id">
          <TagPill v-if="tag.manually_assigned !== false" :tag="tag" linked />
          <TagPill
            v-for="assignment in tag.source_assignments"
            :key="assignment.source_system_id"
            :tag="tag"
            :source-assignment="assignment"
            linked
          />
        </template>
      </div>
      <p v-else class="tag-message">No tags assigned yet.</p>
      <button
        v-if="permissions.can_assign && contributions.allowed.value"
        class="tag-button tags-card__manage"
        type="button"
        @click="
          editing = true;
          notice = '';
        "
      >
        <Plus aria-hidden="true" /> Manage tags
      </button>
      <p v-if="permissionError" class="tag-message" role="status">
        {{ permissionError }}
        <button class="tag-button" type="button" @click="load()">Retry permissions</button>
      </p></template
    >
    <p v-if="notice" class="tag-message" role="status">{{ notice }}</p>
    <AssignTagsDialog
      v-if="editing"
      :entity-type="entityType"
      :entity-id="entityId"
      :entity-name="entityName"
      :assigned="tags"
      :permissions="permissions"
      @close="editing = false"
      @saved="saved"
    />
  </section>
</template>
<style scoped>
.tags-card {
  min-width: 0;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.tags-card h2 {
  margin: 0 0 var(--space-3);
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
.tags-card__manage {
  min-height: var(--space-6);
  padding: var(--space-1) var(--space-3);
  margin-top: var(--space-3);
  border-color: var(--link-color);
  border-radius: var(--radius-pill);
}
.tags-card > [role='status']:last-child {
  margin-top: var(--space-2);
}
</style>

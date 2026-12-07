<script setup lang="ts">
import EntityIcon from '../shared/EntityIcon.vue';
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';
import ClassificationBadge from '../classification/ClassificationBadge.vue';
import ManageClassificationDialog from '../classification/ManageClassificationDialog.vue';
import { useClassifications } from '../../composables/useClassifications';
import { Pencil, Trash2 } from '@lucide/vue';
import { deleteTag, listTags, updateTag, type Tag } from '../../services/tags';
import TagDialogShell from './TagDialogShell.vue';
import TagPill from './TagPill.vue';
import EditTagDialog from './EditTagDialog.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import MarketplacePrimaryAction from '../shared/MarketplacePrimaryAction.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import AppSelect from '../shared/AppSelect.vue';
const emit = defineEmits<{ close: [] }>();
const tags = ref<Tag[]>([]);
// Tag overview shows direct confidentiality, separate from ordinary Tag definition editing.
const classificationBatch = useClassifications(() =>
  tags.value.map((tag) => ({ target_type: 'TAG' as const, target_id: tag.id })),
);
const {
  items: classifications,
  loading: classificationsLoading,
  error: classificationsError,
} = classificationBatch;
const classifying = ref<Tag | null>(null);
const total = ref(0);
const search = ref('');
const status = ref('all');
const offset = ref(0);
const loading = ref(true);
const busy = ref(false);
const error = ref('');
const notice = ref('');
const editing = ref<Tag | null>(null);
const formOpen = ref(false);
const deleting = ref<Tag | null>(null);
const pageSize = 8;
let timer: ReturnType<typeof setTimeout> | undefined;
let controller: AbortController | undefined;
let requestId = 0;
const statuses = [
  { value: 'all', label: 'All statuses' },
  { value: 'active', label: 'Active' },
  { value: 'inactive', label: 'Inactive' },
];
async function load() {
  // Both domain administration pages browse the same paginated global catalogue.
  controller?.abort();
  controller = new AbortController();
  const current = ++requestId;
  loading.value = true;
  error.value = '';
  try {
    const page = await listTags(
      {
        search: search.value,
        offset: offset.value,
        limit: pageSize,
        ...(status.value === 'all' ? {} : { isActive: status.value === 'active' }),
      },
      controller.signal,
    );
    if (current === requestId) {
      tags.value = page.items;
      total.value = page.total;
    }
  } catch (caught) {
    if (current === requestId && !controller.signal.aborted)
      error.value = caught instanceof Error ? caught.message : 'Unable to load tags.';
  } finally {
    if (current === requestId) loading.value = false;
  }
}
function edit(tag: Tag | null) {
  // Creating and editing share the same validated definition form.
  editing.value = tag;
  formOpen.value = true;
}
async function saved() {
  // Mutations refresh only the catalogue, keeping the surrounding domain page intact.
  formOpen.value = false;
  notice.value = 'Tag saved.';
  offset.value = 0;
  await load();
}
async function toggle(tag: Tag) {
  // Deactivation changes availability for new assignments, preserving existing links.
  busy.value = true;
  error.value = '';
  try {
    await updateTag(tag.id, { is_active: !tag.is_active });
    notice.value = tag.is_active
      ? 'Tag deactivated. Existing assignments are preserved.'
      : 'Tag activated.';
    await load();
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'Unable to update tag.';
  } finally {
    busy.value = false;
  }
}
async function confirmDelete() {
  // The explicit global confirmation names the definition and explains assignment removal.
  if (!deleting.value) return;
  busy.value = true;
  error.value = '';
  try {
    await deleteTag(deleting.value.id);
    deleting.value = null;
    notice.value = 'Tag deleted.';
    offset.value = Math.max(0, offset.value - (tags.value.length === 1 ? pageSize : 0));
    await load();
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'Unable to delete tag.';
  } finally {
    busy.value = false;
  }
}
watch([search, status], () => {
  clearTimeout(timer);
  controller?.abort();
  ++requestId;
  loading.value = true;
  offset.value = 0;
  timer = setTimeout(() => void load(), 250);
});
onMounted(load);
onBeforeUnmount(() => {
  clearTimeout(timer);
  controller?.abort();
  ++requestId;
});
</script>
<template>
  <TagDialogShell
    entity-type="tag"
    title="Manage tags"
    description="One shared tag catalogue for all of Marketplace."
    wide
    :busy="busy"
    @close="emit('close')"
  >
    <div class="tag-toolbar">
      <MarketplaceSearchField
        id="manage-tag-search"
        class="manage-tags-search"
        v-model="search"
        label="Search global tags"
        placeholder="Search tags…"
        :max-length="255"
        :disabled="busy"
        compact
      /><MarketplacePrimaryAction label="Create tag" :disabled="busy" @click="edit(null)" />
    </div>
    <AppSelect
      id="manage-tag-status"
      v-model="status"
      label="Status"
      :options="statuses"
      size="compact"
      :disabled="busy"
    />
    <p v-if="notice" class="tag-notice" role="status">{{ notice }}</p>
    <p v-if="error && !deleting" class="tag-error" role="alert">
      {{ error }} <button type="button" class="tag-button" @click="load">Retry</button>
    </p>
    <p v-if="loading" class="tag-message" role="status">Loading global tags…</p>
    <p v-else-if="!tags.length && !error" class="tag-message">
      No tags match your search. Create a tag to start the shared catalogue.
    </p>
    <MarketplaceTableSurface v-else-if="tags.length" label="Global tags" class="tag-table" compact>
      <thead>
        <tr>
          <th scope="col">Tag</th>
          <th scope="col">Description</th>
          <th scope="col">Color</th>
          <th scope="col">Direct classification</th>
          <th scope="col">Status</th>
          <th scope="col">Actions</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="tag in tags" :key="tag.id">
          <td><EntityIcon entity-type="tag" size="sm" /><TagPill :tag="tag" /></td>
          <td class="tag-table__description">{{ tag.description || '—' }}</td>
          <td>
            <span
              class="tag-color-swatch"
              :style="{ backgroundColor: tag.color || 'var(--bg-subtle)' }"
              :title="tag.color || 'Default color'"
            ></span
            ><span class="sr-only">{{ tag.color || 'Default color' }}</span>
          </td>
          <td>
            <ClassificationBadge
              direct
              :result="classifications.get(`TAG:${tag.id}`)"
              linked
              v-if="classifications.get(`TAG:${tag.id}`)"
              :code="
                classifications.get(`TAG:${tag.id}`)!.direct_classification?.code ?? 'UNCLASSIFIED'
              "
            /><span v-else>{{ classificationsLoading ? 'Loading…' : 'Unavailable' }}</span>
            <button
              class="classification-link"
              :aria-label="`Manage classification for ${tag.name}`"
              :disabled="busy"
              @click="classifying = tag"
            >
              Manage classification
            </button>
          </td>
          <td>
            <MarketplaceStatusBadge
              :label="tag.is_active ? 'Active' : 'Inactive'"
              :tone="tag.is_active ? 'success' : 'neutral'"
            />
          </td>
          <td>
            <div class="tag-actions">
              <button
                type="button"
                class="tag-icon-button"
                :aria-label="`Edit ${tag.name}`"
                :disabled="busy"
                @click="edit(tag)"
              >
                <Pencil aria-hidden="true" /></button
              ><button
                type="button"
                class="tag-button"
                :aria-label="`${tag.is_active ? 'Deactivate' : 'Activate'} ${tag.name}`"
                :disabled="busy"
                @click="toggle(tag)"
              >
                {{ tag.is_active ? 'Deactivate' : 'Activate' }}</button
              ><button
                type="button"
                class="tag-icon-button"
                :aria-label="`Delete ${tag.name}`"
                :disabled="busy"
                @click="
                  deleting = tag;
                  error = '';
                "
              >
                <Trash2 aria-hidden="true" />
              </button>
            </div>
          </td>
        </tr>
      </tbody>
    </MarketplaceTableSurface>
    <p v-if="classificationsError" class="tag-error" role="alert">
      {{ classificationsError }}
      <button class="classification-link" @click="classificationBatch.reload">
        Retry classifications
      </button>
    </p>
    <ManageClassificationDialog
      v-if="classifying"
      :key="classifying.id"
      :target="{ target_type: 'TAG', target_id: classifying.id }"
      :entity-name="classifying.name"
      entity-label="Tag"
      @close="classifying = null"
      @saved="
        classifying = null;
        classificationBatch.reload();
      "
    />
    <nav v-if="total" class="tag-pagination" aria-label="Global tags pages">
      <span>{{ offset + 1 }}–{{ Math.min(offset + pageSize, total) }} of {{ total }} tags</span>
      <div class="tag-actions">
        <button
          type="button"
          class="tag-button"
          :disabled="offset === 0 || loading || busy"
          @click="
            offset -= pageSize;
            load();
          "
        >
          Previous</button
        ><button
          type="button"
          class="tag-button"
          :disabled="offset + pageSize >= total || loading || busy"
          @click="
            offset += pageSize;
            load();
          "
        >
          Next
        </button>
      </div>
    </nav>
    <p class="tag-notice">
      Tags are global. Defining a tag does not grant permission to edit or tag an entity.
    </p>
    <template #footer
      ><button type="button" class="tag-button" :disabled="busy" @click="emit('close')">
        Close
      </button></template
    >
    <EditTagDialog
      v-if="formOpen"
      :tag="editing ?? undefined"
      @close="formOpen = false"
      @saved="saved"
    />
    <TagDialogShell
      entity-type="tag"
      v-if="deleting"
      title="Delete tag"
      :busy="busy"
      @close="deleting = null"
      ><p>
        Delete <strong>{{ deleting.name }}</strong> from Marketplace? This removes the tag from
        every assigned entity. The entities themselves are kept. This cannot be undone.
      </p>
      <p v-if="error" class="tag-error" role="alert">{{ error }}</p>
      <template #footer
        ><button
          type="button"
          class="tag-button"
          autofocus
          :disabled="busy"
          @click="deleting = null"
        >
          Cancel</button
        ><button
          type="button"
          class="tag-button tag-button--danger"
          :disabled="busy"
          @click="confirmDelete"
        >
          {{ busy ? 'Deleting…' : 'Delete tag' }}
        </button></template
      ></TagDialogShell
    >
  </TagDialogShell>
</template>
<style scoped>
.manage-tags-search:focus-within {
  border-color: var(--focus-ring);
  outline: none;
  box-shadow: none;
}

.tag-table :deep(th),
.tag-table :deep(.tag-button),
.tag-table :deep(.tag-pill) {
  white-space: nowrap;
}
.tag-table :deep(th),
.tag-table :deep(td) {
  /* Fit the existing management controls inside the dialog without a few pixels of sideways scrolling. */
  padding-inline: var(--space-3);
}

.tag-color-swatch {
  display: inline-block;
  width: var(--space-5);
  height: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
}
</style>

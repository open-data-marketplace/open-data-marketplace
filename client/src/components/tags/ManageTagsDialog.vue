<script setup lang="ts">
import { tagDisplayName } from './tagPresentation';
import { onBeforeUnmount, onMounted, ref, useId, watch } from 'vue';
import ClassificationBadge from '../classification/ClassificationBadge.vue';
import ManageClassificationDialog from '../classification/ManageClassificationDialog.vue';
import { useClassifications } from '../../composables/useClassifications';
import { Info, Pencil, Power, Trash2 } from '@lucide/vue';
import { deleteTag, listTags, updateTag, type Tag } from '../../services/tags';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import './tags.css';
import TagPill from './TagPill.vue';
import EditTagDialog from './EditTagDialog.vue';
import MarketplaceActionsMenu from '../shared/MarketplaceActionsMenu.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import MarketplacePrimaryAction from '../shared/MarketplacePrimaryAction.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import AppSelect from '../shared/AppSelect.vue';
const emit = defineEmits<{ close: [] }>();
const tags = ref<Tag[]>([]);
const classificationLabelId = useId();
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
  <MarketplaceDialog
    entity-type="tag"
    title="Manage tags"
    description="One shared tag catalogue for all of Marketplace."
    class="manage-tags-dialog"
    wide
    :busy="busy"
    @close="emit('close')"
  >
    <!-- Keep catalogue lookup, filtering, and creation together. -->
    <div class="manage-tags-toolbar">
      <MarketplaceSearchField
        id="manage-tag-search"
        class="manage-tags-search"
        v-model="search"
        label="Search global tags"
        placeholder="Search tags…"
        :max-length="255"
        :disabled="busy"
        compact
      />
      <AppSelect
        id="manage-tag-status"
        v-model="status"
        label="Status"
        label-hidden
        :options="statuses"
        :disabled="busy"
      />
      <MarketplacePrimaryAction
        label="Create tag"
        variant="primary"
        :disabled="busy"
        @click="edit(null)"
      />
    </div>
    <p v-if="notice" class="tag-notice" role="status">{{ notice }}</p>
    <p v-if="error && !deleting" class="tag-error" role="alert">
      {{ error }} <button type="button" class="tag-button" @click="load">Retry</button>
    </p>
    <p v-if="loading" class="tag-message" role="status">Loading global tags…</p>
    <p v-else-if="!tags.length && !error" class="tag-message">
      No tags match your search. Create a tag to start the shared catalogue.
    </p>
    <MarketplaceTableSurface v-else-if="tags.length" label="Global tags" class="tag-table" compact>
      <thead role="rowgroup">
        <tr role="row">
          <th scope="col" role="columnheader">Tag</th>
          <th scope="col" role="columnheader">Description</th>
          <th scope="col" role="columnheader">Direct classification</th>
          <th scope="col" role="columnheader">Status</th>
          <th scope="col" role="columnheader">Actions</th>
        </tr>
      </thead>
      <tbody role="rowgroup">
        <tr v-for="tag in tags" :key="tag.id" role="row">
          <td role="cell"><TagPill :tag="tag" show-color-swatch /></td>
          <td role="cell" class="tag-table__description">
            <span v-if="tag.description">{{ tag.description }}</span>
            <span v-else class="tag-table__no-description">—</span>
          </td>
          <td role="cell">
            <!-- The displayed direct classification opens the existing editor. -->
            <button
              type="button"
              class="manage-classification"
              :aria-label="`Manage classification for ${tagDisplayName(tag.name)}`"
              :aria-describedby="`${classificationLabelId}-${tag.id}`"
              :disabled="busy"
              @click="classifying = tag"
            >
              <span :id="`${classificationLabelId}-${tag.id}`">
                <ClassificationBadge
                  v-if="classifications.get(`TAG:${tag.id}`)"
                  direct
                  :code="
                    classifications.get(`TAG:${tag.id}`)!.direct_classification?.code ??
                    'UNCLASSIFIED'
                  "
                />
                <span v-else>{{ classificationsLoading ? 'Loading…' : 'Unavailable' }}</span>
              </span>
            </button>
          </td>
          <td role="cell">
            <MarketplaceStatusBadge
              :label="tag.is_active ? 'Active' : 'Inactive'"
              :tone="tag.is_active ? 'success' : 'neutral'"
            />
          </td>
          <td role="cell" class="tag-table__actions">
            <!-- Keep Edit visible and group the availability and deletion actions. -->
            <div class="tag-actions">
              <button
                type="button"
                class="tag-icon-button"
                :aria-label="`Edit ${tagDisplayName(tag.name)}`"
                :disabled="busy"
                @click="edit(tag)"
              >
                <Pencil aria-hidden="true" />
              </button>
              <MarketplaceActionsMenu
                compact
                :label="`More actions for ${tagDisplayName(tag.name)}`"
                :disabled="busy"
              >
                <button
                  type="button"
                  role="menuitem"
                  class="action-item"
                  :aria-label="`${tag.is_active ? 'Deactivate' : 'Activate'} ${tagDisplayName(tag.name)}`"
                  @click="toggle(tag)"
                >
                  <Power aria-hidden="true" />{{ tag.is_active ? 'Deactivate' : 'Activate' }}
                </button>
                <button
                  type="button"
                  role="menuitem"
                  class="action-item tag-delete-action"
                  :aria-label="`Delete ${tagDisplayName(tag.name)}`"
                  @click="
                    deleting = tag;
                    error = '';
                  "
                >
                  <Trash2 aria-hidden="true" />Delete tag
                </button>
              </MarketplaceActionsMenu>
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
      :entity-name="tagDisplayName(classifying.name)"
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
    <template #footer>
      <div class="tag-notice manage-tags-footer">
        <Info aria-hidden="true" />
        <p>Tags are global. Defining a tag does not grant permission to edit or tag an entity.</p>
        <button type="button" class="tag-button" :disabled="busy" @click="emit('close')">
          Close
        </button>
      </div>
    </template>
    <EditTagDialog
      v-if="formOpen"
      :tag="editing ?? undefined"
      @close="formOpen = false"
      @saved="saved"
    />
    <MarketplaceDialog
      entity-type="tag"
      v-if="deleting"
      title="Delete tag"
      :busy="busy"
      @close="deleting = null"
      ><p>
        Delete <strong>{{ tagDisplayName(deleting.name) }}</strong> from Marketplace? This removes
        the tag from every assigned entity. The entities themselves are kept. This cannot be undone.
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
      ></MarketplaceDialog
    >
  </MarketplaceDialog>
</template>
<style scoped>
.manage-tags-search:focus-within {
  border-color: var(--focus-ring);
  outline: none;
  box-shadow: none;
}

/* The catalogue uses a neutral header and a single compact toolbar. */
.manage-tags-dialog {
  max-width: var(--usage-review-dialog-width);
}

.manage-tags-dialog > :deep(.tag-dialog__body) {
  display: block;
}

.manage-tags-dialog > :deep(.tag-dialog__body > * + *) {
  margin-block-start: var(--space-4);
}

.manage-tags-dialog > :deep(.tag-dialog__heading) {
  background-image: none;
}

.manage-tags-dialog > :deep(.tag-dialog__heading h2) {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.manage-tags-dialog > :deep(.tag-dialog__heading p) {
  color: var(--fg-secondary);
}

.manage-tags-search,
.manage-tags-toolbar :deep(.app-select__trigger) {
  min-height: var(--form-control-height);
}

.manage-tags-toolbar {
  display: grid;
  grid-template-columns: minmax(0, 3fr) minmax(0, 2fr) auto;
  align-items: center;
  gap: var(--space-3);
}

/* Consolidated columns give long names and descriptions room to wrap. */
.tag-table :deep(table) {
  min-width: 0;
  table-layout: auto;
}

.tag-table :deep(th) {
  background: var(--bg-subtle);
}

.tag-table :deep(td) {
  padding-block: 0;
}

.tag-table__actions,
.tag-table th:last-child {
  text-align: right;
}

.tag-table__actions .tag-actions {
  flex-wrap: nowrap;
  justify-content: flex-end;
}

.tag-table :deep(.actions-dropdown--compact) {
  min-width: var(--table-actions-pair-width);
}

.tag-table :deep(.tag-delete-action) {
  color: var(--status-danger);
}

.manage-classification {
  display: inline-flex;
  align-items: center;
  min-height: var(--form-control-height);
  padding: 0;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-secondary);
  font: inherit;
}

.manage-classification :deep(.classification-badge) {
  border: var(--border-width) solid var(--border-default);
}

/* Neutral badges need their own surface when the row uses the same subtle background. */
.tag-table tbody tr:hover :deep(.tag-pill),
.tag-table tbody tr:hover :deep(.classification-badge--neutral) {
  background: color-mix(in srgb, var(--bg-subtle) 86%, var(--fg-secondary));
}

.manage-classification:hover:not(:disabled) {
  text-decoration: underline;
}

/* Place the scope reminder next to the explicit close action. */
.manage-tags-dialog > :deep(.tag-dialog__footer) {
  padding-top: var(--space-2);
  border-top: 0;
}

.manage-tags-footer {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  width: 100%;
}

.manage-tags-footer svg {
  flex: none;
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}

.manage-tags-footer p {
  flex: 1;
  margin: 0;
}

@media (max-width: 640px) {
  /* Stack table rows so actions stay in view without horizontal scrolling. */
  .manage-tags-toolbar {
    grid-template-columns: minmax(0, 1fr) auto;
  }

  .manage-tags-search {
    grid-column: 1 / -1;
  }

  .tag-table thead {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }

  .tag-table tbody {
    display: block;
  }

  .tag-table tbody tr {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    align-items: center;
    column-gap: var(--space-2);
    padding: var(--space-2) var(--space-3);
    border-bottom: var(--border-width) solid var(--border-subtle);
  }

  .tag-table tbody tr:last-child {
    border-bottom: 0;
  }

  .tag-table :deep(td) {
    padding: 0;
    border-bottom: 0;
  }

  .tag-table__actions {
    grid-area: 1 / 2;
  }

  .tag-table__description {
    grid-column: 1 / -1;
    color: var(--fg-secondary);
  }

  /* Empty descriptions take no extra line, while the column stays available to assistive technology. */
  .tag-table__no-description {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }

  .manage-tags-footer .tag-button {
    flex: none;
  }
}
</style>

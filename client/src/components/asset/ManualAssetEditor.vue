<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, useId, watch } from 'vue';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import { loadManualAssetEditor, saveManualAssetEditor } from '../../services/manualAssetEditor';
import type { ManualAssetEditorRow } from '../../services/generated/manual_asset_editor_row';
import type { ManualAssetUpdate } from '../../services/generated/manual_asset_update';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import AssetTypeIcon from './AssetTypeIcon.vue';

const props = defineProps<{ sourceCode: string; parentId?: number }>();
const emit = defineEmits<{ cancel: []; saved: [count: number] }>();
const id = useId();
const heading = ref<HTMLElement>();
const title = computed(() => (props.parentId ? 'Edit columns' : 'Edit tables and views'));
const pageSize = 25;
const page = ref(0);
const pending = ref(false);
const loading = ref(true);
const error = ref('');
const rows = ref<EditorRow[]>([]);
const request = shallowRef<AbortController>();
type EditorValues = {
  description: string;
  data_type: string;
  nullable: boolean | null;
  ordinal_position: string;
};
type EditorRow = {
  asset: ManualAssetEditorRow;
  original: EditorValues;
  draft: EditorValues;
};

function values(asset: ManualAssetEditorRow): EditorValues {
  // Preserve unknown nullability and display the source's current native data type.
  return {
    description: asset.description ?? '',
    data_type: asset.data_type ?? '',
    nullable: asset.nullable ?? null,
    ordinal_position: asset.ordinal_position?.toString() ?? '',
  };
}

function schemaName(asset: ManualAssetEditorRow): string {
  // Distinguish identically named Tables and Views across optional schema namespaces.
  const [, qualifiedName = ''] = asset.global_asset_name.split('::');
  const [, , , marker, schema] = qualifiedName.split('/');
  return marker === 'schema' && schema ? decodeURIComponent(schema) : '';
}

function changed(row: EditorRow, field: keyof EditorValues): boolean {
  // Highlight edits against the values captured when the editor opened.
  return row.draft[field] !== row.original[field];
}

function positionInvalid(row: EditorRow): boolean {
  // A blank clears the position; an entered value must fit the API's positive integer range.
  const position = row.draft.ordinal_position;
  return (
    position !== '' &&
    (!/^\d+$/.test(position) || Number(position) < 1 || Number(position) > 2147483647)
  );
}

function pendingEdit(row: EditorRow): ManualAssetUpdate | null {
  // Send changed fields only so existing metadata can be preserved exactly.
  const edit: ManualAssetUpdate = {
    global_asset_name: row.asset.global_asset_name,
    version: row.asset.version,
  };
  if (changed(row, 'description')) edit.description = row.draft.description || null;
  if (props.parentId) {
    if (changed(row, 'data_type')) edit.data_type = row.draft.data_type.trim() || null;
    if (changed(row, 'nullable')) edit.nullable = row.draft.nullable;
    if (changed(row, 'ordinal_position')) {
      edit.ordinal_position = row.draft.ordinal_position
        ? Number(row.draft.ordinal_position)
        : null;
    }
  }
  return Object.keys(edit).length > 2 ? edit : null;
}

const edits = computed(() => rows.value.flatMap((row) => pendingEdit(row) ?? []));
const invalid = computed(() => !!props.parentId && rows.value.some(positionInvalid));
const pageCount = computed(() => Math.ceil(rows.value.length / pageSize));
const visibleRows = computed(() =>
  rows.value.slice(page.value * pageSize, (page.value + 1) * pageSize),
);
const guard = useUnsavedChanges(() => rows.value.map((row) => JSON.stringify(row.draft)), {
  ready: () => !loading.value,
  busy: () => pending.value,
});

async function load() {
  // Reload only on an explicit action or a new scope, and discard superseded reads.
  request.value?.abort();
  const controller = new AbortController();
  request.value = controller;
  loading.value = true;
  error.value = '';
  try {
    const assets = await loadManualAssetEditor(props.sourceCode, props.parentId, controller.signal);
    if (controller.signal.aborted) return;
    rows.value = assets.map((asset) => {
      const original = values(asset);
      return { asset, original, draft: { ...original } };
    });
    page.value = 0;
  } catch (caught) {
    if (!controller.signal.aborted) {
      rows.value = [];
      error.value =
        caught instanceof Error ? caught.message : 'The editable list could not be loaded.';
    }
  } finally {
    if (!controller.signal.aborted) loading.value = false;
  }
  await nextTick();
  if (!controller.signal.aborted) heading.value?.focus();
}

async function save() {
  // Keep the draft on failure and let the user choose when to reload after a conflict.
  if (!edits.value.length || invalid.value || pending.value) return;
  const batch = edits.value;
  pending.value = true;
  error.value = '';
  try {
    await saveManualAssetEditor(props.sourceCode, props.parentId, { edits: batch });
    guard.markSaved();
    emit('saved', batch.length);
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'The changes could not be saved.';
  } finally {
    pending.value = false;
  }
}

watch(() => [props.sourceCode, props.parentId], load, { immediate: true });
onBeforeUnmount(() => request.value?.abort());
</script>

<template>
  <section
    class="manual-editor"
    :class="{ 'manual-editor--tables': !parentId }"
    :aria-labelledby="id"
  >
    <header class="manual-editor__header">
      <h2 :id="id" ref="heading" tabindex="-1">{{ title }}</h2>
      <span v-if="edits.length" role="status">
        {{ edits.length }} {{ edits.length === 1 ? 'row' : 'rows' }} with unsaved changes
      </span>
    </header>
    <p v-if="loading" role="status">Loading Asset metadata…</p>
    <div v-if="error" class="manual-editor__error" role="alert">
      <span>{{ error }}</span>
      <button
        type="button"
        class="button button-secondary"
        :disabled="pending"
        @click="guard.run(load)"
      >
        Reload list
      </button>
    </div>
    <p v-if="invalid" class="manual-editor__error" role="alert">
      Position must be blank or a whole number between 1 and 2,147,483,647.
    </p>
    <p v-if="!loading && !error && !rows.length">
      No {{ parentId ? 'Columns' : 'Tables or Views' }} to edit.
    </p>
    <form v-if="!loading && rows.length" @submit.prevent="save">
      <p v-if="parentId" class="manual-editor__scroll-hint">Scroll the grid to edit all fields.</p>
      <fieldset :disabled="pending" class="manual-editor__fields">
        <MarketplaceTableSurface :label="title" compact>
          <colgroup>
            <col class="manual-editor__name" />
            <template v-if="parentId">
              <col class="manual-editor__type" />
              <col class="manual-editor__nullable" />
              <col class="manual-editor__position" />
            </template>
            <col />
          </colgroup>
          <thead>
            <tr>
              <th scope="col">{{ parentId ? 'Column' : 'Table or View' }}</th>
              <th v-if="parentId" scope="col">Data type</th>
              <th v-if="parentId" scope="col">Nullable</th>
              <th v-if="parentId" scope="col">Position</th>
              <th scope="col">Description</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in visibleRows" :key="row.asset.id">
              <th scope="row">
                <span class="manual-editor__identity">
                  <AssetTypeIcon :code="row.asset.asset_type" />
                  <span
                    >{{ row.asset.name
                    }}<small v-if="!parentId && schemaName(row.asset)">{{
                      schemaName(row.asset)
                    }}</small></span
                  >
                </span>
              </th>
              <template v-if="parentId">
                <td>
                  <input
                    v-model="row.draft.data_type"
                    class="glossary-form-control"
                    :class="{ 'manual-editor__changed': changed(row, 'data_type') }"
                    :aria-label="`Data type for ${row.asset.name}`"
                    maxlength="255"
                  />
                </td>
                <td>
                  <select
                    v-model="row.draft.nullable"
                    class="glossary-form-control"
                    :class="{ 'manual-editor__changed': changed(row, 'nullable') }"
                    :aria-label="`Nullable for ${row.asset.name}`"
                  >
                    <option :value="null">Unknown</option>
                    <option :value="true">Yes</option>
                    <option :value="false">No</option>
                  </select>
                </td>
                <td>
                  <input
                    v-model="row.draft.ordinal_position"
                    class="glossary-form-control"
                    :class="{ 'manual-editor__changed': changed(row, 'ordinal_position') }"
                    :aria-label="`Position for ${row.asset.name}`"
                    :aria-invalid="positionInvalid(row) || undefined"
                    inputmode="numeric"
                  />
                </td>
              </template>
              <td>
                <textarea
                  v-model="row.draft.description"
                  class="glossary-form-control"
                  :class="{ 'manual-editor__changed': changed(row, 'description') }"
                  :aria-label="`Description for ${[schemaName(row.asset), row.asset.name].filter(Boolean).join('.')}`"
                  rows="1"
                />
              </td>
            </tr>
          </tbody>
        </MarketplaceTableSurface>
      </fieldset>
      <footer class="manual-editor__footer">
        <span>{{ rows.length }} {{ parentId ? 'columns' : 'tables and views' }}</span>
        <nav v-if="pageCount > 1" class="manual-editor__actions" aria-label="Editor pages">
          <button
            type="button"
            class="button button-secondary"
            :disabled="pending || page === 0"
            @click="page--"
          >
            Previous
          </button>
          <span>Page {{ page + 1 }} of {{ pageCount }}</span>
          <button
            type="button"
            class="button button-secondary"
            :disabled="pending || page + 1 === pageCount"
            @click="page++"
          >
            Next
          </button>
        </nav>
        <div class="manual-editor__actions">
          <button
            type="button"
            class="button button-secondary"
            :disabled="pending"
            @click="guard.run(() => emit('cancel'))"
          >
            Cancel
          </button>
          <button
            type="submit"
            class="button button-primary"
            :disabled="pending || invalid || !edits.length"
          >
            {{ pending ? 'Saving changes…' : 'Save all changes' }}
          </button>
        </div>
      </footer>
    </form>
    <button v-else type="button" class="button button-secondary" @click="emit('cancel')">
      Cancel
    </button>
  </section>
</template>

<style scoped src="../shared/editor-form.css"></style>

<style scoped>
.manual-editor {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  min-width: 0;
  gap: var(--space-4);
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.manual-editor__header,
.manual-editor__footer,
.manual-editor__identity,
.manual-editor__actions,
.manual-editor__error {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}
.manual-editor__header,
.manual-editor__footer {
  flex-wrap: wrap;
  justify-content: space-between;
  color: var(--fg-secondary);
}
.manual-editor__header h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
.manual-editor form,
.manual-editor__fields {
  min-width: 0;
}
.manual-editor__fields {
  margin: 0;
  padding: 0;
  border: 0;
}
.manual-editor__name {
  width: 23%;
}
.manual-editor__type {
  width: 19%;
}
.manual-editor__nullable {
  width: 15%;
}
.manual-editor__position {
  width: 10%;
}
.manual-editor thead {
  background: var(--bg-subtle);
}
.manual-editor .glossary-form-control {
  min-height: var(--space-7);
  font-size: var(--font-size-body);
}
.manual-editor textarea {
  display: block;
  padding-block: var(--space-2);
  resize: vertical;
}
.manual-editor .manual-editor__changed {
  border-color: var(--status-info);
  background: var(--status-info-bg);
}
.manual-editor [aria-invalid='true'] {
  border-color: var(--status-danger);
  background: var(--status-danger-bg);
}
.manual-editor__identity small {
  display: block;
  font-weight: normal;
}
.manual-editor__footer {
  margin-top: var(--space-4);
}
.manual-editor__error {
  flex-wrap: wrap;
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--status-danger-bg);
  color: var(--status-danger);
}
.manual-editor--tables :deep(.marketplace-table) {
  min-width: 0;
}
.manual-editor--tables .manual-editor__name {
  width: 32%;
}
.manual-editor__scroll-hint {
  display: none;
}
@media (width <= 800px) {
  .manual-editor__scroll-hint {
    display: block;
    margin: 0 0 var(--space-2);
    color: var(--fg-secondary);
    font-size: var(--font-size-caption);
  }
}
</style>

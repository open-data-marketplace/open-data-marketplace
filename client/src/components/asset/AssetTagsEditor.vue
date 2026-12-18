<script setup lang="ts">
import { tagDisplayName } from '../tags/tagPresentation';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { ApiError } from '../../services/auth';
import {
  getEntityTags,
  getTagPermissions,
  listTags,
  saveEntityTags,
  type Tag,
} from '../../services/tags';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import AppSelect from '../shared/AppSelect.vue';
import TagPill from '../tags/TagPill.vue';
import '../shared/dialog-controls.css';

const props = defineProps<{ assetId: number; disabled: boolean }>();
const emit = defineEmits<{ 'dirty-change': [dirty: boolean]; busy: [busy: boolean]; saved: [] }>();
const selected = ref<Tag[]>([]);
const baseline = ref<number[]>([]);
const catalogue = new Map<number, Tag>();
const loading = ref(true);
const saving = ref(false);
const canAssign = ref(false);
const loadError = ref('');
const saveError = ref('');
const conflict = ref(false);
let sequence = 0;
let controller: AbortController | undefined;
const dirty = computed(
  () =>
    selected.value.length !== baseline.value.length ||
    selected.value.some((tag) => !baseline.value.includes(tag.id)),
);
const guard = useUnsavedChanges(() => selected.value.map((tag) => tag.id).sort((a, b) => a - b), {
  ready: () => !loading.value && !loadError.value,
  busy: () => saving.value || props.disabled,
});

async function load() {
  controller?.abort();
  const active = new AbortController();
  controller = active;
  const current = ++sequence;
  loading.value = true;
  emit('busy', true);
  loadError.value = '';
  try {
    const [tags, permissions] = await Promise.all([
      getEntityTags('data_asset', props.assetId, active.signal),
      getTagPermissions('data_asset', props.assetId, active.signal),
    ]);
    if (active.signal.aborted || current !== sequence) return;
    selected.value = tags;
    baseline.value = tags.map((tag) => tag.id);
    canAssign.value = permissions.can_assign;
    conflict.value = false;
    saveError.value = '';
    guard.markSaved();
  } catch (caught) {
    if (!active.signal.aborted && current === sequence)
      loadError.value = caught instanceof Error ? caught.message : 'Tags could not be loaded.';
  } finally {
    if (current === sequence) {
      loading.value = false;
      emit('busy', false);
    }
  }
}

async function search(query: string, signal?: AbortSignal) {
  const page = await listTags({ search: query.trim(), isActive: true, limit: 25 }, signal);
  for (const tag of page.items) catalogue.set(tag.id, tag);
  return page.items
    .filter((tag) => !selected.value.some((item) => item.id === tag.id))
    .map((tag) => ({
      value: tag.id,
      label: tagDisplayName(tag.name),
      description: tag.description ?? undefined,
    }));
}

function add(id: number | null) {
  const tag = id == null ? undefined : catalogue.get(id);
  if (!tag || props.disabled || !canAssign.value) return;
  if (
    !selected.value.some(
      (item) =>
        item.id === tag.id ||
        item.name.trim().toLocaleLowerCase() === tag.name.trim().toLocaleLowerCase(),
    )
  )
    selected.value = [...selected.value, tag];
}

async function save(): Promise<boolean> {
  if (!dirty.value) return true;
  if (!canAssign.value || conflict.value || loading.value || saving.value || loadError.value)
    return false;
  saving.value = true;
  saveError.value = '';
  try {
    const page = await saveEntityTags(
      'data_asset',
      props.assetId,
      selected.value.map((tag) => tag.id),
      baseline.value,
    );
    selected.value = page.items;
    baseline.value = page.items.map((tag) => tag.id);
    guard.markSaved();
    emit('saved');
    return true;
  } catch (caught) {
    conflict.value = caught instanceof ApiError && caught.status === 409;
    if (caught instanceof ApiError && caught.status === 403) canAssign.value = false;
    saveError.value = `${caught instanceof Error ? caught.message : 'Tags could not be saved.'} Your selection is kept.`;
    return false;
  } finally {
    saving.value = false;
  }
}

defineExpose({ save });
watch(dirty, (value) => emit('dirty-change', value), { flush: 'sync' });
watch(() => props.assetId, load, { immediate: true });
onBeforeUnmount(() => {
  sequence++;
  controller?.abort();
});
</script>

<template>
  <section
    class="asset-tags-editor"
    aria-labelledby="asset-tags-title"
    :aria-busy="loading || saving"
  >
    <header>
      <h2 id="asset-tags-title">Tags</h2>
      <p>Add tags to help others find and understand this data asset.</p>
    </header>
    <p v-if="loading" role="status">Loading tags…</p>
    <div v-else-if="loadError" class="tag-error" role="alert">
      {{ loadError }}
      <button type="button" class="tag-button" :disabled="disabled" @click="load">
        Retry tags
      </button>
    </div>
    <template v-else>
      <AppSelect
        v-if="canAssign"
        id="asset-tags"
        label="Add existing tags"
        label-hidden
        :model-value="null"
        :options="[]"
        :remote-search="search"
        searchable
        placeholder="Search existing tags…"
        search-placeholder="Search tags…"
        empty-text="No available active tags match your search."
        helper-text="Search to narrow the first 25 matches. Create shared tags in Manage tags."
        :disabled="disabled || saving || conflict"
        @update:model-value="add"
      />
      <div class="tag-pills" aria-label="Selected tags">
        <TagPill
          v-for="tag in selected"
          :key="tag.id"
          :tag="tag"
          :removable="canAssign"
          :disabled="disabled || saving || conflict"
          @remove="selected = selected.filter((item) => item.id !== tag.id)"
        />
      </div>
      <p v-if="!selected.length" class="tag-message">No tags assigned.</p>
      <p v-if="!canAssign" class="tag-message">
        You do not have permission to change tags on this asset.
      </p>
      <div v-if="saveError" class="tag-error" role="alert">
        {{ saveError }}
        <button
          type="button"
          class="tag-button"
          :disabled="disabled || saving"
          @click="guard.confirm(() => void load())"
        >
          Reload tags
        </button>
      </div>
    </template>
  </section>
</template>

<style scoped>
.asset-tags-editor {
  display: grid;
  min-width: 0;
  align-content: start;
  gap: var(--space-3);
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.asset-tags-editor h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
.asset-tags-editor header p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
</style>

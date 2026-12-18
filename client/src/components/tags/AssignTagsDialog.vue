<script setup lang="ts">
import { tagDisplayName } from './tagPresentation';
import { useContributionAccess } from '../../composables/useContributionAccess';
import ContributionNotice from '../shared/ContributionNotice.vue';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { ShieldCheck } from '@lucide/vue';
import { ApiError } from '../../services/auth';
import {
  entityLabels,
  getEntityTags,
  listTags,
  saveEntityTags,
  type EntityType,
  type Tag,
  type TagPermissions,
} from '../../services/tags';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import TagPill from './TagPill.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
const props = defineProps<{
  entityType: EntityType;
  entityId: number;
  entityName: string;
  assigned: Tag[];
  permissions: TagPermissions;
}>();
const emit = defineEmits<{ close: []; saved: [tags: Tag[], total?: number] }>();
const manual = props.assigned.filter((tag) => tag.manually_assigned !== false);
const selected = ref(new Map(manual.map((tag) => [tag.id, tag])));
const baseline = ref(manual.map((tag) => tag.id));
const selectedTags = computed(() => [...selected.value.values()]);
const search = ref('');
const catalogue = ref<Tag[]>([]);
const offset = ref(0);
const total = ref(0);
const loading = ref(true);
const saving = ref(false);
const denied = ref(false);
const error = ref('');
const loadError = ref('');
const pageSize = 6;
let timer: ReturnType<typeof setTimeout> | undefined;
let controller: AbortController | undefined;
let requestId = 0;
const dirty = computed(
  () =>
    selected.value.size !== baseline.value.length ||
    baseline.value.some((id) => !selected.value.has(id)),
);
async function load() {
  // Search one active global page; selections persist across searches and page changes.
  controller?.abort();
  controller = new AbortController();
  const current = ++requestId;
  loading.value = true;
  loadError.value = '';
  try {
    const page = await listTags(
      { search: search.value, isActive: true, offset: offset.value, limit: pageSize },
      controller.signal,
    );
    if (current === requestId) {
      catalogue.value = page.items;
      total.value = page.total;
    }
  } catch (caught) {
    if (current === requestId && !controller.signal.aborted)
      loadError.value = caught instanceof Error ? caught.message : 'Unable to load tags.';
  } finally {
    if (current === requestId) loading.value = false;
  }
}
function toggle(tag: Tag) {
  // Selection remains local until the complete reviewed set is saved.
  if (selected.value.has(tag.id)) selected.value.delete(tag.id);
  else selected.value.set(tag.id, tag);
}
function reload() {
  // A recovery read can replace a local selection, so ask before discarding it.
  void draftGuard.confirm(() => {
    void reloadSavedTags();
  });
}
async function reloadSavedTags() {
  // Recover from a concurrent change without guessing which edits reached the server.
  saving.value = true;
  try {
    const tags = (await getEntityTags(props.entityType, props.entityId)).filter(
      (tag) => tag.manually_assigned !== false,
    );
    selected.value = new Map(tags.map((tag) => [tag.id, tag]));
    baseline.value = tags.map((tag) => tag.id);
    draftGuard.markSaved();
    error.value = '';
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'Unable to reload tags.';
  } finally {
    saving.value = false;
  }
}
async function save() {
  if (!(await contributions.check())) return;
  // One atomic request rejects stale selections and preserves existing assignments on failure.
  if (!props.permissions.can_assign || saving.value || denied.value) return;
  saving.value = true;
  error.value = '';
  try {
    const page = await saveEntityTags(
      props.entityType,
      props.entityId,
      [...selected.value.keys()],
      baseline.value,
    );
    draftGuard.markSaved();
    if (page.items.length < page.total) emit('saved', page.items, page.total);
    else emit('saved', page.items);
  } catch (caught) {
    denied.value = caught instanceof ApiError && caught.status === 403;
    error.value = denied.value
      ? 'Your permission to manage tags changed. Close this dialog and refresh the page to review your access. Your selection is kept.'
      : `${caught instanceof Error ? caught.message : 'Unable to save tags.'} Your selection is kept. Reload to check the saved tags.`;
  } finally {
    saving.value = false;
  }
}
watch(search, () => {
  // Debounce typing and invalidate prior responses before starting a replacement search.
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
// Only confirmed saves or explicit discards advance the clean baseline.
const draftGuard = useUnsavedChanges(() => [...selected.value.keys()].sort((a, b) => a - b), {
  ready: () => true,
  busy: () => saving.value,
});
const contributions = useContributionAccess(
  () => props.entityType,
  () => ({ resourceId: props.entityId }),
  'contribute',
);
</script>
<template>
  <MarketplaceDialog
    entity-type="tag"
    title="Assign tags"
    :description="`${entityName} · ${entityLabels[entityType]}`"
    :busy="saving"
    @close="draftGuard.run(() => emit('close'))"
  >
    <ContributionNotice :message="contributions.message.value" />
    <div class="tag-scope">
      <ShieldCheck aria-hidden="true" />
      <div
        v-for="context in permissions.contexts"
        :key="`${context.scope_type}-${context.scope_id}`"
      >
        <strong>{{ context.label }}</strong
        ><span
          >{{
            context.scope_type === 'application_domain'
              ? 'Application domain'
              : context.scope_type === 'data_domain'
                ? 'Data domain'
                : 'Scope'
          }}: {{ context.scope_name }}</span
        >
      </div>
    </div>
    <MarketplaceSearchField
      id="assign-tag-search"
      v-model="search"
      label="Search global tags"
      placeholder="Search existing tags…"
      :max-length="255"
      :disabled="saving"
      compact
    />
    <p v-if="loading" class="tag-message" role="status">Loading global tags…</p>
    <div v-else-if="loadError" class="tag-error" role="alert">
      {{ loadError }} <button class="tag-button" @click="load">Retry</button>
    </div>
    <p v-else-if="!catalogue.length" class="tag-message">No active tags match your search.</p>
    <div v-else class="tag-options" aria-label="Available global tags">
      <label
        v-for="tag in catalogue"
        :key="tag.id"
        class="tag-option"
        :class="{ 'tag-option--selected': selected.has(tag.id) }"
        ><input
          type="checkbox"
          :checked="selected.has(tag.id)"
          :disabled="saving || denied || !permissions.can_assign"
          @change="toggle(tag)"
        /><TagPill :tag="tag" /><span>{{
          tag.description || tagDisplayName(tag.name)
        }}</span></label
      >
    </div>
    <nav v-if="total > pageSize" class="tag-pagination" aria-label="Available tags pages">
      <button
        class="tag-button"
        :disabled="!offset || loading || saving"
        @click="
          offset -= pageSize;
          load();
        "
      >
        Previous</button
      ><span>{{ offset + 1 }}–{{ Math.min(offset + pageSize, total) }} of {{ total }}</span
      ><button
        class="tag-button"
        :disabled="offset + pageSize >= total || loading || saving"
        @click="
          offset += pageSize;
          load();
        "
      >
        Next
      </button>
    </nav>
    <section class="tag-selected" aria-labelledby="selected-tags-title">
      <h3 id="selected-tags-title">Selected tags ({{ selected.size }})</h3>
      <div class="tag-selected__pills tag-pills">
        <TagPill
          v-for="tag in selectedTags"
          :key="tag.id"
          :tag="tag"
          removable
          :disabled="saving || denied"
          @remove="selected.delete(tag.id)"
        />
        <p v-if="!selected.size" class="tag-message">Select tags from the global catalogue.</p>
      </div>
    </section>
    <p class="tag-notice">
      All Marketplace tags are shared. Your permission applies only to this entity and the
      authorization context shown above.
    </p>
    <div v-if="error" class="tag-error" role="alert">
      {{ error }}
      <button v-if="!denied" class="tag-button" :disabled="saving" @click="reload">
        Reload tags
      </button>
    </div>
    <template #footer
      ><button
        type="button"
        class="tag-button"
        :disabled="saving"
        @click="draftGuard.run(() => emit('close'))"
      >
        Cancel</button
      ><button
        type="button"
        class="tag-button tag-button--primary"
        :disabled="
          saving || denied || !dirty || !permissions.can_assign || !contributions.allowed.value
        "
        @click="save"
      >
        {{ saving ? 'Saving…' : 'Save tags' }}
      </button></template
    >
  </MarketplaceDialog>
</template>
<style scoped>
.tag-scope {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-3);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  color: var(--link-color);
  font-size: var(--font-size-caption);
}
.tag-scope > svg {
  width: var(--space-5);
  height: var(--space-5);
  flex: none;
}
.tag-scope div {
  min-width: 0;
  overflow-wrap: anywhere;
  display: grid;
  gap: var(--space-1);
}
.tag-options {
  display: grid;
  max-height: var(--tag-list-height);
  overflow-y: auto;
}
.tag-option {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) minmax(0, 1fr);
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-3);
  border-bottom: var(--border-width) solid var(--border-subtle);
  cursor: pointer;
}
.tag-option > .tag-pill {
  justify-self: start;
}
.tag-option input {
  width: var(--space-4);
  height: var(--space-4);
  accent-color: var(--action-bg);
}
.tag-option > span:last-child {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
}
.tag-option--selected {
  background: var(--bg-subtle);
}
.tag-selected h3 {
  margin: 0 0 var(--space-2);
  font-size: var(--font-size-small);
}
.tag-selected__pills {
  padding: var(--space-3);
  min-height: var(--form-control-height);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-canvas);
}
</style>

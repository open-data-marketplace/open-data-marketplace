<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue';
import { Plus } from '@lucide/vue';
import { useAssetSelection } from '../../composables/useAssetSelection';
import { confirmAction } from '../../composables/useActionConfirmation';
import { listAssetTypes, type AssetType } from '../../services/assets';
import type { TermAssetPickerRow } from '../../services/generated/term_asset_picker_row';
import { ApiError } from '../../services/auth';
import {
  linkTermAssets,
  listTermAssetPicker,
  unlinkTermAsset,
} from '../../services/termAssetPicker';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import RetryNotice from '../shared/RetryNotice.vue';
import TechnicalAssetTypeIcon from '../shared/TechnicalAssetTypeIcon.vue';
import MarketplaceActionsMenu from '../shared/MarketplaceActionsMenu.vue';
import '../shared/editor-form.css';

const props = defineProps<{ termId: number }>();
const pageSize = 20;
const maxSelection = 50;
const { selected, isSelected, toggleSelection } = useAssetSelection<TermAssetPickerRow>();
const dialog = ref(false);
const busy = ref(false);
const linked = ref<TermAssetPickerRow[]>([]);
const linkedOffset = ref(0);
const linkedMore = ref(false);
const linkedPending = ref(true);
const linkedError = ref('');
const changeError = ref('');
const notice = ref('');
const types = ref<AssetType[]>([]);
const search = ref('');
const typeId = ref('');
const offset = ref(0);
const candidates = ref<TermAssetPickerRow[]>([]);
const more = ref(false);
const pending = ref(true);
const searchError = ref('');
const saveError = ref('');
let linkedRequest: AbortController | undefined;
let candidateRequest: AbortController | undefined;
let timer: ReturnType<typeof setTimeout> | undefined;

// Refresh the separately saved mappings without reloading the term's draft.
async function loadLinked() {
  linkedRequest?.abort();
  const request = new AbortController();
  linkedRequest = request;
  linkedPending.value = true;
  linkedError.value = '';
  try {
    const page = await listTermAssetPicker(
      props.termId,
      { linked: true, offset: linkedOffset.value },
      request.signal,
    );
    if (request.signal.aborted) return;
    if (!page.items.length && linkedOffset.value) {
      linkedOffset.value = Math.max(0, linkedOffset.value - pageSize);
      await loadLinked();
      return;
    }
    linked.value = page.items;
    linkedMore.value = page.has_more;
  } catch {
    if (!request.signal.aborted) linkedError.value = 'Linked data assets could not be loaded.';
  } finally {
    if (!request.signal.aborted) linkedPending.value = false;
  }
}

// Search on the server so linked or ineligible rows never consume a result slot.
async function loadCandidates() {
  candidateRequest?.abort();
  const request = new AbortController();
  candidateRequest = request;
  pending.value = true;
  searchError.value = '';
  try {
    const [page, assetTypes] = await Promise.all([
      listTermAssetPicker(
        props.termId,
        { linked: false, search: search.value, typeId: typeId.value, offset: offset.value },
        request.signal,
      ),
      types.value.length ? null : listAssetTypes(),
    ]);
    if (request.signal.aborted) return;
    if (assetTypes) types.value = assetTypes.items;
    candidates.value = page.items;
    more.value = page.has_more;
  } catch (error) {
    if (!request.signal.aborted)
      searchError.value =
        error instanceof ApiError && error.status === 403
          ? 'You don’t have permission to link data assets for this business term.'
          : 'Data assets could not be searched.';
  } finally {
    if (!request.signal.aborted) pending.value = false;
  }
}

// Keep filter changes responsive and prevent a slower search from replacing newer results.
watch(
  [search, typeId],
  () => {
    if (!dialog.value) return;
    offset.value = 0;
    pending.value = true;
    candidateRequest?.abort();
    clearTimeout(timer);
    timer = setTimeout(() => void loadCandidates(), 250);
  },
  { flush: 'sync' },
);

// Each opening starts a separate selection, while changing pages retains checked Assets.
function openPicker() {
  search.value = '';
  typeId.value = '';
  offset.value = 0;
  selected.value = [];
  saveError.value = '';
  dialog.value = true;
  void loadCandidates();
}

// Cancel background searches when the dialog is dismissed.
function closePicker() {
  candidateRequest?.abort();
  clearTimeout(timer);
  dialog.value = false;
}

// Apply the selected mappings together and leave term publication controls available.
async function saveSelection() {
  if (busy.value || !selected.value.length) return;
  const count = selected.value.length;
  busy.value = true;
  saveError.value = '';
  changeError.value = '';
  try {
    await linkTermAssets(props.termId, { asset_ids: selected.value.map((asset) => asset.id) });
    closePicker();
    linkedOffset.value = 0;
    notice.value = count === 1 ? 'Data asset linked.' : `${count} data assets linked.`;
    await loadLinked();
  } catch (error) {
    saveError.value =
      error instanceof ApiError ? error.message : 'Data assets could not be linked.';
    if (error instanceof ApiError && error.status === 409) void loadCandidates();
  } finally {
    busy.value = false;
  }
}

// Remove only the mapping from this Business Term.
async function unlink(asset: TermAssetPickerRow) {
  if (
    busy.value ||
    !(await confirmAction(`Unlink ${asset.name} from this business term?`, 'Unlink'))
  )
    return;
  busy.value = true;
  changeError.value = '';
  notice.value = '';
  try {
    await unlinkTermAsset(props.termId, asset.id);
    notice.value = 'Data asset unlinked.';
    await loadLinked();
  } catch (error) {
    changeError.value =
      error instanceof ApiError ? error.message : 'The data asset could not be unlinked.';
  } finally {
    busy.value = false;
  }
}

void loadLinked();
onBeforeUnmount(() => {
  // Closing or leaving the editor invalidates both read requests.
  linkedRequest?.abort();
  candidateRequest?.abort();
  clearTimeout(timer);
});
</script>

<template>
  <section class="glossary-edit-card term-assets" aria-labelledby="term-linked-assets-title">
    <header class="term-assets__header">
      <h2 id="term-linked-assets-title">Linked data assets</h2>
      <button
        class="secondary-button term-assets__add"
        type="button"
        :disabled="busy"
        @click="openPicker"
      >
        <Plus aria-hidden="true" /> Link data assets
      </button>
    </header>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="changeError" class="glossary-edit-error" role="alert">{{ changeError }}</p>
    <RetryNotice v-if="linkedError" :message="linkedError" @retry="loadLinked" />
    <p v-else-if="linkedPending" role="status">Loading linked data assets…</p>
    <p v-else-if="!linked.length">No data assets linked yet.</p>
    <ul v-else class="term-assets__rows" aria-label="Linked data assets">
      <li v-for="asset in linked" :key="asset.id" class="term-assets__row">
        <TechnicalAssetTypeIcon :type="asset.asset_type_code" />
        <span class="term-assets__name">
          <a :href="`#assets/${asset.id}`">{{ asset.name }}</a>
          <small v-if="asset.qualified_name">{{ asset.qualified_name }}</small>
        </span>
        <span>{{ asset.asset_type }}</span>
        <MarketplaceActionsMenu
          v-if="asset.can_remove"
          compact
          :label="`Actions for ${asset.name}`"
          :disabled="busy"
        >
          <button type="button" role="menuitem" class="action-item" @click="unlink(asset)">
            Unlink asset
          </button>
        </MarketplaceActionsMenu>
      </li>
    </ul>
    <nav
      v-if="linkedOffset || linkedMore"
      class="term-assets__pager"
      aria-label="Linked asset pages"
    >
      <button
        type="button"
        class="secondary-button"
        :disabled="!linkedOffset || linkedPending"
        @click="
          linkedOffset -= pageSize;
          loadLinked();
        "
      >
        Previous
      </button>
      <button
        type="button"
        class="secondary-button"
        :disabled="!linkedMore || linkedPending"
        @click="
          linkedOffset += pageSize;
          loadLinked();
        "
      >
        Next
      </button>
    </nav>

    <Teleport to="body">
      <MarketplaceDialog
        v-if="dialog"
        title="Link data assets"
        description="Select assets from this business term’s Data Domain."
        wide
        :busy="busy"
        @close="closePicker"
      >
        <div class="term-assets__filters">
          <label
            >Search data assets
            <input
              v-model="search"
              class="glossary-form-control"
              type="search"
              maxlength="255"
              placeholder="Search by name…"
              :disabled="busy"
              autofocus
            />
          </label>
          <label
            >Asset type
            <select v-model="typeId" class="glossary-form-control" :disabled="busy">
              <option value="">All asset types</option>
              <option v-for="type in types" :key="type.id" :value="String(type.id)">
                {{ type.name }}
              </option>
            </select>
          </label>
        </div>
        <RetryNotice v-if="searchError" :message="searchError" @retry="loadCandidates" />
        <p v-else-if="pending" role="status">Searching data assets…</p>
        <p v-else-if="!candidates.length">No eligible data assets match your search.</p>
        <ul v-else class="term-assets__rows" aria-label="Matching data assets">
          <li v-for="asset in candidates" :key="asset.id">
            <label class="term-assets__row">
              <input
                type="checkbox"
                :checked="isSelected(asset.id)"
                :disabled="busy || (selected.length >= maxSelection && !isSelected(asset.id))"
                @change="toggleSelection(asset)"
              />
              <TechnicalAssetTypeIcon :type="asset.asset_type_code" />
              <span class="term-assets__name"
                ><strong>{{ asset.name }}</strong
                ><small v-if="asset.qualified_name">{{ asset.qualified_name }}</small></span
              >
              <span>{{ asset.asset_type }}</span>
            </label>
          </li>
        </ul>
        <nav v-if="offset || more" class="term-assets__pager" aria-label="Asset search pages">
          <button
            type="button"
            class="secondary-button"
            :disabled="!offset || pending || busy"
            @click="
              offset -= pageSize;
              loadCandidates();
            "
          >
            Previous
          </button>
          <button
            type="button"
            class="secondary-button"
            :disabled="!more || pending || busy"
            @click="
              offset += pageSize;
              loadCandidates();
            "
          >
            Next
          </button>
        </nav>
        <p v-if="selected.length >= maxSelection" role="status">
          You can link up to 50 assets at a time.
        </p>
        <p v-if="saveError" class="glossary-edit-error" role="alert">{{ saveError }}</p>
        <template #footer>
          <div class="term-assets__selection">
            <span aria-live="polite">{{ selected.length }} selected</span>
            <button
              v-if="selected.length"
              type="button"
              class="secondary-button"
              :disabled="busy"
              @click="selected = []"
            >
              Clear selection
            </button>
          </div>
          <button type="button" class="secondary-button" :disabled="busy" @click="closePicker">
            Cancel
          </button>
          <button
            type="button"
            class="save-button"
            :disabled="busy || !selected.length"
            @click="saveSelection"
          >
            {{
              busy
                ? 'Linking…'
                : selected.length
                  ? `Link ${selected.length} ${selected.length === 1 ? 'asset' : 'assets'}`
                  : 'Link assets'
            }}
          </button>
        </template>
      </MarketplaceDialog>
    </Teleport>
  </section>
</template>

<style scoped>
/* An independent card keeps physical mappings distinct from term-to-term relationships. */
.term-assets {
  display: grid;
  gap: var(--space-3);
  margin-top: var(--space-4);
  padding: var(--space-4);
}
.term-assets__header,
.term-assets__row,
.term-assets__selection,
.term-assets__pager {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.term-assets__header {
  flex-wrap: wrap;
  justify-content: space-between;
}
.term-assets__header h2 {
  margin: 0;
  font-size: var(--font-size-card-title);
}
.term-assets__add {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
}
.term-assets__add svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.term-assets__rows {
  padding: 0;
  margin: 0;
  list-style: none;
}
.term-assets__row {
  min-width: 0;
  padding: var(--space-2) 0;
  border-bottom: var(--border-width) solid var(--border-subtle);
  font-size: var(--font-size-small);
}
.term-assets__row > span:last-of-type {
  color: var(--fg-secondary);
}
.term-assets__name {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}
.term-assets__name small {
  display: block;
  color: var(--fg-secondary);
}
.term-assets__row :deep(.technical-asset-icon) {
  width: var(--space-6);
  height: var(--space-6);
}
.term-assets__filters {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(0, 1fr);
  gap: var(--space-3);
}
.term-assets__filters label {
  display: grid;
  gap: var(--space-1);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.term-assets__selection {
  flex-wrap: wrap;
  margin-inline-end: auto;
  font-size: var(--font-size-small);
}
.term-assets__pager {
  justify-content: flex-end;
}
@media (max-width: 600px) {
  .term-assets__filters {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

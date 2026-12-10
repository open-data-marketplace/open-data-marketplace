<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { ArrowRight, Info, X } from '@lucide/vue';
import AppSelect from '../shared/AppSelect.vue';
import MarketplaceConfirmationDialog from '../shared/MarketplaceConfirmationDialog.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import TechnicalMetadataToolbar from '../technical_metadata/TechnicalMetadataToolbar.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import {
  MOVE_ASSET_PAGE_SIZE,
  listMoveAssets,
  moveAssets,
  previewAssetMove,
  validateAssetMove,
  searchMoveSources,
} from '../../services/assetMoves';
import type { AssetMoveItem } from '../../services/generated/asset_move_item';
import type { AssetMovePreview } from '../../services/generated/asset_move_preview';
import type { AssetMoveValidation } from '../../services/generated/asset_move_validation';

const rows = ref<AssetMoveItem[]>([]);
const total = ref(0);
const search = ref('');
const source = ref<number | null>(null);
const kind = ref<AssetMoveItem['kind'] | ''>('');
const offset = ref(0);
const loading = ref(true);
const error = ref('');
const actionError = ref('');
const notice = ref('');
const selected = ref(new Map<number, AssetMoveItem>());
const review = ref<AssetMovePreview | null>(null);
// Checked rows remain visible even when the server merges their overlapping move hierarchies.
const selectedItems = computed(() => [...selected.value.values()]);
// Selected schemas are already part of the selection count, not additional child Assets.
const additionalChildCount = computed(() =>
  review.value ? review.value.asset_count - selected.value.size : 0,
);
const reviewing = ref(false);
const dialogOpen = ref(false);
const destination = ref<number | null>(null);
const moving = ref(false);
const validating = ref(false);
const validationError = ref('');
const validation = ref<{
  destination: number;
  reviewToken: string;
  result: AssetMoveValidation;
} | null>(null);
let validationRevision = 0;
let validationController: AbortController | undefined;
// A successful check is usable only for the exact destination and hierarchy that were checked.
const checkedMove = computed(() =>
  validation.value?.destination === destination.value &&
  validation.value?.reviewToken === review.value?.token
    ? validation.value.result
    : null,
);
let revision = 0;
let selectionRevision = 0;
let disposed = false;
let timer: ReturnType<typeof setTimeout> | undefined;
let controller: AbortController | undefined;
let trigger: Element | null = null;
// Match the registered physical Asset type names in table badges and the move review.
const kindLabel = (value: string) => value.charAt(0).toUpperCase() + value.slice(1);
const allChecked = computed(
  () => rows.value.length > 0 && rows.value.every((row) => selected.value.has(row.id)),
);
const someChecked = computed(
  () => rows.value.some((row) => selected.value.has(row.id)) && !allChecked.value,
);
const sourceOptions = [{ value: null, label: 'Source system (All)' }];
const typeOptions = [
  { value: '', label: 'Type (All)' },
  ...['catalog', 'schema', 'database'].map((value) => ({ value, label: kindLabel(value) })),
];
const selectedSources = computed(
  () =>
    new Set(
      (review.value?.items ?? [...selected.value.values()]).map((item) => item.source_system_id),
    ),
);

async function sources(query: string, signal?: AbortSignal) {
  // Filter options search the real Source directory, independently of the current inventory page.
  return (await searchMoveSources(query, false, signal)).map((item) => ({
    value: item.id,
    label: item.name,
  }));
}
async function destinations(query: string, signal?: AbortSignal) {
  // A move needs a different active Source; confirmation also enforces this on the server.
  return (await searchMoveSources(query, true, signal))
    .filter((item) => !selectedSources.value.has(item.id))
    .map((item) => ({ value: item.id, label: item.name, entityType: 'source_system' as const }));
}
async function load() {
  // Late responses cannot replace a newer search or a page loaded after a successful move.
  const current = ++revision;
  controller?.abort();
  controller = new AbortController();
  loading.value = true;
  error.value = '';
  try {
    const result = await listMoveAssets(
      search.value,
      source.value,
      kind.value,
      offset.value,
      controller.signal,
    );
    if (disposed || current !== revision) return;
    if (!result.items.length && result.total && offset.value >= result.total) {
      offset.value = Math.floor((result.total - 1) / MOVE_ASSET_PAGE_SIZE) * MOVE_ASSET_PAGE_SIZE;
      return;
    }
    rows.value = result.items;
    total.value = result.total;
  } catch (caught) {
    if (!disposed && current === revision && !controller.signal.aborted)
      error.value = caught instanceof Error ? caught.message : 'Unable to load assets.';
  } finally {
    if (!disposed && current === revision) loading.value = false;
  }
}
async function refreshReview() {
  // The server counts shared children once, even when both a catalog and its schema were selected.
  const current = ++selectionRevision;
  review.value = null;
  actionError.value = '';
  if (!selected.value.size) {
    reviewing.value = false;
    return;
  }
  reviewing.value = true;
  try {
    const result = await previewAssetMove([...selected.value.keys()]);
    if (!disposed && current === selectionRevision) review.value = result;
  } catch (caught) {
    if (!disposed && current === selectionRevision)
      actionError.value =
        caught instanceof Error ? caught.message : 'Unable to review the selected assets.';
  } finally {
    if (!disposed && current === selectionRevision) reviewing.value = false;
  }
}
function toggle(item: AssetMoveItem, checked: boolean) {
  // Selections survive paging and filtering; the request contract bounds explicit parents to 100.
  if (moving.value) return;
  if (checked && selected.value.size < 100) selected.value.set(item.id, item);
  else if (!checked) selected.value.delete(item.id);
  selected.value = new Map(selected.value);
  notice.value = '';
  void refreshReview();
}
function togglePage(checked: boolean) {
  // The header checkbox selects only this visible page, never unseen search results.
  if (moving.value) return;
  for (const item of rows.value) {
    if (checked && selected.value.size < 100) selected.value.set(item.id, item);
    else if (!checked) selected.value.delete(item.id);
  }
  selected.value = new Map(selected.value);
  notice.value = '';
  void refreshReview();
}
function clearSelection() {
  // Clearing selection also invalidates any in-flight hierarchy preview.
  selected.value = new Map();
  void refreshReview();
}
function openDialog() {
  // The move starts only from the latest completed server review.
  if (!review.value || moving.value || reviewing.value) return;
  trigger = document.activeElement;
  destination.value = null;
  dialogOpen.value = true;
}
function resetValidation() {
  // Changing the destination, selection or dialog invalidates both prior checks and late responses.
  validationRevision += 1;
  validationController?.abort();
  validation.value = null;
  validationError.value = '';
  validating.value = false;
}
async function validateDestination() {
  // Read-only validation never performs the move; only a clean result enables confirmation.
  if (!destination.value || !review.value || validating.value) return;
  resetValidation();
  const current = validationRevision;
  const chosenDestination = destination.value;
  const chosenReview = review.value.token;
  validationController = new AbortController();
  validating.value = true;
  try {
    const result = await validateAssetMove(
      {
        asset_ids: review.value.items.map((item) => item.id),
        destination_source_system_id: chosenDestination,
        token: chosenReview,
      },
      validationController.signal,
    );
    if (!disposed && current === validationRevision)
      validation.value = { destination: chosenDestination, reviewToken: chosenReview, result };
  } catch (caught) {
    if (!disposed && current === validationRevision)
      validationError.value =
        caught instanceof Error ? caught.message : 'Unable to validate the destination. Try again.';
  } finally {
    if (!disposed && current === validationRevision) validating.value = false;
  }
}
async function restoreFocus() {
  // Restore keyboard context after native dialog inertness and busy controls are released.
  await nextTick();
  if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus();
}
async function decide(accepted: boolean) {
  // One confirmation owns the write; errors keep the selection available for another reviewed attempt.
  if (moving.value) return;
  if (!accepted) {
    dialogOpen.value = false;
    await restoreFocus();
    return;
  }
  const receipt = checkedMove.value;
  if (!destination.value || !review.value || !receipt?.valid || !receipt.validation_token) return;
  const data = {
    asset_ids: review.value.items.map((item) => item.id),
    destination_source_system_id: destination.value,
    token: review.value.token,
    validation_token: receipt.validation_token,
  };
  dialogOpen.value = false;
  moving.value = true;
  actionError.value = '';
  try {
    const result = await moveAssets(data);
    clearSelection();
    notice.value = `${result.moved_count.toLocaleString()} assets moved successfully.`;
    await load();
  } catch (caught) {
    actionError.value =
      caught instanceof Error ? caught.message : 'Unable to move the selected assets.';
    // A changed hierarchy requires a fresh review rather than replaying a stale confirmation.
    review.value = null;
  } finally {
    moving.value = false;
    await restoreFocus();
  }
}
function clearFilters() {
  // Reset the inventory view without discarding the user's independent selection.
  search.value = '';
  source.value = null;
  kind.value = '';
  offset.value = 0;
}
watch([destination, () => review.value?.token, dialogOpen], resetValidation, { flush: 'sync' });
watch([source, kind, offset], () => {
  void load();
});
watch([source, kind], () => {
  offset.value = 0;
});
watch(search, () => {
  // Search is debounced while filtering remains a server-side operation.
  clearTimeout(timer);
  timer = setTimeout(() => {
    offset.value = 0;
    void load();
  }, 250);
});
onBeforeUnmount(() => {
  // Leaving the maintenance page must release requests and prevent obsolete UI updates.
  resetValidation();
  disposed = true;
  revision += 1;
  selectionRevision += 1;
  clearTimeout(timer);
  controller?.abort();
});
void load();
</script>

<template>
  <section
    class="asset-moves metadata-management"
    aria-labelledby="asset-moves-title"
    :aria-busy="moving"
  >
    <header class="metadata-management__header">
      <div>
        <h2 id="asset-moves-title">Move assets</h2>
        <p>Select catalogs or schemas/databases. All child assets move with them.</p>
      </div>
    </header>
    <TechnicalMetadataToolbar
      v-model="search"
      label="Move assets"
      placeholder="Search source systems, catalogs or schemas…"
      :has-filters="!!search || source !== null || !!kind"
      @clear="clearFilters"
    >
      <AppSelect
        id="move-source-filter"
        v-model="source"
        label="Source system"
        label-hidden
        searchable
        :options="sourceOptions"
        :pinned-options="sourceOptions"
        :remote-search="sources"
        size="compact"
        :disabled="moving"
      />
      <AppSelect
        id="move-type-filter"
        v-model="kind"
        label="Asset type"
        label-hidden
        :options="typeOptions"
        size="compact"
        :disabled="moving"
      />
    </TechnicalMetadataToolbar>
    <p v-if="notice" class="asset-moves__notice" role="status">{{ notice }}</p>
    <p v-if="actionError" class="metadata-error" role="alert">
      {{ actionError }}
      <button
        type="button"
        class="button button-secondary"
        :disabled="reviewing || moving"
        @click="refreshReview"
      >
        Review selection again
      </button>
    </p>
    <div v-if="selected.size" class="asset-moves__selection" aria-live="polite">
      <strong v-if="review"
        >{{ selected.size }} {{ selected.size === 1 ? 'item' : 'items' }} selected ·
        {{ additionalChildCount.toLocaleString() }} child assets included</strong
      >
      <strong v-else
        >{{ selected.size }} selected{{ reviewing ? ' · Reviewing hierarchy…' : '' }}</strong
      >
      <button type="button" class="asset-moves__clear" :disabled="moving" @click="clearSelection">
        Clear selection
      </button>
      <button
        type="button"
        class="button button-primary asset-moves__move"
        :disabled="moving || reviewing || !review"
        @click="openDialog"
      >
        <ArrowRight aria-hidden="true" />{{ moving ? 'Moving assets…' : 'Move to source system' }}
      </button>
    </div>
    <p v-if="selected.size >= 100" class="asset-moves__hint" role="status">
      Up to 100 parent items can be selected in one move.
    </p>
    <div v-if="error" class="metadata-state" role="alert">
      <p>{{ error }}</p>
      <button class="button button-secondary" @click="load">Retry</button>
    </div>
    <div v-else-if="loading" class="metadata-state" role="status">Loading assets…</div>
    <div v-else-if="!rows.length" class="metadata-state marketplace-empty-panel">
      <h3 class="marketplace-empty-heading">No assets found</h3>
      <p class="marketplace-empty-description">
        Only catalogs, schemas and databases can be selected for a move.
      </p>
    </div>
    <div v-else class="metadata-results">
      <MarketplaceTableSurface label="Assets available to move" compact>
        <colgroup>
          <col class="asset-moves__checkbox-column" />
          <col />
          <col />
          <col />
          <col class="asset-moves__type-column" />
          <col class="asset-moves__count-column" />
        </colgroup>
        <thead>
          <tr>
            <th>
              <input
                type="checkbox"
                aria-label="Select all items on this page"
                :checked="allChecked"
                :indeterminate="someChecked"
                :disabled="moving"
                @change="togglePage(($event.target as HTMLInputElement).checked)"
              />
            </th>
            <th>Source system</th>
            <th>Catalog</th>
            <th>Schema / database</th>
            <th>Type</th>
            <th>Child assets</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="item in rows"
            :key="item.id"
            :class="{ 'asset-moves__selected': selected.has(item.id) }"
          >
            <td>
              <input
                type="checkbox"
                :aria-label="`Select ${item.name} from ${item.source_system_name}`"
                :checked="selected.has(item.id)"
                :disabled="moving || (!selected.has(item.id) && selected.size >= 100)"
                @change="toggle(item, ($event.target as HTMLInputElement).checked)"
              />
            </td>
            <td>
              <span class="metadata-name"
                ><EntityIconBadge entity-type="source_system" size="small" /><span>{{
                  item.source_system_name
                }}</span></span
              >
            </td>
            <td>{{ item.catalog ?? '—' }}</td>
            <td>{{ item.kind === 'catalog' ? 'All schemas' : item.name }}</td>
            <td>
              <MarketplaceStatusBadge
                :label="kindLabel(item.kind)"
                :tone="item.kind === 'database' ? 'info' : 'success'"
              />
            </td>
            <td class="metadata-numeric">{{ item.child_count.toLocaleString() }}</td>
          </tr>
        </tbody>
      </MarketplaceTableSurface>
      <TechnicalMetadataPagination
        :offset="offset"
        :count="rows.length"
        :total="total"
        :page-size="MOVE_ASSET_PAGE_SIZE"
        :loading="moving"
        singular="item"
        plural="items"
        @page="offset = ($event - 1) * MOVE_ASSET_PAGE_SIZE"
      />
    </div>
    <p class="asset-moves__hint">
      <Info aria-hidden="true" />Selecting a catalog includes its schemas and all assets below them.
      Shared child assets are counted once.
    </p>
    <MarketplaceConfirmationDialog
      v-if="dialogOpen && review"
      :open="true"
      title="Move assets"
      :message="`Move ${selected.size} selected ${selected.size === 1 ? 'item' : 'items'} and all ${additionalChildCount.toLocaleString()} child assets to another source system.`"
      confirm-label="Move assets"
      :confirm-disabled="validating || !checkedMove?.valid"
      @decide="decide"
    >
      <button
        class="asset-moves__close"
        type="button"
        aria-label="Close move dialog"
        @click="decide(false)"
      >
        <X aria-hidden="true" />
      </button>
      <section class="asset-moves__summary" aria-labelledby="move-selected-title">
        <h3 id="move-selected-title">Selected items</h3>
        <ul>
          <li v-for="item in selectedItems" :key="item.id">
            <EntityIconBadge entity-type="source_system" size="small" />
            <div>
              <strong>{{ item.name }}</strong
              ><span>{{ item.source_system_name }} · {{ kindLabel(item.kind) }}</span>
            </div>
          </li>
        </ul>
      </section>
      <AppSelect
        id="move-destination"
        v-model="destination"
        label="Destination source system"
        searchable
        :options="[]"
        :remote-search="destinations"
        placeholder="Select a source system"
        search-placeholder="Search source systems…"
      />
      <section
        v-if="validationError || checkedMove?.conflicts.length"
        class="asset-moves__validation-error"
        role="alert"
      >
        <strong>Validation failed</strong>
        <ul v-if="checkedMove?.conflicts.length">
          <li v-for="(conflict, index) in checkedMove.conflicts" :key="index">
            {{ conflict.message }}
          </li>
        </ul>
        <p v-else>{{ validationError }}</p>
        <p>Choose another source system or resolve the conflicting names, then validate again.</p>
      </section>
      <p v-else-if="checkedMove?.valid" class="asset-moves__validation-success" role="status">
        Validation passed. No conflicting catalog, schema or database names found.
      </p>
      <p class="asset-moves__information">
        <Info aria-hidden="true" />Selected assets and all children will be reassigned. Asset IDs,
        metadata and catalogue links are preserved.
      </p>
      <p class="asset-moves__scan-note">
        Review source scan mappings before the next scan to avoid rediscovering moved assets.
      </p>
      <template #actions>
        <button
          type="button"
          class="button button-secondary asset-moves__validate"
          :disabled="!destination || validating"
          @click="validateDestination"
        >
          {{ validating ? 'Validating…' : 'Validate' }}
        </button>
      </template>
    </MarketplaceConfirmationDialog>
  </section>
</template>

<style scoped src="../technical_metadata/technical-metadata-management.css"></style>
<style scoped>
/* Validation feedback keeps the conflicting names next to the destination decision. */
.asset-moves__validation-error,
.asset-moves__validation-success {
  margin-top: var(--space-4);
  padding: var(--space-3);
  border: var(--border-width) solid;
  border-radius: var(--radius-md);
  font-size: var(--font-size-caption);
}
.asset-moves__validation-error {
  color: var(--status-danger);
  background: var(--status-danger-bg);
  border-color: var(--status-danger);
}
.asset-moves__validation-error ul {
  max-height: calc(var(--space-10) * 2);
  overflow-y: auto;
  margin-block: var(--space-2);
  padding-inline-start: var(--space-5);
}
.asset-moves__validation-error p {
  margin: var(--space-2) 0 0;
}
.asset-moves__validation-success {
  color: var(--status-success);
  background: var(--status-success-bg);
  border-color: var(--status-success);
}
/* The close control shares the native dialog's cancellation path and keyboard focus restoration. */
.asset-moves__close {
  position: absolute;
  inset-block-start: var(--space-4);
  inset-inline-end: var(--space-4);
  display: grid;
  place-items: center;
  width: var(--form-select-height);
  height: var(--form-select-height);
  padding: 0;
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--fg-secondary);
}
.asset-moves__close:hover {
  background: var(--bg-subtle);
}
.asset-moves__close svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
/* Selection and review reuse the shared surfaces and orange action roles without changing the hero. */
.asset-moves__selection {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin: 0 var(--space-5) var(--space-4);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  font-size: var(--font-size-caption);
}
.asset-moves__clear {
  border: 0;
  background: transparent;
  color: var(--link-color);
  text-decoration: underline;
  font: inherit;
}
.asset-moves__move {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
.asset-moves__move svg,
.asset-moves__hint svg,
.asset-moves__information svg {
  width: var(--space-4);
  height: var(--space-4);
  flex-shrink: 0;
}
.asset-moves__selected {
  background: var(--bg-subtle);
}
.asset-moves__checkbox-column {
  width: var(--space-8);
}
.asset-moves__type-column,
.asset-moves__count-column {
  width: calc(var(--space-7) * 3);
}
.asset-moves__hint,
.asset-moves__notice {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: var(--space-4) var(--space-5);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.asset-moves__notice {
  color: var(--status-success);
}
.asset-moves__summary {
  padding: var(--space-4);
  margin-block: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.asset-moves__summary h3 {
  margin: 0 0 var(--space-3);
  font-size: var(--font-size-body);
}
.asset-moves__summary ul {
  list-style: none;
  padding: 0;
  margin: 0;
  max-height: calc(var(--space-10) * 5);
  overflow-y: auto;
}
.asset-moves__summary li {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding-block: var(--space-2);
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.asset-moves__summary li:last-child {
  border-bottom: 0;
}
.asset-moves__summary li div {
  min-width: 0;
  overflow-wrap: anywhere;
}
.asset-moves__summary li div > span {
  display: block;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.asset-moves__information {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  margin-top: var(--space-5);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--status-info-bg);
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
}
.asset-moves__scan-note {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
@media (width <= 600px) {
  .asset-moves__selection {
    align-items: flex-start;
  }
  .asset-moves__move {
    width: 100%;
    margin-left: 0;
    justify-content: center;
  }
}
</style>

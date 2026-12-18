<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, useId, watch } from 'vue';
import { useAssetSelection } from '../../composables/useAssetSelection';
import { CheckCircle2, Folder, Search, X } from '@lucide/vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import RetryNotice from '../shared/RetryNotice.vue';
import { listAssetTypes, type AssetType } from '../../services/assets';
import { sourceTypeLabel } from '../../services/sourceSystems';
import type { ProductAssetSource } from '../../services/generated/product_asset_source';
import {
  listAvailableDataProductAssets,
  type AvailableDataProductAsset,
  type DataFormat,
} from '../../services/dataProductAssets';

const props = defineProps<{
  productId?: number;
  dataFormat?: DataFormat;
  domainId?: number | null;
  domainName?: string;
  excludedIds: number[];
  motivation?: string;
  busy?: boolean;
  error?: string;
  completed?: boolean;
  publicationRequired?: boolean;
  canPublish?: boolean;
  selectionOnly?: boolean;
}>();
const emit = defineEmits<{
  close: [];
  add: [assets: AvailableDataProductAsset[], motivation: string];
  publish: [];
  restart: [];
}>();
const id = useId();
const unstructured = computed(() => props.dataFormat === 'unstructured');
const step = ref(0);
const headings = ['1. Find assets', '2. Review selection', '3. Provide motivation'];
const heading = ref<HTMLElement>();
const { selected, isSelected, toggleSelection } = useAssetSelection<AvailableDataProductAsset>();
const motivation = ref(props.motivation ?? '');
const types = ref<AssetType[]>([]);
const systems = ref<ProductAssetSource[]>([]);
const sourceLabels = computed(
  () => new Map(systems.value.map((source) => [source.id, sourceTypeLabel(source.source_type)])),
);
const filters = reactive({ search: '', assetTypeId: '', sourceSystemId: '', availableOnly: false });
const results = ref<AvailableDataProductAsset[]>([]);
const total = ref(0);
const offset = ref(0);
const limit = 10;
const loading = ref(true);
const searchError = ref('');
const optionsLoaded = ref(false);
// Match the table type ID even when its catalogue label has been renamed.
const visibleResults = computed(() =>
  results.value.filter(
    (asset) =>
      (unstructured.value || types.value.some((type) => type.id === asset.asset_type_id)) &&
      !props.excludedIds.includes(asset.id),
  ),
);
let sequence = 0;
let controller: AbortController | undefined;
let timer: ReturnType<typeof setTimeout> | undefined;

function unavailable(asset: AvailableDataProductAsset) {
  // The eligibility response, not a second family/version policy in Vue, decides availability.
  return asset.membership_allowed === false;
}
function toggle(asset: AvailableDataProductAsset) {
  if (unavailable(asset)) return;
  toggleSelection(asset);
}
function physicalPath(asset: AvailableDataProductAsset) {
  // Canonical locators carry namespace segments independently of the visible asset name.
  if (asset.bundle_location)
    return (
      asset.bundle_location.join(' › ') +
      (asset.bundle_location.length === 3 ? ' (volume root)' : '')
    );
  const locator = asset.external_qualified_name;
  if (!locator || locator === asset.name) return '';
  const parts = /^[\w+.-]+:\/\/[^/]+\/(.+)$/.exec(locator)?.[1]?.split('/');
  if (!parts) return locator;
  try {
    return parts.map((segment) => decodeURIComponent(segment)).join(' › ');
  } catch {
    return locator;
  }
}
async function search() {
  const current = ++sequence;
  controller?.abort();
  const request = new AbortController();
  controller = request;
  const timeout = setTimeout(() => request.abort(), 15000);
  loading.value = true;
  searchError.value = '';
  try {
    if (!optionsLoaded.value && !unstructured.value) {
      const assetTypes = await listAssetTypes(false);
      if (current !== sequence) return;
      types.value = assetTypes.items.filter((type) => type.code === 'table');
    }
    const page = await listAvailableDataProductAssets(
      props.productId,
      {
        dataFormat: props.dataFormat,
        domainId: props.productId === undefined ? (props.domainId ?? undefined) : undefined,
        search: filters.search,
        assetTypeId: filters.assetTypeId ? Number(filters.assetTypeId) : undefined,
        sourceSystemId: filters.sourceSystemId ? Number(filters.sourceSystemId) : undefined,
        includeSources: !optionsLoaded.value,
        availableOnly: filters.availableOnly,
        offset: offset.value,
        limit,
      },
      request.signal,
    );
    if (current !== sequence) return;
    if (!optionsLoaded.value) {
      systems.value = page.sources ?? [];
      optionsLoaded.value = true;
    }
    results.value = page.items;
    total.value = page.total;
  } catch {
    if (current === sequence)
      searchError.value = 'Data assets could not be searched. Please try again.';
  } finally {
    clearTimeout(timeout);
    if (current === sequence) loading.value = false;
  }
}
function scheduleSearch(reset = true) {
  ++sequence;
  controller?.abort();
  if (timer) clearTimeout(timer);
  if (reset) offset.value = 0;
  loading.value = true;
  timer = setTimeout(() => void search(), 250);
}
async function go(next: number) {
  step.value = next;
  await nextTick();
  heading.value?.focus();
}
function restart() {
  emit('restart');
  selected.value = [];
  motivation.value = props.motivation ?? '';
  void go(0);
  void search();
}
watch(filters, () => scheduleSearch(), { flush: 'sync' });
watch(
  () => props.completed,
  async (completed) => {
    if (completed) {
      await nextTick();
      heading.value?.focus();
    }
  },
);
onMounted(search);
onBeforeUnmount(() => {
  ++sequence;
  controller?.abort();
  if (timer) clearTimeout(timer);
});
</script>

<template>
  <Teleport to="body">
    <MarketplaceDialog
      class="asset-dialog"
      :class="{
        'asset-dialog--find': step === 0 && !completed,
        'asset-dialog--review': step === 1 && !completed,
      }"
      title="Add data assets"
      wide
      :busy="busy"
      @close="emit('close')"
    >
      <template v-if="!completed">
        <ol class="asset-stepper" aria-label="Add data assets progress">
          <li
            v-for="(label, index) in ['Find assets', 'Review', 'Provide motivation']"
            :key="label"
            :aria-current="step === index ? 'step' : undefined"
            :class="{ 'is-current': step === index, 'is-complete': step > index }"
          >
            <span>{{ index + 1 }}</span
            >{{ label
            }}<template v-if="index === 1 && selected.length"> ({{ selected.length }})</template>
          </li>
        </ol>
        <h3 v-if="step !== 0" ref="heading" tabindex="-1" class="asset-step-heading">
          {{ headings[step] }}
        </h3>
        <template v-if="step === 0">
          <p ref="heading" tabindex="-1">
            Select assets from {{ domainName ? `the ${domainName} domain` : 'this data domain' }}.
          </p>
          <label class="asset-search">
            <Search aria-hidden="true" />
            <input
              v-model="filters.search"
              type="search"
              aria-label="Search data assets"
              :placeholder="
                unstructured
                  ? 'Search directory, volume, schema, or catalog…'
                  : 'Search table, schema, or catalog…'
              "
              autofocus
            />
          </label>
          <div class="asset-filters">
            <select
              v-model="filters.sourceSystemId"
              aria-label="Filter by source system"
              :disabled="!systems.length"
            >
              <option value="">
                {{ systems.length ? 'All domain sources' : 'No domain sources' }}
              </option>
              <option v-for="system in systems" :key="system.id" :value="String(system.id)">
                {{ system.name }} · {{ sourceLabels.get(system.id) }}
              </option>
            </select>
            <select
              v-if="!unstructured"
              v-model="filters.assetTypeId"
              aria-label="Filter by asset type"
            >
              <option value="">All asset types</option>
              <option v-for="type in types" :key="type.id" :value="String(type.id)">
                {{ type.name }}
              </option>
            </select>
            <label class="asset-available-filter">
              <input v-model="filters.availableOnly" type="checkbox" />
              Available only
            </label>
          </div>
          <p class="asset-filter-help">
            <template v-if="unstructured"
              >Only knowledge bundles containing index.md and okf-validation.json are shown.
            </template>
            Assets assigned to another product family cannot be selected.
          </p>
          <RetryNotice v-if="searchError" :message="searchError" @retry="search" />
          <p v-else-if="loading" role="status">Searching data assets...</p>
          <div v-else-if="!visibleResults.length" class="asset-empty">
            <strong>No matching assets found.</strong>
            <p>Try another search term or adjust the filters.</p>
          </div>
          <template v-else>
            <p class="asset-result-count" role="status">
              {{ total }} {{ total === 1 ? 'asset' : 'assets' }}
            </p>
            <div class="asset-results">
              <div class="asset-result-header" aria-hidden="true">
                <span>Asset</span><span>Source system</span><span>Type</span
                ><span>Availability</span>
              </div>
              <ul class="asset-choices asset-result-choices">
                <li v-for="asset in visibleResults" :key="asset.id">
                  <label
                    :class="{
                      'is-selected': isSelected(asset.id),
                      'is-unavailable': unavailable(asset),
                    }"
                  >
                    <input
                      type="checkbox"
                      :aria-label="asset.display_name || asset.name"
                      :checked="isSelected(asset.id)"
                      :disabled="unavailable(asset)"
                      :aria-describedby="
                        unavailable(asset) ? `${id}-unavailable-${asset.id}` : undefined
                      "
                      @change="toggle(asset)"
                    />
                    <span class="asset-choice-name">
                      <strong
                        ><Folder v-if="unstructured" :size="14" aria-hidden="true" />{{
                          asset.display_name || asset.name
                        }}</strong
                      >
                      <small v-if="physicalPath(asset)">{{ physicalPath(asset) }}</small>
                    </span>
                    <span class="asset-result-source">
                      <strong>{{ asset.source_system_name || '—' }}</strong>
                      <small v-if="asset.source_system_id != null">{{
                        sourceLabels.get(asset.source_system_id)
                      }}</small>
                    </span>
                    <span class="asset-result-type">{{
                      unstructured ? 'OKF bundle' : asset.asset_type_name
                    }}</span>
                    <span class="asset-result-status" :id="`${id}-unavailable-${asset.id}`">
                      {{ unavailable(asset) ? 'Assigned elsewhere' : 'Available' }}
                    </span>
                  </label>
                </li>
              </ul>
            </div>
          </template>
          <nav v-if="total > limit" class="asset-pagination" aria-label="Asset search pages">
            <button
              type="button"
              class="button button-secondary"
              :disabled="offset === 0 || loading"
              @click="
                offset -= limit;
                scheduleSearch(false);
              "
            >
              Previous
            </button>
            <span>{{ offset + 1 }}–{{ Math.min(offset + limit, total) }} of {{ total }}</span>
            <button
              type="button"
              class="button button-secondary"
              :disabled="offset + limit >= total || loading"
              @click="
                offset += limit;
                scheduleSearch(false);
              "
            >
              Next page
            </button>
          </nav>
        </template>
        <template v-else-if="step === 1">
          <p v-if="unstructured">
            All files and subdirectories within each selected knowledge bundle are included.
            Validation evidence has not been assessed.
          </p>
          <p>Review the assets you want to add.</p>
          <ul class="asset-choices asset-review-choices">
            <li v-for="asset in selected" :key="asset.id" class="asset-review-row">
              <span class="asset-choice-name">
                <strong
                  ><Folder v-if="unstructured" :size="14" aria-hidden="true" />{{
                    asset.display_name || asset.name
                  }}</strong
                >
                <small v-if="physicalPath(asset)">{{ physicalPath(asset) }}</small>
              </span>
              <span class="asset-result-source">
                <strong>{{ asset.source_system_name || '—' }}</strong>
                <small v-if="asset.source_system_id != null">
                  {{ sourceLabels.get(asset.source_system_id) }}
                </small>
              </span>
              <span class="asset-result-type">{{
                unstructured ? 'OKF bundle' : asset.asset_type_name
              }}</span>
              <button
                type="button"
                class="tag-icon-button"
                :aria-label="`Remove ${asset.display_name || asset.name} from selection`"
                @click="toggle(asset)"
              >
                <X aria-hidden="true" />
              </button>
            </li>
          </ul>
        </template>
        <template v-else>
          <label :for="`${id}-motivation`"><strong>Why are you adding these assets?</strong></label>
          <p :id="`${id}-help`">
            Provide a short motivation for including these assets in a new release. This helps other
            users understand the change.
          </p>
          <textarea
            :id="`${id}-motivation`"
            v-model="motivation"
            rows="5"
            maxlength="500"
            required
            :disabled="busy"
            :aria-describedby="`${id}-help ${id}-counter`"
            placeholder="e.g. Needed for new reporting use case, extension of existing domain..."
          />
          <span :id="`${id}-counter`" class="asset-counter">{{ motivation.length }} / 500</span>
        </template>
      </template>
      <section v-else class="asset-confirmation">
        <CheckCircle2 aria-hidden="true" />
        <h3 ref="heading" tabindex="-1">Assets added</h3>
        <p>
          {{ selected.length }} {{ selected.length === 1 ? 'asset has' : 'assets have' }} been added
          to
          {{
            publicationRequired ? 'the pending changes for this data product' : 'this data product'
          }}.
        </p>
        <p>They will be included when you publish a new release.</p>
      </section>
      <p v-if="props.error" class="tag-error" role="alert">{{ props.error }}</p>
      <template #footer>
        <template v-if="completed">
          <button type="button" class="button button-secondary" @click="restart">
            Add more assets
          </button>
          <button
            v-if="selectionOnly"
            type="button"
            class="button button-primary"
            @click="emit('close')"
          >
            Continue
          </button>
          <button
            v-else
            type="button"
            class="button button-primary"
            :disabled="!canPublish"
            @click="emit('publish')"
          >
            Go to publish
          </button>
        </template>
        <template v-else>
          <span class="asset-selection-count" role="status"
            >{{ selected.length }} {{ selected.length === 1 ? 'asset' : 'assets' }} selected</span
          >
          <button
            type="button"
            class="button button-secondary"
            :disabled="busy"
            @click="step === 0 ? emit('close') : go(step - 1)"
          >
            {{ step === 0 ? 'Cancel' : 'Back' }}
          </button>
          <button
            v-if="step < 2"
            type="button"
            class="button button-primary"
            :disabled="!selected.length"
            @click="go(step + 1)"
          >
            Next
          </button>
          <button
            v-else
            type="button"
            class="button button-primary"
            :disabled="busy || !selected.length || !motivation.trim()"
            @click="emit('add', selected, motivation.trim())"
          >
            {{ busy ? 'Adding assets...' : 'Add assets' }}
          </button>
        </template>
      </template>
    </MarketplaceDialog>
  </Teleport>
</template>

<style scoped>
.asset-dialog[open] {
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.asset-dialog :deep(.tag-dialog__heading),
.asset-dialog :deep(.tag-dialog__footer) {
  flex-shrink: 0;
}
.asset-dialog--find,
.asset-dialog--review {
  max-width: calc(var(--tag-management-width) + 2 * var(--space-9));
}
.asset-dialog--find :deep(.tag-dialog__heading),
.asset-dialog--find :deep(.tag-dialog__footer) {
  padding-block: var(--space-2);
}
.asset-dialog--find :deep(.tag-dialog__body) {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding-bottom: var(--space-2);
}
.asset-dialog--find :deep(.tag-dialog__body > :not(.asset-results)) {
  flex-shrink: 0;
}
.asset-dialog--find .asset-stepper {
  padding-bottom: var(--space-1);
}
.asset-dialog--find .asset-stepper li > span {
  width: var(--space-5);
  height: var(--space-5);
}
.asset-stepper {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-4);
  margin: 0;
  padding: 0 0 var(--space-4);
  border-bottom: var(--border-width) solid var(--border-subtle);
  list-style: none;
}
.asset-stepper li {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.asset-stepper li > span {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: var(--space-6);
  height: var(--space-6);
  border-radius: var(--radius-pill);
  background: var(--bg-canvas);
}
.asset-stepper .is-current {
  color: var(--fg-heading);
  font-weight: 600;
}
.asset-stepper .is-current > span {
  background: var(--action-bg);
  color: var(--action-text);
}
.asset-stepper .is-complete > span {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.asset-step-heading,
.asset-confirmation h3 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.asset-search {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: 0 var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.asset-search svg {
  width: var(--space-5);
  flex-shrink: 0;
  color: var(--fg-muted);
}
.asset-search input {
  width: 100%;
  min-width: 0;
  border: 0;
  padding: var(--space-1) 0;
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
}
.asset-search:focus-within {
  outline: var(--border-width) solid var(--focus-ring);
}
.asset-search input:focus-visible {
  outline: 0;
}
.asset-filters {
  display: grid;
  grid-template-columns: minmax(0, 1.5fr) minmax(0, 1fr) auto;
  gap: var(--space-2);
  align-items: center;
}
.asset-filters select,
textarea {
  min-width: 0;
  width: 100%;
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
}
.asset-filters select {
  padding: var(--space-1) var(--space-2);
  font-size: var(--font-size-small);
}
.asset-available-filter {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.asset-available-filter input {
  accent-color: var(--action-bg);
}
.asset-filter-help,
.asset-result-count {
  font-size: var(--font-size-caption);
}
.asset-result-count {
  color: var(--fg-heading);
  font-weight: 600;
}
.asset-results {
  min-height: 0;
  overflow: auto;
}
.asset-result-header,
.asset-result-choices li > label {
  display: grid;
  grid-template-columns: auto minmax(0, 3fr) minmax(0, 1.65fr) minmax(0, 0.75fr) minmax(0, 1.1fr);
  gap: var(--space-2);
  align-items: center;
  padding: var(--space-1) var(--space-2);
}
.asset-result-header {
  position: sticky;
  top: 0;
  z-index: 1;
  background: var(--bg-canvas);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-weight: 600;
}
.asset-result-header::before {
  width: 1rem;
  content: '';
}
.asset-result-choices input {
  margin: 0;
  width: 1rem;
}
.asset-result-choices li > label {
  font-size: var(--font-size-small);
  padding-block: calc(var(--space-1) / 2);
}
.asset-result-source,
.asset-result-type,
.asset-result-status {
  min-width: 0;
  color: var(--fg-secondary);
  overflow-wrap: anywhere;
}
.asset-result-status {
  font-size: var(--font-size-caption);
}
.asset-result-status::before {
  display: inline-block;
  width: var(--space-1);
  height: var(--space-1);
  margin-right: var(--space-1);
  border-radius: var(--radius-pill);
  background: var(--status-success);
  vertical-align: middle;
  content: '';
}
.is-unavailable .asset-result-status::before {
  background: var(--fg-muted);
}
.asset-result-source small {
  display: block;
}
.asset-choices .asset-choice-name,
.asset-result-source {
  line-height: 1.2;
}
.asset-result-choices small,
.asset-review-choices small {
  font-size: var(--font-size-caption);
}
textarea {
  box-sizing: border-box;
  resize: vertical;
}
.asset-choices {
  padding: 0;
  margin: 0;
  list-style: none;
}
.asset-choices li {
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.asset-review-row {
  display: grid;
  grid-template-columns: minmax(0, 3fr) minmax(0, 1.65fr) minmax(0, 0.75fr) auto;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2);
  font-size: var(--font-size-small);
}
.asset-choices label {
  cursor: pointer;
}
.asset-choices .is-selected {
  background: var(--status-info-bg);
}
.asset-choices .is-unavailable {
  background: var(--bg-canvas);
  color: var(--fg-muted);
  cursor: not-allowed;
}
.is-unavailable .asset-choice-name,
.is-unavailable .asset-choice-name small {
  color: var(--fg-muted);
}
.asset-choices input {
  accent-color: var(--action-bg);
}
.asset-choice-name {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
  color: var(--fg-heading);
}
.asset-choice-name small {
  display: block;
  color: var(--fg-secondary);
}
.asset-pagination {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  font-size: var(--font-size-caption);
}
.asset-pagination .button {
  min-height: var(--space-6);
  padding: var(--space-1) var(--space-2);
}
.asset-selection-count {
  margin-right: auto;
  align-self: center;
  font-size: var(--font-size-caption);
  color: var(--fg-secondary);
}
.asset-counter {
  text-align: right;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.asset-empty {
  padding: var(--space-6);
  text-align: center;
}
.asset-confirmation {
  display: grid;
  justify-items: center;
  gap: var(--space-4);
  padding: var(--space-6) 0;
  text-align: center;
}
.asset-confirmation > svg {
  width: var(--space-9);
  height: var(--space-9);
  color: var(--status-success);
}
@media (max-width: 600px) {
  .asset-filters {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .asset-result-header {
    display: none;
  }
  .asset-result-choices li > label {
    grid-template-columns: auto minmax(0, 1fr) minmax(0, 0.8fr);
    gap: var(--space-1) var(--space-2);
  }
  .asset-result-type {
    grid-column: 2;
  }
  .asset-result-status {
    grid-column: 3;
  }
  .asset-stepper {
    gap: var(--space-2);
  }
  .asset-review-row {
    grid-template-columns: minmax(0, 1fr) minmax(0, 0.8fr) auto;
  }
  .asset-review-row .asset-result-type {
    grid-column: 1;
  }
  .asset-review-row .tag-icon-button {
    grid-column: 3;
    grid-row: 1 / span 2;
  }
}
</style>

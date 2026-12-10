<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import { computed, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue';
import { Info } from '@lucide/vue';
import { confirmAction } from '../../composables/useActionConfirmation';
import { ApiError } from '../../services/auth';
import {
  linkDataProductAsset,
  okfBundlePath,
  type DataFormat,
  listDataProductAssets,
  unlinkDataProductAsset,
  type AvailableDataProductAsset,
  type DataProductAsset,
} from '../../services/dataProductAssets';
import type { DataProductAssetPage } from '../../services/generated/data_product_asset_page';
import TechnicalAssetTypeIcon from '../shared/TechnicalAssetTypeIcon.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import RetryNotice from '../shared/RetryNotice.vue';
import AddDataAssetsDialog from './AddDataAssetsDialog.vue';

const props = defineProps<{
  productId?: number;
  dataFormat?: DataFormat;
  domainId?: number | null;
  domainName?: string;
  domainChangePending?: boolean;
  formatChangePending?: boolean;
  selection?: number[];
  newMajor?: boolean;
  canPublish?: boolean;
  pendingAssets?: AvailableDataProductAsset[];
  motivation?: string;
  creation?: boolean;
}>();
const emit = defineEmits<{
  linkedTotal: [total: number | null];
  'update:selection': [ids: number[]];
  stage: [assets: AvailableDataProductAsset[], motivation: string];
  publish: [];
}>();
const id = useId();
const policy = ref<DataProductAssetPage>();
const linked = ref<DataProductAsset[]>([]);
const loading = ref(true);
const error = ref('');
const offset = ref(0);
const pageSize = 10;
const open = ref(false);
const busy = ref(false);
const addError = ref('');
const completed = ref(false);
const localPending = ref<AvailableDataProductAsset[]>([]);
let generation = 0;
const pending = computed(() =>
  props.selection
    ? [...(props.pendingAssets ?? []), ...localPending.value].filter((item) =>
        props.selection?.includes(item.id),
      )
    : (props.pendingAssets ?? []),
);
const pinned = computed(
  () => props.productId !== undefined && !props.newMajor && policy.value?.removal_allowed !== true,
);
const excludedIds = computed(() => [
  ...linked.value.map((item) => item.asset.id),
  ...pending.value.map((item) => item.id),
  ...(props.selection ?? []),
]);

async function load() {
  const current = ++generation;
  loading.value = true;
  error.value = '';
  if (props.productId === undefined) {
    // Independent creation has no memberships to read or mutate before its atomic save.
    policy.value = undefined;
    linked.value = [];
    loading.value = false;
    emit('linkedTotal', 0);
    return;
  }
  try {
    const page = await listDataProductAssets(props.productId, {
      offset: offset.value,
      limit: pageSize,
    });
    if (current !== generation) return;
    policy.value = page;
    linked.value = page.items;
    emit('linkedTotal', page.total);
  } catch {
    if (current === generation) {
      error.value = 'Data assets could not be loaded. Please try again.';
      emit('linkedTotal', null);
    }
  } finally {
    if (current === generation) loading.value = false;
  }
}
function start() {
  completed.value = false;
  addError.value = '';
  open.value = true;
}
async function add(assets: AvailableDataProductAsset[], motivation: string) {
  if (!(await contributions.check())) return;
  if (busy.value) return;
  busy.value = true;
  addError.value = '';
  try {
    if (props.selection) {
      localPending.value = [...localPending.value, ...assets];
      emit('update:selection', [
        ...new Set([...props.selection, ...assets.map((item) => item.id)]),
      ]);
      emit('stage', [], motivation);
    } else if (policy.value?.publication_required) {
      // Published membership stays untouched until the parent hands these additions to validation.
      emit('stage', [...pending.value, ...assets], motivation);
    } else if (props.productId !== undefined) {
      // Draft membership keeps its existing API semantics; remember successful rows if a later row fails.
      for (const asset of assets) {
        if (!localPending.value.some((item) => item.id === asset.id)) {
          await linkDataProductAsset(props.productId, asset.id);
          localPending.value.push(asset);
        }
      }
      emit('stage', [], motivation);
      await load();
      if (error.value) throw new Error('Membership refresh failed');
      localPending.value = [];
    }
    completed.value = true;
  } catch (caught) {
    const partial =
      !props.selection && !policy.value?.publication_required && localPending.value.length;
    if (partial) {
      emit('stage', [], motivation);
      await load();
    }
    addError.value =
      caught instanceof ApiError
        ? `${caught.message}${partial ? ' Successful additions are retained; retry to add the remaining assets.' : ''}`
        : 'Assets could not all be added or refreshed. Successful additions are retained; retry to continue.';
  } finally {
    busy.value = false;
  }
}
async function remove(item: DataProductAsset) {
  if (!(await contributions.check())) return;
  if (busy.value || pinned.value) return;
  if (props.selection) {
    const selected = props.selection;
    emit(
      'update:selection',
      selected.includes(item.asset.id)
        ? selected.filter((value) => value !== item.asset.id)
        : [...selected, item.asset.id],
    );
    return;
  }
  if (props.productId === undefined) return;
  if (
    !(await confirmAction(
      `Remove ${item.asset.display_name || item.asset.name} from this major version only? The data asset and memberships in other major versions will not be deleted.`,
      'Remove link',
    ))
  )
    return;
  busy.value = true;
  try {
    await unlinkDataProductAsset(props.productId, item.asset.id);
    if (linked.value.length === 1 && offset.value) offset.value -= pageSize;
    await load();
  } catch (caught) {
    error.value =
      caught instanceof ApiError
        ? caught.message
        : 'Data asset could not be removed. Please try again.';
  } finally {
    busy.value = false;
  }
}
function removePending(assetId: number) {
  const remaining = pending.value.filter((item) => item.id !== assetId);
  if (props.selection) {
    localPending.value = remaining;
    emit(
      'update:selection',
      props.selection.filter((value) => value !== assetId),
    );
  } else emit('stage', remaining, props.motivation ?? '');
}
function publish() {
  open.value = false;
  emit('publish');
}
watch(
  () => props.productId,
  () => {
    offset.value = 0;
    void load();
  },
);
watch(
  () => props.domainId,
  () => {
    // A new governing domain discards the previous picker session and its local staged rows.
    open.value = false;
    localPending.value = [];
    completed.value = false;
  },
);
onMounted(load);
onBeforeUnmount(() => {
  ++generation;
});
const contributions = useContributionAccess(
  'data_product',
  () => ({ resourceId: props.productId, domainId: props.domainId || undefined }),
  'contribute',
);
</script>

<template>
  <section
    class="asset-manager"
    :class="{ 'asset-manager--creation': creation }"
    :aria-labelledby="`${id}-title`"
    :aria-busy="loading"
  >
    <header class="asset-manager__header">
      <div>
        <h2 :id="`${id}-title`" class="asset-manager__title">
          {{ creation ? '3. Data assets' : 'Data assets' }}
        </h2>
        <p>
          {{
            dataFormat === 'unstructured'
              ? 'Review linked OKF bundles and add bundles from this data product’s data domain.'
              : 'Review linked data assets and add tables from this data product’s data domain.'
          }}
        </p>
      </div>
      <button
        type="button"
        class="button button-primary"
        v-if="contributions.allowed.value"
        :disabled="
          loading ||
          !!error ||
          domainChangePending ||
          formatChangePending ||
          (productId === undefined && !domainId) ||
          (!selection && policy?.publication_required && !canPublish)
        "
        @click="start"
      >
        <MarketplaceIcon name="plus" />Add data assets
      </button>
    </header>
    <p v-if="formatChangePending">Save the data format change before adding data assets.</p>
    <p v-else-if="domainChangePending">Save the data domain change before adding data assets.</p>
    <!-- Creation has no linked assets until a Data Domain can supply choices. -->
    <p
      v-else-if="creation && productId === undefined && !domainId"
      class="asset-manager__prerequisite"
    >
      <Info aria-hidden="true" />Select a data domain before adding data assets.
    </p>
    <p v-else-if="productId === undefined && !domainId">
      Select a data domain before adding data assets.
    </p>
    <p v-if="loading" role="status">Loading data assets...</p>
    <RetryNotice v-else-if="error" :message="error" @retry="load" />
    <template v-else-if="!creation || productId !== undefined || domainId">
      <section class="asset-manager__linked" :aria-labelledby="`${id}-linked`">
        <h3 :id="`${id}-linked`" class="asset-manager__summary">
          Linked assets ({{ policy?.total ?? 0 }})<span
            v-if="pending.length"
            class="asset-manager__pending"
          >
            {{ creation ? '' : '· ' }}{{ pending.length }} pending</span
          >
        </h3>
        <p v-if="!linked.length && !pending.length" class="asset-manager__empty">
          No data assets linked yet.
        </p>
        <div v-else class="asset-manager__table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">Asset</th>
                <th scope="col">Type</th>
                <th scope="col">Source system</th>
                <th scope="col">Status</th>
                <th scope="col">Actions</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in linked" :key="item.id">
                <td>
                  <span class="asset-manager__identity"
                    ><TechnicalAssetTypeIcon :type="item.asset_type_name" /><strong>{{
                      item.asset.display_name || item.asset.name
                    }}</strong></span
                  >
                  <small v-if="dataFormat === 'unstructured'">{{
                    okfBundlePath(item.asset.external_qualified_name)
                  }}</small>
                </td>
                <td>{{ dataFormat === 'unstructured' ? 'OKF bundle' : item.asset_type_name }}</td>
                <td>{{ item.source_system_name || '—' }}</td>
                <td>
                  <span
                    class="asset-status"
                    :title="pinned ? (policy?.removal_blocked_reason ?? undefined) : undefined"
                    >{{ pinned ? 'Pinned' : 'Linked' }}</span
                  >
                </td>
                <td>
                  <span
                    v-if="pinned || !contributions.allowed.value"
                    class="asset-manager__readonly"
                    >Read-only</span
                  >
                  <button
                    v-else
                    type="button"
                    class="button button-secondary"
                    :disabled="busy"
                    :aria-pressed="selection ? selection.includes(item.asset.id) : undefined"
                    @click="remove(item)"
                  >
                    {{
                      selection
                        ? selection.includes(item.asset.id)
                          ? 'Exclude'
                          : 'Include'
                        : 'Remove'
                    }}
                  </button>
                </td>
              </tr>
              <tr v-for="asset in pending" :key="`pending-${asset.id}`">
                <td>
                  <span class="asset-manager__identity"
                    ><TechnicalAssetTypeIcon :type="asset.asset_type_name" /><strong>{{
                      asset.display_name || asset.name
                    }}</strong></span
                  >
                  <small v-if="dataFormat === 'unstructured'">{{
                    okfBundlePath(asset.external_qualified_name)
                  }}</small>
                </td>
                <td>{{ dataFormat === 'unstructured' ? 'OKF bundle' : asset.asset_type_name }}</td>
                <td>{{ asset.source_system_name || '—' }}</td>
                <td><span class="asset-status asset-status--pending">Pending</span></td>
                <td>
                  <button
                    type="button"
                    class="button button-secondary"
                    :disabled="busy"
                    :aria-label="`Remove ${asset.display_name || asset.name} from pending selection`"
                    @click="removePending(asset.id)"
                  >
                    Remove
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <nav
          v-if="(policy?.total ?? 0) > pageSize"
          class="asset-manager__pagination"
          aria-label="Linked data assets pages"
        >
          <button
            type="button"
            class="button button-secondary"
            :disabled="!offset || busy"
            @click="
              offset -= pageSize;
              load();
            "
          >
            Previous
          </button>
          <span
            >{{ offset + 1 }}–{{ Math.min(offset + pageSize, policy?.total ?? 0) }} of
            {{ policy?.total }}</span
          >
          <button
            type="button"
            class="button button-secondary"
            :disabled="offset + pageSize >= (policy?.total ?? 0) || busy"
            @click="
              offset += pageSize;
              load();
            "
          >
            Next
          </button>
        </nav>
        <div v-if="$slots.information" class="asset-manager__information">
          <Info aria-hidden="true" />
          <slot name="information" />
        </div>
      </section>
      <p v-if="pinned" class="asset-manager__policy">
        <Info aria-hidden="true" />{{ policy?.removal_blocked_reason }}
      </p>
      <aside v-if="!selection && policy?.publication_required" class="asset-manager__publication">
        <div>
          <strong>Changes are published via a release</strong>
          <p>
            Published assets stay pinned. Add assets and provide a motivation, then validate and
            publish a new release.
          </p>
        </div>
        <button
          type="button"
          class="button button-secondary"
          :disabled="!canPublish || !contributions.allowed.value"
          @click="publish"
        >
          Publish new release
        </button>
      </aside>
    </template>
    <AddDataAssetsDialog
      v-if="open && !domainChangePending && !formatChangePending"
      :product-id="productId"
      :data-format="dataFormat"
      :domain-id="domainId"
      :domain-name="domainName"
      :excluded-ids="excludedIds"
      :motivation="motivation"
      :busy="busy"
      :error="addError"
      :completed="completed"
      :publication-required="policy?.publication_required || !!selection"
      :can-publish="!selection && canPublish && contributions.allowed.value"
      :selection-only="!!selection"
      @close="open = false"
      @restart="completed = false"
      @add="add"
      @publish="publish"
    />
  </section>
</template>

<style scoped>
.asset-manager {
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.asset-manager__header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-4);
  margin-bottom: var(--space-5);
}
.asset-manager__header .asset-manager__title {
  margin: 0 0 var(--space-2);
  color: var(--fg-heading);
  font-size: var(--font-size-section-title);
}
.asset-manager p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.asset-manager__summary {
  margin: 0;
  padding-bottom: var(--space-3);
  border-bottom: calc(var(--border-width) * 2) solid var(--border-default);
  font-size: var(--font-size-small);
  color: var(--fg-heading);
}
.asset-manager__pending {
  color: var(--status-warning);
}
.asset-manager__table-wrap {
  overflow-x: auto;
}
.asset-manager table {
  width: 100%;
  border-collapse: collapse;
  text-align: left;
  font-size: var(--font-size-small);
}
.asset-manager th {
  color: var(--fg-secondary);
  font-weight: 500;
  background: var(--bg-canvas);
}
.asset-manager th,
.asset-manager td {
  padding: var(--space-3);
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.asset-manager__identity {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  min-width: 0;
  overflow-wrap: anywhere;
  color: var(--fg-heading);
}
.asset-status {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--status-info-bg);
  color: var(--status-info);
  font-size: var(--font-size-caption);
}
.asset-status--pending {
  background: var(--status-warning-bg);
  color: var(--status-warning);
}
.asset-manager__readonly {
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.asset-manager__empty {
  padding: var(--space-6);
  text-align: center;
}
.asset-manager__policy {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding-top: var(--space-4);
}
.asset-manager__policy svg {
  flex-shrink: 0;
  width: var(--space-4);
  height: var(--space-4);
}
.asset-manager__publication {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-4);
  margin-top: var(--space-5);
  padding: var(--space-4);
  background: var(--bg-canvas);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.asset-manager__publication strong {
  display: block;
  margin-bottom: var(--space-2);
  color: var(--fg-heading);
  font-size: var(--font-size-small);
}
.asset-manager__pagination {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding-top: var(--space-3);
  font-size: var(--font-size-caption);
}
/* Creation keeps staged memberships within the continuous form, not a second outer card. */
.asset-manager--creation {
  min-width: 0;
  padding: 0;
  border: 0;
  border-radius: 0;
}
.asset-manager--creation .asset-manager__header {
  flex-wrap: nowrap;
  align-items: center;
  margin-bottom: var(--space-3);
}
.asset-manager__prerequisite {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-canvas);
}
.asset-manager__prerequisite svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  flex-shrink: 0;
}
.asset-manager--creation .asset-manager__header > div {
  min-width: 0;
}
.asset-manager--creation .asset-manager__header .asset-manager__title {
  margin-bottom: var(--space-1);
  font-size: var(--font-size-card-title);
  line-height: var(--line-height-heading);
}
.asset-manager--creation .asset-manager__header > button {
  flex-shrink: 0;
}
.asset-manager--creation .asset-manager__linked {
  overflow: hidden;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.asset-manager--creation .asset-manager__summary {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-4);
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.asset-manager--creation .asset-manager__pending {
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--status-warning-bg);
  color: var(--status-warning);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
}
.asset-manager--creation th,
.asset-manager--creation td {
  padding: var(--space-2) var(--space-3);
  vertical-align: middle;
}
.asset-manager--creation td {
  color: var(--fg-secondary);
  overflow-wrap: anywhere;
}
.asset-manager--creation td:first-child {
  width: 36%;
}
.asset-manager--creation td:nth-child(3) {
  width: 24%;
}
.asset-manager--creation td:nth-child(2),
.asset-manager--creation td:nth-child(4),
.asset-manager--creation td:last-child {
  white-space: nowrap;
}
.asset-manager--creation .asset-manager__identity {
  gap: var(--space-2);
}
/* Preserve the shared glyph mapping; only this form uses a uniform blue asset identity. */
.asset-manager--creation :deep(.technical-asset-icon) {
  background: var(--status-info-bg);
  color: var(--status-info);
}
.asset-manager--creation .asset-manager__pagination {
  padding: var(--space-3);
}
.asset-manager--creation .asset-manager__information {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-4);
  background: var(--status-info-bg);
  color: var(--status-info);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
.asset-manager__information > svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  flex-shrink: 0;
}
@media (max-width: 700px) {
  .asset-manager--creation .asset-manager__header {
    flex-direction: column;
    align-items: flex-start;
  }
}
@media (max-width: 600px) {
  .asset-manager {
    padding: var(--space-3);
  }
  .asset-manager table,
  .asset-manager tbody {
    display: block;
  }
  .asset-manager thead {
    display: none;
  }
  .asset-manager tr {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--space-2);
    padding: var(--space-3) 0;
    border-bottom: var(--border-width) solid var(--border-subtle);
  }
  .asset-manager td {
    padding: 0;
    border: 0;
  }
  .asset-manager td:first-child {
    width: 100%;
  }
  .asset-manager td:last-child {
    margin-left: auto;
  }
  .asset-manager--creation {
    padding: 0;
  }
  .asset-manager--creation tr {
    padding: var(--space-3);
  }
  .asset-manager--creation td,
  .asset-manager--creation td:nth-child(3) {
    width: auto;
    padding: 0;
  }
  .asset-manager--creation td:first-child {
    width: 100%;
  }
}
</style>

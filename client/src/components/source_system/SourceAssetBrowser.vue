<script setup lang="ts">
import { usePersistentViewState } from '../../composables/usePersistentViewState';
import DescriptionPreview from '../shared/DescriptionPreview.vue';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { ChevronRight, Database, Search, Table2 } from '@lucide/vue';
import AssetTypeIcon from '../asset/AssetTypeIcon.vue';
import AppSelect from '../shared/AppSelect.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import { listSourceAssets } from '../../services/sourceSystems';
import type { SourceAssetRead } from '../../services/generated/source_asset_read';
import type { SourceContainerRead } from '../../services/generated/source_container_read';

const props = withDefaults(
  defineProps<{
    systemId: number;
    kind:
      | 'asset'
      | 'catalog'
      | 'database'
      | 'table'
      | 'view'
      | 'column'
      | 'schema'
      | 'collection'
      | 'field'
      | 'volume'
      | 'directory'
      | 'file';
    datasetType?: 'table' | 'collection';
    manuallyMaintained?: boolean;
    fieldType?: 'column' | 'field';
    stateKey?: string;
    containerId?: number;
    containers?: SourceContainerRead[];
    refreshKey?: number;
    selectedId?: number;
    autoSelect?: boolean;
  }>(),
  {
    datasetType: 'table',
    fieldType: 'column',
    containers: () => [],
    refreshKey: 0,
    autoSelect: false,
    stateKey: undefined,
    containerId: undefined,
    selectedId: undefined,
  },
);
const emit = defineEmits<{ select: [asset: SourceAssetRead]; clear: [] }>();
const rows = ref<SourceAssetRead[]>([]);
const total = ref(0);
const offset = ref(0);
const loading = ref(true);
const error = ref('');
const search = ref('');
const query = ref('');
const type = ref('');
const container = ref('');
const pageSize = 8;
let controller: AbortController | undefined;
let debounce: ReturnType<typeof setTimeout> | undefined;
// Storage rows share a catalogue scope but have no relational row or column counts.
const storageLabels = { volume: 'volume', directory: 'folder', file: 'file' } as const;
const storageLabel = computed(() =>
  props.kind === 'volume' || props.kind === 'directory' || props.kind === 'file'
    ? storageLabels[props.kind]
    : null,
);
const isStorageContainer = computed(() => props.kind === 'volume' || props.kind === 'directory');
const plural = computed(() => {
  if (storageLabel.value) return `${storageLabel.value}s`;
  return props.kind === 'collection'
    ? 'collections and views'
    : props.kind === 'field'
      ? 'fields'
      : props.kind === 'asset'
        ? 'assets'
        : props.kind === 'catalog'
          ? 'catalogs'
          : props.kind === 'database'
            ? 'databases'
            : props.kind === 'schema'
              ? 'schemas'
              : props.kind === 'column'
                ? 'columns'
                : props.kind === 'view' || type.value === 'view'
                  ? 'views'
                  : type.value === 'table'
                    ? 'tables'
                    : 'tables and views';
});
// Catalog roots share container counts without a schema filter.
const isContainer = computed(() => ['catalog', 'database', 'schema'].includes(props.kind));
const isTable = computed(() => ['table', 'view', 'collection'].includes(props.kind));
const isNavigableAsset = computed(() =>
  props.kind === 'catalog'
    ? !props.autoSelect
    : !!storageLabel.value ||
      ['asset', 'table', 'view', 'column', 'collection', 'field'].includes(props.kind),
);
// Catalog and Schema names open their Asset page; catalog rows select local contents independently.
const hasAssetNameLink = computed(
  () => isNavigableAsset.value || ['catalog', 'schema'].includes(props.kind),
);
const columnCount = computed(() => {
  if (props.kind === 'catalog') return 8;
  if (storageLabel.value) return isStorageContainer.value ? 7 : 5;
  return isContainer.value || ['asset', 'column', 'field'].includes(props.kind) ? 7 : 6;
});
// Only the catalog master list selects its contents when the row is clicked.
const selectsCatalogContents = computed(() => props.kind === 'catalog' && props.autoSelect);
function selectCatalogRow(event: MouseEvent, asset: SourceAssetRead) {
  // Links and embedded controls keep their own action without also switching the selected catalog.
  if (!selectsCatalogContents.value) return;
  if (
    event.target instanceof Element &&
    event.target.closest('a, button, input, select, textarea, details')
  )
    return;
  emit('select', asset);
}
const containerLabel = computed(() =>
  props.kind === 'schema' ||
  props.containers.some((item) => ['schema', 'catalog'].includes(item.asset_type_code)) ||
  rows.value.some((item) => item.schema_name)
    ? 'Schema'
    : 'Database',
);
const filters = computed(() => [
  { value: '', label: 'Database / schema (All)' },
  ...props.containers.map((item) => ({
    value: String(item.id),
    label: `${item.name} (${item.asset_type_code})`,
  })),
]);
function date(value: string | null) {
  return value
    ? new Date(`${value}${/Z|[+-]\d\d:\d\d$/.test(value) ? '' : 'Z'}`).toLocaleString('en-GB', {
        dateStyle: 'medium',
        timeStyle: 'short',
      })
    : '—';
}
function requiredLabel(asset: SourceAssetRead): string {
  // Document presence requirements come from declared evidence, independently of relational nullability.
  const owner = asset.metadata_json?._source_sync;
  const properties =
    owner && typeof owner === 'object' && !Array.isArray(owner) ? owner.properties : null;
  const declared =
    properties && typeof properties === 'object' && !Array.isArray(properties)
      ? properties.declared
      : null;
  const value =
    declared && typeof declared === 'object' && !Array.isArray(declared) ? declared.required : null;
  return value === true ? 'Required' : value === false ? 'Optional' : 'Unknown';
}
async function load() {
  controller?.abort();
  const active = new AbortController();
  controller = active;
  loading.value = true;
  error.value = '';
  try {
    const result = await listSourceAssets(
      props.systemId,
      {
        types:
          props.kind === 'asset'
            ? undefined
            : ['table', 'collection'].includes(props.kind)
              ? type.value
                ? [type.value]
                : [props.datasetType, 'view']
              : [props.kind],
        containerId: props.containerId ?? (container.value ? Number(container.value) : undefined),
        search: query.value,
        offset: offset.value,
        limit: pageSize,
      },
      active.signal,
    );
    if (active.signal.aborted) return;
    rows.value = result.items;
    total.value = result.total;
    if (props.autoSelect) {
      const selected = result.items.find((item) => item.id === props.selectedId) ?? result.items[0];
      if (selected) emit('select', selected);
      else emit('clear');
    }
  } catch {
    if (!active.signal.aborted) error.value = `Unable to load ${plural.value}. Please retry.`;
  } finally {
    if (!active.signal.aborted) loading.value = false;
  }
}
// Technical sub-browsers share a route but retain independent kind/container controls.
const browseRoute = window.location.hash.slice(1).split('?')[0];
// An expanded overview retains existing bookmarked search controls.
const browseKey = props.stateKey ?? `asset_${props.kind}_${props.containerId ?? 0}`;
if (/^admin\/technical-metadata\/source-systems\/\d+/.test(browseRoute)) {
  usePersistentViewState(
    browseRoute,
    {
      [`${browseKey}_q`]: search,
      [`${browseKey}_type`]: type,
      [`${browseKey}_container`]: container,
      [`${browseKey}_offset`]: offset,
    },
    { [`${browseKey}_offset`]: { step: pageSize } },
  );
  query.value = search.value.trim();
}
watch(search, (value) => {
  clearTimeout(debounce);
  debounce = setTimeout(() => {
    query.value = value.trim();
  }, 250);
});
watch(
  [query, type, container, () => props.kind, () => props.containerId, () => props.systemId],
  () => {
    offset.value = 0;
    void load();
  },
);
watch(
  () => props.refreshKey,
  () => void load(),
);
void load();
onBeforeUnmount(() => {
  controller?.abort();
  clearTimeout(debounce);
});
function page(value: number) {
  offset.value = (value - 1) * pageSize;
  void load();
}
</script>

<template>
  <div class="source-asset-browser" :aria-busy="loading">
    <div class="source-browser-toolbar">
      <label class="source-search">
        <Search aria-hidden="true" :size="17" />
        <input
          v-model="search"
          type="search"
          :aria-label="`Search ${plural}`"
          :placeholder="`Search ${plural}...`"
        />
      </label>
      <AppSelect
        v-if="kind === 'table'"
        :id="`source-type-${containerId ?? 'all'}`"
        v-model="type"
        label="Filter by type"
        size="compact"
        label-hidden
        :options="[
          { value: '', label: 'Type (All)' },
          { value: 'table', label: 'Table' },
          { value: 'view', label: 'View' },
        ]"
      />
      <AppSelect
        v-if="!containerId && !isContainer && containers.length"
        :id="`source-container-${kind}`"
        v-model="container"
        :label="`Filter by ${containerLabel.toLowerCase()}`"
        size="compact"
        label-hidden
        searchable
        :options="filters"
      />
    </div>
    <p v-if="error" role="alert" class="source-error">
      {{ error }} <button type="button" class="source-text-button" @click="load">Retry</button>
    </p>
    <MarketplaceTableSurface :label="`${plural} metadata`" compact>
      <thead>
        <tr>
          <th scope="col">
            {{
              kind === 'database'
                ? 'Name'
                : ['column', 'field'].includes(kind)
                  ? kind === 'field'
                    ? 'Field'
                    : 'Column'
                  : 'Name'
            }}
          </th>
          <th v-if="kind === 'asset'" scope="col">Type</th>
          <!-- Catalogs and schemas expose their persisted containment counts. -->
          <template v-if="isContainer">
            <th scope="col">Description</th>
            <th v-if="kind === 'catalog'" scope="col">Schemas</th>
            <th scope="col">{{ datasetType === 'collection' ? 'Collections' : 'Tables' }}</th>
            <th scope="col">Views</th>
            <th scope="col">{{ fieldType === 'field' ? 'Fields' : 'Columns' }}</th>
            <th scope="col">Last scanned</th>
          </template>
          <template v-else-if="['column', 'field'].includes(kind)">
            <th scope="col">
              {{ datasetType === 'collection' ? 'Collection / view' : 'Table / view' }}
            </th>
            <th scope="col">{{ containerLabel }}</th>
            <th scope="col">Data type</th>
            <th scope="col">{{ kind === 'field' ? 'Required by validator' : 'Nullable' }}</th>
            <th scope="col">Description</th>
          </template>
          <template v-else-if="storageLabel">
            <th scope="col">Schema</th>
            <th scope="col">Description</th>
            <template v-if="isStorageContainer">
              <th scope="col">Folders</th>
              <th scope="col">Files</th>
            </template>
            <th scope="col">Last scanned</th>
          </template>
          <template v-else>
            <th scope="col">
              {{ containerLabel }}
            </th>
            <th scope="col">Rows</th>
            <th scope="col">{{ fieldType === 'field' ? 'Fields' : 'Columns' }}</th>
            <th scope="col">Description</th>
          </template>
          <th scope="col">
            <span class="sr-only">Details</span>
          </th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="asset in rows"
          :key="asset.id"
          :class="{
            'source-selected-row': selectedId === asset.id,
            'source-catalog-selectable': selectsCatalogContents,
          }"
          :aria-selected="selectsCatalogContents ? selectedId === asset.id : undefined"
          @click="selectCatalogRow($event, asset)"
        >
          <td>
            <a v-if="hasAssetNameLink" class="source-entity-link" :href="`#assets/${asset.id}`">
              <AssetTypeIcon :code="asset.asset_type_code" />
              {{ asset.name }}
            </a>
            <button v-else type="button" class="source-entity-link" @click="emit('select', asset)">
              <component :is="isContainer ? Database : Table2" :size="17" aria-hidden="true" />
              {{ asset.name }}
            </button>
            <span v-if="asset.status !== 'active'" class="source-muted">{{ asset.status }}</span>
          </td>
          <td v-if="kind === 'asset'">
            {{ asset.asset_type_code.charAt(0).toUpperCase() + asset.asset_type_code.slice(1) }}
          </td>
          <template v-if="isContainer">
            <td class="source-asset-description">
              <DescriptionPreview :text="asset.description" />
            </td>
            <td v-if="kind === 'catalog'">{{ asset.descendant_counts?.schema ?? 0 }}</td>
            <td>{{ asset.descendant_counts?.[datasetType] ?? 0 }}</td>
            <td>{{ asset.descendant_counts?.view ?? 0 }}</td>
            <td>{{ asset.descendant_counts?.[fieldType] ?? 0 }}</td>
            <td>{{ date(asset.last_seen_at) }}</td>
          </template>
          <template v-else-if="['column', 'field'].includes(kind)">
            <td>{{ asset.table_name || '—' }}</td>
            <td>{{ asset.schema_name || asset.database_name || '—' }}</td>
            <td>{{ asset.attributes?.native_type ?? asset.attributes?.data_type ?? '—' }}</td>
            <td>
              {{
                kind === 'field'
                  ? requiredLabel(asset)
                  : asset.attributes?.nullable === true
                    ? 'Yes'
                    : asset.attributes?.nullable === false
                      ? 'No'
                      : '—'
              }}
            </td>
            <td class="source-asset-description">
              <DescriptionPreview :text="asset.description" />
            </td>
          </template>
          <template v-else-if="storageLabel">
            <td>{{ asset.schema_name || '—' }}</td>
            <td class="source-asset-description">
              <DescriptionPreview :text="asset.description" />
            </td>
            <template v-if="isStorageContainer">
              <td>{{ asset.descendant_counts?.directory ?? 0 }}</td>
              <td>{{ asset.descendant_counts?.file ?? 0 }}</td>
            </template>
            <td>{{ date(asset.last_seen_at) }}</td>
          </template>
          <template v-else>
            <td>{{ asset.schema_name || asset.database_name || '—' }}</td>
            <td>
              <span v-if="asset.attributes?.row_count != null"
                >{{ asset.row_count_estimated ? '≈ ' : ''
                }}{{ Number(asset.attributes.row_count).toLocaleString()
                }}<span v-if="asset.row_count_estimated" class="sr-only">
                  estimated rows</span
                ></span
              ><span v-else>—</span>
            </td>
            <td>{{ asset.descendant_counts?.[fieldType] ?? 0 }}</td>
            <td class="source-asset-description">
              <DescriptionPreview :text="asset.description" />
            </td>
          </template>
          <td>
            <a
              v-if="isNavigableAsset && !storageLabel"
              class="source-icon-button"
              :href="`#assets/${asset.id}`"
              :aria-label="`View ${asset.name}`"
            >
              <ChevronRight :size="16" aria-hidden="true" />
            </a>
            <button
              v-else
              type="button"
              class="source-icon-button"
              :aria-label="`View ${asset.name}`"
              @click="emit('select', asset)"
            >
              <ChevronRight :size="16" aria-hidden="true" />
            </button>
          </td>
        </tr>
        <tr v-if="loading && !rows.length">
          <td :colspan="columnCount">
            <div class="source-skeleton" role="status">Loading {{ plural }}...</div>
          </td>
        </tr>
        <tr v-else-if="!rows.length">
          <td :colspan="columnCount" class="source-empty">
            {{
              query || type || container
                ? 'No matching metadata. Try another search or filter.'
                : manuallyMaintained
                  ? `No ${plural} added yet.`
                  : `No ${plural} discovered yet.`
            }}
          </td>
        </tr>
      </tbody>
    </MarketplaceTableSurface>
    <TechnicalMetadataPagination
      v-if="!isContainer || total > pageSize || offset > 0"
      :offset="offset"
      :count="rows.length"
      :total="total"
      :page-size="pageSize"
      :singular="storageLabel ?? kind"
      :plural="plural"
      :loading="loading"
      @page="page"
    />
    <p v-if="isTable && rows.some((item) => item.row_count_estimated)" class="source-muted">
      ≈ Estimated rows reported by the source, not an exact count.
    </p>
  </div>
</template>

<style scoped>
/* The row selects catalog contents; the name and chevron retain their independent actions. */
.source-catalog-selectable {
  cursor: pointer;
}
/* Only the visible Asset name is a navigation target; unused cell space selects local contents. */
.source-catalog-selectable .source-entity-link {
  display: inline-flex;
  max-width: 100%;
}
.source-catalog-selectable:hover {
  background: var(--bg-hover);
}

.source-asset-description {
  width: 35%;
  min-width: 16rem;
  max-width: 28rem;
}
</style>

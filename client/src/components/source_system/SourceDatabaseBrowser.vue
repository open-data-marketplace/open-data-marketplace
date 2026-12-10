<script setup lang="ts">
import { usePersistentViewState } from '../../composables/usePersistentViewState';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import { computed, ref } from 'vue';
import { Database, ExternalLink, RefreshCw } from '@lucide/vue';
import SourceAssetBrowser from './SourceAssetBrowser.vue';
import SourceAssetDetails from './SourceAssetDetails.vue';
import type { SourceAssetRead } from '../../services/generated/source_asset_read';
import type { SourceContainerRead } from '../../services/generated/source_container_read';
const props = defineProps<{
  systemId: number;
  refreshKey: number;
  containers: SourceContainerRead[];
  containerType?: 'catalog' | 'database' | 'schema';
  datasetType?: 'table' | 'collection';
  fieldType?: 'column' | 'field';
}>();
const emit = defineEmits<{ refresh: [] }>();
const containerType = computed(() => props.containerType ?? 'database');
const containerLabel = computed(() =>
  containerType.value === 'catalog'
    ? 'Catalogs'
    : containerType.value === 'schema'
      ? 'Schemas'
      : 'Databases',
);
const singularContainerLabel = containerType;
// Storage tabs use catalog descendants and keep the same asset type when bookmarked.
const storageTabs = [
  { key: 'volumes', label: 'Volumes', kind: 'volume' },
  { key: 'folders', label: 'Folders', kind: 'directory' },
  { key: 'files', label: 'Files', kind: 'file' },
] as const;
const defaultTab = computed(() => (containerType.value === 'catalog' ? 'schemas' : 'tables'));
const selected = ref<SourceAssetRead | null>(null);
const tab = ref<string>(defaultTab.value);
const details = ref<number | null>(null);
const selectedId = ref<number | null>(null);
const browseRoute = window.location.hash.slice(1).split('?')[0];
const browseKey = `browser_${containerType.value}`;
if (/^admin\/technical-metadata\/source-systems\/\d+/.test(browseRoute))
  usePersistentViewState(
    browseRoute,
    {
      [`${browseKey}_selected`]: selectedId,
      [`${browseKey}_tab`]: tab,
      [`${browseKey}_details`]: details,
    },
    {
      [`${browseKey}_tab`]: {
        values: [
          'tables',
          'views',
          'schemas',
          'details',
          ...(containerType.value === 'catalog' ? storageTabs.map((item) => item.key) : []),
        ],
      },
    },
  );
const tabs = computed(() => [
  ...(containerType.value === 'catalog' ? [{ key: 'schemas', label: 'Schemas' }] : []),
  { key: 'tables', label: props.datasetType === 'collection' ? 'Collections' : 'Tables' },
  { key: 'views', label: 'Views' },
  ...(containerType.value === 'database' && selected.value?.descendant_counts?.schema
    ? [{ key: 'schemas', label: 'Schemas' }]
    : []),
  ...(containerType.value === 'catalog'
    ? storageTabs.map((item) => ({
        ...item,
        count: selected.value?.descendant_counts?.[item.kind] ?? 0,
      }))
    : []),
  { key: 'details', label: 'Details' },
]);
const browserKind = computed(() => {
  const storage = storageTabs.find((item) => item.key === tab.value);
  if (storage) return storage.kind;
  if (tab.value === 'views') return 'view';
  if (tab.value === 'schemas') return 'schema';
  return props.datasetType ?? 'table';
});

function selectTab(id: string) {
  // A row's inline details belong to the asset list that opened them.
  if (tab.value !== id) details.value = null;
  tab.value = id;
}
function select(asset: SourceAssetRead) {
  if ((selected.value?.id ?? selectedId.value) !== asset.id) {
    tab.value = defaultTab.value;
    details.value = null;
  }
  selectedId.value = asset.id;
  selected.value = asset;
}

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() =>
  tabs.value.map((item) => ({
    ...item,
    id: item.key,
    controlId: `source-browser-${item.key}-tab`,
    panelId: `source-browser-${item.key}-panel`,
  })),
);
</script>

<template>
  <section class="source-card source-database-browser">
    <header class="source-card-heading">
      <div>
        <h2>{{ containerLabel }}</h2>
        <p>{{ containerLabel }} discovered in this source system.</p>
      </div>
      <button
        type="button"
        class="source-icon-button"
        aria-label="Refresh source-system data"
        @click="emit('refresh')"
      >
        <RefreshCw :size="17" />
      </button>
    </header>
    <SourceAssetBrowser
      :dataset-type="props.datasetType"
      :field-type="props.fieldType"
      :system-id="systemId"
      :kind="containerType"
      :refresh-key="refreshKey"
      :selected-id="selectedId ?? undefined"
      auto-select
      @select="select"
      @clear="selected = null"
    />
    <section
      v-if="selected"
      class="source-selected-database"
      :aria-label="`Selected ${singularContainerLabel}`"
    >
      <header class="source-card-heading">
        <div class="source-entity-heading">
          <Database :size="24" aria-hidden="true" />
          <div>
            <h3>{{ selected.name }}</h3>
            <p>{{ selected.description || '—' }}</p>
          </div>
        </div>
        <button
          type="button"
          class="button button-secondary secondary-button"
          @click="selectTab('details')"
        >
          <ExternalLink :size="14" aria-hidden="true" /> View details
        </button>
      </header>
      <MarketplacePageNavigation
        scope="section"
        class="source-tabs source-nested-tabs"
        :aria-label="`${singularContainerLabel.charAt(0).toUpperCase()}${singularContainerLabel.slice(1)} contents`"
        :items="pageNavigationItems"
        :active-id="tab"
        mode="tabs"
        @select="selectTab"
      />
      <div
        :id="`source-browser-${tab}-panel`"
        role="tabpanel"
        :aria-labelledby="`source-browser-${tab}-tab`"
      >
        <SourceAssetDetails
          v-if="tab === 'details'"
          :asset-id="selected.id"
          @close="tab = defaultTab"
        />
        <SourceAssetBrowser
          :dataset-type="props.datasetType"
          :field-type="props.fieldType"
          v-else
          :key="`${selected.id}-${tab}`"
          :system-id="systemId"
          :container-id="selected.id"
          :containers="props.containers"
          :kind="browserKind"
          :refresh-key="refreshKey"
          @select="details = $event.id"
        />
        <SourceAssetDetails
          v-if="details && tab !== 'details'"
          :asset-id="details"
          @close="details = null"
        />
      </div>
    </section>
  </section>
</template>

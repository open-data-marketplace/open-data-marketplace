<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { anonymousVisitor } from '../../services/accessState';
import MarketplacePage from '../shared/MarketplacePage.vue';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import { lazyComponent } from '../shared/lazyComponent';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';

export type TechnicalMetadataTab =
  | 'source-systems'
  | 'move-assets'
  | 'scan-queue'
  | 'metamodel-overview'
  | 'asset-types'
  | 'relationship-types'
  | 'attribute-definitions';

// Load each page or advanced panel only when navigation makes it visible.
const MetamodelOverviewPage = lazyComponent(() => import('./MetamodelOverviewPage.vue'));
const AssetTypesAdminPage = lazyComponent(() => import('./AssetTypesAdminPage.vue'));
const SourceSystemsOverview = lazyComponent(
  () => import('../source_system/SourceSystemsOverview.vue'),
);
const SourceAssetMoves = lazyComponent(() => import('../source_system/SourceAssetMoves.vue'));
const SourceScanQueue = lazyComponent(() => import('../source_system/SourceScanQueue.vue'));
const SourceSystemDetail = lazyComponent(() => import('../source_system/SourceSystemDetail.vue'));
const RelationshipTypesAdminPage = lazyComponent(() => import('./RelationshipTypesAdminPage.vue'));
const AttributeDefinitionsAdminPage = lazyComponent(
  () => import('./AttributeDefinitionsAdminPage.vue'),
);

const props = defineProps<{
  activeTab: TechnicalMetadataTab;
  sourceSystemsOnly?: boolean;
  managedSources?: boolean;
  canDeleteSourceSystems?: boolean;
  canMoveAssets?: boolean;
  sourceSystemId?: number;
  sourceDetailTab?: string;
  creatingSource?: boolean;
}>();
const emit = defineEmits<{ navigate: [route: string] }>();
const connectionName = ref<string | null>(null);

const tabs: Array<{ id: TechnicalMetadataTab; label: string }> = [
  { id: 'source-systems', label: 'Source Systems' },
  { id: 'move-assets', label: 'Move assets' },
  { id: 'scan-queue', label: 'Scan queue' },
  { id: 'metamodel-overview', label: 'Metamodel Overview' },
  { id: 'asset-types', label: 'Asset Types' },
  { id: 'relationship-types', label: 'Relationship Types' },
  { id: 'attribute-definitions', label: 'Attribute Definitions' },
];

// Moving Assets requires an explicit grant from the signed-in administrator route.
const assetMovesAllowed = computed(
  () => props.canMoveAssets === true && !props.sourceSystemsOnly && !anonymousVisitor.value,
);

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() =>
  tabs
    .filter((item) => item.id !== 'move-assets' || assetMovesAllowed.value)
    .filter(
      (item) =>
        (!props.sourceSystemsOnly && !anonymousVisitor.value) || item.id === 'source-systems',
    )
    .map((item) => ({
      ...item,
      controlId: `technical-metadata-${item.id}`,
      href: `#admin/technical-metadata/${item.id}`,
    })),
);
// Keep the full banner for graph exploration and other metadata sections.
const metamodelView = ref<'graph' | 'table'>('graph');
const compactMetamodel = computed(
  () => props.activeTab === 'metamodel-overview' && metamodelView.value === 'table',
);
watch(
  () => props.activeTab,
  () => {
    metamodelView.value = 'graph';
  },
);
</script>

<template>
  <MarketplacePage
    as="section"
    class="technical-metadata-admin"
    aria-labelledby="technical-metadata-title"
    hero-family="source-system"
    :hero-inner-class="compactMetamodel ? 'technical-metadata-compact-hero' : undefined"
    background="image"
    :embedded="!!props.sourceSystemId"
    :hero-visible="!props.sourceSystemId"
    title-id="technical-metadata-title"
    :breadcrumb-route="`admin/technical-metadata/${activeTab}`"
    :breadcrumbs="
      props.creatingSource
        ? [
            { label: 'Source systems', to: 'admin/technical-metadata/source-systems' },
            { label: 'New source system', current: true },
          ]
        : []
    "
    ><template #header
      ><MarketplacePageHeader
        hero-family="source-system"
        embedded
        variant="banner"
        :entity-emphasis="props.creatingSource && connectionName ? 'detail' : undefined"
        :title="
          props.creatingSource
            ? 'Add new source system'
            : props.managedSources === false
              ? 'Source Systems'
              : 'Metadata Configuration'
        "
        :description="
          props.creatingSource
            ? connectionName
              ? `Configure the connection details for ${connectionName}.`
              : 'Register a source system in the catalogue.'
            : props.managedSources === false
              ? 'Browse source systems and their discovered technical metadata.'
              : 'Configure the technical metadata sources, asset types, relationships and attribute definitions used across the marketplace.'
        "
        title-id="technical-metadata-title"
    /></template>
    <template #navigation>
      <MarketplacePageNavigation
        v-if="!props.creatingSource && !props.sourceSystemId && props.managedSources !== false"
        scope="page"
        class="technical-metadata-tabs"
        aria-label="Metadata Configuration sections"
        :items="pageNavigationItems"
        :active-id="props.activeTab"
        mode="links"
        @select="
          (id, event) => {
            event.preventDefault();
            emit('navigate', `admin/technical-metadata/${id}`);
          }
        "
      />
    </template>
    <div
      class="technical-metadata-admin__container"
      :class="{
        'technical-metadata-admin__container--detail': props.sourceSystemId,
        'technical-metadata-admin__container--landing': !props.sourceSystemId,
      }"
    >
      <SourceSystemDetail
        v-if="props.sourceSystemId"
        :key="props.sourceSystemId"
        :system-id="props.sourceSystemId"
        :active-tab="props.sourceDetailTab"
        @navigate="emit('navigate', $event)"
      />
      <template v-else>
        <section
          class="technical-metadata-panel"
          :class="{ 'technical-metadata-panel--creating': props.creatingSource }"
          :aria-label="
            props.creatingSource
              ? 'Add new source system'
              : props.managedSources === false
                ? 'Source Systems catalogue'
                : 'Metadata Configuration administration'
          "
        >
          <MetamodelOverviewPage
            v-if="props.activeTab === 'metamodel-overview'"
            v-model:view="metamodelView"
          />
          <AssetTypesAdminPage v-else-if="props.activeTab === 'asset-types'" />
          <SourceSystemsOverview
            v-else-if="props.activeTab === 'source-systems'"
            :can-delete="props.canDeleteSourceSystems"
            :managed-sources="props.managedSources"
            :creating="props.creatingSource"
            @connection-change="connectionName = $event"
            @navigate="emit('navigate', $event)"
          />
          <SourceAssetMoves v-else-if="props.activeTab === 'move-assets' && assetMovesAllowed" />
          <div
            v-else-if="props.activeTab === 'move-assets'"
            class="technical-metadata-placeholder"
            role="alert"
          >
            <p>Only signed-in administrators can move assets.</p>
          </div>
          <SourceScanQueue
            v-else-if="props.activeTab === 'scan-queue'"
            @navigate="emit('navigate', $event)"
          />
          <RelationshipTypesAdminPage v-else-if="props.activeTab === 'relationship-types'" />
          <AttributeDefinitionsAdminPage v-else-if="props.activeTab === 'attribute-definitions'" />
        </section>
      </template></div
  ></MarketplacePage>
</template>

<style scoped>
.technical-metadata-admin {
  min-width: 0;
  padding-bottom: var(--space-9);
}
/* Shorten the table banner and keep its description beside the heading at desktop widths. */
.technical-metadata-admin :deep(.technical-metadata-compact-hero) {
  padding-block: var(--space-3);
}
.technical-metadata-admin :deep(.technical-metadata-compact-hero .marketplace-page-header) {
  min-height: 0;
}
.technical-metadata-admin :deep(.technical-metadata-compact-hero .page-header__title) {
  font-size: var(--font-size-section-heading);
}
@media (width >= 1024px) {
  .technical-metadata-admin :deep(.technical-metadata-compact-hero .domains-hero__copy) {
    align-self: center;
    display: flex;
    align-items: center;
    gap: var(--space-5);
  }
  .technical-metadata-admin :deep(.technical-metadata-compact-hero .page-header__description) {
    margin: 0;
    padding-inline-start: var(--space-5);
    border-inline-start: var(--border-width) solid var(--border-default);
    font-size: var(--font-size-caption);
  }
}
.technical-metadata-admin__container {
  min-width: 0;
  overflow-x: clip;
}
.technical-metadata-panel {
  min-width: 0;
  overflow: hidden;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.technical-metadata-panel--creating {
  overflow: visible;
  border: 0;
  background: transparent;
}

.technical-metadata-placeholder {
  min-height: 12rem;
  display: grid;
  place-items: center;
  padding: var(--space-6);
  color: var(--fg-secondary);
  text-align: center;
}
.technical-metadata-placeholder p {
  margin: 0;
}
</style>

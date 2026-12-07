<script setup lang="ts">
import MarketplacePage from '../shared/MarketplacePage.vue';
import { computed } from 'vue';
import { anonymousVisitor } from '../../services/accessState';
import { viewReturnRoute } from '../../composables/usePersistentViewState';
import type { LogicalDataModelBrowseContext } from '../../services/generated/logical_data_model_browse_context';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';

const props = defineProps<{
  modelId: number;
  model: Pick<
    LogicalDataModelBrowseContext,
    'name' | 'status' | 'entity_count' | 'attribute_count'
  > | null;
  active: 'entities' | 'diagram' | 'attributes' | 'explorer' | 'ai-mapper';
  titleId: string;
}>();
const breadcrumbs = computed(() => [
  {
    label: 'Logical Data Models',
    to: '#logical-data-models',
    entityType: 'logical_data_model' as const,
  },
  {
    label: props.model?.name ?? 'Logical Data Model',
    current: true,
    entityType: 'logical_data_model' as const,
  },
]);
const statusLabel = computed(() => {
  const status = props.model?.status;
  return status ? status[0].toUpperCase() + status.slice(1) : '';
});
// Preserve the selected Entity when moving from Attribute browsing into the Explorer.
const explorerQuery = computed(() => {
  const query = new URLSearchParams(window.location.hash.split('?')[1] ?? '');
  const selection = new URLSearchParams();
  const entity = query.get('entity');
  const attribute = query.get('attribute');
  if (entity) selection.set('entity', entity);
  if (props.active === 'explorer' && attribute) selection.set('attribute', attribute);
  return selection.size ? `?${selection}` : '';
});
const tabs = [
  { id: 'entities', label: 'Entities' },
  { id: 'diagram', label: 'Entity relationship diagram' },
  { id: 'attributes', label: 'Attributes' },
  { id: 'explorer', label: 'Data Explorer' },
  { id: 'ai-mapper', label: 'AI Mapper' },
] as const;

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = () =>
  tabs
    .filter((item) => item.id !== 'ai-mapper' || !anonymousVisitor.value)
    .map((item) => ({
      ...item,
      controlId: `logical-model-${item.id}`,
      href:
        item.id === 'explorer'
          ? `#logical-data-models/${props.modelId}/explorer${explorerQuery.value}`
          : item.id === 'attributes'
            ? `#logical-data-models/${props.modelId}/attributes`
            : viewReturnRoute(`#logical-data-models/${props.modelId}/${item.id}`),
    }));
</script>

<template>
  <!-- Model views share the catalogue hero and page navigation while retaining their own routes and filters. -->
  <MarketplacePage
    as="section"
    class="logical-model-workspace"
    :aria-labelledby="titleId"
    hero-family="logical-data-model"
    background="image"
    :title-id="titleId"
    :breadcrumbs="breadcrumbs"
    ><template #header
      ><MarketplacePageHeader
        hero-family="logical-data-model"
        embedded
        variant="banner"
        with-leading
        :title="model?.name ?? 'Logical Data Model'"
        :title-id="titleId"
        description="Explore entities, attributes and their relationships."
        :show-brand-statement="false"
      >
        <template #status>
          <div v-if="model" class="logical-model-workspace__metadata">
            <MarketplaceStatusBadge
              :label="statusLabel"
              :tone="model.status === 'published' ? 'success' : 'neutral'"
              with-indicator
            />
            <span class="logical-model-workspace__counts">
              {{ model.entity_count }} entities · {{ model.attribute_count }} attributes
            </span>
          </div>
        </template>
      </MarketplacePageHeader></template
    >
    <template #navigation
      ><MarketplacePageNavigation
        scope="page"
        class="logical-model-workspace__tabs"
        aria-label="Logical Data Model views"
        :items="pageNavigationItems()"
        :active-id="active"
        mode="links"
    /></template>
    <section class="logical-model-workspace__panel" aria-label="Logical Data Model workspace">
      <!-- Diagram tools belong to the selected content, below the shared model navigation. -->
      <div v-if="$slots.actions" class="logical-model-workspace__toolbar">
        <slot name="actions" />
      </div>
      <slot /></section
  ></MarketplacePage>
</template>

<style scoped>
.logical-model-workspace {
  min-width: 0;
}
.logical-model-workspace__metadata {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin-top: var(--space-3);
}
.logical-model-workspace__counts {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.logical-model-workspace__panel {
  min-width: 0;
  overflow: hidden;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.logical-model-workspace__toolbar {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  border-bottom: var(--border-width) solid var(--border-default);
}
</style>

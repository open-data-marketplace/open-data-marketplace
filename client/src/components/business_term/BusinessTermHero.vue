<script setup lang="ts">
import MarketplacePage from '../shared/MarketplacePage.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import { entityVisualTokens } from '../shared/entityVisuals';
import { computed } from 'vue';
import type { BusinessTerm } from '../../services/businessTerms';
import type { Glossary } from '../../services/glossaries';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import MarketplaceActionsMenu from '../shared/MarketplaceActionsMenu.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import type { BreadcrumbItem } from '../shared/breadcrumbRoutes';
import { Archive, ExternalLink, Flag, Pencil, RotateCcw, Trash2 } from '@lucide/vue';
import BusinessTermStatusBadge from './BusinessTermStatusBadge.vue';
import BusinessTermTabs, { type BusinessTermTab } from './BusinessTermTabs.vue';

const props = defineProps<{
  term: BusinessTerm | null;
  glossary: Glossary | null;
  loading: boolean;
  canEdit: boolean;
  canArchive?: boolean;
  canReport?: boolean;
  canCreateReference?: boolean;
  canRemoveReference?: boolean;
  removing?: boolean;
  archiving?: boolean;
  activeTab: BusinessTermTab;
  titleId: string;
  sidebarLabel: string;
  fullWidth?: boolean;
  conceptOverview?: boolean;
}>();
const emit = defineEmits<{
  edit: [termId: number];
  'toggle-archive': [];
  report: [];
  'create-reference': [];
  'remove-reference': [];
}>();

const isLayer = computed(() => !!props.term?.kind && props.term.kind !== 'business_term');
// Match the detail hero to the catalogue that owns this kind of concept.
const heroFamily = computed(() => (isLayer.value ? 'business-layer' : 'glossary'));
const isReference = computed(() => props.term?.referenced_business_concept_id != null);
const isStandardTerm = computed(() => props.term?.kind === 'business_term' && !isReference.value);
// Keep card spacing compact on the information-heavy overview.
const compactOverview = computed(
  () => props.activeTab === 'overview' && (isStandardTerm.value || props.conceptOverview),
);
// Keep the heading and publication status in the same position across Business layer tabs.
const inlineStatus = computed(() => isLayer.value || compactOverview.value);
const layerVisuals = entityVisualTokens('business_layer');
const kindLabel = computed(() =>
  props.term?.kind === 'business_object'
    ? 'Business Object'
    : props.term?.kind === 'business_attribute'
      ? 'Business Attribute'
      : 'Business Term',
);
const breadcrumbItems = computed<BreadcrumbItem[]>(() => {
  // Catalogue links use their destination icons while the term keeps its own concept identity.
  const entityType = props.term?.kind ?? 'business_term';
  return [
    { label: 'Home', href: '#discover' },
    {
      label: isLayer.value || isStandardTerm.value ? 'Business layer' : 'Glossaries',
      href: isLayer.value || isStandardTerm.value ? '#business-layer' : '#glossary',
    },
    ...(props.glossary
      ? [
          {
            label: props.glossary.name,
            href: isLayer.value
              ? `#business-layer/collections/${props.glossary.id}`
              : `#glossary/${props.glossary.id}`,
          },
        ]
      : []),
    ...(props.activeTab === 'relationships' && props.term
      ? [
          { label: props.term.name, href: `#business-terms/${props.term.id}`, entityType },
          { label: 'Relationships', entityType },
        ]
      : [{ label: props.term?.name ?? 'Business term', entityType }]),
  ];
});
</script>

<template>
  <MarketplacePage
    as="section"
    class="business-term-page"
    :class="{
      'business-term-page--compact-overview': compactOverview,
      'business-term-page--glossary': !isLayer,
      'business-term-page--concept-overview': conceptOverview,
    }"
    navigation-scope="main"
    :aria-labelledby="term ? titleId : undefined"
    :aria-busy="loading"
    :hero-family="heroFamily"
    :title-id="titleId"
    :breadcrumbs="breadcrumbItems"
    ><template #header
      ><MarketplacePageHeader
        :hero-family="heroFamily"
        embedded
        variant="banner"
        :eyebrow="kindLabel"
        :title="term?.name ?? (loading ? 'Loading business term...' : 'Business term unavailable')"
        :title-id="titleId"
        entity-emphasis="detail"
        :show-brand-statement="false"
      >
        <!-- Glossary terms use the same identity icon as the Glossary overview. -->
        <template v-if="isLayer" #leading>
          <EntityIcon
            class="entity-hero-icon"
            :entity-type="term?.kind ?? 'business_term'"
            size="xl"
            variant="soft"
            :style="{ color: layerVisuals.color, backgroundColor: layerVisuals.background }"
          />
        </template>
        <template v-if="inlineStatus && term" #title>
          <div class="business-term-title-row">
            <h1 :id="titleId" class="page-header__title">{{ term.name }}</h1>
            <div class="business-term-hero-badges">
              <BusinessTermStatusBadge :status="term.status" />
            </div>
          </div>
        </template>
        <template v-if="!inlineStatus || isReference" #metadata>
          <div v-if="term" class="business-term-hero-badges">
            <MarketplaceStatusBadge
              v-if="isReference"
              class="business-reference-badge"
              label="Imported reference"
              tone="info"
              title="This item is a virtual reference. Its authoritative business meaning is managed in another Collection."
              ><template #leading><ExternalLink aria-hidden="true" /></template
            ></MarketplaceStatusBadge>
            <BusinessTermStatusBadge v-if="!inlineStatus" :status="term.status" />
          </div>
        </template>
        <template #action>
          <MarketplaceActionsMenu
            v-if="
              term &&
              (isReference || activeTab === 'overview' || activeTab === 'explorer') &&
              (isReference || canArchive || canEdit || canReport || canCreateReference)
            "
            :key="term.id"
            label="Business term actions"
          >
            <a
              v-if="isReference"
              class="action-item"
              role="menuitem"
              :href="`#business-terms/${term.referenced_business_concept_id}`"
              ><ExternalLink aria-hidden="true" /><span>View original item</span></a
            >
            <button
              v-if="isReference && canRemoveReference"
              class="action-item business-reference-remove"
              role="menuitem"
              type="button"
              :disabled="removing"
              @click="emit('remove-reference')"
            >
              <Trash2 aria-hidden="true" /><span>Remove from this collection</span>
            </button>
            <button
              v-if="canCreateReference && isLayer && !isReference && !term.archived"
              class="action-item"
              role="menuitem"
              type="button"
              @click="emit('create-reference')"
            >
              <ExternalLink aria-hidden="true" /><span>Create virtual reference</span>
            </button>
            <button
              v-if="canArchive && !isReference"
              class="action-item business-term-archive-button"
              role="menuitem"
              type="button"
              :disabled="archiving"
              @click="emit('toggle-archive')"
            >
              <RotateCcw v-if="term.archived" aria-hidden="true" />
              <Archive v-else aria-hidden="true" />
              <span>{{ term.archived ? 'Restore' : 'Archive' }}</span>
            </button>
            <button
              v-if="canEdit && !isReference"
              class="action-item business-term-edit-button"
              role="menuitem"
              type="button"
              @click="emit('edit', term.id)"
            >
              <Pencil aria-hidden="true" /><span>Edit business term</span>
            </button>
            <button
              v-if="canReport"
              class="action-item"
              role="menuitem"
              type="button"
              data-testid="report-business-term-issue"
              @click="emit('report')"
            >
              <Flag aria-hidden="true" /><span>Report an issue</span>
            </button>
          </MarketplaceActionsMenu>
          <button
            v-else-if="term && canEdit && !isReference && activeTab !== 'overview'"
            class="marketplace-action-button business-term-edit-button"
            type="button"
            @click="emit('edit', term.id)"
          >
            <MarketplaceIcon name="pencil" />
            Edit business term
          </button>
        </template>
      </MarketplacePageHeader></template
    >
    <div class="business-term-page__content">
      <BusinessTermTabs v-if="term" :term-id="term.id" :active="activeTab" :kind="term.kind" />
      <MarketplaceDetailLayout :sidebar="fullWidth || !$slots.sidebar ? 'none' : 'compact'">
        <div>
          <slot />
        </div>
        <aside v-if="$slots.sidebar" class="business-term-page__sidebar" :aria-label="sidebarLabel">
          <slot name="sidebar" />
        </aside>
      </MarketplaceDetailLayout>
      <div v-if="$slots['after-details']" class="business-term-page__after-details">
        <slot name="after-details" />
      </div></div
  ></MarketplacePage>
</template>

<style scoped>
.business-term-page {
  --font-size-card-title: var(--font-size-body);

  padding-bottom: var(--space-9);
}
/* The shared frame positions breadcrumbs and headers; Glossary terms keep their title scale. */
.business-term-page--glossary {
  --font-size-page-title: var(--font-size-section-title);
}
.business-term-page--compact-overview {
  --layout-card-gap: var(--space-3);
}
/* Let long names wrap naturally with the publication badge at narrow widths. */
.business-term-title-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1) var(--space-3);
}
.business-term-title-row h1 {
  min-width: 0;
  overflow-wrap: anywhere;
}
.business-term-title-row .business-term-hero-badges {
  margin-top: 0;
}
.business-term-page :deep(.domains-hero__actions) {
  align-self: start;
  justify-self: end;
}
.business-term-page :deep(.business-term-page__sidebar > section) {
  padding: var(--space-4);
}
.business-term-page__sidebar {
  display: grid;
  align-content: start;
  gap: var(--layout-card-gap);
}
/* Collection, tag and concept metadata sit on one surface next to the definition. */
.business-term-page--concept-overview .business-term-page__sidebar {
  display: block;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.business-term-page--concept-overview .business-term-page__sidebar:empty {
  display: none;
}
.business-term-page--concept-overview .business-term-page__sidebar :deep(> section) {
  padding: 0;
  border: 0;
  border-radius: 0;
}
.business-term-page--concept-overview .business-term-page__sidebar :deep(> section + section) {
  margin-top: var(--space-3);
  padding-top: var(--space-3);
  border-top: var(--border-width) solid var(--border-subtle);
}
.business-term-page--concept-overview .business-term-page__sidebar :deep(> section > h2) {
  margin-bottom: var(--space-2);
}
.business-term-page--concept-overview :deep(.business-term-information dl > div) {
  padding-block: var(--space-1);
}
.business-term-page__after-details {
  min-width: 0;
  margin-top: var(--space-3);
}
.business-term-edit-button {
  white-space: nowrap;
}
.business-term-hero-badges {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  margin-top: var(--space-2);
}
.business-reference-badge :deep(svg) {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.action-item {
  font-size: var(--font-size-small);
}
.marketplace-action-button {
  display: inline-flex;
  min-height: var(--form-control-height);
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding: 0 var(--space-4);
  border: var(--border-width) solid var(--standard-action-border);
  border-radius: var(--radius-md);
  background: var(--standard-action-background);
  color: var(--standard-action-text);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
  transition:
    background-color var(--motion),
    border-color var(--motion),
    box-shadow var(--motion);
}
.marketplace-action-button:hover:not(:disabled) {
  border-color: var(--focus-ring);
  background: var(--standard-action-hover-background);
  color: var(--standard-action-text);
}
.marketplace-action-button:active:not(:disabled) {
  background: var(--bg-hover);
}
.marketplace-action-button:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.marketplace-action-button:disabled {
  border-color: var(--border-default);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  opacity: 1;
}
.marketplace-action-button :deep(:is(svg, .icon)) {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
@media (max-width: 1000px) {
  .business-term-page__sidebar {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 700px) {
  .business-term-page {
    padding-bottom: var(--space-7);
  }
  .business-term-page__sidebar {
    grid-template-columns: minmax(0, 1fr);
  }
  .marketplace-action-button.business-term-edit-button {
    width: 100%;
  }
}
</style>

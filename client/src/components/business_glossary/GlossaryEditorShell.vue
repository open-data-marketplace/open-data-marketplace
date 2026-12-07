<script setup lang="ts">
import EntityIcon from '../shared/EntityIcon.vue';
import MarketplacePage from '../shared/MarketplacePage.vue';
import type { HeroFamily } from '../shared/heroFamilies';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import type { BreadcrumbItem } from '../shared/breadcrumbRoutes';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';

defineProps<{
  heroFamily?: HeroFamily;
  heroGradient?: string;
  navigationScope?: 'page' | 'main';
  compositionPattern?: 'collection' | 'entity' | 'workspace';
  eyebrow: string;
  title: string;
  description: string;
  titleId: string;
  breadcrumbItems: BreadcrumbItem[];
  sidebarLabel: string;
  glossaryHero?: boolean;
  brandMessage?: string;
  fullWidth?: boolean;
  sidebarVariant?: 'compact' | 'expanded' | 'tools';
  compactHeader?: boolean;
  showBrandStatement?: boolean;
}>();
// Inline collection editors may handle a same-route ancestor through their existing Cancel transition.
const emit = defineEmits<{ breadcrumbNavigate: [destination: string, event: MouseEvent] }>();
</script>

<template>
  <MarketplacePage
    class="glossary-editor-page"
    :hero-family="heroFamily ?? (glossaryHero ? 'business-term' : 'glossary')"
    :gradient="heroGradient"
    :breadcrumbs="breadcrumbItems"
    :title-id="titleId"
    :title="title"
    :description="description"
    :compact-header="compactHeader"
    @breadcrumb-navigate="(destination, event) => emit('breadcrumbNavigate', destination, event)"
  >
    <template #header
      ><slot name="banner"
        ><MarketplacePageHeader
          :hero-family="heroFamily ?? (glossaryHero ? 'business-term' : 'glossary')"
          variant="banner"
          entity-emphasis="detail"
          embedded
          :eyebrow="eyebrow"
          :title="title"
          :description="description"
          :title-id="titleId"
          :glossary-hero="glossaryHero"
          :brand-message="brandMessage"
          :show-brand-statement="showBrandStatement"
          with-leading
        >
          <template #leading>
            <slot name="leading">
              <EntityIcon
                class="glossary-editor-icon entity-hero-icon"
                entity-type="glossary"
                size="xl"
                variant="soft"
              />
            </slot>
          </template>
          <template #metadata>
            <slot name="metadata" />
          </template>
          <template #action>
            <slot name="header-action" />
          </template> </MarketplacePageHeader></slot
    ></template>
    <template v-if="navigationScope === 'page'" #navigation><slot name="navigation" /></template>
    <MarketplaceDetailLayout
      :sidebar="fullWidth ? 'none' : (sidebarVariant ?? 'expanded')"
      class="glossary-editor-layout"
      :class="{
        'glossary-editor-layout--full': fullWidth,
        'glossary-editor-layout--editor': fullWidth,
      }"
    >
      <div class="glossary-editor-main">
        <slot v-if="navigationScope !== 'page'" name="navigation" />
        <slot />
      </div>
      <aside v-if="$slots.sidebar" class="glossary-editor-sidebar" :aria-label="sidebarLabel">
        <slot name="sidebar" />
      </aside>
    </MarketplaceDetailLayout>
    <!-- Wider sections follow the form and context rail in reading order. -->
    <slot name="after-layout" />
    <slot name="actions" />
  </MarketplacePage>
</template>

<style scoped>
.glossary-editor-page {
  min-width: 0;
  padding-bottom: var(--space-9);
}
.glossary-editor-icon {
  display: inline-grid;
  width: 92px;
  height: 92px;
  flex: 0 0 92px;
  place-items: center;
  border-radius: 15px;
  background: var(--bg-subtle);
  color: var(--link-color);
}
.glossary-editor-icon :deep(.icon) {
  width: 38px;
  height: 38px;
}
.glossary-editor-main,
.glossary-editor-sidebar {
  min-width: 0;
}
.glossary-editor-sidebar {
  display: grid;
  align-content: start;
  gap: var(--layout-card-gap);
}

@media (max-width: 1000px) {
  .glossary-editor-sidebar {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 700px) {
  .glossary-editor-page {
    padding-bottom: var(--space-7);
  }
  .glossary-editor-icon {
    width: 64px;
    height: 64px;
    flex-basis: 64px;
    border-radius: var(--radius-md);
  }
  .glossary-editor-icon :deep(.icon) {
    width: 30px;
    height: 30px;
  }
  .glossary-editor-sidebar {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

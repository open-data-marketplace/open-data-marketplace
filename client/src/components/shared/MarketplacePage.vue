<script setup lang="ts">
import AppBreadcrumb from './AppBreadcrumb.vue';
import EntityHero from './EntityHero.vue';
import MarketplacePageHeader from './MarketplacePageHeader.vue';
import MarketplacePageContainer from './MarketplacePageContainer.vue';
import type { BreadcrumbItem } from './breadcrumbRoutes';
import type { HeroFamily } from './heroFamilies';

withDefaults(
  defineProps<{
    as?: 'div' | 'section';
    heroFamily?: HeroFamily;
    background?: 'gradient' | 'image';
    heroVisible?: boolean;
    compactHeader?: boolean;
    embedded?: boolean;
    heroClass?: string | Record<string, unknown> | (string | Record<string, unknown>)[];
    gradient?: string;
    heroInnerClass?: string;
    image?: string;
    artwork?: 'calm';
    breadcrumbs?: BreadcrumbItem[];
    breadcrumbRoute?: string;
    breadcrumbHierarchy?: boolean;
    title?: string;
    titleId?: string;
    eyebrow?: string;
    description?: string;
    brandMessage?: string;
    showBrandStatement?: boolean;
    actionScope?: 'page' | 'entity' | 'tab' | 'collection' | 'section';
  }>(),
  { as: 'section', background: 'gradient', heroVisible: true, breadcrumbs: () => [] },
);
// Ancestor links can retain an editor's existing unsaved-change navigation guard.
const emit = defineEmits<{ breadcrumbNavigate: [destination: string, event: MouseEvent] }>();
</script>

<template>
  <component
    :is="as"
    class="marketplace-page-frame"
    :data-breadcrumb-placement="compactHeader ? 'external' : 'integrated'"
    :class="{ 'marketplace-page-frame--compact': compactHeader }"
    :data-page-frame="embedded ? undefined : ''"
  >
    <!-- Authoring workflows can keep the breadcrumb and title close to the form. -->
    <MarketplacePageContainer
      v-if="compactHeader && heroVisible && !embedded"
      class="marketplace-page-frame__compact-header"
    >
      <AppBreadcrumb
        v-if="breadcrumbs.length || breadcrumbRoute"
        :items="breadcrumbs.length ? breadcrumbs : undefined"
        :route="breadcrumbRoute"
        :hierarchy="breadcrumbHierarchy"
        @navigate="(destination, event) => emit('breadcrumbNavigate', destination, event)"
      />
      <header class="marketplace-page-frame__compact-identity">
        <h1 :id="titleId" class="page-header__title">{{ title }}</h1>
        <p v-if="description" class="page-header__description">{{ description }}</p>
      </header>
    </MarketplacePageContainer>
    <!-- Page geometry has one owner; catalogue screens supply only content and permitted actions. -->
    <EntityHero
      :style="gradient ? { background: gradient } : undefined"
      v-else-if="heroVisible && !embedded"
      :class="heroClass"
      :family="heroFamily"
      :emphasis="background === 'gradient' ? 'detail' : 'overview'"
      :image="image"
      :artwork="artwork"
      size="compact"
      bleed
      :aria-labelledby="titleId"
    >
      <MarketplacePageContainer
        class="page-header--hero page-header--browse marketplace-page-frame__hero"
        :class="heroInnerClass"
      >
        <AppBreadcrumb
          v-if="breadcrumbs.length || breadcrumbRoute"
          :items="breadcrumbs.length ? breadcrumbs : undefined"
          :route="breadcrumbRoute"
          :hierarchy="breadcrumbHierarchy"
          placement="integrated"
          @navigate="(destination, event) => emit('breadcrumbNavigate', destination, event)"
        />
        <!-- Existing specialised identities can migrate without changing their business controls. -->
        <slot name="header">
          <MarketplacePageHeader
            :entity-emphasis="background === 'gradient' ? 'detail' : 'overview'"
            :hero-family="heroFamily"
            embedded
            variant="banner"
            :title="title"
            :title-id="titleId"
            :eyebrow="eyebrow"
            :description="description"
            :show-brand-statement="showBrandStatement ?? false"
            :brand-message="brandMessage"
            :action-scope="actionScope"
          >
            <template v-if="$slots.leading" #leading><slot name="leading" /></template>
            <template v-if="$slots.title" #title><slot name="title" /></template>
            <template v-if="$slots.status" #status><slot name="status" /></template>
            <template v-if="$slots['hero-metadata']" #metadata
              ><slot name="hero-metadata"
            /></template>
            <template v-if="$slots.actions" #action><slot name="actions" /></template>
          </MarketplacePageHeader>
        </slot>
        <slot name="hero-after" />
      </MarketplacePageContainer>
    </EntityHero>
    <MarketplacePageContainer
      :embedded="embedded"
      class="marketplace-page-frame__content"
      :class="{ 'marketplace-page-frame__content--embedded': embedded }"
    >
      <slot name="summary" />
      <slot name="navigation" />
      <slot />
    </MarketplacePageContainer>
    <slot name="dialogs" />
  </component>
</template>

<style scoped>
.marketplace-page-frame[data-page-frame] {
  /* Hero copy and every content section share the cap, including former graph/search workspaces. */
  --app-content-max-width: var(--layout-container-wide);

  display: block;
  width: 100%;
  max-width: none;
  min-width: 0;
  margin: 0;
  padding: 0 0 var(--space-9);
}
.marketplace-page-frame__hero :deep(.marketplace-page-header) {
  margin-bottom: 0;
}
.marketplace-page-frame__content:not(.marketplace-page-frame__content--embedded) {
  min-width: 0;
  padding-top: var(--layout-section-gap);
}
/* Align the compact heading and form to the same content measure. */
.marketplace-page-frame--compact[data-page-frame] {
  --app-content-max-width: var(--layout-container-standard);
}
.marketplace-page-frame--compact > :deep(.marketplace-page-container) {
  max-width: var(--app-content-max-width);
}
.marketplace-page-frame--compact .marketplace-page-frame__compact-header {
  display: grid;
  gap: var(--space-1);
  padding-top: var(--space-2);
}
.marketplace-page-frame__compact-header :deep(.app-breadcrumb) {
  padding-inline: 0;
  margin-bottom: 0;
  border-color: transparent;
  background: transparent;
  box-shadow: none;
  backdrop-filter: none;
}
.marketplace-page-frame__compact-identity h1 {
  margin: 0;
  color: var(--fg-heading);
}
.marketplace-page-frame__compact-identity p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
}
@media (max-width: 720px) {
  .marketplace-page-frame__compact-identity h1 {
    font-size: var(--font-size-section-title);
  }
}
@media (min-width: 1101px) {
  .marketplace-page-frame--compact {
    --app-page-padding: var(--space-9);
  }
}
.marketplace-page-frame--compact
  .marketplace-page-frame__content:not(.marketplace-page-frame__content--embedded) {
  padding-top: var(--space-4);
}
</style>

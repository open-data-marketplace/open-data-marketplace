<script setup lang="ts">
import MarketplaceDetailLayout from './MarketplaceDetailLayout.vue';

withDefaults(
  defineProps<{
    as?: 'div' | 'section';
    pattern: 'collection' | 'entity' | 'branded' | 'workspace';
    breadcrumbs?: 'external' | 'integrated';
    navigationScope?: 'page' | 'main' | 'section';
    sidebar?: 'compact' | 'expanded';
  }>(),
  { as: 'div', breadcrumbs: 'external', navigationScope: 'page', sidebar: 'expanded' },
);
</script>

<template>
  <!-- Containers keep their existing width; composition owns only sequence and navigation scope. -->
  <component
    :is="as"
    class="marketplace-page-composition"
    :data-composition="pattern"
    :data-breadcrumb-placement="breadcrumbs"
    :data-navigation-scope="navigationScope"
  >
    <slot v-if="breadcrumbs === 'external'" name="breadcrumbs" />
    <div v-if="$slots.hero" class="marketplace-page-composition__hero">
      <slot v-if="breadcrumbs === 'integrated'" name="breadcrumbs" />
      <slot name="hero" />
    </div>
    <slot name="metadata" />
    <slot v-if="navigationScope === 'page'" name="navigation" />
    <MarketplaceDetailLayout v-if="$slots.sidebar" :sidebar="sidebar">
      <div class="marketplace-page-composition__main">
        <slot v-if="navigationScope !== 'page'" name="navigation" />
        <slot />
      </div>
      <aside><slot name="sidebar" /></aside>
    </MarketplaceDetailLayout>
    <template v-else>
      <slot v-if="navigationScope !== 'page'" name="navigation" />
      <slot />
    </template>
    <slot name="footer" />
  </component>
</template>

<style scoped>
.marketplace-page-composition,
.marketplace-page-composition__main,
.marketplace-page-composition__hero {
  min-width: 0;
}
.marketplace-page-composition__hero {
  margin-bottom: var(--layout-section-gap);
}
.marketplace-page-composition__hero :deep(.marketplace-page-header) {
  margin-bottom: 0;
}
.marketplace-page-composition[data-composition='branded'] > .marketplace-page-composition__hero {
  /* Painted browse regions already meet the result container's shared section gutter. */
  margin-bottom: 0;
}
.marketplace-page-composition aside {
  display: grid;
  min-width: 0;
  align-content: start;
  gap: var(--layout-card-gap);
}
</style>

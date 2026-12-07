<script setup lang="ts">
// Standalone pages and hero copy share one width; embedded panels inherit their parent's gutters.
withDefaults(
  defineProps<{
    as?: 'div' | 'main' | 'section';
    embedded?: boolean;
  }>(),
  { as: 'div', embedded: false },
);
</script>

<template>
  <component
    :is="as"
    class="marketplace-page-container"
    :class="{ container: !embedded, 'marketplace-page-container--embedded': embedded }"
    :data-page-container="embedded ? undefined : ''"
  >
    <slot />
  </component>
</template>

<style scoped>
.marketplace-page-container {
  box-sizing: border-box;
  min-width: 0;
}
.marketplace-page-container:not(.marketplace-page-container--embedded) {
  /* The cap includes responsive gutters so every page section lines up with its breadcrumb. */
  width: 100%;
  max-width: var(--layout-container-wide);
  padding-inline: var(--app-page-padding);
  margin-inline: auto;
}
</style>

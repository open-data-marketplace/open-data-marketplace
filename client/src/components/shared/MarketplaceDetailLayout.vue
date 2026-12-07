<script setup lang="ts">
withDefaults(
  defineProps<{
    sidebar?: 'compact' | 'expanded' | 'filter' | 'source' | 'tools' | 'none';
    position?: 'left' | 'right';
    collapse?: 'detail' | 'navigation' | 'drawer';
    joined?: boolean;
  }>(),
  { sidebar: 'compact', position: 'right', collapse: 'detail', joined: false },
);
</script>

<template>
  <!-- Keep entity cards and their semantic ordering in the caller; this component owns only the tracks. -->
  <div
    class="marketplace-detail-layout"
    :class="[
      `marketplace-detail-layout--${sidebar}`,
      `marketplace-detail-layout--${position}`,
      `marketplace-detail-layout--collapse-${collapse}`,
      { 'marketplace-detail-layout--joined': joined },
    ]"
  >
    <slot />
  </div>
</template>

<style scoped>
.marketplace-detail-layout {
  --layout-sidebar-width: var(--layout-sidebar-compact);

  display: grid;
  grid-template-columns: minmax(0, 1fr) var(--layout-sidebar-width);
  gap: var(--layout-column-gap);
  align-items: start;
  min-width: 0;
}
.marketplace-detail-layout > :deep(*) {
  min-width: 0;
}
.marketplace-detail-layout--left {
  grid-template-columns: var(--layout-sidebar-width) minmax(0, 1fr);
}
.marketplace-detail-layout--expanded {
  --layout-sidebar-width: var(--layout-sidebar-expanded);
}
.marketplace-detail-layout--filter {
  --layout-sidebar-width: var(--layout-sidebar-filter);
}
.marketplace-detail-layout--source {
  --layout-sidebar-width: var(--layout-sidebar-source);
}
.marketplace-detail-layout--tools {
  --layout-sidebar-width: var(--layout-sidebar-tools);
}
.marketplace-detail-layout--none {
  grid-template-columns: minmax(0, 1fr);
}
.marketplace-detail-layout--joined {
  /* A canvas and its bordered inspector form one continuous workspace surface. */
  gap: 0;
  align-items: stretch;
}

@media (max-width: 1100px) {
  .marketplace-detail-layout--collapse-detail {
    grid-template-columns: minmax(0, 1fr);
  }
  .marketplace-detail-layout--source {
    --layout-sidebar-width: var(--layout-sidebar-compact);
  }
}
@media (max-width: 1023px) {
  .marketplace-detail-layout--filter {
    --layout-sidebar-width: var(--layout-sidebar-filter-narrow);
  }
}
@media (max-width: 900px) {
  .marketplace-detail-layout--collapse-navigation {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 720px) {
  .marketplace-detail-layout--collapse-drawer {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

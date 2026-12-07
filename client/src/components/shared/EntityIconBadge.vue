<script setup lang="ts">
import type { Component } from 'vue';
import MarketplaceIcon from './MarketplaceIcon.vue';
import EntityIcon from './EntityIcon.vue';
import type { EntityIdentity } from './entityVisuals';

defineProps<{
  icon?: string | Component;
  entityType?: EntityIdentity;
  size?: 'small' | 'medium' | 'large' | 'preview' | 'hero';
}>();
</script>

<template>
  <!-- Legacy sizing remains an adapter; entity identity itself is rendered only by EntityIcon. -->
  <EntityIcon
    v-if="entityType"
    :entity-type="entityType"
    :size="size === 'small' ? 'sm' : size === 'medium' ? 'lg' : 'xl'"
    variant="soft"
    class="entity-icon-badge"
    :class="`entity-icon-badge--${size ?? 'large'}`"
  />
  <span
    v-else
    class="entity-icon-badge"
    :class="`entity-icon-badge--${size ?? 'large'}`"
    aria-hidden="true"
  >
    <MarketplaceIcon v-if="typeof icon === 'string'" :name="icon" />
    <component :is="icon" v-else class="entity-icon-badge__glyph" />
  </span>
</template>

<style scoped>
.entity-icon-badge {
  display: inline-grid;
  flex: 0 0 auto;
  place-items: center;
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  color: var(--link-color);
}
/* Fixed-size badges center the glyph without the soft icon's content padding. */
.entity-icon.entity-icon-badge {
  padding: 0;
}
.entity-icon-badge--small {
  width: 36px;
  height: 36px;
  border-radius: var(--radius-sm);
}
.entity-icon-badge--small :deep(.icon),
.entity-icon-badge--small .entity-icon-badge__glyph {
  width: 19px;
  height: 19px;
}
.entity-icon-badge--medium {
  width: 48px;
  height: 48px;
}
.entity-icon-badge--medium :deep(.icon),
.entity-icon-badge--medium .entity-icon-badge__glyph {
  width: 24px;
  height: 24px;
}
.entity-icon-badge--large {
  width: 92px;
  height: 92px;
  border-radius: var(--radius-card);
}
.entity-icon-badge--large :deep(.icon),
.entity-icon-badge--large .entity-icon-badge__glyph {
  width: 38px;
  height: 38px;
}
.entity-icon-badge--preview {
  width: 76px;
  height: 76px;
  border-radius: 12px;
}
.entity-icon-badge--preview :deep(.icon),
.entity-icon-badge--preview .entity-icon-badge__glyph {
  width: 34px;
  height: 34px;
}
.entity-icon-badge--hero {
  width: 96px;
  height: 96px;
  border-radius: var(--radius-card);
}
.entity-icon-badge--hero :deep(.icon),
.entity-icon-badge--hero .entity-icon-badge__glyph {
  width: 44px;
  height: 44px;
}
</style>

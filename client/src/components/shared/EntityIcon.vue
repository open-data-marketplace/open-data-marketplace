<script setup lang="ts">
import { computed } from 'vue';
import { assetTypeIcon, normalizeAssetType } from './assetTypeIcons';
import {
  entityVisual,
  entityVisualTokens,
  externalEntityType,
  UNKNOWN_ENTITY_VISUAL,
  type EntityIdentity,
} from './entityVisuals';
const props = withDefaults(
  defineProps<{
    entityType: EntityIdentity | 'unknown';
    assetType?: string | null;
    size?: 'xs' | 'sm' | 'md' | 'lg' | 'xl';
    variant?: 'plain' | 'soft' | 'subtle';
    decorative?: boolean;
    label?: string;
  }>(),
  { size: 'md', variant: 'plain', decorative: true },
);
// Known Assets show their physical kind; collection icons retain the general Data Asset identity.
const visual = computed(() => {
  const identity =
    props.entityType === 'unknown' ? UNKNOWN_ENTITY_VISUAL : entityVisual(props.entityType);
  if (externalEntityType(props.entityType) === 'data_asset' && props.assetType?.trim()) {
    return {
      ...identity,
      component: assetTypeIcon(props.assetType),
      icon: normalizeAssetType(props.assetType),
    };
  }
  return identity;
});
const canonical = computed(() => externalEntityType(props.entityType));
const tokens = computed(() => ({
  color: props.variant === 'subtle' ? 'var(--fg-secondary)' : 'var(--entity-icon-color)',
  backgroundColor:
    props.variant === 'soft'
      ? 'var(--entity-icon-background-override, var(--entity-icon-background))'
      : 'transparent',
  '--entity-icon-color': entityVisualTokens(props.entityType).color,
  '--entity-icon-background': entityVisualTokens(props.entityType).background,
  '--entity-icon-glyph-size': `var(--entity-icon-${props.size})`,
}));
</script>
<template>
  <span
    class="entity-icon"
    :class="[`entity-icon--${variant}`, `entity-icon--${size}`]"
    :data-entity-type="canonical"
    :data-entity-icon="visual.icon"
    :style="tokens"
    :aria-hidden="decorative ? 'true' : undefined"
    :role="decorative ? undefined : 'img'"
    :aria-label="decorative ? undefined : (label ?? visual.label)"
  >
    <component
      :is="visual.component"
      class="icon entity-icon__glyph"
      aria-hidden="true"
      focusable="false"
      :style="{ width: 'var(--entity-icon-glyph-size)', height: 'var(--entity-icon-glyph-size)' }"
    />
  </span>
</template>
<style scoped>
.entity-icon {
  display: inline-grid;
  flex: 0 0 auto;
  place-items: center;
  min-width: 0;
  vertical-align: middle;
  color: var(--entity-icon-color);
  line-height: 1;
}
.entity-icon--soft {
  padding: var(--entity-icon-padding);
  border-radius: var(--radius-card);
  background: var(--entity-icon-background);
}
.entity-icon--xs,
.entity-icon--sm,
.entity-icon--md {
  --entity-icon-padding: var(--space-2);
}
.entity-icon--lg,
.entity-icon--xl {
  --entity-icon-padding: var(--space-3);
}
.entity-icon--subtle {
  color: var(--fg-secondary);
}
.entity-icon.entity-hero-icon {
  width: var(--entity-hero-icon-size);
  height: var(--entity-hero-icon-size);
}
.entity-icon__glyph {
  display: block;
  flex: 0 0 auto;
  color: inherit;
}
</style>

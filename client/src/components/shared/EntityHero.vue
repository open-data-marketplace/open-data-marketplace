<script setup lang="ts">
import { computed } from 'vue';
import { heroFamilies, type HeroFamily, type HeroSize, type HeroVariant } from './heroFamilies';
import { entityVisualTokens, externalEntityType } from './entityVisuals';

const props = withDefaults(
  defineProps<{
    as?: 'header' | 'section';
    family?: HeroFamily;
    variant?: HeroVariant;
    size?: HeroSize;
    image?: string;
    artwork?: 'calm';
    embedded?: boolean;
    bleed?: boolean;
    emphasis?: 'overview' | 'detail';
  }>(),
  { as: 'header', size: 'standard', emphasis: 'overview' },
);

// Resolve artwork without requests or entity-specific behavior; CSS reserves space before it loads.
const presentation = computed(() => (props.family ? heroFamilies[props.family] : undefined));
const visual = computed(() =>
  props.emphasis === 'detail'
    ? 'neutral'
    : (props.variant ?? presentation.value?.variant ?? (props.image ? 'graphical' : 'neutral')),
);
const artwork = computed(() =>
  props.emphasis === 'detail' ? undefined : (props.image ?? presentation.value?.image),
);
// Cross-catalogue pages can use the same themed drawing treatment without claiming an entity identity.
const artworkStyle = computed(() => props.artwork ?? presentation.value?.artwork);
// Page accents inherit the icon's themed foreground; embedded identities never paint a second tint.
const surfaceStyle = computed(() => ({
  ...(props.family ? { '--entity-accent-color': entityVisualTokens(props.family).color } : {}),
  ...(artwork.value ? { '--entity-hero-image': `url(${artwork.value})` } : {}),
  ...(artwork.value && artworkStyle.value === 'calm'
    ? { '--entity-hero-image-dark': `url(${artwork.value}#dark)` }
    : {}),
}));
</script>

<template>
  <component
    :is="as"
    class="entity-hero"
    :class="{
      'entity-hero--embedded': embedded,
      'entity-hero--bleed': bleed,
      'entity-color-surface': !!family,
    }"
    :data-hero-family="family"
    :data-hero-artwork="emphasis !== 'detail' ? artworkStyle : undefined"
    :data-hero-variant="visual"
    :data-hero-size="size"
    :data-entity-theme="family ? externalEntityType(family) : undefined"
    :data-entity-emphasis="emphasis"
    :style="surfaceStyle"
  >
    <slot name="breadcrumbs" />
    <slot>
      <div class="entity-hero__identity">
        <slot name="identity" /><slot name="status" /><slot name="metadata" />
      </div>
      <div class="entity-hero__actions">
        <slot v-if="emphasis !== 'detail'" name="brand" /><slot name="actions" />
      </div>
    </slot>
    <slot name="context" />
  </component>
</template>

<style scoped>
.entity-hero {
  min-width: 0;
  width: 100%;
  min-height: var(--entity-hero-neutral-height);
  padding: var(--entity-hero-padding);
  border: var(--border-width) solid var(--hero-border);
  border-radius: var(--radius-card);
  background: var(
      --entity-accent-gradient,
      linear-gradient(110deg, var(--bg-surface), var(--bg-subtle))
    )
    var(--bg-surface);
  color: var(--hero-text);
}
.entity-hero[data-hero-variant='photographic'] {
  min-height: var(--entity-hero-photo-height);
}
.entity-hero[data-hero-variant='graphical'] {
  min-height: var(--entity-hero-graphic-height);
}
.entity-hero[data-hero-variant='photographic'],
.entity-hero[data-hero-variant='graphical'] {
  background:
    var(--entity-accent-gradient, linear-gradient(transparent, transparent)),
    var(--entity-hero-overlay),
    var(--entity-hero-image) right center / cover;
}
.entity-hero[data-hero-size='compact'] {
  min-height: var(--entity-hero-compact-height);
}
.entity-hero[data-hero-size='expanded'] {
  min-height: var(--entity-hero-expanded-height);
}
.entity-hero[data-entity-emphasis='detail'] {
  --entity-detail-border: color-mix(
    in srgb,
    var(--entity-accent-color) var(--entity-accent-detail-strength),
    var(--border-default)
  );
  --entity-accent-gradient: linear-gradient(
    105deg,
    color-mix(
        in srgb,
        var(--entity-accent-color) var(--entity-accent-detail-strength),
        var(--bg-surface)
      )
      0%,
    color-mix(
        in srgb,
        var(--entity-accent-color) var(--entity-accent-fade-strength),
        var(--bg-surface)
      )
      40%,
    var(--bg-surface) 85%
  );
  min-height: 0;
  border-color: var(--entity-detail-border);
  background: var(--entity-accent-gradient) var(--bg-surface);
  color: var(--fg-primary);
}
.entity-hero--bleed {
  padding: 0;
  border-inline: 0;
  border-top: 0;
  border-radius: 0;
}
.entity-hero.entity-hero--embedded {
  padding: 0;
  border: 0;
  background: none;
}
.entity-hero__identity,
.entity-hero__actions {
  min-width: 0;
}
@media (max-width: 720px) {
  .entity-hero {
    padding: var(--space-4);
    background-position: right center;
  }
  .entity-hero:not(.entity-hero--embedded)[data-hero-variant='photographic'],
  .entity-hero:not(.entity-hero--embedded)[data-hero-variant='graphical'] {
    background-image:
      var(--entity-accent-gradient, linear-gradient(transparent, transparent)),
      var(--hero-overlay-mobile), var(--entity-hero-image);
  }
  .entity-hero--bleed {
    padding: 0;
  }
}

/* Keep the complete subject drawing visible while the shared overlay protects page copy. */
.entity-hero[data-hero-artwork='calm']:not(.entity-hero--embedded) {
  background:
    var(--entity-accent-gradient, linear-gradient(transparent, transparent)),
    var(--entity-hero-overlay),
    var(--entity-hero-image) right center / auto 100% no-repeat var(--bg-surface);
}

/* Manual dark appearance selects the matching subject palette inside the same SVG asset. */
:global(
  :root[data-theme='dark'] .entity-hero[data-hero-artwork='calm']:not(.entity-hero--embedded)
) {
  background-image:
    var(--entity-accent-gradient, linear-gradient(transparent, transparent)),
    var(--entity-hero-overlay), var(--entity-hero-image-dark);
}
</style>

<script setup lang="ts">
import { tagDisplayName } from './tagPresentation';
import { computed } from 'vue';
import { X } from '@lucide/vue';
import type { Tag } from '../../services/tags';
import type { SourceTagValue } from '../../services/generated/source_tag_value';
const props = defineProps<{
  tag: Pick<Tag, 'id' | 'name' | 'color' | 'is_active'>;
  removable?: boolean;
  disabled?: boolean;
  linked?: boolean;
  showColorSwatch?: boolean;
  sourceAssignment?: SourceTagValue;
}>();
defineEmits<{ remove: [] }>();
const colors = computed(() => {
  // Choose pure dark/light text by relative luminance, preserving contrast for any configured hex color.
  const color = props.tag.color;
  if (!color || !/^#[\da-f]{6}$/i.test(color)) return {};
  const channels = [1, 3, 5].map((index) => {
    const channel = parseInt(color.slice(index, index + 2), 16) / 255;
    return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  });
  const luminance = 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
  return {
    '--tag-background': color,
    '--tag-foreground': luminance > 0.179 ? 'var(--tag-contrast-dark)' : 'var(--neutral-000)',
  };
});
</script>
<template>
  <span class="tag-pill" :style="showColorSwatch ? undefined : colors">
    <!-- Catalogue rows show the tag color without changing label contrast. -->
    <span
      v-if="showColorSwatch"
      class="tag-pill__swatch"
      role="img"
      :aria-label="tag.color || 'Default color'"
      :title="tag.color || 'Default color'"
      :style="colors"
    ></span>
    <a v-if="linked && !removable" :href="`#tags/${tag.id}`" class="tag-pill__link" @click.stop>{{
      tagDisplayName(tag.name)
    }}</a
    ><span v-else>{{ tagDisplayName(tag.name) }}</span
    ><span v-if="sourceAssignment?.value !== null && sourceAssignment?.value !== undefined">{{
      sourceAssignment.value === '' ? ': (empty)' : ': ' + sourceAssignment.value
    }}</span
    ><span v-if="sourceAssignment" class="tag-pill__inactive">{{
      sourceAssignment.inherited_from_asset_id ? '(Inherited)' : '(Discovered)'
    }}</span
    ><span v-if="!tag.is_active && !showColorSwatch" class="tag-pill__inactive">(inactive)</span>
    <button
      v-if="removable"
      type="button"
      class="tag-pill__remove"
      :aria-label="`Remove ${tagDisplayName(tag.name)}`"
      :disabled="disabled"
      @click="$emit('remove')"
    >
      <X aria-hidden="true" />
    </button>
  </span>
</template>
<style scoped>
.tag-pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-1);
  max-width: 100%;
  padding: var(--space-1) var(--space-3);
  border-radius: var(--radius-pill);
  background: var(--tag-background, var(--bg-subtle));
  color: var(--tag-foreground, var(--link-color));
  font-size: var(--font-size-caption);
  font-weight: 600;
  overflow-wrap: anywhere;
}
.tag-pill__swatch {
  flex: none;
  width: var(--space-3);
  height: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--tag-background, var(--fg-muted));
}
.tag-pill__link {
  color: inherit;
  text-decoration: none;
}
.tag-pill__link:hover {
  text-decoration: underline;
}
.tag-pill__link:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
  border-radius: var(--radius-pill);
}
.tag-pill__remove {
  min-height: var(--space-5);
  min-width: var(--space-5);
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  padding: var(--space-1);
  border: 0;
  background: transparent;
  color: inherit;
}
.tag-pill__remove svg {
  width: var(--space-4);
  height: var(--space-4);
}
.tag-pill__inactive {
  font-weight: 400;
}
</style>

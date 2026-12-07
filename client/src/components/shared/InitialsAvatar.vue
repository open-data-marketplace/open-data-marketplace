<script setup lang="ts">
import { computed } from 'vue';

const props = withDefaults(defineProps<{ name: string; size?: 'small' | 'large' | 'hero' }>(), {
  size: 'large',
});

const initials = computed(() => {
  const parts = props.name
    .trim()
    .split(/[\s._-]+/)
    .filter(Boolean);
  return parts.length > 1
    ? `${parts[0][0]}${parts[1][0]}`.toLocaleUpperCase()
    : props.name.slice(0, 2).toLocaleUpperCase();
});
</script>

<template>
  <span class="owner-avatar" :class="`owner-avatar--${size}`" aria-hidden="true">
    <!-- Identity badges can show a recognizable agent glyph instead of a person’s initials. -->
    <slot>{{ initials }}</slot>
  </span>
</template>

<style scoped>
.owner-avatar {
  display: inline-grid;
  flex: 0 0 auto;
  place-items: center;
  border-radius: var(--radius-pill);
  background: var(--bg-canvas);
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  font-weight: 600;
}
.owner-avatar--large {
  width: 40px;
  height: 40px;
}
.owner-avatar--small {
  width: 36px;
  height: 36px;
}
.owner-avatar--hero {
  width: 96px;
  height: 96px;
  background: var(--bg-subtle);
  color: var(--link-color);
  font-size: var(--font-size-avatar-large);
}
</style>

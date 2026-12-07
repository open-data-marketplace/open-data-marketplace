<script setup lang="ts">
defineProps<{ labelledBy: string; layout?: 'default' | 'wide' }>();
defineEmits<{ close: [] }>();
</script>
<template>
  <!-- The existing assistant is nonmodal: the dashboard remains usable behind the panel. -->
  <div class="data-product-assistant-layer" @keydown.esc.prevent.stop="$emit('close')">
    <div class="data-product-assistant-backdrop" aria-hidden="true" />
    <section
      class="data-product-assistant-panel"
      :class="{ 'data-product-assistant-panel--wide': layout === 'wide' }"
      role="dialog"
      aria-modal="false"
      :aria-labelledby="labelledBy"
    >
      <slot />
    </section>
  </div>
</template>
<style scoped>
.data-product-assistant-layer {
  position: fixed;
  z-index: 40;
  inset: 0;
  pointer-events: none;
}
.data-product-assistant-backdrop {
  position: absolute;
  inset: 0;
  background: color-mix(in srgb, var(--bg-canvas) 52%, transparent);
}
.data-product-assistant-panel {
  position: fixed;
  z-index: 1;
  top: max(
    calc(var(--app-header-height) + var(--space-9) + var(--space-4)),
    env(safe-area-inset-top)
  );
  right: max(var(--space-4), env(safe-area-inset-right));
  display: flex;
  width: min(38rem, calc(100vw - 2 * var(--space-3)));
  height: min(38rem, calc(100vh - var(--app-header-height) - var(--space-9) - 2 * var(--space-4)));
  height: min(38rem, calc(100dvh - var(--app-header-height) - var(--space-9) - 2 * var(--space-4)));
  min-height: min(
    30rem,
    calc(100dvh - var(--app-header-height) - var(--space-9) - 2 * var(--space-4))
  );
  flex-direction: column;
  overflow: hidden;
  border: var(--border-width) solid var(--border-subtle);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  box-shadow: var(--navigation-panel-shadow);
  pointer-events: auto;
}
.data-product-assistant-panel :deep(.agent-page--compact) {
  flex: 1;
}
.data-product-assistant-panel :deep(.agent-message-region) {
  overscroll-behavior: contain;
}
.data-product-assistant-panel--wide {
  top: 50%;
  right: auto;
  left: 50%;
  width: min(1250px, calc(100vw - 64px));
  height: min(86vh, 900px);
  height: min(86dvh, 900px);
  min-height: min(34rem, calc(100dvh - var(--space-8)));
  transform: translate(-50%, -50%);
}
@media (min-width: 761px) and (max-width: 1100px) {
  .data-product-assistant-panel--wide {
    width: calc(100vw - 40px);
  }
}
@media (max-width: 760px) {
  .data-product-assistant-panel {
    top: max(calc(var(--app-header-height) + var(--space-3)), env(safe-area-inset-top));
    right: max(var(--space-3), env(safe-area-inset-right));
    bottom: max(var(--space-3), env(safe-area-inset-bottom));
    left: max(var(--space-3), env(safe-area-inset-left));
    width: auto;
    height: auto;
    max-height: none;
    min-height: 0;
  }
  .data-product-assistant-panel--wide {
    top: max(calc(var(--app-header-height) + var(--space-3)), env(safe-area-inset-top));
    right: max(var(--space-3), env(safe-area-inset-right));
    bottom: max(var(--space-3), env(safe-area-inset-bottom));
    left: max(var(--space-3), env(safe-area-inset-left));
    width: auto;
    height: auto;
    min-height: 0;
    transform: none;
  }
}
</style>

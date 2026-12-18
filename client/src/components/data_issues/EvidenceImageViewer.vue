<script setup lang="ts">
import { ref } from 'vue';
import { Download, Maximize, Minus, Plus } from '@lucide/vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';

// The original image stays intact; reviewers can fit it or scroll through enlarged details.
defineProps<{ url: string; filename: string }>();
defineEmits<{ close: [] }>();
const image = ref<HTMLImageElement | null>(null);
const canvas = ref<HTMLElement | null>(null);
const scale = ref<number | null>(null);
const naturalWidth = ref(0);
const fitScale = ref(1);
const failed = ref(false);
function fit() {
  // Fit never crops evidence or enlarges small originals beyond their natural resolution.
  const picture = image.value;
  const area = canvas.value;
  if (!picture || !area) return;
  naturalWidth.value = picture.naturalWidth;
  fitScale.value = Math.min(
    1,
    area.clientWidth / picture.naturalWidth,
    area.clientHeight / picture.naturalHeight,
  );
  scale.value = null;
  area.scrollTo?.(0, 0);
}
function zoom(amount: number) {
  // Bound magnification while keeping a useful minimum for large screenshots.
  scale.value = Math.min(
    4,
    Math.max(0.1, Math.round(((scale.value ?? fitScale.value) + amount) * 100) / 100),
  );
}
</script>

<template>
  <!-- Keep Escape inside this viewer when inspecting a file from an open review form. -->
  <Teleport to="body">
    <MarketplaceDialog
      class="evidence-viewer-dialog"
      :title="filename"
      description="Image evidence"
      widescreen
      @close="$emit('close')"
    >
      <template #heading="{ titleId }">
        <div class="evidence-viewer__heading">
          <div>
            <h2 :id="titleId">{{ filename }}</h2>
            <p :id="`${titleId}-description`">Image evidence</p>
          </div>
          <a class="tag-button" :href="url" :download="filename"
            ><Download :size="18" aria-hidden="true" /> Download</a
          >
        </div>
      </template>
      <div class="evidence-viewer">
        <div
          ref="canvas"
          class="evidence-viewer__canvas"
          tabindex="0"
          aria-label="Image evidence; scroll to inspect enlarged details"
        >
          <p v-if="failed" role="alert">
            Image preview unavailable. You can still download the file.
          </p>
          <img
            v-else
            ref="image"
            :src="url"
            :alt="filename"
            :class="{ 'is-zoomed': scale !== null }"
            :style="scale !== null ? { width: `${naturalWidth * scale}px` } : undefined"
            @load="fit"
            @error="failed = true"
          />
        </div>
        <div v-if="!failed" class="evidence-viewer__controls" aria-label="Image zoom">
          <button
            type="button"
            class="tag-button"
            aria-label="Zoom out"
            :disabled="scale !== null && scale <= 0.1"
            @click="zoom(-0.25)"
          >
            <Minus :size="18" aria-hidden="true" />
          </button>
          <output aria-live="polite">{{ Math.round((scale ?? fitScale) * 100) }}%</output>
          <button
            type="button"
            class="tag-button"
            aria-label="Zoom in"
            :disabled="scale !== null && scale >= 4"
            @click="zoom(0.25)"
          >
            <Plus :size="18" aria-hidden="true" />
          </button>
          <button type="button" class="tag-button" @click="fit">
            <Maximize :size="18" aria-hidden="true" /> Fit to screen
          </button>
        </div>
      </div>
    </MarketplaceDialog>
  </Teleport>
</template>

<style scoped>
.evidence-viewer-dialog {
  max-width: var(--usage-review-dialog-width);
}
.evidence-viewer-dialog :deep(.tag-dialog__heading > div) {
  min-width: 0;
  overflow-wrap: anywhere;
}
.evidence-viewer {
  display: grid;
  gap: var(--space-4);
  min-width: 0;
}
.evidence-viewer__heading {
  display: flex;
  flex: 1;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
}
.evidence-viewer__heading > div {
  flex: 1 1 14rem;
  min-width: 0;
  overflow-wrap: anywhere;
}
.evidence-viewer__canvas {
  display: flex;
  height: 60dvh;
  min-width: 0;
  overflow: auto;
  background: var(--bg-canvas);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.evidence-viewer__canvas img {
  flex: none;
  display: block;
  width: auto;
  height: auto;
  max-width: 100%;
  max-height: 100%;
  margin: auto;
  object-fit: contain;
}
.evidence-viewer__canvas img.is-zoomed {
  max-width: none;
  max-height: none;
}
.evidence-viewer__controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: var(--space-3);
}
.evidence-viewer__controls output {
  min-width: 4ch;
  text-align: center;
}
</style>

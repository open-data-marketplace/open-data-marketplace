<script setup lang="ts">
import { assetUrl, type AssetKind } from '../../services/branding';

// Each slot uses the same upload flow, with limits specific to the asset.
defineProps<{ kind: AssetKind; label: string; assetId?: string | null }>();
const emit = defineEmits<{ upload: [event: Event]; restore: [] }>();
</script>

<template>
  <div class="branding-asset">
    <img
      :src="assetUrl(assetId, kind, true)"
      alt=""
      :class="{ 'hero-thumbnail': kind === 'hero' }"
    />
    <div class="asset-details">
      <strong>{{ label }}</strong>
      <small :id="'branding-upload-hint-' + kind">
        {{
          kind === 'favicon'
            ? '16–512 px per side.'
            : '16–8192 px per side, up to 20 million pixels.'
        }}
      </small>
    </div>
    <div class="asset-actions">
      <label class="button button-secondary upload-control">
        Replace
        <input
          type="file"
          accept="image/png,image/jpeg,image/webp"
          :aria-label="'Upload or replace ' + label.toLowerCase()"
          :aria-describedby="'branding-upload-hint-' + kind"
          @change="emit('upload', $event)"
        />
      </label>
      <button
        type="button"
        class="text-link"
        :aria-label="'Restore original ' + label.toLowerCase()"
        @click="emit('restore')"
      >
        Restore
      </button>
    </div>
  </div>
</template>

<style scoped>
/* Keep the thumbnail and its actions together when the editor stacks. */
.branding-asset {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2) var(--space-3);
  padding-block: var(--space-2);
  border-bottom: var(--border-width) solid var(--border-default);
}

.branding-asset img {
  width: var(--space-7);
  height: var(--space-7);
  padding: var(--space-1);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  object-fit: contain;
}

.branding-asset .hero-thumbnail {
  width: var(--space-8);
  padding: 0;
  object-fit: cover;
}

.asset-details {
  flex: 1;
  min-width: min(8rem, 100%);
}

.asset-details small {
  display: block;
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}

.asset-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.upload-control {
  position: relative;
  min-height: var(--space-6);
  padding: var(--space-1) var(--space-3);
  white-space: nowrap;
}

/* The native picker remains the keyboard and pointer target. */
.upload-control:has(:focus-visible) {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}

.upload-control input {
  position: absolute;
  inset: 0;
  width: 100%;
  opacity: 0;
  cursor: pointer;
}

.upload-control:has(:disabled),
.upload-control input:disabled {
  cursor: not-allowed;
}
</style>

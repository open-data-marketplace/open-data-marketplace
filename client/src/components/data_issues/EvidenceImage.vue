<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { Eye, ImageOff } from '@lucide/vue';
import { getIssueEvidenceFile } from '../../services/dataIssues';
import EvidenceImageViewer from './EvidenceImageViewer.vue';

// Local selections and retained evidence share one private image preview treatment.
const props = defineProps<{
  filename: string;
  file?: File;
  issueId?: number;
  evidenceId?: number;
  compact?: boolean;
}>();
const url = ref('');
const failed = ref(false);
const loading = ref(false);
const opened = ref(false);
const imageFile = computed(() => /\.(png|jpe?g)$/i.test(props.filename));
watch(
  () => [props.file, props.issueId, props.evidenceId, props.filename] as const,
  async (_, __, cleanup) => {
    // Replacing an attachment discards its temporary URL and any late download response.
    let active = true;
    let objectUrl = '';
    cleanup(() => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    });
    url.value = '';
    opened.value = false;
    failed.value = false;
    loading.value = false;
    if (!imageFile.value) return;
    loading.value = true;
    try {
      if (!props.file && (props.issueId == null || props.evidenceId == null)) return;
      const blob = props.file ?? (await getIssueEvidenceFile(props.issueId!, props.evidenceId!));
      if (!active) return;
      objectUrl = URL.createObjectURL(blob);
      url.value = objectUrl;
    } catch {
      if (active) failed.value = true;
    } finally {
      if (active) loading.value = false;
    }
  },
  { immediate: true },
);
</script>

<template>
  <!-- A real button makes the thumbnail equally available by keyboard and touch. -->
  <div v-if="imageFile" class="evidence-image" :class="{ 'evidence-image--compact': compact }">
    <button
      v-if="!failed"
      type="button"
      class="evidence-image__trigger"
      :disabled="loading || !url"
      :aria-label="`View image ${filename}`"
      @click="opened = true"
    >
      <span v-if="loading" role="status">Loading image…</span>
      <img v-else :src="url" :alt="filename" @error="failed = true" />
      <span v-if="!compact" class="evidence-image__caption"
        ><Eye :size="16" aria-hidden="true" /> View image</span
      >
    </button>
    <span v-else class="evidence-image__error" role="status">
      <ImageOff :size="20" aria-hidden="true" /> Image preview unavailable
    </span>
    <EvidenceImageViewer
      v-if="opened && url && !failed"
      :url="url"
      :filename="filename"
      @close="opened = false"
    />
  </div>
</template>

<style scoped>
.evidence-image {
  flex: 0 1 15rem;
  min-width: 0;
}
.evidence-image__trigger {
  display: grid;
  width: 100%;
  padding: var(--space-2);
  gap: var(--space-2);
  color: var(--fg-primary);
  background: var(--bg-surface);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  cursor: pointer;
  font: inherit;
}
.evidence-image__trigger:hover {
  background: var(--bg-hover);
  border-color: var(--border-hover);
}
.evidence-image__trigger:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--space-1);
}
.evidence-image__trigger:disabled {
  cursor: wait;
}
.evidence-image__trigger img {
  width: 100%;
  height: 8rem;
  object-fit: contain;
}
.evidence-image__caption,
.evidence-image__error {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  font-size: var(--font-size-caption);
}
.evidence-image--compact {
  flex: 0 0 4rem;
}
.evidence-image--compact img {
  height: 3rem;
}
.evidence-image__error {
  color: var(--fg-muted);
  overflow-wrap: anywhere;
}
</style>

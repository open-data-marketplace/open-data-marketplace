<script setup lang="ts">
import { ref, watch } from 'vue';
const props = withDefaults(defineProps<{ text?: string | null; label?: string }>(), {
  label: 'description',
});
const open = ref(false);
watch(
  () => props.text,
  () => {
    open.value = false;
  },
);
function toggle(event: Event) {
  // Native details keeps the complete description keyboard-accessible without opening a dialog or navigating the row.
  open.value = (event.target as HTMLDetailsElement).open;
}
</script>
<template>
  <details
    v-if="text && text.length > 120"
    class="description-preview"
    :open="open"
    @toggle="toggle"
    @click.stop
  >
    <summary>
      <span
        class="description-preview__excerpt"
        :class="{ 'description-preview__excerpt--hidden': open }"
        >{{ text }}</span
      ><span class="description-preview__action">{{
        open ? 'Show less' : `Read full ${label}`
      }}</span>
    </summary>
    <p v-if="open" class="description-preview__full">{{ text }}</p>
  </details>
  <span v-else class="description-preview__full">{{ text || '—' }}</span>
</template>
<style scoped>
.description-preview,
.description-preview__full {
  min-width: 0;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}
.description-preview summary {
  list-style: none;
  border-radius: var(--radius-sm);
}
.description-preview summary::-webkit-details-marker {
  display: none;
}
.description-preview__excerpt {
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
}
.description-preview__excerpt--hidden {
  display: none;
}
.description-preview__action {
  display: inline-block;
  margin-top: var(--space-1);
  color: var(--link-color);
  font-size: var(--font-size-caption);
}
.description-preview summary:hover .description-preview__action {
  color: var(--link-hover);
  text-decoration: underline;
}
.description-preview__full {
  margin: var(--space-2) 0 0;
}
</style>

<script setup lang="ts">
defineProps<{ primary: boolean | null | undefined; foreign: boolean | null | undefined }>();
</script>

<template>
  <span class="logical-identifier-badges">
    <span
      v-if="primary === true"
      class="logical-identifier-badges__pk"
      title="Attribute marked as a primary identifier; not a separate key"
      aria-label="Primary identifier"
      >PK</span
    >
    <span
      v-if="foreign === true"
      class="logical-identifier-badges__fk"
      title="Attribute marked as a foreign identifier"
      aria-label="Foreign identifier"
      >FK</span
    >
    <span
      v-if="primary == null || foreign == null"
      title="Identifier designation unavailable"
      aria-label="Identifier designation unavailable"
      >—</span
    >
    <span v-else-if="!primary && !foreign">—</span>
  </span>
</template>

<style scoped>
.logical-identifier-badges {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
}
.logical-identifier-badges__pk,
.logical-identifier-badges__fk {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: var(--space-5);
  padding: 0 var(--space-1);
  border: 1px solid var(--entity-logical-data-model-color);
  border-radius: var(--space-1);
  font-size: var(--font-size-badge);
  line-height: var(--line-height-heading);
}
.logical-identifier-badges__pk {
  background: var(--entity-logical-data-model-primary);
  color: var(--neutral-000);
}
.logical-identifier-badges__fk {
  background: var(--bg-surface);
  color: var(--entity-logical-data-model-color);
}
</style>

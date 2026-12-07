<script setup lang="ts">
defineProps<{ title: string; titleId?: string }>();
</script>

<template>
  <!-- Catalogue facts use the Business Term detail card's existing typography and spacing. -->
  <section
    class="marketplace-information-card"
    :aria-label="titleId ? undefined : title"
    :aria-labelledby="titleId"
  >
    <h2 :id="titleId">{{ title }}</h2>
    <slot />
  </section>
</template>

<style scoped>
.marketplace-information-card {
  min-width: 0;
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.marketplace-information-card h2 {
  margin: 0 0 var(--space-4);
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-card-title);
  line-height: var(--line-height-heading);
}
.marketplace-information-card > :deep(p) {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-body);
  line-height: 1.65;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.marketplace-information-card :deep(dl) {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-5);
  margin: 0;
}
.marketplace-information-card :deep(dl > div) {
  min-width: 0;
}
.marketplace-information-card :deep(dt) {
  margin-bottom: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.marketplace-information-card :deep(dd) {
  min-width: 0;
  margin: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  overflow-wrap: anywhere;
}
.marketplace-information-card :deep(a) {
  color: var(--link-color);
  font-weight: var(--font-weight-semibold);
  text-decoration: none;
}
.marketplace-information-card :deep(a:hover) {
  color: var(--link-hover);
  text-decoration: underline;
}
@media (max-width: 700px) {
  .marketplace-information-card {
    padding: var(--space-4);
  }
  .marketplace-information-card :deep(dl) {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

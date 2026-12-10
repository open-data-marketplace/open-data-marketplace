<script setup lang="ts">
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';

withDefaults(
  // Shared guidance names its surrounding workflow for assistive technology.
  defineProps<{
    title: string;
    description: string;
    linkLabel: string;
    href?: string;
    label?: string;
  }>(),
  { href: '#glossary', label: 'Glossary guidance' },
);
</script>

<template>
  <section class="glossary-guidance" :aria-label="label">
    <span class="glossary-guidance__icon"><MarketplaceIcon name="leaf" /></span>
    <div>
      <h2>{{ title }}</h2>
      <p>{{ description }}</p>
      <a :href="href">{{ linkLabel }} <MarketplaceIcon name="arrow" /></a>
    </div>
  </section>
</template>

<style scoped>
.glossary-guidance {
  display: grid;
  grid-template-columns: 52px minmax(0, 1fr);
  align-items: start;
  gap: var(--space-3);
  padding: var(--space-5);
  border: 1px solid var(--bg-subtle);
  border-radius: var(--radius-card);
  background: var(--bg-subtle);
}
.glossary-guidance__icon {
  display: grid;
  width: var(--feature-icon-size);
  height: var(--feature-icon-size);
  place-items: center;
  border-radius: var(--radius-card);
  background: var(--bg-subtle);
  color: var(--link-color);
}
.glossary-guidance__icon :deep(.icon) {
  width: var(--feature-icon-glyph-size);
  height: var(--feature-icon-glyph-size);
}
.glossary-guidance h2 {
  margin: 0;
  color: var(--link-hover);
  font-size: var(--font-size-body);
  line-height: 1.35;
}
.glossary-guidance p {
  margin-top: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: 1.5;
}
.glossary-guidance a {
  display: inline-flex;
  min-height: 36px;
  align-items: center;
  gap: var(--space-2);
  margin-top: var(--space-3);
  color: var(--link-color);
  font-size: var(--font-size-small);
  font-weight: 600;
}
.glossary-guidance a:hover {
  color: var(--link-hover);
  text-decoration: underline;
}
.glossary-guidance a :deep(.icon) {
  width: 16px;
  height: 16px;
}
</style>

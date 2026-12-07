<script setup lang="ts">
import EntityIcon from '../shared/EntityIcon.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import { entityForRoute } from '../shared/entityVisuals';

interface RelatedLink {
  label: string;
  href: string;
  icon?: string;
}

const props = withDefaults(defineProps<{ links?: RelatedLink[] }>(), {
  links: () => [
    { label: 'Back to glossary', href: '#glossary' },
    { label: 'View domains', href: '#domains' },
  ],
});
</script>

<template>
  <section class="glossary-related-links" aria-labelledby="glossary-related-links-title">
    <h2 id="glossary-related-links-title">Related links</h2>
    <a v-for="link in props.links" :key="link.href" :href="link.href"
      ><EntityIcon
        v-if="entityForRoute(link.href)"
        :entity-type="entityForRoute(link.href)!"
        size="sm" /><MarketplaceIcon v-else :name="link.icon ?? 'arrow'" />{{ link.label
      }}<MarketplaceIcon name="arrow"
    /></a>
  </section>
</template>

<style scoped>
.glossary-related-links {
  display: flex;
  min-width: 0;
  flex-direction: column;
  align-items: flex-start;
  padding: var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.glossary-related-links h2 {
  margin: 0 0 var(--space-3);
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
  line-height: 1.35;
  font-weight: var(--font-weight-semibold);
}
.glossary-related-links a {
  display: inline-flex;
  min-height: 36px;
  align-items: center;
  gap: var(--space-2);
  color: var(--link-color);
  font-size: var(--font-size-small);
  font-weight: 600;
}
.glossary-related-links a:hover {
  color: var(--link-hover);
  text-decoration: underline;
}
.glossary-related-links a :deep(.icon) {
  width: 16px;
  height: 16px;
}
</style>

<script setup lang="ts">
import { branding } from '../../services/branding';
import EntityIcon from '../shared/EntityIcon.vue';
</script>

<template>
  <section
    class="business-term-sidebar-card business-term-about"
    aria-labelledby="business-term-about-title"
  >
    <EntityIcon
      class="business-term-about__icon"
      entity-type="business_term"
      size="lg"
      variant="soft"
    />
    <div>
      <h2 id="business-term-about-title">About this business term</h2>
      <p>
        Business terms help create a common understanding across
        {{ branding.organization_short_name }}. Make sure the name and definition are clear,
        accurate and easy to understand.
      </p>
    </div>
  </section>
</template>

<style scoped>
.business-term-sidebar-card {
  min-width: 0;
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.business-term-sidebar-card h2 {
  margin: 0 0 var(--space-4);
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-card-title);
  line-height: var(--line-height-heading);
}
.business-term-about {
  display: grid;
  grid-template-columns: var(--space-7) minmax(0, 1fr);
  align-items: start;
  gap: var(--space-3);
  background: var(--bg-subtle);
  border-color: var(--bg-subtle);
}
.business-term-about__icon.entity-icon {
  /* The fixed badge owns its dimensions; soft-icon padding would push the glyph off centre. */
  display: grid;
  width: var(--space-7);
  height: var(--space-7);
  padding: 0;
  place-items: center;
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--link-color);
}
.business-term-about__icon :deep(.icon) {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.business-term-about h2 {
  margin-bottom: var(--space-2);
}
.business-term-about p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
@media (max-width: 700px) {
  .business-term-sidebar-card {
    padding: var(--space-4);
  }
}
</style>

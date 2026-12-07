<script setup lang="ts">
import EntityIcon from '../shared/EntityIcon.vue';
import { entityForRoute } from '../shared/entityVisuals';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';

const emit = defineEmits<{
  navigate: [route: string];
  support: [];
}>();

const quickLinks = [
  { label: 'Search data products', route: 'products' },
  { label: 'Browse domains', route: 'domains' },
  { label: 'View glossaries', route: 'glossary' },
  { icon: 'document', label: 'Track my requests', route: 'requests' },
];
</script>

<template>
  <aside class="activity-sidebar" aria-label="Marketplace links and help">
    <section class="quick-links-card" aria-labelledby="quick-links-title">
      <h2 id="quick-links-title">Quick links</h2>
      <button
        v-for="link in quickLinks"
        :key="link.route"
        class="quick-link"
        type="button"
        @click="emit('navigate', link.route)"
      >
        <EntityIcon
          v-if="entityForRoute(link.route)"
          :entity-type="entityForRoute(link.route)!"
          size="sm"
        /><MarketplaceIcon v-else :name="link.icon ?? 'arrow'" />
        <span>{{ link.label }}</span>
        <MarketplaceIcon name="arrow" class="quick-link__arrow" />
      </button>
    </section>
    <section class="activity-help-card" aria-labelledby="activity-help-title">
      <span class="activity-help-card__icon" aria-hidden="true">
        <MarketplaceIcon name="help" />
      </span>
      <h2 id="activity-help-title">Need help?</h2>
      <p>Check our documentation or contact the data team.</p>
      <button class="button button-secondary" type="button" @click="emit('support')">
        Get support
      </button>
    </section>
  </aside>
</template>

<style scoped>
.activity-sidebar {
  display: grid;
  gap: var(--space-4);
}

.quick-links-card,
.activity-help-card {
  padding: var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}

.quick-links-card h2,
.activity-help-card h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
  font-weight: 650;
  line-height: 1.3;
}

.quick-links-card h2 {
  margin-bottom: var(--space-3);
}

.quick-link {
  display: grid;
  width: 100%;
  min-height: 48px;
  grid-template-columns: 22px minmax(0, 1fr) 18px;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2);
  border-top: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: 500;
  text-align: left;
}

.quick-link:first-of-type {
  border-top: 0;
}

.quick-link > .icon {
  width: 18px;
  height: 18px;
  color: var(--link-color);
}

.quick-link__arrow {
  width: 16px;
  height: 16px;
  color: var(--fg-muted);
  transform: rotate(-45deg);
  transition: transform var(--motion);
}

.quick-link:hover {
  background: var(--bg-hover);
  color: var(--link-hover);
}

.quick-link:hover .quick-link__arrow {
  color: var(--link-color);
  transform: translateX(2px) rotate(-45deg);
}

.activity-help-card {
  background: linear-gradient(135deg, var(--bg-subtle), var(--bg-surface));
}

.activity-help-card__icon {
  display: grid;
  width: 36px;
  height: 36px;
  place-items: center;
  margin-bottom: var(--space-2);
  border-radius: 50%;
  background: var(--bg-surface);
  color: var(--link-color);
}

.activity-help-card__icon .icon {
  width: 19px;
  height: 19px;
}

.activity-help-card p {
  margin: var(--space-2) 0 var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}

.activity-help-card .button {
  min-height: 38px;
}

:global(:root[data-theme='dark']) .activity-help-card {
  background: linear-gradient(135deg, var(--bg-subtle), var(--bg-surface));
}

@media (max-width: 1180px) {
  .activity-sidebar {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 640px) {
  .activity-sidebar {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

<script setup lang="ts">
import EntityIcon from '../shared/EntityIcon.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';

const emit = defineEmits<{ navigate: [route: string] }>();
</script>

<template>
  <aside class="activity-discovery-card" aria-labelledby="activity-discovery-title">
    <EntityIcon
      class="activity-discovery-card__icon"
      entity-type="data_product"
      size="lg"
      variant="soft"
    />
    <h2 id="activity-discovery-title">Turn data into impact</h2>
    <p>Discover trusted data, request access and collaborate across the organization.</p>
    <a
      href="#products"
      class="activity-discovery-card__link"
      @click.prevent="emit('navigate', 'products')"
    >
      Explore data products
      <MarketplaceIcon name="arrow" />
    </a>
  </aside>
</template>

<style scoped>
.activity-discovery-card {
  display: flex;
  min-height: 128px;
  flex-direction: column;
  align-items: flex-start;
  overflow: hidden;
  padding: var(--space-4) var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background:
    radial-gradient(circle at 100% 0%, var(--activity-discovery-glow), transparent 42%),
    linear-gradient(135deg, var(--bg-surface), var(--activity-discovery-bg));
}

.activity-discovery-card__icon {
  display: grid;
  width: 36px;
  height: 36px;
  place-items: center;
  margin-bottom: var(--space-2);
  border-radius: var(--radius-md);
  background: var(--status-info-bg);
  color: var(--status-info);
}

.activity-discovery-card h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
  font-weight: 650;
  line-height: 1.3;
}

.activity-discovery-card p {
  margin: var(--space-2) 0 var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}

.activity-discovery-card__link {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  margin-top: auto;
  color: var(--link-color);
  font-size: var(--font-size-small);
  font-weight: 650;
  text-decoration: none;
}

.activity-discovery-card__link .icon {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}

.activity-discovery-card__link:hover {
  color: var(--link-hover);
  text-decoration: underline;
}

@media (max-width: 1180px) {
  .activity-discovery-card {
    min-height: 0;
  }
}
</style>

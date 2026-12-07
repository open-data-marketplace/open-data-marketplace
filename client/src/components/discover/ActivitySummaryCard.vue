<script setup lang="ts">
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';

defineProps<{
  icon: string;
  label: string;
  tone: 'viewed' | 'opened' | 'favorites' | 'searches';
  value: number | null;
  loading: boolean;
}>();
</script>

<template>
  <article
    class="activity-stat"
    :class="`activity-stat--${tone}`"
    :aria-busy="loading && value === null"
  >
    <span class="activity-stat__icon" aria-hidden="true">
      <MarketplaceIcon :name="icon" />
    </span>
    <div class="activity-stat__content">
      <template v-if="value !== null">
        <strong class="activity-stat__value">{{ value.toLocaleString() }}</strong>
        <span class="activity-stat__label">{{ label }}</span>
      </template>
      <template v-else-if="loading">
        <span class="activity-skeleton activity-skeleton--value" aria-hidden="true" />
        <span class="activity-skeleton activity-skeleton--label" aria-hidden="true" />
      </template>
      <template v-else>
        <strong class="activity-stat__value" aria-label="Unavailable">—</strong>
        <span class="activity-stat__label">{{ label }}</span>
      </template>
    </div>
  </article>
</template>

<style scoped>
.activity-stat {
  display: flex;
  min-width: 0;
  min-height: 128px;
  gap: var(--space-3);
  padding: var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}

.activity-stat__icon {
  display: grid;
  width: 42px;
  height: 42px;
  flex: 0 0 auto;
  place-items: center;
  border-radius: 50%;
}

.activity-stat__icon .icon {
  width: 20px;
  height: 20px;
}

.activity-stat__content {
  display: grid;
  align-content: start;
  gap: var(--space-1);
  min-width: 0;
}

.activity-stat__value {
  color: var(--fg-heading);
  font-size: 1.75rem;
  font-weight: 700;
  line-height: 1.1;
}

.activity-stat__label {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: 1.35;
}

.activity-stat--viewed .activity-stat__icon {
  background: var(--status-info-bg);
  color: var(--status-info);
}

.activity-stat--opened .activity-stat__icon {
  background: var(--green-050);
  color: var(--green-800);
}

.activity-stat--favorites .activity-stat__icon {
  background: var(--activity-favorites-bg);
  color: var(--activity-favorites);
}

.activity-stat--searches .activity-stat__icon {
  background: var(--status-warning-bg);
  color: var(--status-warning);
}

.activity-skeleton {
  display: block;
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  animation: activity-pulse 1.4s ease-in-out infinite;
}

.activity-skeleton--value {
  width: 52px;
  height: 30px;
}

.activity-skeleton--label {
  width: 110px;
  height: 15px;
}

@keyframes activity-pulse {
  50% {
    opacity: 0.55;
  }
}

@media (max-width: 640px) {
  .activity-stat {
    min-height: 94px;
    align-items: center;
  }
}

:global(:root[data-theme='dark']) .activity-stat--favorites .activity-stat__icon {
  background: var(--activity-favorites-bg);
  color: var(--activity-favorites);
}

@media (prefers-reduced-motion: reduce) {
  .activity-skeleton {
    animation: none;
  }
}
</style>

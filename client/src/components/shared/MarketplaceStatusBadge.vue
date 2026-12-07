<script setup lang="ts">
withDefaults(
  defineProps<{
    label: string;
    tone?: 'neutral' | 'success' | 'warning' | 'danger' | 'info';
    withIndicator?: boolean;
  }>(),
  { tone: 'neutral', withIndicator: false },
);
</script>

<template>
  <span
    class="marketplace-status-badge"
    :class="[
      `marketplace-status-badge--${tone}`,
      { 'marketplace-status-badge--with-indicator': withIndicator },
    ]"
  >
    <span v-if="withIndicator" class="marketplace-status-badge__indicator" aria-hidden="true" />
    <slot name="leading" />
    {{ label }}
  </span>
</template>

<style scoped>
.marketplace-status-badge {
  display: inline-flex;
  min-height: 24px;
  align-items: center;
  gap: var(--space-1);
  padding-inline: var(--space-2);
  border-radius: var(--radius-pill);
  font-size: var(--font-size-badge);
  font-weight: 600;
  white-space: nowrap;
}
.marketplace-status-badge--with-indicator {
  gap: var(--space-2);
}
.marketplace-status-badge__indicator {
  width: 6px;
  height: 6px;
  flex: 0 0 auto;
  border-radius: var(--radius-pill);
  background: currentColor;
}
.marketplace-status-badge--neutral {
  background: var(--status-neutral-bg);
  color: var(--fg-primary);
}
.marketplace-status-badge--success {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.marketplace-status-badge--warning {
  background: var(--status-warning-bg);
  color: var(--status-warning);
}
.marketplace-status-badge--danger {
  background: var(--status-danger-bg);
  color: var(--status-danger);
}
.marketplace-status-badge--info {
  background: var(--status-info-bg);
  color: var(--status-info);
}
</style>

<script setup lang="ts">
import { Check, TriangleAlert, CircleAlert, Minus } from '@lucide/vue';
import { maturityStatusLabels, type MaturityStatus } from './maturityStatus';
import './maturityStatus.css';
defineProps<{ status: MaturityStatus; iconOnly?: boolean }>();
const icons = {
  good: Check,
  watch: TriangleAlert,
  attention: CircleAlert,
  'not-applicable': Minus,
  unavailable: Minus,
};
</script>
<template>
  <span class="maturity-status maturity-status-indicator" :class="`maturity-status--${status}`">
    <component :is="icons[status]" aria-hidden="true" />
    <span :class="{ 'sr-only': iconOnly }">{{ maturityStatusLabels[status] }}</span>
  </span>
</template>
<style scoped>
.maturity-status-indicator {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-1);
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--maturity-status-surface);
  color: var(--maturity-status-color);
  font-size: var(--font-size-badge);
  font-weight: 600;
  white-space: nowrap;
}
.maturity-status-indicator svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  flex: 0 0 auto;
}
</style>

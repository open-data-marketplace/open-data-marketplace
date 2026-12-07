<script setup lang="ts">
import { CheckCircle2, CircleHelp, CircleAlert, TriangleAlert } from '@lucide/vue';
import type { UseCaseOverviewItem } from '../../services/useCases';
import { exposureTones } from './overviewPresentation';
// The server supplies both precedence and monitoring gaps; the browser presents potential dependency exposure.
defineProps<{ item: UseCaseOverviewItem }>();
</script>

<template>
  <details
    class="exposure"
    :class="`exposure--${exposureTones[item.data_quality_exposure.status]}`"
  >
    <summary :aria-label="`${item.name}: ${item.data_quality_exposure.label}. Inspect exposure`">
      <CheckCircle2 v-if="item.data_quality_exposure.status === 'healthy'" aria-hidden="true" />
      <TriangleAlert
        v-else-if="item.data_quality_exposure.status === 'at_risk'"
        aria-hidden="true"
      />
      <CircleAlert
        v-else-if="item.data_quality_exposure.status === 'attention'"
        aria-hidden="true"
      />
      <CircleHelp v-else aria-hidden="true" />
      {{ item.data_quality_exposure.label }}
    </summary>
    <div class="exposure__details">
      <strong>Potential Data Quality exposure</strong>
      <p>Dependency quality requires investigation; it does not confirm business impact.</p>
      <dl>
        <div>
          <dt>Red</dt>
          <dd>{{ item.data_quality_exposure.red_products }}</dd>
        </div>
        <div>
          <dt>Amber</dt>
          <dd>{{ item.data_quality_exposure.amber_products }}</dd>
        </div>
        <div>
          <dt>Green, monitored</dt>
          <dd>{{ item.data_quality_exposure.green_products }}</dd>
        </div>
        <div>
          <dt>Unmonitored</dt>
          <dd>{{ item.data_quality_exposure.unmonitored_products }}</dd>
        </div>
      </dl>
      <p v-if="item.data_quality_exposure.monitoring_gap_products">
        {{ item.data_quality_exposure.monitoring_gap_products }} product(s) have monitoring gaps,
        including any Red/Amber dependencies.
      </p>
      <ul v-if="item.data_quality_products?.length">
        <li v-for="product in item.data_quality_products" :key="product.id">
          <a :href="`#products/${product.id}`">{{ product.name }}</a> · {{ product.rag_status
          }}<span v-if="product.monitoring_gap"> · monitoring gap</span>
        </li>
      </ul>
      <p v-if="!item.data_quality_exposure.total_data_products">
        No visible direct Data Product links are registered.
      </p>
    </div>
  </details>
</template>

<style scoped>
.exposure {
  position: relative;
  color: var(--fg-secondary);
}
.exposure--danger {
  color: var(--status-danger);
}
.exposure--warning {
  color: var(--status-warning);
}
.exposure--success {
  color: var(--status-success);
}
.exposure summary {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  cursor: pointer;
  list-style: none;
  font-weight: var(--font-weight-semibold);
}
.exposure summary::-webkit-details-marker {
  display: none;
}
.exposure summary svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  flex-shrink: 0;
}
.exposure__details {
  position: absolute;
  z-index: 10;
  inset-inline-end: 0;
  top: calc(100% + var(--space-2));
  width: min(20rem, 75vw);
  padding: var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--shadow-xs);
  font-weight: normal;
}
.exposure__details p {
  font-size: var(--font-size-small);
}
.exposure__details dl {
  margin: 0;
}
.exposure__details dl div {
  display: flex;
  justify-content: space-between;
  gap: var(--space-3);
}
</style>

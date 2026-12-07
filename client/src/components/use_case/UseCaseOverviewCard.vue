<script setup lang="ts">
import { ArrowRight, ChevronRight, Coins, Package } from '@lucide/vue';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import {
  type UseCaseOverviewItem,
  useCaseStatusLabels,
  useCaseTypeLabels,
} from '../../services/useCases';
import type { StrategicDriverResponse } from '../../services/generated/strategic_driver_response';
import { importanceLevels, strategicDriverIcons } from './strategyPresentation';
import { businessValueText, businessValueContext } from './overviewPresentation';
import UseCaseExposure from './UseCaseExposure.vue';
// Cards retain each Use Case's actual strategy, benefits and dependency facts from the shared portfolio response.
defineProps<{ item: UseCaseOverviewItem; drivers: StrategicDriverResponse[] }>();
defineEmits<{ navigate: [route: string] }>();
const statusTones = { active: 'success', proposed: 'warning', retired: 'neutral' } as const;
</script>

<template>
  <article
    class="portfolio-card use-case-card"
    :class="{ 'portfolio-card--critical': item.strategic_importance === 'critical' }"
  >
    <header>
      <EntityIconBadge entity-type="use_case" size="small" />
      <div class="portfolio-card__badges use-case-card__badges">
        <MarketplaceStatusBadge
          :class="{
            'strategic-unclassified':
              !item.strategic_importance || item.strategic_importance === 'low',
          }"
          :label="
            item.strategic_importance
              ? importanceLevels[item.strategic_importance].label
              : 'Not yet assessed'
          "
          :tone="
            item.strategic_importance ? importanceLevels[item.strategic_importance].tone : 'neutral'
          "
        /><MarketplaceStatusBadge :label="useCaseTypeLabels[item.type]" /><MarketplaceStatusBadge
          :label="useCaseStatusLabels[item.status]"
          :tone="statusTones[item.status]"
        />
      </div>
    </header>
    <h3>
      <a
        class="use-case-card__main"
        :href="`#use-cases/${item.id}`"
        @click.prevent="$emit('navigate', `use-cases/${item.id}`)"
        >{{ item.name }}</a
      >
    </h3>
    <div class="portfolio-card__drivers">
      <span v-if="item.strategic_drivers?.length" class="driver-chip"
        ><component :is="strategicDriverIcons[item.strategic_drivers[0]!]" aria-hidden="true" />{{
          drivers.find((driver) => driver.code === item.strategic_drivers?.[0])?.name ??
          item.strategic_drivers[0]
        }}</span
      >
      <span v-else class="portfolio-card__missing">No strategic drivers</span>
      <details v-if="(item.strategic_drivers?.length ?? 0) > 1" class="driver-more">
        <summary :aria-label="`Additional strategic drivers for ${item.name}`">
          +{{ item.strategic_drivers!.length - 1 }}
        </summary>
        <ul>
          <li v-for="code in item.strategic_drivers!.slice(1)" :key="code">
            {{ drivers.find((driver) => driver.code === code)?.name ?? code }}
          </li>
        </ul>
      </details>
    </div>
    <p class="portfolio-card__description">{{ item.description }}</p>
    <div class="portfolio-card__value">
      <span class="value-icon"><Coins aria-hidden="true" /></span>
      <div>
        <span class="value-label">Business value</span>
        <div class="value-line">
          <strong
            :title="
              item.business_value_summary.amount
                ? `${item.business_value_summary.amount} ${item.business_value_summary.unit}`
                : undefined
            "
            >{{ businessValueText(item.business_value_summary) }}</strong
          ><small>{{ businessValueContext(item.business_value_summary) }}</small
          ><small v-if="item.business_value_summary.additional_benefits"
            >+{{ item.business_value_summary.additional_benefits }} more</small
          >
        </div>
      </div>
    </div>
    <footer>
      <span class="product-count"
        ><Package aria-hidden="true" />{{ item.linked_data_product_count }} Data
        Products<ChevronRight aria-hidden="true" /></span
      ><UseCaseExposure :item="item" /><a
        class="portfolio-card__arrow"
        :href="`#use-cases/${item.id}`"
        :aria-label="`Open ${item.name}`"
        @click.prevent="$emit('navigate', `use-cases/${item.id}`)"
        ><ArrowRight aria-hidden="true"
      /></a>
    </footer>
  </article>
</template>

<style scoped>
.portfolio-card {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: var(--space-4);
  border: 1px solid var(--border-default);
  border-top: 2px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-heading);
  transition:
    border-color 150ms,
    box-shadow 150ms;
}
.portfolio-card--critical {
  border-top-color: var(--status-danger);
}
.strategic-unclassified {
  background: var(--bg-canvas);
  color: var(--fg-secondary);
}
.portfolio-card:hover {
  border-color: var(--border-hover);
  box-shadow: var(--shadow-xs);
}
.portfolio-card header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-2);
  margin-bottom: var(--space-1);
}
.portfolio-card__badges {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-1);
}
.portfolio-card__badges :deep(.marketplace-status-badge) {
  min-height: 22px;
  padding-inline: var(--space-2);
}
.portfolio-card h3 {
  margin: 0;
  font-size: var(--font-size-body);
  line-height: var(--line-height-heading);
}
.portfolio-card h3 a {
  color: var(--fg-heading);
  text-decoration: none;
}
.portfolio-card h3 a:hover {
  text-decoration: underline;
}
.portfolio-card__drivers {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  min-height: calc(var(--space-4) + var(--space-1));
  margin-top: var(--space-1);
}
.driver-chip {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  padding: 2px var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--bg-canvas);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.driver-chip svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.portfolio-card__description {
  flex: 1;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  margin: var(--space-1) 0 var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-heading);
}
.portfolio-card__missing {
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.portfolio-card__value {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding-block: var(--space-1);
  border-top: 1px solid var(--border-subtle);
}
.value-icon {
  display: grid;
  place-items: center;
  flex: 0 0 var(--space-6);
  width: var(--space-6);
  height: var(--space-6);
  border-radius: var(--radius-pill);
  background: var(--entity-use-case-background);
  color: var(--entity-use-case-color);
}
.value-icon svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.value-label,
.value-line small {
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.value-label {
  line-height: var(--line-height-page-title);
  display: block;
}
.value-line {
  line-height: var(--line-height-page-title);
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.value-line strong {
  font-size: var(--font-size-caption);
  color: var(--fg-heading);
}
.portfolio-card footer {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-3);
  padding-top: var(--space-2);
  border-top: 1px solid var(--border-subtle);
  font-size: var(--font-size-badge);
}
.product-count {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  padding-right: var(--space-3);
  border-right: 1px solid var(--border-default);
}
.product-count svg,
.portfolio-card__arrow svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.portfolio-card__arrow {
  display: grid;
  place-items: center;
  margin-left: auto;
  color: var(--fg-heading);
  min-width: var(--space-5);
  min-height: var(--space-5);
}
.driver-more {
  position: relative;
  font-size: var(--font-size-badge);
  color: var(--fg-secondary);
}
.driver-more summary {
  cursor: pointer;
  list-style: none;
}
.driver-more ul {
  position: absolute;
  z-index: 5;
  width: max-content;
  max-width: 65vw;
  padding: var(--space-3) var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
}
</style>

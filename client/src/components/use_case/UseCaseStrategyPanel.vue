<script setup lang="ts">
import { onMounted, ref } from 'vue';
import type { UseCaseDetailResponse } from '../../services/useCases';
import { getStrategicDrivers } from '../../services/useCases';
import type { StrategicDriverResponse } from '../../services/generated/strategic_driver_response';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import UserLink from '../shared/UserLink.vue';
import { importanceLevels } from './strategyPresentation';
import { formatDate, userName } from '../../utils/presentation';

// Display server-owned assessment facts without calculating criticality from saved benefits.
defineProps<{ useCase: UseCaseDetailResponse }>();
const drivers = ref<StrategicDriverResponse[]>([]);
onMounted(async () => {
  try {
    drivers.value = await getStrategicDrivers();
  } catch {
    /* Stable codes remain readable when reference names are temporarily unavailable. */
  }
});
</script>

<template>
  <section class="uc-card strategy-panel" aria-labelledby="strategy-heading">
    <h2 id="strategy-heading">Strategic importance</h2>
    <MarketplaceStatusBadge
      :label="
        useCase.strategic_importance
          ? importanceLevels[useCase.strategic_importance].label
          : 'Not yet assessed'
      "
      :tone="
        useCase.strategic_importance
          ? importanceLevels[useCase.strategic_importance].tone
          : 'neutral'
      "
      :class="{ 'strategy-unclassified': !useCase.strategic_importance }"
    />
    <dl>
      <div>
        <dt>Strategic drivers</dt>
        <dd>
          <ul v-if="useCase.strategic_drivers?.length">
            <li v-for="code in useCase.strategic_drivers" :key="code">
              {{ drivers.find((driver) => driver.code === code)?.name ?? code }}
            </li>
          </ul>
          <span v-else>None selected</span>
        </dd>
      </div>
      <div>
        <dt>Strategic justification</dt>
        <dd class="strategy-justification">
          {{ useCase.strategic_justification || 'No justification recorded' }}
        </dd>
      </div>
      <div>
        <dt>Last assessment</dt>
        <dd>
          <time v-if="useCase.strategic_assessed_at" :datetime="useCase.strategic_assessed_at">{{
            formatDate(useCase.strategic_assessed_at)
          }}</time
          ><span v-else>Not yet assessed</span>
        </dd>
      </div>
      <div>
        <dt>Assessed by</dt>
        <dd>
          <UserLink
            v-if="useCase.strategic_assessed_by"
            :user-id="useCase.strategic_assessed_by.id"
            :display-name="userName(useCase.strategic_assessed_by)"
          /><span v-else>{{
            useCase.strategic_assessed_at ? 'Assessor unavailable' : 'Not yet assessed'
          }}</span>
        </dd>
      </div>
    </dl>
  </section>
</template>

<style scoped>
.strategy-panel {
  padding: var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.strategy-panel h2 {
  margin: 0 0 var(--space-3);
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-semibold);
}
.strategy-panel dl {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-4);
  margin-bottom: 0;
}
.strategy-panel dt {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  margin-bottom: var(--space-2);
}
.strategy-panel dd {
  margin: 0;
}
.strategy-panel ul {
  margin: 0;
  padding-inline-start: var(--space-4);
}
.strategy-justification {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.strategy-unclassified {
  background: var(--bg-canvas);
  color: var(--fg-secondary);
}
@media (max-width: 560px) {
  .strategy-panel dl {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

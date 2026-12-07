<script setup lang="ts">
import type { DataUseContractMyCompletedReview } from '../../services/dataUseContracts';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import { formatDate } from '../use_case/useCasePresentation';

defineProps<{ tasks: DataUseContractMyCompletedReview[] }>();
</script>

<template>
  <MarketplaceTableSurface
    label="Completed Data Use Contract approval decisions"
    class="completed-task-table"
    compact
  >
    <thead>
      <tr>
        <th scope="col">Use case</th>
        <th scope="col">Data product</th>
        <th scope="col">Domain</th>
        <th scope="col">Decision date</th>
        <th scope="col">Decision</th>
      </tr>
    </thead>
    <tbody>
      <tr v-for="task in tasks" :key="task.approval_id">
        <td>
          <a class="completed-task-table__name" :href="`#use-cases/${task.use_case.id}`">{{
            task.use_case.name
          }}</a>
          <a
            class="completed-task-table__reference"
            :href="`#data-use-contracts/${task.contract_id}`"
          >
            {{ task.reference }}
          </a>
        </td>
        <td>
          <span class="completed-task-table__product">
            <EntityIconBadge entity-type="data_product" size="small" />
            <a :href="`#products/${task.data_product.id}`">{{ task.data_product.name }}</a>
          </span>
        </td>
        <td>{{ task.data_product.domain.name }}</td>
        <td>
          <time v-if="task.decision_date" :datetime="task.decision_date">
            {{ formatDate(task.decision_date) }}
          </time>
          <span v-else>Not recorded</span>
        </td>
        <td>
          <span
            class="completed-task-table__decision"
            :class="`completed-task-table__decision--${task.approval_status}`"
          >
            {{ task.approval_status === 'approved' ? 'Approved' : 'Rejected' }}
          </span>
        </td>
      </tr>
    </tbody>
  </MarketplaceTableSurface>
</template>

<style scoped>
.completed-task-table {
  border-radius: 0;
  border-inline: 0;
}
.completed-task-table :deep(table) {
  min-width: 760px;
}
.completed-task-table :deep(th),
.completed-task-table :deep(td) {
  padding: var(--space-3);
  font-size: var(--font-size-badge);
}
.completed-task-table :deep(th) {
  background: var(--bg-canvas);
  font-weight: var(--font-weight-semibold);
}
.completed-task-table :deep(td) {
  height: var(--space-9);
}
.completed-task-table__name {
  display: block;
  color: var(--fg-heading);
  font-weight: var(--font-weight-semibold);
}
.completed-task-table__reference {
  display: inline-block;
  margin-top: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.completed-task-table__product {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-2);
}
.completed-task-table__product :deep(.entity-icon-badge) {
  flex: 0 0 auto;
  border-radius: var(--radius-pill);
  background: var(--status-info-bg);
  color: var(--status-info);
}
.completed-task-table__decision {
  font-weight: var(--font-weight-semibold);
}
.completed-task-table__decision--approved {
  color: var(--status-success);
}
.completed-task-table__decision--rejected {
  color: var(--status-danger);
}
</style>

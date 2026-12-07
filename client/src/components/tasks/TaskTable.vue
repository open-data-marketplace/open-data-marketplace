<script setup lang="ts">
import type { DataUseContractMyPendingReview } from '../../services/dataUseContracts';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import { formatDate } from '../use_case/useCasePresentation';

defineProps<{ tasks: DataUseContractMyPendingReview[]; disabled: boolean }>();
defineEmits<{ decide: [task: DataUseContractMyPendingReview, decision: 'approve' | 'reject'] }>();
</script>

<template>
  <MarketplaceTableSurface label="Pending approval tasks" class="task-table" compact>
    <colgroup>
      <col class="task-table__case" />
      <col class="task-table__product" />
      <col class="task-table__date" />
      <col class="task-table__date" />
      <col class="task-table__actions" />
    </colgroup>
    <thead>
      <tr>
        <th scope="col">Use case</th>
        <th scope="col">Data product</th>
        <th scope="col">Requested on</th>
        <th scope="col">Needed by</th>
        <th scope="col">Actions</th>
      </tr>
    </thead>
    <tbody>
      <tr v-for="task in tasks" :key="task.approval_id">
        <td>
          <a class="task-name" :href="`#use-cases/${task.use_case.id}`">{{ task.use_case.name }}</a>
          <a class="task-subtitle" :href="`#data-use-contracts/${task.contract_id}`">{{
            task.reference
          }}</a>
        </td>
        <td>
          <div class="task-person">
            <EntityIconBadge entity-type="data_product" size="small" />
            <span
              ><a class="task-name" :href="`#products/${task.data_product.id}`">{{
                task.data_product.name
              }}</a
              ><small>{{ task.data_product.domain.name }}</small></span
            >
          </div>
        </td>
        <td>
          <time :datetime="task.submitted_at">{{ formatDate(task.submitted_at) }}</time>
        </td>
        <td>
          <time :datetime="task.start_date">{{ formatDate(task.start_date) }}</time>
        </td>
        <td>
          <div class="task-actions">
            <button
              type="button"
              class="button button-primary task-approve"
              :aria-label="`Approve ${task.data_product.name} for ${task.reference}`"
              :disabled="disabled"
              @click="$emit('decide', task, 'approve')"
            >
              Approve
            </button>
            <button
              type="button"
              class="button button-secondary task-reject"
              :aria-label="`Reject ${task.data_product.name} for ${task.reference}`"
              :disabled="disabled"
              @click="$emit('decide', task, 'reject')"
            >
              Reject
            </button>
          </div>
        </td>
      </tr>
    </tbody>
  </MarketplaceTableSurface>
</template>

<style scoped>
.task-table {
  border-radius: 0;
  border-inline: 0;
}
.task-table :deep(table) {
  min-width: 760px;
}
.task-table :deep(th),
.task-table :deep(td) {
  padding: var(--space-3);
  font-size: var(--font-size-badge);
}
.task-table :deep(th) {
  background: var(--bg-canvas);
  font-weight: var(--font-weight-semibold);
  overflow-wrap: normal;
}
.task-table :deep(td) {
  height: var(--space-9);
}
.task-table__case {
  width: 25%;
}
.task-table__product {
  width: 25%;
}
.task-table__date {
  width: 14%;
}
.task-table__actions {
  width: 22%;
}
.task-name {
  display: block;
  color: var(--fg-heading);
  font-weight: var(--font-weight-semibold);
}
.task-subtitle {
  display: block;
  margin-top: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.task-person {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}
.task-person small {
  display: block;
  margin-top: var(--space-1);
  color: var(--fg-secondary);
  font-size: inherit;
}
.task-person :deep(.entity-icon-badge) {
  border-radius: var(--radius-pill);
  background: var(--status-info-bg);
  color: var(--status-info);
}
.task-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}
.task-actions :deep(.button) {
  min-height: var(--space-7);
  padding-inline: var(--space-2);
  font-size: var(--font-size-caption);
}
</style>

<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue';
import {
  listDataUseContracts,
  type DataUseContractOverviewPage,
} from '../../services/dataUseContracts';
import {
  dataUseContractStatusLabels,
  dataUseContractStatusTones,
} from '../data_use_contract/dataUseContractStatuses';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import UserLink from '../shared/UserLink.vue';
import { formatDate } from '../use_case/useCasePresentation';

const props = defineProps<{ productId: number }>();
const result = ref<DataUseContractOverviewPage | null>(null);
const loading = ref(true);
const error = ref('');
const page = ref(1);
const pageSize = 5;
let requestId = 0;

async function load() {
  const current = ++requestId;
  loading.value = true;
  error.value = '';
  try {
    const response = await listDataUseContracts(
      {
        dataProductId: props.productId,
        useCaseId: null,
        search: '',
        status: null,
        domainId: null,
        page: page.value,
        pageSize,
        sortBy: 'submitted_at',
        sortDirection: 'desc',
      },
      false,
    );
    if (current === requestId) result.value = response;
  } catch (caught) {
    if (current === requestId)
      error.value = caught instanceof Error ? caught.message : 'Unable to load data use contracts.';
  } finally {
    if (current === requestId) loading.value = false;
  }
}
watch(
  () => props.productId,
  () => {
    page.value = 1;
    result.value = null;
    void load();
  },
  { immediate: true },
);
onBeforeUnmount(() => {
  requestId++;
});
function changePage(value: number) {
  page.value = value;
  void load();
}
</script>

<template>
  <section
    class="product-contracts"
    aria-labelledby="product-contracts-heading"
    :aria-busy="loading"
  >
    <header>
      <h2 id="product-contracts-heading">
        Data use contracts{{ result ? ` (${result.total})` : '' }}
      </h2>
      <p>Contracts that include this data product. All signed-in users can read these contracts.</p>
    </header>
    <p v-if="loading" class="product-contracts__state" role="status">
      Loading data use contracts...
    </p>
    <div v-else-if="error" class="product-contracts__state">
      <p role="alert">
        {{ error }}
      </p>
      <button type="button" class="button button-secondary" @click="load">Retry contracts</button>
    </div>
    <div v-else-if="result && !result.items.length" class="product-contracts__state">
      <h3>{{ result.total ? 'No contracts on this page' : 'No data use contracts yet' }}</h3>
      <p>
        {{
          result.total
            ? 'Return to the first page to see readable contracts.'
            : 'There are no Data Use Contracts linked to this data product.'
        }}
      </p>
      <button v-if="result.total" type="button" class="text-link" @click="changePage(1)">
        Go to first page
      </button>
    </div>
    <template v-else-if="result">
      <MarketplaceTableSurface label="Data product data use contracts" compact>
        <colgroup>
          <col class="product-contracts__id" />
          <col class="product-contracts__case" />
          <col class="product-contracts__purpose" />
          <col class="product-contracts__status" />
          <col class="product-contracts__requester" />
          <col class="product-contracts__date" />
          <col class="product-contracts__date" />
          <col class="product-contracts__date" />
        </colgroup>
        <thead>
          <tr>
            <th scope="col">Contract ID</th>
            <th scope="col">Use case</th>
            <th scope="col">Purpose</th>
            <th scope="col">Status</th>
            <th scope="col">Requested by</th>
            <th scope="col">Submitted at</th>
            <th scope="col">Start date</th>
            <th scope="col">End date</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="contract in result.items" :key="contract.id">
            <td>
              <a class="text-link" :href="`#data-use-contracts/${contract.id}`">{{
                contract.reference
              }}</a>
            </td>
            <td>
              <a :href="`#use-cases/${contract.use_case.id}`">{{ contract.use_case.name }}</a>
            </td>
            <td>{{ contract.purpose }}</td>
            <td>
              <MarketplaceStatusBadge
                :label="dataUseContractStatusLabels[contract.status]"
                :tone="dataUseContractStatusTones[contract.status]"
                with-indicator
              />
            </td>
            <td>
              <UserLink
                :user-id="contract.submitted_by.id"
                :display-name="contract.submitted_by.display_name"
                show-avatar
              />
            </td>
            <td>
              <time :datetime="contract.submitted_at">{{ formatDate(contract.submitted_at) }}</time>
            </td>
            <td>
              <time :datetime="contract.start_date">{{ formatDate(contract.start_date) }}</time>
            </td>
            <td>
              <time v-if="contract.end_date" :datetime="contract.end_date">{{
                formatDate(contract.end_date)
              }}</time
              ><span v-else aria-label="No end date">—</span>
            </td>
          </tr>
        </tbody>
      </MarketplaceTableSurface>
      <TechnicalMetadataPagination
        v-if="result.total > pageSize"
        :offset="(page - 1) * pageSize"
        :count="result.items.length"
        :total="result.total"
        :page-size="pageSize"
        singular="contract"
        plural="contracts"
        :loading="loading"
        @page="changePage"
      />
    </template>
  </section>
</template>

<style scoped>
.product-contracts {
  min-width: 0;
}
.product-contracts h2 {
  margin: 0;
  font-size: var(--font-size-card-title);
}
.product-contracts header p,
.product-contracts__state {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.product-contracts header p {
  margin: var(--space-2) 0 var(--space-5);
}
.product-contracts__state {
  padding-block: var(--space-4);
}
.product-contracts__state h3 {
  margin: 0 0 var(--space-1);
  color: var(--fg-heading);
  font-size: var(--font-size-body);
}
.product-contracts__person {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.product-contracts :deep(table) {
  min-width: 1040px;
  font-size: var(--font-size-small);
}
.product-contracts :deep(td:first-child) {
  white-space: nowrap;
}
.product-contracts__id {
  width: 9%;
}
.product-contracts__case {
  width: 18%;
}
.product-contracts__purpose {
  width: 20%;
}
.product-contracts__status {
  width: 12%;
}
.product-contracts__requester {
  width: 14%;
}
.product-contracts__date {
  width: 9%;
}
</style>

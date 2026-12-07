<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue';
import { FileText } from '@lucide/vue';
import { anonymousVisitor, requestSignIn } from '../../services/accessState';
import {
  listDataUseContracts,
  type DataUseContractOverviewPage,
} from '../../services/dataUseContracts';
import DataUseContractProductChips from '../data_use_contract/DataUseContractProductChips.vue';
import {
  dataUseContractStatusLabels,
  dataUseContractStatusTones,
} from '../data_use_contract/dataUseContractStatuses';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import UserLink from '../shared/UserLink.vue';
import { formatDate } from './useCasePresentation';

const props = defineProps<{ useCaseId: number; isAdmin: boolean }>();
const emit = defineEmits<{ navigate: [route: string] }>();
const result = ref<DataUseContractOverviewPage | null>(null);
const loading = ref(true);
const error = ref('');
const page = ref(1);
const pageSize = 5;
let requestId = 0;

// Contract records require sign-in; public Use Case browsing must not issue protected reads.
async function load() {
  const current = ++requestId;
  if (anonymousVisitor.value) {
    loading.value = false;
    result.value = null;
    error.value = '';
    return;
  }
  loading.value = true;
  error.value = '';
  try {
    const response = await listDataUseContracts(
      {
        useCaseId: props.useCaseId,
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
  () => [props.useCaseId, anonymousVisitor.value],
  () => {
    page.value = 1;
    result.value = null;
    void load();
  },
  { immediate: true },
);
// Leaving the panel invalidates any pending response from its previous identity or Use Case.
onBeforeUnmount(() => {
  requestId++;
});
// Fetch only the requested page of readable contracts.
function changePage(value: number) {
  page.value = value;
  void load();
}
</script>

<template>
  <section class="uc-card" aria-labelledby="uc-contracts-heading" :aria-busy="loading">
    <header class="uc-section-header">
      <FileText aria-hidden="true" />
      <div>
        <h2 id="uc-contracts-heading" tabindex="-1">
          Data use contracts{{ result ? ` (${result.total})` : '' }}
        </h2>
        <p>Data use contracts that request access to data products for this use case.</p>
        <p v-if="!anonymousVisitor" class="uc-visibility-note">
          All signed-in users can read these contracts.
        </p>
      </div>
      <a
        v-if="result && result.total > pageSize"
        :href="`#data-use-contracts?use_case_id=${useCaseId}`"
        >View all <span aria-hidden="true">→</span></a
      >
    </header>
    <div v-if="anonymousVisitor" class="uc-inline-state">
      <p>
        <button type="button" class="text-link" @click="requestSignIn(`use-cases/${useCaseId}`)">
          Sign in
        </button>
        to view data use contracts for this use case.
      </p>
    </div>
    <p v-else-if="loading" class="uc-inline-state" role="status">Loading data use contracts...</p>
    <div v-else-if="error" class="uc-inline-state">
      <p role="alert">
        {{ error }}
      </p>
      <button type="button" class="text-link" @click="load">Retry contracts</button>
    </div>
    <div v-else-if="result && !result.items.length" class="uc-inline-state">
      <h3>{{ result.total ? 'No contracts on this page' : 'No data use contracts yet' }}</h3>
      <p>
        {{
          result.total
            ? 'Return to the first page to see readable contracts.'
            : 'Create a Data Use Contract to request access to data products for this use case. Only contracts you can read appear here.'
        }}
      </p>
      <button v-if="result.total" type="button" class="text-link" @click="changePage(1)">
        Go to first page
      </button>
      <button
        v-else
        type="button"
        class="button button-secondary"
        @click="emit('navigate', `data-use-contracts/request?useCaseId=${useCaseId}`)"
      >
        Create Data Use Contract
      </button>
    </div>
    <template v-else-if="result">
      <MarketplaceTableSurface
        label="Use case data use contracts"
        class="uc-related-table uc-contract-table"
        compact
      >
        <colgroup>
          <col class="uc-contract-id" />
          <col class="uc-contract-purpose" />
          <col class="uc-contract-products" />
          <col class="uc-contract-status" />
          <col class="uc-contract-user" />
          <col class="uc-contract-date" />
          <col class="uc-contract-date" />
          <col class="uc-contract-date" />
        </colgroup>
        <thead>
          <tr>
            <th scope="col">ID</th>
            <th scope="col">Purpose</th>
            <th scope="col">Data products</th>
            <th scope="col">Status</th>
            <th scope="col">Submitted by</th>
            <th scope="col">Submitted at</th>
            <th scope="col">Start date</th>
            <th scope="col">End date</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="contract in result.items" :key="contract.id">
            <td class="uc-reference">
              <a class="text-link" :href="`#data-use-contracts/${contract.id}`">{{
                contract.reference
              }}</a>
            </td>
            <td>
              <span class="uc-clamp" tabindex="0" :title="contract.purpose">{{
                contract.purpose
              }}</span>
            </td>
            <td><DataUseContractProductChips :products="contract.data_products" /></td>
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
.uc-contract-id {
  width: 8%;
}
.uc-contract-purpose {
  width: 18%;
}
.uc-contract-products {
  width: 19%;
}
.uc-contract-status {
  width: 12%;
}
.uc-contract-user {
  width: 13%;
}
.uc-contract-date {
  width: 10%;
}
.uc-reference {
  color: var(--fg-secondary);
  white-space: nowrap;
}
</style>

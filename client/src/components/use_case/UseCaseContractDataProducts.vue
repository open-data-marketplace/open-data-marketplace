<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue';
import EntityIcon from '../shared/EntityIcon.vue';
import {
  listUseCaseContractDataProducts,
  type UseCaseContractDataProductPage,
} from '../../services/useCases';
import { DATA_PRODUCT_STATUSES } from '../data_product/dataProductStatuses';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import UserLink from '../shared/UserLink.vue';
import { userName } from './useCasePresentation';

const props = defineProps<{ useCaseId: number }>();
const result = ref<UseCaseContractDataProductPage | null>(null);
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
    const response = await listUseCaseContractDataProducts(
      props.useCaseId,
      (page.value - 1) * pageSize,
      pageSize,
    );
    if (current === requestId) result.value = response;
  } catch (caught) {
    if (current === requestId)
      error.value = caught instanceof Error ? caught.message : 'Unable to load data products.';
  } finally {
    if (current === requestId) loading.value = false;
  }
}
watch(
  () => props.useCaseId,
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
  <section class="uc-card" aria-labelledby="uc-products-heading" :aria-busy="loading">
    <header class="uc-section-header">
      <EntityIcon entity-type="data_product" size="lg" />
      <div>
        <h2 id="uc-products-heading" tabindex="-1">
          Data products{{ result ? ` (${result.total})` : '' }}
        </h2>
        <p>Data products used in data use contracts for this use case.</p>
      </div>
      <a href="#products">Browse all data products <span aria-hidden="true">→</span></a>
    </header>
    <p v-if="loading" class="uc-inline-state" role="status">Loading data products...</p>
    <div v-else-if="error" class="uc-inline-state">
      <p role="alert">
        {{ error }}
      </p>
      <button type="button" class="text-link" @click="load">Retry data products</button>
    </div>
    <div v-else-if="result && !result.items.length" class="uc-inline-state">
      <h3>
        {{
          result.total ? 'No data products on this page' : 'No data products through contracts yet'
        }}
      </h3>
      <p>
        {{
          result.total
            ? 'Return to the first page to see readable products.'
            : 'Products appear here when they are included in a Data Use Contract you can read for this use case. Direct discovery links are not included.'
        }}
      </p>
      <button v-if="result.total" type="button" class="text-link" @click="changePage(1)">
        Go to first page
      </button>
    </div>
    <template v-else-if="result">
      <MarketplaceTableSurface
        label="Use case contract data products"
        class="uc-related-table uc-product-table"
        compact
      >
        <colgroup>
          <col class="uc-product-name" />
          <col class="uc-product-domain" />
          <col class="uc-product-type" />
          <col class="uc-product-frequency" />
          <col class="uc-product-status" />
          <col class="uc-product-owner" />
          <col class="uc-product-count" />
        </colgroup>
        <thead>
          <tr>
            <th scope="col">Name</th>
            <th scope="col">Domain</th>
            <th scope="col">Type</th>
            <th scope="col">Update frequency</th>
            <th scope="col">Status</th>
            <th scope="col">Owner</th>
            <th scope="col">Used in contracts</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="product in result.items" :key="product.id">
            <td>
              <a class="uc-product-link" :href="`#products/${product.id}`"
                ><EntityIconBadge entity-type="data_product" size="small" /><span>{{
                  product.name
                }}</span></a
              >
            </td>
            <td>
              <a :href="`#domains/${product.domain.id}`">{{ product.domain.name }}</a>
            </td>
            <td>{{ product.type }}</td>
            <td>{{ product.update_frequency }}</td>
            <td>
              <MarketplaceStatusBadge
                :label="DATA_PRODUCT_STATUSES[product.status].label"
                :tone="
                  product.status === 'published'
                    ? 'success'
                    : product.status === 'build'
                      ? 'info'
                      : 'neutral'
                "
              />
            </td>
            <td>
              <UserLink
                :user-id="product.owner.id"
                :display-name="userName(product.owner)"
                show-avatar
              />
            </td>
            <td>
              <MarketplaceStatusBadge
                :label="String(product.contract_count)"
                tone="info"
                :title="`${product.contract_count} ${product.contract_count === 1 ? 'contract' : 'contracts'} for this use case that you can read`"
              />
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
        singular="data product"
        plural="data products"
        :loading="loading"
        @page="changePage"
      />
    </template>
  </section>
</template>

<style scoped>
.uc-product-name {
  width: 23%;
}
.uc-product-domain {
  width: 10%;
}
.uc-product-type {
  width: 17%;
}
.uc-product-frequency {
  width: 12%;
}
.uc-product-status {
  width: 10%;
}
.uc-product-owner {
  width: 16%;
}
.uc-product-count {
  width: 12%;
}
.uc-product-link {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--fg-heading);
  font-weight: var(--font-weight-semibold);
}
.uc-product-link :deep(.entity-icon-badge) {
  width: var(--space-5);
  height: var(--space-5);
  flex: 0 0 var(--space-5);
}
.uc-product-link :deep(svg) {
  width: var(--space-4);
  height: var(--space-4);
}
</style>

<script setup lang="ts">
import MarketplacePage from '../shared/MarketplacePage.vue';
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import MarketplaceCard from './MarketplaceCard.vue';
import { getDataProduct, type DataProduct } from '../../services/dataProducts';
import {
  favoriteIds,
  favoritePending,
  favoritesLoading,
  favoritesReadError,
  refreshFavorites,
  setDataProductFavorite,
} from '../../services/dataProductActions';

const emit = defineEmits<{ navigate: [route: string] }>();
const products = ref<DataProduct[]>([]);
const ready = ref(false);
const loading = ref(false);
const error = ref('');
let sequence = 0;
async function loadProducts() {
  // Metadata failures remain explicit; they never masquerade as an empty Saved collection.
  const current = ++sequence;
  const ids = [...favoriteIds.value];
  products.value = products.value.filter((product) => ids.includes(product.id));
  if (!ids.length) {
    error.value = '';
    loading.value = false;
    return;
  }
  loading.value = true;
  error.value = '';
  try {
    const records = await Promise.all(ids.map((id) => getDataProduct(id)));
    if (current === sequence) products.value = records;
  } catch {
    if (current === sequence)
      error.value =
        'Saved product details could not be loaded. Your favorites have not been removed.';
  } finally {
    if (current === sequence) loading.value = false;
  }
}
async function reload() {
  // Refresh the server-owned identities first, then resolve their real catalogue records.
  try {
    await refreshFavorites();
  } catch {
    /* Shared read-error feedback retains the recovery action. */
  }
  ready.value = true;
}
async function remove(id: number) {
  // Do not remove the card until its account-owned deletion is acknowledged.
  error.value = '';
  try {
    await setDataProductFavorite(id, false);
  } catch {
    error.value = 'Unable to remove this favorite. Please retry.';
  }
}
watch(favoriteIds, loadProducts, { deep: true });
onMounted(reload);
onBeforeUnmount(() => {
  sequence++;
});
</script>
<template>
  <MarketplacePage
    class="catalog-page"
    aria-labelledby="saved-products-title"
    hero-family="product"
    breadcrumb-route="saved"
    ><template #header
      ><MarketplacePageHeader
        embedded
        title="My products"
        title-id="saved-products-title"
        :show-brand-statement="false"
    /></template>

    <p v-if="!ready || favoritesLoading || loading" role="status">Loading saved products…</p>
    <div v-if="favoritesReadError || error" class="empty-state" role="alert">
      <p>{{ favoritesReadError || error }}</p>
      <button
        class="button button-secondary"
        type="button"
        @click="favoritesReadError ? reload() : loadProducts()"
      >
        Retry saved products
      </button>
    </div>
    <div v-if="products.length" class="card-grid">
      <div v-for="product in products" :key="product.id">
        <MarketplaceCard
          :item="{
            kind: 'product',
            id: String(product.id),
            name: product.name,
            description: product.definition,
            icon: product.icon,
            status: product.certification_status ? 'Certified' : 'Not certified',
            domain: 'Data product',
            date: new Date(product.last_updated).toLocaleDateString('en-GB'),
          }"
          @navigate="emit('navigate', $event)"
        />
        <button
          class="button button-secondary"
          type="button"
          :disabled="favoritePending.has(product.id)"
          :aria-label="`Remove ${product.name} from favorites`"
          @click="remove(product.id)"
        >
          {{ favoritePending.has(product.id) ? 'Removing…' : 'Remove from favorites' }}
        </button>
      </div>
    </div>
    <div
      v-else-if="ready && !loading && !favoritesLoading && !favoritesReadError && !error"
      class="empty-state marketplace-empty-panel"
    >
      <h3 class="marketplace-empty-heading">No saved products yet.</h3>
      <a
        class="button button-secondary"
        href="#products"
        @click.prevent="emit('navigate', 'products')"
        >Browse data products</a
      >
    </div>
  </MarketplacePage>
</template>

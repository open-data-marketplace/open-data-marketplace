<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import type { Domain } from '../../services/domains';
import { queryDataProducts } from '../../services/dataProducts';
import { getGlossaryTermCount, listGlossaries } from '../../services/glossaries';
import DomainIconBadge from './DomainIconBadge.vue';
import DomainSubdomainPreview from './DomainSubdomainPreview.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';

const props = withDefaults(
  defineProps<{ domains: Domain[]; loading?: boolean; error?: string }>(),
  { loading: false, error: '' },
);
defineEmits<{ retry: [] }>();
const productCounts = ref<Map<number, number> | null>(null);
const termCounts = ref<Map<number, number> | null>(null);
const countsError = ref('');
const activePreviewId = ref<number | null>(null);
const countsLoading = computed(
  () =>
    !props.loading &&
    !props.error &&
    props.domains.length > 0 &&
    productCounts.value === null &&
    !countsError.value,
);
let generation = 0;
onBeforeUnmount(() => generation++);

async function loadCounts() {
  // Use catalogue aggregates and glossary totals, never full product or term downloads.
  const current = ++generation;
  activePreviewId.value = null;
  productCounts.value = null;
  termCounts.value = null;
  countsError.value = '';
  if (props.loading || props.error || !props.domains.length) return;
  const ids = new Set(props.domains.map((domain) => domain.id));
  try {
    const [products, glossaries] = await Promise.all([
      queryDataProducts({ domainIds: [...ids].map(String), limit: 1 }),
      listGlossaries('terms'),
    ]);
    const childGlossaries = glossaries.filter((glossary) => ids.has(glossary.domain_id));
    const totals = await Promise.all(
      childGlossaries.map((glossary) => getGlossaryTermCount(glossary.id)),
    );
    if (current !== generation) return;
    const terms = new Map<number, number>();
    childGlossaries.forEach((glossary, index) => {
      terms.set(glossary.domain_id, (terms.get(glossary.domain_id) ?? 0) + totals[index]);
    });
    productCounts.value = new Map(
      products.facets.domains.map((domain) => [domain.id, domain.count]),
    );
    termCounts.value = terms;
  } catch {
    if (current === generation) countsError.value = 'Subdomain counts could not be loaded.';
  }
}

function metricLabel(counts: Map<number, number> | null, id: number, noun: string) {
  if (counts === null) return countsError.value ? `${noun}s unavailable` : 'Loading...';
  const count = counts.get(id) ?? 0;
  return `${count.toLocaleString()} ${noun}${count === 1 ? '' : 's'}`;
}

function closePreview(id: number) {
  // An outgoing tile must not dismiss a different child's newly focused preview.
  if (activePreviewId.value === id) activePreviewId.value = null;
}

watch([() => props.domains, () => props.loading, () => props.error], () => void loadCounts(), {
  immediate: true,
});
</script>

<template>
  <section
    class="domain-subdomains"
    aria-labelledby="domain-subdomains-title"
    :aria-busy="loading || countsLoading"
  >
    <header class="domain-subdomains__header">
      <h2 id="domain-subdomains-title">Subdomains</h2>
      <p v-if="!loading && !error">
        This domain contains {{ domains.length }}
        {{ domains.length === 1 ? 'subdomain' : 'subdomains' }}.
      </p>
    </header>
    <p v-if="error" class="domain-subdomains__state" role="alert">
      Domain hierarchy could not be loaded.
      <button type="button" class="text-link" @click="$emit('retry')">Retry</button>
    </p>
    <p v-else-if="loading" class="domain-subdomains__state" role="status">Loading subdomains...</p>
    <template v-else-if="domains.length">
      <p v-if="countsError" class="domain-subdomains__state" role="alert">
        {{ countsError }}
        <button type="button" class="text-link" @click="loadCounts">Retry</button>
      </p>
      <p v-else-if="countsLoading" class="sr-only" role="status">Loading subdomain counts...</p>
      <div class="domain-subdomains__grid">
        <DomainSubdomainPreview
          v-for="child in domains"
          :key="child.id"
          :active-id="activePreviewId"
          :domain="child"
          :product-count="productCounts ? (productCounts.get(child.id) ?? 0) : undefined"
          :term-count="termCounts ? (termCounts.get(child.id) ?? 0) : undefined"
          @open="activePreviewId = child.id"
          @close="closePreview(child.id)"
        >
          <template #default="{ triggerProps, open }">
            <a
              v-bind="triggerProps"
              class="domain-subdomain-tile"
              :class="{ 'domain-subdomain-tile--active': open }"
              :href="`#domains/${child.id}`"
            >
              <DomainIconBadge size="small" />
              <span class="domain-subdomain-tile__content">
                <strong class="domain-subdomain-tile__name">{{ child.name }}</strong>
                <span>{{ metricLabel(productCounts, child.id, 'data product') }}</span>
                <span>{{ metricLabel(termCounts, child.id, 'business term') }}</span>
              </span>
              <MarketplaceIcon
                name="arrow"
                class="domain-subdomain-tile__arrow"
                aria-hidden="true"
              />
            </a>
          </template>
        </DomainSubdomainPreview>
      </div>
    </template>
    <p v-else class="domain-subdomains__state">No subdomains have been added to this domain.</p>
  </section>
</template>

<style scoped>
.domain-subdomains {
  container-type: inline-size;
  min-width: 0;
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.domain-subdomains__header {
  display: grid;
  gap: var(--space-1);
  margin-bottom: var(--space-4);
}
.domain-subdomains__header h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-semibold);
}
.domain-subdomains__header p,
.domain-subdomains__state {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.domain-subdomains__state {
  padding-block: var(--space-3);
}
.domain-subdomains__grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-3);
}
.domain-subdomain-tile {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-3);
  min-width: 0;
  min-height: calc(var(--space-9) + var(--space-5));
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  color: var(--fg-primary);
  text-decoration: none;
}
.domain-subdomain-tile:hover {
  border-color: var(--border-hover);
  background: var(--bg-subtle);
}
.domain-subdomain-tile--active,
.domain-subdomain-tile--active:hover {
  border-color: var(--link-color);
  background: color-mix(in srgb, var(--link-color) 6%, var(--bg-surface));
}
.domain-subdomain-tile:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.domain-subdomain-tile__content {
  display: grid;
  min-width: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
}
.domain-subdomain-tile__name {
  color: var(--fg-heading);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.domain-subdomain-tile__arrow {
  width: var(--entity-icon-sm);
  height: var(--entity-icon-sm);
  color: var(--link-color);
}
@container (max-width: 720px) {
  .domain-subdomains__grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 1100px) {
  .domain-subdomains__grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 640px) {
  .domain-subdomains {
    padding: var(--space-4);
  }
  .domain-subdomains__grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
@container (max-width: 480px) {
  .domain-subdomains__grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

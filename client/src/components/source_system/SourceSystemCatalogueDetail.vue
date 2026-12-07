<script setup lang="ts">
import MarketplacePage from '../shared/MarketplacePage.vue';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { sourceSystemBreadcrumbs } from '../asset/assetBreadcrumbs';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import UserLink from '../shared/UserLink.vue';
import {
  getSourceCatalogueSystem,
  sourceTypeLabel,
  type ExplorerSource,
} from '../../services/sourceSystems';
import { getApplicationDomain, type ApplicationDomain } from '../../services/applicationDomains';

const props = defineProps<{ systemId: number }>();
const emit = defineEmits<{ navigate: [route: string] }>();
const source = ref<ExplorerSource | null>(null);
// The catalogue root uses its loaded identity without adding a fabricated parent Asset.
const physicalBreadcrumbs = computed(() => sourceSystemBreadcrumbs(source.value?.name));
const domain = ref<ApplicationDomain>();
const loading = ref(false);
const error = ref('');
let revision = 0;
async function load() {
  // Public and signed-in source reads share a catalogue route without exposing management settings.
  const current = ++revision;
  loading.value = true;
  error.value = '';
  source.value = null;
  domain.value = undefined;
  try {
    const record = await getSourceCatalogueSystem(props.systemId);
    const context =
      record.application_domain_id == null
        ? undefined
        : await getApplicationDomain(record.application_domain_id);
    if (current === revision) {
      source.value = record;
      domain.value = context;
    }
  } catch {
    if (current === revision)
      error.value = 'This source system could not be loaded. Please try again.';
  } finally {
    if (current === revision) loading.value = false;
  }
}
watch(() => props.systemId, load, { immediate: true });
onBeforeUnmount(() => {
  revision++;
});
</script>
<template>
  <MarketplacePage
    class="source-system-catalogue-detail"
    hero-family="source-system"
    :hero-visible="!!(source && !loading && !error)"
    :breadcrumb-hierarchy="source?.source_type !== 'soda'"
    :breadcrumbs="
      source?.source_type !== 'soda'
        ? physicalBreadcrumbs
        : [
            { label: 'Home', href: '#discover' },
            { label: 'Application domains', href: '#application-domains' },
            { label: source?.name ?? 'Source system' },
          ]
    "
    ><template #header
      ><MarketplacePageHeader
        v-if="source"
        embedded
        hero-family="source-system"
        :title="source.name"
        :description="source.description ?? undefined"
        :show-brand-statement="false"
    /></template>

    <p v-if="loading" role="status">Loading source system...</p>
    <div v-else-if="error" role="alert">
      <p>{{ error }}</p>
      <button type="button" class="button button-secondary" @click="load">
        Retry loading source system
      </button>
    </div>
    <!-- The standalone page already names the source in its hero; keep its facts compact here. -->
    <section v-else-if="source" class="source-system-facts" aria-label="Source system details">
      <dl>
        <div v-if="source.application_owner_id != null">
          <dt>Application owner</dt>
          <dd>
            <UserLink
              :user-id="source.application_owner_id"
              display-name="View owner"
              show-avatar
            />
          </dd>
        </div>
        <div>
          <dt>Status</dt>
          <dd>{{ source.is_active ? 'Active' : 'Inactive' }}</dd>
        </div>
        <div>
          <dt>Source type</dt>
          <dd>{{ sourceTypeLabel(source.source_type) }}</dd>
        </div>
        <div>
          <dt>Application domain</dt>
          <dd>
            <a
              v-if="domain"
              :href="`#application-domains/${domain.id}`"
              @click.prevent="emit('navigate', `application-domains/${domain.id}`)"
              >{{ domain.name }}</a
            ><span v-else>No Application Domain</span>
          </dd>
        </div>
        <div v-if="source.data_domain_id !== undefined">
          <dt>Data domain</dt>
          <dd>
            {{
              source.data_domain_name ??
              (source.data_domain_id == null
                ? 'Enterprise Shared Capability'
                : 'View source details')
            }}
          </dd>
        </div>
        <div v-if="source.asset_count !== undefined">
          <dt>Data assets</dt>
          <dd>{{ source.asset_count }}</dd>
        </div>
      </dl>
    </section>
  </MarketplacePage>
</template>
<style scoped>
.source-system-catalogue-detail {
  padding-block: var(--space-5) var(--space-9);
}
.source-system-facts {
  padding: var(--space-5);
  background: var(--bg-surface);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
}
.source-system-facts dl {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-5);
  margin: 0;
}
.source-system-facts dt {
  margin-bottom: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.source-system-facts dd {
  margin: 0;
  overflow-wrap: anywhere;
}
@media (max-width: 900px) {
  .source-system-facts dl {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 600px) {
  .source-system-facts dl {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

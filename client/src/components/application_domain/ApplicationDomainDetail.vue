<script setup lang="ts">
import MarketplacePage from '../shared/MarketplacePage.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import ApplicationDomainCustodiansPanel from './ApplicationDomainCustodiansPanel.vue';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import UserLink from '../shared/UserLink.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import { sourceTypeLabel } from '../../services/sourceSystems';
import {
  getApplicationDomain,
  getApplicationDomainCustodians,
  listApplicationDomainSourceSystems,
  type ApplicationDomain,
  type ApplicationDomainCustodians,
  type ApplicationDomainSourceSystemPage,
} from '../../services/applicationDomains';

const props = withDefaults(
  defineProps<{ domainId: number; activeTab?: 'overview' | 'custodians' | 'source-systems' }>(),
  { activeTab: 'overview' },
);
const emit = defineEmits<{ navigate: [route: string] }>();
// Page metadata and contacts have independent failure states so contact loading can be retried.
const domain = ref<ApplicationDomain | null>(null);
const contacts = ref<ApplicationDomainCustodians | null>(null);
const loading = ref(true);
const error = ref('');
const contactsLoading = ref(true);
const contactsError = ref(false);
let requestId = 0;
let contactRequestId = 0;
const sources = ref<ApplicationDomainSourceSystemPage | null>(null);
const sourcesLoading = ref(true);
const sourcesError = ref(false);
const sourceOffset = ref(0);
const sourceLimit = computed(() => (props.activeTab === 'overview' ? 5 : 20));
let sourceRequestId = 0;
const breadcrumbs = computed(() => [
  { label: 'Home', href: '#discover' },
  { label: 'Application domains', href: '#application-domains' },
  {
    label: domain.value?.name ?? 'Application domain',
    href:
      domain.value && props.activeTab !== 'overview'
        ? `#application-domains/${props.domainId}`
        : undefined,
  },
  ...(props.activeTab === 'custodians' ? [{ label: 'Responsibilities' }] : []),
  ...(props.activeTab === 'source-systems' ? [{ label: 'Source systems' }] : []),
]);

async function loadSources() {
  // Keep source failures independent from contacts and discard responses for an earlier route.
  const current = ++sourceRequestId;
  sourcesLoading.value = true;
  sourcesError.value = false;
  try {
    const result = await listApplicationDomainSourceSystems(
      props.domainId,
      sourceOffset.value,
      sourceLimit.value,
    );
    if (current === sourceRequestId) sources.value = result;
  } catch {
    if (current === sourceRequestId) sourcesError.value = true;
  } finally {
    if (current === sourceRequestId) sourcesLoading.value = false;
  }
}

function changeSourcePage(offset: number) {
  // Page through direct associations without losing the selected application domain.
  sourceOffset.value = offset;
  void loadSources();
}

async function loadContacts() {
  // Discard old-domain results after navigation and keep a failed contact request retryable.
  const current = ++contactRequestId;
  contactsLoading.value = true;
  contactsError.value = false;
  try {
    const result = await getApplicationDomainCustodians(props.domainId);
    if (current === contactRequestId) contacts.value = result;
  } catch {
    if (current === contactRequestId) contactsError.value = true;
  } finally {
    if (current === contactRequestId) contactsLoading.value = false;
  }
}
async function loadDomain() {
  // A domain's identity must resolve before displaying its responsibility-management screen.
  const current = ++requestId;
  contactRequestId++;
  sourceRequestId++;
  loading.value = true;
  error.value = '';
  domain.value = null;
  contacts.value = null;
  sources.value = null;
  sourceOffset.value = 0;
  try {
    const result = await getApplicationDomain(props.domainId);
    if (current !== requestId) return;
    domain.value = result;
    void loadContacts();
    void loadSources();
  } catch {
    if (current === requestId)
      error.value = 'This application domain could not be loaded. Please try again.';
  } finally {
    if (current === requestId) loading.value = false;
  }
}
function showCustodians() {
  // The shareable custodian route keeps technical contacts distinct from data-domain stewards.
  emit('navigate', `application-domains/${props.domainId}/custodians`);
}
watch(() => props.domainId, loadDomain, { immediate: true });
watch(
  () => props.activeTab,
  () => {
    sourceRequestId++;
    sourceOffset.value = 0;
    if (domain.value && props.activeTab !== 'custodians') void loadSources();
  },
);
onBeforeUnmount(() => {
  requestId++;
  contactRequestId++;
  sourceRequestId++;
});

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() =>
  [
    { id: 'overview', label: 'Overview' },
    { id: 'source-systems', label: 'Source systems' },
    { id: 'custodians', label: 'Responsibilities' },
  ].map((item) => ({
    ...item,
    controlId: `application-domain-${item.id}`,
    href: `#application-domains/${props.domainId}${item.id === 'overview' ? '' : '/' + item.id}`,
  })),
);
</script>

<template>
  <MarketplacePage
    as="section"
    class="application-domain-detail"
    aria-labelledby="application-domain-detail-title"
    hero-family="application-domain"
    :hero-visible="!!(domain && !loading && !error)"
    :breadcrumbs="breadcrumbs"
    ><template #header
      ><MarketplacePageHeader
        v-if="domain"
        embedded
        hero-family="application-domain"
        entity-emphasis="detail"
        hero-size="standard"
        eyebrow="Application domain"
        :title="domain.name"
        :description="domain.description"
        title-id="application-domain-detail-title"
        with-leading
      >
        <template #leading
          ><EntityIcon
            class="entity-hero-icon"
            entity-type="application_domain"
            size="xl"
            variant="soft"
        /></template>
        <template #metadata
          ><div v-if="contacts" class="application-domain-owner">
            <UserLink
              :user-id="contacts.application_domain_owner.id"
              :display-name="contacts.application_domain_owner.display_name"
              show-avatar
            /><span>Application Domain Owner</span>
          </div></template
        >
      </MarketplacePageHeader></template
    >

    <p v-if="loading" role="status">Loading application domain...</p>
    <div v-else-if="error" class="application-domain-state" role="alert">
      <p>{{ error }}</p>
      <button class="button button-secondary" type="button" @click="loadDomain">
        Retry loading application domain
      </button>
    </div>
    <template v-else-if="domain">
      <MarketplacePageNavigation
        scope="page"
        class="application-domain-sections"
        aria-label="Application domain sections"
        :items="pageNavigationItems"
        :active-id="activeTab"
        mode="links"
        @select="
          (id, event) => {
            event.preventDefault();
            if (id === 'custodians') showCustodians();
            else
              emit(
                'navigate',
                `application-domains/${domainId}${id === 'overview' ? '' : '/' + id}`,
              );
          }
        "
      />
      <section
        v-if="activeTab !== 'custodians'"
        class="application-domain-state application-domain-sources"
        aria-labelledby="application-domain-sources-title"
        :aria-busy="sourcesLoading"
      >
        <h2 id="application-domain-sources-title">
          Source systems<span v-if="sources"> ({{ sources.total }})</span>
        </h2>
        <p>Platforms directly associated with {{ domain.name }}.</p>
        <p v-if="sourcesLoading" role="status">Loading source systems...</p>
        <div v-else-if="sourcesError" role="alert">
          <p>Source systems could not be loaded.</p>
          <button class="button button-secondary" type="button" @click="loadSources">
            Retry loading source systems
          </button>
        </div>
        <p v-else-if="sources?.total === 0">
          No source systems are assigned directly to this domain.
        </p>
        <template v-else-if="sources">
          <div class="metadata-results application-domain-source-results">
            <MarketplaceTableSurface label="Application domain source systems" compact>
              <caption class="sr-only">
                Source systems directly associated with this application domain, their types and
                active status.
              </caption>
              <colgroup>
                <col class="source-name-column" />
                <col class="source-type-column" />
                <col class="source-active-column" />
              </colgroup>
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Type</th>
                  <th scope="col">Active</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="source in sources.items" :key="source.id">
                  <td>
                    <span class="metadata-name">
                      <EntityIconBadge entity-type="source_system" size="small" />
                      <a
                        :href="`#admin/technical-metadata/source-systems/${source.id}`"
                        :title="source.name"
                        @click.prevent="
                          emit('navigate', `admin/technical-metadata/source-systems/${source.id}`)
                        "
                        >{{ source.name }}</a
                      >
                    </span>
                  </td>
                  <td>{{ sourceTypeLabel(source.source_type) }}</td>
                  <td>
                    <MarketplaceStatusBadge
                      :label="source.is_active ? 'Yes' : 'No'"
                      :tone="source.is_active ? 'success' : 'neutral'"
                    />
                  </td>
                </tr>
              </tbody>
            </MarketplaceTableSurface>
            <TechnicalMetadataPagination
              v-if="activeTab === 'source-systems'"
              :offset="sourceOffset"
              :count="sources.items.length"
              :total="sources.total"
              :page-size="sourceLimit"
              :loading="sourcesLoading"
              singular="source system"
              plural="source systems"
              @page="changeSourcePage(($event - 1) * sourceLimit)"
            />
          </div>
          <a
            v-if="activeTab === 'overview'"
            :href="`#application-domains/${domainId}/source-systems`"
            @click.prevent="emit('navigate', `application-domains/${domainId}/source-systems`)"
            >View all source systems</a
          >
        </template>
      </section>
      <ApplicationDomainCustodiansPanel
        v-if="activeTab !== 'source-systems'"
        :key="domain.id"
        :domain-id="domain.id"
        :domain-name="domain.name"
        :data="contacts"
        :loading="contactsLoading"
        :load-error="contactsError"
        @update:data="contacts = $event"
        @retry="loadContacts"
      />
    </template>
  </MarketplacePage>
</template>

<style scoped src="../technical_metadata/technical-metadata-management.css"></style>
<style scoped>
.application-domain-detail {
  padding-block: var(--space-5) var(--space-9);
}
.application-domain-owner {
  display: grid;
  justify-items: start;
  gap: var(--space-1);
  margin-top: var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}

.application-domain-state {
  display: grid;
  justify-items: start;
  gap: var(--space-4);
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.application-domain-state h2 {
  margin: 0;
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-card-title);
  line-height: var(--line-height-heading);
}
.application-domain-sources {
  margin-block: var(--space-5);
  justify-items: stretch;
}
.application-domain-source-results {
  padding-inline: 0;
}
.application-domain-source-results :deep(.marketplace-table) {
  min-width: 480px;
}
.source-name-column {
  width: 50%;
}
.source-type-column {
  width: 35%;
}
.source-active-column {
  width: 15%;
}
</style>

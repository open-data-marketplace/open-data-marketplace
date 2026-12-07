<script setup lang="ts">
import MarketplacePage from '../shared/MarketplacePage.vue';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import MarketplacePageComposition from '../shared/MarketplacePageComposition.vue';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { ApiError, type User } from '../../services/auth';
import DataIssuesOverview from '../data_issues/DataIssuesOverview.vue';
import {
  getUserDetails,
  getUserOwnedEntities,
  type UserDetailResponse,
  type UserOwnedEntityPage,
} from '../../services/userDetails';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import { formatExactDateTime, formatRelativeDateTime } from '../../utils/relativeDateTime';

type OwnedCollection = UserOwnedEntityPage['collection'];

const props = defineProps<{
  userId: number;
  currentUserIsAdmin: boolean;
  collection?: OwnedCollection;
  currentUser?: User;
  dataIssues?: boolean;
  routeQuery?: string;
}>();
const emit = defineEmits<{ navigate: [route: string] }>();

const detail = ref<UserDetailResponse | null>(null);
const loading = ref(true);
const notFound = ref(false);
const error = ref('');
const activeSection = ref('user-overview');
let requestId = 0;
let collectionRequestId = 0;
const collectionPage = ref<UserOwnedEntityPage | null>(null);
const collectionLoading = ref(false);
const collectionError = ref('');
const collectionPageSize = 25;

const displayName = computed(
  () => detail.value?.user.display_name || detail.value?.user.username || '',
);
const initials = computed(() =>
  displayName.value
    .trim()
    .split(/[\s._-]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toLocaleUpperCase() ?? '')
    .join(''),
);
const ownedCollections = computed(() => {
  const current = detail.value;
  if (!current) return [];
  return [
    { key: 'data-products', label: 'Data products', collection: current.data_products },
    { key: 'use-cases', label: 'Use cases', collection: current.use_cases },
    { key: 'data-assets', label: 'Data assets', collection: current.data_assets },
    { key: 'glossaries', label: 'Glossaries', collection: current.glossaries },
    { key: 'business-terms', label: 'Business terms', collection: current.business_terms },
    { key: 'source-systems', label: 'Source systems', collection: current.source_systems },
  ].filter((section) => section.collection.total > 0);
});
const applicationResponsibilities = computed(
  () => detail.value?.application_domain_responsibilities ?? [],
);
const responsibilityCount = computed(
  () =>
    (detail.value?.roles_and_responsibilities.total ?? 0) +
    applicationResponsibilities.value.length,
);
const sectionLinks = computed(() => [
  { id: 'user-overview', label: 'Overview' },
  ...(responsibilityCount.value ? [{ id: 'user-roles', label: 'Roles & responsibilities' }] : []),
  ...ownedCollections.value.map((section) => ({
    id: `user-${section.key}`,
    label: section.label,
    count: section.collection.total,
  })),
  ...(props.currentUser ? [{ id: 'user-data-issues', label: 'Data issues' }] : []),
]);
const unavailable = computed(() => notFound.value || !!error.value);
const showCollectionPage = computed(
  () => !!props.collection && activeSection.value === `user-${props.collection}`,
);
const collectionTitle = computed(
  () =>
    ({
      'data-products': 'data products',
      'use-cases': 'use cases',
      'data-assets': 'data assets',
      glossaries: 'glossaries',
      'business-terms': 'business terms',
      'source-systems': 'source systems',
    })[props.collection ?? 'data-products'],
);

function formatDate(value: string) {
  const date = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`);
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(date);
}

async function load() {
  const current = ++requestId;
  loading.value = true;
  notFound.value = false;
  error.value = '';
  detail.value = null;
  try {
    const result = await getUserDetails(props.userId);
    if (current === requestId) detail.value = result;
  } catch (caught) {
    if (current !== requestId) return;
    if (caught instanceof ApiError && caught.status === 404) notFound.value = true;
    else error.value = caught instanceof Error ? caught.message : 'Unable to load this user.';
  } finally {
    if (current === requestId) loading.value = false;
  }
}

watch(() => props.userId, load, { immediate: true });
watch(
  [() => props.userId, () => props.collection, () => props.dataIssues],
  ([userId, collection, dataIssues], previous) => {
    activeSection.value =
      dataIssues && props.currentUser
        ? 'user-data-issues'
        : collection
          ? `user-${collection}`
          : 'user-overview';
    if (userId !== previous?.[0]) {
      collectionPage.value = null;
      collectionError.value = '';
      collectionRequestId++;
    }
    if (collection && collectionPage.value?.collection !== collection)
      void loadOwnedEntities(userId, collection, 0);
  },
  { immediate: true },
);

function selectSection(section: string) {
  const leavingIssues = activeSection.value === 'user-data-issues';
  activeSection.value = section;
  if (section === 'user-data-issues') emit('navigate', `users/${props.userId}/data-issues`);
  else if (collectionPage.value && section === `user-${collectionPage.value.collection}`)
    emit('navigate', `users/${props.userId}/${collectionPage.value.collection}`);
  else if (leavingIssues) emit('navigate', `users/${props.userId}?tab=${section}`);
}

watch(
  [() => props.routeQuery, sectionLinks],
  ([query, sections]) => {
    if (props.dataIssues) return;
    const section = new URLSearchParams(query).get('tab');
    if (section && sections.some((item) => item.id === section) && section !== 'user-data-issues')
      activeSection.value = section;
  },
  { immediate: true },
);

async function loadOwnedEntities(userId: number, collection: OwnedCollection, offset: number) {
  const current = ++collectionRequestId;
  collectionLoading.value = true;
  collectionError.value = '';
  try {
    const page = await getUserOwnedEntities(userId, collection, offset, collectionPageSize);
    if (
      current === collectionRequestId &&
      userId === props.userId &&
      collection === props.collection
    )
      collectionPage.value = page;
  } catch (caught) {
    if (current === collectionRequestId)
      collectionError.value =
        caught instanceof Error ? caught.message : 'The owned collection could not be loaded.';
  } finally {
    if (current === collectionRequestId) collectionLoading.value = false;
  }
}

function entityHref(id: number, collection: OwnedCollection) {
  if (collection === 'source-systems' && !props.currentUserIsAdmin) return null;
  const routes: Record<OwnedCollection, string> = {
    'data-products': 'products',
    'use-cases': 'use-cases',
    'data-assets': 'assets',
    glossaries: 'glossary',
    'business-terms': 'business-terms',
    'source-systems': 'admin/technical-metadata/source-systems',
  };
  return `#${routes[collection]}/${id}`;
}

onBeforeUnmount(() => {
  requestId++;
  collectionRequestId++;
});

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() =>
  sectionLinks.value.map((item) => ({
    ...item,
    controlId: `${item.id}-tab`,
    panelId: `${item.id}-panel`,
  })),
);
</script>

<template>
  <MarketplacePage
    as="section"
    class="user-details"
    :aria-busy="loading"
    hero-family="user"
    :hero-visible="!!(detail && !loading && !unavailable)"
    :breadcrumbs="[
      { label: 'Home', href: '#discover' },
      ...(currentUserIsAdmin ? [{ label: 'Users', href: '#users' }] : []),
      {
        label: displayName || 'User details',
        href: detail && props.collection ? `#users/${props.userId}` : undefined,
      },
      ...(props.collection
        ? [{ label: collectionTitle.charAt(0).toUpperCase() + collectionTitle.slice(1) }]
        : []),
    ]"
    ><template #header
      ><MarketplacePageHeader
        v-if="detail"
        embedded
        hero-family="user"
        class="user-hero"
        variant="banner"
        :show-brand-statement="false"
      >
        <template #identity>
          <div class="user-hero__identity">
            <span class="user-avatar entity-hero-icon" aria-hidden="true">{{ initials }}</span>
            <div class="user-hero__copy">
              <h1>{{ displayName }}</h1>
              <p v-if="detail.user.email">{{ detail.user.email }}</p>
            </div>
          </div>
        </template>
        <template #action
          ><a
            v-if="detail.user.email"
            class="user-email-action"
            :href="`mailto:${detail.user.email}`"
          >
            {{ detail.user.email }}
          </a>
        </template>
      </MarketplacePageHeader></template
    >

    <div v-if="loading" class="user-details-state" role="status">Loading user details…</div>
    <section v-else-if="unavailable" class="user-details-state user-details-state--error">
      <h1>{{ notFound ? 'User not found' : 'User details unavailable' }}</h1>
      <p role="alert">
        {{
          notFound
            ? 'This Marketplace user could not be found.'
            : `User details could not be loaded. ${error}`
        }}
      </p>
      <div class="user-details-state__actions">
        <button v-if="!notFound" class="button button-secondary" type="button" @click="load">
          Retry
        </button>
        <a class="button button-secondary" href="#discover">Back to Discover</a>
      </div>
    </section>

    <MarketplacePageComposition pattern="entity" v-else-if="detail">
      <template #navigation
        ><MarketplacePageNavigation
          scope="page"
          class="user-section-nav"
          aria-label="User detail sections"
          :items="pageNavigationItems"
          :active-id="activeSection"
          mode="tabs"
          @select="(id) => selectSection(id as Parameters<typeof selectSection>[0])"
      /></template>

      <div
        :id="`${activeSection}-panel`"
        class="user-section-panel"
        role="tabpanel"
        :aria-labelledby="`${activeSection}-tab`"
        tabindex="0"
      >
        <DataIssuesOverview
          v-if="activeSection === 'user-data-issues' && currentUser"
          :key="userId"
          :current-user="currentUser"
          :reporter-id="userId"
          :reporter-name="displayName"
          :route-query="routeQuery"
          @navigate="(route) => emit('navigate', route)"
        />
        <div
          v-if="activeSection === 'user-overview' || activeSection === 'user-roles'"
          class="user-overview-grid"
          :class="{
            'user-overview-grid--filtered':
              activeSection !== 'user-overview' || responsibilityCount === 0,
          }"
        >
          <section
            v-if="activeSection === 'user-overview'"
            id="user-overview"
            class="user-card user-about"
            aria-labelledby="about-title"
          >
            <header class="user-card__header">
              <h2 id="about-title">About</h2>
            </header>
            <dl class="user-about__details">
              <div>
                <dt>Full name</dt>
                <dd>{{ displayName }}</dd>
              </div>
              <div v-if="detail.user.email">
                <dt>Email</dt>
                <dd>
                  <a :href="`mailto:${detail.user.email}`">{{ detail.user.email }}</a>
                </dd>
              </div>
              <div v-if="detail.user.role">
                <dt>Marketplace access</dt>
                <dd>
                  <MarketplaceStatusBadge :label="detail.user.role.replace(/_/g, ' ')" />
                </dd>
              </div>
              <div v-if="detail.user.is_disabled !== null">
                <dt>Account</dt>
                <dd>
                  <MarketplaceStatusBadge
                    :label="detail.user.is_disabled ? 'Disabled' : 'Active'"
                    :tone="detail.user.is_disabled ? 'warning' : 'success'"
                    with-indicator
                  />
                </dd>
              </div>
              <div v-if="detail.user.is_disabled !== null">
                <dt>Last login</dt>
                <dd>
                  <time
                    v-if="detail.user.last_login_at"
                    :datetime="detail.user.last_login_at"
                    :title="formatExactDateTime(detail.user.last_login_at)"
                    :aria-label="`Last login: ${formatRelativeDateTime(detail.user.last_login_at)} (${formatExactDateTime(detail.user.last_login_at)})`"
                  >
                    {{ formatRelativeDateTime(detail.user.last_login_at) }}
                  </time>
                  <span v-else>Never</span>
                </dd>
              </div>
            </dl>
          </section>

          <section
            v-if="responsibilityCount"
            id="user-roles"
            class="user-card user-roles"
            aria-labelledby="roles-title"
          >
            <header class="user-card__header">
              <div>
                <h2 id="roles-title">Roles and responsibilities</h2>
                <p>
                  {{ responsibilityCount }} domain
                  {{ responsibilityCount === 1 ? 'responsibility' : 'responsibilities' }}
                </p>
              </div>
            </header>
            <div v-if="detail.roles_and_responsibilities.total" class="user-table-scroll">
              <table class="user-table">
                <thead>
                  <tr>
                    <th scope="col">Data domain</th>
                    <th scope="col">Role</th>
                    <th scope="col">Description</th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="assignment in detail.roles_and_responsibilities.items"
                    :key="assignment.id"
                  >
                    <td>{{ assignment.domain.name }}</td>
                    <td><MarketplaceStatusBadge :label="assignment.role_label" /></td>
                    <td>{{ assignment.description }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <div v-if="applicationResponsibilities.length" class="user-table-scroll">
              <table class="user-table">
                <caption class="sr-only">
                  Application domain responsibilities
                </caption>
                <thead>
                  <tr>
                    <th scope="col">Application domain</th>
                    <th scope="col">Role</th>
                    <th scope="col">Description</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="assignment in applicationResponsibilities" :key="assignment.id">
                    <td>
                      <a
                        :href="`#application-domains/${assignment.application_domain.id}/custodians`"
                        >{{ assignment.application_domain.name }}</a
                      >
                    </td>
                    <td><MarketplaceStatusBadge :label="assignment.role_label" /></td>
                    <td>{{ assignment.description }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>
        </div>

        <p
          v-if="activeSection === 'user-overview' && ownedCollections.length === 0"
          class="user-responsibilities-empty"
        >
          No Marketplace-owned entities are assigned to this user.
        </p>

        <div
          v-if="
            ownedCollections.length > 0 &&
            activeSection !== 'user-roles' &&
            activeSection !== 'user-data-issues' &&
            !showCollectionPage
          "
          class="user-ownership-grid"
          :class="{ 'user-ownership-grid--filtered': activeSection !== 'user-overview' }"
        >
          <section
            v-if="
              detail.data_products.total &&
              (activeSection === 'user-overview' || activeSection === 'user-data-products')
            "
            id="user-data-products"
            class="user-card user-ownership-card"
            aria-labelledby="products-title"
          >
            <header class="user-card__header">
              <div>
                <h2 id="products-title">Owned data products ({{ detail.data_products.total }})</h2>
                <p>Data products where this user is the recorded owner.</p>
              </div>
              <a
                v-if="detail.data_products.total > detail.data_products.items.length"
                :href="`#users/${detail.user.id}/data-products`"
                >View all</a
              >
            </header>
            <div class="user-table-scroll">
              <table class="user-table">
                <thead>
                  <tr>
                    <th scope="col">Name</th>
                    <th scope="col">Domain</th>
                    <th scope="col">Type</th>
                    <th scope="col">Status</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="product in detail.data_products.items" :key="product.id">
                    <td>
                      <a :href="`#products/${product.id}`">{{ product.name }}</a>
                    </td>
                    <td>{{ product.domain.name }}</td>
                    <td>{{ product.type }}</td>
                    <td><MarketplaceStatusBadge :label="product.status.replace(/_/g, ' ')" /></td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>

          <section
            v-if="
              detail.use_cases.total &&
              (activeSection === 'user-overview' || activeSection === 'user-use-cases')
            "
            id="user-use-cases"
            class="user-card user-ownership-card"
            aria-labelledby="use-cases-title"
          >
            <header class="user-card__header">
              <div>
                <h2 id="use-cases-title">Owned use cases ({{ detail.use_cases.total }})</h2>
                <p>Use cases where this user is recorded as owner.</p>
              </div>
              <a
                v-if="detail.use_cases.total > detail.use_cases.items.length"
                :href="`#users/${detail.user.id}/use-cases`"
                >View all</a
              >
            </header>
            <div class="user-table-scroll">
              <table class="user-table">
                <thead>
                  <tr>
                    <th scope="col">Name</th>
                    <th scope="col">Role</th>
                    <th scope="col">Status</th>
                    <th scope="col">Updated</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="useCase in detail.use_cases.items" :key="useCase.id">
                    <td>
                      <a :href="`#use-cases/${useCase.id}`">{{ useCase.name }}</a>
                    </td>
                    <td>{{ useCase.ownership_role }}</td>
                    <td><MarketplaceStatusBadge :label="useCase.status" /></td>
                    <td>{{ formatDate(useCase.updated_at) }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>

          <section
            v-if="
              detail.data_assets.total &&
              (activeSection === 'user-overview' || activeSection === 'user-data-assets')
            "
            id="user-data-assets"
            class="user-card user-ownership-card"
            aria-labelledby="assets-title"
          >
            <header class="user-card__header">
              <div>
                <h2 id="assets-title">Owned data assets ({{ detail.data_assets.total }})</h2>
                <p>Assets with an explicit Data Owner assignment to this user.</p>
              </div>
              <a
                v-if="detail.data_assets.total > detail.data_assets.items.length"
                :href="`#users/${detail.user.id}/data-assets`"
                >View all</a
              >
            </header>
            <div class="user-table-scroll">
              <table class="user-table">
                <thead>
                  <tr>
                    <th scope="col">Name</th>
                    <th scope="col">Data product / source</th>
                    <th scope="col">Type</th>
                    <th scope="col">Status</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="asset in detail.data_assets.items" :key="asset.id">
                    <td>
                      <a :href="`#assets/${asset.id}`">{{ asset.display_name || asset.name }}</a>
                    </td>
                    <td>
                      <a
                        v-if="asset.data_product_id"
                        :href="`#products/${asset.data_product_id}`"
                        >{{ asset.data_product_name }}</a
                      >
                      <a
                        v-else-if="asset.source_system_id && currentUserIsAdmin"
                        :href="`#admin/technical-metadata/source-systems/${asset.source_system_id}`"
                        >{{ asset.source_system_name }}</a
                      >
                      <span v-else>{{ asset.source_system_name ?? '—' }}</span>
                    </td>
                    <td>{{ asset.asset_type_name }}</td>
                    <td><MarketplaceStatusBadge :label="asset.status" /></td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>

          <section
            v-if="
              detail.glossaries.total &&
              (activeSection === 'user-overview' || activeSection === 'user-glossaries')
            "
            id="user-glossaries"
            class="user-card user-ownership-card"
            aria-labelledby="glossaries-title"
          >
            <header class="user-card__header">
              <div>
                <h2 id="glossaries-title">Owned glossaries ({{ detail.glossaries.total }})</h2>
                <p>Glossaries owned by this user.</p>
              </div>
              <a
                v-if="detail.glossaries.total > detail.glossaries.items.length"
                :href="`#users/${detail.user.id}/glossaries`"
                >View all</a
              >
            </header>
            <div class="user-table-scroll">
              <table class="user-table">
                <thead>
                  <tr>
                    <th scope="col">Name</th>
                    <th scope="col">Domain</th>
                    <th scope="col">Status</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="glossary in detail.glossaries.items" :key="glossary.id">
                    <td>
                      <a :href="`#glossary/${glossary.id}`">{{ glossary.name }}</a>
                    </td>
                    <td>{{ glossary.domain.name }}</td>
                    <td><MarketplaceStatusBadge :label="glossary.status" /></td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>

          <section
            v-if="
              detail.business_terms.total &&
              (activeSection === 'user-overview' || activeSection === 'user-business-terms')
            "
            id="user-business-terms"
            class="user-card user-ownership-card"
            aria-labelledby="terms-title"
          >
            <header class="user-card__header">
              <div>
                <h2 id="terms-title">Owned business terms ({{ detail.business_terms.total }})</h2>
                <p>Business Terms with this user as their explicit owner.</p>
              </div>
              <a
                v-if="detail.business_terms.total > detail.business_terms.items.length"
                :href="`#users/${detail.user.id}/business-terms`"
                >View all</a
              >
            </header>
            <div class="user-table-scroll">
              <table class="user-table">
                <thead>
                  <tr>
                    <th scope="col">Name</th>
                    <th scope="col">Glossary</th>
                    <th scope="col">Domain</th>
                    <th scope="col">Status</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="term in detail.business_terms.items" :key="term.id">
                    <td>
                      <a :href="`#business-terms/${term.id}`">{{ term.name }}</a
                      ><small v-if="term.archived">Archived</small>
                    </td>
                    <td>
                      <a :href="`#glossary/${term.glossary_id}`">{{ term.glossary_name }}</a>
                    </td>
                    <td>{{ term.domain.name }}</td>
                    <td><MarketplaceStatusBadge :label="term.status" /></td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>

          <section
            v-if="
              detail.source_systems.total &&
              (activeSection === 'user-overview' || activeSection === 'user-source-systems')
            "
            id="user-source-systems"
            class="user-card user-ownership-card"
            aria-labelledby="systems-title"
          >
            <header class="user-card__header">
              <div>
                <h2 id="systems-title">Owned source systems ({{ detail.source_systems.total }})</h2>
                <p>Source systems where this user is the recorded application owner.</p>
              </div>
              <a
                v-if="detail.source_systems.total > detail.source_systems.items.length"
                :href="`#users/${detail.user.id}/source-systems`"
                >View all</a
              >
            </header>
            <div class="user-table-scroll">
              <table class="user-table">
                <thead>
                  <tr>
                    <th scope="col">Name</th>
                    <th scope="col">Type</th>
                    <th scope="col">Ownership</th>
                    <th scope="col">Status</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="system in detail.source_systems.items" :key="system.id">
                    <td>
                      <a
                        v-if="currentUserIsAdmin"
                        :href="`#admin/technical-metadata/source-systems/${system.id}`"
                        >{{ system.name }}</a
                      ><span v-else>{{ system.name }}</span>
                    </td>
                    <td>{{ system.source_type }}</td>
                    <td>{{ system.ownership_role.replace(/_/g, ' ') }}</td>
                    <td>
                      <MarketplaceStatusBadge :label="system.is_active ? 'Active' : 'Inactive'" />
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>
        </div>

        <section
          v-if="collection && showCollectionPage"
          class="user-card user-collection-page"
          aria-labelledby="user-collection-title"
          :aria-busy="collectionLoading"
        >
          <header class="user-card__header">
            <div>
              <h2 id="user-collection-title">
                All {{ collectionTitle
                }}<template v-if="collectionPage"> ({{ collectionPage.total }})</template>
              </h2>
              <p>Showing this user’s complete, paginated ownership collection.</p>
            </div>
            <a :href="`#users/${userId}`">Back to user details</a>
          </header>
          <p v-if="collectionLoading" role="status">Loading {{ collectionTitle }}…</p>
          <div v-else-if="collectionError" class="user-collection-error" role="alert">
            <p>{{ collectionError }}</p>
            <button
              class="button button-secondary"
              type="button"
              @click="loadOwnedEntities(userId, collection, collectionPage?.offset ?? 0)"
            >
              Retry
            </button>
          </div>
          <template v-else-if="collectionPage">
            <div class="user-table-scroll">
              <table class="user-table">
                <thead>
                  <tr>
                    <th scope="col">Name</th>
                    <th scope="col">Context</th>
                    <th scope="col">Type</th>
                    <th scope="col">Status</th>
                    <th scope="col">Updated</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="entity in collectionPage.items" :key="entity.id">
                    <td>
                      <a
                        v-if="entityHref(entity.id, collection)"
                        :href="entityHref(entity.id, collection) ?? undefined"
                        >{{ entity.name }}</a
                      >
                      <span v-else>{{ entity.name }}</span>
                      <small v-if="entity.archived">Archived</small>
                    </td>
                    <td>{{ entity.context ?? '—' }}</td>
                    <td>{{ entity.category ?? '—' }}</td>
                    <td>
                      <MarketplaceStatusBadge
                        v-if="entity.status"
                        :label="entity.status.replace(/_/g, ' ')"
                      />
                      <span v-else>—</span>
                    </td>
                    <td>{{ entity.updated_at ? formatDate(entity.updated_at) : '—' }}</td>
                  </tr>
                  <tr v-if="collectionPage.items.length === 0">
                    <td colspan="5">No owned {{ collectionTitle }} were found.</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <footer class="user-collection-pagination">
              <span>
                Showing {{ collectionPage.total ? collectionPage.offset + 1 : 0 }}–{{
                  Math.min(
                    collectionPage.offset + collectionPage.items.length,
                    collectionPage.total,
                  )
                }}
                of {{ collectionPage.total }}
              </span>
              <div>
                <button
                  type="button"
                  :disabled="collectionPage.offset === 0 || collectionLoading"
                  @click="
                    loadOwnedEntities(
                      userId,
                      collection,
                      Math.max(0, collectionPage.offset - collectionPage.limit),
                    )
                  "
                >
                  Previous
                </button>
                <button
                  type="button"
                  :disabled="
                    collectionPage.offset + collectionPage.items.length >= collectionPage.total ||
                    collectionLoading
                  "
                  @click="
                    loadOwnedEntities(
                      userId,
                      collection,
                      collectionPage.offset + collectionPage.limit,
                    )
                  "
                >
                  Next
                </button>
              </div>
            </footer>
          </template>
        </section>
      </div>
    </MarketplacePageComposition>
  </MarketplacePage>
</template>

<style scoped>
.user-section-panel {
  display: grid;
  gap: var(--space-3);
  min-width: 0;
}

.user-details {
  display: grid;
  gap: var(--space-3);
  padding-block: var(--space-4) var(--space-8);
}

.user-hero,
.user-card {
  min-width: 0;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  /* A neutral base leaves the shared User hero wash intact; ordinary cards still have no image. */
  background-color: var(--bg-surface);
}

.user-hero__identity {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-4);
}

.user-avatar {
  display: grid;
  width: 5.5rem;
  height: 5.5rem;
  flex: 0 0 auto;
  place-items: center;
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  color: var(--link-color);
  font-size: var(--font-size-avatar-large);
  font-weight: var(--font-weight-semibold);
}

.user-hero__copy h1 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-page-heading);
  line-height: var(--line-height-page-title);
}

.user-hero__copy p {
  margin: var(--space-2) 0 0;
  color: var(--fg-secondary);
}

.user-email-action {
  overflow-wrap: anywhere;
  color: var(--link-color);
}

.user-overview-grid,
.user-ownership-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3);
  scroll-margin-top: var(--space-4);
}

.user-overview-grid--filtered,
.user-ownership-grid--filtered {
  grid-template-columns: minmax(0, 1fr);
}

.user-card {
  overflow: hidden;
  scroll-margin-top: var(--space-4);
}

.user-card__header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-4) var(--space-4) var(--space-3);
}

.user-card__header h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}

.user-card__header p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}

.user-card__header > a {
  flex: 0 0 auto;
  color: var(--link-color);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
}

.user-about__details {
  display: grid;
  gap: var(--space-2);
  margin: 0;
  padding: 0 var(--space-4) var(--space-4);
}

.user-about__details > div {
  display: grid;
  grid-template-columns: minmax(7rem, 0.7fr) minmax(0, 1.3fr);
  gap: var(--space-3);
  align-items: baseline;
  font-size: var(--font-size-caption);
}

.user-about__details dt {
  color: var(--fg-secondary);
}

.user-about__details dd {
  min-width: 0;
  margin: 0;
  color: var(--fg-primary);
  overflow-wrap: anywhere;
}

.user-about__details dd a {
  color: var(--link-color);
}

.user-table-scroll {
  width: 100%;
  overflow-x: auto;
  padding: 0 var(--space-3) var(--space-3);
}

.user-table {
  width: 100%;
  min-width: 36rem;
  border: var(--border-width) solid var(--border-default);
  border-collapse: separate;
  border-spacing: 0;
  border-radius: var(--radius-md);
}

.user-table th,
.user-table td {
  padding: var(--space-2) var(--space-3);
  border-bottom: var(--border-width) solid var(--border-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  text-align: left;
  vertical-align: middle;
}

.user-table th {
  background: var(--bg-canvas);
  color: var(--fg-primary);
  font-weight: var(--font-weight-semibold);
  white-space: nowrap;
}

.user-table tbody tr:last-child td {
  border-bottom: 0;
}

.user-table td a {
  color: var(--link-color);
  font-weight: var(--font-weight-semibold);
}

.user-table td small {
  display: block;
  margin-top: var(--space-1);
  color: var(--fg-secondary);
}

.user-responsibilities-empty,
.user-details-state {
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-secondary);
}

.user-details-state--error h1 {
  margin-top: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-section-heading);
}

.user-details-state__actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.user-details-state__actions a {
  display: inline-flex;
  align-items: center;
  text-decoration: none;
}

.user-collection-pagination {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: 0 var(--space-4) var(--space-4);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}

.user-collection-pagination > div {
  display: flex;
  gap: var(--space-2);
}

.user-collection-pagination button {
  min-height: var(--space-6);
  padding-inline: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-primary);
}

.user-collection-pagination button:disabled {
  color: var(--fg-secondary);
  cursor: not-allowed;
}

.user-collection-error {
  padding: 0 var(--space-4) var(--space-4);
  color: var(--status-danger);
}

@media (max-width: 64rem) {
  .user-overview-grid,
  .user-ownership-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 45rem) {
  .user-hero {
    align-items: flex-start;
    flex-direction: column;
    padding: var(--space-4);
  }

  .user-avatar {
    width: 4rem;
    height: 4rem;
    font-size: var(--font-size-section-heading);
  }

  .user-hero__copy h1 {
    font-size: var(--font-size-section-heading);
  }

  .user-email-action {
    max-width: 100%;
  }

  .user-about__details > div {
    grid-template-columns: minmax(6rem, 0.6fr) minmax(0, 1.4fr);
  }
}
</style>

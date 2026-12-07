<script setup lang="ts">
import { experienceEnabled } from '../../services/experienceState';
import ContributionNotice from '../shared/ContributionNotice.vue';
import { useContributionAccess } from '../../composables/useContributionAccess';
import MarketplacePage from '../shared/MarketplacePage.vue';
import { AlertTriangle, Code2, Flag } from '@lucide/vue';
import { lazyComponent } from '../shared/lazyComponent';
import PublicationMethodBadge from './PublicationMethodBadge.vue';
import PublicationActor from './PublicationActor.vue';
import { publicationChannel, publicationMethod } from './publicationPresentation';
import {
  getProductPublicationDetail,
  type ProductPublicationDetail,
} from '../../services/dataProductPublications';
import ReportIssueDialog from '../data_issues/ReportIssueDialog.vue';
import IssueReportConfirmation from '../data_issues/IssueReportConfirmation.vue';
import type { IssueDetail } from '../../services/dataIssues';
import EntityIcon from '../shared/EntityIcon.vue';
import { anonymousVisitor, requestSignIn } from '../../services/accessState';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import MarketplaceActionsMenu from '../shared/MarketplaceActionsMenu.vue';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import ClassificationCard from '../classification/ClassificationCard.vue';
import { useClassifications } from '../../composables/useClassifications';
import CommentsSection from '../comments/CommentsSection.vue';
import TagsCard from '../tags/TagsCard.vue';
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import {
  getProductCompatibility,
  type AssetCompatibilityIssue,
  type ProductCompatibilityResponse,
} from '../../services/dataProductCompatibility';
import ProductCompatibilityBadge from './ProductCompatibilityBadge.vue';
import './productCompatibility.css';
import { getProductExplorer } from '../../services/dataExplorer';
import { getUserIdentities, type User, type UserIdentity } from '../../services/auth';
import { listDataProductAssets, type DataProductAsset } from '../../services/dataProductAssets';
import { getDataProduct, type DataProduct } from '../../services/dataProducts';
import {
  getDataProductQualityAssessment,
  type DataQualityProductAssessment,
} from '../../services/dataQuality';
import { getDomain, type Domain } from '../../services/domains';
import {
  favoriteIds,
  favoritePending,
  favoritesLoading,
  favoritesReadError,
  refreshFavorites,
  setDataProductFavorite,
} from '../../services/dataProductActions';
import DomainIconBadge from '../data_domain/DomainIconBadge.vue';
import AppBreadcrumb from '../shared/AppBreadcrumb.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import UserLink from '../shared/UserLink.vue';
import DataAssetsTable from './DataAssetsTable.vue';
import DataProductQualityCard from './DataProductQualityCard.vue';
import DataProductReviewCard from './DataProductReviewCard.vue';
import DataAssetQualityDetailsModal from '../data_quality/DataAssetQualityDetailsModal.vue';
import DataProductBusinessTerms from './DataProductBusinessTerms.vue';
import DataProductDataUseContracts from './DataProductDataUseContracts.vue';
import { DATA_PRODUCT_STATUSES } from './dataProductStatuses';

const props = defineProps<{ productId: number; currentUser?: User; routeQuery?: string }>();
const DataExplorer = lazyComponent(() => import('../explorer/DataExplorer.vue'));
const emit = defineEmits<{ navigate: [route: string] }>();
const product = ref<DataProduct | null>(null);
const publicationDetails = ref<ProductPublicationDetail | null>(null);
const publicationLoading = ref(false);
const publicationError = ref('');
const contractVersion = ref<string | null>(null);
const publicationMode = ref<'release' | 'major' | null>(null);
const DataProductYamlDialog = lazyComponent(() => import('./DataProductYamlDialog.vue'));
const DataProductReleases = lazyComponent(() => import('./DataProductReleases.vue'));
const DataProductPublicationDialog = lazyComponent(
  () => import('./DataProductPublicationDialog.vue'),
);
const predecessor = computed(() =>
  publicationDetails.value?.siblings.find(
    (entry) => entry.id === publicationDetails.value?.predecessor_id,
  ),
);
const domain = ref<Domain | null>(null);
const productOwner = ref<UserIdentity | null>(null);
const domainOwner = ref<UserIdentity | null>(null);
const activeTab = ref<
  'overview' | 'data-assets' | 'business-terms' | 'data-use-contracts' | 'releases' | 'explorer'
>('overview');
const loading = ref(true);
const error = ref('');
const isFavorite = computed(() => favoriteIds.value.includes(props.productId));
const actionPending = ref(false);
const actionError = ref('');
// Reporting is available to every enabled signed-in person, matching the intake policy.
const canReport = computed(
  () =>
    !!props.currentUser &&
    !props.currentUser.is_disabled &&
    !anonymousVisitor.value &&
    issueContributions.allowed.value,
);
const reportOpen = ref(false);
const issueConfirmation = ref<Pick<IssueDetail, 'reference' | 'data_domain'> | null>(null);
function issueReported(issue: IssueDetail) {
  // Announce only the persisted reference and server-confirmed routing destination.
  reportOpen.value = false;
  issueConfirmation.value = issue;
}

const dataAssets = ref<DataProductAsset[]>([]);
const dataAssetsTotal = ref(0);
const dataAssetsError = ref('');
// Current scan health never replaces the immutable publication report or Data Quality results.
const compatibility = ref<ProductCompatibilityResponse | null>(null);
const compatibilityIssues = ref(new Map<number, AssetCompatibilityIssue[]>());
const compatibilityLoading = ref(false);
const compatibilityError = ref('');
const isBroken = computed(
  () => (compatibility.value?.status ?? product.value?.compatibility_status) === 'broken',
);
const qualityAssessment = ref<DataQualityProductAssessment | null>(null);
const qualityLoading = ref(false);
const qualityError = ref('');
const selectedQualityAsset = ref<DataProductAsset | null>(null);
// Product and linked Asset badges share one authoritative batch, never reverse inheritance in Vue.
const classificationBatch = useClassifications(() =>
  product.value?.id === props.productId && !loading.value
    ? [
        { target_type: 'DATA_PRODUCT' as const, target_id: product.value.id },
        ...dataAssets.value.map((link) => ({
          target_type: 'DATA_ASSET' as const,
          target_id: link.asset.id,
        })),
      ]
    : [],
);
const {
  items: classifications,
  loading: classificationsLoading,
  error: classificationsError,
} = classificationBatch;
const qualityByAsset = computed(
  () => new Map(qualityAssessment.value?.assets.map((item) => [item.asset.id, item]) ?? []),
);
let requestId = 0;

async function loadCompatibility(productId: number, version: string, currentRequest: number) {
  // Bind findings and inferred-column attribution to the version visible on this Product page.
  compatibilityLoading.value = true;
  try {
    const result = await getProductCompatibility(productId, version);
    if (currentRequest !== requestId) return;
    compatibility.value = result.assessment;
    compatibilityIssues.value = result.issues;
  } catch {
    if (currentRequest === requestId)
      compatibilityError.value =
        'Compatibility details could not be loaded. Reload the product to try again.';
  } finally {
    if (currentRequest === requestId) compatibilityLoading.value = false;
  }
}

async function loadPublication(productId: number, currentRequest: number) {
  publicationLoading.value = true;
  publicationError.value = '';
  if (anonymousVisitor.value) {
    // Anonymous readers receive contextual guidance; private publication access is an expected state.
    publicationLoading.value = false;
    return;
  }
  try {
    const result = await getProductPublicationDetail(productId);
    if (currentRequest === requestId) publicationDetails.value = result;
  } catch {
    if (currentRequest === requestId)
      publicationError.value = 'Publication details could not be loaded.';
  } finally {
    if (currentRequest === requestId) publicationLoading.value = false;
  }
}

function majorProposed(id: number) {
  publicationMode.value = null;
  emit('navigate', `products/${id}`);
}

async function toggleFavorite() {
  if (!product.value || actionPending.value) return;
  actionPending.value = true;
  actionError.value = '';
  try {
    await setDataProductFavorite(product.value.id, !isFavorite.value);
  } catch {
    actionError.value = 'Unable to update favorites.';
  } finally {
    actionPending.value = false;
  }
}

function handleRequestAccess() {
  if (product.value)
    emit('navigate', `data-use-contracts/request?dataProductId=${product.value.id}`);
}

const productOwnerName = computed(() =>
  productOwner.value ? getUserName(productOwner.value) : '',
);
const domainOwnerName = computed(() => (domainOwner.value ? getUserName(domainOwner.value) : ''));
const formattedLastUpdated = computed(() =>
  product.value
    ? new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(
        new Date(product.value.last_updated),
      )
    : '',
);
function getUserName(user: UserIdentity) {
  return [user.firstname, user.lastname].filter(Boolean).join(' ') || user.username;
}

async function loadProductQuality(productId: number, currentRequest: number) {
  if (!experienceEnabled('quality_remediation_enabled')) return;
  qualityLoading.value = true;
  qualityError.value = '';
  try {
    const result = await getDataProductQualityAssessment(productId);
    if (currentRequest === requestId) qualityAssessment.value = result;
  } catch {
    if (currentRequest === requestId) qualityError.value = 'Data quality could not be loaded.';
  } finally {
    if (currentRequest === requestId) qualityLoading.value = false;
  }
}

async function loadDataAssets(productId: number, currentRequest: number) {
  // Every linked Asset belongs in the overview, even when membership spans multiple API pages.
  try {
    const assets: DataProductAsset[] = [];
    let total = 0;
    do {
      const page = await listDataProductAssets(productId, {
        offset: assets.length,
        limit: 100,
      });
      if (currentRequest !== requestId) return;
      total = page.total;
      if (!page.items.length && assets.length < total)
        throw new Error('Product memberships changed while loading.');
      assets.push(...page.items);
    } while (assets.length < total);
    dataAssets.value = assets;
    dataAssetsTotal.value = total;
  } catch {
    if (currentRequest === requestId)
      dataAssetsError.value =
        'Linked data assets could not be loaded. Reload the product to retry.';
  }
}

async function loadProduct() {
  // A different Product or version starts with no findings from the previously viewed baseline.
  compatibility.value = null;
  compatibilityIssues.value = new Map();
  compatibilityLoading.value = false;
  compatibilityError.value = '';
  contractVersion.value = null;
  publicationMode.value = null;
  publicationDetails.value = null;
  publicationError.value = '';
  selectedQualityAsset.value = null;
  reportOpen.value = false;
  issueConfirmation.value = null;
  const currentRequest = ++requestId;
  loading.value = true;
  error.value = '';
  product.value = null;
  domain.value = null;
  productOwner.value = null;
  domainOwner.value = null;
  dataAssets.value = [];
  dataAssetsTotal.value = 0;
  dataAssetsError.value = '';
  qualityAssessment.value = null;
  qualityLoading.value = false;
  qualityError.value = '';
  activeTab.value = selectedRouteTab();
  actionError.value = '';

  try {
    const loadedProduct = await getDataProduct(props.productId);
    if (currentRequest !== requestId) return;
    product.value = loadedProduct;
    if (
      loadedProduct.compatibility_status === 'broken' &&
      loadedProduct.current_published_version &&
      !anonymousVisitor.value
    )
      void loadCompatibility(
        loadedProduct.id,
        loadedProduct.current_published_version,
        currentRequest,
      );
    void loadPublication(loadedProduct.id, currentRequest);
    if (!anonymousVisitor.value) await refreshFavorites().catch(() => undefined);
    if (currentRequest !== requestId) return;
    void loadProductQuality(loadedProduct.id, currentRequest);
    const domainRequest = getDomain(loadedProduct.domain_id).catch(() => null);
    const [loadedDomain, users] = await Promise.all([
      domainRequest,
      domainRequest
        .then((record) =>
          getUserIdentities([loadedProduct.data_product_owner_id, record?.functional_owner_id]),
        )
        .catch(() => null),
      loadDataAssets(loadedProduct.id, currentRequest),
    ]);
    if (currentRequest !== requestId) return;
    domain.value = loadedDomain;
    productOwner.value =
      users?.find((user) => user.id === loadedProduct.data_product_owner_id) ?? null;
    domainOwner.value = loadedDomain
      ? (users?.find((user) => user.id === loadedDomain.functional_owner_id) ?? null)
      : null;
  } catch (caught) {
    if (currentRequest === requestId)
      error.value = caught instanceof Error ? caught.message : 'Unable to load data product.';
  } finally {
    if (currentRequest === requestId) loading.value = false;
  }
}

function selectedRouteTab(): typeof activeTab.value {
  // Explorer deep links preserve the selected Product without changing the existing tab defaults.
  const value = new URLSearchParams(
    props.routeQuery ?? window.location.hash.split('?')[1] ?? '',
  ).get('tab');
  return value === 'explorer' ? 'explorer' : 'overview';
}
function syncRouteTab() {
  // Opening or leaving Explorer follows history without reloading Product details.
  const tab = selectedRouteTab();
  if (tab === 'explorer' || activeTab.value === 'explorer') activeTab.value = tab;
}
watch(() => props.routeQuery, syncRouteTab);

function selectTab(tab: typeof activeTab.value) {
  if (anonymousVisitor.value && tab === 'data-use-contracts') {
    requestSignIn();
    return;
  }
  activeTab.value = tab;
  const path = window.location.hash.slice(1).split('?')[0] || `products/${props.productId}`;
  const query = new URLSearchParams(window.location.hash.split('?')[1] ?? '');
  if (tab === 'explorer') query.set('tab', tab);
  else if (query.get('tab') === 'explorer') query.delete('tab');
  else return;
  window.location.hash = `${path}${query.size ? `?${query}` : ''}`;
}

onMounted(loadProduct);
onBeforeUnmount(() => {
  // A response for a page that has been left must not restore old compatibility findings.
  requestId += 1;
});
watch(() => props.productId, loadProduct);
watch(
  () => [
    props.currentUser?.id,
    props.currentUser?.role,
    props.currentUser?.is_disabled,
    anonymousVisitor.value,
  ],
  loadProduct,
);
const productContributions = useContributionAccess(
  'data_product',
  () => ({ resourceId: props.productId }),
  'contribute',
  () => !!product.value,
);
// Reporting follows Quality & remediation even when this record belongs to another subject group.
const issueContributions = useContributionAccess(
  'data_issue',
  () => ({ domainId: product.value?.domain_id }),
  'create',
  () => !!product.value,
);

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(
  () =>
    [
      {
        id: 'overview',
        label: 'Overview',
        controlId: 'product-tab-overview',
        panelId: 'product-panel-overview',
      },
      {
        id: 'data-assets',
        label: 'Data assets',
        controlId: 'product-tab-data-assets',
        panelId: 'product-panel-data-assets',
      },
      {
        id: 'business-terms',
        label: 'Business terms',
        controlId: 'product-tab-business-terms',
        panelId: 'product-panel-business-terms',
      },
      {
        id: 'data-use-contracts',
        label: 'Data use contracts',
        controlId: 'product-tab-data-use-contracts',
        panelId: 'product-panel-data-use-contracts',
      },
      {
        id: 'explorer',
        label: 'Data Explorer',
        controlId: 'product-tab-explorer',
        panelId: 'product-panel-explorer',
      },
      {
        id: 'releases',
        label: 'Releases',
        controlId: 'product-tab-releases',
        panelId: 'product-panel-releases',
      },
    ] as const,
);
</script>

<template>
  <section class="data-product-detail" :class="{ container: !product }" :aria-busy="loading">
    <AppBreadcrumb
      v-if="!product"
      :items="[
        { label: 'Home', href: '#discover' },
        { label: 'Data products', href: '#products' },
        { label: 'Data product' },
      ]"
    />

    <ContributionNotice :message="productContributions.message.value" />
    <div
      v-if="loading"
      class="data-product-loading"
      role="status"
      aria-label="Loading data product"
    >
      <span class="data-product-skeleton data-product-skeleton--hero" />
      <span class="data-product-skeleton data-product-skeleton--content" />
    </div>
    <div v-else-if="error" class="data-product-state">
      <h1 class="page-header__title">Data product unavailable</h1>
      <p role="alert">{{ error }}</p>
      <button class="button button-secondary" type="button" @click="loadProduct">Retry</button>
    </div>
    <MarketplacePage
      v-else-if="product"
      hero-family="product"
      title-id="product-detail-title"
      :breadcrumbs="[
        { label: 'Home', href: '#discover' },
        { label: 'Data products', href: '#products' },
        { label: product.name },
      ]"
      ><template #header
        ><MarketplacePageHeader
          hero-family="product"
          class="data-product-hero"
          embedded
          variant="banner"
          :eyebrow="domain?.name ?? 'Data product'"
          with-leading
          :show-brand-statement="false"
        >
          <template #leading>
            <EntityIcon
              class="entity-hero-icon"
              entity-type="data_product"
              size="xl"
              variant="soft"
            />
          </template>
          <template #title>
            <h1 id="product-detail-title" class="page-header__title">{{ product.name }}</h1>
          </template>
          <template #status>
            <div class="data-product-summary">
              <div class="data-product-publication-badges">
                <span v-if="product.current_published_version" class="product-version-badge"
                  >v{{ product.current_published_version }}</span
                >
                <span
                  v-if="!product.current_published_version && product.proposed_version"
                  class="product-version-badge"
                  >Proposed v{{ product.proposed_version }}</span
                >
                <span v-if="product.proposed_version" class="product-channel-badge"
                  >{{ DATA_PRODUCT_STATUSES[product.status].label }} proposal</span
                >
                <PublicationMethodBadge
                  :published="!!product.current_published_version"
                  :method="product.publication_method"
                  :known="
                    publicationDetails?.creation_method_known ??
                    product.creation_method_known ??
                    false
                  "
                />
                <span v-if="publicationDetails?.current_release" class="product-channel-badge">{{
                  publicationChannel(publicationDetails.current_release.channel)
                }}</span>
                <span
                  v-else-if="
                    product.creation_method_known && product.publication_method === 'programmatic'
                  "
                  class="product-channel-badge"
                  >API / MCP</span
                >
                <span
                  class="certification-badge"
                  :class="
                    product.certification_status
                      ? 'certification-badge--certified'
                      : 'certification-badge--not-certified'
                  "
                  ><MarketplaceIcon :name="product.certification_status ? 'check' : 'clock'" />{{
                    product.certification_status ? 'Certified' : 'Not certified'
                  }}</span
                >
                <span v-if="product.status !== 'published'" class="product-channel-badge">{{
                  DATA_PRODUCT_STATUSES[product.status].label
                }}</span>
                <ProductCompatibilityBadge v-if="isBroken" />
              </div>
              <nav
                v-if="publicationDetails?.siblings.length"
                class="product-major-navigation"
                aria-label="Major versions"
              >
                <span>Major versions:</span>
                <a
                  v-for="entry in publicationDetails.siblings"
                  :key="entry.id"
                  :href="`#products/${entry.id}`"
                  :aria-current="entry.is_viewing ? 'page' : undefined"
                  >v{{ entry.major_version }}<span v-if="entry.is_viewing"> — Viewing</span
                  ><span v-if="!entry.current_published_version">{{
                    entry.predecessor_id ? ' — Proposal' : ' — Unpublished'
                  }}</span
                  ><span v-if="entry.is_latest_major"> · Latest major</span
                  ><span v-if="entry.status === 'retired'"> · Retired</span
                  ><span v-else-if="entry.status === 'contained'"> · Contained</span></a
                >
                <a
                  v-if="predecessor"
                  class="product-predecessor-link"
                  :href="`#products/${predecessor.id}`"
                  >Previous major: v{{ predecessor.major_version }} <MarketplaceIcon name="arrow"
                /></a>
              </nav>
            </div>
          </template>
          <template #action
            ><div class="data-product-actions">
              <button
                type="button"
                class="button button-secondary view-product-contract"
                :disabled="!publicationDetails?.current_release || publicationLoading"
                :title="
                  publicationError ||
                  (!publicationDetails?.current_release
                    ? 'No managed declaration has been published for this entry.'
                    : undefined)
                "
                @click="contractVersion = publicationDetails?.current_release?.version ?? null"
              >
                <Code2 aria-hidden="true" />View contract
              </button>
              <MarketplaceActionsMenu :key="product.id" label="Data product actions">
                <a
                  v-if="
                    publicationDetails?.permissions.can_manage && productContributions.allowed.value
                  "
                  class="action-item"
                  role="menuitem"
                  :href="`#products/${product.id}/edit`"
                  ><span>Update data product</span></a
                >
                <button
                  v-if="
                    publicationDetails?.permissions.can_publish &&
                    productContributions.allowed.value
                  "
                  type="button"
                  class="action-item"
                  role="menuitem"
                  @click="publicationMode = 'release'"
                >
                  Publish a release
                </button>
                <button
                  v-if="
                    publicationDetails?.permissions.can_create_major &&
                    productContributions.allowed.value
                  "
                  type="button"
                  class="action-item"
                  role="menuitem"
                  :disabled="!publicationDetails.next_major.available"
                  :title="publicationDetails.next_major.reason ?? undefined"
                  @click="publicationMode = 'major'"
                >
                  Create new major version
                </button>
                <button
                  class="action-item request-access-button"
                  role="menuitem"
                  type="button"
                  @click="handleRequestAccess"
                >
                  <MarketplaceIcon name="lock" /><span>Request access</span>
                </button>
                <button
                  class="action-item favorite-button"
                  :class="{ 'is-favorite': isFavorite }"
                  role="menuitemcheckbox"
                  type="button"
                  :aria-checked="isFavorite"
                  :disabled="
                    actionPending ||
                    favoritesLoading ||
                    favoritePending.has(productId) ||
                    !!favoritesReadError
                  "
                  @click="toggleFavorite"
                >
                  <MarketplaceIcon name="bookmark" /><span>{{
                    actionPending
                      ? 'Updating favorites…'
                      : favoritesLoading
                        ? 'Loading favorites…'
                        : isFavorite
                          ? 'Added to favorites'
                          : 'Add to favorites'
                  }}</span>
                </button>
                <button
                  v-if="canReport"
                  class="action-item"
                  role="menuitem"
                  type="button"
                  data-testid="report-product-issue"
                  @click="reportOpen = true"
                >
                  <Flag aria-hidden="true" /><span>Report an issue</span>
                </button>
              </MarketplaceActionsMenu>
              <p v-if="favoritesReadError" class="data-product-actions__error" role="alert">
                {{ favoritesReadError }}
                <button
                  type="button"
                  class="button button-secondary"
                  @click="refreshFavorites().catch(() => undefined)"
                >
                  Retry favorites
                </button>
              </p>
              <p v-if="actionError" class="data-product-actions__error" role="alert">
                {{ actionError }}
              </p>
            </div>
          </template>
        </MarketplacePageHeader></template
      >
      <template #navigation
        ><p v-if="publicationLoading" class="data-assets-note" role="status">
          Loading publication details…
        </p>
        <p v-else-if="publicationError && !anonymousVisitor" class="data-assets-note" role="alert">
          {{ publicationError }}
          <button
            v-if="!anonymousVisitor"
            type="button"
            class="text-link"
            @click="loadPublication(product.id, requestId)"
          >
            Retry publication details
          </button>
        </p>
        <p
          v-else-if="!publicationDetails?.current_release && !anonymousVisitor"
          class="data-assets-note"
        >
          No managed release has been published. A legacy baseline or proposal has no immutable
          published declaration yet.
        </p>

        <section
          v-if="isBroken"
          class="product-compatibility-alert"
          role="status"
          aria-label="Published schema compatibility"
        >
          <AlertTriangle aria-hidden="true" />
          <div>
            <strong v-if="compatibilityIssues.size"
              >{{ compatibilityIssues.size }}
              {{ compatibilityIssues.size === 1 ? 'asset breaks' : 'assets break' }} the published
              schema</strong
            >
            <strong v-else>Published schema compatibility is broken</strong>
            <p v-if="compatibilityLoading">Loading compatibility findings…</p>
            <p v-else-if="compatibilityError" role="alert">
              {{ compatibilityError }}
              <button type="button" class="text-link" @click="loadProduct">Reload product</button>
            </p>
            <p v-else-if="anonymousVisitor">
              Sign in to view the affected assets and scan findings.
              <button type="button" class="text-link" @click="requestSignIn()">Sign in</button>
            </p>
            <p v-else>
              Compared with v{{ compatibility?.version ?? product.current_published_version }} ·
              Latest source scan
            </p>
          </div>
        </section>
        <MarketplacePageNavigation
          scope="page"
          class="data-product-tabs"
          aria-label="Data product sections"
          :items="pageNavigationItems"
          :active-id="activeTab"
          mode="tabs"
          @select="(id) => selectTab(id as Parameters<typeof selectTab>[0])"
      /></template>
      <MarketplaceDetailLayout
        sidebar="compact"
        v-if="activeTab === 'overview'"
        id="product-panel-overview"
        class="data-product-layout"
        role="tabpanel"
        tabindex="0"
        aria-labelledby="product-tab-overview"
      >
        <div class="data-product-main">
          <section class="data-product-card about-product-card">
            <h2>About this data product</h2>
            <dl class="data-product-metadata">
              <div class="data-product-metadata__item">
                <span class="data-product-metadata__icon"
                  ><DomainIconBadge v-if="domain" :icon="domain.icon" size="small" /><EntityIcon
                    v-else
                    entity-type="data_domain"
                    size="sm"
                /></span>
                <div>
                  <dt>Domain</dt>
                  <dd>
                    <a v-if="domain" :href="`#domains/${domain.id}`">{{ domain.name }}</a
                    ><span v-else>Unavailable</span>
                  </dd>
                </div>
              </div>
              <div class="data-product-metadata__item">
                <span class="data-product-metadata__icon"
                  ><EntityIcon entity-type="data_product" size="sm"
                /></span>
                <div>
                  <dt>Data product type</dt>
                  <dd>{{ product.type }}</dd>
                </div>
              </div>
              <div class="data-product-metadata__item">
                <span class="data-product-metadata__icon"><MarketplaceIcon name="clock" /></span>
                <div>
                  <dt>Update frequency</dt>
                  <dd>{{ product.update_frequency }}</dd>
                </div>
              </div>
              <div class="data-product-metadata__item">
                <span class="data-product-metadata__icon"><MarketplaceIcon name="calendar" /></span>
                <div>
                  <dt>Last updated</dt>
                  <dd>{{ formattedLastUpdated }}</dd>
                </div>
              </div>
            </dl>
          </section>

          <section v-if="product.definition" class="data-product-card description-product-card">
            <h2>Description</h2>
            <p class="data-product-introduction__definition page-header__description">
              {{ product.definition }}
            </p>
          </section>

          <section class="data-product-card data-assets-card">
            <header class="data-product-section-header">
              <div class="data-assets-card__heading">
                <h2>Data assets</h2>
                <p v-if="!dataAssetsError" class="data-assets-note">
                  {{ dataAssetsTotal }} linked {{ dataAssetsTotal === 1 ? 'asset' : 'assets' }}
                </p>
              </div>
              <button type="button" class="data-product-link" @click="selectTab('data-assets')">
                View all data assets <MarketplaceIcon name="arrow" />
              </button>
            </header>
            <p v-if="dataAssetsError" class="data-assets-note" role="alert">
              {{ dataAssetsError }}
            </p>
            <p v-else-if="!dataAssets.length" class="data-assets-note">
              No data assets are linked to this data product yet.
            </p>
            <DataAssetsTable
              v-else
              :assets="dataAssets"
              preview
              :classifications="classifications"
              :classifications-loading="classificationsLoading"
              :quality-by-asset="qualityByAsset"
              :quality-loading="qualityLoading"
              :quality-error="qualityError"
              :compatibility-issues="compatibilityIssues"
              :compatibility-version="compatibility?.version ?? undefined"
              @quality="selectedQualityAsset = $event"
            />
          </section>
          <CommentsSection entity-type="data_product" :entity-id="product.id" />
        </div>

        <aside class="data-product-sidebar">
          <DataProductReviewCard v-if="currentUser" :product-id="product.id" />
          <DataProductQualityCard
            v-if="experienceEnabled('quality_remediation_enabled')"
            :assessment="qualityAssessment"
            :loading="qualityLoading"
            :error="qualityError"
            @retry="loadProductQuality(product.id, requestId)"
          />
          <section class="data-product-card ownership-card">
            <h2>Ownership</h2>
            <div v-if="productOwner" class="owner-entry">
              <h3>
                {{
                  product.ownership_acknowledged === false
                    ? 'Proposed data product owner'
                    : 'Data product owner'
                }}
              </h3>
              <div class="owner-entry__person">
                <UserLink :user-id="productOwner.id" :display-name="productOwnerName" show-avatar />
              </div>
            </div>
            <p v-else class="data-product-empty">Data product owner information is unavailable.</p>
            <div v-if="domainOwner" class="owner-entry owner-entry--domain">
              <h3>Data domain owner</h3>
              <div class="owner-entry__person">
                <UserLink :user-id="domainOwner.id" :display-name="domainOwnerName" show-avatar />
              </div>
            </div>
          </section>

          <section class="data-product-card publication-card">
            <h2>Publication</h2>
            <p v-if="anonymousVisitor" class="publication-signin-note">
              <button
                type="button"
                class="text-link"
                @click="requestSignIn(`products/${product.id}`)"
              >
                Sign in
              </button>
              to view publication details and immutable declarations.
            </p>
            <p v-else-if="publicationLoading" role="status">Loading publication details…</p>
            <p v-else-if="publicationError" role="alert">{{ publicationError }}</p>
            <dl v-else>
              <div>
                <dt>Method</dt>
                <dd>
                  {{
                    publicationMethod(
                      publicationDetails?.publication_method,
                      publicationDetails?.creation_method_known ?? false,
                      !!product.current_published_version,
                    ).label
                  }}
                </dd>
              </div>
              <div v-if="publicationDetails?.creation_actor">
                <dt>Created by</dt>
                <dd>
                  <PublicationActor
                    :display-name="publicationDetails.creation_actor.name"
                    :user-id="
                      publicationDetails.creation_actor.kind === 'user'
                        ? publicationDetails.creation_actor.id
                        : null
                    "
                  />
                </dd>
              </div>
              <template v-if="publicationDetails?.current_release">
                <div>
                  <dt>Publisher</dt>
                  <dd>
                    <PublicationActor
                      :display-name="publicationDetails.current_release.publisher?.name"
                      :user-id="
                        publicationDetails.current_release.publisher?.kind === 'user'
                          ? publicationDetails.current_release.publisher.id
                          : null
                      "
                    />
                  </dd>
                </div>
                <div>
                  <dt>Channel</dt>
                  <dd>{{ publicationChannel(publicationDetails.current_release.channel) }}</dd>
                </div>
                <div v-if="publicationDetails.current_release.provenance?.pipeline">
                  <dt>Pipeline</dt>
                  <dd>{{ publicationDetails.current_release.provenance.pipeline }}</dd>
                </div>
                <div v-if="publicationDetails.current_release.provenance?.repository">
                  <dt>Repository</dt>
                  <dd>{{ publicationDetails.current_release.provenance.repository }}</dd>
                </div>
                <div v-if="publicationDetails.current_release.provenance?.commit">
                  <dt>Commit</dt>
                  <dd>{{ publicationDetails.current_release.provenance.commit }}</dd>
                </div>
                <div v-if="publicationDetails.current_release.provenance?.run">
                  <dt>Run</dt>
                  <dd>{{ publicationDetails.current_release.provenance.run }}</dd>
                </div>
                <div>
                  <dt>Latest release</dt>
                  <dd>v{{ publicationDetails.current_release.version }}</dd>
                </div>
              </template>
            </dl>
          </section>

          <ClassificationCard
            :target="{ target_type: 'DATA_PRODUCT', target_id: product.id }"
            :entity-name="product.name"
            :result="classifications.get(`DATA_PRODUCT:${product.id}`)"
            :loading="classificationsLoading"
            :error="classificationsError"
            :can-manage="currentUser?.role === 'admin'"
            @retry="classificationBatch.reload"
            @saved="classificationBatch.reload"
          />
          <TagsCard
            :entity-id="product.id"
            entity-type="data_product"
            :entity-name="product.name"
            @saved="classificationBatch.reload"
          />

          <section class="data-product-card governance-card">
            <h2>Governance &amp; classification</h2>
            <dl>
              <div>
                <dt>Certification</dt>
                <dd>{{ product.certification_status ? 'Certified' : 'Not certified' }}</dd>
              </div>
              <div>
                <dt>Status</dt>
                <dd>{{ DATA_PRODUCT_STATUSES[product.status].label }}</dd>
              </div>
              <div>
                <dt>Domain</dt>
                <dd>
                  <a v-if="domain" :href="`#domains/${domain.id}`">{{ domain.name }}</a
                  ><span v-else>Unavailable</span>
                </dd>
              </div>
              <div>
                <dt>Data product type</dt>
                <dd>{{ product.type }}</dd>
              </div>
              <div>
                <dt>Update frequency</dt>
                <dd>{{ product.update_frequency }}</dd>
              </div>
            </dl>
          </section>
        </aside>
      </MarketplaceDetailLayout>
      <section
        v-else-if="activeTab === 'data-assets'"
        id="product-panel-data-assets"
        class="data-product-card data-assets-panel"
        role="tabpanel"
        tabindex="0"
        aria-labelledby="product-tab-data-assets"
      >
        <header class="data-product-section-header">
          <div>
            <h2>Data assets</h2>
            <p v-if="dataAssetsError" class="data-assets-note" role="alert">
              {{ dataAssetsError }}
            </p>
            <p v-else class="data-assets-note">{{ dataAssetsTotal }} linked to this data product</p>
          </div>
        </header>
        <p v-if="!dataAssetsError && !dataAssets.length" class="data-product-empty">
          No data assets are linked to this data product yet.
        </p>
        <DataAssetsTable
          v-else-if="!dataAssetsError"
          :assets="dataAssets"
          :classifications="classifications"
          :classifications-loading="classificationsLoading"
          :quality-by-asset="qualityByAsset"
          :quality-loading="qualityLoading"
          :quality-error="qualityError"
          :compatibility-issues="compatibilityIssues"
          :compatibility-version="compatibility?.version ?? undefined"
          @quality="selectedQualityAsset = $event"
        />
        <p v-if="classificationsError" class="tag-error" role="alert">
          {{ classificationsError }}
          <button class="classification-link" @click="classificationBatch.reload">
            Retry classifications
          </button>
        </p>
      </section>
      <section
        v-else-if="activeTab === 'explorer'"
        id="product-panel-explorer"
        role="tabpanel"
        aria-labelledby="product-tab-explorer"
      >
        <DataExplorer :key="product.id" :root-id="product.id" :adapter="getProductExplorer" />
      </section>
      <section
        v-else-if="activeTab === 'releases'"
        id="product-panel-releases"
        class="data-product-card data-assets-panel"
        role="tabpanel"
        tabindex="0"
        aria-labelledby="product-tab-releases"
      >
        <DataProductReleases
          :product-id="product.id"
          :current-version="product.current_published_version"
          @view-contract="contractVersion = $event"
        />
      </section>
      <section
        v-else-if="activeTab === 'business-terms'"
        id="product-panel-business-terms"
        class="data-product-card data-assets-panel"
        role="tabpanel"
        tabindex="0"
        aria-labelledby="product-tab-business-terms"
      >
        <DataProductBusinessTerms :product-id="product.id" :current-user="currentUser" />
      </section>
      <section
        v-else-if="activeTab === 'data-use-contracts'"
        id="product-panel-data-use-contracts"
        class="data-product-card data-assets-panel"
        role="tabpanel"
        tabindex="0"
        aria-labelledby="product-tab-data-use-contracts"
      >
        <DataProductDataUseContracts
          :key="`${currentUser?.id}:${currentUser?.role}`"
          :product-id="product.id"
        />
      </section>
      <DataProductYamlDialog
        v-if="contractVersion && publicationDetails"
        :key="product.id"
        :product="product"
        :details="publicationDetails"
        :initial-version="contractVersion"
        @close="contractVersion = null" />
      <DataProductPublicationDialog
        v-if="publicationMode && publicationDetails"
        :key="product.id"
        :product="product"
        :details="publicationDetails"
        :new-major="publicationMode === 'major'"
        @close="publicationMode = null"
        @published="loadProduct"
        @proposed="majorProposed" />
      <ReportIssueDialog
        v-if="reportOpen && product"
        :key="product.id"
        :subject="{ subject_type: 'data_product', subject_id: product.id, role: 'PRIMARY' }"
        :subject-name="product.name"
        :domain-id="product.domain_id"
        :domain-name="domain?.name ?? ''"
        :candidate-product-id="product.id"
        @close="reportOpen = false"
        @reported="issueReported" />
      <IssueReportConfirmation
        v-if="issueConfirmation"
        :reference="issueConfirmation.reference"
        :domain-name="issueConfirmation.data_domain.name"
        @dismiss="issueConfirmation = null" />
      <DataAssetQualityDetailsModal
        v-if="selectedQualityAsset"
        :key="selectedQualityAsset.asset.id"
        :asset="selectedQualityAsset"
        @close="selectedQualityAsset = null"
    /></MarketplacePage>
  </section>
</template>

<style scoped>
.product-compatibility-alert {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  margin-block: var(--space-3);
  padding: var(--space-3) var(--space-4);
  border: var(--border-width) solid color-mix(in srgb, var(--status-danger) 30%, var(--bg-surface));
  border-radius: var(--radius-md);
  color: var(--status-danger);
  font-size: var(--font-size-caption);
}
.product-compatibility-alert > svg {
  width: var(--space-5);
  height: var(--space-5);
  flex: 0 0 auto;
}
.product-compatibility-alert p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.data-product-detail {
  padding-bottom: var(--space-9);
}
.data-product-loading {
  display: grid;
  gap: var(--space-4);
}
.data-product-skeleton {
  display: block;
  border-radius: var(--radius-card);
  background: var(--bg-subtle);
  animation: skeleton-pulse 1.4s ease-in-out infinite alternate;
}
.data-product-skeleton--hero {
  min-height: 180px;
}
.data-product-skeleton--content {
  min-height: 280px;
}
.data-product-state {
  display: grid;
  justify-items: start;
  gap: var(--space-3);
  padding: var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.data-product-state h1 {
  margin: 0;
}
.data-product-state p {
  margin: 0;
  color: var(--fg-secondary);
}

/* Publication context wraps below the title without widening the compact hero. */
.data-product-summary {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-4);
  margin-top: var(--space-3);
}
.data-product-actions {
  display: flex;
  flex-wrap: wrap;
  flex-shrink: 0;
  align-items: center;
  gap: var(--space-2);
}
.view-product-contract {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
.view-product-contract svg {
  width: var(--entity-icon-sm);
  height: var(--entity-icon-sm);
}
.data-product-publication-badges {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}
.product-version-badge,
.product-channel-badge {
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--status-neutral-bg);
  color: var(--fg-primary);
  font-size: var(--font-size-badge);
  font-weight: var(--font-weight-semibold);
}
.product-major-navigation {
  display: flex;
  flex: 0 1 auto;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.product-major-navigation a {
  padding: var(--space-1) var(--space-3);
  border-radius: var(--radius-pill);
  background: var(--status-neutral-bg);
  color: var(--fg-primary);
  text-decoration: none;
}
.product-major-navigation a[aria-current='page'] {
  background: var(--brand-soft);
  color: var(--brand-text);
}
.product-major-navigation .product-predecessor-link {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  margin-left: auto;
  background: transparent;
}
.product-predecessor-link :deep(.icon) {
  width: var(--entity-icon-xs);
  height: var(--entity-icon-xs);
}
.publication-card h2 {
  margin-bottom: var(--space-3);
}
.publication-card dl {
  display: grid;
  gap: var(--space-2);
  margin: 0;
}
.publication-card dl > div {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  align-items: center;
  gap: var(--space-3);
}
.publication-card dt {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.publication-card dd {
  min-width: 0;
  margin: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
}
@media (max-width: 960px) {
  .data-product-actions {
    align-items: flex-start;
  }
}
.data-product-actions__error {
  flex-basis: 100%;
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.favorite-button.is-favorite :deep(.icon) {
  fill: currentColor;
}
.data-product-actions .button:disabled {
  cursor: not-allowed;
  opacity: var(--disabled-opacity);
}
.access-requested {
  display: inline-flex;
  min-height: 44px;
  align-items: center;
  gap: var(--space-2);
  padding-inline: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  font-weight: 600;
}
.access-requested :deep(.icon) {
  width: 16px;
  height: 16px;
  color: var(--status-success);
}
.data-product-hero h1 {
  margin: 0;
  color: var(--fg-heading);
  overflow-wrap: anywhere;
}
.certification-badge {
  display: inline-flex;
  min-height: 28px;
  align-items: center;
  gap: var(--space-1);
  margin-top: 0;
  padding-inline: var(--space-2);
  border-radius: var(--radius-pill);
  font-size: var(--font-size-badge);
  font-weight: 600;
}
.certification-badge :deep(.icon) {
  width: 14px;
  height: 14px;
}
.certification-badge--certified {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.certification-badge--not-certified {
  background: var(--status-neutral-bg);
  color: var(--fg-secondary);
}

.data-product-main,
.data-product-sidebar {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: var(--layout-card-gap);
}
.data-product-card {
  min-width: 0;
  padding: var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.data-product-card h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
  font-weight: 600;
}
.data-product-introduction__definition {
  max-width: var(--layout-prose-measure);
  margin: var(--space-3) 0 0;
  color: var(--fg-secondary);
  white-space: pre-wrap;
}
.data-product-metadata {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-3);
  margin: var(--space-5) 0 0;
}
.data-product-metadata__item {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: var(--space-2);
  align-items: center;
  min-width: 0;
}
.data-product-metadata__icon {
  display: inline-grid;
  width: 42px;
  height: 42px;
  place-items: center;
  border-radius: 50%;
  background: var(--bg-subtle);
  color: var(--link-color);
}
.data-product-metadata__icon :deep(.icon) {
  width: 20px;
  height: 20px;
}
.data-product-metadata__icon :deep(.domain-icon-badge) {
  width: 42px;
  height: 42px;
  border-radius: 50%;
  background: transparent;
}
.data-product-metadata__icon :deep(.domain-icon-badge .icon) {
  width: 20px;
  height: 20px;
}
.data-product-metadata dt,
.governance-card dt {
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.data-product-metadata dd {
  margin: 2px 0 0;
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  font-weight: 600;
  overflow-wrap: anywhere;
}
.data-product-metadata dd a,
.governance-card dd a {
  color: var(--link-color);
  text-decoration: none;
}
.data-product-metadata dd a:hover,
.governance-card dd a:hover {
  text-decoration: underline;
}
.data-product-section-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-3);
}
.data-product-section-header p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.data-product-section-header .data-assets-note,
.data-assets-note {
  margin: var(--space-1) 0 0;
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
}
.data-assets-card__heading {
  min-width: 0;
}
.data-product-link {
  display: inline-flex;
  min-height: 40px;
  align-items: center;
  gap: var(--space-1);
  padding: var(--space-1);
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--link-color);
  font-size: var(--font-size-caption);
  white-space: nowrap;
}
.data-product-link :deep(.icon) {
  width: 14px;
  height: 14px;
}
.ownership-card > h2,
.governance-card > h2 {
  margin-bottom: var(--space-3);
}
.owner-entry {
  padding-top: var(--space-3);
  border-top: 1px solid var(--border-subtle);
}
.owner-entry h3 {
  margin: 0 0 var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-weight: 500;
}
.owner-entry__person {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-height: 40px;
}
.owner-entry__person strong {
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
}
.owner-entry--domain {
  margin-top: var(--space-3);
}
.data-product-empty {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.governance-card dl {
  display: grid;
  gap: 0;
  margin: 0;
}
.governance-card dl > div {
  display: flex;
  justify-content: space-between;
  gap: var(--space-3);
  padding-block: var(--space-2);
  border-bottom: 1px solid var(--border-subtle);
}
.governance-card dl > div:last-child {
  border-bottom: 0;
}
.governance-card dd {
  margin: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-badge);
  font-weight: 600;
  text-align: right;
  overflow-wrap: anywhere;
}
.data-assets-panel {
  margin-top: var(--space-4);
}
.data-product-detail a:focus-visible,
.data-product-detail button:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
@keyframes skeleton-pulse {
  from {
    opacity: 0.55;
  }
  to {
    opacity: 1;
  }
}
@media (max-width: 1100px) {
  .data-product-metadata {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 1023px) {
  .data-product-sidebar {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    align-items: start;
  }
}
@media (max-width: 800px) {
  .data-product-hero {
    flex-direction: column;
  }
  .data-product-actions {
    width: 100%;
  }
  .request-access-button,
  .favorite-button {
    flex: 1;
  }
}
@media (max-width: 720px) {
  .product-major-navigation .product-predecessor-link {
    margin-left: 0;
  }
  .data-product-detail {
    padding-bottom: var(--space-7);
  }

  .data-product-metadata,
  .data-product-sidebar {
    grid-template-columns: 1fr;
  }
  .data-product-section-header {
    align-items: flex-start;
    flex-direction: column;
  }
  .data-product-link {
    padding-left: 0;
  }
}
</style>

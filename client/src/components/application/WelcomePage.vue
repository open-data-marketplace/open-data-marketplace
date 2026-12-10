<script setup lang="ts">
import StartPagePreferences from './StartPagePreferences.vue';
import { provideProductReviewProgress } from '../../composables/useProductReviewProgress';
import { usePageIdentity } from '../../composables/usePageIdentity';
import {
  ApiError,
  canReadMaturity,
  getAuthProviders,
  onResourceNotFound,
} from '../../services/auth';
import EntityIcon from '../shared/EntityIcon.vue';
import { Database, Settings, Sparkles } from '@lucide/vue';
import { entityVisualTokens } from '../shared/entityVisuals';
import {
  hasUnsavedChanges,
  requestUnsavedAction,
  unsavedDecision,
  useUnsavedChanges,
} from '../../composables/useUnsavedChanges';
import { viewReturnRoute } from '../../composables/usePersistentViewState';
import { experienceRouteEnabled } from '../../services/experienceState';
import { requestSignIn } from '../../services/accessState';
import {
  normalizeRoutePath,
  protectedRoute,
  routeDetailEndpoints,
} from '../../services/applicationAccess';
import { getMyTaskCount } from '../../services/myTasks';
import { primaryNavigationRoute } from './primaryNavigation';
import { useNavigationOverflow } from '../../composables/useNavigationOverflow';
import {
  primaryNavigation as navigation,
  dropdownNavigation as moreGroups,
  type NavigationItem,
} from './marketplaceNavigation';
import { provideAgentAvailability } from '../../composables/useAgentAvailability';
import {
  createLazyRouteComponent,
  lazyComponent as lazyLocalComponent,
} from '../shared/lazyComponent';
import { computed, nextTick, onMounted, onUnmounted, ref, useId, watch } from 'vue';
import type { TechnicalMetadataTab } from '../technical_metadata/TechnicalMetadataAdmin.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import RouteLoadingState from '../shared/RouteLoadingState.vue';
import AppBreadcrumb from '../shared/AppBreadcrumb.vue';
import { marketplacePageLayout } from '../shared/marketplaceLayouts';
import AppSelect from '../shared/AppSelect.vue';
import { branding, assetUrl, fallbackLogo } from '../../services/branding';
import { useTheme, type ThemePreference } from '../../composables/useTheme';
import type { User } from '../../services/auth';
import {
  getEffectiveCapabilities,
  type AuthorizationResource,
  type CapabilityContext,
} from '../../services/authorization';
import type { EffectiveCapabilities } from '../../services/generated/effective_capabilities';

// Load each page or advanced panel only when navigation makes it visible.
const lazyComponent = createLazyRouteComponent(RouteLoadingState);
// Recovery pages should not add their artwork and controls to successful catalogue visits.
const AuthenticationRequiredPage = lazyComponent(
  () => import('../auth/AuthenticationRequiredPage.vue'),
);
const MarketplaceNotFound = lazyComponent(() => import('../shared/MarketplaceNotFound.vue'));
// The all-sections directory loads on arrival, keeping the shell's page-announcement behavior within its startup budget.
const SectionDirectory = lazyComponent(() => import('./SectionDirectory.vue'));
// Integration documentation loads when an integrator opens it from More.
const DeveloperPortal = lazyComponent(() => import('./DeveloperPortal.vue'));
const DataManagementMaturityPage = lazyComponent(
  () => import('../data_management_maturity/DataManagementMaturityPage.vue'),
);
const TagsOverview = lazyComponent(() => import('../tags/TagsOverview.vue'));
const ServerSettingsDialog = lazyLocalComponent(
  () => import('../settings/ServerSettingsDialog.vue'),
);
// Load the credential form only after the user selects Change password.
const PasswordChangePopover = lazyLocalComponent(() => import('../auth/PasswordChangePopover.vue'));
const ApplicationDomainDetail = lazyComponent(
  () => import('../application_domain/ApplicationDomainDetail.vue'),
);
const SourceSystemCatalogueDetail = lazyComponent(
  () => import('../source_system/SourceSystemCatalogueDetail.vue'),
);
const ApplicationDomainsOverview = lazyComponent(
  () => import('../application_domain/ApplicationDomainsOverview.vue'),
);
const DomainsOverview = lazyComponent(() => import('../data_domain/DomainsOverview.vue'));
const DomainsDiscovery = lazyComponent(() => import('../data_domain/DomainsDiscovery.vue'));
const DomainConsumerDetail = lazyComponent(() => import('../data_domain/DomainConsumerDetail.vue'));
const GlossaryOverview = lazyComponent(() => import('../business_glossary/GlossaryOverview.vue'));
const BusinessTermsOverview = lazyComponent(
  () => import('../business_term/BusinessTermsOverview.vue'),
);
const EditGlossaryPage = lazyComponent(() => import('../business_glossary/EditGlossaryPage.vue'));
const GlossaryRelationshipsPage = lazyComponent(
  () => import('../relationship/GlossaryRelationshipsPage.vue'),
);
const GlossaryDetailPage = lazyComponent(
  () => import('../business_glossary/GlossaryDetailPage.vue'),
);
const CreateBusinessTermPage = lazyComponent(
  () => import('../business_term/CreateBusinessTermPage.vue'),
);
const BusinessTermEditorPage = lazyComponent(
  () => import('../business_term/BusinessTermEditorPage.vue'),
);
const BusinessTermRelationshipsPage = lazyComponent(
  () => import('../business_term/BusinessTermRelationshipsPage.vue'),
);
const BusinessTermDetailPage = lazyComponent(
  () => import('../business_term/BusinessTermDetailPage.vue'),
);
const DataProductsOverview = lazyComponent(
  () => import('../data_product/DataProductsOverview.vue'),
);
const DataProductReviewProgress = lazyComponent(
  () => import('../data_product/DataProductReviewProgress.vue'),
);
const DataProductReviewPage = lazyComponent(
  () => import('../data_product/DataProductReviewPage.vue'),
);
const DataProductConsumerDetail = lazyComponent(
  () => import('../data_product/DataProductConsumerDetail.vue'),
);
const AccessRequestReviewPage = lazyComponent(
  () => import('../data_use_contract/AccessRequestReviewPage.vue'),
);
const RequestDataUseContractPage = lazyComponent(
  () => import('../data_use_contract/RequestDataUseContractPage.vue'),
);
const DataUseContractsOverview = lazyComponent(
  () => import('../data_use_contract/DataUseContractsOverview.vue'),
);
const DataUseContractDetailPage = lazyComponent(
  () => import('../data_use_contract/DataUseContractDetailPage.vue'),
);
const MyTasksPage = lazyComponent(() => import('../tasks/MyTasksPage.vue'));
const DataAssetsOverview = lazyComponent(() => import('../asset/DataAssetsOverview.vue'));
const LogicalModelsPage = lazyComponent(
  () => import('../logical_data_model/LogicalModelsPage.vue'),
);
const LogicalDataModelPage = lazyComponent(
  () => import('../logical_data_model/LogicalDataModelPage.vue'),
);
const BusinessRulesPage = lazyComponent(() => import('../business_rule/BusinessRulesPage.vue'));
const DataQualityOverview = lazyComponent(() => import('../data_quality/DataQualityOverview.vue'));
const DataIssuesOverview = lazyComponent(() => import('../data_issues/DataIssuesOverview.vue'));
const DataIssueDetail = lazyComponent(() => import('../data_issues/DataIssueDetail.vue'));
const CustomLineagePage = lazyComponent(() => import('../asset/CustomLineagePage.vue'));
const DataAssetDetailPage = lazyComponent(() => import('../asset/DataAssetDetailPage.vue'));
const DataAssetEditPage = lazyComponent(() => import('../asset/DataAssetEditPage.vue'));
const UseCasesOverview = lazyComponent(() => import('../use_case/UseCasesOverview.vue'));
const UseCaseConsumerDetail = lazyComponent(() => import('../use_case/UseCaseConsumerDetail.vue'));
const CreateUseCasePage = lazyComponent(() => import('../use_case/CreateUseCasePage.vue'));
const EditUseCasePage = lazyComponent(() => import('../use_case/EditUseCasePage.vue'));
const CreateDataProductPage = lazyComponent(
  () => import('../data_product/CreateDataProductPage.vue'),
);
const EditDataProductPage = lazyComponent(() => import('../data_product/EditDataProductPage.vue'));
const UsersOverview = lazyComponent(() => import('../user_record/UsersOverview.vue'));
const UserDetailsPage = lazyComponent(() => import('../user_record/UserDetailsPage.vue'));
const SavedProductsPage = lazyComponent(() => import('../discover/SavedProductsPage.vue'));
const MarketplaceHome = lazyComponent(() => import('../discover/MarketplaceHome.vue'));
const SearchResultsPage = lazyComponent(() => import('../search/SearchResultsPage.vue'));
const AgentPage = lazyComponent(() => import('../agent/AgentPage.vue'));
const TechnicalMetadataAdmin = lazyComponent(
  () => import('../technical_metadata/TechnicalMetadataAdmin.vue'),
);

const ClassificationOverview = lazyComponent(
  () => import('../classification/ClassificationOverview.vue'),
);
const CDEOverview = lazyComponent(() => import('../critical_data_element/CDEOverview.vue'));
const CDEDetail = lazyComponent(() => import('../critical_data_element/CDEDetail.vue'));
// Governance follows the catalogue stable-ID hash navigation.
const agentAvailable = provideAgentAvailability();

const props = defineProps<{
  user?: User;
  publicMode?: boolean;
  registrationEnabled?: boolean;
  loggingOut?: boolean;
  logoutError?: string;
}>();
const trackedReview = provideProductReviewProgress();
// Discard references when leaving the session so another account cannot inherit the pop-up.
watch(
  () => props.user?.id,
  () => {
    trackedReview.value = null;
  },
);
const emit = defineEmits<{ logout: []; updated: [user: User]; signin: []; register: [] }>();
function canonicalRoute(route: string): string {
  // Saved discovery links open the live Data Domain catalogue instead of the removed sample page.
  if (route === 'catalogue-domains') return 'domains';
  // Public legacy links resolve real approved records rather than bundled sample-card fallbacks.
  if (!props.user && /^product\/\d+$/.test(route)) return route.replace(/^product\//, 'products/');
  if (!props.user && /^domain\/\d+$/.test(route)) return route.replace(/^domain\//, 'domains/');
  if (route === 'admin/source-systems') return 'admin/technical-metadata/source-systems';
  if (route === 'admin/technical-metadata') return 'admin/technical-metadata/asset-types';
  return route;
}

function routePath(hashRoute: string): string {
  return normalizeRoutePath(hashRoute.split('?')[0]);
}

function locationRoute(): string {
  // A hashless missing deep link must remain the same destination after reload, Back and Forward.
  return (
    window.location.hash.slice(1) || window.location.pathname.replace(/^\/|\/$/g, '') || 'discover'
  );
}

// Server configuration stays in a modal above the current catalogue page.
const settingsOpen = ref(false);
function openSettings() {
  if (profileMenu.value) {
    profileMenu.value.open = false;
    profileMenu.value.querySelector('summary')?.focus();
  }
  settingsOpen.value = true;
}

const initialHashRoute = locationRoute();
const view = ref(canonicalRoute(routePath(initialHashRoute || 'discover')));
const missingEntity = ref(false);
const retryVersion = ref(0);
type LogicalModelView = 'entities' | 'diagram' | 'attributes' | 'explorer' | 'ai-mapper';
// Model views share one route entry; its validated third segment selects the deferred content.
const logicalModelId = computed(() => {
  const match =
    /^logical-data-models\/(\d+)\/(?:(?:entities|attributes)(?:\/\d+(?:\/edit)?)?|diagram|explorer|ai-mapper)$/.exec(
      view.value,
    );
  return match ? Number(match[1]) : undefined;
});
// Preserve the native main element and skip-link focus while selecting the page's structural width.
const pageLayout = computed(() => marketplacePageLayout(view.value));
const routeQuery = ref(initialHashRoute.split('?')[1] ?? '');
// Catalogue controls replace the URL locally; reopening a shortcut must hydrate it afresh.
const productNavigationVersion = ref(0);
const technicalMetadataMatch = computed(() =>
  /^admin\/technical-metadata\/(?:(source-systems)(?:\/create|\/(\d+)(?:\/(overview|catalog-mapping|catalogs|databases|tables|columns|relationships|history|settings|edit|filter-groups|mapping-catalogs|marketplace-catalogs|reconciliation))?)?|(move-assets|scan-queue|metamodel-overview|asset-types|relationship-types|attribute-definitions))$/.exec(
    view.value,
  ),
);
const isTechnicalMetadata = computed(() => technicalMetadataMatch.value !== null);
const technicalMetadataTab = computed(
  () =>
    (technicalMetadataMatch.value?.[1] ??
      technicalMetadataMatch.value?.[4] ??
      'asset-types') as TechnicalMetadataTab,
);
const sourceSystemId = computed(() => Number(technicalMetadataMatch.value?.[2] ?? 0));
const sourceDetailTab = computed(() => technicalMetadataMatch.value?.[3] ?? 'overview');
const applicationDomainDetailId = computed(() =>
  Number(
    /^application-domains\/(\d+)(?:\/(?:custodians|source-systems))?$/.exec(view.value)?.[1] ?? 0,
  ),
);
const sourceCatalogueId = computed(() =>
  Number(/^source-systems\/(\d+)$/.exec(view.value)?.[1] ?? 0),
);
const classificationDetailCode = computed(() => /^classifications\/([^/]+)$/.exec(view.value)?.[1]);
const tagDetailId = computed(() => Number(/^tags\/(\d+)$/.exec(view.value)?.[1] ?? 0));
const dataIssueDetailId = computed(() => Number(/^data-issues\/(\d+)$/.exec(view.value)?.[1] ?? 0));
const consumerDomainId = computed(() => Number(/^domains\/(\d+)$/.exec(view.value)?.[1] ?? 0));
const businessLayerCollectionId = computed(
  () => Number(new URLSearchParams(routeQuery.value).get('collection')) || undefined,
);
const glossaryEditId = computed(() => Number(/^glossary\/(\d+)\/edit$/.exec(view.value)?.[1] ?? 0));
const glossaryDetailId = computed(() =>
  Number(
    /^glossary\/(\d+)(?:\/relationship-types|\/graph|\/ai-mapper|\/about)?$/.exec(
      view.value,
    )?.[1] ?? 0,
  ),
);
const businessTermCreateGlossaryId = computed(() =>
  Number(/^glossary\/(\d+)\/business-terms\/create$/.exec(view.value)?.[1] ?? 0),
);
const glossaryRelationshipsId = computed(() =>
  Number(/^glossary\/(\d+)\/relationships$/.exec(view.value)?.[1] ?? 0),
);
const glossaryDetailTab = computed(() =>
  view.value.endsWith('/relationship-types')
    ? ('relationships' as const)
    : view.value.endsWith('/graph')
      ? ('graph' as const)
      : view.value.endsWith('/ai-mapper')
        ? ('ai-mapper' as const)
        : view.value.endsWith('/about')
          ? ('about' as const)
          : undefined,
);
const businessTermEditId = computed(() =>
  Number(/^business-terms\/(\d+)\/edit$/.exec(view.value)?.[1] ?? 0),
);
const businessTermDetailId = computed(() =>
  Number(/^business-terms\/(\d+)(?:\/explorer)?$/.exec(view.value)?.[1] ?? 0),
);
const businessTermRelationshipsId = computed(() =>
  Number(/^business-terms\/(\d+)\/relationships$/.exec(view.value)?.[1] ?? 0),
);
type CapabilityName = Exclude<
  keyof EffectiveCapabilities,
  'resource_type' | 'contribution_restriction'
>;
interface RouteCapabilityTarget {
  resourceType: AuthorizationResource;
  context: CapabilityContext;
  capability: CapabilityName;
}
const routeCapabilityTarget = computed<RouteCapabilityTarget | null>(() => {
  if (view.value === 'data-management-maturity') {
    if (!canReadMaturity(props.user)) return null;
    return {
      resourceType: 'data_management_maturity',
      context: {},
      capability: 'read',
    };
  }
  if (
    view.value === 'users' ||
    view.value === 'admin/domains' ||
    view.value === 'admin/application-domains'
  ) {
    return {
      resourceType: 'platform_administration',
      context: {},
      capability: 'edit',
    };
  }
  if (dataAssetEditId.value > 0) {
    // Asset editing follows custody for this asset rather than platform administration.
    return {
      resourceType: 'data_asset',
      context: { resourceId: dataAssetEditId.value },
      capability: 'edit',
    };
  }
  // Delegated teams use group API capabilities rather than connection-administration permission.
  if (isTechnicalMetadata.value && sourceDetailTab.value === 'filter-groups') return null;
  // Reading source metadata never requires authority to start scans or configure connectors.
  if (
    isTechnicalMetadata.value &&
    technicalMetadataTab.value === 'source-systems' &&
    !view.value.endsWith('/create') &&
    (['overview', 'catalogs', 'databases', 'tables', 'columns'].includes(sourceDetailTab.value) ||
      (!props.user && sourceDetailTab.value === 'history'))
  )
    return null;
  if (isTechnicalMetadata.value) {
    return {
      resourceType:
        technicalMetadataTab.value === 'source-systems' ? 'source_system' : 'technical_metadata',
      context: sourceSystemId.value ? { resourceId: sourceSystemId.value } : {},
      capability:
        technicalMetadataTab.value === 'source-systems'
          ? view.value.endsWith('/create')
            ? 'create'
            : sourceDetailTab.value === 'edit' || sourceDetailTab.value === 'settings'
              ? 'edit'
              : 'scan'
          : 'edit',
    };
  }
  if (!props.user) return null;
  const creating = dataProductCreate.value
    ? 'data_product'
    : useCaseCreate.value
      ? 'use_case'
      : null;
  if (creating) return { resourceType: creating, context: {}, capability: 'create' };
  // Relationship overviews and graphs keep their own read boundary; their controls use section capabilities.
  if (businessTermCreateGlossaryId.value > 0) {
    return {
      resourceType: 'business_term',
      context: { glossaryId: businessTermCreateGlossaryId.value },
      capability: 'create',
    };
  }
  const editing = (
    [
      ['data_product', dataProductEditId.value],
      ['use_case', useCaseEditId.value],
      ['glossary', glossaryEditId.value],
      ['business_term', businessTermEditId.value],
    ] as const
  ).find(([, identity]) => identity > 0);
  if (editing)
    return { resourceType: editing[0], context: { resourceId: editing[1] }, capability: 'edit' };

  return null;
});
const routeCapabilityState = ref<'idle' | 'loading' | 'allowed' | 'denied' | 'not-found' | 'error'>(
  'idle',
);
const routeCapabilityRefreshing = ref(false);
const routeNotice = ref('');
let verifiedRouteCapabilityIdentity: string | null = null;
const routeCapabilityLoadingVisible = ref(false);
watch(
  routeCapabilityState,
  (state, _, onCleanup) => {
    // Fast authorization checks keep navigation calm; slow checks still gate protected content.
    routeCapabilityLoadingVisible.value = false;
    if (state !== 'loading') return;
    const timer = setTimeout(() => {
      routeCapabilityLoadingVisible.value = routeCapabilityState.value === 'loading';
    }, 200);
    onCleanup(() => clearTimeout(timer));
  },
  { immediate: true },
);
let routeCapabilityRequest = 0;
const dataProductCreate = computed(() => view.value === 'products/create');
const dataProductReviewId = computed(() =>
  Number(/^products\/(\d+)\/review$/.exec(view.value)?.[1] ?? 0),
);
const dataProductDetailId = computed(() => Number(/^products\/(\d+)$/.exec(view.value)?.[1] ?? 0));
const dataProductEditId = computed(() =>
  Number(/^products\/(\d+)\/edit$/.exec(view.value)?.[1] ?? 0),
);
const customLineageAssetId = computed(() =>
  Number(/^assets\/(\d+)\/lineage\/create$/.exec(view.value)?.[1] ?? 0),
);
const dataAssetDetailId = computed(() => Number(/^assets\/(\d+)$/.exec(view.value)?.[1] ?? 0));
const dataAssetEditId = computed(() => Number(/^assets\/(\d+)\/edit$/.exec(view.value)?.[1] ?? 0));
const accessRequestReviewId = computed(() =>
  Number(/^access-requests\/(\d+)$/.exec(view.value)?.[1] ?? 0),
);
const dataUseContractDetailId = computed(() =>
  Number(/^data-use-contracts\/(\d+)$/.exec(view.value)?.[1] ?? 0),
);
const useCaseDetailId = computed(() => Number(/^use-cases\/(\d+)$/.exec(view.value)?.[1] ?? 0));
const useCaseCreate = computed(() => view.value === 'use-cases/create');
const useCaseEditId = computed(() => Number(/^use-cases\/(\d+)\/edit$/.exec(view.value)?.[1] ?? 0));
watch(
  [view, retryVersion],
  (_, __, onCleanup) => {
    // Only a completed primary 404 replaces a detail page; route changes retire in-flight observations.
    missingEntity.value = false;
    onCleanup(
      onResourceNotFound(routeDetailEndpoints(view.value), () => {
        missingEntity.value = true;
      }),
    );
  },
  { immediate: true, flush: 'sync' },
);
watch(
  [routeCapabilityTarget, retryVersion],
  async ([target]) => {
    const requestId = ++routeCapabilityRequest;
    if (!target) {
      routeCapabilityState.value = 'idle';
      routeCapabilityRefreshing.value = false;
      verifiedRouteCapabilityIdentity = null;
      return;
    }
    // Preserve the mounted draft when the same account revalidates an already allowed scope.
    const identity = JSON.stringify([
      props.user?.id,
      props.user?.role,
      props.user?.roles_and_responsibilities ?? [],
      target,
    ]);
    routeCapabilityRefreshing.value =
      routeCapabilityState.value === 'allowed' && verifiedRouteCapabilityIdentity === identity;
    if (!routeCapabilityRefreshing.value) routeCapabilityState.value = 'loading';
    try {
      const capabilities = await getEffectiveCapabilities(target.resourceType, target.context);
      if (requestId !== routeCapabilityRequest) return;
      let allowed =
        capabilities[target.capability] === true ||
        (target.resourceType === 'source_system' &&
          target.capability === 'scan' &&
          !['history', 'relationships'].includes(sourceDetailTab.value) &&
          capabilities.access_filter_groups === true) ||
        (target.resourceType === 'data_asset' && capabilities.manage_logical_mappings === true);
      // A contribution restriction keeps an already verified draft mounted; its editor blocks submission.
      allowed ||= routeCapabilityRefreshing.value && !!capabilities.contribution_restriction?.group;
      routeNotice.value =
        capabilities.contribution_restriction?.message ||
        (target.resourceType === 'source_system'
          ? 'You do not have permission to access this Source Systems page.'
          : 'No eligible contribution destination. Review domain settings and permissions.');
      routeCapabilityState.value = allowed ? 'allowed' : 'denied';
      verifiedRouteCapabilityIdentity = allowed ? identity : null;
    } catch (caught) {
      if (requestId === routeCapabilityRequest) {
        if (
          caught instanceof ApiError &&
          caught.status === 404 &&
          (target.context.resourceId || target.context.glossaryId)
        ) {
          routeCapabilityState.value = 'not-found';
        } else if (caught instanceof ApiError && caught.status === 403) {
          routeCapabilityState.value = 'denied';
          routeNotice.value = 'You do not have permission to access this page.';
        } else {
          routeCapabilityState.value = 'error';
        }
        verifiedRouteCapabilityIdentity = null;
      }
    } finally {
      // Fresh denial/error responses still remove protected content; stale checks cannot clear newer work.
      if (requestId === routeCapabilityRequest) routeCapabilityRefreshing.value = false;
    }
  },
  { immediate: true },
);
const userDetailMatch = computed(() =>
  /^users\/(\d+)(?:\/(data-products|use-cases|data-assets|glossaries|business-terms|source-systems|data-issues))?$/.exec(
    view.value,
  ),
);
const userDetailId = computed(() => Number(userDetailMatch.value?.[1] ?? 0));
const userDetailCollection = computed(() => {
  const collection = userDetailMatch.value?.[2];
  return (
    [
      'data-products',
      'use-cases',
      'data-assets',
      'glossaries',
      'business-terms',
      'source-systems',
    ] as const
  ).find((candidate) => candidate === collection);
});
const mobileMenuOpen = ref(false);
const mainContent = ref<HTMLElement | null>(null);
usePageIdentity(mainContent);
watch(
  view,
  () => {
    // Release the outgoing page's focused control before rendering a new destination.
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
  },
  { flush: 'sync' },
);
const profileMenu = ref<HTMLDetailsElement | null>(null);
const passwordPopover = ref<InstanceType<typeof PasswordChangePopover> | null>(null);
const passwordPopoverMounted = ref(false);
const pendingPasswordAnchor = ref<HTMLElement | null>(null);
const passwordAnchorName = `--account-password-${useId()}`;
const localPasswordEnabled = ref(false);
watch(
  () => props.user?.id,
  async (identity, _previous, cleanup) => {
    // Unknown methods and SSO-only deployments never advertise local password changes.
    let active = true;
    cleanup(() => {
      active = false;
    });
    localPasswordEnabled.value = false;
    passwordPopoverMounted.value = false;
    pendingPasswordAnchor.value = null;
    if (!identity) return;
    try {
      const providers = await getAuthProviders();
      if (active) localPasswordEnabled.value = providers.local === true;
    } catch {
      if (active) localPasswordEnabled.value = false;
    }
  },
  { immediate: true },
);
// Wait for the lazy form before opening it against the persistent account trigger.
watch([passwordPopover, pendingPasswordAnchor], ([popover, anchor]) => {
  if (!popover || !anchor) return;
  pendingPasswordAnchor.value = null;
  void popover.open(anchor);
});
// Navigation and settings discard a pending open or a credential draft.
watch([view, settingsOpen], () => {
  pendingPasswordAnchor.value = null;
  passwordPopover.value?.close();
});
function openPasswordChange() {
  // The account dropdown gives way to a dedicated form anchored to its persistent summary.
  const summary = profileMenu.value?.querySelector('summary');
  if (!summary || !localPasswordEnabled.value) return;
  if (profileMenu.value) profileMenu.value.open = false;
  pendingPasswordAnchor.value = summary;
  passwordPopoverMounted.value = true;
}
const moreMenu = ref<HTMLElement | null>(null);
const moreMenuOpen = ref(false);
const moreTrigger = ref<HTMLButtonElement | null>(null);
const navigationContainer = ref<HTMLElement | null>(null);
const navigationMeasurements = ref<HTMLElement | null>(null);
const myTaskCount = ref<number | null>(null);
const myTaskCountError = ref(false);
const myTaskCountLoading = ref(false);
let myTaskCountRequest = 0;
async function loadMyTaskCount() {
  const request = ++myTaskCountRequest;
  myTaskCount.value = null;
  myTaskCountError.value = false;
  myTaskCountLoading.value = true;
  if (!props.user) return;
  try {
    const count = await getMyTaskCount();
    if (request === myTaskCountRequest) myTaskCount.value = count;
  } catch {
    if (request === myTaskCountRequest) myTaskCountError.value = true;
  } finally {
    if (request === myTaskCountRequest) myTaskCountLoading.value = false;
  }
}
watch(
  [() => props.user?.id, () => props.user?.role],
  () => {
    // Load as soon as the person is known so the badge is visible without opening the menu.
    myTaskCountRequest++;
    myTaskCount.value = null;
    myTaskCountError.value = false;
    myTaskCountLoading.value = false;
    if (props.user) void loadMyTaskCount();
  },
  { immediate: true },
);
function updateMyTaskCount(count: number | null) {
  myTaskCountRequest++;
  myTaskCount.value = count;
  myTaskCountError.value = count === null;
  myTaskCountLoading.value = false;
}
function handleProfileToggle() {
  if (!profileMenu.value?.open) return;
  moreMenuOpen.value = false;
  if (myTaskCount.value === null && !myTaskCountLoading.value) void loadMyTaskCount();
}
// Source management is available to owners without exposing unrelated administrator pages.
const canManageSourceSystems = ref(props.user?.role === 'admin');
let sourceAccessRequest = 0;
watch(
  [() => props.user?.id, () => props.user?.role],
  async () => {
    const request = ++sourceAccessRequest;
    canManageSourceSystems.value = props.user?.role === 'admin';
    if (!props.user || props.user?.role === 'admin') return;
    try {
      const access = await getEffectiveCapabilities('source_system');
      if (request === sourceAccessRequest)
        canManageSourceSystems.value =
          access.create === true || access.scan === true || access.access_filter_groups === true;
    } catch {
      if (request === sourceAccessRequest) canManageSourceSystems.value = false;
    }
  },
  { immediate: true },
);
const preferencesDialog = ref<InstanceType<typeof StartPagePreferences> | null>(null);
const helpDialog = ref<HTMLDialogElement | null>(null);

const assetEditHasUnsavedChanges = ref(false);

const assetEditToast = ref('');
let assetEditToastTimer: ReturnType<typeof setTimeout> | undefined;
const { appearance, setAppearance } = useTheme();
const appearanceOptions: { value: ThemePreference; label: string }[] = [
  { value: 'system', label: 'System' },
  { value: 'light', label: 'Light' },
  { value: 'dark', label: 'Dark' },
];
const activeNavigation = computed(() =>
  primaryNavigationRoute(`${view.value}?${routeQuery.value}`),
);
const experienceAvailable = computed(() =>
  experienceRouteEnabled(`${view.value}?${routeQuery.value}`),
);
const navigationGroups = computed(() => [
  {
    label: 'Marketplace',
    items: navigation.filter((item) => experienceRouteEnabled(item.route ?? '')),
  },
  ...moreGroups.map((group) => ({
    ...group,
    items: group.items.filter(
      (item) =>
        experienceRouteEnabled(item.route ?? '') &&
        (item.section !== 'data-issues' || Boolean(props.user && !props.user.is_disabled)),
    ),
  })),
  ...(canReadMaturity(props.user)
    ? [
        {
          label: 'Administration',
          items: [
            {
              section: 'data-management-maturity',
              route: 'data-management-maturity',
              label: 'Data management maturity',
              description: 'Live completeness and governance indicators',
              entityType: 'data_management_maturity',
            } satisfies NavigationItem,
          ],
        },
      ]
    : []),
]);
const navigationItems = computed(() => navigationGroups.value.flatMap((group) => group.items));
// Some catalogue destinations belong under More even when the viewport can fit additional links.
const navigationCandidates = computed(() =>
  navigationItems.value.filter((item) => !item.dropdownOnly),
);
const {
  visibleCount,
  ready: navigationReady,
  hasMeasured,
  measuredWidth,
} = useNavigationOverflow(
  navigationContainer,
  navigationMeasurements,
  () => [navigationItems.value, activeNavigation.value, mobileMenuOpen.value],
  () => navigationItems.value.some((item) => item.dropdownOnly),
);
const visibleItems = computed(() => navigationCandidates.value.slice(0, visibleCount.value));
const overflowItems = computed(() => {
  const visible = new Set(visibleItems.value.map((item) => item.section));
  return navigationItems.value.filter((item) => !visible.has(item.section));
});
const visibleMoreGroups = computed(() => {
  const overflow = new Set(overflowItems.value.map((item) => item.section));
  return navigationGroups.value
    .map((group) => ({
      ...group,
      items: group.items.filter((item) => overflow.has(item.section)),
    }))
    .filter((group) => group.items.length);
});
const moreActive = computed(
  () =>
    activeNavigation.value === 'sections' ||
    overflowItems.value.some((item) => item.section === activeNavigation.value),
);
watch(overflowItems, (items) => {
  if (!items.length) moreMenuOpen.value = false;
});
function dismissMore(event: MouseEvent) {
  // Ordinary outside clicks dismiss the navigation without taking focus away from the chosen control.
  if (moreMenu.value && !moreMenu.value.contains(event.target as Node)) moreMenuOpen.value = false;
}
function setMoreOpen(open: boolean) {
  // The account panel and catalogue disclosure must never compete for the same header space.
  moreMenuOpen.value = open;
  if (open && profileMenu.value) profileMenu.value.open = false;
}
function closeMore() {
  // Escape returns focus to the disclosure without changing the currently active route.
  moreMenuOpen.value = false;
  moreTrigger.value?.focus();
}
function dismissNavigationWithEscape(event: KeyboardEvent) {
  // Tab may leave the disclosure; Escape still returns to the control that opened it.
  if (event.key !== 'Escape') return;
  if (document.querySelector('dialog[open]')) return;
  if (profileMenu.value?.open) {
    event.preventDefault();
    profileMenu.value.open = false;
    profileMenu.value.querySelector('summary')?.focus();
    return;
  }
  if (moreMenuOpen.value) {
    event.preventDefault();
    closeMore();
  } else if (mobileMenuOpen.value) {
    mobileMenuOpen.value = false;
    document.querySelector<HTMLButtonElement>('.mobile-toggle')?.focus();
  }
}
async function openMoreAndFocusFirst() {
  // Arrow Down is a convenient entry shortcut; Tab continues to use ordinary link order.
  setMoreOpen(true);
  await nextTick();
  moreMenu.value?.querySelector<HTMLElement>('.more-panel a')?.focus();
}

function navigate(route: string) {
  // Every dispatched transition uses the same draft decision as dialog dismissal.
  void requestUnsavedAction(() => navigateConfirmed(route));
}
function returnTo(route: string) {
  // Going back to a list after editing, or between tabs of the same page, resumes its last search
  // and filters. Ordinary navigation opens destinations fresh, so an old search never hides results.
  navigate(viewReturnRoute(route));
}
function navigateConfirmed(route: string) {
  if (!props.user && protectedRoute(route)) {
    requestSignIn(route);
    return;
  }
  performNavigation(route);
}
let currentHistoryPosition = Number(window.history.state?.marketplacePosition ?? 0);
window.history.replaceState(
  { ...window.history.state, marketplacePosition: currentHistoryPosition },
  '',
  window.location.href,
);
function performNavigation(route: string) {
  const fromMobileNavigation = mobileMenuOpen.value;
  // Tag adjacent entries so cancelling Back or Forward restores the original entry without pushing duplicates.
  window.history.replaceState(
    { ...window.history.state, marketplacePosition: currentHistoryPosition },
    '',
    window.location.href,
  );
  currentHistoryPosition++;
  assetEditHasUnsavedChanges.value = false;
  routeQuery.value = route.split('?')[1] ?? '';
  view.value = canonicalRoute(routePath(route));
  if (view.value === 'products') productNavigationVersion.value++;
  mobileMenuOpen.value = false;
  moreMenuOpen.value = false;
  if (profileMenu.value) profileMenu.value.open = false;
  window.history.pushState(
    {
      cdeOrigin: /^critical-data-elements\/\d+$/.test(route),
      marketplacePosition: currentHistoryPosition,
    },
    '',
    `#${route}`,
  );
  // Expanded mobile navigation can scroll the document; open its destination at the page heading.
  if (fromMobileNavigation) window.scrollTo({ top: 0 });
}
let restoringHistory = false;
function restoreRoute(event?: Event) {
  const nextRoute = locationRoute();
  const currentRoute = `${view.value}${routeQuery.value ? `?${routeQuery.value}` : ''}`;
  if (restoringHistory && nextRoute === currentRoute) {
    restoringHistory = false;
    return;
  }
  if (nextRoute === currentRoute || unsavedDecision.value) return;
  const recordedPosition = window.history.state?.marketplacePosition;
  const targetPosition = Number(
    recordedPosition ?? currentHistoryPosition + (event?.type === 'popstate' ? -1 : 1),
  );
  const previousPosition = currentHistoryPosition;
  void requestUnsavedAction(() => {
    const route = locationRoute();
    routeQuery.value = route.split('?')[1] ?? '';
    view.value = canonicalRoute(routePath(route));
    if (view.value === 'products') productNavigationVersion.value++;
    currentHistoryPosition = targetPosition;
    window.history.replaceState(
      { ...window.history.state, marketplacePosition: targetPosition },
      '',
      window.location.href,
    );
    mobileMenuOpen.value = false;
    moreMenuOpen.value = false;
    if (profileMenu.value) profileMenu.value.open = false;
  }).then((accepted) => {
    if (!accepted && window.location.hash !== `#${currentRoute}`) {
      // Native hash entries have no shell position; replacing their URL preserves the draft without guessing history direction.
      if (recordedPosition === undefined || recordedPosition === null) {
        window.history.replaceState(
          { ...window.history.state, marketplacePosition: previousPosition },
          '',
          `#${currentRoute}`,
        );
        return;
      }
      restoringHistory = true;
      window.history.go(previousPosition - targetPosition);
    }
  });
}
function guardLinkNavigation(event: MouseEvent) {
  // Native hash anchors need the same protection as emitted navigation, including breadcrumb links.
  if (
    !hasUnsavedChanges.value ||
    event.button !== 0 ||
    event.metaKey ||
    event.ctrlKey ||
    event.shiftKey ||
    event.altKey
  )
    return;
  const anchor = (event.target as Element)?.closest('a[href^="#"]');
  // Opening reference details in another tab leaves the current draft in place.
  if (anchor?.getAttribute('target') === '_blank') return;
  const destination = anchor?.getAttribute('href');
  if (!destination || destination === window.location.hash) return;
  event.preventDefault();
  event.stopPropagation();
  navigate(destination.slice(1));
}
// Preserve the existing Asset editor's semantic dirty calculation under the shared confirmation.
const assetDraftGuard = useUnsavedChanges(() => assetEditHasUnsavedChanges.value);
watch(
  assetEditHasUnsavedChanges,
  (dirty) => {
    // This guard outlives individual Asset editors; reset its baseline when an edit session finishes.
    if (!dirty) assetDraftGuard.markSaved();
  },
  { flush: 'sync' },
);
function finishAssetEdit(assetId: number) {
  assetEditHasUnsavedChanges.value = false;
  assetEditToast.value = 'Data asset changes saved.';
  if (assetEditToastTimer) clearTimeout(assetEditToastTimer);
  assetEditToastTimer = setTimeout(() => {
    assetEditToast.value = '';
    assetEditToastTimer = undefined;
  }, 5000);
  navigate(`assets/${assetId}`);
}
function openNavbarUtility() {
  // Signed-in users can set a personal start page; visitors can still browse support.
  if (props.user) preferencesDialog.value?.open();
  else showHelp();
}
function showHelp() {
  helpDialog.value?.showModal();
}
function reloadApplication() {
  window.location.reload();
}
function skipToContent() {
  // Bypass navigation controls without changing the current page or its URL state.
  mainContent.value?.focus();
}
onMounted(() => {
  document.addEventListener('pointerdown', dismissMore);
  document.addEventListener('keydown', dismissNavigationWithEscape);
  const currentRoute = window.location.hash.slice(1);
  const normalizedRoute = `${view.value}${routeQuery.value ? `?${routeQuery.value}` : ''}`;
  if (currentRoute && currentRoute !== normalizedRoute) {
    window.history.replaceState(null, '', `#${normalizedRoute}`);
  }
  window.addEventListener('popstate', restoreRoute);
  window.addEventListener('hashchange', restoreRoute);
});
onUnmounted(() => {
  document.removeEventListener('pointerdown', dismissMore);
  document.removeEventListener('keydown', dismissNavigationWithEscape);
  window.removeEventListener('popstate', restoreRoute);
  window.removeEventListener('hashchange', restoreRoute);
  if (assetEditToastTimer) clearTimeout(assetEditToastTimer);
});
</script>

<template>
  <div
    class="marketplace-app app-shell"
    :class="{ 'marketplace-app--workspace': view !== 'discover' }"
    @click.capture="guardLinkNavigation"
  >
    <ServerSettingsDialog
      v-if="settingsOpen && user?.role === 'admin'"
      @close="settingsOpen = false"
    />

    <a class="skip-link" href="#main-content" @click.prevent="skipToContent">Skip to content</a>
    <header class="global-header">
      <div class="header-inner app-container">
        <a
          class="brand"
          href="#discover"
          :aria-label="`${branding.logo_alt} — ${branding.application_name} home`"
          @click.prevent="navigate('discover')"
        >
          <img
            class="marketplace-logo"
            :src="assetUrl(branding.logo, 'logo')"
            :alt="branding.logo_alt"
            @error="($event.target as HTMLImageElement).src = fallbackLogo"
          />
          <span class="brand-copy"
            ><span class="brand-title">{{ branding.application_name }}</span
            ><small>{{ branding.organization_name }}</small></span
          >
        </a>
        <button
          class="icon-button mobile-toggle"
          type="button"
          aria-label="Toggle navigation"
          aria-controls="primary-navigation"
          :aria-expanded="mobileMenuOpen"
          @click="mobileMenuOpen = !mobileMenuOpen"
        >
          <MarketplaceIcon name="menu" />
        </button>
        <nav
          ref="navigationContainer"
          id="primary-navigation"
          class="primary-navigation"
          :class="{ 'is-open': mobileMenuOpen, 'is-measuring': !hasMeasured && !navigationReady }"
          :data-navbar-ready="navigationReady"
          :data-navbar-width="measuredWidth"
          data-navbar-visible
          aria-label="Primary navigation"
        >
          <a
            v-for="item in visibleItems"
            :key="item.route"
            class="navigation-link"
            :href="`#${item.route}`"
            :data-nav-id="item.section"
            :aria-current="activeNavigation === item.route ? 'page' : undefined"
            @click.prevent="item.route && navigate(item.route)"
            >{{ item.label }}</a
          >
          <div
            v-if="overflowItems.length"
            ref="moreMenu"
            class="more-navigation"
            @keydown.esc.prevent.stop="closeMore"
          >
            <button
              ref="moreTrigger"
              type="button"
              class="more-trigger"
              :class="{ 'is-active': moreActive }"
              :aria-expanded="moreMenuOpen"
              aria-controls="marketplace-more-panel"
              @click="setMoreOpen(!moreMenuOpen)"
              @keydown.down.prevent="openMoreAndFocusFirst"
            >
              More<MarketplaceIcon name="chevron" class="icon-small" />
            </button>
            <div
              v-show="moreMenuOpen"
              id="marketplace-more-panel"
              class="more-panel"
              data-navbar-overflow
            >
              <p class="more-panel__eyebrow">Explore Marketplace</p>
              <section
                v-for="group in visibleMoreGroups"
                :key="group.label"
                :aria-label="group.label"
              >
                <h2>{{ group.label }}</h2>
                <a
                  v-for="item in group.items"
                  :key="item.section"
                  :data-nav-id="item.section"
                  :href="item.route ? `#${item.route}` : undefined"
                  :aria-current="activeNavigation === item.section ? 'page' : undefined"
                  :data-issue-nav="item.section === 'data-issues' ? '' : undefined"
                  @click.prevent="item.route && navigate(item.route)"
                >
                  <span
                    class="more-panel__icon"
                    :style="
                      item.entityType
                        ? { backgroundColor: entityVisualTokens(item.entityType).background }
                        : undefined
                    "
                  >
                    <EntityIcon
                      v-if="item.entityType"
                      :entity-type="item.entityType"
                      size="lg" /><MarketplaceIcon v-else-if="item.icon" :name="item.icon"
                  /></span>
                  <span
                    ><strong>{{ item.label }}</strong
                    ><small>{{
                      item.route === 'discover' ? branding.headline : item.description
                    }}</small></span
                  >
                </a>
              </section>
              <div class="more-panel__footer">
                <a class="more-panel__all" href="#sections" @click.prevent="navigate('sections')"
                  >View all sections<MarketplaceIcon name="arrow"
                /></a>
              </div>
            </div>
          </div>
          <div class="navigation-measure-clip" aria-hidden="true" inert>
            <div ref="navigationMeasurements" class="navigation-measure">
              <span
                v-for="item in navigationCandidates"
                :key="item.section"
                class="navigation-link"
                data-measure-item
                :aria-current="activeNavigation === item.section ? 'page' : undefined"
                >{{ item.label }}</span
              >
              <span class="navigation-link" data-measure-more
                >More<MarketplaceIcon name="chevron" class="icon-small"
              /></span>
            </div>
          </div>
          <div class="mobile-navigation-tools">
            <a href="#search" @click.prevent="navigate('search')">Search Marketplace</a
            ><button type="button" @click="openNavbarUtility">
              {{ user ? 'User preferences' : 'Help' }}
            </button>
          </div>
        </nav>
        <nav class="personal-navigation" aria-label="Personal navigation">
          <!-- Group personal tools closely while retaining space around the task links. -->
          <div class="header-utilities">
            <a
              class="icon-button"
              href="#search"
              aria-label="Search Marketplace"
              title="Search Marketplace"
              @click.prevent="navigate('search')"
              ><MarketplaceIcon name="search"
            /></a>
            <a
              v-if="user && agentAvailable"
              class="icon-button agent-launcher"
              aria-label="Ask the Agent"
              title="Ask the Agent"
              href="#ask-the-agent"
              :aria-current="view === 'ask-the-agent' ? 'page' : undefined"
              @click.prevent="navigate('ask-the-agent')"
              ><Sparkles class="icon" aria-hidden="true"
            /></a>
            <DataProductReviewProgress v-if="user && trackedReview" />
            <button
              class="icon-button"
              type="button"
              :aria-label="user ? 'User preferences' : 'Help'"
              :title="user ? 'User preferences' : 'Help'"
              aria-haspopup="dialog"
              @click="openNavbarUtility"
            >
              <MarketplaceIcon name="help" />
            </button>
            <span class="header-utility-separator" aria-hidden="true" />
            <details
              v-if="user"
              ref="profileMenu"
              class="profile-menu"
              @toggle="handleProfileToggle"
            >
              <summary
                :aria-label="`${user.username}'s profile`"
                :style="{ 'anchor-name': passwordAnchorName }"
              >
                <span class="avatar">{{ user.username.slice(0, 2).toUpperCase() }}</span
                ><span
                  v-if="myTaskCount !== null && myTaskCount > 0"
                  class="profile-task-count profile-task-count--header"
                  aria-hidden="true"
                  >{{ myTaskCount }}</span
                ><span
                  v-else-if="myTaskCountError"
                  class="profile-task-count profile-task-count--header profile-task-count--error"
                  aria-hidden="true"
                  title="Task count couldn't be loaded"
                  >!</span
                ><MarketplaceIcon name="chevron" class="icon-small" />
              </summary>
              <div class="profile-panel">
                <strong>{{ user.username }}</strong>
                <button
                  v-if="localPasswordEnabled"
                  class="profile-password-action"
                  type="button"
                  aria-haspopup="dialog"
                  @click="openPasswordChange"
                >
                  <MarketplaceIcon name="lock" />Change password
                </button>
                <AppSelect
                  id="appearance"
                  label="Appearance"
                  :model-value="appearance"
                  :options="appearanceOptions"
                  @update:model-value="setAppearance"
                />
                <a
                  v-if="experienceRouteEnabled('requests')"
                  href="#requests"
                  @click.prevent="navigate('requests')"
                  >My requests</a
                >
                <a
                  href="#my-tasks"
                  class="profile-task-link"
                  :aria-label="
                    myTaskCount !== null
                      ? `My tasks, ${myTaskCount} outstanding ${
                          myTaskCount === 1 ? 'action' : 'actions'
                        }`
                      : myTaskCountError
                        ? 'My tasks, count unavailable'
                        : undefined
                  "
                  @click.prevent="navigate('my-tasks')"
                  ><span>My tasks</span
                  ><span
                    v-if="myTaskCount !== null && myTaskCount > 0"
                    class="profile-task-count"
                    aria-hidden="true"
                    >{{ myTaskCount }}</span
                  ><span
                    v-else-if="myTaskCountError"
                    class="profile-task-count profile-task-count--error"
                    aria-hidden="true"
                    >!</span
                  ></a
                >
                <a
                  v-if="experienceRouteEnabled('my-issues')"
                  href="#my-issues"
                  @click.prevent="navigate('my-issues')"
                  >My issues</a
                >
                <a
                  v-if="experienceRouteEnabled('products?mine=true')"
                  href="#products?mine=true"
                  @click.prevent="navigate('products?mine=true')"
                  ><EntityIcon entity-type="data_product" size="sm" />My data products</a
                >
                <a v-if="user?.role === 'admin'" href="#users" @click.prevent="navigate('users')"
                  ><EntityIcon entity-type="user" size="sm" />Manage users</a
                >
                <a
                  v-if="user?.role === 'admin'"
                  href="#admin/domains"
                  @click.prevent="navigate('admin/domains')"
                  ><EntityIcon entity-type="data_domain" size="sm" />Manage domains</a
                >
                <a
                  v-if="user?.role === 'admin'"
                  href="#admin/application-domains"
                  @click.prevent="navigate('admin/application-domains')"
                  ><EntityIcon entity-type="application_domain" size="sm" />Manage application
                  domains</a
                >
                <a
                  v-if="experienceRouteEnabled('data-use-contracts')"
                  href="#data-use-contracts"
                  @click.prevent="navigate('data-use-contracts')"
                  ><EntityIcon entity-type="data_use_contract" size="sm" />Data Use Contracts</a
                >
                <a
                  v-if="canManageSourceSystems"
                  href="#admin/technical-metadata/source-systems"
                  @click.prevent="navigate('admin/technical-metadata/source-systems')"
                  ><Database class="icon icon-small" aria-hidden="true" />{{
                    user?.role === 'admin' ? 'Metadata Configuration' : 'Manage source systems'
                  }}</a
                >
                <a v-if="user?.role === 'admin'" href="#settings" @click.prevent="openSettings"
                  ><Settings class="icon icon-small" aria-hidden="true" />Settings</a
                >
                <!-- Keep failed logout attempts visible beside the action needed to retry. -->
                <p v-if="logoutError" id="logout-error" class="logout-error" role="alert">
                  {{ logoutError }}
                </p>
                <button
                  class="logout"
                  type="button"
                  :disabled="loggingOut"
                  :aria-describedby="logoutError ? 'logout-error' : undefined"
                  @click="requestUnsavedAction(() => emit('logout'))"
                >
                  {{ loggingOut ? 'Logging out…' : logoutError ? 'Retry logout' : 'Log out' }}
                </button>
              </div>
            </details>
            <PasswordChangePopover
              v-if="user && passwordPopoverMounted"
              :key="user.id"
              ref="passwordPopover"
              :user="user"
              :anchor-name="passwordAnchorName"
              @updated="emit('updated', $event)"
            />
            <button
              v-if="!user"
              class="account-entry"
              type="button"
              :aria-label="registrationEnabled ? 'Sign in / Register' : 'Sign in'"
              @click="$emit('signin')"
            >
              <MarketplaceIcon name="users" aria-hidden="true" />
              <span>{{ registrationEnabled ? 'Sign in / Register' : 'Sign in' }}</span>
            </button>
          </div>
        </nav>
      </div>
    </header>
    <main
      id="main-content"
      ref="mainContent"
      class="marketplace-content app-main marketplace-page"
      :class="`marketplace-page--${pageLayout.container}`"
      :data-layout-family="pageLayout.family"
      :aria-busy="
        routeCapabilityState === 'loading' || routeCapabilityRefreshing ? 'true' : undefined
      "
      tabindex="-1"
    >
      <MarketplaceNotFound v-if="!experienceAvailable" @catalogue="navigate('discover')" />
      <AuthenticationRequiredPage
        v-else-if="!user && protectedRoute(view)"
        :registration-enabled="registrationEnabled"
        @signin="emit('signin')"
        @register="emit('register')"
      />
      <MarketplaceNotFound
        v-else-if="missingEntity || routeCapabilityState === 'not-found'"
        retryable
        show-support
        @catalogue="navigate('products')"
        @retry="retryVersion++"
        @support="showHelp"
      />
      <section
        v-else-if="routeCapabilityState === 'loading'"
        class="route-capability-loading"
        aria-busy="true"
      >
        <RouteLoadingState
          v-if="routeCapabilityLoadingVisible"
          :failed="false"
          @reload="reloadApplication"
        />
      </section>
      <section
        v-else-if="routeCapabilityState === 'denied'"
        class="app-container"
        aria-labelledby="route-permission-title"
      >
        <h1 id="route-permission-title">Access denied</h1>
        <p role="alert">{{ routeNotice }}</p>
      </section>
      <section
        v-else-if="routeCapabilityState === 'error'"
        class="app-container"
        aria-labelledby="route-permission-error-title"
      >
        <h1 id="route-permission-error-title">Access could not be verified</h1>
        <p role="alert">Please return to the catalogue and try again.</p>
      </section>
      <SectionDirectory
        v-else-if="view === 'sections'"
        :user="user"
        :public-mode="publicMode"
        :agent-available="agentAvailable"
        :can-manage-source-systems="canManageSourceSystems"
        @navigate="navigate"
        @settings="openSettings"
      />
      <section
        v-else-if="view === 'data-management-maturity' && !canReadMaturity(user)"
        class="app-container"
        aria-labelledby="maturity-permission-title"
      >
        <h1 id="maturity-permission-title">Access denied</h1>
        <p role="alert">You do not have permission to view Data Management Maturity.</p>
      </section>
      <DataManagementMaturityPage
        v-else-if="view === 'data-management-maturity' && canReadMaturity(user)"
        :key="user?.id ?? 'anonymous'"
        :route-query="routeQuery"
        :public-mode="props.publicMode"
        :current-user-id="user!.id"
        @navigate="navigate"
      />
      <DataAssetsOverview :key="`${view}?${routeQuery}`" v-else-if="view === 'assets'" />
      <LogicalModelsPage
        :key="`${view}?${routeQuery}`"
        v-else-if="view === 'logical-data-models' || view === 'logical-data-models/import/dbml'"
        :importing="view.endsWith('/dbml')"
      />
      <BusinessRulesPage
        v-else-if="/^business-rules(?:\/(?:create|\d+(?:\/edit)?))?$/.test(view)"
        :key="`${view}?${routeQuery}`"
        :route="view"
        :query="routeQuery"
      />
      <LogicalDataModelPage
        v-else-if="logicalModelId !== undefined"
        :key="`${view}?${routeQuery}`"
        :model-id="logicalModelId"
        :route="view"
        :view="view.split('/')[2] as LogicalModelView"
      />
      <DataIssuesOverview
        v-else-if="user && view === 'data-issues'"
        :current-user="user"
        :route-query="routeQuery"
        @navigate="navigate"
      />
      <DataIssuesOverview
        v-else-if="user && view === 'my-issues'"
        :key="`my-issues:${user.id}`"
        :current-user="user"
        reported-only
        @navigate="navigate"
      />
      <DataIssueDetail
        v-else-if="user && dataIssueDetailId > 0"
        :issue-id="dataIssueDetailId"
        @navigate="navigate"
      />
      <DeveloperPortal
        v-else-if="view === 'developer-portal'"
        :route-query="routeQuery"
        @navigate="navigate"
      />
      <DataQualityOverview
        :key="`${view}?${routeQuery}`"
        v-else-if="/^data-quality(\/checks|\/datasets)?$/.test(view)"
      />
      <MyTasksPage
        v-else-if="user && view === 'my-tasks'"
        :key="`${user?.id}:${user?.role}`"
        :current-user="user"
        :route-query="routeQuery"
        @navigate="navigate"
        @count-change="updateMyTaskCount"
      />
      <AccessRequestReviewPage
        v-else-if="user && accessRequestReviewId > 0"
        :key="accessRequestReviewId"
        :review-id="accessRequestReviewId"
      />
      <RequestDataUseContractPage
        v-else-if="user && view === 'data-use-contracts/request'"
        :current-user="user"
        :route-query="routeQuery"
        @navigate="navigate"
      />
      <DataUseContractsOverview
        v-else-if="
          user && ['data-use-contracts', 'admin/data-use-contracts', 'requests'].includes(view)
        "
        :mode="
          view === 'requests'
            ? 'my-requests'
            : view === 'admin/data-use-contracts'
              ? 'admin'
              : 'catalog'
        "
        :current-user="user"
        :route-query="routeQuery"
        @navigate="navigate"
      />
      <DataUseContractDetailPage
        v-else-if="user && dataUseContractDetailId > 0"
        :contract-id="dataUseContractDetailId"
        :current-user="user"
        :route-query="routeQuery"
        @navigate="navigate"
      />
      <UserDetailsPage
        v-else-if="userDetailId > 0"
        :user-id="userDetailId"
        :current-user-is-admin="user?.role === 'admin'"
        :collection="userDetailCollection"
        :current-user="user ?? undefined"
        :data-issues="view.endsWith('/data-issues')"
        :route-query="routeQuery"
        @navigate="navigate"
      />
      <DataAssetEditPage
        v-else-if="user && dataAssetEditId > 0"
        :asset-id="dataAssetEditId"
        :current-user="user"
        @dirty-change="assetEditHasUnsavedChanges = $event"
        @saved="finishAssetEdit"
        @cancel="navigate(`assets/${dataAssetEditId}`)"
      />
      <CustomLineagePage
        v-else-if="customLineageAssetId > 0"
        :asset-id="customLineageAssetId"
        @done="navigate(`assets/${customLineageAssetId}?tab=lineage&created=1`)"
        @cancel="navigate(`assets/${customLineageAssetId}?tab=lineage`)"
      />
      <DataAssetDetailPage
        v-else-if="dataAssetDetailId > 0"
        :asset-id="dataAssetDetailId"
        :current-user="user ?? undefined"
        :current-user-is-admin="user?.role === 'admin'"
        :route-query="routeQuery"
        :lineage-created="routeQuery.includes('created=1')"
        @edit="navigate(`assets/${dataAssetDetailId}/edit`)"
      />
      <AgentPage
        v-else-if="user && view === 'ask-the-agent' && agentAvailable"
        :current-user-id="user?.id"
        @navigate="navigate"
      />
      <ClassificationOverview v-else-if="view === 'classifications'" />
      <TagsOverview v-else-if="view === 'tags'" :current-user="user" />
      <BusinessTermsOverview
        v-else-if="view === 'business-terms' || view === 'business-layer'"
        :business-layer="view === 'business-layer'"
        :current-user="user"
        :key="`${view}?${routeQuery}`"
        @navigate="navigate"
      />
      <CDEOverview
        :key="`${view}?${routeQuery}`"
        v-else-if="view === 'critical-data-elements'"
        @navigate="navigate"
      />
      <CDEDetail
        v-else-if="/^critical-data-elements\/\d+$/.test(view)"
        :id="Number(view.split('/')[1])"
        :current-user-is-admin="user?.role === 'admin'"
      />
      <SearchResultsPage
        v-else-if="view === 'search' || tagDetailId || classificationDetailCode"
        :key="
          classificationDetailCode
            ? `classification-${classificationDetailCode}`
            : tagDetailId || 'search'
        "
        :current-user="user"
        :tag-id="tagDetailId || undefined"
        :classification-code="classificationDetailCode"
        @navigate="navigate"
      />
      <SourceSystemCatalogueDetail
        v-else-if="sourceCatalogueId > 0"
        :system-id="sourceCatalogueId"
        @navigate="navigate"
      />
      <ApplicationDomainDetail
        v-else-if="applicationDomainDetailId > 0"
        :domain-id="applicationDomainDetailId"
        :active-tab="
          view.endsWith('/custodians')
            ? 'custodians'
            : view.endsWith('/source-systems')
              ? 'source-systems'
              : 'overview'
        "
        @navigate="navigate"
      />
      <ApplicationDomainsOverview
        v-else-if="view === 'application-domains' || view === 'admin/application-domains'"
        :key="`${view}?${routeQuery}`"
        :current-user="user"
        :managed="view === 'admin/application-domains'"
        @navigate="navigate"
      />
      <DomainsDiscovery
        :key="`${view}?${routeQuery}`"
        v-else-if="view === 'domains'"
        @navigate="navigate"
      />
      <DomainConsumerDetail
        v-else-if="consumerDomainId > 0"
        :domain-id="consumerDomainId"
        :route-query="routeQuery"
        :current-user="user"
        @navigate="navigate"
      />
      <DataProductReviewPage
        v-else-if="user && dataProductReviewId > 0"
        :product-id="dataProductReviewId"
        :route-query="routeQuery"
      />
      <DataProductConsumerDetail
        v-else-if="dataProductDetailId > 0"
        :product-id="dataProductDetailId"
        :route-query="routeQuery"
        :current-user="user"
        @navigate="navigate"
      />
      <UseCaseConsumerDetail
        v-else-if="useCaseDetailId > 0"
        :use-case-id="useCaseDetailId"
        :route-query="routeQuery"
        :current-user="user"
        @navigate="navigate"
      />
      <UseCasesOverview
        :key="`${view}?${routeQuery}`"
        v-else-if="view === 'use-cases'"
        :current-user="user"
        @navigate="navigate"
      />
      <div
        v-else-if="
          view === 'users' ||
          view === 'admin/domains' ||
          isTechnicalMetadata ||
          /^business-layer\/(?:create|collections\/\d+(?:\/(?:edit|relationship-types|graph|ai-mapper))?)$/.test(
            view,
          ) ||
          view === 'glossary' ||
          view === 'products' ||
          dataProductCreate ||
          dataProductEditId > 0 ||
          useCaseCreate ||
          useCaseEditId > 0 ||
          glossaryEditId > 0 ||
          glossaryDetailId > 0 ||
          glossaryRelationshipsId > 0 ||
          businessTermCreateGlossaryId > 0 ||
          businessTermEditId > 0 ||
          businessTermDetailId > 0 ||
          businessTermRelationshipsId > 0
        "
        class="management-view"
      >
        <section
          v-if="
            (view === 'users' ||
              view === 'admin/domains' ||
              (isTechnicalMetadata && technicalMetadataTab !== 'source-systems')) &&
            user?.role !== 'admin'
          "
          class="app-container"
          aria-labelledby="permission-title"
        >
          <AppBreadcrumb
            :items="[
              { label: 'Home', href: '#discover' },
              {
                label:
                  view === 'users'
                    ? 'Users'
                    : isTechnicalMetadata
                      ? 'Metadata Configuration'
                      : 'Domains',
              },
            ]"
          />
          <h1 id="permission-title">Access denied</h1>
          <p role="alert">You do not have permission to access this page.</p>
        </section>
        <UsersOverview
          :key="`${view}?${routeQuery}`"
          v-else-if="user && view === 'users'"
          :current-user="user"
          @updated="$emit('updated', $event)"
        />
        <DomainsOverview
          :key="`${view}?${routeQuery}`"
          v-else-if="user && view === 'admin/domains'"
          :current-user="user"
        />
        <TechnicalMetadataAdmin
          :key="`${view}?${routeQuery}`"
          v-else-if="isTechnicalMetadata"
          :active-tab="technicalMetadataTab"
          :source-systems-only="user?.role !== 'admin'"
          :managed-sources="canManageSourceSystems"
          :can-delete-source-systems="user?.role === 'admin'"
          :can-move-assets="user?.role === 'admin'"
          :source-system-id="sourceSystemId"
          :creating-source="view.endsWith('/create')"
          :source-detail-tab="sourceDetailTab"
          @navigate="navigate"
        />
        <GlossaryOverview
          :key="`${view}?${routeQuery}`"
          v-else-if="view === 'glossary'"
          :current-user="user"
          @view="navigate(`glossary/${$event}`)"
          @create-business-term="navigate(`glossary/${$event}/business-terms/create`)"
        />
        <DataProductsOverview
          :key="`${view}?${routeQuery}:${productNavigationVersion}`"
          v-else-if="view === 'products'"
          :current-user="user"
          @create="navigate('products/create')"
          @edit="navigate(`products/${$event}/edit`)"
          @navigate="navigate"
        />
        <CreateDataProductPage
          v-else-if="user && dataProductCreate"
          :current-user="user"
          @created="navigate(`products/${$event}`)"
          @cancel="returnTo('products')"
        />
        <EditDataProductPage
          v-else-if="user && dataProductEditId > 0"
          :product-id="dataProductEditId"
          :current-user="user"
          @saved="returnTo('products')"
          @cancel="returnTo('products')"
        />
        <CreateUseCasePage
          v-else-if="user && useCaseCreate"
          :current-user="user"
          @created="navigate(`use-cases/${$event}`)"
          @cancel="returnTo('use-cases')"
        />
        <EditUseCasePage
          v-else-if="user && useCaseEditId > 0"
          :use-case-id="useCaseEditId"
          :current-user="user"
          @saved="navigate(`use-cases/${useCaseEditId}`)"
          @cancel="navigate(`use-cases/${useCaseEditId}`)"
        />
        <EditGlossaryPage
          v-else-if="user && /^business-layer\/collections\/\d+\/edit$/.test(view)"
          :glossary-id="Number(view.split('/')[2])"
          :current-user="user"
          collection-context
          @saved="navigate(`business-layer/collections/${view.split('/')[2]}`)"
          @cancel="navigate(`business-layer/collections/${view.split('/')[2]}`)"
        />
        <GlossaryDetailPage
          v-else-if="
            /^business-layer\/collections\/\d+(?:\/(relationship-types|graph|ai-mapper))?$/.test(
              view,
            )
          "
          :key="view"
          :glossary-id="Number(view.split('/')[2])"
          :current-user="user"
          collection-context
          :initial-tab="
            view.endsWith('/graph')
              ? 'graph'
              : view.endsWith('/relationship-types')
                ? 'relationships'
                : view.endsWith('/ai-mapper')
                  ? 'ai-mapper'
                  : undefined
          "
          @tab-change="
            (id, tab) =>
              navigate(
                `business-layer/collections/${id}${tab === 'graph' ? '/graph' : tab === 'relationships' ? '/relationship-types' : tab === 'ai-mapper' ? '/ai-mapper' : ''}`,
              )
          "
          @edit="navigate(`business-layer/collections/${$event}/edit`)"
          @create-business-term="navigate(`business-layer/create?collection=${$event}`)"
          @open-business-term="navigate(`business-terms/${$event}`)"
        />
        <EditGlossaryPage
          v-else-if="user && glossaryEditId > 0"
          :glossary-id="glossaryEditId"
          :current-user="user"
          @saved="returnTo('glossary')"
          @cancel="returnTo('glossary')"
        />
        <GlossaryDetailPage
          :key="`${view}?${routeQuery}`"
          v-else-if="glossaryDetailId > 0"
          :glossary-id="glossaryDetailId"
          :current-user="user"
          :initial-tab="glossaryDetailTab"
          @tab-change="
            (id, tab) =>
              returnTo(
                tab === 'relationships'
                  ? `glossary/${id}/relationship-types`
                  : tab === 'graph'
                    ? `glossary/${id}/graph`
                    : tab === 'ai-mapper'
                      ? `glossary/${id}/ai-mapper`
                      : tab === 'about'
                        ? `glossary/${id}/about`
                        : `glossary/${id}`,
              )
          "
          @edit="navigate(`glossary/${$event}/edit`)"
          @create-business-term="navigate(`glossary/${$event}/business-terms/create`)"
          @open-business-term="navigate(`business-terms/${$event}`)"
        />
        <GlossaryRelationshipsPage
          v-else-if="glossaryRelationshipsId > 0"
          :glossary-id="glossaryRelationshipsId"
          :current-user="user"
        />
        <CreateBusinessTermPage
          v-else-if="user && businessTermCreateGlossaryId > 0"
          :current-user="user"
          :initial-glossary-id="businessTermCreateGlossaryId"
          @created="returnTo(`glossary/${businessTermCreateGlossaryId}`)"
          @cancel="returnTo(`glossary/${businessTermCreateGlossaryId}`)"
        />
        <BusinessTermEditorPage
          v-else-if="user && view === 'business-layer/create'"
          :current-user="user"
          business-layer
          :initial-glossary-id="businessLayerCollectionId"
          @created="navigate('business-layer')"
          @cancel="navigate('business-layer')"
        />
        <BusinessTermEditorPage
          v-else-if="user && businessTermEditId > 0"
          :term-id="businessTermEditId"
          :current-user="user"
          @saved="navigate(`business-terms/${businessTermEditId}`)"
          @cancel="navigate(`business-terms/${businessTermEditId}`)"
        />
        <BusinessTermRelationshipsPage
          v-else-if="businessTermRelationshipsId > 0"
          :term-id="businessTermRelationshipsId"
          :current-user="user"
          @edit="navigate(`business-terms/${$event}/edit`)"
        />
        <BusinessTermDetailPage
          v-else-if="businessTermDetailId > 0"
          :term-id="businessTermDetailId"
          :explorer="view.endsWith('/explorer')"
          :current-user="user"
          @edit="navigate(`business-terms/${$event}/edit`)"
        />
      </div>
      <SavedProductsPage v-else-if="user && view === 'saved'" @navigate="navigate" />
      <MarketplaceHome
        v-else-if="
          view === 'discover' ||
          view === 'activity' ||
          (view === 'ask-the-agent' && !agentAvailable) ||
          /^(product|domain)\/\d+$/.test(view)
        "
        :route="view"
        @navigate="navigate"
        @support="showHelp"
      />
      <MarketplaceNotFound
        v-else
        show-support
        @catalogue="navigate('products')"
        @support="showHelp"
      />
    </main>
    <div v-if="assetEditToast" class="marketplace-toast" role="status" aria-live="polite">
      {{ assetEditToast }}
    </div>
    <StartPagePreferences
      v-if="user"
      ref="preferencesDialog"
      :user="user"
      @saved="emit('updated', $event)"
    />
    <dialog ref="helpDialog" aria-labelledby="global-help-title">
      <button
        class="icon-button dialog-close"
        type="button"
        aria-label="Close help"
        title="Close help"
        @click="helpDialog?.close()"
      >
        &times;</button
      ><MarketplaceIcon name="leaf" class="purpose-icon" />
      <h2 id="global-help-title">Marketplace support</h2>
      <p>Browse domains to find the right business area and connect with your data domain owner.</p>
      <div class="dialog-actions">
        <a
          class="button"
          href="#domains"
          @click.prevent="
            helpDialog?.close();
            navigate('domains');
          "
          >Browse domains<MarketplaceIcon name="arrow" class="icon-small"
        /></a>
      </div>
    </dialog>
  </div>
</template>

<style src="../../styles/empty-states.css"></style>

<style scoped>
/* Organization identity stays bounded within the header. */
img.marketplace-logo {
  width: auto;
  max-width: var(--branding-logo-max);
  object-fit: contain;
}
.brand-copy {
  min-width: 0;
  max-inline-size: min(var(--branding-name-max), 35vw);
}
.brand-title,
.brand-copy small {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.primary-navigation {
  /* The navbar keeps its brand palette when the surrounding page enters the workspace theme. */
  --navigation-hover-text: var(--brand-text);
  --navigation-hover-background: var(--brand-soft);
  flex: 1 1 0;
}
:global(:root[data-theme='dark'] .primary-navigation) {
  --navigation-hover-text: var(--brand-text-dark);
  --navigation-hover-background: color-mix(in srgb, var(--bg-surface) 88%, var(--brand-orange));
}
.primary-navigation > a,
.more-navigation,
.more-trigger {
  flex: 0 0 auto;
}
.personal-navigation {
  flex-shrink: 0;
}
.more-panel {
  right: 0;
  left: auto;
}
.navigation-measure > [data-measure-more] {
  padding-inline: var(--space-4);
}
.navigation-measure > span {
  flex: 0 0 auto;
}
@media (max-width: 1100px) {
  .primary-navigation {
    flex-basis: auto;
  }
}
.primary-navigation.is-measuring {
  visibility: hidden;
}
.navigation-measure-clip {
  position: absolute;
  width: 0;
  height: 0;
  overflow: hidden;
  visibility: hidden;
  pointer-events: none;
}
.navigation-measure {
  display: flex;
  width: max-content;
}
.navigation-measure > span[aria-current='page'] {
  font-weight: var(--font-weight-semibold);
}
.app-shell {
  display: flex;
  min-height: 100vh;
  flex-direction: column;
}

.marketplace-app {
  width: 100%;
  min-width: 0;
}
.marketplace-app--workspace {
  background: var(--workspace-page-background, var(--workspace-surface));
  color: var(--fg-primary);
}
.marketplace-app--workspace .account-entry {
  border-color: var(--workspace-control-border);
  background: var(--workspace-control-background);
}
.marketplace-app--workspace .account-entry:hover {
  background: var(--workspace-control-hover);
}
:global(:root[data-theme='light'] .marketplace-app--workspace) {
  --brand-navigation-text: var(--workspace-navy);
  --bg-canvas: var(--workspace-surface);
  --bg-subtle: var(--workspace-surface);
  --bg-hover: var(--workspace-hover);
  --fg-heading: var(--workspace-navy);
  --fg-primary: var(--workspace-navy);
  --fg-secondary: var(--workspace-slate);
  --border-default: var(--workspace-border);
  --border-subtle: color-mix(in srgb, var(--workspace-border) 55%, white);
  --border-hover: var(--workspace-slate);
  --link-color: var(--workspace-navy);
  --link-hover: var(--workspace-navy-hover);
  --focus-ring: var(--workspace-navy);
  --focus-ring-soft: color-mix(in srgb, var(--workspace-navy) 16%, transparent);
  --standard-action-background: var(--neutral-000);
  --standard-action-text: var(--workspace-navy);
  --standard-action-border: var(--workspace-slate);
  --standard-action-hover-background: var(--workspace-surface);
  --workspace-page-background: var(--workspace-surface);
  --workspace-control-border: var(--workspace-border);
  --workspace-control-background: color-mix(in srgb, var(--bg-surface) 86%, transparent);
  --workspace-control-hover: var(--workspace-hover);
  --breadcrumb-text: var(--workspace-slate);
  --breadcrumb-current: var(--workspace-navy);
  --breadcrumb-accent: var(--workspace-navy);
  --breadcrumb-soft-accent: color-mix(in srgb, var(--workspace-navy) 10%, transparent);
}
:global(:root[data-theme='dark'] .marketplace-app--workspace) {
  --brand-navigation-text: var(--workspace-dark-link);
  --bg-subtle: var(--workspace-dark-hover);
  --bg-hover: var(--workspace-dark-hover);
  --fg-heading: var(--neutral-dark-000);
  --fg-primary: var(--neutral-dark-100);
  --fg-secondary: var(--neutral-dark-300);
  --border-default: var(--neutral-dark-700);
  --border-subtle: var(--neutral-dark-800);
  --border-hover: var(--workspace-dark-slate);
  --link-color: var(--workspace-dark-link);
  --link-hover: var(--workspace-dark-link-hover);
  --focus-ring: var(--workspace-dark-link);
  --focus-ring-soft: color-mix(in srgb, var(--workspace-dark-link) 20%, transparent);
  --standard-action-background: var(--bg-surface);
  --standard-action-text: var(--neutral-dark-000);
  --standard-action-border: var(--workspace-dark-slate);
  --standard-action-hover-background: var(--workspace-dark-hover);
  --workspace-page-background: var(--neutral-dark-950);
  --workspace-control-border: var(--neutral-dark-700);
  --workspace-control-background: color-mix(in srgb, var(--bg-surface) 86%, transparent);
  --workspace-control-hover: var(--workspace-dark-hover);
  --breadcrumb-text: var(--neutral-dark-300);
  --breadcrumb-current: var(--workspace-dark-link);
  --breadcrumb-accent: var(--workspace-dark-link);
  --breadcrumb-soft-accent: color-mix(in srgb, var(--workspace-dark-link) 14%, transparent);
}
.marketplace-content {
  display: block;
  flex: 1 0 auto;
  width: 100%;
  min-width: 0;
  min-height: 0;
  padding: 0;
}
.management-view {
  min-width: 0;
  padding-top: var(--space-6);
}
/* Shared page frames own hero placement, including frames inside embedded administration shells. */
.management-view:has([data-page-frame]) {
  padding-top: 0;
}
.profile-panel a {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.profile-password-action {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  width: 100%;
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid transparent;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
  text-align: start;
}
.profile-password-action:hover,
.profile-password-action:focus-visible {
  background: var(--bg-hover);
  color: var(--fg-primary);
}
.profile-password-action:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.profile-panel .profile-task-link {
  justify-content: space-between;
}
.profile-task-count {
  display: inline-grid;
  min-width: var(--space-6);
  height: var(--space-6);
  padding-inline: var(--space-1);
  place-items: center;
  border-radius: var(--radius-pill);
  background: var(--status-danger-bg);
  color: var(--status-danger);
  font-size: var(--font-size-small);
  font-weight: 600;
  line-height: 1;
}
.profile-task-count--header {
  z-index: 1;
  min-width: var(--space-5);
  height: var(--space-5);
  margin-inline-start: calc(-1.4 * var(--space-3));
  background: var(--status-danger);
  color: var(--bg-surface);
}
.profile-task-count--error {
  background: var(--status-danger-bg);
  color: var(--status-danger);
}
.profile-panel .logout {
  display: flex;
  align-items: center;
  justify-content: flex-start;
  width: 100%;
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--fg-primary);
  text-align: left;
  white-space: nowrap;
  font-weight: 500;
}
.profile-panel .logout:hover:not(:disabled) {
  background: var(--bg-subtle);
  color: var(--link-hover);
}
/* Let the session warning wrap within the existing profile menu on narrow screens. */
.logout-error {
  margin: 0;
  padding: var(--space-2) var(--space-3);
  color: var(--status-danger);
  font-size: var(--font-size-small);
  white-space: normal;
  overflow-wrap: anywhere;
}
.marketplace-toast {
  position: fixed;
  z-index: 5;
  right: var(--space-5);
  bottom: var(--space-5);
  padding: var(--space-3) var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--shadow-xs);
}
.unsaved-edit-dialog {
  width: min(100% - var(--space-5), 460px);
  padding: var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
}
.unsaved-edit-dialog h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
.unsaved-edit-dialog p {
  color: var(--fg-secondary);
}
.unsaved-edit-dialog__actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-2);
}
.unsaved-edit-dialog__keep,
.unsaved-edit-dialog__discard {
  min-height: var(--space-10);
  padding-inline: var(--space-3);
}
.unsaved-edit-dialog__keep {
  border: 1px solid var(--border-default);
  background: var(--bg-surface);
  color: var(--fg-primary);
}
.unsaved-edit-dialog__discard {
  background: var(--action-bg);
  color: var(--action-text);
}
</style>

<style scoped>
.account-entry {
  align-self: center;
  display: inline-flex;
  min-width: var(--form-select-height);
  min-height: var(--form-select-height);
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid
    color-mix(in srgb, var(--brand-orange) 25%, var(--border-default));
  border-radius: var(--radius-card);
  background: color-mix(in srgb, var(--bg-surface) 86%, transparent);
  backdrop-filter: blur(var(--breadcrumb-blur));
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
  white-space: nowrap;
}
.account-entry .icon {
  color: var(--brand-navigation-text);
}
.account-entry:hover {
  background: color-mix(in srgb, var(--brand-orange) 9%, var(--bg-surface));
  color: var(--fg-primary);
}
.account-entry:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
@media (max-width: 1400px) {
  .account-entry span {
    display: none;
  }
}
</style>

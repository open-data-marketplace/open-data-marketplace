<script setup lang="ts">
import MarketplaceFilterPanel from '../shared/MarketplaceFilterPanel.vue';
import { useContributionAccess } from '../../composables/useContributionAccess';
import MarketplacePage from '../shared/MarketplacePage.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import { usePersistentViewState } from '../../composables/usePersistentViewState';
import { entityVisualTokens } from '../shared/entityVisuals';
import { anonymousVisitor, requestSignIn } from '../../services/accessState';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import MarketplaceMetadataStrip from '../shared/MarketplaceMetadataStrip.vue';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import MarketplaceActionsMenu from '../shared/MarketplaceActionsMenu.vue';
import ReportIssueDialog from '../data_issues/ReportIssueDialog.vue';
import IssueReportConfirmation from '../data_issues/IssueReportConfirmation.vue';
import type { IssueDetail } from '../../services/dataIssues';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import TagsCard from '../tags/TagsCard.vue';
import { lazyComponent } from '../shared/lazyComponent';
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { ExternalLink, Flag, Pencil, Sparkles } from '@lucide/vue';
import type { User, UserIdentity } from '../../services/auth';
import { getUserIdentities } from '../../services/auth';
import type { Domain } from '../../services/domains';
import { listDomains } from '../../services/domains';
import { listBusinessTermsForGlossary, type BusinessTerm } from '../../services/businessTerms';
import { listCollectionMembers } from '../../services/businessTerms';
import type { BusinessTermPage } from '../../services/generated/business_term_page';
import BusinessOriginBadge from '../business_term/BusinessOriginBadge.vue';
import BusinessUsageBadge from '../business_term/BusinessUsageBadge.vue';
import MarketplaceLoadingRows from '../shared/MarketplaceLoadingRows.vue';
import { getEffectiveCapabilities } from '../../services/authorization';
import { getGlossary, type Glossary } from '../../services/glossaries';
import type { TaxonomyImportResult } from '../../services/taxonomyImports';
import BusinessTermStatusBadge from '../business_term/BusinessTermStatusBadge.vue';
import DomainIconBadge from '../data_domain/DomainIconBadge.vue';
import AppSelect from '../shared/AppSelect.vue';
import UserLink from '../shared/UserLink.vue';
import GlossaryRelationshipTypesPanel from '../relationship/GlossaryRelationshipTypesPanel.vue';
import AppBreadcrumb from '../shared/AppBreadcrumb.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import TaxonomyImportDialog from './TaxonomyImportDialog.vue';
import GlossaryTermsActions from './GlossaryTermsActions.vue';
import VocabularyGuidedEmptyState from './VocabularyGuidedEmptyState.vue';
import { downloadGlossaryExcel, type CommitResult } from '../../services/glossaryExcel';
import type {
  BusinessReferenceTarget,
  CollectionReferenceImportResult,
} from '../../services/businessReferences';

// Leaving this view cancels all remaining term catalogue pages.
const termReads = new AbortController();
onBeforeUnmount(() => termReads.abort());

// Load each page or advanced panel only when navigation makes it visible.
const AiMapperPanel = lazyComponent(() => import('./AiMapperPanel.vue'));
const GlossaryGraphPanel = lazyComponent(() => import('../relationship/GlossaryGraphPanel.vue'));
// The Excel workflow is loaded only when a manager starts a bulk review.
const GlossaryExcelImportWizard = lazyComponent(() => import('./GlossaryExcelImportWizard.vue'));
// Load AI-assisted creation only when an author selects it from Add / import.
const AiBulkBusinessTermsDialog = lazyComponent(() => import('./AiBulkBusinessTermsDialog.vue'));
const VirtualReferenceDialog = lazyComponent(
  () => import('../business_term/VirtualReferenceDialog.vue'),
);

const props = defineProps<{
  glossaryId: number;
  collectionContext?: boolean;
  currentUser?: User;
  initialTab?: 'relationships' | 'graph' | 'ai-mapper' | 'about';
}>();
// Collections retain the Business layer's shared surface in both appearance modes.
const layerVisuals = entityVisualTokens('business_layer');
const emit = defineEmits<{
  edit: [glossaryId: number];
  createBusinessTerm: [glossaryId: number];
  openBusinessTerm: [termId: number];
  tabChange: [glossaryId: number, tab: 'terms' | 'relationships' | 'graph' | 'ai-mapper' | 'about'];
}>();
const glossary = ref<Glossary | null>(null);
const domain = ref<Domain | null>(null);
const owner = ref<UserIdentity | null>(null);
const terms = ref<BusinessTerm[]>([]);
const collectionPage = ref<BusinessTermPage | null>(null);
const termsLoading = ref(false);
const selectedOrigins = ref<string[]>([]);
const selectedUsage = ref<string[]>([]);
const selectedKinds = ref<string[]>([]);
let collectionRead: AbortController | undefined;
let collectionSequence = 0;
let searchTimer: ReturnType<typeof setTimeout> | undefined;
onBeforeUnmount(() => {
  ++collectionSequence;
  clearTimeout(searchTimer);
  collectionRead?.abort();
});
const users = ref<UserIdentity[]>([]);
const termsError = ref('');
const authorizationError = ref('');
const canEdit = ref(false);
const collectionHasMembers = ref<boolean | null>(null);
const canImportCollection = computed(
  () =>
    props.collectionContext &&
    collectionHasMembers.value === true &&
    !!props.currentUser &&
    !props.currentUser.is_disabled &&
    !anonymousVisitor.value,
);
const referenceImportOpen = ref(false);
const referenceImportNotice = ref('');
const referenceImportTarget = ref<BusinessReferenceTarget | null>(null);
async function collectionImported(
  result: CollectionReferenceImportResult,
  target: BusinessReferenceTarget,
) {
  // Confirm the atomic import and refresh reverse-usage badges without changing page filters.
  referenceImportOpen.value = false;
  referenceImportTarget.value = target;
  referenceImportNotice.value = `Imported ${result.created_count} virtual references into ${target.name}. ${result.skipped_count} existing concepts were preserved.`;
  await loadBusinessTerms(props.glossaryId);
}
const canReadContributions = ref(false);
// Enabled members can report a Glossary issue even when they cannot edit its vocabulary.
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
  // Confirm the saved issue and the Data Domain that will handle its triage.
  reportOpen.value = false;
  issueConfirmation.value = issue;
}
const canCreateBusinessTerm = ref(false);
const loading = ref(true);
// Only an empty catalogue receives onboarding; loading, failures and filtered results retain their own states.
const showGuidedEmptyState = computed(
  () =>
    !loading.value &&
    !termsLoading.value &&
    !termsError.value &&
    (props.collectionContext ? collectionHasMembers.value === false : terms.value.length === 0),
);
const error = ref('');
const taxonomyImportOpen = ref(false);
const taxonomyImportNotice = ref('');
const aiBusinessTermsOpen = ref(false);
const excelImportOpen = ref(false);
const exportingExcel = ref(false);
const transferError = ref('');
const activeTab = ref<'terms' | 'relationships' | 'graph' | 'ai-mapper' | 'about'>(
  props.initialTab ?? 'terms',
);
watch(
  [() => props.initialTab, anonymousVisitor],
  ([tab, anonymous]) => {
    // Public readers retain catalogue tabs without mounting the signed-in mapping workflow.
    if (anonymous && (tab === 'ai-mapper' || activeTab.value === 'ai-mapper'))
      activeTab.value = 'terms';
    else if (tab) activeTab.value = tab;
    else if (['relationships', 'graph', 'ai-mapper', 'about'].includes(activeTab.value))
      activeTab.value = 'terms';
  },
  { immediate: true },
);
function selectTab(tab: 'terms' | 'relationships' | 'graph' | 'ai-mapper' | 'about') {
  activeTab.value = tab;
  emit('tabChange', props.glossaryId, tab);
}
const searchQuery = ref('');
const selectedStatuses = ref<string[]>([]);
const selectedOwnerId = ref<number | null>(null);
const selectedLetter = ref<string | null>(null);
const sortOrder = ref<'name-asc' | 'name-desc'>('name-asc');
const currentPage = ref(1);
const pageSize = 10;
const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'.split('');

const glossaryStatus = computed(() =>
  glossary.value?.status === 'private' ? 'Private' : 'Public',
);
const ownerName = computed(() =>
  owner.value
    ? [owner.value.firstname, owner.value.lastname].filter(Boolean).join(' ') ||
      owner.value.username
    : '',
);
const userNames = computed(
  () =>
    new Map(
      users.value.map((user) => [
        user.id,
        [user.firstname, user.lastname].filter(Boolean).join(' ') || user.username,
      ]),
    ),
);
const termStatuses = computed(() =>
  props.collectionContext
    ? ['published', 'draft', 'archived']
    : [...new Set(terms.value.map((term) => term.status ?? 'draft'))].sort(),
);
const ownerOptions = computed(() => [
  { value: null, label: 'All owners' },
  ...(props.collectionContext
    ? (collectionPage.value?.owners ?? []).map((owner) => ({
        value: owner.id,
        label: owner.display_name,
        avatarName: owner.display_name,
      }))
    : [...new Set(terms.value.map((term) => term.business_term_owner_id))]
        .filter((id) => userNames.value.has(id))
        .map((id) => ({
          value: id,
          label: userNames.value.get(id) as string,
          avatarName: userNames.value.get(id) as string,
        }))
        .sort((first, second) => first.label.localeCompare(second.label))),
]);
const sortOptions = [
  { value: 'name-asc', label: 'Name (A-Z)' },
  { value: 'name-desc', label: 'Name (Z-A)' },
];
const termsMatchingOtherFilters = computed(() => {
  const query = searchQuery.value.trim().toLocaleLowerCase();
  return terms.value.filter((term) => {
    const kind = term.kind ?? 'business_term';
    if (props.collectionContext ? kind === 'business_term' : kind !== 'business_term') return false;
    const matchesSearch =
      !query || `${term.name} ${term.definition}`.toLocaleLowerCase().includes(query);
    const matchesStatus =
      !selectedStatuses.value.length || selectedStatuses.value.includes(term.status ?? 'draft');
    const matchesOwner =
      selectedOwnerId.value === null || term.business_term_owner_id === selectedOwnerId.value;
    return matchesSearch && matchesStatus && matchesOwner;
  });
});
const matchingTerms = computed(() =>
  props.collectionContext
    ? terms.value
    : termsMatchingOtherFilters.value
        .filter(
          (term) =>
            !selectedLetter.value ||
            term.name.trim().toLocaleUpperCase().startsWith(selectedLetter.value),
        )
        .sort(
          (first, second) =>
            first.name.localeCompare(second.name) * (sortOrder.value === 'name-asc' ? 1 : -1),
        ),
);
const availableLetters = computed(
  () =>
    new Set(
      props.collectionContext
        ? (collectionPage.value?.letters ?? [])
        : termsMatchingOtherFilters.value.map((term) =>
            term.name.trim().charAt(0).toLocaleUpperCase(),
          ),
    ),
);
const matchingTotal = computed(() =>
  props.collectionContext ? (collectionPage.value?.total ?? 0) : matchingTerms.value.length,
);
const pageCount = computed(() => Math.max(1, Math.ceil(matchingTotal.value / pageSize)));
const pageTerms = computed(() =>
  props.collectionContext
    ? terms.value
    : matchingTerms.value.slice((currentPage.value - 1) * pageSize, currentPage.value * pageSize),
);
const resultStart = computed(() =>
  matchingTotal.value ? (currentPage.value - 1) * pageSize + 1 : 0,
);
const resultEnd = computed(() => Math.min(currentPage.value * pageSize, matchingTotal.value));
const activeFilterCount = computed(
  () =>
    Number(!!searchQuery.value.trim()) +
    selectedStatuses.value.length +
    selectedOrigins.value.length +
    selectedUsage.value.length +
    selectedKinds.value.length +
    Number(selectedOwnerId.value !== null) +
    Number(selectedLetter.value !== null),
);
const paginationItems = computed<Array<number | 'ellipsis'>>(() => {
  if (pageCount.value <= 7) return Array.from({ length: pageCount.value }, (_, index) => index + 1);
  const pages = [
    ...new Set([
      1,
      currentPage.value - 1,
      currentPage.value,
      currentPage.value + 1,
      pageCount.value,
    ]),
  ]
    .filter((page) => page >= 1 && page <= pageCount.value)
    .sort((first, second) => first - second);
  return pages.flatMap((page, index) =>
    index && page - pages[index - 1] > 1
      ? (['ellipsis', page] as Array<number | 'ellipsis'>)
      : [page],
  );
});
const breadcrumbItems = computed(() => [
  { label: 'Home', href: '#discover' },
  {
    label: props.collectionContext ? 'Business layer' : 'Glossaries',
    href: props.collectionContext ? '#business-layer' : '#glossary',
  },
  {
    label: glossary.value?.name ?? 'Glossary',
    href:
      glossary.value && ['graph', 'relationships'].includes(props.initialTab ?? '')
        ? `#glossary/${props.glossaryId}`
        : undefined,
  },
  ...(['graph', 'relationships'].includes(props.initialTab ?? '')
    ? [
        {
          label:
            props.initialTab === 'graph'
              ? 'Graph'
              : props.initialTab === 'ai-mapper'
                ? 'AI mapper'
                : props.initialTab === 'about'
                  ? 'About'
                  : 'Relationships',
        },
      ]
    : []),
]);

// Restore this collection before request and pagination-reset watchers are installed.
usePersistentViewState(
  `glossary/${props.glossaryId}`,
  {
    q: searchQuery,
    status: selectedStatuses,
    origin: selectedOrigins,
    used: selectedUsage,
    kind: selectedKinds,
    owner: selectedOwnerId,
    letter: selectedLetter,
    sort: sortOrder,
    page: currentPage,
  },
  {
    status: { values: ['draft', 'published', 'archived'] },
    origin: { values: ['local', 'imported'] },
    used: { values: ['true', 'false'] },
    kind: { values: ['business_object', 'business_attribute'] },
    letter: { nullableText: true, values: alphabet },
    sort: { values: ['name-asc', 'name-desc'] },
    page: { minimum: 1 },
  },
);

// Loaded result counts, rather than a temporary empty loading state, bound restored pagination.
watch([loading, termsLoading, pageCount], () => {
  if (!loading.value && !termsLoading.value && currentPage.value > pageCount.value)
    currentPage.value = pageCount.value;
});

watch(
  [
    searchQuery,
    selectedStatuses,
    selectedOrigins,
    selectedUsage,
    selectedKinds,
    selectedOwnerId,
    selectedLetter,
    sortOrder,
  ],
  () => {
    currentPage.value = 1;
  },
  { deep: true },
);
watch(
  [
    searchQuery,
    selectedStatuses,
    selectedOrigins,
    selectedUsage,
    selectedKinds,
    selectedOwnerId,
    selectedLetter,
    sortOrder,
    currentPage,
  ],
  ([search], [previousSearch]) => {
    if (!props.collectionContext || loading.value || !glossary.value) return;
    collectionRead?.abort();
    ++collectionSequence;
    clearTimeout(searchTimer);
    termsLoading.value = true;
    searchTimer = setTimeout(
      () => void loadBusinessTerms(props.glossaryId),
      search !== previousSearch ? 250 : 0,
    );
  },
  { deep: true },
);

async function loadGlossary() {
  // A new Glossary starts with no active report or confirmation from the previous record.
  loading.value = true;
  referenceImportOpen.value = false;
  referenceImportNotice.value = '';
  referenceImportTarget.value = null;
  collectionHasMembers.value = null;
  error.value = '';
  authorizationError.value = '';
  canEdit.value = false;
  canReadContributions.value = false;
  reportOpen.value = false;
  issueConfirmation.value = null;
  canCreateBusinessTerm.value = false;
  try {
    const record = await getGlossary(props.glossaryId);
    glossary.value = record;
    try {
      const [glossaryCapabilities, termCreationCapabilities] = await Promise.all([
        getEffectiveCapabilities('glossary', { resourceId: record.id }),
        getEffectiveCapabilities('business_term', { glossaryId: record.id }),
      ]);
      canEdit.value = glossaryCapabilities.edit === true;
      canReadContributions.value = glossaryCapabilities.read_contribution_history === true;
      canCreateBusinessTerm.value = termCreationCapabilities.create === true;
    } catch {
      authorizationError.value = 'Governance permissions could not be verified.';
    }
    const [domains, loadedUsers] = await Promise.all([
      listDomains().catch(() => []),
      getUserIdentities([record.glossary_owner_id]).catch(() => []),
    ]);
    users.value = loadedUsers;
    domain.value = domains.find((item) => item.id === record.domain_id) ?? null;
    owner.value = loadedUsers.find((item) => item.id === record.glossary_owner_id) ?? null;
    await loadBusinessTerms(record.id);
  } catch {
    error.value = 'Glossary could not be loaded. Please try again.';
  } finally {
    loading.value = false;
  }
}

async function loadBusinessTerms(glossaryId: number) {
  if (props.collectionContext) {
    collectionRead?.abort();
    const active = new AbortController();
    collectionRead = active;
    const sequence = ++collectionSequence;
    termsError.value = '';
    termsLoading.value = true;
    const filtered = activeFilterCount.value > 0;
    try {
      const page = await listCollectionMembers(
        glossaryId,
        {
          search: searchQuery.value,
          statuses: selectedStatuses.value,
          origins: selectedOrigins.value,
          usedIn: selectedUsage.value,
          kinds: selectedKinds.value,
          ownerId: selectedOwnerId.value,
          letter: selectedLetter.value,
          sort: sortOrder.value,
          offset: (currentPage.value - 1) * pageSize,
          limit: pageSize,
        },
        active.signal,
      );
      if (sequence !== collectionSequence) return;
      // Import eligibility describes the whole Collection, not an empty filtered page.
      let hasMembers = page.total > 0 ? true : filtered ? collectionHasMembers.value : false;
      if (hasMembers === null) {
        const unfiltered = await listCollectionMembers(
          glossaryId,
          {
            search: '',
            statuses: [],
            origins: [],
            usedIn: [],
            kinds: [],
            ownerId: null,
            letter: null,
            sort: 'name-asc',
            offset: 0,
            limit: 1,
          },
          active.signal,
        );
        if (sequence !== collectionSequence) return;
        hasMembers = unfiltered.total > 0;
      }
      collectionHasMembers.value = hasMembers;
      collectionPage.value = page;
      terms.value = page.items;
      const identities = await getUserIdentities(
        page.items.map((term) => term.business_term_owner_id),
      );
      if (sequence !== collectionSequence) return;
      users.value = [
        ...users.value.filter((user) => user.id === glossary.value?.glossary_owner_id),
        ...identities,
      ];
    } catch (caught) {
      if (sequence === collectionSequence && !active.signal.aborted)
        termsError.value =
          caught instanceof Error ? caught.message : 'Objects and attributes could not be loaded.';
    } finally {
      if (sequence === collectionSequence) termsLoading.value = false;
    }
    return;
  }
  termsError.value = '';
  termsLoading.value = true;
  try {
    terms.value = (await listBusinessTermsForGlossary(glossaryId, termReads.signal)).filter(
      (term) =>
        props.collectionContext
          ? (term.kind ?? 'business_term') !== 'business_term'
          : (term.kind ?? 'business_term') === 'business_term',
    );
    // Resolve only owners of the terms currently displayed in this glossary.
    const missingOwners = terms.value
      .map((term) => term.business_term_owner_id)
      .filter((id) => !users.value.some((user) => user.id === id));
    if (missingOwners.length) users.value.push(...(await getUserIdentities(missingOwners)));
  } catch {
    termsError.value = 'Linked business terms could not be loaded. Please try again.';
  } finally {
    termsLoading.value = false;
  }
}

async function onTaxonomyImported(result: TaxonomyImportResult) {
  taxonomyImportOpen.value = false;
  taxonomyImportNotice.value = `Imported ${result.terms_created ?? 0} new terms (${result.terms_reused ?? 0} reused), ${result.relationship_types_created ?? 0} new relationship types (${result.relationship_types_reused ?? 0} reused), and ${result.relationships_created ?? 0} relationships (${result.relationships_skipped ?? 0} skipped).`;
  await loadGlossary();
}

async function exportExcel() {
  // Exports may contain restricted metadata; anonymous visitors explicitly sign in before requesting one.
  if (!props.currentUser) {
    requestSignIn();
    return;
  }
  // The server exports the complete readable glossary, independent of local filters and pagination.
  if (exportingExcel.value) return;
  exportingExcel.value = true;
  transferError.value = '';
  try {
    await downloadGlossaryExcel(props.glossaryId, 'export');
  } catch (failure) {
    transferError.value =
      failure instanceof Error ? failure.message : 'Excel export failed. Please try again.';
  } finally {
    exportingExcel.value = false;
  }
}

async function onExcelImported(result: CommitResult) {
  // Keep the completion receipt visible while refreshing the table, ownership options and glossary totals.
  taxonomyImportNotice.value = `Excel import complete: ${result.created} created, ${result.updated} updated and ${result.unchanged} unchanged.`;
  await loadGlossary();
}

function clearFilters() {
  // Clear sidebar choices while preserving the current search and table ordering.
  selectedStatuses.value = [];
  selectedOrigins.value = [];
  selectedUsage.value = [];
  selectedKinds.value = [];
  selectedOwnerId.value = null;
  selectedLetter.value = null;
  currentPage.value = 1;
}

function changePage(page: number) {
  currentPage.value = Math.min(pageCount.value, Math.max(1, page));
}

function viewGlossaryAfterAiCreation() {
  aiBusinessTermsOpen.value = false;
  void nextTick(() => {
    const heading = document.getElementById('glossary-terms-title');
    heading?.scrollIntoView({ block: 'start' });
    heading?.focus();
  });
}

onMounted(() => {
  void loadGlossary();
});
// Reporting follows Quality & remediation even when this record belongs to another subject group.
const issueContributions = useContributionAccess(
  'data_issue',
  () => ({ domainId: glossary.value?.domain_id }),
  'create',
  () => !!glossary.value,
);

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() =>
  [
    { id: 'terms', label: props.collectionContext ? 'Objects & attributes' : 'Business terms' },
    { id: 'relationships', label: 'Relationships' },
    { id: 'graph', label: 'Graph' },
    { id: 'ai-mapper', label: 'AI mapper' },
    { id: 'about', label: 'About' },
  ]
    .filter((item) => item.id !== 'ai-mapper' || !anonymousVisitor.value)
    .map((item) => ({
      ...item,
      controlId: `glossary-${item.id}-tab`,
      panelId: `glossary-${item.id}-panel`,
      class: 'glossary-tab',
    })),
);
</script>

<template>
  <MarketplacePage
    as="section"
    class="glossary-detail-page"
    aria-label="Glossary details"
    :aria-busy="loading"
    :hero-family="collectionContext ? 'business-layer' : 'glossary'"
    :background="collectionContext ? 'image' : 'gradient'"
    :hero-visible="!!(glossary && !loading && !error)"
    title-id="glossary-detail-title"
    :breadcrumbs="breadcrumbItems"
    :gradient="collectionContext ? layerVisuals.background : undefined"
    :hero-class="[
      'glossary-detail-hero',
      { 'glossary-detail-hero--collection': collectionContext },
    ]"
    ><template #header
      ><MarketplacePageHeader
        v-if="glossary"
        :hero-family="collectionContext ? 'business-layer' : 'glossary'"
        :entity-emphasis="collectionContext ? 'overview' : 'detail'"
        embedded
        variant="banner"
        :eyebrow="collectionContext ? 'Collection' : 'Business glossary'"
        :title="glossary.name"
        :description="glossary.description"
        title-id="glossary-detail-title"
        :show-brand-statement="!collectionContext"
        brand-message="One language. Shared understanding."
      >
        <template #leading
          ><EntityIcon
            class="entity-hero-icon"
            :entity-type="collectionContext ? 'business_layer' : 'glossary'"
            size="xl"
            variant="soft"
        /></template>
        <template #action
          ><MarketplaceActionsMenu
            v-if="canEdit || canReport || canImportCollection"
            :key="glossary.id"
            :label="collectionContext ? 'Collection actions' : 'Glossary actions'"
          >
            <button
              v-if="canEdit"
              class="action-item"
              role="menuitem"
              type="button"
              :aria-label="`Edit ${glossary.name}`"
              @click="emit('edit', glossary.id)"
            >
              <Pencil aria-hidden="true" /><span>{{
                collectionContext ? 'Edit Collection' : 'Edit glossary'
              }}</span>
            </button>
            <button
              v-if="canImportCollection"
              class="action-item"
              role="menuitem"
              type="button"
              @click="referenceImportOpen = true"
            >
              <ExternalLink aria-hidden="true" /><span>Import as virtual references</span>
            </button>
            <button
              v-if="canReport"
              class="action-item"
              role="menuitem"
              type="button"
              data-testid="report-glossary-issue"
              @click="reportOpen = true"
            >
              <Flag aria-hidden="true" /><span>Report an issue</span>
            </button>
          </MarketplaceActionsMenu></template
        >
      </MarketplacePageHeader></template
    >
    <div v-if="!(glossary && !loading && !error)"><AppBreadcrumb :items="breadcrumbItems" /></div>
    <div v-if="loading" class="glossary-detail-state" role="status">Loading glossary...</div>
    <div v-else-if="error || !glossary" class="glossary-detail-state glossary-detail-state--error">
      <p role="alert">{{ error || 'Glossary could not be found.' }}</p>
      <button class="secondary-button" type="button" @click="loadGlossary">Retry</button>
      <a href="#glossary">Back to glossaries</a>
    </div>
    <div v-else class="glossary-detail-container">
      <p v-if="referenceImportNotice" class="tag-notice" role="status">
        {{ referenceImportNotice }}
        <a
          v-if="referenceImportTarget"
          :href="`#business-layer/collections/${referenceImportTarget.id}`"
          >View Collection</a
        >
      </p>
      <MarketplaceMetadataStrip class="glossary-metadata" label="Glossary metadata">
        <li v-if="domain">
          <DomainIconBadge :icon="domain.icon" size="small" /><span>{{ domain.name }}</span>
        </li>
        <li>
          <MarketplaceIcon name="check" /><span>{{ glossaryStatus }}</span>
        </li>
        <li v-if="owner">
          <UserLink
            v-if="glossary"
            :user-id="glossary.glossary_owner_id"
            :display-name="ownerName"
            show-avatar
          />
        </li>
      </MarketplaceMetadataStrip>
      <p
        v-if="taxonomyImportNotice"
        class="taxonomy-import-notice"
        role="status"
        aria-live="polite"
      >
        {{ taxonomyImportNotice }}
      </p>
      <p v-if="authorizationError" role="alert">{{ authorizationError }}</p>
      <p v-if="transferError" role="alert">{{ transferError }}</p>

      <MarketplacePageNavigation
        scope="page"
        class="glossary-tabs"
        aria-label="Glossary sections"
        :items="pageNavigationItems"
        :active-id="activeTab"
        mode="tabs"
        @select="(id) => selectTab(id as Parameters<typeof selectTab>[0])"
        ><template #label="{ item }"
          ><Sparkles
            v-if="item.id === 'ai-mapper'"
            class="glossary-ai-mapper-icon"
            aria-hidden="true"
          />{{ item.label }}</template
        ></MarketplacePageNavigation
      >

      <MarketplaceDetailLayout
        sidebar="filter"
        position="left"
        collapse="navigation"
        v-if="activeTab === 'terms'"
        id="glossary-terms-panel"
        class="glossary-detail-terms-layout"
        role="tabpanel"
        tabindex="0"
        aria-labelledby="glossary-terms-tab"
      >
        <!-- Refine scoped terms from the same left rail as the global catalogue. -->
        <MarketplaceFilterPanel
          id="glossary-term-filters"
          class="glossary-term-filters"
          :active-count="activeFilterCount"
          :clear-disabled="!activeFilterCount"
          aria-label="Filters"
          @clear="clearFilters"
        >
          <template #search>
            <MarketplaceSearchField
              id="glossary-term-search"
              v-model="searchQuery"
              label="Search terms or definitions"
              placeholder="Search terms or definitions..."
              compact
            />
          </template>
          <details v-if="collectionContext" class="marketplace-filter-panel__group" open>
            <summary>Type<MarketplaceIcon name="chevron" /></summary>
            <div class="filter-options">
              <label
                v-for="kind in ['business_object', 'business_attribute']"
                :key="kind"
                class="marketplace-filter-panel__option filter-option"
              >
                <input v-model="selectedKinds" type="checkbox" :value="kind" />
                <span
                  >{{ kind === 'business_object' ? 'Business objects' : 'Business attributes' }} ({{
                    collectionPage?.kind_counts[kind] ?? 0
                  }})</span
                >
              </label>
            </div>
          </details>
          <details class="marketplace-filter-panel__group" open>
            <summary>Status<MarketplaceIcon name="chevron" /></summary>
            <div class="filter-options">
              <label
                v-for="status in termStatuses"
                :key="status"
                class="marketplace-filter-panel__option filter-option"
              >
                <input v-model="selectedStatuses" type="checkbox" :value="status" />
                <span
                  >{{
                    status === 'published'
                      ? 'Published'
                      : status === 'archived'
                        ? 'Archived'
                        : 'Draft'
                  }}<template v-if="collectionContext">
                    ({{ collectionPage?.status_counts[status] ?? 0 }})</template
                  ></span
                >
              </label>
              <p v-if="!termStatuses.length" class="filter-empty">No statuses available</p>
            </div>
          </details>
          <details v-if="collectionContext" class="marketplace-filter-panel__group" open>
            <summary>Origin<MarketplaceIcon name="chevron" /></summary>
            <div class="filter-options">
              <label
                v-for="origin in ['local', 'imported']"
                :key="origin"
                class="marketplace-filter-panel__option filter-option"
              >
                <input v-model="selectedOrigins" type="checkbox" :value="origin" />
                <span
                  >{{ origin === 'local' ? 'Local' : 'Imported' }} ({{
                    collectionPage?.origin_counts[origin] ?? 0
                  }})</span
                >
              </label>
            </div>
          </details>
          <details v-if="collectionContext" class="marketplace-filter-panel__group" open>
            <summary>Used in other collections<MarketplaceIcon name="chevron" /></summary>
            <div class="filter-options">
              <label
                v-for="used in ['true', 'false']"
                :key="used"
                class="marketplace-filter-panel__option filter-option"
              >
                <input v-model="selectedUsage" type="checkbox" :value="used" />
                <span
                  >{{ used === 'true' ? 'Imported into others' : 'Not imported' }} ({{
                    collectionPage?.used_in_counts?.[used === 'true' ? 'used' : 'unused'] ?? 0
                  }})</span
                >
              </label>
            </div>
          </details>
          <AppSelect
            id="glossary-term-owner"
            v-model="selectedOwnerId"
            label="Business owner"
            placeholder="Search owners..."
            search-placeholder="Search owners..."
            :options="ownerOptions"
            :searchable="true"
            size="compact"
          />
          <AppSelect
            id="glossary-term-sort"
            v-model="sortOrder"
            label="Sort by"
            :options="sortOptions"
            size="compact"
          />
          <template #footer
            ><p v-if="!termsLoading && !termsError">
              {{ matchingTotal }} {{ collectionContext ? 'records' : 'terms' }} in this
              {{ collectionContext ? 'Collection' : 'glossary' }}
            </p></template
          >
        </MarketplaceFilterPanel>
        <div class="glossary-terms-main">
          <div class="glossary-terms-card">
            <VocabularyGuidedEmptyState
              v-if="showGuidedEmptyState"
              :collection-context="collectionContext"
              title-id="glossary-terms-title"
            >
              <template #actions>
                <div class="glossary-terms-heading__actions" data-action-scope="collection">
                  <GlossaryTermsActions
                    :key="glossary.id"
                    :collection-context="collectionContext"
                    :can-create="canCreateBusinessTerm"
                    :can-manage="canEdit"
                    :exporting="exportingExcel"
                    @create="emit('createBusinessTerm', glossary.id)"
                    @ai="aiBusinessTermsOpen = true"
                    @taxonomy="taxonomyImportOpen = true"
                    @excel="excelImportOpen = true"
                    @export="exportExcel"
                  />
                </div>
              </template>
            </VocabularyGuidedEmptyState>
            <div v-else class="glossary-terms-heading" data-action-scope="collection">
              <div>
                <h2 id="glossary-terms-title" tabindex="-1">
                  {{ collectionContext ? 'Objects & attributes' : 'Business terms' }}
                  <span>({{ collectionContext ? matchingTotal : terms.length }})</span>
                </h2>
                <p>
                  {{
                    collectionContext
                      ? 'Browse objects and attributes in this Collection. Select an item to view its details.'
                      : 'Browse all business terms in this glossary. Select a term to view its details.'
                  }}
                </p>
              </div>
              <div class="glossary-terms-heading__actions">
                <GlossaryTermsActions
                  :key="glossary.id"
                  :collection-context="collectionContext"
                  :can-create="canCreateBusinessTerm"
                  :can-manage="canEdit"
                  :exporting="exportingExcel"
                  @create="emit('createBusinessTerm', glossary.id)"
                  @ai="aiBusinessTermsOpen = true"
                  @taxonomy="taxonomyImportOpen = true"
                  @excel="excelImportOpen = true"
                  @export="exportExcel"
                />
              </div>
            </div>

            <p v-if="!showGuidedEmptyState" class="glossary-terms-links">
              <a :href="`#glossary/${glossary.id}/relationships`">Relationship overview</a>
            </p>
            <MarketplaceLoadingRows
              v-if="termsLoading"
              :label="
                collectionContext
                  ? 'Loading objects, attributes, origins and Collection usage...'
                  : 'Loading business terms...'
              "
              compact
            />
            <div v-else-if="termsError" class="glossary-terms-empty glossary-terms-empty--error">
              <p role="alert">{{ termsError }}</p>
              <button
                class="secondary-button"
                type="button"
                @click="loadBusinessTerms(glossary.id)"
              >
                Retry
              </button>
            </div>
            <template v-else-if="!showGuidedEmptyState">
              <div v-if="matchingTerms.length" class="glossary-table-scroll">
                <MarketplaceTableSurface label="Business terms table" compact>
                  <caption class="sr-only">
                    Business terms in
                    {{
                      glossary.name
                    }}
                    with their definitions, statuses, and owners.
                  </caption>
                  <thead>
                    <tr>
                      <th scope="col">{{ collectionContext ? 'Name' : 'Term' }}</th>
                      <th v-if="collectionContext" scope="col">Type</th>
                      <th scope="col">Definition</th>
                      <th scope="col">Status</th>
                      <th v-if="collectionContext" scope="col">Origin</th>
                      <th v-if="collectionContext" scope="col">Used in</th>
                      <th scope="col">Owner</th>
                      <th scope="col" class="term-action-heading">
                        <span class="sr-only">Open term</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="term in pageTerms" :key="term.id">
                      <td class="term-name">
                        <a
                          :href="`#business-terms/${term.id}`"
                          @click.prevent="emit('openBusinessTerm', term.id)"
                          >{{ term.name }}</a
                        >
                      </td>
                      <td v-if="collectionContext" class="term-kind">
                        {{
                          term.kind === 'business_object' ? 'Business object' : 'Business attribute'
                        }}
                      </td>
                      <td>
                        <p class="term-definition" :title="term.definition">
                          {{ term.definition }}
                        </p>
                      </td>
                      <td><BusinessTermStatusBadge :status="term.status" /></td>
                      <td v-if="collectionContext"><BusinessOriginBadge :term="term" /></td>
                      <td v-if="collectionContext"><BusinessUsageBadge :term="term" /></td>
                      <td>
                        <div v-if="userNames.has(term.business_term_owner_id)" class="term-owner">
                          <UserLink
                            :user-id="term.business_term_owner_id"
                            :display-name="userNames.get(term.business_term_owner_id) as string"
                            show-avatar
                          />
                        </div>
                      </td>
                      <td class="term-action">
                        <a
                          :href="`#business-terms/${term.id}`"
                          :aria-label="`Open ${term.name}`"
                          @click.prevent="emit('openBusinessTerm', term.id)"
                          ><MarketplaceIcon name="arrow"
                        /></a>
                      </td>
                    </tr>
                  </tbody>
                </MarketplaceTableSurface>
              </div>
              <div v-else class="glossary-terms-empty">
                <h3>No matching business terms found</h3>
                <p>
                  Try another search term, choose a different letter or remove one of the filters.
                </p>
                <button class="secondary-button" type="button" @click="clearFilters">
                  Clear all
                </button>
                <button class="text-action" type="button" @click="clearFilters">
                  Show all terms
                </button>
              </div>
              <nav class="alphabet-navigation" aria-label="Browse business terms by first letter">
                <button
                  type="button"
                  :aria-pressed="selectedLetter === null"
                  @click="selectedLetter = null"
                >
                  All
                </button>
                <button
                  v-for="letter in alphabet"
                  :key="letter"
                  type="button"
                  :aria-label="`Filter terms by ${letter}`"
                  :aria-pressed="selectedLetter === letter"
                  :disabled="!availableLetters.has(letter) && selectedLetter !== letter"
                  @click="selectedLetter = letter"
                >
                  {{ letter }}
                </button>
              </nav>
              <footer class="glossary-results-footer">
                <p aria-live="polite">
                  Showing {{ resultStart }}–{{ resultEnd }} of {{ matchingTotal }}
                  {{ matchingTotal === 1 ? 'term' : 'terms' }}
                </p>
                <nav v-if="pageCount > 1" class="term-pagination" aria-label="Business term pages">
                  <button
                    type="button"
                    aria-label="Previous page"
                    :disabled="currentPage === 1"
                    @click="changePage(currentPage - 1)"
                  >
                    <MarketplaceIcon class="pagination-previous" name="chevron" />
                  </button>
                  <template v-for="(item, index) in paginationItems" :key="`${item}-${index}`">
                    <span v-if="item === 'ellipsis'" class="pagination-ellipsis" aria-hidden="true"
                      >…</span
                    >
                    <button
                      v-else
                      type="button"
                      :aria-label="`Page ${item}`"
                      :aria-current="currentPage === item ? 'page' : undefined"
                      @click="changePage(item)"
                    >
                      {{ item }}
                    </button>
                  </template>
                  <button
                    type="button"
                    aria-label="Next page"
                    :disabled="currentPage === pageCount"
                    @click="changePage(currentPage + 1)"
                  >
                    <MarketplaceIcon class="pagination-next" name="chevron" />
                  </button>
                </nav>
              </footer>
            </template>
          </div>

          <div class="glossary-context-rail">
            <section class="glossary-about-panel" aria-label="Ownership">
              <h2>Ownership</h2>
              <UserLink v-if="owner" :user-id="owner.id" :display-name="ownerName" />
              <p v-else>Owner information is unavailable.</p>
            </section>
            <TagsCard
              :entity-id="glossary.id"
              entity-type="glossary"
              :entity-name="glossary.name"
            />
          </div>
        </div>
      </MarketplaceDetailLayout>

      <GlossaryRelationshipTypesPanel
        v-else-if="activeTab === 'relationships'"
        :glossary="glossary"
        :current-user="currentUser"
      />

      <GlossaryGraphPanel v-else-if="activeTab === 'graph'" :glossary-id="glossaryId" />

      <div
        v-else-if="activeTab === 'ai-mapper'"
        id="glossary-ai-mapper-panel"
        role="tabpanel"
        aria-labelledby="glossary-ai-mapper-tab"
        tabindex="0"
      >
        <AiMapperPanel
          :owner-id="glossaryId"
          :collection-context="collectionContext"
          :can-manage="canEdit && !!currentUser && !currentUser.is_disabled"
          :can-read="canReadContributions && !!currentUser && !currentUser.is_disabled"
        />
      </div>
      <section
        v-else
        id="glossary-about-panel"
        class="glossary-about-panel glossary-about-panel--standalone"
        role="tabpanel"
        tabindex="0"
        aria-labelledby="glossary-about-tab"
      >
        <h2>About this glossary</h2>
        <p>
          {{ glossary.description || 'No description has been provided for this glossary yet.' }}
        </p>
      </section>
    </div>
    <VirtualReferenceDialog
      v-if="referenceImportOpen && glossary"
      :key="glossary.id"
      :glossary="glossary"
      :domain-name="domain?.name"
      @close="referenceImportOpen = false"
      @collection-imported="collectionImported" />
    <TaxonomyImportDialog
      v-if="taxonomyImportOpen && glossary"
      :glossary-id="glossary.id"
      @cancel="taxonomyImportOpen = false"
      @completed="onTaxonomyImported" />
    <GlossaryExcelImportWizard
      v-if="excelImportOpen && glossary"
      :glossary-id="glossary.id"
      :glossary-name="glossary.name"
      @close="excelImportOpen = false"
      @completed="onExcelImported" />
    <AiBulkBusinessTermsDialog
      v-if="aiBusinessTermsOpen && glossary"
      :glossary-id="glossary.id"
      :collection-context="collectionContext"
      @cancel="aiBusinessTermsOpen = false"
      @completed="loadBusinessTerms(glossary.id)"
      @view="viewGlossaryAfterAiCreation" />
    <ReportIssueDialog
      v-if="reportOpen && glossary"
      :key="glossary.id"
      :subject="{ subject_type: 'glossary', subject_id: glossary.id, role: 'PRIMARY' }"
      :subject-name="glossary.name"
      :domain-id="glossary.domain_id"
      :domain-name="domain?.name"
      @close="reportOpen = false"
      @reported="issueReported" />
    <IssueReportConfirmation
      v-if="issueConfirmation"
      :reference="issueConfirmation.reference"
      :domain-name="issueConfirmation.data_domain.name"
      @dismiss="issueConfirmation = null"
  /></MarketplacePage>
</template>

<style scoped>
/* The mapper tab uses the Glossary accent while keeping shared tab geometry. */
.glossary-ai-mapper-icon {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  color: var(--entity-glossary-color);
}
.glossary-context-rail {
  display: grid;
  min-width: 0;
  gap: var(--space-4);
}
.glossary-context-rail h2 {
  margin: 0 0 var(--space-3);
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-semibold);
}
.glossary-terms-links {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-4);
  margin: 0 0 var(--space-4);
  font-size: var(--font-size-small);
}
.glossary-detail-page {
  min-width: 0;
  padding-bottom: var(--space-9);
}
.glossary-detail-hero {
  border-bottom: var(--border-width) solid var(--hero-border);
}
.glossary-detail-hero :deep(.marketplace-page-header) {
  margin-bottom: 0;
}
.glossary-detail-page :deep(.glossary-detail-hero--collection .domains-hero__description) {
  /* Keep Collection identity compact; the About section retains the complete description. */
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}
.glossary-detail-hero__copy {
  display: flex;
  align-items: center;
  gap: var(--space-5);
  margin-block: var(--space-5);
  color: var(--hero-heading);
}
.glossary-detail-hero__text {
  min-width: 0;
  flex: 1;
  max-width: 44rem;
}
.glossary-detail-hero__text h1 {
  margin: 0 0 var(--space-2);
  color: var(--hero-heading);
}
.glossary-detail-hero__text p {
  margin: 0;
  color: var(--hero-text);
}
.glossary-detail-hero__text .glossary-detail-hero__eyebrow {
  margin-bottom: var(--space-1);
  font-weight: 500;
}
.glossary-detail-hero__side {
  display: flex;
  margin-left: auto;
  align-items: center;
  gap: var(--space-5);
}
.glossary-detail-hero__side :deep(.marketplace-brand-statement) {
  color: var(--hero-brand);
}
.glossary-detail-hero__side :deep(button) {
  background: var(--bg-surface);
  color: var(--fg-primary);
}

.glossary-detail-terms-layout {
  padding-top: 0;
}
.glossary-terms-main {
  /* Ownership and tags follow the catalogue, independent of the filter rail's height. */
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--layout-column-gap);
}
.glossary-terms-card,
.glossary-about-panel {
  min-width: 0;
  padding: var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.glossary-terms-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-4);
  margin-bottom: var(--space-4);
}
.glossary-terms-heading__actions {
  display: flex;
  flex-shrink: 0;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.glossary-terms-heading__actions :deep(.actions-dropdown) {
  width: max-content;
}
.taxonomy-import-notice {
  margin: 0 0 var(--space-4);
  padding: var(--space-3) var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  color: var(--fg-primary);
  font-size: var(--font-size-small);
}
.glossary-terms-heading h2,
.glossary-about-panel h2 {
  margin: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
  line-height: var(--line-height-heading);
  font-weight: var(--font-weight-card-title);
}
.glossary-terms-heading h2 span {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  font-weight: 500;
}
.glossary-terms-heading p {
  margin-top: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.glossary-table-scroll {
  /* Keep screen-reader table labels inside this scroll region at tablet widths. */
  position: relative;
  min-width: 0;
  overflow-x: auto;
}
.term-name {
  min-width: 150px;
  color: var(--link-hover);
  font-size: var(--font-size-caption);
  font-weight: 600;
}
.term-name a {
  color: inherit;
  text-decoration: none;
}
.term-name a:hover {
  text-decoration: underline;
}
.term-definition {
  display: -webkit-box;
  max-width: 34rem;
  overflow: hidden;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: 1.45;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 1;
}
.term-owner {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  white-space: nowrap;
}
.term-action-heading,
.term-action {
  /* Reserve the complete open-term target and both cell gutters. */
  width: calc(var(--space-6) + 2 * var(--space-4));
  text-align: right;
}
.term-action a {
  display: inline-grid;
  width: 32px;
  height: 32px;
  place-items: center;
  border-radius: var(--radius-sm);
  color: var(--link-color);
}
.term-action a:hover {
  background: var(--bg-subtle);
}
.term-action :deep(.icon) {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
@media (min-width: 721px) {
  /* Entity context follows the results instead of mixing ownership into list refinement. */
  .glossary-context-rail {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
.text-action {
  padding: var(--space-1);
  border: 0;
  background: transparent;
  color: var(--link-color);
  font: inherit;
  font-size: var(--font-size-caption);
  font-weight: 600;
  cursor: pointer;
}
.filter-options {
  display: grid;
  gap: var(--space-2);
  padding: 0;
}
.filter-option {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  cursor: pointer;
}
.filter-option input {
  width: 16px;
  height: 16px;
  accent-color: var(--link-color);
}
.filter-empty {
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.alphabet-navigation {
  display: flex;
  flex-wrap: nowrap;
  gap: 2px;
  overflow-x: auto;
  padding-top: var(--space-4);
  border-top: 1px solid var(--border-subtle);
}
.alphabet-navigation button {
  display: grid;
  width: 30px;
  height: 30px;
  flex: 0 0 30px;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: 50%;
  background: transparent;
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  cursor: pointer;
}
.alphabet-navigation button:first-child {
  width: auto;
  flex-basis: auto;
  padding-inline: var(--space-2);
  border-radius: var(--radius-pill);
}
.alphabet-navigation button:hover:not(:disabled) {
  background: var(--bg-subtle);
}
.alphabet-navigation button[aria-pressed='true'],
.alphabet-navigation button[aria-pressed='true']:hover:not(:disabled) {
  /* The selected letter uses the filled-action pair in either theme. */
  background: var(--action-bg);
  color: var(--action-text);
}
.alphabet-navigation button:disabled {
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  opacity: var(--disabled-opacity);
  cursor: not-allowed;
}
.glossary-results-footer {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding-top: var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.term-pagination {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.term-pagination button {
  display: grid;
  place-items: center;
  flex-shrink: 0;
  width: var(--space-6);
  height: var(--space-6);
  min-height: var(--space-6);
  padding: 0;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  line-height: 1;
  cursor: pointer;
}
.term-pagination button[aria-current='page'] {
  border-color: var(--link-color);
  background: var(--bg-subtle);
  color: var(--link-color);
  font-weight: var(--font-weight-semibold);
}
.term-pagination :deep(.icon) {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.pagination-previous {
  transform: rotate(90deg);
}
.pagination-next {
  transform: rotate(-90deg);
}
.pagination-ellipsis {
  padding-inline: var(--space-1);
}
.term-pagination button:disabled {
  color: var(--fg-secondary);
  cursor: not-allowed;
}
.glossary-terms-empty {
  display: grid;
  justify-items: start;
  gap: var(--space-2);
  padding-block: var(--space-5);
}
.glossary-terms-empty h3 {
  color: var(--fg-primary);
  font-size: var(--font-size-control);
}
.glossary-terms-empty p,
.glossary-about-panel p {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: 1.6;
  white-space: pre-wrap;
}
.glossary-about-panel--standalone {
  margin-top: var(--space-5);
}
.glossary-about-panel p {
  margin-top: var(--space-3);
}
.glossary-detail-state {
  display: flex;
  min-height: 12rem;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-secondary);
  text-align: center;
}
.glossary-detail-state--error [role='alert'] {
  color: var(--status-danger);
}
.secondary-button {
  min-height: 40px;
  padding: var(--space-2) var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: 600;
  cursor: pointer;
}
.secondary-button:hover {
  border-color: var(--border-hover);
  background: var(--bg-hover);
}

@media (max-width: 900px) {
  /* When the rail stacks above an empty inventory, its creation menu opens into the page. */
  .guided-empty-state .glossary-terms-heading__actions :deep(.actions-dropdown) {
    right: auto;
    left: 0;
  }
}
@media (max-width: 720px) {
  .glossary-detail-hero__copy {
    margin-block: var(--space-4);
  }
  .glossary-detail-hero__side :deep(.marketplace-brand-statement) {
    display: none;
  }
  .glossary-detail-page {
    padding-bottom: var(--space-7);
  }

  .glossary-detail-terms-layout {
    padding-top: var(--space-4);
  }
  .glossary-terms-card,
  .glossary-about-panel {
    padding: var(--space-4);
  }
  .glossary-terms-heading {
    align-items: stretch;
    flex-direction: column;
  }
  .glossary-terms-heading__actions {
    flex-direction: column;
  }
  .glossary-terms-heading__actions :deep(.actions-dropdown) {
    min-width: 0;
    max-width: 100%;
  }
  .glossary-table-scroll {
    overflow: visible;
  }
  .glossary-table-scroll :deep(table),
  .glossary-table-scroll :deep(thead),
  .glossary-table-scroll :deep(tbody),
  .glossary-table-scroll :deep(tr),
  .glossary-table-scroll :deep(td) {
    display: block;
    width: 100%;
  }
  .glossary-table-scroll :deep(table) {
    min-width: 0;
  }
  .glossary-table-scroll :deep(thead) {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }
  .glossary-table-scroll :deep(tr) {
    position: relative;
    padding: var(--space-3) var(--space-4);
    border-bottom: 1px solid var(--border-subtle);
  }
  .glossary-table-scroll :deep(td) {
    padding: 2px 0;
    border: 0;
  }
  .term-name {
    padding-right: 36px !important;
    font-size: var(--font-size-control);
  }
  .term-definition {
    max-width: none;
    -webkit-line-clamp: 2;
  }
  .term-action {
    position: absolute;
    top: var(--space-3);
    right: var(--space-3);
    width: 32px !important;
  }
  .term-owner {
    min-height: 28px;
  }
  .alphabet-navigation {
    padding-top: var(--space-3);
  }
}
</style>

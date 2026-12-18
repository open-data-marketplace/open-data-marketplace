<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import MarketplacePage from '../shared/MarketplacePage.vue';
import { lazyComponent } from '../shared/lazyComponent';
import { getUseCaseExplorer } from '../../services/dataExplorer';
import { branding } from '../../services/branding';
import EntityIcon from '../shared/EntityIcon.vue';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import MarketplaceActionsMenu from '../shared/MarketplaceActionsMenu.vue';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import CommentsSection from '../comments/CommentsSection.vue';
import TagsCard from '../tags/TagsCard.vue';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { FileText, Flag, Leaf, Link } from '@lucide/vue';
import type { User } from '../../services/auth';
import { anonymousVisitor } from '../../services/accessState';
import ReportIssueDialog from '../data_issues/ReportIssueDialog.vue';
import IssueReportConfirmation from '../data_issues/IssueReportConfirmation.vue';
import type { IssueDetail } from '../../services/dataIssues';
import {
  getUseCase,
  useCaseStatusLabels,
  useCaseTypeLabels,
  type UseCaseDetailResponse,
} from '../../services/useCases';
import UserLink from '../shared/UserLink.vue';
import AppBreadcrumb from '../shared/AppBreadcrumb.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import UseCaseActivities from './UseCaseActivities.vue';
import UseCaseDataUseContracts from './UseCaseDataUseContracts.vue';
import UseCaseContractDataProducts from './UseCaseContractDataProducts.vue';
import BusinessValueCard from './BusinessValueCard.vue';
import UseCaseStrategyPanel from './UseCaseStrategyPanel.vue';
import { formatDate, userName } from '../../utils/presentation';

const props = defineProps<{ useCaseId: number; currentUser?: User; routeQuery?: string }>();
const DataExplorer = lazyComponent(() => import('../explorer/DataExplorer.vue'));
const emit = defineEmits<{ navigate: [route: string] }>();
const useCase = ref<UseCaseDetailResponse | null>(null);
const loading = ref(true);
const error = ref('');
// Issue intake follows the same signed-in reporting policy as Data Products.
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
  // Confirm only the saved issue reference and the server's triage destination.
  reportOpen.value = false;
  issueConfirmation.value = issue;
}
const activeSection = ref('uc-overview-heading');
const shareableSections = ['uc-activities-heading', 'uc-explorer-heading'];
const sections = [
  { id: 'uc-overview-heading', label: 'Overview' },
  { id: 'uc-activities-heading', label: 'Activities' },
  { id: 'uc-contracts-heading', label: 'Data use contracts' },
  { id: 'uc-products-heading', label: 'Data products' },
  { id: 'uc-explorer-heading', label: 'Data Explorer' },
];
function routeSection() {
  // Activities and the Data Explorer have shareable tab URLs.
  if (
    props.routeQuery === undefined &&
    window.location.hash.split('?')[0] !== `#use-cases/${props.useCaseId}`
  )
    return 'uc-overview-heading';
  const tab = new URLSearchParams(props.routeQuery ?? window.location.hash.split('?')[1] ?? '').get(
    'tab',
  );
  if (tab === 'activities') return 'uc-activities-heading';
  if (tab === 'explorer') return 'uc-explorer-heading';
  return 'uc-overview-heading';
}
function selectSection(section: string) {
  // Public readers can browse Activities and the Data Explorer through shareable tabs.
  activeSection.value = section;
  const path = window.location.hash.slice(1).split('?')[0] || `use-cases/${props.useCaseId}`;
  const query = new URLSearchParams(window.location.hash.split('?')[1] ?? '');
  if (section === 'uc-explorer-heading') query.set('tab', 'explorer');
  else if (section === 'uc-activities-heading') query.set('tab', 'activities');
  else if (['explorer', 'activities'].includes(query.get('tab') ?? '')) query.delete('tab');
  else return;
  window.location.hash = `${path}${query.size ? `?${query}` : ''}`;
}
watch(
  () => props.routeQuery,
  () => {
    // History changes replace the selected section without refetching the Use Case's details.
    const section = routeSection();
    if (shareableSections.includes(section) || shareableSections.includes(activeSection.value))
      activeSection.value = section;
  },
);
let requestId = 0;
async function loadUseCase() {
  // A new Use Case opens with its own report state and section selection.
  reportOpen.value = false;
  issueConfirmation.value = null;
  const current = ++requestId;
  loading.value = true;
  error.value = '';
  useCase.value = null;
  activeSection.value = routeSection();
  try {
    const response = await getUseCase(props.useCaseId);
    if (current === requestId) useCase.value = response;
  } catch (caught) {
    if (current === requestId)
      error.value = caught instanceof Error ? caught.message : 'Unable to load use case.';
  } finally {
    if (current === requestId) loading.value = false;
  }
}
watch(
  [() => props.useCaseId, () => props.currentUser?.id, () => props.currentUser?.role],
  loadUseCase,
  { immediate: true },
);
onBeforeUnmount(() => {
  requestId++;
});
// Reporting follows Quality & remediation even when this record belongs to another subject group.
const issueContributions = useContributionAccess(
  'data_issue',
  () => ({ domainId: useCase.value?.domain_id }),
  'create',
  () => !!useCase.value,
);

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() =>
  sections.map((item) => ({
    id: item.id,
    label: item.label,
    controlId: `${item.id}-tab`,
    panelId: `${item.id}-panel`,
  })),
);
</script>

<template>
  <section class="use-case-detail" :class="{ container: !useCase }" :aria-busy="loading">
    <AppBreadcrumb
      v-if="!useCase"
      :items="[
        { label: 'Home', href: '#discover' },
        { label: 'Use cases', href: '#use-cases' },
        { label: 'Use case' },
      ]"
    />
    <p v-if="loading" class="uc-inline-state" role="status">Loading use case...</p>
    <div v-else-if="error" class="uc-inline-state">
      <h1 class="page-header__title">Use case unavailable</h1>
      <p role="alert">
        {{ error }}
      </p>
      <button class="button button-secondary" type="button" @click="loadUseCase">
        Retry use case
      </button>
      <a href="#use-cases">Back to use cases</a>
    </div>
    <MarketplacePage
      v-else-if="useCase"
      hero-family="use-case"
      title-id="use-case-detail-title"
      :breadcrumbs="[
        { label: 'Home', href: '#discover' },
        { label: 'Use cases', href: '#use-cases' },
        { label: useCase.name },
      ]"
      ><template #header
        ><MarketplacePageHeader
          hero-family="use-case"
          class="use-case-detail__hero"
          embedded
          variant="banner"
          eyebrow="Use case"
          with-leading
          :show-brand-statement="false"
        >
          <template #leading>
            <EntityIcon class="entity-hero-icon" entity-type="use_case" size="xl" variant="soft" />
          </template>
          <template #title>
            <h1 id="use-case-detail-title" class="page-header__title">{{ useCase.name }}</h1>
          </template>
          <template #description>
            <p class="use-case-detail__description">{{ useCase.description }}</p>
          </template>
          <template #metadata>
            <div class="use-case-detail__tags">
              <MarketplaceStatusBadge :label="useCase.domain.name" tone="info" />
              <MarketplaceStatusBadge :label="useCaseTypeLabels[useCase.type]" />
            </div>
          </template>
          <template #action
            ><div class="use-case-detail__actions">
              <MarketplaceActionsMenu :key="useCase.id" label="Use case actions">
                <button
                  class="action-item"
                  role="menuitem"
                  type="button"
                  @click="emit('navigate', `data-use-contracts/request?useCaseId=${useCase.id}`)"
                >
                  <MarketplaceIcon name="lock" /><span>Create Data Use Contract</span>
                </button>
                <button
                  v-if="canReport"
                  class="action-item"
                  role="menuitem"
                  type="button"
                  data-testid="report-use-case-issue"
                  @click="reportOpen = true"
                >
                  <Flag aria-hidden="true" /><span>Report an issue</span>
                </button>
              </MarketplaceActionsMenu>
              <p class="use-case-detail__updated">
                <MarketplaceIcon name="calendar" />Last updated
                <time :datetime="useCase.updated_at">{{ formatDate(useCase.updated_at) }}</time>
              </p>
            </div>
          </template>
        </MarketplacePageHeader></template
      >
      <template #navigation
        ><div class="use-case-detail__navigation">
          <MarketplacePageNavigation
            scope="page"
            class="use-case-detail__sections"
            aria-label="Use case sections"
            :items="pageNavigationItems"
            :active-id="activeSection"
            mode="tabs"
            @select="(id) => selectSection(id as Parameters<typeof selectSection>[0])"
          /></div
      ></template>
      <MarketplaceDetailLayout
        v-if="activeSection !== 'uc-explorer-heading'"
        :sidebar="activeSection === 'uc-overview-heading' ? 'expanded' : 'none'"
        :id="`${activeSection}-panel`"
        class="use-case-detail__grid"
        :class="{ 'use-case-detail__grid--focused': activeSection !== 'uc-overview-heading' }"
        role="tabpanel"
        :aria-labelledby="`${activeSection}-tab`"
        tabindex="0"
      >
        <UseCaseActivities
          v-if="activeSection === 'uc-activities-heading'"
          :key="useCase.id"
          :use-case="useCase"
        />
        <div v-show="activeSection !== 'uc-activities-heading'" class="use-case-detail__main">
          <section
            v-show="activeSection === 'uc-overview-heading'"
            class="uc-card"
            aria-labelledby="uc-overview-heading"
          >
            <header class="uc-section-header">
              <FileText aria-hidden="true" />
              <h2 id="uc-overview-heading" tabindex="-1">Key information</h2>
            </header>
            <dl class="use-case-detail__key-grid">
              <div>
                <dt>Owner</dt>
                <dd class="uc-person">
                  <UserLink
                    :user-id="useCase.owner.id"
                    :display-name="userName(useCase.owner)"
                    show-avatar
                  />
                  <small>Use Case Owner</small>
                </dd>
              </div>
              <div>
                <dt>Domain</dt>
                <dd>
                  <a :href="`#domains/${useCase.domain.id}`">{{ useCase.domain.name }}</a>
                  <small class="uc-clamp" tabindex="0" :title="useCase.domain.description">{{
                    useCase.domain.description
                  }}</small>
                </dd>
              </div>
              <div>
                <dt>Status</dt>
                <dd>
                  <MarketplaceStatusBadge
                    :label="useCaseStatusLabels[useCase.status]"
                    :tone="
                      useCase.status === 'active'
                        ? 'success'
                        : useCase.status === 'proposed'
                          ? 'warning'
                          : 'neutral'
                    "
                  />
                </dd>
              </div>
              <div class="use-case-detail__objective">
                <dt>Business objective</dt>
                <dd>{{ useCase.business_objective }}</dd>
              </div>
            </dl>
          </section>
          <UseCaseStrategyPanel
            v-show="activeSection === 'uc-overview-heading'"
            :use-case="useCase"
          />
          <UseCaseDataUseContracts
            v-show="activeSection !== 'uc-products-heading'"
            :use-case-id="useCase.id"
            :is-admin="currentUser?.role === 'admin'"
            @navigate="emit('navigate', $event)"
          />
          <UseCaseContractDataProducts
            v-show="activeSection !== 'uc-contracts-heading'"
            :use-case-id="useCase.id"
          />
          <CommentsSection
            v-if="activeSection === 'uc-overview-heading'"
            entity-type="use_case"
            :entity-id="useCase.id"
          />
        </div>
        <aside v-show="activeSection === 'uc-overview-heading'" class="use-case-detail__side">
          <TagsCard :entity-id="useCase.id" entity-type="use_case" :entity-name="useCase.name" />
          <BusinessValueCard :use-case-id="useCase.id" />
          <section class="uc-card" aria-labelledby="uc-related-heading">
            <header class="uc-section-header">
              <Link aria-hidden="true" />
              <h2 id="uc-related-heading">Related information</h2>
            </header>
            <details class="use-case-detail__terms">
              <summary>
                <span>Business terms</span><strong>{{ useCase.business_terms.length }}</strong>
              </summary>
              <ul v-if="useCase.business_terms.length">
                <li v-for="term in useCase.business_terms" :key="term.id">
                  <a :href="`#business-terms/${term.id}`">{{ term.name }}</a>
                </li>
              </ul>
              <p v-else>No readable business terms linked.</p>
            </details>
          </section>
          <section class="use-case-detail__value" aria-labelledby="uc-value-heading">
            <Leaf aria-hidden="true" />
            <h2 id="uc-value-heading">More value with trusted data</h2>
            <p>
              Combine high-quality data products to drive impactful use cases across
              {{ branding.organization_short_name }}.
            </p>
            <a href="#products">Explore data products <span aria-hidden="true">→</span></a>
          </section>
        </aside>
      </MarketplaceDetailLayout>
      <section
        v-else
        id="uc-explorer-heading-panel"
        role="tabpanel"
        aria-labelledby="uc-explorer-heading-tab"
        tabindex="0"
      >
        <DataExplorer :key="useCase.id" :root-id="useCase.id" :adapter="getUseCaseExplorer" />
      </section>
      <ReportIssueDialog
        v-if="reportOpen && useCase"
        :key="useCase.id"
        :subject="{ subject_type: 'use_case', subject_id: useCase.id, role: 'PRIMARY' }"
        :subject-name="useCase.name"
        :domain-id="useCase.domain.id"
        :domain-name="useCase.domain.name"
        @close="reportOpen = false"
        @reported="issueReported" />
      <IssueReportConfirmation
        v-if="issueConfirmation"
        :reference="issueConfirmation.reference"
        :domain-name="issueConfirmation.data_domain.name"
        @dismiss="issueConfirmation = null"
    /></MarketplacePage>
  </section>
</template>

<style scoped>
.use-case-detail {
  padding-bottom: var(--space-9);
}

.use-case-detail__hero h1 {
  overflow-wrap: anywhere;
  margin: 0;
  color: var(--fg-heading);
}
.use-case-detail__description {
  margin: var(--space-2) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  white-space: pre-line;
  overflow-wrap: anywhere;
}
.use-case-detail__tags {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-top: var(--space-4);
}
.use-case-detail__actions {
  display: grid;
  gap: var(--space-2);
  justify-items: end;
  flex: 0 0 auto;
}
.use-case-detail__actions :deep(.marketplace-brand-statement) {
  margin: 0;
  font-size: var(--font-size-card-title);
}
.use-case-detail__actions :deep(.marketplace-brand-statement span) {
  margin-top: var(--space-2);
}
.use-case-detail__updated {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-1);
  margin: 0;
  color: var(--hero-heading);
  font-size: var(--font-size-caption);
}
.use-case-detail__updated :deep(svg) {
  width: var(--space-4);
  height: var(--space-4);
}

.use-case-detail__main,
.use-case-detail__side {
  display: grid;
  min-width: 0;
  gap: var(--layout-card-gap);
}
.use-case-detail__key-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-4);
  margin: 0;
  padding: 0 var(--space-5) var(--space-2);
  font-size: var(--font-size-caption);
}
.use-case-detail__key-grid > div {
  min-width: 0;
}
.use-case-detail__key-grid dt {
  margin-bottom: var(--space-1);
  color: var(--fg-heading);
  font-weight: var(--font-weight-semibold);
}
.use-case-detail__key-grid dd {
  margin: 0;
  color: var(--fg-secondary);
  white-space: pre-line;
  overflow-wrap: anywhere;
}
.use-case-detail__key-grid small {
  display: block;
  margin-top: var(--space-1);
  font-size: var(--font-size-caption);
  color: var(--fg-secondary);
}
.use-case-detail__key-grid small.uc-clamp {
  display: -webkit-box;
}
.use-case-detail__objective {
  grid-column: span 2;
}
.use-case-detail__objective dd {
  /* The business objective is reading text; its field label keeps the compact metadata role. */
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
}
.use-case-detail__terms {
  padding: 0 var(--space-4) var(--space-4);
  font-size: var(--font-size-caption);
}
.use-case-detail__terms summary {
  display: flex;
  justify-content: space-between;
  gap: var(--space-3);
  padding-block: var(--space-3);
  border-top: var(--border-width) solid var(--border-subtle);
  cursor: pointer;
}
.use-case-detail__terms summary::after {
  content: '+';
}
.use-case-detail__terms[open] summary::after {
  content: '-';
}
.use-case-detail__terms strong {
  margin-left: auto;
}
.use-case-detail__terms ul {
  display: grid;
  gap: var(--space-2);
  padding-left: var(--space-4);
}
.use-case-detail__value {
  padding: var(--space-5);
  border-radius: var(--radius-card);
  background: var(--bg-subtle);
  color: var(--link-color);
}
.use-case-detail__value h2 {
  margin: var(--space-2) 0;
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-semibold);
}
.use-case-detail__value p {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.use-case-detail__value a {
  font-size: var(--font-size-caption);
}
@media (max-width: 1100px) {
  .use-case-detail__side {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 720px) {
  .use-case-detail__actions {
    justify-items: start;
  }
  .use-case-detail__key-grid,
  .use-case-detail__side {
    grid-template-columns: minmax(0, 1fr);
  }
  .use-case-detail__objective {
    grid-column: auto;
  }
}
</style>

<style>
.uc-card {
  min-width: 0;
  padding-bottom: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.uc-section-header {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-4) var(--space-4) var(--space-3);
}
.uc-section-header > svg {
  flex: 0 0 var(--space-5);
  width: var(--space-5);
  height: var(--space-5);
  color: var(--fg-secondary);
}
.uc-section-header > div {
  min-width: 0;
}
.uc-section-header h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
  line-height: var(--line-height-heading);
  font-weight: var(--font-weight-semibold);
}
.uc-section-header h2[tabindex] {
  scroll-margin-top: var(--space-5);
}
.uc-section-header p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.uc-section-header > a {
  flex: 0 0 auto;
  margin-left: auto;
  font-size: var(--font-size-caption);
  text-align: right;
}
.uc-section-header .uc-visibility-note {
  font-size: var(--font-size-badge);
}
.uc-related-table {
  margin-inline: var(--space-4);
}
.uc-related-table .marketplace-table {
  /* Compact comparison tables inherit their shared minimum instead of overflowing the named context grid. */
  font-size: var(--font-size-caption);
}
.uc-related-table .marketplace-table th {
  height: auto;
  background: var(--bg-canvas);
  font-size: var(--font-size-badge);
}
.uc-related-table .marketplace-table th,
.uc-related-table .marketplace-table td {
  padding: var(--space-2);
  line-height: var(--line-height-body);
  overflow-wrap: normal;
}
.uc-related-table .marketplace-table td {
  padding-block: var(--space-1);
  font-size: var(--font-size-caption);
}
.uc-related-table .owner-avatar {
  width: var(--space-6);
  height: var(--space-6);
  flex: 0 0 var(--space-6);
  font-size: var(--font-size-badge);
}
.uc-clamp {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  overflow-wrap: anywhere;
}
.uc-person {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.uc-inline-state {
  display: grid;
  justify-items: start;
  gap: var(--space-3);
  padding: var(--space-5);
  color: var(--fg-secondary);
}
.uc-inline-state p,
.uc-inline-state h3 {
  margin: 0;
}
.uc-inline-state h3 {
  color: var(--fg-heading);
  font-size: var(--font-size-small);
}
.uc-card > .metadata-pagination {
  margin-inline: var(--space-4);
}
@media (max-width: 720px) {
  .uc-section-header {
    flex-wrap: wrap;
  }
  .uc-section-header > div {
    flex: 1;
  }
  .uc-section-header > a {
    width: 100%;
  }
}
</style>

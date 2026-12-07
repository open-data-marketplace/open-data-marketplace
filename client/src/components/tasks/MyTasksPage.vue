<script setup lang="ts">
import MarketplacePage from '../shared/MarketplacePage.vue';
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import type { User } from '../../services/auth';
import { getIssueSummary } from '../../services/dataIssues';
import {
  getMyReviewSummary,
  listMyCompletedReviews,
  listMyPendingReviews,
  type DataUseContractCompletedReviewPage,
  type DataUseContractMyPendingReview,
  type DataUseContractPendingReviewPage,
  type PendingReviewOptions,
} from '../../services/dataUseContracts';
import { summarizeMyOwnershipTasks } from '../../services/dataProducts';
import { listDomains, type Domain } from '../../services/domains';
import AppSelect from '../shared/AppSelect.vue';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import taskArtwork from '../../assets/hero-my-tasks-calm.svg?no-inline';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import DataUseContractDecisionDialog from './DataUseContractDecisionDialog.vue';
import CompletedTaskTable from './CompletedTaskTable.vue';
import TaskTable from './TaskTable.vue';
import TaskStatusSummary, { type TaskStatus } from './TaskStatusSummary.vue';
import OwnershipTasks from './OwnershipTasks.vue';
import TaskEmptyState from './TaskEmptyState.vue';
const DataIssuesOverview = defineAsyncComponent(
  () => import('../data_issues/DataIssuesOverview.vue'),
);

const props = defineProps<{ currentUser: User; routeQuery: string }>();
const emit = defineEmits<{
  navigate: [route: string];
  countChange: [count: number | null];
}>();
const result = ref<DataUseContractPendingReviewPage | null>(null);
const completedResult = ref<DataUseContractCompletedReviewPage | null>(null);
const ducSummary = ref<Awaited<ReturnType<typeof getMyReviewSummary>> | null>(null);
const ducCountError = ref('');
const ducCountLoading = ref(true);
const ownershipSummary = ref<{
  open: number;
  completed: number;
} | null>(null);
const ownershipCountError = ref('');
const ownershipCountLoading = ref(true);
const ownershipTasksError = ref('');
const ownershipTasks = ref<InstanceType<typeof OwnershipTasks> | null>(null);
const activeTab = ref<'ownership' | 'duc'>('ownership');
const selectedStatus = ref<Exclude<TaskStatus, 'issues'>>('open');
const selectedQueue = ref<'actions' | 'issues'>('actions');
const issueCount = ref<number | null>(null);
const issueCountLoading = ref(true);
const issueCountError = ref('');
const domains = ref<Domain[]>([]);
const loading = ref(true);
const error = ref('');
const domainError = ref('');
const notice = ref('');
const noticeError = ref(false);
const selection = ref<{
  task: DataUseContractMyPendingReview;
  decision: 'approve' | 'reject';
} | null>(null);
const heading = ref<HTMLHeadingElement | null>(null);
// The combined count is meaningful only when both personal queues report their authoritative totals.
const openActions = computed(() =>
  ownershipSummary.value === null || ducSummary.value === null
    ? null
    : ownershipSummary.value.open + ducSummary.value.pending,
);
const completedActions = computed(() =>
  ownershipSummary.value === null || ducSummary.value === null
    ? null
    : ownershipSummary.value.completed + ducSummary.value.completed_by_me,
);
const ownershipCount = computed(() =>
  ownershipSummary.value === null
    ? null
    : selectedStatus.value === 'open'
      ? ownershipSummary.value.open
      : ownershipSummary.value.completed,
);
const ducCount = computed(() =>
  ducSummary.value === null
    ? null
    : selectedStatus.value === 'open'
      ? ducSummary.value.pending
      : ducSummary.value.completed_by_me,
);
const actionCountsLoading = computed(() => ownershipCountLoading.value || ducCountLoading.value);
watch(
  [openActions, actionCountsLoading],
  ([count, loading]) => {
    if (!loading) emit('countChange', count);
  },
  { immediate: true },
);
const sortOptions = [
  { value: 'oldest', label: 'Oldest first' },
  { value: 'newest', label: 'Newest first' },
  { value: 'needed', label: 'Needed by' },
] as const;
type Sort = (typeof sortOptions)[number]['value'];
const sort = computed<Sort>(
  () =>
    sortOptions.find((option) => option.value === new URLSearchParams(props.routeQuery).get('sort'))
      ?.value ?? 'oldest',
);
function positive(value: string | null): number | null {
  const number = Number(value);
  return /^[1-9]\d*$/.test(value ?? '') && Number.isSafeInteger(number) && number <= 2147483647
    ? number
    : null;
}
const query = computed<PendingReviewOptions>(() => {
  const params = new URLSearchParams(props.routeQuery);
  return {
    search: (params.get('search') ?? '').slice(0, 255),
    domainId: positive(params.get('domain_id')),
    page: positive(params.get('page')) ?? 1,
    pageSize: 5,
    sortBy: sort.value === 'needed' ? 'start_date' : 'submitted_at',
    sortDirection: sort.value === 'newest' ? 'desc' : 'asc',
  };
});
const search = ref(query.value.search);
const filtered = computed(
  () => selectedStatus.value === 'open' && !!(query.value.search || query.value.domainId),
);
const currentResult = computed(() =>
  selectedStatus.value === 'open' ? result.value : completedResult.value,
);
const scope = computed(() => `${props.currentUser.id}:${props.currentUser.role}`);
let rowId = 0;
let countId = 0;
let ownershipCountId = 0;
let issueCountId = 0;
let domainId = 0;
let timer: ReturnType<typeof setTimeout> | undefined;
let decisionTrigger: HTMLElement | null = null;
const message = (caught: unknown) =>
  caught instanceof Error ? caught.message : 'Unable to load your tasks. Please try again.';

async function loadRows() {
  const current = ++rowId;
  const status = selectedStatus.value;
  loading.value = true;
  error.value = '';
  try {
    if (status === 'open') {
      const data = await listMyPendingReviews(query.value);
      if (current !== rowId) return;
      if (data.total && !data.items.length && query.value.page > 1) {
        changeQuery({ page: Math.max(1, data.total_pages) });
        return;
      }
      result.value = data;
      completedResult.value = null;
    } else {
      const data = await listMyCompletedReviews(query.value.page, query.value.pageSize);
      if (current !== rowId) return;
      if (data.total && !data.items.length && query.value.page > 1) {
        changeQuery({ page: Math.max(1, data.total_pages) });
        return;
      }
      completedResult.value = data;
      result.value = null;
    }
  } catch (caught) {
    if (current === rowId) error.value = message(caught);
  } finally {
    if (current === rowId) loading.value = false;
  }
}
async function loadDucCount() {
  const current = ++countId;
  ducCountLoading.value = true;
  ducCountError.value = '';
  try {
    const data = await getMyReviewSummary();
    if (current === countId) ducSummary.value = data;
  } catch (caught) {
    if (current === countId) {
      ducSummary.value = null;
      ducCountError.value = message(caught);
    }
  } finally {
    if (current === countId) ducCountLoading.value = false;
  }
}
async function loadOwnershipCount() {
  const current = ++ownershipCountId;
  ownershipCountLoading.value = true;
  ownershipCountError.value = '';
  try {
    const data = await summarizeMyOwnershipTasks();
    if (current === ownershipCountId) ownershipSummary.value = data;
  } catch (caught) {
    if (current === ownershipCountId) {
      ownershipSummary.value = null;
      ownershipCountError.value = message(caught);
    }
  } finally {
    if (current === ownershipCountId) ownershipCountLoading.value = false;
  }
}
async function loadIssueCount() {
  // The issue card counts only open issues assigned to the signed-in person.
  const current = ++issueCountId;
  issueCountLoading.value = true;
  issueCountError.value = '';
  try {
    const summary = await getIssueSummary({ scope: 'open', owner_id: props.currentUser.id });
    if (current === issueCountId) issueCount.value = summary.total;
  } catch (caught) {
    if (current === issueCountId) {
      issueCount.value = null;
      issueCountError.value = message(caught);
    }
  } finally {
    if (current === issueCountId) issueCountLoading.value = false;
  }
}
function selectSummary(status: TaskStatus) {
  // Task decisions and assigned issues have separate views and independent counts.
  if (status === 'issues') selectedQueue.value = 'issues';
  else {
    selectedQueue.value = 'actions';
    selectedStatus.value = status;
  }
}
async function loadDomains() {
  const current = ++domainId;
  domainError.value = '';
  try {
    const data = await listDomains();
    if (current === domainId) domains.value = data;
  } catch (caught) {
    if (current === domainId) domainError.value = message(caught);
  }
}
watch(
  [() => props.routeQuery, scope],
  () => {
    clearTimeout(timer);
    search.value = query.value.search;
    result.value = null;
    completedResult.value = null;
    if (selectedStatus.value === 'open' || activeTab.value === 'duc') void loadRows();
  },
  { immediate: true },
);
watch(selectedStatus, () => {
  result.value = null;
  completedResult.value = null;
  if (activeTab.value === 'duc') void loadRows();
});
watch(activeTab, () => {
  if (activeTab.value === 'duc' && selectedStatus.value === 'completed') void loadRows();
});
watch(
  scope,
  () => {
    selection.value = null;
    notice.value = '';
    ducSummary.value = null;
    ducCountError.value = '';
    ownershipSummary.value = null;
    ownershipCountError.value = '';
    domains.value = [];
    void loadDucCount();
    void loadOwnershipCount();
    void loadIssueCount();
    void loadDomains();
  },
  { immediate: true },
);
onBeforeUnmount(() => {
  rowId++;
  countId++;
  ownershipCountId++;
  issueCountId++;
  domainId++;
  clearTimeout(timer);
});

function changeQuery(changes: {
  search?: string;
  domainId?: number | null;
  page?: number;
  sort?: Sort;
}) {
  clearTimeout(timer);
  const next = { ...query.value, search: search.value.trim(), sort: sort.value, ...changes };
  const params = new URLSearchParams();
  if (next.search) params.set('search', next.search);
  if (next.domainId) params.set('domain_id', String(next.domainId));
  if (next.page > 1) params.set('page', String(next.page));
  if (next.sort !== 'oldest') params.set('sort', next.sort);
  const value = params.toString();
  if (value === props.routeQuery) void loadRows();
  else emit('navigate', `my-tasks${value ? `?${value}` : ''}`);
}
function updateSearch(value: string) {
  search.value = value.slice(0, 255);
  clearTimeout(timer);
  rowId++;
  loading.value = true;
  timer = setTimeout(() => changeQuery({ page: 1 }), 250);
}
function clearFilters() {
  search.value = '';
  changeQuery({ search: '', domainId: null, page: 1, sort: 'oldest' });
}
function decide(task: DataUseContractMyPendingReview, decision: 'approve' | 'reject') {
  decisionTrigger = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  notice.value = '';
  selection.value = { task, decision };
}
async function cancelDecision() {
  selection.value = null;
  await nextTick();
  if (decisionTrigger?.isConnected) decisionTrigger.focus();
}
async function finished(text: string, conflict = false) {
  selection.value = null;
  notice.value = text;
  noticeError.value = conflict;
  await Promise.all([loadRows(), loadDucCount()]);
  await nextTick();
  heading.value?.focus();
}

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() => [
  {
    id: 'ownership',
    controlId: 'task-tab-ownership',
    label: 'Ownership acknowledgements',
    panelId: 'task-panel-ownership',
    count: ownershipCount.value ?? '—',
    countTone: ownershipCount.value ? ('attention' as const) : ('neutral' as const),
    ariaLabel: `Ownership acknowledgements: ${ownershipCount.value ?? 'count unavailable'} ${selectedStatus.value} actions`,
  },
  {
    id: 'duc',
    controlId: 'task-tab-duc',
    label: 'Data Use Contract approvals',
    panelId: 'task-panel-duc',
    count: ducCount.value ?? '—',
    countTone: ducCount.value ? ('attention' as const) : ('neutral' as const),
    ariaLabel: `Data Use Contract approvals: ${ducCount.value ?? 'count unavailable'} ${selectedStatus.value} actions`,
  },
]);
</script>

<template>
  <MarketplacePage
    as="section"
    class="my-tasks"
    aria-labelledby="my-tasks-title"
    hero-family="data-use-contract"
    background="image"
    title-id="my-tasks-title"
    :image="taskArtwork"
    breadcrumb-route="my-tasks"
    ><template #header
      ><MarketplacePageHeader
        hero-family="data-use-contract"
        embedded
        variant="banner"
        description="Review and action tasks assigned to you in the Marketplace."
        :show-brand-statement="false"
      >
        <template #title>
          <h1 id="my-tasks-title" ref="heading" class="page-header__title" tabindex="-1">
            My tasks
          </h1>
        </template>
      </MarketplacePageHeader></template
    >
    <div class="task-main">
      <p
        v-if="notice"
        :role="noticeError ? 'alert' : 'status'"
        class="task-notice"
        :class="{ 'task-notice--error': noticeError }"
      >
        {{ notice }}
      </p>
      <div class="task-status-summaries" role="group" aria-label="Task status">
        <TaskStatusSummary
          status="open"
          :count="openActions"
          description="Awaiting your action"
          :selected="selectedQueue === 'actions' && selectedStatus === 'open'"
          :loading="actionCountsLoading"
          :unavailable="!!(ownershipCountError || ducCountError)"
          @select="selectSummary"
        />
        <TaskStatusSummary
          status="completed"
          :count="completedActions"
          description="Previously completed by you"
          :selected="selectedQueue === 'actions' && selectedStatus === 'completed'"
          :loading="actionCountsLoading"
          :unavailable="!!(ownershipCountError || ducCountError)"
          @select="selectSummary"
        />
        <TaskStatusSummary
          status="issues"
          :count="issueCount"
          description="Assigned to you"
          :selected="selectedQueue === 'issues'"
          :loading="issueCountLoading"
          :unavailable="!!issueCountError"
          @select="selectSummary"
        />
      </div>
      <p v-if="issueCountError" class="task-error" role="alert">
        Open data issue count couldn't be loaded. {{ issueCountError }}
        <button type="button" class="text-link" @click="loadIssueCount">Retry count</button>
      </p>
      <p v-if="ducCountError" class="task-error" role="alert">
        Data Use Contract approval counts couldn't be loaded. {{ ducCountError }}
        <button type="button" class="text-link" @click="loadDucCount">Retry count</button>
      </p>
      <p v-if="ownershipCountError" class="task-error" role="alert">
        Ownership acknowledgement counts couldn't be loaded. {{ ownershipCountError }}
        <button type="button" class="text-link" @click="loadOwnershipCount">Retry count</button>
      </p>
      <p v-if="ownershipTasksError" class="task-error" role="alert">
        Ownership acknowledgement tasks couldn't be loaded.
        <button type="button" class="text-link" @click="ownershipTasks?.load()">
          Retry ownership tasks
        </button>
      </p>
      <MarketplacePageNavigation
        v-if="selectedQueue === 'actions'"
        scope="page"
        class="task-tabs"
        aria-label="My task categories"
        :items="pageNavigationItems"
        :active-id="activeTab"
        mode="tabs"
        @select="(id) => (activeTab = id as typeof activeTab)"
      />
      <div
        v-if="selectedQueue === 'actions'"
        id="task-panel-ownership"
        role="tabpanel"
        tabindex="0"
        aria-labelledby="task-tab-ownership"
        v-show="activeTab === 'ownership'"
      >
        <OwnershipTasks
          :key="scope"
          ref="ownershipTasks"
          :status="selectedStatus"
          @load-error="ownershipTasksError = $event"
          @task-completed="loadOwnershipCount"
        />
      </div>
      <section
        v-if="selectedQueue === 'actions'"
        id="task-panel-duc"
        class="task-card"
        role="tabpanel"
        tabindex="0"
        aria-labelledby="task-tab-duc"
        v-show="activeTab === 'duc'"
      >
        <header class="task-panel-heading">
          <h2>Data Use Contract approvals</h2>
          <p>
            {{
              selectedStatus === 'open'
                ? 'Review the proposed use and decide on each Data Product assigned to you.'
                : 'Your previously recorded decisions for individual product approvals.'
            }}
          </p>
        </header>
        <div v-if="selectedStatus === 'open'" class="task-toolbar">
          <MarketplaceSearchField
            id="task-search"
            label="Search tasks"
            placeholder="Search by use case, data product or contract ID..."
            :model-value="search"
            compact
            @update:model-value="updateSearch"
          />
          <AppSelect
            id="task-domain"
            mode="tree"
            label="Domain"
            :model-value="query.domainId"
            :options="[
              { value: null, label: 'All domains' },
              ...domains.map((domain) => ({
                value: domain.id,
                label: domain.name,
                parentValue: domain.parent_domain_id,
              })),
            ]"
            label-hidden
            size="compact"
            @update:model-value="changeQuery({ domainId: $event, page: 1 })"
          />
          <AppSelect
            id="task-sort"
            label="Sort tasks"
            :model-value="sort"
            :options="[...sortOptions]"
            label-hidden
            size="compact"
            @update:model-value="changeQuery({ sort: $event, page: 1 })"
          />
          <button class="text-link task-clear" type="button" @click="clearFilters">
            Clear filters
          </button>
        </div>
        <p v-if="domainError && selectedStatus === 'open'" class="task-error" role="alert">
          {{ domainError }}
          <button type="button" class="text-link" @click="loadDomains">Retry domains</button>
        </p>
        <div class="task-results" :aria-busy="loading">
          <p v-if="loading" class="task-state" role="status">
            Loading {{ selectedStatus === 'open' ? 'your tasks' : 'completed actions' }}...
          </p>
          <div v-else-if="error" class="task-state">
            <h2>Tasks couldn't be loaded</h2>
            <p role="alert">{{ error }}</p>
            <button type="button" class="button button-secondary" @click="loadRows">
              Retry tasks
            </button>
          </div>
          <div v-else-if="currentResult && !currentResult.items.length">
            <TaskEmptyState
              :title="
                selectedStatus === 'completed'
                  ? 'No completed actions yet'
                  : filtered
                    ? 'No matching tasks'
                    : undefined
              "
              :description="
                selectedStatus === 'completed'
                  ? 'You have not completed any Data Use Contract approval actions yet.'
                  : filtered
                    ? 'Try another search or clear your filters.'
                    : 'There are no Data Use Contract approvals waiting for your decision.'
              "
            >
              <template #action>
                <button
                  v-if="selectedStatus === 'open' && filtered"
                  type="button"
                  class="text-link"
                  @click="clearFilters"
                >
                  Clear task filters
                </button>
              </template>
            </TaskEmptyState>
          </div>
          <template v-else-if="currentResult">
            <TaskTable
              v-if="selectedStatus === 'open' && result"
              :tasks="result.items"
              :disabled="!!selection"
              @decide="decide"
            />
            <CompletedTaskTable
              v-else-if="selectedStatus === 'completed' && completedResult"
              :tasks="completedResult.items"
            />
            <TechnicalMetadataPagination
              :offset="(currentResult.page - 1) * currentResult.page_size"
              :count="currentResult.items.length"
              :total="currentResult.total"
              :page-size="currentResult.page_size"
              singular="task"
              plural="tasks"
              :loading="loading"
              @page="changeQuery({ page: $event })"
            />
          </template>
        </div>
      </section>
      <section v-if="selectedQueue === 'issues'" aria-label="Open data issues">
        <!-- The shared issue workspace applies the current owner to every list, count and export. -->
        <DataIssuesOverview
          :key="currentUser.id"
          :current-user="currentUser"
          :owner-id="currentUser.id"
          @navigate="emit('navigate', $event)"
        />
      </section>
    </div>
    <DataUseContractDecisionDialog
      v-if="selection"
      :task="selection.task"
      :decision="selection.decision"
      @close="cancelDecision"
      @completed="finished($event)"
      @conflict="finished($event, true)"
  /></MarketplacePage>
</template>

<style scoped>
.my-tasks {
  padding-bottom: var(--space-8);
}
.task-main {
  display: grid;
  /* Keep ownership tables and tabs inside their local scrolling regions. */
  grid-template-columns: minmax(0, 1fr);
  min-width: 0;
  gap: var(--space-4);
  padding-top: var(--layout-section-gap);
}
.task-status-summaries {
  display: grid;
  width: min(100%, 48rem);
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-3);
}
.task-status-summaries > * {
  min-height: var(--space-10);
}
#task-panel-ownership:focus-visible,
#task-panel-duc:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.task-card {
  min-width: 0;
  overflow: hidden;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.task-panel-heading {
  padding: var(--space-4);
}
.task-panel-heading h2 {
  margin: 0;
  font-size: var(--font-size-card-title);
}
.task-panel-heading p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.task-toolbar {
  display: grid;
  grid-template-columns: minmax(200px, 1fr) 150px 140px auto;
  gap: var(--space-3);
  padding: var(--space-3);
  align-items: center;
  border-top: var(--border-width) solid var(--border-subtle);
}
.task-clear {
  white-space: nowrap;
  font-size: var(--font-size-caption);
}
.task-results :deep(.metadata-pagination) {
  padding: var(--space-3);
}
.task-notice {
  margin: 0;
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--status-success-bg);
  color: var(--status-success);
  font-size: var(--font-size-small);
}
.task-notice--error {
  color: var(--status-warning);
  background: var(--status-warning-bg);
}
.task-error {
  padding: var(--space-3);
  margin: 0;
  color: var(--status-danger);
  font-size: var(--font-size-small);
}
@media (max-width: 820px) {
  .task-toolbar {
    grid-template-columns: 1fr 1fr;
  }
  .task-toolbar > :first-child {
    grid-column: 1 / -1;
  }
}
@media (max-width: 640px) {
  .task-status-summaries {
    grid-template-columns: 1fr;
  }
  .task-toolbar {
    grid-template-columns: 1fr;
  }
  .task-toolbar > :first-child {
    grid-column: auto;
  }
}
</style>

<script setup lang="ts">
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import MarketplacePage from '../shared/MarketplacePage.vue';
import { rememberViewRoute, serializeViewFields } from '../../composables/usePersistentViewState';
import EntityIcon from '../shared/EntityIcon.vue';
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import {
  Check,
  Clock,
  FileText,
  Settings,
  XCircle,
  CircleAlert,
  ArrowRight,
  Eye,
} from '@lucide/vue';
import type { User } from '../../services/auth';
import {
  deleteDataUseContract,
  getDataUseContractSummary,
  listDataUseContracts,
  type ContractOverviewOptions,
  type ContractSortField,
  type DataUseContractOverviewItem,
  type DataUseContractOverviewPage,
  type DataUseContractStatus,
  type DataUseContractSummary,
} from '../../services/dataUseContracts';
import MarketplaceIconAction from '../shared/MarketplaceIconAction.vue';
import TagDialogShell from '../tags/TagDialogShell.vue';
import { listDomains, type Domain } from '../../services/domains';
import AppSelect from '../shared/AppSelect.vue';
import DomainFilterDropdown from '../shared/DomainFilterDropdown.vue';
import { domainFilterOptions } from '../data_domain/domainFilterOptions';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import AppBreadcrumb from '../shared/AppBreadcrumb.vue';
import MarketplacePrimaryAction from '../shared/MarketplacePrimaryAction.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import TechnicalMetadataPagination from '../technical_metadata/TechnicalMetadataPagination.vue';
import DataUseContractProductChips from './DataUseContractProductChips.vue';
import {
  dataUseContractStatusLabels as labels,
  dataUseContractStatusTones as tones,
} from './dataUseContractStatuses';

const props = defineProps<{
  mode: 'admin' | 'catalog' | 'my-requests';
  currentUser: User;
  routeQuery: string;
}>();
const emit = defineEmits<{ navigate: [route: string] }>();
const mine = computed(() => props.mode === 'my-requests');
// Every signed-in person can inspect the catalogue; the personal view is only a requester filter.
const allowed = computed(() => props.currentUser.id > 0);
const isAdmin = computed(
  () => props.currentUser.role === 'admin' && !props.currentUser.is_disabled,
);
const pendingDelete = ref<DataUseContractOverviewItem | null>(null);
const deleting = ref(false);
const deleteError = ref('');
const deleteNotice = ref('');
const deleteStatus = ref<HTMLParagraphElement | null>(null);
const title = computed(() => (mine.value ? 'My requests' : 'Data use contracts'));
// Task views are URL-owned so browser history and detail return preserve the chosen queue.
const views = [
  { key: 'all', label: 'All contracts', count: 'total' },
  { key: 'reviews', label: 'My reviews', count: 'my_reviews' },
  { key: 'requests', label: 'My requests', count: 'my_requests' },
  { key: 'approved', label: 'Approved', count: 'approved' },
] as const;
const odcsOptions = [
  { value: 'requested', label: 'Requested' },
  { value: 'under_amendment', label: 'Under amendment' },
  { value: 'awaiting_approval', label: 'Awaiting approval' },
  { value: 'approved', label: 'Approved' },
  { value: 'implemented', label: 'Implemented' },
  { value: 'rejected', label: 'Rejected' },
] as const;
const route = computed(() =>
  mine.value
    ? 'requests'
    : props.mode === 'admin'
      ? 'admin/data-use-contracts'
      : 'data-use-contracts',
);
const statusOptions = Object.entries(labels).map(([value, label]) => ({
  value: value as DataUseContractStatus,
  label,
}));
const sortOptions: { value: ContractSortField; label: string }[] = [
  { value: 'last_activity_at', label: 'Last activity' },
  { value: 'submitted_at', label: 'Submitted at' },
  { value: 'start_date', label: 'Start date' },
  { value: 'end_date', label: 'End date' },
  { value: 'status', label: 'Status' },
];
const stats = [
  { key: 'total', label: 'Total contracts', caption: 'All requests', icon: FileText, tone: 'info' },
  {
    key: 'proposed',
    label: 'Awaiting review',
    caption: 'Awaiting owner approval',
    icon: Clock,
    tone: 'warning',
  },
  {
    key: 'approved',
    label: 'Approved',
    caption: 'All owners approved',
    icon: Check,
    tone: 'success',
  },
  {
    key: 'implemented',
    label: 'Implemented',
    caption: 'Approved and in use',
    icon: Settings,
    tone: 'info',
  },
  {
    key: 'rejected',
    label: 'Rejected',
    caption: 'An owner rejected',
    icon: XCircle,
    tone: 'danger',
  },
] as const;

function positiveId(value: string | null): number | null {
  return value && /^[1-9]\d*$/.test(value) && Number.isSafeInteger(Number(value))
    ? Number(value)
    : null;
}
const query = computed<ContractOverviewOptions>(() => {
  const params = new URLSearchParams(props.routeQuery);
  const status =
    statusOptions.find((option) => option.value === params.get('status'))?.value ?? null;
  return {
    view: mine.value
      ? 'requests'
      : (views.find((view) => view.key === params.get('view'))?.key ?? 'all'),
    odcsState: odcsOptions.find((state) => state.value === params.get('odcs_state'))?.value ?? null,
    search: (params.get('search') ?? '').slice(0, 255),
    status,
    useCaseId: positiveId(params.get('use_case_id')),
    domainId: params.getAll('domain_id').length === 1 ? positiveId(params.get('domain_id')) : null,
    domainIds: [
      ...new Set(
        params
          .getAll('domain_id')
          .map(positiveId)
          .filter((id): id is number => id !== null),
      ),
    ],
    page: positiveId(params.get('page')) ?? 1,
    // Keep contract lists to ten rows per server page across overview views.
    pageSize: 10,
    sortBy:
      sortOptions.find((option) => option.value === params.get('sort_by'))?.value ??
      'last_activity_at',
    sortDirection: params.get('sort_direction') === 'asc' ? 'asc' : 'desc',
  };
});
// Keep the existing prop-driven URL owner; only remember its validated return destination.
watch(
  query,
  (state) =>
    rememberViewRoute(
      route.value,
      serializeViewFields(
        {
          view: state.view ?? 'all',
          odcs_state: state.odcsState ?? null,
          search: state.search,
          status: state.status,
          use_case_id: state.useCaseId,
          domain_id: state.domainIds ?? [],
          page: state.page,
          sort_by: state.sortBy,
          sort_direction: state.sortDirection,
        },
        {
          view: mine.value ? 'requests' : 'all',
          odcs_state: null,
          search: '',
          status: null,
          use_case_id: null,
          domain_id: [],
          page: 1,
          sort_by: 'last_activity_at',
          sort_direction: 'desc',
        },
      ).toString(),
    ),
  { immediate: true },
);
const search = ref(query.value.search);
const hasFilters = computed(
  () =>
    !!(
      search.value ||
      query.value.status ||
      query.value.useCaseId ||
      (query.value.domainIds?.length ?? 0) ||
      query.value.odcsState
    ),
);
const result = ref<DataUseContractOverviewPage | null>(null);
const summary = ref<DataUseContractSummary | null>(null);
const domains = ref<Domain[]>([]);
const loading = ref(true);
const summaryLoading = ref(true);
const metadataLoading = ref(true);
const error = ref('');
const summaryError = ref('');
const metadataError = ref('');
let requestId = 0;
let summaryId = 0;
let metadataId = 0;
let searchTimer: ReturnType<typeof setTimeout> | undefined;
const errorMessage = (caught: unknown) =>
  caught instanceof Error ? caught.message : 'Unable to load data use contracts.';
const scope = computed(() => `${props.mode}:${props.currentUser.id}:${props.currentUser.role}`);

async function loadRows() {
  const current = ++requestId;
  if (!allowed.value) return;
  loading.value = true;
  error.value = '';
  try {
    const page = await listDataUseContracts(query.value, mine.value);
    if (current !== requestId) return;
    result.value = page;
  } catch (caught) {
    if (current === requestId) error.value = errorMessage(caught);
  } finally {
    if (current === requestId) loading.value = false;
  }
}
async function loadSummary() {
  const current = ++summaryId;
  summary.value = null;
  if (!allowed.value) return;
  summaryLoading.value = true;
  summaryError.value = '';
  try {
    const counts = await getDataUseContractSummary(mine.value);
    if (current === summaryId) summary.value = counts;
  } catch (caught) {
    if (current === summaryId) summaryError.value = errorMessage(caught);
  } finally {
    if (current === summaryId) summaryLoading.value = false;
  }
}
async function loadMetadata() {
  const current = ++metadataId;
  if (!allowed.value) return;
  metadataLoading.value = true;
  metadataError.value = '';
  try {
    const loadedDomains = await listDomains();
    if (current !== metadataId) return;
    domains.value = loadedDomains;
  } catch (caught) {
    if (current === metadataId) metadataError.value = errorMessage(caught);
  } finally {
    if (current === metadataId) metadataLoading.value = false;
  }
}
watch(
  [() => props.routeQuery, scope],
  () => {
    clearTimeout(searchTimer);
    search.value = query.value.search;
    result.value = null;
    void loadRows();
  },
  { immediate: true },
);
watch(
  scope,
  () => {
    void loadSummary();
  },
  { immediate: true },
);
watch(
  [allowed, () => props.currentUser.id],
  () => {
    void loadMetadata();
  },
  { immediate: true },
);
onBeforeUnmount(() => {
  requestId++;
  summaryId++;
  metadataId++;
  clearTimeout(searchTimer);
});

function navigateQuery(changes: Partial<ContractOverviewOptions>) {
  clearTimeout(searchTimer);
  const next = { ...query.value, search: search.value.trim(), ...changes };
  const params = new URLSearchParams();
  if (next.view && next.view !== (mine.value ? 'requests' : 'all')) params.set('view', next.view);
  if (next.odcsState) params.set('odcs_state', next.odcsState);
  if (next.search) params.set('search', next.search);
  if (next.status) params.set('status', next.status);
  if (next.useCaseId) params.set('use_case_id', String(next.useCaseId));
  for (const id of next.domainIds ?? []) params.append('domain_id', String(id));
  if (next.page !== 1) params.set('page', String(next.page));
  if (next.sortBy !== 'last_activity_at') params.set('sort_by', next.sortBy);
  if (next.sortDirection !== 'desc') params.set('sort_direction', next.sortDirection);
  const serialized = params.toString();
  if (serialized === props.routeQuery) void loadRows();
  else emit('navigate', `${route.value}${serialized ? `?${serialized}` : ''}`);
}
function updateSearch(value: string) {
  search.value = value.slice(0, 255);
  clearTimeout(searchTimer);
  if (search.value.trim() === query.value.search) {
    void loadRows();
    return;
  }
  requestId++;
  loading.value = true;
  searchTimer = setTimeout(() => navigateQuery({ page: 1 }), 250);
}
function clearFilters() {
  search.value = '';
  navigateQuery({
    search: '',
    status: null,
    useCaseId: null,
    domainId: null,
    domainIds: [],
    odcsState: null,
    page: 1,
  });
}
function sort(field: ContractSortField) {
  navigateQuery({
    sortBy: field,
    sortDirection:
      query.value.sortBy === field && query.value.sortDirection === 'desc' ? 'asc' : 'desc',
    page: 1,
  });
}
function sortState(field: ContractSortField) {
  return query.value.sortBy === field
    ? query.value.sortDirection === 'asc'
      ? 'ascending'
      : 'descending'
    : 'none';
}
const dateFormatter = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' });
// Localized dates retain the original event timestamp in the time element.
const formatDate = (value: string) => dateFormatter.format(new Date(value));
// Relative activity is presentation only; its timestamp comes from persisted contract events.
function activityLabel(value: string) {
  const days = Math.floor((Date.now() - new Date(value).getTime()) / 86400000);
  return days <= 0
    ? 'Today'
    : days === 1
      ? 'Yesterday'
      : new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' }).format(-days, 'day');
}
function displayScope(contract: DataUseContractOverviewItem) {
  // Effective approval is the authorized output; a proposal never replaces it in this column.
  return contract.odcs?.effective ?? contract.odcs?.current;
}
function reviewRoute(contract: DataUseContractOverviewItem) {
  const section = contract.odcs?.current ? 'data-contract' : 'data-products';
  return `#data-use-contracts/${contract.id}?section=${section}&review_product_id=${contract.review_data_product_id}`;
}
function selectView(view: NonNullable<ContractOverviewOptions['view']>) {
  // The standalone personal route remains requester-scoped; its attention shortcut opens the shared review queue.
  if (mine.value && view === 'reviews') {
    const params = new URLSearchParams(props.routeQuery);
    params.set('view', 'reviews');
    params.delete('page');
    emit('navigate', `data-use-contracts?${params}`);
    return;
  }
  // Each task scope retains search/domain/ODCS filters and starts on its first page.
  navigateQuery({ view, status: view === 'approved' ? null : query.value.status, page: 1 });
}
function selectViewTab(id: string) {
  // Pointer and shared keyboard activation preserve the queue's existing filters and history.
  const view = views.find((view) => `duc-tab-${view.key}` === id);
  if (view) selectView(view.key);
}
// Counts follow the URL-owned queue without duplicating navigation presentation.
const viewItems = computed(() =>
  views.map((view) => ({
    id: `duc-tab-${view.key}`,
    label: view.label,
    panelId: 'duc-results',
    count: summary.value?.[view.count] ?? '—',
  })),
);
const rows = computed(() => result.value?.items ?? []);

function openDelete(contract: DataUseContractOverviewItem) {
  if (!isAdmin.value || deleting.value) return;
  pendingDelete.value = contract;
  deleteError.value = '';
  deleteNotice.value = '';
}

async function confirmDelete() {
  if (!isAdmin.value || !pendingDelete.value || deleting.value) return;
  const selected = pendingDelete.value;
  deleting.value = true;
  deleteError.value = '';
  try {
    await deleteDataUseContract(selected.id);
    pendingDelete.value = null;
    deleteNotice.value = `${selected.reference} was deleted.`;
    // Keep filters intact and return to the preceding page when its last row is removed.
    if (rows.value.length === 1 && query.value.page > 1)
      navigateQuery({ page: query.value.page - 1 });
    else await loadRows();
    await loadSummary();
    await nextTick();
    deleteStatus.value?.focus();
  } catch (caught) {
    deleteError.value =
      caught instanceof Error ? caught.message : 'Unable to delete this data use contract.';
  } finally {
    deleting.value = false;
  }
}
</script>

<template>
  <MarketplacePage
    as="section"
    class="duc-overview"
    aria-labelledby="duc-overview-title"
    hero-family="data-use-contract"
    background="image"
    :hero-visible="allowed"
    :breadcrumb-route="route"
    :title="title"
    :description="
      mine
        ? 'Track your data use contract requests, owner reviews and access status.'
        : 'Review requested data, amendments and approved access specifications.'
    "
    title-id="duc-overview-title"
    action-scope="page"
  >
    <template #actions>
      <MarketplacePrimaryAction
        class="duc-hero-request"
        label="Request data access"
        @click="emit('navigate', 'data-use-contracts/request')"
      />
    </template>
    <div v-if="!allowed" class="duc-overview__content">
      <AppBreadcrumb :route="route" />
      <h1 id="duc-overview-title" class="page-header__title">Access denied</h1>
      <p role="alert">You do not have permission to access this page.</p>
    </div>
    <div v-else class="duc-overview__content">
      <p v-if="deleteNotice" ref="deleteStatus" role="status" class="duc-notice" tabindex="-1">
        {{ deleteNotice }}
      </p>
      <section class="duc-stats" aria-label="Contract summary" :aria-busy="summaryLoading">
        <button
          v-for="stat in stats"
          :key="stat.key"
          class="duc-stat"
          type="button"
          @click="
            navigateQuery({ status: stat.key === 'total' ? null : stat.key, view: 'all', page: 1 })
          "
        >
          <EntityIconBadge
            :icon="stat.icon"
            size="medium"
            class="duc-stat-icon"
            :class="`duc-tone--${stat.tone}`"
          />
          <div>
            <h2>{{ stat.label }}</h2>
            <strong>{{ summary ? summary[stat.key] : '—' }}</strong>
          </div>
        </button>
      </section>
      <p v-if="summaryLoading" class="sr-only" role="status">Loading contract summary…</p>
      <div v-if="summaryError" class="duc-notice">
        <p role="alert">Summary could not be loaded: {{ summaryError }}</p>
        <button class="text-link" type="button" @click="loadSummary">Retry summary</button>
      </div>

      <section v-if="summary?.my_reviews" class="duc-attention" aria-label="Needs your attention">
        <CircleAlert aria-hidden="true" />
        <strong>Needs your attention</strong>
        <span
          >{{ summary.my_reviews }}
          {{ summary.my_reviews === 1 ? 'contract requires' : 'contracts require' }} your
          review.</span
        >
        <button type="button" class="text-link" @click="selectView('reviews')">
          View my reviews <ArrowRight aria-hidden="true" />
        </button>
      </section>
      <MarketplacePageNavigation
        v-if="!mine"
        class="duc-view-tabs"
        scope="page"
        mode="tabs"
        :items="viewItems"
        :active-id="`duc-tab-${query.view}`"
        aria-label="Contract views"
        @select="selectViewTab"
      />
      <div class="duc-list-card">
        <section class="duc-filter-bar" aria-label="Search and filter contracts">
          <MarketplaceSearchField
            id="duc-search"
            label="Search contracts"
            placeholder="Search contracts"
            :model-value="search"
            compact
            @update:model-value="updateSearch"
          />
          <AppSelect
            id="duc-status"
            label="Status"
            label-hidden
            :model-value="query.view === 'approved' ? 'approved' : query.status"
            :disabled="query.view === 'approved'"
            :options="[{ value: null, label: 'All statuses' }, ...statusOptions]"
            @update:model-value="navigateQuery({ status: $event, page: 1 })"
          />
          <DomainFilterDropdown
            id="duc-domain"
            label="Domain"
            label-hidden
            :compact="false"
            :model-value="(query.domainIds ?? []).map(String)"
            :options="domainFilterOptions(domains)"
            :disabled="metadataLoading || !!metadataError"
            @update:model-value="
              navigateQuery({ domainId: null, domainIds: $event.map(Number), page: 1 })
            "
          />
          <AppSelect
            id="duc-odcs-state"
            label="ODCS state"
            label-hidden
            :model-value="query.odcsState ?? null"
            :options="[{ value: null, label: 'ODCS state' }, ...odcsOptions]"
            @update:model-value="navigateQuery({ odcsState: $event, page: 1 })"
          />
          <button class="text-link" type="button" :disabled="!hasFilters" @click="clearFilters">
            Clear filters
          </button>
        </section>
        <div v-if="metadataError" class="duc-notice">
          <p role="alert">Filter choices could not be loaded: {{ metadataError }}</p>
          <button type="button" class="text-link" @click="loadMetadata">Retry filters</button>
        </div>

        <section
          id="duc-results"
          class="duc-results"
          :role="mine ? 'region' : 'tabpanel'"
          :aria-labelledby="mine ? undefined : `duc-tab-${query.view}`"
          :aria-busy="loading"
          aria-label="Contract results"
        >
          <p v-if="loading" class="duc-state" role="status">Loading data use contracts…</p>
          <div v-else-if="error" class="duc-state">
            <h2>Data use contracts could not be loaded</h2>
            <p role="alert">
              {{ error }}
            </p>
            <button type="button" class="button button-secondary" @click="loadRows">
              Retry contracts
            </button>
          </div>
          <template v-else-if="result">
            <div v-if="!result.items.length" class="duc-state marketplace-empty-panel">
              <h2 class="marketplace-empty-heading">
                {{
                  result.total
                    ? 'No data use contracts on this page'
                    : hasFilters
                      ? 'No data use contracts match your filters'
                      : mine
                        ? 'You have not requested any data use contracts yet'
                        : 'No data use contracts yet'
                }}
              </h2>
              <p class="marketplace-empty-description">
                {{
                  result.total
                    ? 'Return to the first page to see matching contracts.'
                    : hasFilters
                      ? 'Try another search or clear your filters.'
                      : 'Request data products for a use case to get started.'
                }}
              </p>
              <button v-if="hasFilters" type="button" class="text-link" @click="clearFilters">
                Clear filters
              </button>
              <MarketplacePrimaryAction
                v-else-if="!result.total"
                label="Request data access"
                variant="primary"
                @click="emit('navigate', 'data-use-contracts/request')"
              />
              <button
                v-if="result.total && query.page > 1"
                type="button"
                class="text-link"
                @click="navigateQuery({ page: 1 })"
              >
                Go to first page
              </button>
            </div>
            <MarketplaceTableSurface
              v-else
              label="Data use contracts"
              class="duc-contract-table"
              :class="{ 'duc-contract-table--admin': isAdmin }"
              compact
            >
              <colgroup>
                <col class="duc-col-case" />
                <col class="duc-col-products" />
                <col class="duc-col-odcs" />
                <col class="duc-col-progress" />
                <col class="duc-col-status" />
                <col class="duc-col-activity" />
                <col class="duc-col-action" />
              </colgroup>
              <thead>
                <tr>
                  <th scope="col">Contract &amp; use case</th>
                  <th scope="col">Data products</th>
                  <th scope="col">ODCS / approved scope</th>
                  <th scope="col">Approval progress</th>
                  <th scope="col" :aria-sort="sortState('status')">
                    <button type="button" @click="sort('status')">Status ↕</button>
                  </th>
                  <th scope="col" :aria-sort="sortState('last_activity_at')">
                    <button type="button" @click="sort('last_activity_at')">Last activity ↕</button>
                  </th>
                  <th scope="col">Action</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="contract in rows"
                  :key="contract.id"
                  :class="{ 'duc-row--attention': contract.requires_my_review }"
                >
                  <td>
                    <div class="duc-contract-cell">
                      <a class="duc-reference" :href="`#data-use-contracts/${contract.id}`">{{
                        contract.reference
                      }}</a>
                      <div>
                        <a class="duc-case-name" :href="`#use-cases/${contract.use_case.id}`">{{
                          contract.use_case.name
                        }}</a>
                        <p
                          class="duc-case-description"
                          :title="contract.use_case_activity.description"
                        >
                          {{ contract.use_case_activity.name }}
                        </p>
                      </div>
                    </div>
                  </td>
                  <td>
                    <DataUseContractProductChips
                      :products="contract.data_products"
                      :visible-count="3"
                    />
                  </td>
                  <td>
                    <template v-if="displayScope(contract)">
                      <div class="duc-odcs-line">
                        <span class="duc-revision"
                          >R{{ displayScope(contract)!.revision_number }}</span
                        ><span
                          v-if="displayScope(contract)!.validation_status === 'valid'"
                          class="duc-valid"
                          >Valid · </span
                        ><span v-if="displayScope(contract)!.table_count != null"
                          >{{ displayScope(contract)!.table_count }} tables /
                          {{ displayScope(contract)!.projected_column_count }} cols</span
                        ><span v-if="displayScope(contract)!.bundle_count != null">
                          {{ displayScope(contract)!.included_bundle_count }} /
                          {{ displayScope(contract)!.bundle_count }} bundles </span
                        ><span
                          v-if="
                            displayScope(contract)!.bundle_count == null &&
                            displayScope(contract)!.table_count == null
                          "
                          >Scope unavailable</span
                        >
                      </div>
                      <div class="duc-odcs-meta">
                        <span>{{
                          contract.odcs?.effective
                            ? 'Approved output'
                            : contract.odcs?.workflow_state === 'requested'
                              ? 'Requested output'
                              : 'Proposed output'
                        }}</span
                        ><span
                          >{{ contract.odcs?.addendum_count ?? 0 }}
                          {{ contract.odcs?.addendum_count === 1 ? 'addendum' : 'addendums' }}</span
                        >
                      </div>
                      <div
                        v-if="!contract.odcs?.effective && contract.odcs?.workflow_state"
                        class="duc-proposed"
                      >
                        {{
                          odcsOptions.find(
                            (option) => option.value === contract.odcs?.workflow_state,
                          )?.label
                        }}
                      </div>
                      <div
                        v-if="
                          contract.odcs?.implemented &&
                          contract.odcs.implemented.revision_number !==
                            displayScope(contract)?.revision_number
                        "
                        class="duc-odcs-meta"
                      >
                        Implemented R{{ contract.odcs.implemented.revision_number }}
                      </div>
                      <div
                        v-if="
                          contract.odcs?.current &&
                          contract.odcs.effective &&
                          contract.odcs.current.revision_number !==
                            contract.odcs.effective.revision_number
                        "
                        class="duc-proposed"
                      >
                        Current R{{ contract.odcs.current.revision_number }} ·
                        {{
                          odcsOptions.find(
                            (option) => option.value === contract.odcs?.workflow_state,
                          )?.label
                        }}<span v-if="contract.odcs.current.table_count != null">
                          · {{ contract.odcs.current.table_count }} tables /
                          {{ contract.odcs.current.projected_column_count }} cols</span
                        ><span v-if="contract.odcs.current.bundle_count != null">
                          · {{ contract.odcs.current.included_bundle_count }} /
                          {{ contract.odcs.current.bundle_count }} bundles
                        </span>
                      </div>
                      <span
                        v-if="displayScope(contract)!.validation_status !== 'valid'"
                        class="duc-odcs-meta"
                        >Validation {{ displayScope(contract)!.validation_status }}</span
                      > </template
                    ><span v-else class="duc-odcs-meta">No historical ODCS</span>
                  </td>
                  <td>
                    <details class="duc-approval-details">
                      <summary>
                        <span
                          >{{
                            (contract.owner_approval_summary ?? contract.approval_summary).approved
                          }}
                          of
                          {{ (contract.owner_approval_summary ?? contract.approval_summary).total }}
                          owners</span
                        ><progress
                          :value="
                            (contract.owner_approval_summary ?? contract.approval_summary).approved
                          "
                          :max="
                            (contract.owner_approval_summary ?? contract.approval_summary).total ||
                            1
                          "
                          :class="
                            (contract.owner_approval_summary ?? contract.approval_summary).rejected
                              ? 'duc-progress--danger'
                              : (contract.owner_approval_summary ?? contract.approval_summary)
                                    .pending
                                ? 'duc-progress--warning'
                                : 'duc-progress--success'
                          "
                          :aria-label="`${(contract.owner_approval_summary ?? contract.approval_summary).approved} of ${(contract.owner_approval_summary ?? contract.approval_summary).total} owners`"
                        />
                      </summary>
                      <ul>
                        <li v-for="approval in contract.approvals" :key="approval.data_product_id">
                          <strong>{{ approval.data_product_name }}</strong> ·
                          {{ approval.owner.display_name }} ·
                          {{ approval.reapproval_required ? 'Reapproval required' : approval.status
                          }}<time v-if="approval.decided_at" :datetime="approval.decided_at">
                            · {{ formatDate(approval.decided_at) }}</time
                          >
                        </li>
                      </ul>
                    </details>
                  </td>
                  <td>
                    <MarketplaceStatusBadge
                      :label="labels[contract.status]"
                      :tone="tones[contract.status]"
                      with-indicator
                    />
                  </td>
                  <td>
                    <time :datetime="contract.last_activity_at ?? contract.submitted_at"
                      ><strong>{{
                        activityLabel(contract.last_activity_at ?? contract.submitted_at)
                      }}</strong
                      ><span class="duc-time">{{
                        formatDate(contract.last_activity_at ?? contract.submitted_at)
                      }}</span></time
                    >
                  </td>
                  <td>
                    <div class="duc-row-actions">
                      <a
                        class="duc-row-action"
                        :class="{ 'duc-row-action--review': contract.requires_my_review }"
                        :href="
                          contract.requires_my_review
                            ? reviewRoute(contract)
                            : `#data-use-contracts/${contract.id}`
                        "
                        ><Eye aria-hidden="true" />{{
                          contract.requires_my_review ? 'Review' : 'View'
                        }}</a
                      >
                      <MarketplaceIconAction
                        v-if="isAdmin"
                        name="trash"
                        :label="`Delete ${contract.reference}`"
                        danger
                        :disabled="deleting"
                        @click="openDelete(contract)"
                      />
                    </div>
                  </td>
                </tr>
              </tbody>
            </MarketplaceTableSurface>
            <TechnicalMetadataPagination
              v-if="result.items.length"
              :offset="(result.page - 1) * result.page_size"
              :count="result.items.length"
              :total="result.total"
              :page-size="result.page_size"
              singular="contract"
              plural="contracts"
              :loading="loading"
              @page="navigateQuery({ page: $event })"
            />
          </template>
        </section>
      </div>
      <aside class="duc-help">
        <EntityIcon entity-type="data_use_contract" size="lg" />
        <div>
          <h2>About data use contracts</h2>
          <p>
            One use case, one or more data products. Each Data Product Owner reviews the requested
            usage before access is approved.
          </p>
        </div>
      </aside>
      <TagDialogShell
        v-if="pendingDelete && isAdmin"
        title="Delete data use contract"
        entity-type="data_use_contract"
        :busy="deleting"
        @close="pendingDelete = null"
      >
        <p>
          Delete <strong>{{ pendingDelete.reference }}</strong> for
          <strong>{{ pendingDelete.use_case.name }}</strong
          >? This permanently removes the contract, its approvals and all ODCS revisions. The use
          case, data products and audit history are kept. This cannot be undone.
        </p>
        <p v-if="deleteError" class="tag-error" role="alert">{{ deleteError }}</p>
        <template #footer>
          <button
            type="button"
            class="tag-button"
            autofocus
            :disabled="deleting"
            @click="pendingDelete = null"
          >
            Cancel
          </button>
          <button
            type="button"
            class="tag-button tag-button--danger"
            :disabled="deleting"
            @click="confirmDelete"
          >
            {{ deleting ? 'Deleting…' : 'Delete contract' }}
          </button>
        </template>
      </TagDialogShell>
    </div></MarketplacePage
  >
</template>

<style scoped>
.duc-overview {
  padding-bottom: var(--space-6);
}
.duc-overview__content > :deep(.app-breadcrumb) {
  margin-bottom: var(--space-2);
}
.duc-hero-request {
  /* Keep the white hero action readable against the artwork in either theme. */
  --standard-action-background: var(--neutral-000);
  --standard-action-text: var(--workspace-navy);
  --standard-action-border: var(--workspace-slate);
  --standard-action-hover-background: var(--workspace-surface);
  --bg-hover: var(--workspace-hover);
}
.duc-view-tabs {
  margin-bottom: var(--space-3);
}
.duc-help p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.duc-stats {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  /* The lifecycle filters share one surface and keep each metric independently actionable. */
  margin-bottom: var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  overflow: hidden;
  background: var(--bg-surface);
}
.duc-stat {
  position: relative;
  display: flex;
  align-items: center;
  gap: var(--space-4);
  padding: var(--space-4);
  border: 0;
  border-radius: 0;
  background: transparent;
  color: var(--fg-primary);
  text-align: left;
}
.duc-stat + .duc-stat::before {
  position: absolute;
  inset-block: var(--space-3);
  inset-inline-start: 0;
  border-inline-start: var(--border-width) solid var(--border-default);
  content: '';
}
.duc-stat:hover {
  background: var(--bg-subtle);
}
.duc-stat:focus-visible {
  outline-offset: calc(-1 * var(--focus-width));
}
.duc-stat strong {
  display: block;
  font-size: var(--font-size-section-heading);
  line-height: var(--line-height-heading);
}
.duc-stat h2 {
  margin: 0 0 var(--space-1);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.duc-stat-icon {
  border-radius: var(--radius-pill);
}
.duc-tone--info {
  background: var(--status-info-bg);
  color: var(--status-info);
}
.duc-tone--warning {
  background: var(--status-warning-bg);
  color: var(--status-warning);
}
.duc-tone--success {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.duc-tone--danger {
  background: var(--status-danger-bg);
  color: var(--status-danger);
}
.duc-attention {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-4);
  padding: var(--space-3) var(--space-4);
  margin-bottom: var(--space-3);
  border: var(--border-width) solid
    color-mix(in srgb, var(--status-warning) 30%, var(--border-default));
  border-radius: var(--radius-md);
  background: color-mix(in srgb, var(--status-warning-bg) 45%, var(--bg-surface));
  font-size: var(--font-size-small);
}
.duc-attention > svg {
  color: var(--status-warning);
  flex-shrink: 0;
}
.duc-overview .duc-attention .text-link {
  min-height: 0;
  padding: 0;
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--brand-navigation-text);
  font-weight: var(--font-weight-semibold);
}
.duc-attention .text-link svg {
  width: var(--space-4);
}
.duc-list-card {
  min-width: 0;
  background: var(--bg-surface);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.duc-filter-bar {
  display: grid;
  grid-template-columns: minmax(240px, 2fr) repeat(3, minmax(140px, 1fr)) auto;
  gap: var(--space-2);
  align-items: center;
  padding: var(--space-2);
}
.duc-filter-bar > * {
  min-width: 0;
}
.duc-filter-bar .text-link {
  white-space: nowrap;
  font-size: var(--font-size-caption);
}
.duc-results {
  min-width: 0;
}
.duc-contract-table {
  border-radius: var(--radius-md);
}
.duc-contract-table :deep(table) {
  min-width: 1100px;
  font-size: var(--font-size-caption);
}
.duc-contract-table :deep(.marketplace-table thead th) {
  background: var(--bg-canvas);
  height: var(--space-7);
}
.duc-contract-table :deep(.marketplace-table th),
.duc-contract-table :deep(.marketplace-table td) {
  padding: var(--space-2);
  overflow-wrap: normal;
  line-height: var(--line-height-heading);
}
.duc-contract-table th button {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  padding: 0;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  white-space: nowrap;
}
.duc-col-case {
  width: 28%;
}
.duc-col-products {
  width: 18%;
}
.duc-col-odcs {
  width: 17%;
}
.duc-col-progress {
  width: 13%;
}
.duc-col-status {
  width: 9%;
}
.duc-col-activity {
  width: 8%;
}
.duc-col-action {
  width: 8%;
}
.duc-contract-table--admin .duc-col-action {
  width: 10%;
}
.duc-row-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--space-1);
}
.duc-contract-cell {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
}
.duc-contract-cell > div {
  min-width: 0;
}
.duc-reference {
  flex-shrink: 0;
  padding-inline-end: var(--space-2);
  border-inline-end: var(--border-width) solid var(--border-default);
  white-space: nowrap;
  font-weight: var(--font-weight-semibold);
  color: var(--fg-primary);
}
.duc-case-name {
  font-weight: var(--font-weight-semibold);
  color: var(--fg-primary);
}
.duc-case-description {
  display: -webkit-box;
  -webkit-line-clamp: 1;
  -webkit-box-orient: vertical;
  overflow: hidden;
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
}
.duc-row--attention td:first-child {
  box-shadow: inset var(--space-1) 0 var(--data-product-publication-accent);
}
.duc-odcs-line,
.duc-odcs-meta {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  flex-wrap: wrap;
}
.duc-revision {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--status-info-bg);
  color: var(--status-info);
  font-weight: var(--font-weight-semibold);
}
.duc-valid {
  color: var(--status-success);
}
.duc-odcs-meta {
  color: var(--fg-secondary);
  margin-top: var(--space-1);
  font-size: var(--font-size-badge);
}
.duc-proposed {
  margin-top: var(--space-1);
  color: var(--status-warning);
}
.duc-approval-details summary {
  cursor: pointer;
  color: var(--fg-secondary);
  list-style: none;
}
.duc-approval-details summary::-webkit-details-marker {
  display: none;
}
.duc-approval-details ul {
  padding-left: var(--space-4);
  margin-block: var(--space-2);
}
.duc-approval-details li {
  margin-block: var(--space-2);
}
.duc-approval-details progress {
  display: block;
  width: 100%;
  height: var(--space-2);
  margin-top: var(--space-2);
  border: 0;
  border-radius: var(--radius-pill);
  appearance: none;
  background: var(--border-default);
}
.duc-approval-details progress::-webkit-progress-bar {
  background: var(--border-default);
  border-radius: var(--radius-pill);
}
.duc-approval-details progress::-webkit-progress-value {
  background: var(--progress-color);
  border-radius: var(--radius-pill);
}
.duc-approval-details progress::-moz-progress-bar {
  background: var(--progress-color);
  border-radius: var(--radius-pill);
}
.duc-progress--warning {
  --progress-color: var(--data-product-publication-accent);
}
.duc-progress--success {
  --progress-color: var(--status-success);
}
.duc-progress--danger {
  --progress-color: var(--status-danger);
}
.duc-row-action {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-weight: var(--font-weight-semibold);
  white-space: nowrap;
}
.duc-row-action svg {
  width: var(--space-4);
  height: var(--space-4);
}
.duc-row-action--review {
  color: var(--brand-navigation-text);
  border-color: var(--data-product-publication-accent);
}
.duc-row-action:hover {
  background: var(--bg-subtle);
  color: var(--fg-primary);
}
.duc-row-action--review:hover {
  background: var(--bg-subtle);
  color: var(--brand-navigation-text);
}
.duc-time {
  display: block;
  margin-top: var(--space-1);
  color: var(--fg-secondary);
}
.duc-overview :deep(.metadata-pagination) {
  padding: var(--space-2) var(--space-3);
}
.duc-notice,
.duc-state {
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.duc-notice,
.duc-state:where(:not(.marketplace-empty-panel)) {
  padding: var(--space-5);
}
.duc-notice {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
  margin-bottom: var(--space-3);
}
.duc-notice p {
  margin: 0;
}
.duc-state:where(:not(.marketplace-empty-panel)) {
  display: grid;
  justify-items: start;
  gap: var(--space-3);
}
.duc-state h2 {
  margin: 0;
}
.duc-state p {
  margin: 0;
  color: var(--fg-secondary);
}
.duc-help {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3);
  margin-top: var(--space-3);
  color: var(--fg-secondary);
}
.duc-help h2 {
  margin: 0 0 var(--space-1);
  font-size: var(--font-size-small);
}
@media (max-width: 1100px) {
  .duc-stats {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  .duc-stat + .duc-stat::before {
    display: none;
  }
  .duc-filter-bar {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 640px) {
  .duc-stats {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .duc-stat {
    gap: var(--space-2);
    padding: var(--space-3);
  }
  .duc-filter-bar {
    grid-template-columns: minmax(0, 1fr);
  }
  .duc-attention {
    gap: var(--space-2);
  }
  .duc-help {
    align-items: flex-start;
  }
}
</style>

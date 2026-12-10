<script setup lang="ts">
import MarketplaceFilterPanel from '../shared/MarketplaceFilterPanel.vue';
import { useContributionAccess } from '../../composables/useContributionAccess';
import { getEffectiveCapabilitiesForDomains } from '../../services/authorization';
import MarketplacePage from '../shared/MarketplacePage.vue';
import {
  AlertTriangle,
  CalendarClock,
  ClipboardCheck,
  Clock3,
  Download,
  Info,
  Plus,
  UserRound,
  X,
} from '@lucide/vue';
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import type { User } from '../../services/auth';
import { queryDataProducts } from '../../services/dataProducts';
import { listDomains, type Domain } from '../../services/domains';
import {
  downloadIssues,
  getIssueFilterOptions,
  getIssues,
  getIssueSummary,
  type IssueQuery,
  type IssueSort,
} from '../../services/dataIssues';
import type { DataProductDiscoveryItem } from '../../services/generated/data_product_discovery_item';
import type { IssueFilterOptions } from '../../services/generated/issue_filter_options';
import type { IssueListItem } from '../../services/generated/issue_list_item';
import type { IssueSummary } from '../../services/generated/issue_summary';
import type { AppSelectOption } from '../shared/AppSelect.vue';
import AppSelect from '../shared/AppSelect.vue';
import FilterDropdown from '../shared/FilterDropdown.vue';
import DomainFilterDropdown from '../shared/DomainFilterDropdown.vue';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import MarketplaceDateField from '../shared/MarketplaceDateField.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import ReportIssueDialog from './ReportIssueDialog.vue';

type View = 'all' | 'assigned' | 'reported' | 'closed';
type Tile = '' | 'open' | 'unassigned' | 'overdue' | 'verification';
type DateField = 'target' | 'created' | 'updated';
// Domain filters use the same catalogue identity as Data Domain navigation and pages.

type State = {
  view: View;
  tile: Tile;
  q: string;
  domains: number[];
  categories: string[];
  unclassified: boolean;
  severities: string[];
  statuses: string[];
  owner: number | null;
  unassigned: boolean;
  overdue: boolean;
  outcome: string;
  dateField: DateField;
  from: string;
  to: string;
  sort: IssueSort;
  page: number;
};

const props = withDefaults(
  defineProps<{
    currentUser?: User;
    routeQuery?: string;
    domainId?: number;
    domainName?: string;
    ownerId?: number;
    reportedOnly?: boolean;
    reporterId?: number;
    reporterName?: string;
  }>(),
  { routeQuery: '' },
);
const emit = defineEmits<{ navigate: [route: string] }>();
const reportedOnly = computed(() => props.reportedOnly || !!props.reporterId);
const showDomainFilter = computed(() => !props.domainId && !props.ownerId && !reportedOnly.value);
const pageSize = 25;
const categories = [
  ['QUALITY', 'Quality'],
  ['COVERAGE', 'Coverage'],
  ['SEMANTICS', 'Semantics'],
  ['GOVERNANCE', 'Governance'],
  ['PRODUCT_CONTRACT', 'Product contract'],
  ['ACCESS', 'Access'],
] as const;
const severities = ['critical', 'high', 'medium', 'low'] as const;
const statuses = ['NEW', 'TRIAGE', 'PLANNED', 'IN_PROGRESS', 'VERIFICATION', 'CLOSED'] as const;
const outcomes = ['REMEDIATED', 'RISK_ACCEPTED', 'DUPLICATE', 'INVALID', 'WITHDRAWN'] as const;
const viewLabels: Record<View, string> = {
  all: 'All open',
  assigned: 'Assigned to me',
  reported: 'Reported by me',
  closed: 'Closed',
};
const emptyState = (): State => ({
  view: 'all',
  tile: '',
  q: '',
  domains: [],
  categories: [],
  unclassified: false,
  severities: [],
  statuses: [],
  owner: null,
  unassigned: false,
  overdue: false,
  outcome: '',
  dateField: 'target',
  from: '',
  to: '',
  sort: 'due_date',
  page: 1,
});
function readState(query: string): State {
  // A direct link and browser history restore the same visible filter choices.
  const params = new URLSearchParams(query);
  const state = emptyState();
  const one = <T extends string>(key: string, values: readonly T[], fallback: T): T => {
    const value = params.get(key);
    return values.includes(value as T) ? (value as T) : fallback;
  };
  state.view = one('view', ['all', 'assigned', 'reported', 'closed'], 'all');
  state.tile = one('tile', ['', 'open', 'unassigned', 'overdue', 'verification'], '');
  state.q = params.get('q')?.slice(0, 100) ?? '';
  state.domains = params
    .getAll('domain')
    .map(Number)
    .filter((id) => Number.isInteger(id) && id > 0);
  state.categories = params
    .getAll('type')
    .filter((value) => categories.some(([key]) => key === value));
  state.unclassified = params.get('unclassified') === '1';
  state.severities = params
    .getAll('severity')
    .filter((value) => severities.includes(value as (typeof severities)[number]));
  state.statuses = params
    .getAll('status')
    .filter((value) => statuses.includes(value as (typeof statuses)[number]));
  const owner = Number(params.get('owner'));
  state.owner = Number.isInteger(owner) && owner > 0 ? owner : null;
  state.unassigned = params.get('unassigned') === '1';
  state.overdue = params.get('overdue') === '1';
  state.outcome = one('outcome', ['', ...outcomes], '');
  state.dateField = one('date', ['target', 'created', 'updated'], 'target');
  state.from = params.get('from') ?? '';
  state.to = params.get('to') ?? '';
  state.sort = one('sort', ['due_date', 'newest', 'updated', 'severity'], 'due_date');
  state.page = Math.max(1, Number(params.get('page')) || 1);
  return state;
}
const state = ref<State>(readState(props.routeQuery));
const scopedDomainIds = computed(() => (props.domainId ? [props.domainId] : state.value.domains));
const scopedOwnerId = computed(() => props.ownerId ?? state.value.owner ?? undefined);
const searchText = ref(state.value.q);
const openFilter = ref<'domains' | 'categories' | 'statuses' | null>(null);
const list = ref<IssueListItem[]>([]);
const total = ref<number | null>(null);
const metrics = ref<IssueSummary | null>(null);
const tabCounts = ref<Record<View, number> | null>(null);
const filterOptions = ref<IssueFilterOptions>({ domains: [], owners: [] });
const domainHierarchy = ref<Domain[]>([]);
const optionsLoading = ref(false);
const optionsError = ref('');
const loading = ref(true);
const updating = ref(false);
const error = ref('');
const exportError = ref('');
const selectingProduct = ref(false);
const reporting = ref(false);
const selectedProductId = ref<number | null>(null);
const products = ref(new Map<number, DataProductDiscoveryItem>());
const productDialog = ref<HTMLDialogElement | null>(null);
let searchTimer: ReturnType<typeof setTimeout> | undefined;
let requestId = 0;
let controller: AbortController | undefined;

const selectedProduct = computed(() =>
  selectedProductId.value ? products.value.get(selectedProductId.value) : undefined,
);
const ownerOptions = computed<AppSelectOption<number | null>[]>(() => [
  { value: null, label: 'Anyone' },
  ...filterOptions.value.owners.map((person) => ({ value: person.id, label: person.name })),
]);
const domainFilterOptions = computed(() => {
  const byId = new Map(domainHierarchy.value.map((domain) => [domain.id, domain]));
  const option = (domain: { id: number; name: string }) => {
    const parentId = byId.get(domain.id)?.parent_domain_id;
    return {
      value: String(domain.id),
      label: domain.name,
      parentValue: parentId == null ? null : String(parentId),
    };
  };
  const included = new Map(
    filterOptions.value.domains.map((domain) => [domain.id, option(domain)]),
  );
  // Keep the visible-issue facets and their ancestor paths, not unrelated catalogue Domains.
  for (const domain of filterOptions.value.domains) {
    let parentId = byId.get(domain.id)?.parent_domain_id;
    while (parentId != null && !included.has(parentId)) {
      const parent = byId.get(parentId);
      if (!parent) break;
      included.set(parent.id, option(parent));
      parentId = parent.parent_domain_id;
    }
  }
  return [...included.values()].sort((left, right) => left.label.localeCompare(right.label));
});
const categoryFilterOptions = [
  ...categories.map(([value, label]) => ({ value, label })),
  { value: 'UNCLASSIFIED', label: 'Unclassified' },
];
const statusFilterOptions = computed(() =>
  statuses
    .filter(
      (value) =>
        reportedOnly.value ||
        (state.value.view === 'closed' ? value === 'CLOSED' : value !== 'CLOSED'),
    )
    .map((value) => ({ value, label: statusLabel(value) })),
);
const sortOptions: AppSelectOption<IssueSort>[] = [
  { value: 'due_date', label: 'Due date' },
  { value: 'newest', label: 'Newest first' },
  { value: 'updated', label: 'Last updated' },
  { value: 'severity', label: 'Severity' },
];
const dateFieldOptions: AppSelectOption<DateField>[] = [
  { value: 'target', label: 'Due date' },
  { value: 'created', label: 'Created date' },
  { value: 'updated', label: 'Last updated' },
];
const outcomeOptions: AppSelectOption<string>[] = [
  { value: '', label: 'All outcomes' },
  ...outcomes.map((value) => ({ value, label: titleCase(value) })),
];
const dateError = computed(() =>
  state.value.from && state.value.to && state.value.from > state.value.to
    ? 'From must be on or before To.'
    : '',
);
const activeFilters = computed(() => [
  ...(!props.domainId && !props.ownerId && !reportedOnly.value
    ? state.value.domains.map((id) => ({
        key: `domain:${id}`,
        label: filterOptions.value.domains.find((item) => item.id === id)?.name ?? `Domain ${id}`,
      }))
    : []),
  ...state.value.categories.map((value) => ({ key: `type:${value}`, label: categoryLabel(value) })),
  ...(state.value.unclassified ? [{ key: 'unclassified', label: 'Unclassified' }] : []),
  ...state.value.severities.map((value) => ({ key: `severity:${value}`, label: titleCase(value) })),
  ...state.value.statuses.map((value) => ({ key: `status:${value}`, label: statusLabel(value) })),
  ...(!props.ownerId && !reportedOnly.value && state.value.owner
    ? [
        {
          key: 'owner',
          label:
            filterOptions.value.owners.find((person) => person.id === state.value.owner)?.name ??
            `Owner ${state.value.owner}`,
        },
      ]
    : []),
  ...(state.value.unassigned ? [{ key: 'unassigned', label: 'Unassigned only' }] : []),
  ...(state.value.overdue ? [{ key: 'overdue', label: 'Overdue only' }] : []),
  ...(state.value.outcome ? [{ key: 'outcome', label: titleCase(state.value.outcome) }] : []),
  ...(state.value.from || state.value.to
    ? [{ key: 'dates', label: `${state.value.from || 'Any'}–${state.value.to || 'Any'}` }]
    : []),
]);
const pageCount = computed(() => Math.max(1, Math.ceil((total.value ?? 0) / pageSize)));
const visiblePages = computed(() => {
  // Keep pagination usable when an authorized issue set spans many pages.
  const first = Math.max(1, Math.min(state.value.page - 2, pageCount.value - 4));
  return Array.from({ length: Math.min(5, pageCount.value) }, (_, index) => first + index);
});
const visibleRange = computed(() =>
  total.value === null
    ? ''
    : total.value === 0
      ? 'Showing 0 issues'
      : `Showing ${(state.value.page - 1) * pageSize + 1}–${Math.min(state.value.page * pageSize, total.value)} of ${total.value} issues`,
);
const heading = computed(() => {
  // Keep the current issue view and its narrowing scope together now that the separate scope strip is removed.
  const view = props.reporterId
    ? 'Data issues'
    : reportedOnly.value
      ? 'My issues'
      : props.ownerId
        ? 'Assigned issues'
        : {
            all: 'Open issues',
            assigned: 'Assigned issues',
            reported: 'Reported issues',
            closed: 'Closed issues',
          }[state.value.view];
  const scope: string[] = [];
  if (
    !props.ownerId &&
    !reportedOnly.value &&
    (state.value.unassigned || state.value.tile === 'unassigned')
  )
    scope.push('Unassigned');
  if (state.value.overdue || state.value.tile === 'overdue') scope.push('Overdue');
  if (state.value.tile === 'verification') scope.push('Awaiting verification');
  if (props.reporterId)
    scope.push(`Reported by ${props.reporterName || `user ${props.reporterId}`}`);
  if (scopedDomainIds.value.length === 1) {
    const id = scopedDomainIds.value[0];
    scope.push(
      props.domainName ||
        filterOptions.value.domains.find((domain) => domain.id === id)?.name ||
        `Domain ${id}`,
    );
  } else if (scopedDomainIds.value.length) {
    scope.push(`${scopedDomainIds.value.length} data domains`);
  }
  // Detailed choices remain in removable chips, keeping a heavily filtered heading concise.
  if (
    state.value.q ||
    activeFilters.value.some(
      (filter) =>
        !filter.key.startsWith('domain:') && !['unassigned', 'overdue'].includes(filter.key),
    )
  )
    scope.push('Filtered');
  return [view, ...scope].join(' · ');
});
const filteredCount = computed(() => (total.value === null ? '' : ` (${total.value})`));

function categoryLabel(value: string): string {
  return categories.find(([key]) => key === value)?.[1] ?? 'Unclassified';
}
function titleCase(value: string): string {
  return value
    .toLocaleLowerCase()
    .replace(/_/g, ' ')
    .replace(/^./, (letter: string) => letter.toLocaleUpperCase());
}
function statusLabel(value: string): string {
  return value === 'IN_PROGRESS' ? 'In progress' : titleCase(value);
}
function dateLabel(value: string | null): string {
  return value
    ? new Intl.DateTimeFormat(undefined, {
        day: '2-digit',
        month: 'short',
        year: 'numeric',
      }).format(new Date(value))
    : '—';
}
function dateBoundary(date: string, end: boolean): string | undefined {
  if (!date) return undefined;
  const [year, month, day] = date.split('-').map(Number);
  const boundary = new Date(year, month - 1, day + (end ? 1 : 0));
  if (end) boundary.setMilliseconds(-1);
  return boundary.toISOString();
}
function query(includeTile = true): IssueQuery {
  // Every result and count uses the server's visibility rules; the tile count omits its own predicate.
  const s = state.value;
  const filters: IssueQuery = {
    scope: reportedOnly.value
      ? undefined
      : !props.ownerId && s.view === 'closed'
        ? 'closed'
        : 'open',
    owned_by_me: (!reportedOnly.value && s.view === 'assigned') || undefined,
    reported_by_me:
      (!props.reporterId && (props.reportedOnly || s.view === 'reported')) || undefined,
    reporter_id: props.reporterId,
    data_domain_ids: scopedDomainIds.value,
    categories: s.categories,
    unclassified: s.unclassified || undefined,
    severities: s.severities,
    statuses: s.statuses,
    owner_id: reportedOnly.value ? undefined : scopedOwnerId.value,
    unassigned: (!props.ownerId && !reportedOnly.value && s.unassigned) || undefined,
    overdue: s.overdue || undefined,
    closure_outcome: s.outcome || undefined,
    search: s.q || undefined,
    sort: s.sort,
    offset: (s.page - 1) * pageSize,
    limit: pageSize,
  };
  if (s.from) filters[`${s.dateField}_from`] = dateBoundary(s.from, false);
  if (s.to) filters[`${s.dateField}_to`] = dateBoundary(s.to, true);
  if (!props.ownerId && !reportedOnly.value && includeTile && s.tile === 'unassigned')
    filters.unassigned = true;
  if (includeTile && s.tile === 'overdue') filters.overdue = true;
  if (includeTile && s.tile === 'verification') filters.awaiting_verification = true;
  return filters;
}
function routeFor(s: State): string {
  if (props.domainId) return `domains/${props.domainId}`;
  if (props.ownerId) return 'my-tasks';
  if (props.reportedOnly) return 'my-issues';
  const params = new URLSearchParams();
  if (s.view !== 'all') params.set('view', s.view);
  if (s.tile) params.set('tile', s.tile);
  if (s.q) params.set('q', s.q);
  for (const id of s.domains) params.append('domain', String(id));
  for (const value of s.categories) params.append('type', value);
  if (s.unclassified) params.set('unclassified', '1');
  for (const value of s.severities) params.append('severity', value);
  for (const value of s.statuses) params.append('status', value);
  if (s.owner) params.set('owner', String(s.owner));
  if (s.unassigned) params.set('unassigned', '1');
  if (s.overdue) params.set('overdue', '1');
  if (s.outcome) params.set('outcome', s.outcome);
  if (s.from || s.to) params.set('date', s.dateField);
  if (s.from) params.set('from', s.from);
  if (s.to) params.set('to', s.to);
  if (s.sort !== 'due_date') params.set('sort', s.sort);
  if (s.page > 1) params.set('page', String(s.page));
  const base = props.reporterId ? `users/${props.reporterId}/data-issues` : 'data-issues';
  return `${base}${params.size ? `?${params}` : ''}`;
}
function change(patch: Partial<State>, resetPage = true): void {
  const next = { ...state.value, ...patch, page: resetPage ? 1 : (patch.page ?? state.value.page) };
  if (next.unassigned) next.owner = null;
  if (next.owner) next.unassigned = false;
  if (next.owner && next.tile === 'unassigned') next.tile = '';
  if (next.tile === 'unassigned') next.owner = null;
  if (next.view !== 'closed') next.outcome = '';
  if (next.view === 'closed') next.tile = '';
  if (!reportedOnly.value) {
    if (next.view === 'closed') next.statuses = next.statuses.filter((value) => value === 'CLOSED');
    else next.statuses = next.statuses.filter((value) => value !== 'CLOSED');
  }
  if (props.ownerId || reportedOnly.value) {
    next.view = 'all';
    next.owner = null;
    next.unassigned = false;
    if (next.tile === 'unassigned') next.tile = '';
  }
  if (props.domainId || props.ownerId || props.reportedOnly) {
    state.value = next;
    void load();
  } else emit('navigate', routeFor(next));
}
function toggle(
  key: 'domains' | 'categories' | 'severities' | 'statuses',
  value: string | number,
): void {
  const values = state.value[key] as (string | number)[];
  change({
    [key]: values.includes(value) ? values.filter((item) => item !== value) : [...values, value],
  });
}
function removeFilter(key: string): void {
  const [name, value] = key.split(':');
  if (name === 'domain') toggle('domains', Number(value));
  else if (name === 'type') toggle('categories', value);
  else if (name === 'severity') toggle('severities', value);
  else if (name === 'status') toggle('statuses', value);
  else if (name === 'dates') change({ from: '', to: '' });
  else change({ [name]: name === 'owner' ? null : name === 'outcome' ? '' : false });
}
function resetFilters(): void {
  // Clear sidebar choices while preserving the current search and table ordering.
  if (searchTimer) clearTimeout(searchTimer);
  change({
    ...emptyState(),
    view: state.value.view,
    q: searchText.value.trim(),
    sort: state.value.sort,
  });
}
function setView(view: View): void {
  change({ view, tile: '', statuses: [] });
}
function setTile(tile: Tile): void {
  change({ tile: state.value.tile === tile ? '' : tile });
}
function onSearch(value: string): void {
  searchText.value = value;
  if (searchTimer) clearTimeout(searchTimer);
  searchTimer = setTimeout(() => change({ q: value.trim() }), 300);
}
async function load(): Promise<void> {
  controller?.abort();
  const current = ++requestId;
  if (dateError.value) {
    loading.value = false;
    updating.value = false;
    return;
  }
  controller = new AbortController();
  if (total.value === null) loading.value = true;
  else updating.value = true;
  error.value = '';
  try {
    const filters = query();
    const tileFilters = query(false);
    const [page, counts, views] = await Promise.all([
      getIssues({ ...filters, signal: controller.signal }),
      getIssueSummary({ ...tileFilters, signal: controller.signal }),
      reportedOnly.value
        ? null
        : Promise.all([
            getIssueSummary({
              scope: 'open',
              data_domain_ids: scopedDomainIds.value,
              owner_id: props.ownerId,
              reported_by_me: props.reportedOnly || undefined,
              signal: controller.signal,
            }),
            getIssueSummary({
              scope: 'open',
              owned_by_me: true,
              data_domain_ids: scopedDomainIds.value,
              owner_id: props.ownerId,
              reported_by_me: props.reportedOnly || undefined,
              signal: controller.signal,
            }),
            getIssueSummary({
              scope: 'open',
              reported_by_me: true,
              data_domain_ids: scopedDomainIds.value,
              owner_id: props.ownerId,
              signal: controller.signal,
            }),
            getIssueSummary({
              scope: props.ownerId ? 'open' : 'closed',
              data_domain_ids: scopedDomainIds.value,
              owner_id: props.ownerId,
              reported_by_me: props.reportedOnly || undefined,
              signal: controller.signal,
            }),
          ]),
    ]);
    if (current !== requestId) return;
    if (page.total && state.value.page > Math.ceil(page.total / pageSize)) {
      change({ page: Math.ceil(page.total / pageSize) }, false);
      return;
    }
    list.value = page.items;
    total.value = page.total;
    metrics.value = counts;
    tabCounts.value = views
      ? {
          all: views[0].total,
          assigned: views[1].total,
          reported: views[2].total,
          closed: views[3].total,
        }
      : null;
  } catch (cause) {
    if (current === requestId && !(cause instanceof DOMException && cause.name === 'AbortError'))
      error.value = cause instanceof Error ? cause.message : 'Issues could not be loaded.';
  } finally {
    if (current === requestId) {
      loading.value = false;
      updating.value = false;
    }
  }
}
async function loadOptions(): Promise<void> {
  optionsLoading.value = true;
  optionsError.value = '';
  try {
    const [options, hierarchy] = await Promise.all([
      getIssueFilterOptions(),
      showDomainFilter.value ? listDomains() : Promise.resolve([]),
    ]);
    filterOptions.value = options;
    domainHierarchy.value = hierarchy;
  } catch {
    optionsError.value = 'Issue filter options could not be loaded.';
  } finally {
    optionsLoading.value = false;
  }
}
async function exportCsv(): Promise<void> {
  exportError.value = '';
  try {
    await downloadIssues({ ...query(), offset: undefined, limit: undefined });
  } catch (cause) {
    exportError.value = cause instanceof Error ? cause.message : 'Export failed.';
  }
}
async function findProducts(
  search: string,
  signal?: AbortSignal,
): Promise<AppSelectOption<number | null>[]> {
  // The reporting dialog can link a missing object to a real parent product.
  const page = await queryDataProducts({
    search,
    domainIds: props.domainId ? [String(props.domainId)] : undefined,
    limit: 20,
    signal,
  });
  const next = new Map(products.value);
  for (const product of page.items) next.set(product.id, product);
  products.value = next;
  const rights = await getEffectiveCapabilitiesForDomains(
    'data_issue',
    page.items.map((product) => product.domain_id).filter((id): id is number => !!id),
  );
  const allowed = new Set(
    rights.items.filter((item) => item.capabilities.create).map((item) => item.resource_id),
  );
  return page.items
    .filter((product) => product.domain_id && allowed.has(product.domain_id))
    .map((product) => ({
      value: product.id,
      label: product.name,
      description: product.domain_name,
    }));
}
function openReport(): void {
  if (!contributions.allowed.value) return;
  selectedProductId.value = null;
  selectingProduct.value = true;
  void nextTick(() => productDialog.value?.showModal());
}
function continueReport(): void {
  if (!selectedProduct.value) return;
  productDialog.value?.close();
  selectingProduct.value = false;
  reporting.value = true;
}
function reported(): void {
  reporting.value = false;
  void load();
  void loadOptions();
}
watch(
  () =>
    [
      props.routeQuery,
      props.domainId,
      props.ownerId,
      props.reportedOnly,
      props.reporterId,
    ] as const,
  ([routeQuery, domainId, ownerId, reportedOnly, reporterId], previous) => {
    if (reporterId !== previous?.[4]) {
      list.value = [];
      total.value = null;
      metrics.value = null;
    }
    state.value = readState(domainId || ownerId || reportedOnly ? '' : routeQuery);
    if (props.reporterId) {
      state.value.view = 'all';
      state.value.owner = null;
      state.value.unassigned = false;
      if (state.value.tile === 'unassigned') state.value.tile = '';
    }
    searchText.value = state.value.q;
    void load();
  },
  { immediate: true },
);
void loadOptions();
onBeforeUnmount(() => {
  controller?.abort();
  if (searchTimer) clearTimeout(searchTimer);
});
// Global intake remains available whenever at least one domain accepts reports.
const contributions = useContributionAccess('data_issue', () => ({ domainId: props.domainId }));

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() =>
  Object.entries(viewLabels).map(([id, label]) => ({
    id,
    label,
    controlId: `issue-view-${id}`,
    count: tabCounts.value?.[id as View],
    href: `#${routeFor({ ...state.value, view: id as View, tile: '', statuses: [], page: 1 })}`,
  })),
);
</script>

<template>
  <MarketplacePage
    @breadcrumb-navigate="(route) => emit('navigate', route)"
    :embedded="!!(domainId || ownerId || reporterId)"
    class="data-issues-page"
    :class="{
      'data-issues-page--embedded': !!domainId || !!ownerId || !!reporterId,
      'data-issues-page--owner': !!ownerId || !!reportedOnly,
    }"
    hero-family="data-issue"
    background="image"
    :hero-visible="!domainId && !ownerId && !reporterId"
    title-id="data-issues-title"
    hero-class="issues-hero"
    :breadcrumbs="[{ label: reportedOnly ? 'My issues' : 'Data issues', current: true }]"
    ><template #header
      ><MarketplacePageHeader
        hero-family="data-issue"
        embedded
        variant="banner"
        :title="reportedOnly ? 'My issues' : 'Data issues'"
        title-id="data-issues-title"
        :description="
          reportedOnly
            ? 'Track the data concerns you have submitted.'
            : 'Track ownership, resolve problems and close data gaps.'
        "
        :show-brand-statement="true"
        brand-message="Clear ownership. Lasting resolution."
    /></template>
    <div class="issues-content">
      <MarketplacePageNavigation
        v-if="!ownerId && !reportedOnly"
        class="issues-views"
        scope="page"
        aria-label="Issue views"
        :items="pageNavigationItems"
        :active-id="state.view"
        mode="links"
        @select="
          (id, event) => {
            event.preventDefault();
            setView(id as View);
          }
        "
      />
      <div class="issues-layout">
        <MarketplaceFilterPanel
          id="issue-filter-panel"
          class="issues-filters"
          heading-id="issues-filter-heading"
          :active-count="activeFilters.length"
          aria-label="Issue filters"
          @clear="resetFilters"
        >
          <p v-if="optionsError" role="alert">
            {{ optionsError }}
            <button type="button" class="text-link" @click="loadOptions">
              Retry filter options
            </button>
          </p>
          <div v-if="reporterId" class="issues-field marketplace-filter-panel__field">
            <strong>Reported by</strong>
            <span>{{ reporterName || `User ${reporterId}` }} (locked)</span>
          </div>
          <div v-if="showDomainFilter" class="issues-field marketplace-filter-panel__field">
            <DomainFilterDropdown
              id="issues-domains"
              :model-value="state.domains.map(String)"
              :options="domainFilterOptions"
              selection-mode="multiple"
              :disabled="optionsLoading || !!optionsError"
              :disabled-reason="optionsError || (optionsLoading ? 'Loading data domains...' : '')"
              @update:model-value="change({ domains: $event.map(Number) })"
            />
          </div>
          <div class="issues-field marketplace-filter-panel__field">
            <label for="issues-categories-trigger">Issue type</label>
            <FilterDropdown
              id="issues-categories"
              label="Issue type"
              :display-label="
                state.categories.length || state.unclassified ? 'Selected types' : 'All types'
              "
              :icon="ClipboardCheck"
              :model-value="[...state.categories, ...(state.unclassified ? ['UNCLASSIFIED'] : [])]"
              :options="categoryFilterOptions"
              :open="openFilter === 'categories'"
              immediate
              @update:model-value="
                change({
                  categories: $event.filter((value) => value !== 'UNCLASSIFIED'),
                  unclassified: $event.includes('UNCLASSIFIED'),
                })
              "
              @update:open="openFilter = $event ? 'categories' : null"
            />
          </div>
          <fieldset class="issues-field marketplace-filter-panel__field">
            <legend>Severity</legend>
            <label
              class="marketplace-filter-panel__option"
              v-for="severity in severities"
              :key="severity"
              ><input
                type="checkbox"
                :checked="state.severities.includes(severity)"
                @change="toggle('severities', severity)"
              />{{ titleCase(severity) }}</label
            >
          </fieldset>
          <div class="issues-field marketplace-filter-panel__field">
            <label for="issues-statuses-trigger">Status</label>
            <FilterDropdown
              id="issues-statuses"
              label="Status"
              :display-label="
                state.statuses.length
                  ? 'Selected statuses'
                  : reportedOnly
                    ? 'All statuses'
                    : state.view === 'closed'
                      ? 'Closed'
                      : 'All open statuses'
              "
              :icon="Clock3"
              :model-value="state.statuses"
              :options="statusFilterOptions"
              :open="openFilter === 'statuses'"
              immediate
              @update:model-value="change({ statuses: $event })"
              @update:open="openFilter = $event ? 'statuses' : null"
            />
          </div>
          <div
            v-if="!ownerId && !reportedOnly"
            class="issues-field marketplace-filter-panel__field"
          >
            <AppSelect
              id="issues-owner"
              label="Owner"
              :model-value="state.owner"
              :options="ownerOptions"
              searchable
              @update:model-value="change({ owner: $event, unassigned: false })"
            /><label class="marketplace-filter-panel__option"
              ><input
                type="checkbox"
                :checked="state.unassigned"
                @change="
                  change({ unassigned: ($event.target as HTMLInputElement).checked, owner: null })
                "
              />Unassigned only</label
            >
          </div>
          <div class="issues-field marketplace-filter-panel__field">
            <AppSelect
              id="issues-date-field"
              label="Dates"
              :model-value="state.dateField"
              :options="dateFieldOptions"
              @update:model-value="change({ dateField: $event })"
            />
            <div class="issues-date-row">
              <MarketplaceDateField
                id="issues-date-from"
                label="From"
                :model-value="state.from"
                @update:model-value="change({ from: $event })"
              />
              <MarketplaceDateField
                id="issues-date-to"
                label="To"
                :model-value="state.to"
                @update:model-value="change({ to: $event })"
              />
            </div>
            <p v-if="dateError" class="issues-error" role="alert">{{ dateError }}</p>
            <label class="marketplace-filter-panel__option"
              ><input
                type="checkbox"
                :checked="state.overdue"
                :disabled="state.view === 'closed'"
                @change="change({ overdue: ($event.target as HTMLInputElement).checked })"
              />Overdue only</label
            >
          </div>
          <div v-if="state.view === 'closed'" class="issues-field marketplace-filter-panel__field">
            <AppSelect
              id="issues-outcome"
              label="Closure outcome"
              :model-value="state.outcome"
              :options="outcomeOptions"
              @update:model-value="change({ outcome: $event })"
            />
          </div>
          <template #footer
            ><p class="issues-filter-help">
              <Info class="issues-filter-help__icon" aria-hidden="true" />
              <span>Filters apply to the list and counts.</span>
            </p>
          </template>
        </MarketplaceFilterPanel>
        <section class="issues-card" aria-labelledby="issues-list-heading">
          <header class="issues-card__header">
            <div>
              <h2 id="issues-list-heading" aria-live="polite">{{ heading }}{{ filteredCount }}</h2>
              <p>
                {{
                  reporterId
                    ? 'Follow progress on the data concerns reported by this user.'
                    : reportedOnly
                      ? 'Follow progress on the data concerns you submitted.'
                      : 'Prioritise remediation across data products, assets and business terms.'
                }}
              </p>
            </div>
            <div class="issues-actions">
              <button
                type="button"
                class="issues-button issues-button--secondary"
                :disabled="loading || !!dateError"
                @click="exportCsv"
              >
                <Download :size="17" aria-hidden="true" />Export</button
              ><button
                type="button"
                class="issues-button issues-button--primary"
                v-if="contributions.allowed.value"
                @click="openReport"
              >
                <Plus :size="19" aria-hidden="true" />Report an issue
              </button>
            </div>
          </header>
          <p v-if="exportError" role="alert" class="issues-error">{{ exportError }}</p>
          <div v-if="state.view !== 'closed'" class="issues-metrics" aria-label="Issue counts">
            <button
              v-for="tile in [
                {
                  key: 'open',
                  icon: ClipboardCheck,
                  count: metrics?.total,
                  label: reportedOnly ? 'All' : 'Open',
                },
                {
                  key: 'unassigned',
                  icon: UserRound,
                  count: metrics?.unassigned,
                  label: 'Unassigned',
                },
                { key: 'overdue', icon: AlertTriangle, count: metrics?.overdue, label: 'Overdue' },
                {
                  key: 'verification',
                  icon: CalendarClock,
                  count: metrics?.awaiting_verification,
                  label: 'Awaiting verification',
                },
              ] as const"
              :key="tile.key"
              v-show="tile.key !== 'unassigned' || (!ownerId && !reportedOnly)"
              type="button"
              class="issues-metric"
              :aria-pressed="state.tile === tile.key"
              @click="setTile(tile.key)"
            >
              <component :is="tile.icon" :size="26" aria-hidden="true" /><span
                ><strong>{{ tile.count ?? '—' }}</strong
                >{{ tile.label }}</span
              >
            </button>
          </div>
          <div v-else-if="metrics" class="issues-closed-counts">
            <span v-for="outcome in outcomes" :key="outcome"
              >{{ titleCase(outcome) }}
              <strong>{{ metrics.by_closure_outcome[outcome] ?? 0 }}</strong></span
            >
          </div>
          <div class="issues-toolbar">
            <MarketplaceSearchField
              id="issue-search"
              class="issues-search"
              label="Search issues"
              placeholder="Search by issue ID, title or affected entity…"
              :model-value="searchText"
              :max-length="100"
              compact
              @update:model-value="onSearch"
            />
            <div class="issues-sort">
              <span>Sort:</span>
              <AppSelect
                id="issues-sort"
                label="Sort issues"
                label-hidden
                size="compact"
                :model-value="state.sort"
                :options="sortOptions"
                @update:model-value="change({ sort: $event })"
              />
            </div>
          </div>
          <div
            v-if="activeFilters.length"
            class="issues-active-filters"
            aria-label="Active filters"
          >
            <button
              v-for="filter in activeFilters"
              :key="filter.key"
              type="button"
              :aria-label="`Remove ${filter.label} filter`"
              @click="removeFilter(filter.key)"
            >
              {{ filter.label }} <X :size="13" aria-hidden="true" />
            </button>
          </div>
          <p v-if="updating" class="issues-updating" role="status">Updating issues…</p>
          <p v-if="error" class="issues-error" role="alert">
            {{ error }} <button type="button" @click="load">Retry</button>
          </p>
          <div v-if="loading" class="issues-skeleton" role="status" aria-label="Loading issues">
            <span v-for="n in 6" :key="n"></span>
          </div>
          <div v-else-if="!error && total === 0" class="issues-empty marketplace-empty-panel">
            <ClipboardCheck :size="30" aria-hidden="true" />
            <h3 class="marketplace-empty-heading">
              {{
                activeFilters.length || state.q
                  ? 'No data issues match your filters'
                  : reporterId
                    ? 'No data issues reported by this user yet'
                    : reportedOnly
                      ? 'No issues reported by you yet'
                      : ownerId
                        ? 'No open data issues assigned to you'
                        : domainId
                          ? `No issues in ${domainName || 'this domain'} yet`
                          : 'No accessible issues yet'
              }}
            </h3>
            <p class="marketplace-empty-description">
              {{
                activeFilters.length || state.q
                  ? 'Try another search or clear your filters.'
                  : contributions.allowed.value
                    ? 'Report a data concern to start tracking it.'
                    : 'Reported data concerns appear here when they are visible in this view.'
              }}
            </p>
            <button v-if="activeFilters.length || state.q" type="button" @click="resetFilters">
              Clear all</button
            ><button v-else-if="contributions.allowed.value" type="button" @click="openReport">
              Report an issue
            </button>
          </div>
          <div v-else class="issues-table-wrap">
            <table class="issues-table">
              <caption class="sr-only">
                Issues matching the selected view and filters
              </caption>
              <thead>
                <tr>
                  <th scope="col">Issue</th>
                  <th scope="col">Domain</th>
                  <th scope="col">Type</th>
                  <th scope="col">Severity</th>
                  <th scope="col">Status</th>
                  <th scope="col">Owner</th>
                  <th scope="col">Due date</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="issue in list" :key="issue.id">
                  <td>
                    <a
                      :href="`#data-issues/${issue.id}`"
                      @click.prevent="emit('navigate', `data-issues/${issue.id}`)"
                      >{{ issue.title }}</a
                    ><span>{{
                      issue.primary_subject
                        ? `${issue.primary_subject.name} · ${titleCase(issue.primary_subject.subject_type)}`
                        : 'No primary subject'
                    }}</span>
                  </td>
                  <td>{{ issue.data_domain.name }}</td>
                  <td>{{ categoryLabel(issue.category ?? '') }}</td>
                  <td>
                    <span class="issues-badge" :data-severity="issue.severity">{{
                      titleCase(issue.severity)
                    }}</span>
                  </td>
                  <td>
                    <span class="issues-badge" :data-status="issue.status">{{
                      statusLabel(issue.status)
                    }}</span>
                  </td>
                  <td>{{ issue.owner?.name ?? 'Unassigned' }}</td>
                  <td>
                    {{ dateLabel(issue.target_at)
                    }}<small v-if="issue.overdue" class="issues-overdue">Overdue</small>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <footer v-if="!loading && !error && total !== null" class="issues-pagination">
            <p>{{ visibleRange }}</p>
            <nav v-if="pageCount > 1" aria-label="Issue result pages">
              <button
                type="button"
                :disabled="state.page === 1"
                aria-label="Previous page"
                @click="change({ page: state.page - 1 }, false)"
              >
                ‹</button
              ><button
                v-for="page in visiblePages"
                :key="page"
                type="button"
                :aria-current="page === state.page ? 'page' : undefined"
                @click="change({ page }, false)"
              >
                {{ page }}</button
              ><button
                type="button"
                :disabled="state.page === pageCount"
                aria-label="Next page"
                @click="change({ page: state.page + 1 }, false)"
              >
                ›
              </button>
            </nav>
          </footer>
        </section>
      </div>
    </div>
    <dialog
      ref="productDialog"
      class="issues-product-dialog"
      aria-labelledby="issue-parent-title"
      @close="selectingProduct = false"
    >
      <h2 id="issue-parent-title">Choose an affected data product</h2>
      <p>Report missing data against an existing parent product and its Data Domain.</p>
      <AppSelect
        id="issue-parent-product"
        v-model="selectedProductId"
        label="Data product"
        :options="[]"
        searchable
        :remote-search="findProducts"
        placeholder="Search data products"
      />
      <div class="issues-product-dialog__actions">
        <button type="button" @click="productDialog?.close()">Cancel</button
        ><button type="button" :disabled="!selectedProduct" @click="continueReport">
          Continue
        </button>
      </div>
    </dialog>
    <ReportIssueDialog
      v-if="reporting && selectedProduct"
      :subject="{ subject_type: 'data_product', subject_id: selectedProduct.id, role: 'PRIMARY' }"
      :subject-name="selectedProduct.name"
      :domain-id="selectedProduct.domain_id"
      :domain-name="selectedProduct.domain_name"
      :candidate-product-id="selectedProduct.id"
      @close="reporting = false"
      @reported="reported"
  /></MarketplacePage>
</template>

<style scoped>
.data-issues-page {
  color: var(--fg-primary);
  min-width: 0;
}
.data-issues-page :deep(.marketplace-page-header) {
  margin-bottom: 0;
}
.issues-content {
  padding-bottom: var(--space-6);
}
.data-issues-page--embedded .issues-content {
  max-width: none;
  padding-inline: 0;
}
.issues-layout {
  display: grid;
  grid-template-columns: var(--layout-sidebar-compact) minmax(0, 1fr);
  gap: var(--layout-column-gap);
  align-items: start;
}
.issues-card {
  min-width: 0;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  padding: var(--space-5);
}
.issues-card__header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: var(--space-4);
  margin-bottom: var(--space-4);
}
.issues-card h2 {
  margin: 0;
  font-size: var(--font-size-section-heading);
  line-height: 1.3;
  color: var(--fg-heading);
}
.issues-card__header p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
}
.issues-actions {
  display: flex;
  gap: var(--space-2);
  flex-wrap: wrap;
}
.issues-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  min-height: var(--form-control-height);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  border: var(--border-width) solid var(--standard-action-border);
  font: inherit;
  font-weight: 600;
  cursor: pointer;
}
/* Keep the report action white and readable in both marketplace themes. */
.issues-button--primary {
  background: var(--neutral-000);
  color: var(--workspace-navy);
}
.issues-button--primary:hover:not(:disabled) {
  background: var(--neutral-100);
}
.issues-button--secondary {
  background: var(--bg-surface);
  color: var(--fg-heading);
}
.issues-button--secondary:hover:not(:disabled) {
  background: var(--standard-action-hover-background);
}
.issues-button:disabled {
  /* Disabled controls remain legible without enabling their actions. */
  opacity: 1;
  cursor: not-allowed;
}
.issues-metrics {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-3);
  margin-bottom: var(--space-4);
}
.data-issues-page--owner .issues-metrics {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}
.issues-metric {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  min-width: 0;
  min-height: 4.5rem;
  padding: var(--space-3);
  border: var(--border-width) solid transparent;
  border-radius: var(--radius-md);
  background: var(--bg-canvas);
  color: var(--fg-primary);
  text-align: left;
  cursor: pointer;
}
.issues-metric:first-child {
  background: var(--entity-data-domain-background);
}
.issues-metric:nth-child(3) svg {
  color: var(--status-danger);
}
.issues-metric svg {
  flex: none;
  color: var(--entity-data-domain-color);
}
.issues-metric strong {
  display: block;
  font-size: var(--font-size-section-heading);
  line-height: 1.1;
}
.issues-metric span {
  min-width: 0;
  font-size: var(--font-size-small);
}
.issues-metric[aria-pressed='true'] {
  border-color: var(--entity-data-domain-color);
  box-shadow: 0 0 0 1px var(--entity-data-domain-color);
}
.issues-closed-counts {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin-bottom: var(--space-4);
}
.issues-closed-counts span {
  padding: var(--space-2) var(--space-3);
  background: var(--bg-canvas);
  border-radius: var(--radius-md);
}
.issues-toolbar {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  margin-bottom: var(--space-3);
}
.issues-search {
  flex: 1;
  min-width: 0;
}
.issues-sort {
  display: flex;
  align-items: center;
  flex: none;
  gap: var(--space-2);
  color: var(--fg-secondary);
}
.issues-sort :deep(.app-select) {
  min-width: 8rem;
}
.issues-search:focus-within {
  border-color: var(--focus-ring);
  outline: none;
  box-shadow: none;
}
.issues-sort :deep(.app-select--open .app-select__trigger),
.issues-field :deep(.app-select--open .app-select__trigger) {
  border-color: var(--border-hover);
  outline: none;
  box-shadow: none;
}
.issues-sort :deep(.app-select__trigger:focus-visible),
.issues-field :deep(.app-select__trigger:focus-visible) {
  border-color: var(--focus-ring);
  outline: none;
  box-shadow: 0 0 0 1px var(--focus-ring);
}
.issues-active-filters {
  display: flex;
  gap: var(--space-2);
  flex-wrap: wrap;
  margin-bottom: var(--space-3);
}
.issues-active-filters button {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  border: var(--border-width) solid var(--standard-action-border);
  border-radius: 999px;
  padding: var(--space-1) var(--space-2);
  background: var(--entity-data-domain-background);
  color: var(--fg-primary);
  cursor: pointer;
}
.issues-table-wrap {
  max-width: 100%;
  overflow-x: auto;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
}
.issues-table {
  /* Keep issue rows at the same reading scale as catalogue metadata. */
  width: 100%;
  min-width: 49rem;
  border-collapse: collapse;
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.issues-table th {
  padding: var(--space-2) var(--space-3);
  background: var(--bg-canvas);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
  text-align: left;
  white-space: nowrap;
}
.issues-table td {
  padding: var(--space-2) var(--space-3);
  border-top: var(--border-width) solid var(--border-default);
  vertical-align: middle;
}
.issues-table tbody tr:hover {
  background: var(--bg-subtle);
}
.issues-table td:first-child {
  width: 27%;
  min-width: 11rem;
}
.issues-table td:first-child span {
  display: block;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
}
.issues-table td:first-child a {
  display: block;
  color: var(--fg-heading);
  font-weight: var(--font-weight-semibold);
  text-decoration: none;
  overflow-wrap: anywhere;
}
.issues-table td:first-child a:hover {
  color: var(--link-hover);
  text-decoration: underline;
}
.issues-badge {
  /* Status and severity support the issue title without competing with it. */
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 1.5rem;
  padding: 0 var(--space-2);
  border-radius: 999px;
  background: var(--bg-canvas);
  color: var(--fg-primary);
  font-size: var(--font-size-badge);
  font-weight: var(--font-weight-semibold);
  white-space: nowrap;
}
.issues-badge[data-severity='critical'] {
  background: var(--status-danger-bg);
  color: var(--status-danger);
}
.issues-badge[data-severity='high'],
.issues-badge[data-severity='medium'] {
  background: var(--status-warning-bg);
  color: var(--status-warning);
}
.issues-badge[data-status='VERIFICATION'] {
  background: var(--entity-data-domain-background);
  color: var(--entity-data-domain-color);
}
.issues-badge[data-status='CLOSED'] {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.issues-overdue {
  display: block;
  color: var(--status-danger);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
}
.issues-pagination {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
  margin-top: var(--space-4);
  color: var(--fg-secondary);
}
.issues-pagination p {
  margin: 0;
}
.issues-pagination nav {
  display: flex;
  gap: var(--space-1);
}
.issues-pagination button {
  min-width: 2rem;
  min-height: 2rem;
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--fg-primary);
  cursor: pointer;
}
.issues-pagination button[aria-current='page'] {
  background: var(--action-bg);
  color: var(--action-text);
}
.issues-pagination button:disabled {
  opacity: 1;
  cursor: not-allowed;
}
.issues-field {
  display: grid;
  gap: var(--space-2);
  margin: 0;
  border: 0;
  padding: 0;
}
.issues-field input[type='checkbox'] {
  accent-color: var(--entity-data-domain-color);
  width: 1rem;
  height: 1rem;
}
.issues-date-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-2);
}
.issues-filter-help {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: 0;
}
.issues-filter-help__icon {
  /* A consistent outline icon stays aligned and readable beside the filter guidance. */
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  flex-shrink: 0;
  color: var(--entity-data-domain-color);
}
.issues-skeleton {
  display: grid;
  gap: var(--space-2);
}
.issues-skeleton span {
  height: 3.75rem;
  border-radius: var(--radius-md);
  background: var(--bg-canvas);
}
.issues-empty {
  color: var(--fg-secondary);
}
.issues-empty svg {
  color: var(--entity-data-domain-color);
}

.issues-empty button,
.issues-error button {
  border: 0;
  background: none;
  color: var(--entity-data-domain-color);
  font: inherit;
  font-weight: 600;
  cursor: pointer;
}
.issues-error {
  color: var(--status-danger);
}
.issues-updating {
  color: var(--fg-secondary);
}
.issues-product-dialog {
  width: min(32rem, calc(100vw - 2rem));
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
}
.issues-product-dialog h2 {
  margin: 0;
  color: var(--fg-heading);
}
.issues-product-dialog__actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-2);
  margin-top: var(--space-5);
}
.issues-product-dialog__actions button {
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  cursor: pointer;
}
.issues-product-dialog__actions button:last-child {
  background: var(--action-bg);
  color: var(--action-text);
}
.issues-product-dialog__actions button:disabled {
  opacity: 1;
  cursor: not-allowed;
}
.data-issues-page :is(.issues-button, .issues-metric, .issues-pagination button):focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: 2px;
}
@media (max-width: 1050px) {
  .issues-layout {
    grid-template-columns: 17rem minmax(0, 1fr);
  }
  .issues-metrics {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .data-issues-page--owner .issues-metrics {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 900px) {
  .issues-layout {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 760px) {
  .issues-content {
    padding: 0 var(--space-4) var(--space-5);
  }
  .issues-card {
    padding: var(--space-3);
  }
  .issues-card__header {
    flex-direction: column;
  }
  .issues-actions {
    width: 100%;
  }
  .issues-toolbar {
    align-items: stretch;
    flex-direction: column;
  }
  .issues-sort {
    justify-content: flex-end;
  }
}
</style>

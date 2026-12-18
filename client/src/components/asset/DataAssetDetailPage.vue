<script setup lang="ts">
import { parseUtcTimestamp } from '../../utils/relativeDateTime';
import { experienceEnabled } from '../../services/experienceState';
import { useContributionAccess } from '../../composables/useContributionAccess';
import SourceViewDefinition from './SourceViewDefinition.vue';
import MarketplacePage from '../shared/MarketplacePage.vue';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import MarketplaceNotFound from '../shared/MarketplaceNotFound.vue';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import MarketplaceActionsMenu from '../shared/MarketplaceActionsMenu.vue';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import DocumentFields from './DocumentFields.vue';
import DescriptionPreview from '../shared/DescriptionPreview.vue';
import ClassificationCard from '../classification/ClassificationCard.vue';
import ClassificationBadge from '../classification/ClassificationBadge.vue';
import { useClassifications } from '../../composables/useClassifications';
import { classificationKey } from '../../services/classifications';
import CommentsSection from '../comments/CommentsSection.vue';
import TagsCard from '../tags/TagsCard.vue';
import { lazyComponent } from '../shared/lazyComponent';
import { computed, nextTick, ref, shallowRef, watch } from 'vue';
import { requestUnsavedAction } from '../../composables/useUnsavedChanges';
import { getDomain } from '../../services/domains';
import {
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  Download,
  Upload,
  Flag,
  Pencil,
  Columns3,
  Database,
  Code2,
  CircleSlash,
  MessageCircle,
  Table2,
  Search,
  Users,
} from '@lucide/vue';
import { getEffectiveCapabilities } from '../../services/authorization';
import { ApiError, type User } from '../../services/auth';
import { anonymousVisitor } from '../../services/accessState';
import ReportIssueDialog from '../data_issues/ReportIssueDialog.vue';
import IssueReportConfirmation from '../data_issues/IssueReportConfirmation.vue';
import type { IssueDetail } from '../../services/dataIssues';
import {
  assetStatusLabels,
  getAsset,
  listAssetRelationships,
  type AssetDetail,
  type AssetRelationship,
  type AssetRelationshipDirection,
} from '../../services/assets';
import AppBreadcrumb from '../shared/AppBreadcrumb.vue';
import { assetBreadcrumbs } from './assetBreadcrumbs';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import UserLink from '../shared/UserLink.vue';
import InitialsAvatar from '../shared/InitialsAvatar.vue';
import AssetTypeIcon from './AssetTypeIcon.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import DataAssetHierarchyCard from './DataAssetHierarchyCard.vue';
import AssetDataProductCards from './AssetDataProductCards.vue';
import AssetOwnershipPanel from './AssetOwnershipPanel.vue';
import AssetQualitySummaryCard from '../data_quality/AssetQualitySummaryCard.vue';
import { listAssetBusinessTermSummaries } from '../../services/assetBusinessTerms';
import type { AssetBusinessTermSummary } from '../../services/generated/asset_business_term_summary';
import { getAssetExplorer } from '../../services/dataExplorer';
import { useAssetQualityAggregate } from '../../composables/useAssetQualityAggregate';

// Load each page or advanced panel only when navigation makes it visible.
const AssetDefinitionImportDialog = lazyComponent(
  () => import('./AssetDefinitionImportDialog.vue'),
);
const ManualAssetEditor = lazyComponent(() => import('./ManualAssetEditor.vue'));
const AssetLineagePanel = lazyComponent(() => import('./AssetLineagePanel.vue'));
const DataExplorer = lazyComponent(() => import('../explorer/DataExplorer.vue'));
const AssetHistory = lazyComponent(() => import('./AssetHistory.vue'));
const AssetDataQualityPanel = lazyComponent(
  () => import('../data_quality/AssetDataQualityPanel.vue'),
);

const props = defineProps<{
  assetId: number;
  currentUserIsAdmin?: boolean;
  currentUser?: User;
  routeQuery?: string;
  lineageCreated?: boolean;
}>();
const emit = defineEmits<{ edit: [] }>();
// Resolve custody for the current resource every time the detail page is loaded.
const canManage = ref(false);
const canMap = ref(false);
// Excel actions follow the selected physical hierarchy and existing editing authority.
const definitionsOpen = ref(false);
const definitionsPending = ref(false);
const definitionsNotice = ref('');
const definitionsError = ref('');
const supportsDefinitions = computed(
  () =>
    !!asset.value &&
    ['catalog', 'database', 'schema', 'table', 'view', 'column'].includes(
      asset.value.asset_type.code,
    ),
);
const canExportDefinitions = computed(
  () => supportsDefinitions.value && !!props.currentUser && !anonymousVisitor.value,
);
async function exportDefinitions() {
  // Start the file download immediately and keep any failure on the current Asset page.
  if (!asset.value || definitionsPending.value) return;
  definitionsPending.value = true;
  definitionsError.value = '';
  definitionsNotice.value = '';
  try {
    // Excel transport is needed only after the steward chooses the workbook action.
    const { exportAssetDefinitions } = await import('../../services/assetDefinitions');
    await exportAssetDefinitions(asset.value.id);
  } catch (caught) {
    definitionsError.value =
      caught instanceof Error ? caught.message : 'Definitions could not be exported.';
  } finally {
    definitionsPending.value = false;
  }
}
async function definitionsImported(updated: number) {
  // Refresh the displayed definition after the complete batch has been committed.
  definitionsOpen.value = false;
  definitionsNotice.value = `${updated} definitions imported successfully.`;
  await loadAsset();
}
// Reporting follows the enabled-member intake policy, separately from Asset edit authority.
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
  // Use the saved issue reference and server routing result for confirmation.
  reportOpen.value = false;
  issueConfirmation.value = issue;
}
type DetailTab =
  | 'overview'
  | 'ownership'
  | 'properties'
  | 'relationships'
  | 'data-product'
  | 'lineage'
  | 'explorer'
  | 'history'
  | 'data-quality';
// Defer Asset-only URL parsing until this page opens.
const routeTab = computed<DetailTab>(() => {
  const tab = new URLSearchParams(props.routeQuery ?? '').get('tab');
  if (tab === 'history' && supportsDefinitions.value) return 'history';
  return tab === 'explorer' || tab === 'lineage' || tab === 'data-quality' ? tab : 'overview';
});
type RelationshipState = {
  items: AssetRelationship[];
  total: number;
  offset: number;
  loading: boolean;
  error: string;
};

const pageSize = 10;
const directions = ['incoming', 'outgoing'] as const;
const asset = shallowRef<AssetDetail | null>(null);
const effectiveQuality = useAssetQualityAggregate(() =>
  experienceEnabled('quality_remediation_enabled') ? (asset.value?.id ?? null) : null,
);
const {
  assessment: aggregate,
  loading: aggregateLoading,
  error: aggregateError,
  load: loadAggregate,
} = effectiveQuality;
const activeTab = ref<DetailTab>('overview');
const qualityVisited = ref(false);
const loading = ref(true);
const notFound = ref(false);
const accessDenied = ref(false);
const error = ref('');
const emptyRelationshipState = (): Record<'incoming' | 'outgoing', RelationshipState> => ({
  incoming: { items: [], total: 0, offset: 0, loading: false, error: '' },
  outgoing: { items: [], total: 0, offset: 0, loading: false, error: '' },
});
const relationships = shallowRef(emptyRelationshipState());
const containedAssets = shallowRef<RelationshipState>({
  items: [],
  total: 0,
  offset: 0,
  loading: false,
  error: '',
});
let containedAssetRequest = 0;
let requestNumber = 0;
const relationshipRequestNumbers = { incoming: 0, outgoing: 0 };

const assetName = computed(() => asset.value?.display_name || asset.value?.name || '');
// Ownership identity stays tied to the effective accountable person, including inherited assignments.
const effectiveOwnerName = computed(() => {
  const owner = asset.value?.ownership?.effective?.owner;
  return owner ? [owner.firstname, owner.lastname].filter(Boolean).join(' ') || owner.username : '';
});
const containedInventory = computed(() => {
  const code = asset.value?.asset_type.code;
  if (code === 'catalog')
    return {
      label: 'Databases and schemas',
      regionLabel: 'Catalog databases and schemas',
      types: ['database', 'schema'],
      empty: 'No databases or schemas are linked to this catalog.',
    };
  if (code === 'database' || code === 'schema')
    return {
      label: 'Tables',
      regionLabel: 'Contained tables',
      types: ['table'],
      empty: `No tables are linked to this ${code}.`,
    };
  return null;
});
// The hero and card share the same loaded hierarchy, including omitted inaccessible ancestors.
const breadcrumbItems = computed(() =>
  assetBreadcrumbs(asset.value?.hierarchy ?? [], asset.value ? assetName.value : undefined),
);
// Display the persisted effective domain rather than inferring a view's assignment from its Source default.
const effectiveDomainName = ref('');
watch(
  () => asset.value?.effective_data_domain_id,
  async (id) => {
    effectiveDomainName.value = '';
    if (!id) return;
    try {
      const domain = await getDomain(id);
      if (asset.value?.effective_data_domain_id === id) effectiveDomainName.value = domain.name;
    } catch {
      // The recorded ID remains visible when the domain's name is unavailable.
    }
  },
);
const assignmentNames: Record<string, string> = {
  group_rule: 'Filter Group rule',
  group_default: 'Filter Group default',
  rule: 'Container mapping',
  explicit: 'Explicit Asset override',
  source_default: 'Source default',
};
const assignmentName = computed(
  () => assignmentNames[asset.value?.assignment_origin || ''] || 'Policy default',
);
const linkedProducts = computed(
  () => asset.value?.data_products ?? (asset.value?.data_product ? [asset.value.data_product] : []),
);
const relationshipCount = computed(
  () => relationships.value.incoming.total + relationships.value.outgoing.total,
);
// Document evidence is a capability carried by metadata, including document views, rather than a connector-name branch.
const documentStructure = computed(() => {
  if (['collection', 'field'].includes(asset.value?.asset_type.code ?? '')) return true;
  const owner = asset.value?.metadata_json?._source_sync;
  if (!owner || typeof owner !== 'object' || Array.isArray(owner)) return false;
  const properties = (owner as Record<string, unknown>).properties;
  return !!properties && typeof properties === 'object' && 'structure_complete' in properties;
});
// Files API values are persisted as source-owned properties instead of typed Asset attributes.
const displayedProperties = computed(() => {
  const properties = (asset.value?.attributes.items ?? []).map(({ attribute_type, value }) => ({
    code: attribute_type.code,
    label: attribute_type.name,
    value,
  }));
  if (asset.value?.asset_type.code !== 'file') return properties;
  const owner = asset.value.metadata_json?._source_sync;
  if (!owner || typeof owner !== 'object' || Array.isArray(owner)) return properties;
  const sourceProperties = (owner as Record<string, unknown>).properties;
  if (!sourceProperties || typeof sourceProperties !== 'object' || Array.isArray(sourceProperties))
    return properties;
  const provider = sourceProperties as Record<string, unknown>;

  const size = provider.file_size;
  if (typeof size === 'number' && Number.isSafeInteger(size) && size >= 0) {
    const value = new Intl.NumberFormat(undefined).format(size) + ' bytes';
    const current = properties.find((property) => property.code === 'file_size');
    if (!current) properties.push({ code: 'file_size', label: 'File Size', value });
    else if (current.value == null) current.value = value;
  }
  const timestamp = provider.last_modified;
  if (
    typeof timestamp === 'number' &&
    !properties.some((property) => property.code === 'last_modified')
  ) {
    const date = new Date(timestamp);
    if (!Number.isNaN(date.getTime())) {
      properties.push({
        code: 'last_modified',
        label: 'Last modified',
        value: formatDate(date.toISOString()),
      });
    }
  }
  return properties;
});
const tabs = computed(() => {
  const available: { id: DetailTab; label: string }[] = [{ id: 'overview', label: 'Overview' }];
  available.push({ id: 'ownership', label: 'Ownership' });
  if (displayedProperties.value.length || asset.value?.asset_type.code === 'view')
    available.push({ id: 'properties', label: 'Properties' });
  if (relationshipCount.value || relationshipError.value) {
    available.push({ id: 'relationships', label: 'Relationships' });
  }
  if (linkedProducts.value.length) available.push({ id: 'data-product', label: 'Data products' });
  if (
    asset.value &&
    ['table', 'view', 'column', 'collection'].includes(asset.value.asset_type.code)
  ) {
    available.push({ id: 'lineage', label: 'Lineage' });
  }
  if (experienceEnabled('quality_remediation_enabled'))
    available.push({ id: 'data-quality', label: 'Data quality' });
  available.push({ id: 'explorer', label: 'Data Explorer' });
  if (supportsDefinitions.value) available.push({ id: 'history', label: 'History' });
  return available;
});
const relationshipError = computed(
  () => relationships.value.incoming.error || relationships.value.outgoing.error,
);
const columnRelationships = computed<AssetRelationship[]>(() =>
  relationships.value.outgoing.items.filter(
    (item) =>
      item.relationship_type.code === 'contains' && item.target_asset.asset_type?.code === 'column',
  ),
);
// Search the retained column page without changing pagination or relationship scope.
const columnSearch = ref('');
const visibleColumns = computed(() => {
  const query = columnSearch.value.trim().toLocaleLowerCase();
  return columnRelationships.value.filter((item) =>
    [item.target_asset.name, item.target_asset.display_name].some((name) =>
      name?.toLocaleLowerCase().includes(query),
    ),
  );
});
// Resolve only the visible parent and column page; all rendered locations share this server result.
const classificationTarget = computed(() => ({
  target_type: 'DATA_ASSET' as const,
  target_id: props.assetId,
}));
const classificationBatch = useClassifications(() =>
  asset.value?.id === props.assetId && !relationships.value.outgoing.loading
    ? [
        classificationTarget.value,
        ...columnRelationships.value.map((item) => ({
          target_type: 'DATA_ASSET' as const,
          target_id: item.target_asset.id,
        })),
      ]
    : [],
);
const {
  items: classifications,
  loading: classificationsLoading,
  error: classificationsError,
} = classificationBatch;
const classification = computed(() =>
  classifications.value.get(classificationKey(classificationTarget.value)),
);
function columnClassification(id: number) {
  // Never infer a column's level locally; a missing response remains visibly unavailable.
  return classifications.value.get(`DATA_ASSET:${id}`);
}
// Only Tables and Views registered under an active Manual source offer the Column editor.
const editingColumns = ref(false);
const columnEditTrigger = ref<HTMLButtonElement>();
const columnEditNotice = ref('');
const manualColumnSource = computed(() => {
  const current = asset.value;
  const source = current?.source_system;
  return canManage.value &&
    current?.status !== 'archived' &&
    current?.external_id === null &&
    current.external_qualified_name?.startsWith(`manual://${source?.code}/`) &&
    ['table', 'view'].includes(current?.asset_type.code ?? '') &&
    source?.source_type === 'manual' &&
    source.is_active
    ? source
    : null;
});
function openColumnEditor() {
  // Enter an in-place full-width editor within the current Asset overview.
  columnEditNotice.value = '';
  editingColumns.value = true;
}
async function closeColumnEditor(count?: number) {
  // Return to the Columns card, preserving navigation and refreshing saved metadata.
  editingColumns.value = false;
  if (count) {
    columnEditNotice.value = count === 1 ? '1 Column saved.' : `${count} Columns saved.`;
    void loadRelationships('outgoing', relationships.value.outgoing.offset);
  }
  await nextTick();
  columnEditTrigger.value?.focus();
}
const showColumns = computed(
  () =>
    ['table', 'view'].includes(asset.value?.asset_type.code ?? '') &&
    columnRelationships.value.length > 0,
);
// Column overviews present the retained technical facts without fabricating missing measurements.
const isColumn = computed(() => asset.value?.asset_type.code === 'column');
const isTable = computed(() => asset.value?.asset_type.code === 'table');
const isContainer = computed(() =>
  ['database', 'schema'].includes(asset.value?.asset_type.code ?? ''),
);
const refinedOverview = computed(() => isColumn.value || isTable.value || isContainer.value);
// Container search applies only to the retained table page and leaves pagination intact.
const containedSearch = ref('');
const visibleContainedAssets = computed(() => {
  const query = containedSearch.value.trim().toLocaleLowerCase();
  return containedAssets.value.items.filter((item) =>
    [item.target_asset.name, item.target_asset.display_name].some((name) =>
      name?.toLocaleLowerCase().includes(query),
    ),
  );
});
const viewCount = ref<number | null>(null);
const viewsLoading = ref(false);
// Table summaries use recorded measurements and identify the loaded column page honestly.
const completeColumnPage = computed(() => relationships.value.outgoing.total <= pageSize);
const tableFacts = computed(() =>
  ['table_type', 'row_count'].map((code) => ({
    label: code === 'table_type' ? 'Table type' : 'Row count',
    value: propertyValue(
      asset.value?.attributes.items.find((item) => item.attribute_type.code === code)?.value ??
        'Not recorded',
    ),
  })),
);
const columnFacts = computed(() => {
  const values = new Map(
    asset.value?.attributes.items.map((item) => [item.attribute_type.code, item.value]) ?? [],
  );
  const nullable = values.get('nullable');
  return [
    { label: 'Data type', value: propertyValue(values.get('data_type')), icon: Database },
    { label: 'Native type', value: propertyValue(values.get('native_type')), icon: Code2 },
    {
      label: 'Nullability',
      value:
        nullable === false || nullable === 'false'
          ? 'Not nullable'
          : nullable === true || nullable === 'true'
            ? 'Nullable'
            : 'Not recorded',
      icon: CircleSlash,
    },
  ];
});
const columnDetails = computed(() =>
  ['precision', 'scale'].map((code) => ({
    label: code === 'precision' ? 'Precision' : 'Scale',
    value: propertyValue(
      asset.value?.attributes.items.find((item) => item.attribute_type.code === code)?.value,
    ),
  })),
);

function propertyValue(value: unknown): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
}

function propertyFor(relationship: AssetRelationship, code: string): string | null {
  const property = relationship.target_asset.attributes?.items.find(
    (item) => item.attribute_type.code === code && item.value !== null,
  );
  return property ? propertyValue(property.value) : null;
}

function formatDate(value: string | null | undefined): string | null {
  if (!value) return null;
  const date = parseUtcTimestamp(value);
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(date);
}

function statusTone(status: AssetDetail['status']): 'neutral' | 'success' | 'warning' {
  if (status === 'active') return 'success';
  if (status === 'deprecated' || status === 'missing') return 'warning';
  return 'neutral';
}

async function loadRelationships(direction: AssetRelationshipDirection, offset = 0) {
  if (direction === 'both') return;
  const currentAssetId = props.assetId;
  const currentAssetRequest = requestNumber;
  const currentRelationshipRequest = ++relationshipRequestNumbers[direction];
  relationships.value = {
    ...relationships.value,
    [direction]: { ...relationships.value[direction], loading: true, error: '' },
  };
  try {
    const page = await listAssetRelationships(currentAssetId, {
      direction,
      offset,
      limit: pageSize,
    });
    if (
      currentAssetId !== props.assetId ||
      currentAssetRequest !== requestNumber ||
      currentRelationshipRequest !== relationshipRequestNumbers[direction]
    )
      return;
    relationships.value = {
      ...relationships.value,
      [direction]: {
        ...relationships.value[direction],
        items: page.items,
        total: page.total,
        offset,
      },
    };
  } catch {
    if (
      currentAssetId !== props.assetId ||
      currentAssetRequest !== requestNumber ||
      currentRelationshipRequest !== relationshipRequestNumbers[direction]
    )
      return;
    relationships.value = {
      ...relationships.value,
      [direction]: {
        ...relationships.value[direction],
        error: 'Related data assets could not be loaded. Please try again.',
      },
    };
  } finally {
    if (
      currentAssetId === props.assetId &&
      currentAssetRequest === requestNumber &&
      currentRelationshipRequest === relationshipRequestNumbers[direction]
    ) {
      relationships.value = {
        ...relationships.value,
        [direction]: { ...relationships.value[direction], loading: false },
      };
    }
  }
}

async function loadContainedAssets(offset = 0) {
  const inventory = containedInventory.value;
  if (!inventory) return;
  const currentAssetId = props.assetId;
  const currentRequest = ++containedAssetRequest;
  containedAssets.value = { ...containedAssets.value, loading: true, error: '' };
  try {
    const page = await listAssetRelationships(currentAssetId, {
      direction: 'outgoing',
      relationshipTypeCode: 'contains',
      targetAssetTypeCodes: inventory.types,
      offset,
      limit: pageSize,
    });
    if (currentAssetId !== props.assetId || currentRequest !== containedAssetRequest) return;
    containedAssets.value = { ...page, offset, loading: false, error: '' };
  } catch {
    if (currentAssetId !== props.assetId || currentRequest !== containedAssetRequest) return;
    containedAssets.value = {
      ...containedAssets.value,
      loading: false,
      error: `${inventory.label} could not be loaded. Please try again.`,
    };
  }
}

async function loadViewCount() {
  // Resolve the View total independently so a failed summary never blocks the Tables list.
  const assetId = props.assetId;
  const assetRequest = requestNumber;
  viewsLoading.value = true;
  try {
    const page = await listAssetRelationships(assetId, {
      direction: 'outgoing',
      relationshipTypeCode: 'contains',
      targetAssetTypeCodes: ['view'],
      limit: 1,
    });
    if (assetId === props.assetId && assetRequest === requestNumber) viewCount.value = page.total;
  } catch {
    // Unavailable evidence stays distinct from a measured zero.
    if (assetId === props.assetId && assetRequest === requestNumber) viewCount.value = null;
  } finally {
    if (assetId === props.assetId && assetRequest === requestNumber) viewsLoading.value = false;
  }
}

async function loadAsset() {
  // A newly opened Asset starts without a prior report draft or confirmation.
  reportOpen.value = false;
  issueConfirmation.value = null;
  const currentRequest = ++requestNumber;
  loading.value = true;
  notFound.value = false;
  accessDenied.value = false;
  error.value = '';
  asset.value = null;
  canManage.value = false;
  activeTab.value = routeTab.value;
  qualityVisited.value = routeTab.value === 'data-quality';
  relationships.value = emptyRelationshipState();
  columnSearch.value = '';
  containedSearch.value = '';
  viewCount.value = null;
  viewsLoading.value = false;
  containedAssetRequest += 1;
  containedAssets.value = { items: [], total: 0, offset: 0, loading: false, error: '' };
  try {
    const [result, capabilities] = await Promise.all([
      getAsset(props.assetId),
      // A failed policy lookup leaves catalogue reading available and management hidden.
      getEffectiveCapabilities('data_asset', { resourceId: props.assetId }).catch(() => null),
    ]);
    if (currentRequest !== requestNumber) return;
    asset.value = result;
    canManage.value = capabilities?.edit === true;
    canMap.value = capabilities?.manage_logical_mappings === true;
    if (currentRequest === requestNumber) {
      void loadRelationships('incoming');
      void loadRelationships('outgoing');
      if (containedInventory.value) void loadContainedAssets();
      if (isContainer.value) void loadViewCount();
    }
  } catch (caught) {
    if (currentRequest !== requestNumber) return;
    if (caught instanceof ApiError && caught.status === 404) {
      notFound.value = true;
    } else if (caught instanceof ApiError && caught.status === 403) {
      accessDenied.value = true;
      error.value = 'You do not have permission to view this data asset.';
    } else {
      error.value = 'Data asset details could not be loaded. Please try again.';
    }
  } finally {
    if (currentRequest === requestNumber) loading.value = false;
  }
}

// Fetch business context only while the Overview is visible and cancel it when the Asset changes.
const linkedTerms = shallowRef<AssetBusinessTermSummary[]>([]);
const linkedTermsError = ref(false);
const linkedTermsAttempt = ref(0);
watch(
  [() => (activeTab.value === 'overview' ? asset.value?.id : undefined), linkedTermsAttempt],
  async ([assetId], _, onCleanup) => {
    linkedTerms.value = [];
    linkedTermsError.value = false;
    if (assetId === undefined) return;
    const controller = new AbortController();
    onCleanup(() => controller.abort());
    try {
      const result = await listAssetBusinessTermSummaries(assetId, controller.signal);
      if (!controller.signal.aborted) linkedTerms.value = result;
    } catch {
      if (!controller.signal.aborted) linkedTermsError.value = true;
    }
  },
  { immediate: true },
);

function returnToCatalogue() {
  // Standalone Asset readers use the same catalogue destination as the shell's recovery card.
  window.location.hash = 'products';
}

function selectTab(tab: DetailTab) {
  // Tab changes within this page use the same unsaved-draft flow as navigation.
  if (editingColumns.value && tab !== 'overview') {
    void requestUnsavedAction(() => {
      editingColumns.value = false;
      selectTab(tab);
    });
    return;
  }
  // Public readers can follow the same shareable Asset exploration links.
  activeTab.value = tab;
  if (tab === 'data-quality') qualityVisited.value = true;
  // Keep the quality deep link shareable without disturbing existing tab navigation.
  const [route, query] = location.hash.split('?');
  const params = new URLSearchParams(query);
  if (tab === 'data-quality' || tab === 'lineage' || tab === 'explorer' || tab === 'history')
    params.set('tab', tab);
  else params.delete('tab');
  const hash = `${route}${params.size ? `?${params}` : ''}`;
  if (location.hash !== hash && route === `#assets/${props.assetId}`) location.hash = hash;
}

function relatedAsset(relationship: AssetRelationship, direction: 'incoming' | 'outgoing') {
  return direction === 'incoming' ? relationship.source_asset : relationship.target_asset;
}

watch(
  () => props.assetId,
  () => {
    // Navigating to another Asset must not carry over a workbook or a previous import receipt.
    definitionsOpen.value = false;
    editingColumns.value = false;
    columnEditNotice.value = '';
    definitionsNotice.value = '';
    definitionsError.value = '';
    void loadAsset();
  },
  { immediate: true },
);
// Asset hash-query navigation must update the view even when the same record remains mounted.
watch(routeTab, (tab) => {
  // Routed panels follow Back/Forward while local Overview sections keep their selected state.
  if (
    tab !== 'overview' ||
    ['data-quality', 'lineage', 'explorer', 'history'].includes(activeTab.value)
  )
    activeTab.value = tab;
  if (tab === 'data-quality') qualityVisited.value = true;
});
// Reporting follows Quality & remediation even when this record belongs to another subject group.
const issueContributions = useContributionAccess(
  'data_issue',
  () => ({ domainId: asset.value?.effective_data_domain_id || undefined }),
  'create',
  () => !!asset.value,
);

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() =>
  tabs.value.map((item) => ({
    id: item.id,
    label: item.label,
    controlId: `asset-tab-${item.id}`,
    panelId: `asset-panel-${item.id}`,
    class: 'asset-detail-tab',
  })),
);
</script>

<template>
  <div class="asset-detail-page" :class="{ 'app-container': !asset && !notFound }">
    <AppBreadcrumb v-if="!asset && !notFound" :items="breadcrumbItems" hierarchy />
    <p v-if="definitionsNotice" class="asset-detail-definition-notice" role="status">
      {{ definitionsNotice }}
    </p>
    <p
      v-if="definitionsError"
      class="asset-detail-definition-notice asset-detail-error"
      role="alert"
    >
      {{ definitionsError }}
    </p>
    <AssetDefinitionImportDialog
      v-if="definitionsOpen && asset"
      :key="asset.id"
      :asset-id="asset.id"
      :asset-name="asset.name"
      @close="definitionsOpen = false"
      @imported="definitionsImported"
    />

    <div v-if="loading" class="asset-detail-state" role="status">Loading data asset…</div>
    <MarketplaceNotFound
      v-else-if="notFound"
      retryable
      @catalogue="returnToCatalogue"
      @retry="loadAsset"
    />
    <section v-else-if="error" class="asset-detail-state" role="alert">
      <h1 v-if="accessDenied">Access denied</h1>
      <p>{{ error }}</p>
      <button type="button" @click="loadAsset">Retry</button>
    </section>

    <MarketplacePage
      v-else-if="asset"
      hero-family="asset"
      title-id="asset-detail-title"
      :breadcrumbs="breadcrumbItems"
      breadcrumb-hierarchy
      ><template #header
        ><MarketplacePageHeader
          hero-family="asset"
          embedded
          variant="banner"
          :show-brand-statement="false"
          with-leading
          class="asset-detail-hero"
        >
          <template #leading>
            <AssetTypeIcon
              size="xl"
              :code="asset.asset_type.code"
              class="asset-detail-hero__icon entity-hero-icon"
            />
          </template>
          <template #title>
            <div class="asset-detail-title">
              <h1 id="asset-detail-title" class="page-header__title">{{ assetName }}</h1>
            </div>
          </template>
          <template #description>
            <p v-if="asset.external_qualified_name" class="asset-detail-hero__qualified">
              {{ asset.external_qualified_name }}
            </p>
          </template>
          <template #metadata>
            <div class="asset-detail-hero__badges">
              <MarketplaceStatusBadge
                :label="assetStatusLabels[asset.status]"
                :tone="statusTone(asset.status)"
              />
              <span class="asset-detail-type-pill">{{ asset.asset_type.name }}</span>
              <ClassificationBadge
                :result="classification"
                linked
                v-if="classification"
                :code="classification.effective_classification.code"
              />
            </div> </template
          ><template #action
            ><MarketplaceActionsMenu
              v-if="canManage || canMap || canReport || canExportDefinitions"
              :key="asset.id"
              label="Data asset actions"
              mobile-align="right"
            >
              <button
                v-if="canManage || canMap"
                class="action-item"
                role="menuitem"
                type="button"
                @click="emit('edit')"
              >
                <Pencil aria-hidden="true" /><span>Edit asset</span>
              </button>
              <button
                v-if="canExportDefinitions"
                class="action-item"
                role="menuitem"
                type="button"
                :disabled="definitionsPending"
                @click="exportDefinitions"
              >
                <Download aria-hidden="true" /><span>{{
                  definitionsPending ? 'Exporting definitions…' : 'Export definitions'
                }}</span>
              </button>
              <button
                v-if="canManage && supportsDefinitions"
                class="action-item"
                role="menuitem"
                type="button"
                @click="definitionsOpen = true"
              >
                <Upload aria-hidden="true" /><span>Import definitions…</span>
              </button>
              <button
                v-if="canReport"
                class="action-item"
                role="menuitem"
                type="button"
                data-testid="report-asset-issue"
                @click="reportOpen = true"
              >
                <Flag aria-hidden="true" /><span>Report an issue</span>
              </button>
            </MarketplaceActionsMenu>
          </template>
        </MarketplacePageHeader></template
      >
      <template #navigation
        ><div class="asset-detail-navigation">
          <MarketplacePageNavigation
            scope="page"
            class="asset-detail-tabs"
            aria-label="Data asset sections"
            :items="pageNavigationItems"
            :active-id="activeTab"
            mode="tabs"
            @select="(id) => selectTab(id as Parameters<typeof selectTab>[0])"
          /></div
      ></template>
      <ManualAssetEditor
        v-if="activeTab === 'overview' && editingColumns && manualColumnSource"
        id="asset-panel-overview"
        role="tabpanel"
        :source-code="manualColumnSource.code"
        :parent-id="asset.id"
        @cancel="closeColumnEditor()"
        @saved="closeColumnEditor" />
      <MarketplaceDetailLayout
        sidebar="expanded"
        v-else-if="activeTab === 'overview' || activeTab === 'history'"
        :id="`asset-panel-${activeTab}`"
        class="asset-detail-overview marketplace-detail-cards"
        :class="{ 'asset-detail-overview--compact-about': isTable || isContainer }"
        role="tabpanel"
        :aria-labelledby="`asset-tab-${activeTab}`"
        tabindex="0"
      >
        <AssetHistory
          v-if="activeTab === 'history'"
          :key="asset.id"
          :asset-id="asset.id"
          :system-id="asset.source_system_id"
          class="marketplace-detail-card asset-detail-card"
        />
        <div v-else class="asset-detail-overview__main">
          <DocumentFields class="marketplace-detail-card" v-if="documentStructure" :asset="asset" />
          <!-- Table and Column readers get a coherent overview before the existing Product and discussion panels. -->
          <article
            class="marketplace-detail-card asset-detail-card"
            :class="{
              'asset-column-overview': refinedOverview,
              'asset-table-overview': isTable || isContainer,
            }"
          >
            <div v-if="refinedOverview" class="asset-column-about">
              <span class="asset-column-icon asset-column-card-icon" aria-hidden="true">
                <component :is="isTable ? Table2 : isContainer ? Database : Columns3" />
              </span>
              <div>
                <h2>
                  {{
                    isTable
                      ? 'About this table'
                      : isContainer
                        ? `About this ${asset.asset_type.code}`
                        : 'About this column'
                  }}
                </h2>
                <p class="asset-detail-description">
                  {{ asset.description || 'No description available.' }}
                </p>
              </div>
            </div>
            <template v-else>
              <h2>About this data asset</h2>
              <p class="asset-detail-description">
                {{ asset.description || 'No description available.' }}
              </p>
            </template>
            <!-- The table profile consolidates facts formerly split into a separate card. -->
            <dl v-if="isTable" class="asset-table-facts">
              <div v-for="fact in tableFacts" :key="fact.label">
                <dt>{{ fact.label }}</dt>
                <dd>{{ fact.value }}</dd>
              </div>
              <div>
                <dt>{{ completeColumnPage ? 'Columns' : 'Columns on this page' }}</dt>
                <dd>
                  {{ relationships.outgoing.loading ? 'Loading…' : columnRelationships.length }}
                </dd>
              </div>
            </dl>
            <!-- Container counts come from type-filtered inventories, never the visible page length. -->
            <dl v-if="isContainer" class="asset-table-facts asset-container-facts">
              <div>
                <dt>Tables</dt>
                <dd>
                  {{
                    containedAssets.loading
                      ? 'Loading…'
                      : containedAssets.error
                        ? 'Unavailable'
                        : containedAssets.total
                  }}
                </dd>
              </div>
              <div>
                <dt>Views</dt>
                <dd>
                  {{ viewsLoading ? 'Loading…' : (viewCount ?? 'Unavailable') }}
                  <button
                    v-if="!viewsLoading && viewCount === null"
                    class="asset-detail-inline-link"
                    type="button"
                    @click="loadViewCount"
                  >
                    Retry view count
                  </button>
                </dd>
              </div>
              <div>
                <dt>Status</dt>
                <dd>
                  <MarketplaceStatusBadge
                    :label="assetStatusLabels[asset.status]"
                    :tone="statusTone(asset.status)"
                  />
                </dd>
              </div>
            </dl>
            <section v-if="isColumn" class="asset-column-profile" aria-label="Technical profile">
              <div class="asset-detail-card__heading">
                <h2>Technical profile</h2>
                <button
                  type="button"
                  class="asset-detail-inline-link"
                  @click="selectTab('properties')"
                >
                  View properties <ArrowRight aria-hidden="true" />
                </button>
              </div>
              <dl class="asset-column-facts">
                <div v-for="fact in columnFacts" :key="fact.label">
                  <component :is="fact.icon" class="asset-column-icon" aria-hidden="true" />
                  <dt>{{ fact.label }}</dt>
                  <dd>{{ fact.value }}</dd>
                </div>
              </dl>
              <dl class="asset-column-details">
                <div v-for="detail in columnDetails" :key="detail.label">
                  <dt>{{ detail.label }}</dt>
                  <dd>{{ detail.value }}</dd>
                </div>
              </dl>
            </section>
          </article>

          <article
            v-if="!isColumn && !isTable && displayedProperties.length"
            class="marketplace-detail-card asset-detail-card"
          >
            <h2>Key properties</h2>
            <SourceViewDefinition
              v-if="asset.asset_type.code === 'view'"
              :metadata="asset.metadata_json"
            />
            <dl class="asset-detail-property-grid">
              <div v-for="property in displayedProperties.slice(0, 6)" :key="property.code">
                <dt>{{ property.label }}</dt>
                <dd>{{ propertyValue(property.value) }}</dd>
              </div>
            </dl>
            <button
              v-if="displayedProperties.length > 6"
              type="button"
              class="asset-detail-inline-link"
              @click="selectTab('properties')"
            >
              View all properties <ArrowRight aria-hidden="true" />
            </button>
          </article>

          <article
            v-if="showColumns || manualColumnSource"
            class="marketplace-detail-card asset-detail-card"
            :class="{ 'asset-table-columns': isTable }"
          >
            <div class="asset-detail-card__heading">
              <div class="asset-table-columns__title">
                <h2>Columns</h2>
                <span v-if="isTable" class="asset-table-count"
                  >{{ columnRelationships.length }}
                  {{ completeColumnPage ? 'columns' : 'on this page' }}</span
                >
              </div>
              <label v-if="isTable && showColumns" class="asset-table-search">
                <Search aria-hidden="true" />
                <span class="sr-only">{{
                  completeColumnPage ? 'Find a column' : 'Find a column on this page'
                }}</span>
                <input
                  v-model="columnSearch"
                  type="search"
                  :placeholder="completeColumnPage ? 'Find a column' : 'Find a column on this page'"
                />
              </label>
              <button
                v-if="manualColumnSource"
                ref="columnEditTrigger"
                class="button button-secondary"
                type="button"
                @click="openColumnEditor"
              >
                <Pencil aria-hidden="true" /> Edit columns
              </button>
            </div>
            <p v-if="columnEditNotice" role="status">{{ columnEditNotice }}</p>
            <p v-if="!showColumns && !relationships.outgoing.loading" class="asset-detail-empty">
              No Columns to display.
            </p>
            <div
              v-if="showColumns"
              class="asset-detail-table-wrap"
              role="region"
              aria-label="Column metadata"
              tabindex="0"
            >
              <table class="asset-detail-columns">
                <caption class="sr-only">
                  Column assets contained by this data asset
                </caption>
                <thead>
                  <tr>
                    <th scope="col">Name</th>
                    <th
                      v-if="
                        columnRelationships.some(
                          (item) =>
                            propertyFor(item, 'data_type') || propertyFor(item, 'native_type'),
                        )
                      "
                      scope="col"
                    >
                      {{ isTable ? 'Type' : 'Data type' }}
                    </th>
                    <th scope="col">Classification</th>
                    <th
                      v-if="
                        columnRelationships.some((item) => propertyFor(item, 'nullable') !== null)
                      "
                      scope="col"
                    >
                      Nullable
                    </th>
                    <th
                      v-if="columnRelationships.some((item) => item.target_asset.description)"
                      class="asset-detail-column-description"
                      scope="col"
                    >
                      Description
                    </th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="relationship in isTable ? visibleColumns : columnRelationships"
                    :key="relationship.id"
                  >
                    <td>
                      <div class="asset-detail-column-name">
                        <Columns3
                          v-if="isTable"
                          class="asset-table-column-icon"
                          aria-hidden="true"
                        />
                        <a :href="`#assets/${relationship.target_asset.id}`">
                          {{
                            relationship.target_asset.display_name || relationship.target_asset.name
                          }}
                        </a>
                        <!-- Removed source columns remain linked for history, with their lifecycle made explicit. -->
                        <MarketplaceStatusBadge
                          v-if="relationship.target_asset.status === 'missing'"
                          :label="assetStatusLabels.missing"
                          tone="warning"
                        />
                      </div>
                    </td>
                    <td
                      class="asset-detail-column-type"
                      v-if="
                        columnRelationships.some(
                          (item) =>
                            propertyFor(item, 'data_type') || propertyFor(item, 'native_type'),
                        )
                      "
                    >
                      <span :class="{ 'asset-table-type': isTable }">{{
                        propertyFor(relationship, 'data_type') ||
                        propertyFor(relationship, 'native_type') ||
                        '—'
                      }}</span>
                    </td>
                    <td>
                      <ClassificationBadge
                        :result="columnClassification(relationship.target_asset.id)"
                        linked
                        v-if="columnClassification(relationship.target_asset.id)"
                        :code="
                          columnClassification(relationship.target_asset.id)!
                            .effective_classification.code
                        "
                      /><span v-else>{{
                        classificationsLoading ? 'Loading…' : 'Unavailable'
                      }}</span>
                    </td>
                    <td
                      v-if="
                        columnRelationships.some((item) => propertyFor(item, 'nullable') !== null)
                      "
                    >
                      {{
                        propertyFor(relationship, 'nullable') === 'true'
                          ? 'Yes'
                          : propertyFor(relationship, 'nullable') === 'false'
                            ? 'No'
                            : '—'
                      }}
                    </td>
                    <td
                      v-if="columnRelationships.some((item) => item.target_asset.description)"
                      class="asset-detail-column-description"
                    >
                      <DescriptionPreview :text="relationship.target_asset.description" />
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p
              v-if="isTable && showColumns && !visibleColumns.length"
              class="asset-detail-empty"
              role="status"
            >
              No columns match your search on this page.
            </p>
            <div
              v-if="showColumns && relationships.outgoing.total > pageSize"
              class="asset-detail-pagination"
            >
              <button
                type="button"
                :disabled="relationships.outgoing.offset <= 0"
                @click="
                  loadRelationships(
                    'outgoing',
                    Math.max(0, relationships.outgoing.offset - pageSize),
                  )
                "
              >
                <ChevronLeft aria-hidden="true" /> Previous columns
              </button>
              <button
                type="button"
                :disabled="relationships.outgoing.offset + pageSize >= relationships.outgoing.total"
                @click="loadRelationships('outgoing', relationships.outgoing.offset + pageSize)"
              >
                Next columns <ChevronRight aria-hidden="true" />
              </button>
            </div>
          </article>
          <article
            v-if="containedInventory"
            class="marketplace-detail-card asset-detail-card"
            :class="{ 'asset-table-columns': isContainer }"
            aria-labelledby="asset-contents-heading"
            :aria-busy="containedAssets.loading"
          >
            <div :class="{ 'asset-detail-card__heading': isContainer }">
              <div class="asset-table-columns__title">
                <h2 id="asset-contents-heading">{{ containedInventory.label }}</h2>
                <span
                  v-if="isContainer && !containedAssets.loading && !containedAssets.error"
                  class="asset-table-count"
                  >{{ containedAssets.total }} tables</span
                >
              </div>
              <label v-if="isContainer && containedAssets.total > 0" class="asset-table-search">
                <Search aria-hidden="true" /><span class="sr-only">{{
                  containedAssets.total > pageSize ? 'Find a table on this page' : 'Find a table'
                }}</span>
                <input
                  v-model="containedSearch"
                  type="search"
                  :placeholder="
                    containedAssets.total > pageSize ? 'Find a table on this page' : 'Find a table'
                  "
                />
              </label>
            </div>
            <p v-if="containedAssets.loading" role="status" class="asset-detail-empty">
              Loading {{ containedInventory.label.toLowerCase() }}...
            </p>
            <p v-else-if="containedAssets.error" role="alert" class="asset-detail-error">
              {{ containedAssets.error }}
              <button
                type="button"
                class="asset-detail-inline-link"
                @click="loadContainedAssets(containedAssets.offset)"
              >
                Retry
              </button>
            </p>
            <template v-else>
              <div
                v-if="containedAssets.items.length"
                class="asset-detail-table-wrap"
                role="region"
                :aria-label="containedInventory.regionLabel"
                tabindex="0"
              >
                <table class="asset-detail-columns">
                  <caption class="sr-only">
                    {{
                      containedInventory.label
                    }}
                    contained by this data asset
                  </caption>
                  <thead>
                    <tr>
                      <th scope="col">Name</th>
                      <th scope="col">Type</th>
                      <th scope="col">Description</th>
                      <th scope="col" class="asset-detail-contained-status">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr
                      v-for="relationship in isContainer
                        ? visibleContainedAssets
                        : containedAssets.items"
                      :key="relationship.id"
                    >
                      <td class="asset-detail-contained-name">
                        <a
                          class="asset-detail-contained-link"
                          :href="`#assets/${relationship.target_asset.id}`"
                        >
                          <AssetTypeIcon :code="relationship.target_asset.asset_type?.code ?? ''" />
                          <span>
                            {{
                              relationship.target_asset.display_name ||
                              relationship.target_asset.name
                            }}
                          </span>
                        </a>
                      </td>
                      <td class="asset-detail-column-type">
                        <span :class="{ 'asset-table-type': isContainer }">{{
                          relationship.target_asset.asset_type?.name
                        }}</span>
                      </td>
                      <td class="asset-detail-column-description">
                        <DescriptionPreview :text="relationship.target_asset.description" />
                      </td>
                      <td class="asset-detail-contained-status">
                        <MarketplaceStatusBadge
                          :label="assetStatusLabels[relationship.target_asset.status]"
                          :tone="statusTone(relationship.target_asset.status)"
                        />
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <p v-else class="asset-detail-empty">
                {{ containedInventory.empty }}
              </p>
              <p
                v-if="isContainer && containedAssets.items.length && !visibleContainedAssets.length"
                class="asset-detail-empty"
                role="status"
              >
                No tables match your search on this page.
              </p>
              <div v-if="containedAssets.total > pageSize" class="asset-detail-pagination">
                <button
                  type="button"
                  :disabled="containedAssets.offset <= 0"
                  @click="loadContainedAssets(Math.max(0, containedAssets.offset - pageSize))"
                >
                  <ChevronLeft aria-hidden="true" /> Previous
                  {{ containedInventory.label.toLowerCase() }}
                </button>
                <button
                  type="button"
                  :disabled="containedAssets.offset + pageSize >= containedAssets.total"
                  @click="loadContainedAssets(containedAssets.offset + pageSize)"
                >
                  Next {{ containedInventory.label.toLowerCase() }}
                  <ChevronRight aria-hidden="true" />
                </button>
              </div>
            </template>
          </article>
          <!-- Explicit mappings connect the Asset's technical definition to its governed meaning. -->
          <section
            v-if="linkedTerms.length || linkedTermsError"
            class="marketplace-detail-card asset-detail-card asset-column-products"
            aria-labelledby="asset-linked-terms-title"
          >
            <div class="asset-column-heading asset-linked-terms__heading">
              <EntityIcon
                class="asset-column-icon asset-column-card-icon"
                entity-type="business_term"
                variant="soft"
                size="lg"
              />
              <h2 id="asset-linked-terms-title">Linked business terms</h2>
            </div>
            <div v-if="linkedTermsError" class="asset-linked-terms__error">
              <p role="alert">Linked business terms could not be loaded.</p>
              <button type="button" class="asset-detail-link" @click="linkedTermsAttempt++">
                Retry business terms
              </button>
            </div>
            <ul v-else class="asset-linked-terms">
              <li v-for="term in linkedTerms" :key="term.business_term_id">
                <a
                  class="asset-linked-terms__row"
                  :href="`#business-terms/${term.business_term_id}`"
                >
                  <EntityIcon
                    class="asset-column-icon asset-linked-terms__icon"
                    entity-type="business_term"
                    variant="soft"
                    size="md"
                  />
                  <span class="asset-linked-terms__copy">
                    <strong>{{ term.name }}</strong>
                    <span>{{ term.glossary_name }}</span>
                    <span class="asset-linked-terms__definition">{{ term.definition }}</span>
                  </span>
                  <ChevronRight class="asset-linked-terms__chevron" aria-hidden="true" />
                </a>
              </li>
            </ul>
          </section>
          <!-- Show the Asset's physical contents before the products that use it. -->
          <article
            class="marketplace-detail-card asset-detail-card asset-detail-product-card"
            :class="{
              'asset-column-products': refinedOverview,
              'asset-container-products': isContainer && !linkedProducts.length,
            }"
          >
            <div :class="{ 'asset-column-heading': refinedOverview }">
              <!-- Retain the Product glyph within the shared blue Asset overview treatment. -->
              <span
                v-if="refinedOverview"
                class="asset-column-icon asset-column-card-icon"
                aria-hidden="true"
              >
                <EntityIcon entity-type="data_product" size="lg" :style="{ color: 'inherit' }" />
              </span>
              <h2>Data products</h2>
            </div>
            <AssetDataProductCards v-if="linkedProducts.length" :products="linkedProducts" />
            <p v-if="!linkedProducts.length" class="asset-detail-empty">
              Not assigned to a data product.
            </p>
            <p v-else-if="linkedProducts.length > 1" class="asset-detail-empty">
              Shared within one product family. Removing a membership affects that major version
              only.
            </p>
          </article>
          <CommentsSection
            class="marketplace-detail-card"
            entity-type="data_asset"
            :entity-id="asset.id"
            :class="{
              'asset-column-comments': refinedOverview,
              'asset-container-comments': isContainer,
            }"
            :anonymous-action-label="refinedOverview ? 'Sign in to comment' : 'Add comment'"
          >
            <template v-if="refinedOverview" #icon>
              <span class="asset-column-icon asset-column-card-icon" aria-hidden="true">
                <MessageCircle />
              </span>
            </template>
          </CommentsSection>
        </div>

        <aside class="asset-detail-overview__sidebar">
          <DataAssetHierarchyCard class="marketplace-detail-card" :nodes="asset.hierarchy ?? []" />
          <AssetQualitySummaryCard
            v-if="experienceEnabled('quality_remediation_enabled')"
            class="marketplace-detail-card"
            :asset-id="asset.id"
            :assessment="aggregate"
            :loading="aggregateLoading"
            :error="aggregateError"
            @retry="loadAggregate()"
            @details="selectTab('data-quality')"
          />
          <article class="marketplace-detail-card asset-detail-card asset-owner-card">
            <div class="asset-detail-card__heading">
              <h2><Users aria-hidden="true" />Ownership</h2>
              <button
                type="button"
                class="asset-detail-inline-link"
                :aria-label="canManage ? 'Details — Manage ownership' : 'Details — View ownership'"
                @click="selectTab('ownership')"
              >
                Details <ArrowRight aria-hidden="true" />
              </button>
            </div>
            <template v-if="asset.ownership?.effective">
              <div class="asset-owner-card__identity">
                <InitialsAvatar :name="effectiveOwnerName" size="small" />
                <div>
                  <UserLink
                    :user-id="asset.ownership.effective.owner.id"
                    :display-name="effectiveOwnerName"
                  />
                  <p>Data Owner</p>
                </div>
              </div>
              <p
                v-if="asset.ownership.effective.asset_id !== asset.id"
                class="asset-owner-card__inherited"
              >
                Inherited from
                <a
                  v-if="asset.ownership.effective.asset_id"
                  :href="`#assets/${asset.ownership.effective.asset_id}`"
                  >{{ asset.ownership.effective.asset_name }}</a
                ><span v-else>another asset</span>
              </p>
            </template>
            <p
              v-else-if="asset.ownership?.conflicts?.length"
              class="asset-detail-error"
              role="alert"
            >
              Ownership conflict. View ownership to resolve conflicting ancestor assignments.
            </p>
            <p v-else class="asset-detail-empty">No Data Owner assigned.</p>
          </article>
          <ClassificationCard
            class="marketplace-detail-card"
            sidebar
            :target="classificationTarget"
            :entity-name="assetName"
            :asset-type="asset.asset_type.code"
            :result="classification"
            :loading="classificationsLoading || relationships.outgoing.loading"
            :error="classificationsError"
            :can-manage="currentUserIsAdmin"
            @retry="classificationBatch.reload"
            @saved="classificationBatch.reload"
          />
          <TagsCard
            class="marketplace-detail-card"
            :entity-id="asset.id"
            entity-type="data_asset"
            :entity-name="assetName"
            @saved="classificationBatch.reload"
          />
          <article class="marketplace-detail-card asset-detail-card">
            <h2>Technical context</h2>
            <dl class="asset-detail-metadata">
              <div v-if="asset.source_system">
                <dt>Source system</dt>
                <dd>{{ asset.source_system.name }}</dd>
              </div>
              <div>
                <dt>Asset type</dt>
                <dd>{{ asset.asset_type.name }}</dd>
              </div>
              <div>
                <dt>Status</dt>
                <dd>
                  <MarketplaceStatusBadge
                    :label="assetStatusLabels[asset.status]"
                    :tone="statusTone(asset.status)"
                  />
                </dd>
              </div>
              <div v-if="asset.resolved_domain_kind">
                <dt>Effective data domain</dt>
                <dd>
                  {{
                    asset.resolved_domain_kind === 'enterprise_shared'
                      ? 'Enterprise shared'
                      : asset.resolved_domain_kind === 'unassigned'
                        ? 'Unassigned'
                        : effectiveDomainName || `Data domain ${asset.effective_data_domain_id}`
                  }}
                </dd>
              </div>
              <div v-if="asset.assignment_origin">
                <dt>Assignment source</dt>
                <dd>
                  {{ assignmentName
                  }}<template v-if="asset.filter_group_id">
                    · group #{{ asset.filter_group_id }}</template
                  ><template v-if="asset.filter_group_policy_id">
                    · policy #{{ asset.filter_group_policy_id }}</template
                  >
                </dd>
              </div>
              <div v-if="asset.external_qualified_name">
                <dt>Qualified name</dt>
                <dd class="asset-detail-technical-value">
                  {{ asset.external_qualified_name }}
                </dd>
              </div>
              <div v-if="asset.external_id">
                <dt>External ID</dt>
                <dd class="asset-detail-technical-value">
                  {{ asset.external_id }}
                </dd>
              </div>
              <div v-if="asset.last_seen_at">
                <dt>Last synchronized</dt>
                <dd>{{ formatDate(asset.last_seen_at) }}</dd>
              </div>
              <div v-if="asset.metadata_updated_at">
                <dt>Metadata updated</dt>
                <dd>{{ formatDate(asset.metadata_updated_at) }}</dd>
              </div>
              <div>
                <dt>Record updated</dt>
                <dd>{{ formatDate(asset.updated_at) }}</dd>
              </div>
            </dl>
          </article>
        </aside>
      </MarketplaceDetailLayout>
      <section
        v-else-if="activeTab === 'ownership'"
        id="asset-panel-ownership"
        class="asset-detail-card asset-detail-tab-panel"
        role="tabpanel"
        aria-labelledby="asset-tab-ownership"
        tabindex="0"
      >
        <AssetOwnershipPanel :asset="asset" :can-manage="!!canManage" @saved="asset = $event" />
      </section>
      <section
        v-else-if="activeTab === 'properties'"
        id="asset-panel-properties"
        class="asset-detail-card asset-detail-tab-panel"
        role="tabpanel"
        aria-labelledby="asset-tab-properties"
        tabindex="0"
      >
        <header>
          <h2>Properties</h2>
          <p>Technical metadata defined for this data asset type.</p>
        </header>
        <SourceViewDefinition
          v-if="asset.asset_type.code === 'view'"
          :metadata="asset.metadata_json"
        />
        <dl class="asset-detail-property-grid">
          <div v-for="property in displayedProperties" :key="property.code">
            <dt>{{ property.label }}</dt>
            <dd>{{ propertyValue(property.value) }}</dd>
          </div>
        </dl>
      </section>
      <section
        v-else-if="activeTab === 'relationships'"
        id="asset-panel-relationships"
        class="asset-detail-relationships"
        role="tabpanel"
        aria-labelledby="asset-tab-relationships"
        tabindex="0"
      >
        <p v-if="relationshipError" class="asset-detail-error" role="alert">
          {{ relationshipError }}
        </p>
        <article v-for="direction in directions" :key="direction" class="asset-detail-card">
          <div class="asset-detail-card__heading">
            <div>
              <h2>
                {{ direction === 'incoming' ? 'Incoming relationships' : 'Outgoing relationships' }}
              </h2>
              <p>
                {{ relationships[direction].total }}
                {{ relationships[direction].total === 1 ? 'relationship' : 'relationships' }}
              </p>
            </div>
          </div>
          <p v-if="relationships[direction].loading" role="status" class="asset-detail-empty">
            Loading relationships…
          </p>
          <p
            v-else-if="!relationships[direction].items.length && !relationships[direction].error"
            class="asset-detail-empty"
          >
            No relationships recorded.
          </p>
          <div v-else class="asset-detail-related-list">
            <div
              v-for="relationship in relationships[direction].items"
              :key="relationship.id"
              class="asset-detail-related-row"
            >
              <AssetTypeIcon :code="relatedAsset(relationship, direction).asset_type?.code ?? ''" />
              <div class="asset-detail-related-content">
                <a :href="`#assets/${relatedAsset(relationship, direction).id}`">
                  {{
                    relatedAsset(relationship, direction).display_name ||
                    relatedAsset(relationship, direction).name
                  }}
                </a>
                <span
                  >{{ relatedAsset(relationship, direction).asset_type?.name }} ·
                  {{ relationship.relationship_type.name }}</span
                >
                <span
                  v-if="relatedAsset(relationship, direction).external_qualified_name"
                  class="asset-detail-technical-value"
                >
                  {{ relatedAsset(relationship, direction).external_qualified_name }}
                </span>
              </div>
            </div>
          </div>
          <div v-if="relationships[direction].total > pageSize" class="asset-detail-pagination">
            <button
              type="button"
              :disabled="relationships[direction].loading || relationships[direction].offset <= 0"
              @click="
                loadRelationships(
                  direction,
                  Math.max(0, relationships[direction].offset - pageSize),
                )
              "
            >
              <ChevronLeft aria-hidden="true" /> Previous
            </button>
            <span
              >Showing {{ relationships[direction].offset + 1 }}–{{
                Math.min(
                  relationships[direction].offset + relationships[direction].items.length,
                  relationships[direction].total,
                )
              }}
              of {{ relationships[direction].total }}</span
            >
            <button
              type="button"
              :disabled="
                relationships[direction].loading ||
                relationships[direction].offset + pageSize >= relationships[direction].total
              "
              @click="loadRelationships(direction, relationships[direction].offset + pageSize)"
            >
              Next <ChevronRight aria-hidden="true" />
            </button>
          </div>
        </article>
      </section>
      <section
        v-else-if="activeTab === 'data-product' && linkedProducts.length"
        id="asset-panel-data-product"
        class="asset-detail-card asset-detail-tab-panel"
        role="tabpanel"
        aria-labelledby="asset-tab-data-product"
        tabindex="0"
      >
        <h2>Data products</h2>
        <AssetDataProductCards :products="linkedProducts" />
        <p v-if="linkedProducts.length > 1">
          These are separate major-version memberships in one family.
        </p>
      </section>
      <section
        v-else-if="activeTab === 'explorer'"
        id="asset-panel-explorer"
        role="tabpanel"
        aria-labelledby="asset-tab-explorer"
        tabindex="0"
      >
        <DataExplorer :key="asset.id" :root-id="asset.id" :adapter="getAssetExplorer" />
      </section>
      <section
        v-else-if="
          activeTab === 'lineage' &&
          ['table', 'view', 'column', 'collection'].includes(asset.asset_type.code)
        "
        id="asset-panel-lineage"
        class="asset-detail-lineage"
        role="tabpanel"
        aria-labelledby="asset-tab-lineage"
        tabindex="0"
      >
        <p v-if="lineageCreated" role="status">Custom lineage created successfully.</p>
        <AssetLineagePanel
          :asset-id="asset.id"
          :asset-type="asset.asset_type.code"
          :source-system-type="asset.source_system?.source_type"
          :field-level-supported="!documentStructure"
        />
      </section>
      <section
        v-if="qualityVisited && experienceEnabled('quality_remediation_enabled')"
        v-show="activeTab === 'data-quality'"
        id="asset-panel-data-quality"
        role="tabpanel"
        aria-labelledby="asset-tab-data-quality"
        tabindex="0"
      >
        <AssetDataQualityPanel
          :key="asset.id"
          :asset-id="asset.id"
          :asset="asset"
          :columns="columnRelationships"
          :columns-loading="relationships.outgoing.loading"
          :columns-error="relationships.outgoing.error"
          :related-total="relationships.outgoing.total"
          :related-offset="relationships.outgoing.offset"
          :related-limit="pageSize"
          :aggregate="aggregate"
          :aggregate-loading="aggregateLoading"
          :aggregate-error="aggregateError"
          @retry-aggregate="loadAggregate()"
          @aggregate-page="loadAggregate($event)"
          @column-page="loadRelationships('outgoing', $event)"
          @retry-columns="loadRelationships('outgoing', relationships.outgoing.offset)"
        />
      </section>
      <ReportIssueDialog
        v-if="reportOpen && asset"
        :key="asset.id"
        :subject="{ subject_type: 'asset', subject_id: asset.id, role: 'PRIMARY' }"
        :subject-name="assetName"
        :source-system-id="asset.source_system_id ?? undefined"
        :domain-id="asset.effective_data_domain_id ?? null"
        :initial-category="activeTab === 'data-quality' ? 'QUALITY' : null"
        @close="reportOpen = false"
        @reported="issueReported" />
      <IssueReportConfirmation
        v-if="issueConfirmation"
        :reference="issueConfirmation.reference"
        :domain-name="issueConfirmation.data_domain.name"
        @dismiss="issueConfirmation = null"
    /></MarketplacePage>
  </div>
</template>

<style scoped>
.asset-detail-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-3);
}
.asset-detail-page {
  padding-bottom: var(--space-7);
}
.asset-detail-state {
  padding: var(--space-8) var(--space-4);
  color: var(--fg-secondary);
  text-align: center;
}
.asset-detail-state h1 {
  color: var(--fg-heading);
}
.asset-detail-state button {
  margin-top: var(--space-2);
}
.asset-detail-state a {
  margin-top: var(--space-3);
}

.asset-detail-hero h1 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-page-heading);
  line-height: var(--line-height-page-title);
  overflow-wrap: anywhere;
}
.asset-detail-hero__qualified {
  margin: var(--space-1) 0 0;
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
}
.asset-detail-hero__badges {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  margin-top: var(--space-2);
}
.asset-detail-type-pill {
  display: inline-flex;
  min-height: var(--space-5);
  align-items: center;
  padding-inline: var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  font-weight: 600;
}
/* Classification shares the compact status/type row without changing badges elsewhere. */
.asset-detail-hero__badges :deep(.classification-badge) {
  min-height: var(--space-5);
  padding-block: 0;
}

/* About, Product and discussion text share one identity column and description rhythm. */
.asset-detail-overview {
  --asset-overview-identity-gap: var(--space-5);
  --asset-overview-copy-gap: var(--space-3);
}
.asset-detail-overview--compact-about {
  --asset-overview-identity-gap: var(--space-4);
  --asset-overview-copy-gap: var(--space-1);
}
.asset-detail-overview__main,
.asset-detail-overview__sidebar,
.asset-detail-relationships {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: var(--layout-card-gap);
}
.asset-detail-card {
  min-width: 0;
  padding: var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.asset-detail-card h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
  font-weight: 600;
}
.asset-detail-description {
  max-width: var(--layout-prose-measure);
  margin: var(--space-3) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.asset-detail-metadata {
  display: grid;
  margin: var(--space-3) 0 0;
}
.asset-detail-metadata > div {
  display: grid;
  grid-template-columns: minmax(90px, 0.7fr) minmax(0, 1.3fr);
  gap: var(--space-3);
  padding-block: var(--space-2);
  border-bottom: 1px solid var(--border-subtle);
}
.asset-detail-metadata > div:last-child {
  border-bottom: 0;
}
.asset-detail-metadata dt,
.asset-detail-property-grid dt {
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.asset-detail-metadata dd,
.asset-detail-property-grid dd {
  min-width: 0;
  margin: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  font-weight: 600;
  overflow-wrap: anywhere;
}
.asset-detail-technical-value {
  overflow-wrap: anywhere;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}
.asset-detail-property-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  margin: var(--space-3) 0 0;
  border-top: 1px solid var(--border-subtle);
  border-left: 1px solid var(--border-subtle);
}
.asset-detail-property-grid > div {
  min-width: 0;
  padding: var(--space-3);
  border-right: 1px solid var(--border-subtle);
  border-bottom: 1px solid var(--border-subtle);
}
.asset-detail-property-grid dd {
  margin-top: var(--space-1);
}
.asset-detail-inline-link,
.asset-detail-link {
  display: inline-flex;
  min-height: 36px;
  align-items: center;
  gap: var(--space-1);
  padding: var(--space-1);
  background: transparent;
  color: var(--link-color);
  font-size: var(--font-size-caption);
  text-decoration: none;
}
.asset-detail-inline-link:hover,
.asset-detail-link:hover {
  color: var(--link-hover);
  text-decoration: underline;
}
.asset-detail-inline-link :deep(svg),
.asset-detail-link :deep(svg) {
  width: 15px;
  height: 15px;
}
.asset-detail-empty {
  margin: var(--space-3) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.asset-detail-product-card > p {
  margin: var(--space-2) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
.asset-detail-card__heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}
.asset-detail-related-content a:hover {
  text-decoration: underline;
}
.asset-detail-related-content span {
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
}

/* Keep historical-column metadata scrollable within its card on narrow screens. */
.asset-detail-table-wrap {
  max-width: 100%;
  overflow-x: auto;
}
.asset-detail-column-name {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}
.asset-detail-column-type {
  white-space: nowrap;
}
.asset-detail-columns {
  width: 100%;
  min-width: 440px;
  border-collapse: collapse;
  text-align: left;
}
.asset-detail-columns th {
  padding: var(--space-2);
  background: var(--bg-canvas);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.asset-detail-columns td {
  overflow-wrap: anywhere;
  padding: var(--space-2);
  border-bottom: 1px solid var(--border-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.asset-detail-column-description {
  width: 40%;
  min-width: 16rem;
}
/* Keep contained Asset identities readable beside long descriptions. */
.asset-detail-contained-name {
  width: 30%;
  min-width: 16rem;
}
/* Centre the Status heading over lifecycle badges in the contained Asset inventory. */
.asset-detail-contained-status {
  text-align: center;
  white-space: nowrap;
}
.asset-detail-contained-link {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.asset-detail-contained-link span {
  min-width: 0;
}
.asset-detail-columns a:not(.classification-badge),
.asset-detail-related-content a:not(.classification-badge) {
  color: var(--link-color);
  font-weight: 600;
  text-decoration: none;
}

.asset-detail-relationships article > .asset-detail-empty {
  margin-top: var(--space-3);
}
.asset-detail-related-list {
  margin-top: var(--space-3);
  border-top: 1px solid var(--border-subtle);
}
.asset-detail-related-row {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding-block: var(--space-3);
  border-bottom: 1px solid var(--border-subtle);
}
.asset-detail-related-content {
  display: grid;
  min-width: 0;
  gap: 2px;
}
.asset-detail-related-content a {
  overflow-wrap: anywhere;
}
.asset-detail-pagination,
.asset-detail-pagination button {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.asset-detail-pagination {
  justify-content: space-between;
  padding-top: var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.asset-detail-pagination button {
  min-height: 36px;
  padding-inline: var(--space-2);
  background: transparent;
  color: var(--link-color);
  font-size: var(--font-size-caption);
}
.asset-detail-pagination button:disabled {
  color: var(--fg-secondary);
  cursor: default;
}
.asset-detail-pagination :deep(svg),
.asset-detail-columns :deep(svg) {
  width: 16px;
  height: 16px;
}
.asset-detail-error {
  color: var(--status-danger);
  font-size: var(--font-size-caption);
}
.asset-detail-definition-notice {
  padding: var(--space-3) var(--space-6);
}

@media (max-width: 1050px) {
  /* Keep the path above quality when the supporting cards become a two-column grid. */
  .asset-detail-overview__sidebar > :deep(.asset-hierarchy) {
    grid-column: 1 / -1;
  }
  .asset-detail-overview__sidebar {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    align-items: start;
  }
}
@media (max-width: 700px) {
  .asset-detail-property-grid,
  .asset-detail-overview__sidebar {
    grid-template-columns: 1fr;
  }
  .asset-detail-metadata > div {
    grid-template-columns: 1fr;
    gap: var(--space-1);
  }
}
</style>

<style scoped>
/* Column facts use the existing Asset identity while the hero and right rail stay untouched. */
.asset-column-overview,
.asset-column-products,
.asset-column-comments {
  position: relative;
  padding: var(--space-5);
}
.asset-column-about,
.asset-column-heading {
  padding-inline-start: calc(var(--space-7) + var(--asset-overview-identity-gap));
}
.asset-column-icon {
  flex: none;
  width: var(--space-7);
  height: var(--space-7);
  padding: var(--space-2);
  border-radius: var(--radius-md);
  background: var(--entity-data-asset-background);
  color: var(--entity-data-asset-color);
}
/* Each overview section has the same blue mark in its upper-left corner. */
.asset-column-card-icon {
  position: absolute;
  inset-block-start: var(--space-3);
  inset-inline-start: var(--space-3);
  display: inline-grid;
  place-items: center;
}
.asset-column-card-icon > svg {
  width: var(--entity-icon-lg);
  height: var(--entity-icon-lg);
}
/* Reserve the icon's height before the Term rows while keeping the shared title alignment. */
.asset-linked-terms__heading {
  min-block-size: var(--space-7);
}
/* Each Term is one focusable link with its glossary and definition in the same row. */
.asset-linked-terms {
  display: grid;
  gap: var(--space-2);
  margin: var(--space-2) 0 0;
  padding: 0;
  list-style: none;
}
.asset-linked-terms__row {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  color: var(--link-color);
  text-decoration: none;
}
/* Fixed-size tiles leave their entire grid area available to center the book glyph. */
.asset-linked-terms__heading .asset-column-card-icon,
.asset-linked-terms__row .asset-linked-terms__icon {
  padding: 0;
}
.asset-linked-terms__icon {
  width: var(--space-6);
  height: var(--space-6);
}
.asset-linked-terms__row:hover {
  background: var(--bg-subtle);
}
.asset-linked-terms__row:hover strong {
  text-decoration: underline;
}
.asset-linked-terms__row:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.asset-linked-terms__chevron {
  width: var(--entity-icon-lg);
  height: var(--entity-icon-lg);
  flex: none;
  margin-inline-start: auto;
}
.asset-linked-terms__copy {
  display: grid;
  min-width: 0;
  overflow-wrap: anywhere;
}
.asset-linked-terms__copy > span,
.asset-linked-terms__error {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.asset-linked-terms__definition {
  white-space: pre-wrap;
}
.asset-linked-terms__error > p {
  margin-block: var(--space-2);
}
.asset-column-profile {
  margin-top: var(--space-5);
  padding-top: var(--space-4);
  border-top: var(--border-width) solid var(--border-default);
}
.asset-column-facts {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-4);
  margin: var(--space-4) 0;
}
.asset-column-facts > div {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: var(--space-1) var(--space-4);
  align-items: center;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.asset-column-facts .asset-column-icon {
  grid-row: 1 / 3;
}
.asset-column-facts dt,
.asset-column-details {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.asset-column-facts dd {
  margin: 0;
  font-weight: var(--font-weight-semibold);
  color: var(--fg-heading);
  overflow-wrap: anywhere;
}
.asset-column-details {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  margin: 0;
  padding: var(--space-2) var(--space-5);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
}
.asset-column-details > div {
  display: flex;
  align-items: center;
  gap: var(--space-4);
}
.asset-column-details > div + div {
  padding-inline-start: var(--space-6);
  border-inline-start: var(--border-width) solid var(--border-default);
}
.asset-column-details dd {
  margin: 0;
}
.asset-column-products > :is(p, h3, a) {
  margin-inline-start: calc(var(--space-7) + var(--asset-overview-identity-gap));
}
.asset-column-products > .asset-detail-empty {
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
/* Product descriptions follow the About card rather than an independent empty-state offset. */
.asset-column-products > p {
  margin-top: var(--asset-overview-copy-gap);
}
@media (width <= 48rem) {
  .asset-column-facts {
    grid-template-columns: 1fr;
  }
  .asset-detail-overview {
    --asset-overview-identity-gap: var(--space-4);
  }
}
.asset-table-overview,
.asset-table-columns {
  padding: var(--space-4);
}
.asset-table-overview .asset-column-about {
  gap: var(--space-4);
}
.asset-table-overview .asset-detail-description {
  margin-top: var(--space-1);
}
/* Table readers scan compact technical facts and column identities before opening details. */
.asset-table-facts {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  margin: var(--space-4) 0 0;
  padding: var(--space-3) var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
}
.asset-table-facts > div + div {
  border-inline-start: var(--border-width) solid var(--border-default);
  padding-inline-start: var(--space-5);
}
.asset-table-facts dt {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.asset-table-facts dd {
  margin: var(--space-1) 0 0;
  font-weight: var(--font-weight-semibold);
  color: var(--fg-heading);
  overflow-wrap: anywhere;
}
.asset-table-columns__title {
  flex: none;
}
.asset-table-columns .asset-detail-card__heading {
  flex-wrap: wrap;
  gap: var(--space-3);
  margin-bottom: var(--space-3);
}
.asset-table-columns__title,
.asset-table-search {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}
.asset-table-count,
.asset-table-type {
  display: inline-flex;
  align-items: center;
  padding: 0 var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--entity-data-asset-background);
  color: var(--entity-data-asset-color);
  font-size: var(--font-size-badge);
  font-weight: var(--font-weight-semibold);
}
.asset-table-search {
  flex: 0 1 18rem;
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  color: var(--fg-secondary);
  background: var(--bg-surface);
}
.asset-table-search:focus-within {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.asset-table-search svg,
.asset-table-column-icon {
  width: var(--space-4);
  height: var(--space-4);
  flex: none;
}
.asset-table-column-icon {
  color: var(--entity-data-asset-color);
}
.asset-table-search input {
  width: 100%;
  min-width: 0;
  padding: 0;
  border: 0;
  outline: none;
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-caption);
}
.asset-table-columns .asset-detail-columns td {
  padding-block: var(--space-1);
}
.asset-table-columns .asset-detail-column-name {
  flex-wrap: nowrap;
  white-space: nowrap;
}
.asset-table-columns .asset-detail-columns tr:last-child td {
  border-bottom: 0;
}
@media (width <= 48rem) {
  .asset-table-search {
    flex-basis: 100%;
    width: 100%;
  }
  .asset-table-facts {
    grid-template-columns: 1fr;
    gap: var(--space-3);
  }
  .asset-table-facts > div + div {
    padding-inline-start: 0;
    border-inline-start: 0;
  }
}
/* Container rows and summaries share the compact Asset profile without changing the context rail. */
.asset-table-columns .asset-detail-contained-name {
  min-width: max-content;
  white-space: nowrap;
}
/* Empty membership and discussion cards retain the same section spacing. */
.asset-column-comments {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: start;
  gap: var(--asset-overview-copy-gap) var(--asset-overview-identity-gap);
}
.asset-column-comments :deep(.comments-section__header),
.asset-column-comments :deep(.comments-section__title) {
  display: contents;
}
.asset-column-comments :deep(.comments-section__title h2) {
  grid-column: 1;
  grid-row: 1;
  margin-inline-start: calc(var(--space-7) + var(--asset-overview-identity-gap));
}
.asset-column-comments :deep(.comment-empty) {
  grid-column: 1 / -1;
  grid-row: 2;
  margin: 0;
  margin-inline-start: calc(var(--space-7) + var(--asset-overview-identity-gap));
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.asset-column-comments :deep(.comments-section__header > button) {
  grid-column: 2;
  grid-row: 1;
  align-self: start;
  margin-inline-end: 0;
}
.asset-column-comments :deep(> :not(.comments-section__header, .comment-empty)) {
  grid-column: 1 / -1;
}
.asset-column-comments :deep(.comment-roots:empty) {
  display: none;
}
@media (width <= 48rem) {
  .asset-column-comments {
    grid-template-columns: minmax(0, 1fr);
  }
  .asset-column-comments :deep(.comments-section__header > button) {
    grid-column: 1;
    grid-row: 3;
    justify-self: start;
    margin-inline-start: calc(var(--space-7) + var(--asset-overview-identity-gap));
  }
}
/* Ownership reads as one identity, with inherited custody kept as secondary context. */
.asset-owner-card {
  padding: var(--space-3);
}
.asset-owner-card h2 {
  font-size: var(--font-size-body);
  line-height: var(--line-height-heading);
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.asset-owner-card h2 svg {
  width: var(--space-5);
  height: var(--space-5);
  flex: none;
}
.asset-owner-card__identity {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  margin-top: var(--space-2);
}
.asset-owner-card__identity :deep(.owner-avatar) {
  background: var(--entity-data-asset-background);
  color: var(--entity-data-asset-color);
}
.asset-owner-card__identity :deep(.user-link) {
  color: var(--fg-heading);
  font-weight: var(--font-weight-semibold);
  line-height: var(--line-height-heading);
}
.asset-owner-card__identity p,
.asset-owner-card__inherited {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}

.asset-owner-card .asset-detail-inline-link {
  min-height: var(--space-5);
}
.asset-owner-card__identity > div {
  display: grid;
  gap: var(--space-1);
}
.asset-owner-card__identity p {
  margin: 0;
  line-height: var(--line-height-heading);
}
</style>

<style src="../../styles/detail-cards.css"></style>

<script setup lang="ts">
// Source browsing shares these page-class styles across the detail and its nested tabs.
import './source-system-detail.css';
import { anonymousVisitor } from '../../services/accessState';
import SourceSystemOverview from './SourceSystemOverview.vue';
import { isUnconnectedSyntheticSource } from './syntheticSource';
import SourceSqlWarehouse from './SourceSqlWarehouse.vue';
import SourceLineageAdapter from './SourceLineageAdapter.vue';
import SourceSettingsCard from './SourceSettingsCard.vue';
import SodaMappingOptions from './SodaMappingOptions.vue';
import SourceScanProgressDialog from './SourceScanProgressDialog.vue';
import { useSourceScanProgress } from '../../composables/useSourceScanProgress';
import MarketplacePage from '../shared/MarketplacePage.vue';
import { sourceSystemBreadcrumbs } from '../asset/assetBreadcrumbs';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import SourceMarketplaceCatalogs from './SourceMarketplaceCatalogs.vue';
import MarketplaceActionsMenu from '../shared/MarketplaceActionsMenu.vue';
import ManualAssetWorkbookDialog from './ManualAssetWorkbookDialog.vue';
import { downloadManualAssetTemplate } from '../../services/manualAssetWorkbook';
import type { ManualWorkbookResult } from '../../services/generated/manual_workbook_result';
import MarketplacePageHeader from '../shared/MarketplacePageHeader.vue';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { lazyComponent } from '../shared/lazyComponent';
import {
  ArrowRight,
  CalendarDays,
  Download,
  Link2,
  Pencil,
  Play,
  RefreshCw,
  Server,
  Upload,
  X,
} from '@lucide/vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import UserLink from '../shared/UserLink.vue';
import SourceReconciliation from './SourceReconciliation.vue';
import SourceAssetBrowser from './SourceAssetBrowser.vue';
import SourceAssetDetails from './SourceAssetDetails.vue';
import SourceDatabaseBrowser from './SourceDatabaseBrowser.vue';
import SourceSystemSetup from './SourceSystemSetup.vue';
import SourceSystemRecords from './SourceSystemRecords.vue';
import SourceOperationHistory from './SourceOperationHistory.vue';
import SourceFilterGroups from './SourceFilterGroups.vue';
import { getEffectiveCapabilities } from '../../services/authorization';
import { getUserIdentities } from '../../services/auth';
import { getSourceLineage } from '../../services/sourceLineage';
import type { SourceLineageRead } from '../../services/generated/source_lineage_read';
import type { ConnectorOptionField } from '../../services/generated/connector_option_field';
import {
  getSourceConnection,
  getSourceSchedule,
  getSourceSystem,
  getSourceRelationshipCount,
  listSourceContainers,
  sourceTypeLabel,
  testSourceConnection,
  updateSourceSystem,
} from '../../services/sourceSystems';
import { listPolicies, type PolicyRead } from '../../services/sourceScanPolicies';
import type { SourceSystemDetailView } from '../../services/sourceSystems';
import type { SourceSystemConnectionRead } from '../../services/generated/source_system_connection_read';
import type { SourceSystemSyncScheduleRead } from '../../services/generated/source_system_sync_schedule_read';
import type { SourceSystemSyncRunRead } from '../../services/generated/source_system_sync_run_read';
import type { SourceContainerRead } from '../../services/generated/source_container_read';

const props = withDefaults(defineProps<{ systemId: number; activeTab?: string }>(), {
  activeTab: 'overview',
});
const emit = defineEmits<{ navigate: [route: string] }>();
const system = ref<SourceSystemDetailView | null>(null);
// Optional totals never block source identity, history or live progress.
const relationshipCountLoading = ref(false);
const relationshipCountError = ref(false);
// Configuration controls require administrator authority, independently of catalogue reads.
const canManage = ref(false);
// Keep the browse view available alongside an explicitly entered edit mode.
const ManualAssetEditor = lazyComponent(() => import('../asset/ManualAssetEditor.vue'));
const editingManualTables = ref(false);
const tableEditTrigger = ref<HTMLButtonElement>();
const canManageAssets = ref(false);
const workbookOpen = ref(false);
const templatePending = ref(false);
const canAccessFilterGroups = ref(false);
// Description editing and saved-scan execution do not confer configuration access.
const canEditDescription = ref(false);
const canInitiateScan = ref(false);
// A signed-in catalogue reader sees source identity and inventory without operational panels.
const catalogueOnly = computed(
  () => !anonymousVisitor.value && !canManage.value && !canInitiateScan.value,
);
const descriptionEditing = ref(false);
const descriptionDraft = ref('');
const descriptionSaving = ref(false);
const descriptionError = ref('');
const connection = ref<SourceSystemConnectionRead | null>(null);
const schedule = ref<SourceSystemSyncScheduleRead | null>(null);
const lineage = ref<SourceLineageRead | null>(null);
const lineageLoading = ref(false);
const lineageError = ref('');
const containers = ref<SourceContainerRead[]>([]);
const publishedPolicy = ref<PolicyRead>();
const policyReadError = ref('');
const run = ref<SourceSystemSyncRunRead | null>(null);
const loading = ref(true);
const testing = ref(false);
const error = ref('');
const settingsError = ref('');
const notice = ref('');
const serverVersion = ref<string | null>(null);
const refreshKey = ref(0);
const editing = computed(() => props.activeTab === 'edit');
const ownerName = ref('');
const ownerLoading = ref(false);
const ownerError = ref('');
const selectedAsset = ref<number | null>(null);
let disposed = false;
let revision = 0;
// A durable run stays observable independently of the dialog's open state.
const {
  open: progressOpen,
  submitting: busy,
  progress,
  connectionError: progressConnectionError,
  startError,
  monitor,
  stop: stopMonitoring,
  start: startScan,
  reconnect,
  cancel: cancelScan,
  cancelling,
  reset: resetScan,
} = useSourceScanProgress(
  () => props.systemId,
  run,
  async (status) => {
    notice.value =
      status === 'succeeded'
        ? isSoda.value
          ? 'Quality scan completed successfully.'
          : 'Metadata scan completed successfully.'
        : status === 'partially_succeeded'
          ? 'Scan partially succeeded. Review scan history before retrying.'
          : `Scan ${status}. Review scan history before retrying.`;
    await load(false);
  },
);
const activeRun = computed(() =>
  ['queued', 'running'].includes(run.value?.status ?? system.value?.sync_status ?? ''),
);
// Manual sources retain their catalogue tabs without connector operations.
const manualSource = computed(() => system.value?.source_type === 'manual');
const unconnectedSynthetic = computed(
  () => !!system.value && isUnconnectedSyntheticSource(system.value),
);
const configurationOnly = computed(
  () => system.value?.connector_configuration?.flow === 'configuration',
);
const isSoda = computed(() => system.value?.connector_configuration?.code === 'soda');
// Physical Source Systems are root nodes; quality-only provider navigation stays unchanged.
const physicalBreadcrumbs = computed(() => sourceSystemBreadcrumbs(system.value?.name));
// An explicitly anonymous REST connection is ready without a stored secret; bearer and MySQL still require one.
const anonymousConnection = computed(() => {
  const options = connection.value?.connection_options_json;
  const profile = system.value?.connector_configuration;
  const selector = profile?.authentication_option;
  const mode =
    selector && options && selector in options
      ? (options as Record<string, unknown>)[selector]
      : profile?.default_authentication;
  return (
    profile?.authentication_modes?.some(
      (value) => value.code === mode && value.credential_kind === 'none',
    ) ?? false
  );
});
const canScan = computed(
  () =>
    !manualSource.value &&
    !unconnectedSynthetic.value &&
    (isSoda.value ? canManage.value : canInitiateScan.value) &&
    (!configurationOnly.value || isSoda.value) &&
    (!isSoda.value || Object.keys(sodaMapping.value?.catalog_asset_ids ?? {}).length > 0) &&
    !busy.value &&
    system.value?.is_active &&
    (canManage.value
      ? (system.value.credentials_configured || anonymousConnection.value) &&
        connection.value?.is_enabled
      : system.value.connection_configured),
);
// Catalog-root browsing follows adapter capabilities; it does not enable Unity Catalog's mapping workflow.
const hasCatalogRoots = computed(
  () => system.value?.connector_configuration?.container_kinds?.[0] === 'catalog',
);
// Prefer the registered adapter's name while retaining historical source labels for older responses.
const sourceTypeName = computed(
  () =>
    system.value?.connector_configuration?.name || sourceTypeLabel(system.value?.source_type || ''),
);
const connectionOptions = computed(
  () => new Map<string, unknown>(Object.entries(connection.value?.connection_options_json ?? {})),
);
const sodaMapping = computed(() => {
  const options = connection.value?.connection_options_json;
  return system.value?.connector_configuration?.code === 'soda' &&
    options &&
    'datasource_ids' in options
    ? options
    : null;
});
const authenticationLabel = computed(() => {
  const profile = system.value?.connector_configuration;
  const mode = profile?.authentication_option
    ? (connectionOptions.value.get(profile.authentication_option) ?? profile.default_authentication)
    : profile?.default_authentication;
  return (
    profile?.authentication_modes?.find((item) => item.code === mode)?.label ??
    (profile?.credential_kind === 'token' ? 'Token' : 'Username and password')
  );
});
const connectorSettings = computed(() =>
  (system.value?.connector_configuration?.option_fields ?? []).map((field) => ({
    key: field.key,
    label: field.label,
    value: optionLabel(
      field,
      connectionOptions.value.has(field.key)
        ? connectionOptions.value.get(field.key)
        : field.default,
    ),
  })),
);
function optionLabel(field: ConnectorOptionField, value: unknown): string {
  if (value == null || value === '' || (Array.isArray(value) && !value.length))
    return ['schemas', 'names'].includes(field.kind) ? 'No filter (all accessible)' : 'Not set';
  if (Array.isArray(value)) return value.join(', ');
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  return field.choices?.find((choice) => choice.value === String(value))?.label ?? String(value);
}
const healthLabel = computed(
  () =>
    ({
      succeeded: 'Connected',
      failed: 'Connection failed',
      untested: 'Not tested',
      not_configured: 'Not configured',
    })[system.value?.connection_health ?? 'not_configured'],
);
// Adapter-declared dataset/field semantics keep document stores out of relational labels and mapping flows.
const datasetType = computed(() => system.value?.connector_configuration?.dataset_type ?? 'table');
const fieldType = computed(() => system.value?.connector_configuration?.field_type ?? 'column');
// Deployment targets belong to a Unity Catalog registration and administrator settings.
const canManageMarketplaceCatalogs = computed(
  () =>
    canManage.value &&
    ['unity_catalog', 'databricks_unity_catalog'].includes(system.value?.source_type ?? ''),
);

// Domain-owned Unity Catalog connections inherit ownership without a catalog mapping workspace.
const canMapCatalogs = computed(
  () => canManageMarketplaceCatalogs.value && system.value?.data_domain_id == null,
);

const tabs = computed(() =>
  configurationOnly.value
    ? [
        { key: 'overview', label: 'Overview' },
        ...(canManage.value && isSoda.value
          ? [{ key: 'catalog-mapping', label: 'Catalog mapping' }]
          : []),
        ...((canManage.value || anonymousVisitor.value) && isSoda.value
          ? [{ key: 'history', label: 'Scan history' }]
          : []),
        ...(canManageMarketplaceCatalogs.value
          ? [{ key: 'reconciliation', label: 'Reconciliation' }]
          : []),
        ...(canManage.value ? [{ key: 'settings', label: 'Settings' }] : []),
      ]
    : [
        { key: 'overview', label: 'Overview' },
        // One Data Assets section opens the catalog hierarchy, including schemas, tables and columns.
        ...(hasCatalogRoots.value
          ? [{ key: 'catalogs', label: 'Data Assets' }]
          : [
              {
                key: 'databases',
                label: 'Databases',
                count: system.value?.asset_counts.database,
              },
              {
                key: 'tables',
                label:
                  datasetType.value === 'collection' ? 'Collections & views' : 'Tables & views',
                count: system.value
                  ? (system.value.asset_counts[datasetType.value] ?? 0) +
                    (system.value.asset_counts.view ?? 0)
                  : undefined,
              },
              {
                key: 'columns',
                label: fieldType.value === 'field' ? 'Fields' : 'Columns',
                count: system.value?.asset_counts[fieldType.value],
              },
              ...(!anonymousVisitor.value && !catalogueOnly.value
                ? [
                    {
                      key: 'relationships',
                      label: 'Relationships',
                      count: system.value?.relationship_count,
                    },
                  ]
                : []),
            ]),
        ...(!manualSource.value && !catalogueOnly.value
          ? [{ key: 'history', label: 'Scan history' }]
          : []),
        // Catalog mapping is available directly for Unity Catalog administrators.
        ...(canMapCatalogs.value ? [{ key: 'mapping-catalogs', label: 'Mapping Catalogs' }] : []),
        // Database connectors retain one source-level Data Domain rather than a catalog delegation workflow.
        ...(manualSource.value ||
        system.value?.connector_configuration?.flow === 'database' ||
        !(canManage.value || canAccessFilterGroups.value)
          ? []
          : [{ key: 'filter-groups', label: 'Filter Groups' }]),
        ...(canManageMarketplaceCatalogs.value
          ? [{ key: 'marketplace-catalogs', label: 'Marketplace catalogs' }]
          : []),
        ...(canManageMarketplaceCatalogs.value
          ? [{ key: 'reconciliation', label: 'Reconciliation' }]
          : []),
        ...(canManage.value ? [{ key: 'settings', label: 'Settings' }] : []),
      ],
);
function date(value?: string | null) {
  return value
    ? new Date(`${value}${/Z|[+-]\d\d:\d\d$/.test(value) ? '' : 'Z'}`).toLocaleString('en-GB', {
        dateStyle: 'medium',
        timeStyle: 'short',
      })
    : '—';
}
function tab(key: string) {
  selectedAsset.value = null;
  emit(
    'navigate',
    `admin/technical-metadata/source-systems/${props.systemId}${key === 'overview' ? '' : `/${key}`}`,
  );
}
async function closeTableEditor(count?: number) {
  // Refresh the inventory after a successful transaction and restore keyboard focus.
  editingManualTables.value = false;
  if (count) {
    notice.value = count === 1 ? '1 Asset saved.' : `${count} Assets saved.`;
    void load(false);
  }
  await nextTick();
  tableEditTrigger.value?.focus();
}
async function downloadTemplate() {
  // Keep template downloads scoped to the source the user is viewing.
  if (!system.value || templatePending.value) return;
  templatePending.value = true;
  try {
    await downloadManualAssetTemplate(system.value.code);
  } catch (caught) {
    notice.value =
      caught instanceof Error ? caught.message : 'The template could not be downloaded.';
  } finally {
    templatePending.value = false;
  }
}
function workbookImported(result: ManualWorkbookResult) {
  // Refresh inventory and show the committed receipt after the dialog closes.
  workbookOpen.value = false;
  notice.value = `Asset metadata imported. ${result.created ?? 0} created · ${result.updated ?? 0} updated · ${result.unchanged ?? 0} unchanged.`;
  void load(false);
}
async function load(startMonitor = true) {
  const current = ++revision;
  loading.value = true;
  error.value = '';
  try {
    const [result, capabilities] = await Promise.all([
      getSourceSystem(props.systemId, false),
      getEffectiveCapabilities('source_system', { resourceId: props.systemId }).catch(() => null),
    ]);
    if (disposed || current !== revision) return;
    system.value = result;
    canManage.value = capabilities?.edit === true;
    canManageAssets.value = capabilities?.manage_assets === true;
    canAccessFilterGroups.value = capabilities?.access_filter_groups === true;
    canEditDescription.value = capabilities?.edit_description === true;
    canInitiateScan.value = !manualSource.value && (capabilities?.scan === true || canManage.value);
    if (!catalogueOnly.value) void loadRelationshipCount(current);
    void loadOwner(result.application_owner_id, current);
    run.value = result.active_sync_run ?? result.latest_sync_run;
    refreshKey.value += 1;
    if (
      (startMonitor || result.active_sync_run) &&
      canInitiateScan.value &&
      activeRun.value &&
      run.value
    )
      monitor(run.value.id);
    // Read the active immutable snapshot after reload; a newer draft must not replace this summary.
    publishedPolicy.value = undefined;
    policyReadError.value = '';
    if (canManage.value && result.active_scan_policy_id) {
      void listPolicies(props.systemId)
        .then((policies) => {
          if (!disposed && current === revision)
            publishedPolicy.value = policies.find(
              (policy) => policy.id === result.active_scan_policy_id,
            );
        })
        .catch(() => {
          if (!disposed && current === revision)
            policyReadError.value = 'Unable to load the published scan policy. Refresh to retry.';
        });
    }
    settingsError.value = '';
    lineage.value = null;
    lineageError.value = '';
    // Delegated editors can inspect mappings without authority to read connection credentials or schedules.
    if (
      manualSource.value ||
      !canManage.value ||
      (props.activeTab === 'filter-groups' && result.connection_health === 'not_configured')
    ) {
      connection.value = null;
      schedule.value = null;
      containers.value = [];
      return;
    }
    try {
      const [settings, timing, choices] = await Promise.all([
        getSourceConnection(props.systemId),
        !configurationOnly.value || isSoda.value
          ? getSourceSchedule(props.systemId)
          : Promise.resolve(null),
        configurationOnly.value ? Promise.resolve([]) : listSourceContainers(props.systemId),
      ]);
      if (disposed || current !== revision) return;
      connection.value = settings;
      schedule.value = timing;
      containers.value = choices;
      if (props.activeTab === 'settings' && !configurationOnly.value) void loadLineage(current);
    } catch {
      if (!disposed && current === revision)
        settingsError.value =
          'Unable to load connection, schedule or filter settings. Refresh to retry.';
    }
  } catch {
    if (!disposed && current === revision)
      error.value = 'Unable to load source system. Please retry.';
  } finally {
    if (!disposed && current === revision) loading.value = false;
  }
}
async function loadRelationshipCount(current = revision) {
  // Discard results from a previous source/reload; a failed count is unknown rather than zero.
  if (system.value) system.value.relationship_count = null;
  relationshipCountLoading.value = true;
  relationshipCountError.value = false;
  try {
    const result = await getSourceRelationshipCount(props.systemId);
    if (disposed || current !== revision) return;
    if (result.status !== 'available' || result.count === null) {
      relationshipCountError.value = true;
    } else if (system.value) system.value.relationship_count = result.count;
  } catch {
    if (!disposed && current === revision) relationshipCountError.value = true;
  } finally {
    if (!disposed && current === revision) relationshipCountLoading.value = false;
  }
}
async function loadLineage(current: number) {
  lineageLoading.value = true;
  lineageError.value = '';
  try {
    const result = await getSourceLineage(props.systemId);
    if (!disposed && current === revision) lineage.value = result;
  } catch {
    if (!disposed && current === revision)
      lineageError.value =
        'Unable to load lineage settings. Retry to view the saved configuration.';
  } finally {
    if (!disposed && current === revision) lineageLoading.value = false;
  }
}
async function loadOwner(ownerId: number | null, current: number) {
  ownerName.value = '';
  ownerError.value = '';
  ownerLoading.value = ownerId !== null;
  if (ownerId === null) return;
  try {
    const users = await getUserIdentities([ownerId]);
    if (disposed || current !== revision) return;
    const owner = users.find((user) => user.id === ownerId);
    if (!owner) {
      ownerError.value = 'Application owner could not be found.';
      return;
    }
    ownerName.value = [owner.firstname, owner.lastname].filter(Boolean).join(' ') || owner.username;
  } catch {
    if (!disposed && current === revision) ownerError.value = 'Unable to load application owner.';
  } finally {
    if (!disposed && current === revision) ownerLoading.value = false;
  }
}
async function saveDescription() {
  // Submit only prose, so an owner cannot accidentally change privileged source settings.
  if (!canEditDescription.value || descriptionSaving.value) return;
  descriptionSaving.value = true;
  descriptionError.value = '';
  try {
    await updateSourceSystem(props.systemId, { description: descriptionDraft.value });
    descriptionEditing.value = false;
    await load(false);
  } catch {
    descriptionError.value = 'Unable to save the description. Refresh and try again.';
  } finally {
    descriptionSaving.value = false;
  }
}

async function testConnection() {
  // Anonymous local REST connections are testable without manufacturing a stored credential.
  if (testing.value || !(system.value?.credentials_configured || anonymousConnection.value)) return;
  testing.value = true;
  error.value = '';
  notice.value = '';
  try {
    const result = await testSourceConnection(props.systemId);
    if (disposed) return;
    serverVersion.value = result.server_version ?? null;
    notice.value = result.success
      ? `Connection successful${result.latency_ms != null ? ` · ${Math.round(result.latency_ms)} ms` : ''}`
      : 'Connection failed. Check the saved connection settings.';
    // The test result already contains the saved connection evidence; keep the inventory and header mounted.
    const health = result.success ? 'succeeded' : 'failed';
    if (system.value) {
      system.value.connection_health = health;
      system.value.last_connection_test_at = result.checked_at;
    }
    if (connection.value) {
      connection.value.last_connection_test_status = health;
      connection.value.last_connection_test_at = result.checked_at;
      connection.value.last_connection_test_message = result.sanitized_message ?? null;
    }
  } catch {
    if (!disposed)
      error.value = 'Connection test unavailable. Check the saved settings and try again.';
  } finally {
    if (!disposed) testing.value = false;
  }
}
async function refreshSodaMapping() {
  // Update scan eligibility and Settings as soon as the mapping is saved or cleared.
  const id = props.systemId;
  const current = revision;
  try {
    const updated = await getSourceConnection(id);
    if (!disposed && current === revision && id === props.systemId) connection.value = updated;
  } catch {
    if (!disposed && current === revision)
      notice.value =
        'Catalog mapping was saved, but connection settings could not be refreshed. Reload the page before scanning.';
  }
}
async function queueScan() {
  // A separate action makes creating another durable request deliberate rather than a progress-dialog side effect.
  if (!canScan.value) return;
  await startScan(true);
  error.value = startError.value;
  if (props.activeTab === 'history') refreshKey.value += 1;
}
async function sync() {
  // Reopening progress follows the existing execution; queueing another request is a separate action.
  if (unconnectedSynthetic.value || (isSoda.value ? !canManage.value : !canInitiateScan.value))
    return;
  if (activeRun.value || busy.value) {
    progressOpen.value = true;
    return;
  }
  if (!canScan.value) return;
  error.value = '';
  notice.value = '';
  const previousRun = run.value?.id;
  await startScan();
  if (!disposed) {
    error.value = startError.value;
    // An accepted execution belongs in history immediately, independently of whether its dialog remains open.
    if (props.activeTab === 'history' && run.value?.id && run.value.id !== previousRun)
      refreshKey.value += 1;
  }
}
function edit() {
  // Both entry points use a reloadable editor URL rather than a hidden local mode.
  tab('edit');
}
watch(
  () => props.systemId,
  () => {
    resetScan();
    workbookOpen.value = false;
    editingManualTables.value = false;
    void load();
  },
  { immediate: true },
);
watch(
  () => props.activeTab,
  (value) => {
    if (value !== 'tables') editingManualTables.value = false;
    if (value === 'settings' && !loading.value && canManage.value) void loadLineage(revision);
  },
);
onBeforeUnmount(() => {
  disposed = true;
  revision += 1;
  stopMonitoring();
});

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() =>
  tabs.value.map((item) => ({
    ...item,
    id: item.key,
    controlId: `source-system-${item.key}`,
    count: item.count?.toLocaleString(),
    href: `#admin/technical-metadata/source-systems/${props.systemId}${item.key === 'overview' ? '' : '/' + item.key}`,
  })),
);
</script>

<template>
  <SourceScanProgressDialog
    :connector-type="system?.connector_configuration?.code"
    :scope-notice="system?.connector_configuration?.discovery_notice"
    :open="progressOpen"
    :source-name="system?.name ?? 'Source system'"
    :run="run"
    :progress="progress"
    :submitting="busy"
    :connection-error="progressConnectionError"
    :start-error="startError"
    :cancelling="cancelling"
    :can-cancel="canManage"
    @cancel="cancelScan"
    @close="progressOpen = false"
    @reconnect="reconnect"
  />
  <MarketplacePage
    as="div"
    class="source-detail-page"
    :class="{
      'source-detail-page--history': activeTab === 'history',
      'source-detail-page--overview': activeTab === 'overview',
    }"
    :aria-busy="loading"
    hero-family="source-system"
    :hero-visible="!!(system && !loading)"
    :breadcrumb-hierarchy="!isSoda"
    :breadcrumbs="
      !isSoda
        ? physicalBreadcrumbs
        : [
            { label: 'Home', href: '#discover' },
            { label: 'Source systems', href: '#admin/technical-metadata/source-systems' },
            {
              label: system?.name || 'Source system',
              href:
                system && activeTab !== 'overview'
                  ? `#admin/technical-metadata/source-systems/${systemId}`
                  : undefined,
            },
            ...(activeTab !== 'overview'
              ? [
                  {
                    label: editing
                      ? 'Edit source system'
                      : (tabs.find((item) => item.key === activeTab)?.label ?? activeTab),
                  },
                ]
              : []),
          ]
    "
    ><template #header
      ><MarketplacePageHeader
        v-if="system"
        embedded
        hero-family="source-system"
        entity-emphasis="detail"
        variant="banner"
        :show-brand-statement="false"
        class="source-detail-header"
      >
        <!-- Shared identity tracks align the source with other detail page headers. -->
        <template #title>
          <div class="source-title-row">
            <h1 class="page-header__title">{{ editing ? `Edit ${system.name}` : system.name }}</h1>
            <MarketplaceStatusBadge
              v-if="!editing"
              :label="
                manualSource
                  ? 'Manual metadata'
                  : activeTab === 'overview' || catalogueOnly || anonymousVisitor
                    ? system.environment || 'Environment not set'
                    : healthLabel
              "
              :tone="
                activeTab === 'overview' || catalogueOnly || anonymousVisitor
                  ? 'neutral'
                  : system.connection_health === 'succeeded'
                    ? 'success'
                    : system.connection_health === 'failed'
                      ? 'warning'
                      : 'neutral'
              "
              with-indicator
            />
          </div>
        </template>
        <template #metadata>
          <p v-if="!editing" class="source-meta">
            <span>{{
              system ? [sourceTypeName, serverVersion].filter(Boolean).join(' ') : 'Loading...'
            }}</span
            ><template v-if="activeTab === 'overview' || catalogueOnly || anonymousVisitor"
              ><span>{{
                system.application_domain_name || 'No Application Domain'
              }}</span></template
            ><template v-else
              ><span>{{ system?.environment || '—' }}</span
              ><span v-if="canManage">{{ connection?.host || '—' }}</span></template
            >
          </p>
          <p v-if="editing || activeTab !== 'history'" class="source-description">
            {{
              editing
                ? manualSource
                  ? 'Review source information.'
                  : 'Review source information, connection settings and metadata discovery.'
                : system.description || '—'
            }}
          </p>
        </template>
        <template #action
          ><div v-if="!editing" class="source-header-actions">
            <div class="source-header-buttons">
              <MarketplaceActionsMenu
                v-if="manualSource && system.is_active && canManageAssets"
                :key="system.id"
                label="Asset maintenance actions"
                compact
                mobile-align="right"
              >
                <button
                  class="action-item"
                  role="menuitem"
                  type="button"
                  :disabled="templatePending"
                  @click="downloadTemplate"
                >
                  <Download aria-hidden="true" /><span>Download Excel template</span>
                </button>
                <button
                  class="action-item"
                  role="menuitem"
                  type="button"
                  @click="workbookOpen = true"
                >
                  <Upload aria-hidden="true" /><span>Upload asset metadata…</span>
                </button>
              </MarketplaceActionsMenu>
              <button
                v-if="canManage && !manualSource"
                type="button"
                class="button button-secondary secondary-button"
                :disabled="
                  !canManage ||
                  testing ||
                  loading ||
                  !(system?.credentials_configured || anonymousConnection) ||
                  !connection?.is_enabled
                "
                @click="testConnection"
              >
                <RefreshCw :size="16" aria-hidden="true" />{{
                  testing ? 'Testing connection...' : 'Test connection'
                }}
              </button>
              <button
                v-if="
                  activeRun && ((!configurationOnly && canInitiateScan) || (isSoda && canManage))
                "
                type="button"
                class="button secondary-button"
                :disabled="!canScan"
                @click="queueScan"
              >
                Queue another scan
              </button>
              <button
                v-if="
                  !catalogueOnly &&
                  (unconnectedSynthetic ||
                    (!manualSource && (!configurationOnly || (isSoda && canManage))))
                "
                type="button"
                class="button save-button"
                :disabled="
                  unconnectedSynthetic ||
                  (isSoda ? !canManage : !canInitiateScan) ||
                  (!activeRun && !busy && !canScan)
                "
                @click="sync"
              >
                <Play :size="16" aria-hidden="true" />{{
                  busy
                    ? 'Queueing…'
                    : activeRun
                      ? 'In Progress'
                      : isSoda
                        ? 'Scan quality'
                        : 'Scan metadata'
                }}
              </button>
            </div>
            <div
              v-if="
                !catalogueOnly &&
                !manualSource &&
                !configurationOnly &&
                activeTab !== 'history' &&
                activeTab !== 'overview'
              "
              class="source-last-scan"
            >
              <span>Last scanned {{ date(system?.last_successful_sync_at) }}</span
              ><MarketplaceStatusBadge
                v-if="run"
                :label="run.status.replace(/_/g, ' ')"
                :tone="
                  run.status === 'succeeded'
                    ? 'success'
                    : run.status === 'failed'
                      ? 'warning'
                      : 'neutral'
                "
              />
            </div>
          </div> </template></MarketplacePageHeader
    ></template>

    <!-- Page sections share the unboxed navigation band used by Asset detail pages. -->
    <template v-if="!editing" #navigation
      ><div class="source-detail-shell">
        <MarketplacePageNavigation
          scope="page"
          class="source-tabs technical-metadata-tabs"
          aria-label="Source system sections"
          :items="pageNavigationItems"
          :active-id="activeTab"
          mode="links"
          @select="
            (id, event) => {
              event.preventDefault();
              tab(id);
            }
          "
        /></div
    ></template>
    <div v-if="notice" class="source-notice" role="status">
      <span>{{ notice }}</span>
      <button
        type="button"
        class="source-icon-button"
        aria-label="Dismiss notification"
        @click="notice = ''"
      >
        <X :size="16" aria-hidden="true" />
      </button>
    </div>
    <p v-if="error" class="source-error" role="alert">
      {{ error }} <button type="button" class="source-text-button" @click="load()">Retry</button>
    </p>
    <p v-if="settingsError" class="source-error" role="alert">
      {{ settingsError }}
      <button type="button" class="source-text-button" @click="load()">Refresh</button>
    </p>
    <MarketplaceDetailLayout
      sidebar="source"
      position="left"
      collapse="navigation"
      v-if="loading && !system"
      class="source-overview-grid"
    >
      <section class="source-card source-skeleton" role="status">
        Loading source properties...
      </section>
      <section class="source-card source-skeleton" role="status">
        Loading discovered metadata...
      </section>
    </MarketplaceDetailLayout>
    <template v-if="system">
      <ManualAssetWorkbookDialog
        v-if="workbookOpen && manualSource && canManageAssets"
        :key="system.id"
        :source-code="system.code"
        :source-name="system.name"
        @close="workbookOpen = false"
        @imported="workbookImported"
      />
      <SourceSystemSetup
        v-if="editing && canManage"
        :key="system.id"
        :system="system"
        :source-types="[{ code: system.source_type, name: sourceTypeName }]"
        guided-edit
        @cancel="tab('settings')"
        @saved="(_source, destination) => tab(destination ?? 'settings')"
      />
      <p v-else-if="editing && !loading" class="source-error" role="alert">
        You do not have permission to edit this source system.
      </p>
      <SourceFilterGroups
        v-if="activeTab === 'filter-groups' && (canManage || canAccessFilterGroups)"
        :source="system"
        @changed="load(false)"
      />
      <p v-else-if="activeTab === 'filter-groups'" class="source-error" role="alert">
        You do not have permission to access Filter Groups for this source system.
      </p>
      <SourceSystemSetup
        v-if="activeTab === 'mapping-catalogs' && canMapCatalogs"
        :key="`mapping-${system.id}`"
        :system="system"
        :source-types="[{ code: system.source_type, name: sourceTypeName }]"
        mapping-only
        @saved="tab('overview')"
      />
      <p v-else-if="activeTab === 'mapping-catalogs'" class="source-error" role="alert">
        Catalog mapping is available only to administrators of Unity Catalog connections with shared
        data ownership.
      </p>
      <SourceMarketplaceCatalogs
        v-if="activeTab === 'marketplace-catalogs' && canManageMarketplaceCatalogs"
        :key="system.id"
        :source-id="system.id"
      />
      <template v-if="activeTab === 'reconciliation'">
        <SourceReconciliation v-if="canManageMarketplaceCatalogs" :source-id="system.id" />
        <p v-else class="source-error" role="alert">
          Reconciliation is available to Unity Catalog source administrators.
        </p>
      </template>
      <template v-if="activeTab === 'catalog-mapping'">
        <p v-if="!canManage || !isSoda" class="source-error" role="alert">
          Soda catalog mapping is available only to administrators of Soda Source Systems.
        </p>
        <p v-else-if="settingsError" class="source-error" role="alert">{{ settingsError }}</p>
        <p v-else-if="!connection" class="source-card" role="status">
          {{
            loading
              ? 'Loading saved Soda connection…'
              : 'Save a Soda connection before mapping catalogs.'
          }}
        </p>
        <SodaMappingOptions
          v-else
          :key="system.id"
          :connection="connection"
          @saved="refreshSodaMapping"
        />
      </template>
      <SourceSystemOverview
        v-if="
          activeTab === 'overview' &&
          (!configurationOnly || isSoda || catalogueOnly || unconnectedSynthetic)
        "
        :system="system"
        :refresh-key="refreshKey"
        :can-scan="!!canScan"
        :quality="isSoda"
        :catalogue-only="catalogueOnly"
        :configuration-only="configurationOnly"
        :can-manage-catalog-mapping="canManage"
        :relationship-count-loading="relationshipCountLoading"
        :relationship-count-error="relationshipCountError"
        @retry-relationship-count="loadRelationshipCount()"
        @navigate="tab"
        @scan="sync"
      >
        <template #about>
          <header class="source-card-heading">
            <h2>About this source</h2>
            <button
              v-if="canManage"
              type="button"
              class="button button-secondary secondary-button"
              @click="edit"
            >
              <Pencil :size="14" aria-hidden="true" /> Edit
            </button>
          </header>
          <!-- Owners can maintain the source description without opening privileged setup. -->
          <button
            v-if="canEditDescription && !canManage && !descriptionEditing"
            type="button"
            class="button button-secondary"
            @click="
              descriptionDraft = system.description || '';
              descriptionEditing = true;
              descriptionError = '';
            "
          >
            Edit description
          </button>
          <form
            v-if="descriptionEditing && canEditDescription"
            class="source-description-editor"
            @submit.prevent="saveDescription"
          >
            <label for="source-description" class="glossary-form-label">Description</label>
            <textarea
              id="source-description"
              class="glossary-form-control glossary-form-control--textarea"
              v-model="descriptionDraft"
              rows="4"
              :disabled="descriptionSaving"
            />
            <p v-if="descriptionError" role="alert" class="source-error">{{ descriptionError }}</p>
            <button type="submit" class="button button-primary" :disabled="descriptionSaving">
              {{ descriptionSaving ? 'Saving…' : 'Save description' }}
            </button>
            <button
              type="button"
              class="button button-secondary"
              :disabled="descriptionSaving"
              @click="descriptionEditing = false"
            >
              Cancel
            </button>
          </form>
          <p v-if="!descriptionEditing" class="source-description">
            {{ system.description || 'No description provided.' }}
          </p>
          <dl class="source-properties">
            <dt>Application Domain</dt>
            <dd>
              <a
                v-if="system.application_domain_id != null"
                :href="`#application-domains/${system.application_domain_id}`"
                >{{
                  system.application_domain_name ||
                  `Application domain ${system.application_domain_id}`
                }}</a
              >
              <span v-else>No Application Domain</span>
            </dd>
            <dt>Data Domain</dt>
            <dd>
              <template v-if="system.data_domain_id == null">
                <!-- Shared sources resolve business ownership at catalog or individual Asset level. -->
                <strong>Shared data ownership</strong>
                <span v-if="!catalogueOnly" class="source-domain-guidance"
                  >Assign Data Domains through catalog mappings or individual asset
                  assignments.</span
                >
              </template>
              <template v-else>
                <a :href="`#domains/${system.data_domain_id}`">{{
                  system.data_domain_name || `Data domain ${system.data_domain_id}`
                }}</a>
              </template>
            </dd>
            <dt>Application owner</dt>
            <dd>
              <span v-if="ownerLoading" role="status">Loading owner...</span>
              <template v-else-if="ownerError">
                <span role="alert">{{ ownerError }}</span>
                <button
                  type="button"
                  class="source-system-type-toggle"
                  @click="loadOwner(system.application_owner_id, revision)"
                >
                  Retry
                </button>
              </template>
              <UserLink
                v-else
                :user-id="system.application_owner_id"
                :display-name="ownerName || 'Not assigned'"
              />
            </dd>
            <dt>Environment</dt>
            <dd>
              <MarketplaceStatusBadge
                v-if="system.environment"
                :label="system.environment"
                tone="success"
              /><span v-else>—</span>
            </dd>
          </dl>
          <a
            v-if="canManage"
            :href="`#admin/technical-metadata/source-systems/${systemId}/settings`"
            class="source-dashboard-link"
            @click.prevent="tab('settings')"
          >
            {{ manualSource ? 'Source settings' : 'Connection and scan configuration' }}
            <ArrowRight :size="16" aria-hidden="true" />
          </a>
        </template>
      </SourceSystemOverview>

      <SourceDatabaseBrowser
        :dataset-type="datasetType"
        :field-type="fieldType"
        v-else-if="activeTab === 'databases' || activeTab === 'catalogs'"
        :key="activeTab"
        :system-id="systemId"
        :refresh-key="refreshKey"
        :containers="containers"
        :container-type="
          activeTab === 'catalogs' ? 'catalog' : hasCatalogRoots ? 'schema' : 'database'
        "
        @refresh="load()"
      />
      <ManualAssetEditor
        v-else-if="
          activeTab === 'tables' &&
          editingManualTables &&
          manualSource &&
          system.is_active &&
          canManageAssets
        "
        :source-code="system.code"
        @cancel="closeTableEditor()"
        @saved="closeTableEditor"
      />
      <section v-else-if="activeTab === 'tables' || activeTab === 'columns'" class="source-card">
        <header class="source-card-heading">
          <div>
            <h2>
              {{
                activeTab === 'tables'
                  ? datasetType === 'collection'
                    ? 'Collections and views'
                    : 'Tables and views'
                  : fieldType === 'field'
                    ? 'Fields'
                    : 'Columns'
              }}
            </h2>
            <p>Persisted technical Assets for this source system.</p>
          </div>
          <div class="source-header-buttons">
            <button
              v-if="activeTab === 'tables' && manualSource && system.is_active && canManageAssets"
              ref="tableEditTrigger"
              type="button"
              class="button button-secondary"
              @click="editingManualTables = true"
            >
              <Pencil :size="16" aria-hidden="true" /> Edit tables and views
            </button>
            <button
              type="button"
              class="source-icon-button"
              aria-label="Refresh metadata"
              @click="load()"
            >
              <RefreshCw :size="17" />
            </button>
          </div>
        </header>
        <SourceAssetBrowser
          :dataset-type="datasetType"
          :manually-maintained="manualSource"
          :field-type="fieldType"
          :key="activeTab"
          :system-id="systemId"
          :kind="activeTab === 'tables' ? datasetType : fieldType"
          :containers="containers"
          :refresh-key="refreshKey"
          @select="selectedAsset = $event.id"
        />
        <SourceAssetDetails
          v-if="selectedAsset"
          :asset-id="selectedAsset"
          @close="selectedAsset = null"
        />
      </section>
      <SourceOperationHistory
        :source-name="system?.name"
        v-else-if="
          activeTab === 'history' && !anonymousVisitor && (canInitiateScan || canManage) && !isSoda
        "
        :system-id="systemId"
        :refresh-key="refreshKey"
        :settings-available="canManage"
        @settings="edit"
      />
      <SourceSystemRecords
        :quality="isSoda"
        :dataset-type="datasetType"
        :field-type="fieldType"
        :scope-notice="system?.connector_configuration?.discovery_notice"
        v-else-if="activeTab === 'relationships' || activeTab === 'history'"
        :key="activeTab"
        :system-id="systemId"
        :kind="activeTab"
        :live-run="run"
        :refresh-key="refreshKey"
        @asset="selectedAsset = $event"
      />
      <section
        v-else-if="activeTab === 'settings' || (configurationOnly && activeTab === 'overview')"
        class="source-card source-settings-page"
      >
        <header class="source-card-heading">
          <h2>Settings</h2>
          <button
            v-if="canManage"
            type="button"
            class="button button-secondary secondary-button"
            @click="edit"
          >
            <Pencil :size="14" /> Edit source system
          </button>
        </header>
        <p v-if="isSoda" class="source-muted" role="note">
          Quality scans retain only checks and latest evaluations that match existing eligible
          Tables, Views or Columns in the saved catalog mappings. They never create physical Assets.
          Unmapped scopes are excluded; scan history records aggregate counts only.
        </p>
        <div class="source-settings-grid">
          <SourceSettingsCard
            title="General information"
            :source-name="system.name"
            :rows="[
              { label: 'Type', value: sourceTypeName },
              { label: 'Environment', value: system.environment || '—' },
            ]"
          >
            <template #icon><Server :size="18" aria-hidden="true" /></template>
            <dl class="source-properties source-settings">
              <dt>Name</dt>
              <dd>{{ system.name }}</dd>
              <dt>Code</dt>
              <dd>{{ system.code }}</dd>
              <dt>Type</dt>
              <dd>{{ sourceTypeName }}</dd>
              <dt>Environment</dt>
              <dd>{{ system.environment || '—' }}</dd>
              <dt>Description</dt>
              <dd>{{ system.description || '—' }}</dd>
              <dt>Source enabled</dt>
              <dd>{{ system.is_active ? 'Yes' : 'No' }}</dd>
              <dt>Data Domain</dt>
              <dd>
                <template v-if="system.data_domain_id == null">
                  <strong>Shared data ownership</strong>
                  <span class="source-domain-guidance"
                    >Assign Data Domains through catalog mappings or individual asset
                    assignments.</span
                  >
                </template>
                <template v-else>{{
                  system.data_domain_name || `Data Domain ${system.data_domain_id}`
                }}</template>
              </dd>
              <dt>Application Domain</dt>
              <dd>
                {{
                  system.application_domain_name ||
                  (system.application_domain_id == null
                    ? 'Not assigned'
                    : `Application Domain ${system.application_domain_id}`)
                }}
              </dd>
              <dt>Application owner</dt>
              <dd>
                <span v-if="ownerLoading" role="status">Loading owner...</span>
                <span v-else-if="ownerError" role="alert"
                  >{{ ownerError }}
                  <button
                    type="button"
                    class="source-system-type-toggle"
                    @click="loadOwner(system.application_owner_id, revision)"
                  >
                    Retry
                  </button>
                </span>
                <UserLink
                  v-else
                  :user-id="system.application_owner_id"
                  :display-name="ownerName || 'Not assigned'"
                />
              </dd>
              <dt>External URL</dt>
              <dd>{{ system.external_url || 'Not set' }}</dd>
              <dt>Created</dt>
              <dd>{{ date(system.created_at) }}</dd>
              <dt>Updated</dt>
              <dd>{{ date(system.updated_at) }}</dd>
            </dl>
          </SourceSettingsCard>
          <template v-if="canManage && !settingsError && !manualSource">
            <SourceSettingsCard
              title="Connection"
              :source-name="system.name"
              :empty-message="connection ? undefined : 'Connection is not configured.'"
              :rows="
                connection
                  ? [
                      { label: 'Connection health', value: healthLabel },
                      {
                        label: connection.connector_type === 'odbc' ? 'Data source name' : 'Host',
                        value:
                          connection.connector_type === 'odbc' || !connection.port
                            ? connection.host
                            : `${connection.host}:${connection.port}`,
                      },
                    ]
                  : []
              "
            >
              <template #icon><Link2 :size="18" aria-hidden="true" /></template>
              <p v-if="!connection" class="source-muted">Connection is not configured.</p>
              <dl v-else class="source-properties source-settings">
                <dt>
                  {{
                    connection.connector_type === 'odbc' ? 'ODBC data source name (DSN)' : 'Host'
                  }}
                </dt>
                <dd>{{ connection.host }}</dd>
                <template v-if="connection.connector_type !== 'odbc'">
                  <dt>Port</dt>
                  <dd>{{ connection.port }}</dd>
                </template>
                <template
                  v-if="
                    connection.connector_type !== 'odbc' &&
                    system.connector_configuration?.flow === 'database'
                  "
                >
                  <dt>{{ system.connector_configuration?.database_label || 'Database name' }}</dt>
                  <dd>
                    {{
                      connection.database_name ||
                      (system.connector_configuration?.database_required
                        ? 'Not set'
                        : hasCatalogRoots
                          ? 'All accessible catalogs'
                          : 'All accessible non-system databases')
                    }}
                  </dd>
                </template>
                <dt>Authentication</dt>
                <dd>{{ authenticationLabel }}</dd>
                <template
                  v-if="
                    !anonymousConnection &&
                    system.connector_configuration?.credential_kind !== 'token'
                  "
                >
                  <dt>
                    {{
                      system.connector_configuration?.code === 'soda' ? 'API Key ID' : 'Username'
                    }}
                  </dt>
                  <dd>
                    {{
                      system.connector_configuration?.code === 'soda' &&
                      connection.username === 'token'
                        ? 'Stored with legacy credential'
                        : connection.username || '—'
                    }}
                  </dd>
                </template>
                <dt>Credentials</dt>
                <dd>
                  {{
                    anonymousConnection
                      ? 'Not required'
                      : connection.credentials_configured
                        ? 'Configured (stored securely)'
                        : 'Not configured'
                  }}
                </dd>
                <dt>Credential version</dt>
                <dd>{{ connection.credential_version }}</dd>
                <template v-if="sodaMapping?.target_connections?.length">
                  <dt>Dataset mapping target</dt>
                  <dd>
                    <a
                      :href="`#admin/technical-metadata/source-systems/${system.id}/catalog-mapping`"
                    >
                      {{ sodaMapping.target_connections.length }} Unity Catalog connections
                    </a>
                  </dd>
                  <dt>Soda datasource selections</dt>
                  <dd>{{ sodaMapping.datasource_ids?.length ?? 0 }} (stored by UUID)</dd>
                  <dt>Mapping behavior</dt>
                  <dd>Exact relative path; configuration and read-only validation only</dd>
                </template>
                <dt>Connection health</dt>
                <dd>{{ healthLabel }}</dd>
                <dt>Connection enabled</dt>
                <dd>{{ connection.is_enabled ? 'Yes' : 'No' }}</dd>
                <template
                  v-if="system.connector_configuration?.ssl_modes?.length || connection.ssl_mode"
                >
                  <dt>SSL mode</dt>
                  <dd>
                    {{
                      connection.ssl_mode ||
                      system.connector_configuration?.default_ssl_mode ||
                      'Connector default'
                    }}
                  </dd>
                </template>
                <dt>Last connection test</dt>
                <dd>{{ date(connection.last_connection_test_at) }}</dd>
                <dt>Last test status</dt>
                <dd>{{ connection.last_connection_test_status || 'Not tested' }}</dd>
                <dt>Last test message</dt>
                <dd>{{ connection.last_connection_test_message || '—' }}</dd>
                <dt>Updated</dt>
                <dd>{{ date(connection.updated_at) }}</dd>
              </dl>
              <section
                v-if="connection && connectorSettings.length"
                class="source-settings-section"
                aria-labelledby="source-settings-options"
              >
                <h3 id="source-settings-options">Connector options</h3>
                <dl class="source-properties source-settings">
                  <template v-for="field in connectorSettings" :key="field.key">
                    <dt>{{ field.label }}</dt>
                    <dd>{{ field.value }}</dd>
                  </template>
                </dl>
              </section>
            </SourceSettingsCard>
            <SourceSettingsCard
              v-if="!configurationOnly || isSoda"
              title="Automatic scanning"
              :source-name="system.name"
              :empty-message="schedule ? undefined : 'Automatic scanning is not configured.'"
              :rows="
                schedule
                  ? [
                      {
                        label: 'Schedule',
                        value: schedule.is_enabled ? 'Schedule on' : 'Schedule off',
                      },
                      {
                        label: schedule.cron_expression ? 'Cron schedule' : 'Polling interval',
                        value:
                          schedule.cron_expression ||
                          (schedule.interval_minutes
                            ? `${schedule.interval_minutes} minutes`
                            : 'Not set'),
                      },
                    ]
                  : []
              "
            >
              <template #icon><CalendarDays :size="18" aria-hidden="true" /></template>
              <p v-if="!schedule" class="source-muted">Automatic scanning is not configured.</p>
              <dl v-else class="source-properties source-settings">
                <dt>Schedule enabled</dt>
                <dd>{{ schedule.is_enabled ? 'Yes' : 'No' }}</dd>
                <dt>Polling interval</dt>
                <dd>
                  {{
                    schedule.interval_minutes ? `${schedule.interval_minutes} minutes` : 'Not set'
                  }}
                </dd>
                <dt>Cron schedule</dt>
                <dd>{{ schedule.cron_expression || 'Not set' }}</dd>
                <dt>Timezone</dt>
                <dd>{{ schedule.timezone || '—' }}</dd>
                <dt>Next scheduled scan</dt>
                <dd>{{ date(schedule.next_run_at) }}</dd>
                <dt>Last scan enqueued</dt>
                <dd>{{ date(schedule.last_enqueued_at) }}</dd>
                <dt>Updated</dt>
                <dd>{{ date(schedule.updated_at) }}</dd>
              </dl>
            </SourceSettingsCard>
          </template>
        </div>
        <template v-if="canManage && !settingsError && !manualSource">
          <SourceLineageAdapter
            v-if="!configurationOnly && connection?.connector_type === 'unity_catalog'"
            :system-id="systemId"
            :declared-enabled="!!lineage?.import_lineage"
            :runtime-enabled="connectionOptions.get('import_runtime_lineage') === true"
            :configuration-ready="!lineageLoading && !lineageError && !!lineage && !!connection"
            :configuration-error="lineageError"
            @retry="loadLineage(revision)"
            @configure="edit"
          />
          <section
            v-if="!configurationOnly && connection?.connector_type !== 'unity_catalog'"
            class="source-lineage-settings"
            aria-labelledby="source-settings-lineage"
          >
            <h3 id="source-settings-lineage">Lineage</h3>
            <p v-if="lineageLoading" role="status">Loading lineage settings...</p>
            <p v-else-if="lineageError" class="source-error" role="alert">
              {{ lineageError }}
              <button type="button" class="secondary-button" @click="loadLineage(revision)">
                Retry
              </button>
            </p>
            <dl v-else-if="lineage" class="source-properties source-settings">
              <dt>Import lineage</dt>
              <dd>{{ lineage.import_lineage ? 'Yes' : 'No' }}</dd>
              <dt>Provider</dt>
              <dd>{{ lineage.provider === 'fixture_file' ? 'Fixture file' : 'Native' }}</dd>
              <dt>Native lineage supported</dt>
              <dd>{{ lineage.capability.supported ? 'Yes' : 'No' }}</dd>
              <dt>Capability</dt>
              <dd>{{ lineage.capability.reason || lineage.capability.label || '—' }}</dd>
              <template v-if="lineage.fixture">
                <dt>Fixture provider</dt>
                <dd>{{ lineage.fixture.provider_id }}</dd>
                <dt>Fixture observations</dt>
                <dd>{{ lineage.fixture.observations.length }}</dd>
                <dt>Fixture complete</dt>
                <dd>{{ lineage.fixture.complete ? 'Yes' : 'No' }}</dd>
              </template>
            </dl>
          </section>
        </template>
        <p v-else-if="!canManage" class="source-muted">
          Connection, scan and lineage settings are only available to administrators.
        </p>
        <SourceSqlWarehouse
          v-if="
            canManage &&
            connection?.connector_type === 'unity_catalog' &&
            /\.(databricks\.com|azuredatabricks\.net|databricks\.us|azuredatabricks\.us)$/i.test(
              connection.host,
            )
          "
          :system-id="systemId"
          :enabled="connectionOptions.get('sql_enrichment_enabled') === true"
        />
        <section v-if="publishedPolicy" class="source-card" aria-label="Published scan policy">
          <h3>Published scan policy</h3>
          <p>
            <strong>Version {{ publishedPolicy.version }} · Published</strong> · policy #{{
              publishedPolicy.id
            }}
          </p>
          <p>
            Default:
            {{
              publishedPolicy.default_scan_action === 'exclude'
                ? 'Exclude unless explicitly included'
                : 'Include unless excluded'
            }}
            · {{ publishedPolicy.scope_rules.length }} scope rules ·
            {{ publishedPolicy.domain_rules.length }} domain mappings
          </p>
          <details>
            <summary>
              View published rules ({{
                publishedPolicy.scope_rules.length + publishedPolicy.domain_rules.length
              }})
            </summary>
            <ul>
              <li
                v-for="rule in [...publishedPolicy.scope_rules, ...publishedPolicy.domain_rules]"
                :key="rule.name + '-' + rule.id"
              >
                {{ rule.name }} · {{ rule.kind }} · {{ rule.match }} “{{ rule.pattern }}” ·
                {{ rule.action }}{{ rule.enabled ? '' : ' · Disabled' }}
              </li>
            </ul>
          </details>
        </section>
        <p v-if="policyReadError" class="source-error" role="alert">{{ policyReadError }}</p>
      </section>
      <SourceAssetDetails
        v-if="selectedAsset && activeTab === 'relationships'"
        :asset-id="selectedAsset"
        @close="selectedAsset = null"
      />
    </template>
  </MarketplacePage>
</template>

<style scoped src="../shared/editor-form.css"></style>

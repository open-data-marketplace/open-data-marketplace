<script setup lang="ts">
import ConnectorOptionFields from './ConnectorOptionFields.vue';
import {
  connectorAuthenticationModes,
  connectorOptionsValid,
  defaultConnectorOptions,
  resolveConnectorProfile,
  restoreConnectorOptions,
  serializeConnectorOptions,
  type OptionValues,
} from './connectorOptions';
import { useConnectorCheck } from './useConnectorCheck';
import SourceLineageOptions from './SourceLineageOptions.vue';
import { testRuntimeLineage } from '../../services/sourceSystems';
import type { RuntimeLineageTestResult } from '../../services/generated/runtime_lineage_test_result';
import ConnectorIcon from './ConnectorIcon.vue';
import ConnectorSidebar from './ConnectorSidebar.vue';
import SourceConnectionTest from './SourceConnectionTest.vue';
import UnityCatalogAdvancedOptions from './UnityCatalogAdvancedOptions.vue';
import { connectorPresentation } from './connectorPresentation';
import {
  getSourceLineage,
  setSourceLineage,
  getLineageCapability,
} from '../../services/sourceLineage';
import type { SourceLineageSettings } from '../../services/generated/source_lineage_settings';
import type { LineageCapability } from '../../services/generated/lineage_capability';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import UserSelect from '../shared/UserSelect.vue';
import type { ApplicationDomainReference } from '../../services/generated/application_domain_reference';
import { listDomains, type Domain } from '../../services/domains';
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import {
  ChevronDown,
  CircleAlert,
  CircleCheck,
  Check,
  CodeXml,
  Database,
  Eye,
  EyeOff,
  Info,
  Lightbulb,
  Settings,
  Search,
  X,
} from '@lucide/vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import AppSelect, { type AppSelectOption } from '../shared/AppSelect.vue';
import { ApiError, getUserIdentities, type UserIdentity } from '../../services/auth';
import {
  createSourceSystem,
  sourceTypeChoices,
  type ConnectorConfiguration,
  checkSourceSystemCode,
  checkSourceSystemHost,
  getSourceSystemManagementOptions,
  safeExternalUrl,
  sourceTypeLabel,
  updateSourceSystem,
  saveSourceSetup,
  type SourceSystem,
  type SourceTypeOption,
  testDraftConnection,
  setSourceConnection,
  setSourceSchedule,
  getSourceConnection,
  getSourceSchedule,
  testSourceConnection,
  testSourceDraftConnection,
  updateSourceConnection,
  type ConnectionTestResult,
  type SourceSystemConnectionTest,
} from '../../services/sourceSystems';

const props = defineProps<{
  system: SourceSystem | null;
  sourceTypes: SourceTypeOption[];
  connectorConfigurations?: ConnectorConfiguration[];
  workflow?: boolean;
  guided?: boolean;
  initialScreen?: 'general' | 'connection';
  generalInformationLocked?: boolean;
  initialUnmatched?: 'source_default' | 'unassigned';
  initialMultiple?: boolean;
}>();
const emit = defineEmits<{
  saved: [
    system: SourceSystem,
    setup?: {
      multiple: boolean;
      unmatched: 'source_default' | 'unassigned';
      connectionChanged?: boolean;
    },
  ];
  cancel: [];
  connectionChange: [connector: string | null];
}>();

const guided = computed(() => !!props.guided);
// Manual setup explains how Assets are maintained before the source is registered.
const manualSource = computed(() => form.value.source_type === 'manual');
const screen = ref<'general' | 'connection' | 'manual'>(props.initialScreen ?? 'general');
// Show ownership guidance on entry while keeping the section collapsible.
const additionalOpen = ref(true);
function toggleAdditional(event: Event) {
  if (event.target instanceof HTMLDetailsElement) additionalOpen.value = event.target.open;
}
// Existing environment spelling and historical values remain editable without rewriting stored data.
const standardEnvironments: AppSelectOption<string>[] = [
  { value: 'development', label: 'Development' },
  { value: 'test', label: 'Test' },
  { value: 'acceptance', label: 'Acceptance' },
  { value: 'production', label: 'Production' },
];
const environmentOptions = computed(() => {
  const saved = props.system?.environment;
  const options = standardEnvironments.map((option) => ({
    ...option,
    value: saved?.toLowerCase() === option.value ? saved : option.value,
  }));
  if (saved && !options.some((option) => option.value === saved))
    options.push({ value: saved, label: saved });
  return options;
});
const formElement = ref<HTMLFormElement>();
const codeInfoTrigger = ref<HTMLButtonElement>();
const codeHelp = ref<HTMLElement>();
function positionCodeHelp() {
  // Keep the non-modal explanation next to its label, including near mobile viewport edges.
  const panel = codeHelp.value;
  const trigger = codeInfoTrigger.value;
  if (!panel?.matches(':popover-open') || !trigger) return;
  const anchor = trigger.getBoundingClientRect();
  const bounds = panel.getBoundingClientRect();
  const styles = getComputedStyle(panel);
  const margin = parseFloat(styles.getPropertyValue('--space-4'));
  const gap = parseFloat(styles.getPropertyValue('--space-2'));
  const top =
    anchor.bottom + gap + bounds.height <= innerHeight - margin
      ? anchor.bottom + gap
      : anchor.top - bounds.height - gap;
  panel.style.left = `${Math.max(margin, Math.min(anchor.left, innerWidth - bounds.width - margin))}px`;
  panel.style.top = `${Math.max(margin, Math.min(top, innerHeight - bounds.height - margin))}px`;
}
onMounted(() => {
  window.addEventListener('resize', positionCodeHelp);
  window.addEventListener('scroll', positionCodeHelp, true);
});
onBeforeUnmount(() => {
  window.removeEventListener('resize', positionCodeHelp);
  window.removeEventListener('scroll', positionCodeHelp, true);
});
const generalValid = computed(
  () =>
    !!form.value.name.trim() &&
    form.value.name.trim().length <= 255 &&
    (manualSource.value || !!configuration.value) &&
    !codeBlocked.value &&
    (!guided.value ||
      !form.value.environment ||
      environmentOptions.value.some((option) => option.value === form.value.environment)) &&
    !domainsLoading.value &&
    !domainsError.value &&
    !applicationDomainsLoading.value &&
    !applicationDomainsError.value &&
    !applicationDomainRequiredMissing.value,
);
const connectionReady = computed(
  () =>
    createValid.value &&
    runtimeValid.value &&
    !runtimeTesting.value &&
    (testResult.value?.success || unchangedSavedConnection.value) &&
    !testing.value &&
    !connectionLoading.value &&
    !connectionLoadError.value,
);
const nextScreen = computed(() =>
  screen.value === 'general' ? (manualSource.value ? 'manual' : 'connection') : null,
);
const primaryDisabled = computed(
  () =>
    saving.value ||
    connectionLoading.value ||
    !generalValid.value ||
    (screen.value !== 'general' && !manualSource.value && !connectionReady.value),
);
async function changeScreen(value: typeof screen.value) {
  screen.value = value;
  await nextTick();
  formElement.value?.querySelector<HTMLElement>('h3')?.focus();
}
function submit() {
  if (pendingSodaTest.value) {
    void save();
    return;
  }
  if (guided.value) {
    if (primaryDisabled.value) return;
    if (nextScreen.value) {
      void changeScreen(nextScreen.value);
      return;
    }
  }
  void save();
}
const optionValues = ref<OptionValues>({});
const nativeUnitySource = computed(() => form.value.source_type === 'databricks_unity_catalog');
const configuration = computed(() =>
  resolveConnectorProfile(props.connectorConfigurations, form.value.source_type),
);
const connectionStep = computed(
  () => guided.value && !props.system && screen.value === 'connection',
);
const presentation = computed(() => connectorPresentation(configuration.value));
const optionFields = computed(() => configuration.value?.option_fields ?? []);
const primaryOptionFields = computed(() =>
  optionFields.value.filter((field) => presentation.value.primaryOptions.includes(field.key)),
);
const advancedOptionFields = computed(() =>
  optionFields.value.filter((field) => !presentation.value.primaryOptions.includes(field.key)),
);
const simpleFlow = computed(() => configuration.value?.flow === 'database');
const configurationOnly = computed(() => configuration.value?.flow === 'configuration');
const optionsValid = computed(() =>
  connectorOptionsValid(optionFields.value, optionValues.value, connection.value.ssl_mode),
);
const form = ref({
  name: props.system?.name ?? '',
  code: props.system?.code ?? '',
  source_type: props.system?.source_type ?? '',
  description: props.system?.description ?? '',
  environment: props.system?.environment ?? '',
  external_url: props.system?.external_url ?? '',
  application_owner_id: props.system?.application_owner_id ?? null,
  data_domain_id: props.system?.data_domain_id ?? null,
  application_domain_id: props.system?.application_domain_id ?? null,
});
watch(
  () => (connectionStep.value ? (configuration.value?.name ?? null) : null),
  (name) => emit('connectionChange', name),
);
// Null is a deliberate enterprise capability, never a missing domain lookup.
const dataDomains = ref<Domain[]>([]);
const domainsLoading = ref(true);
const domainsError = ref('');
const domainOptions = computed<AppSelectOption<number | null>[]>(() => {
  const options: AppSelectOption<number | null>[] = [
    // Unassigned describes the source-wide selection; catalog mappings retain their own ownership outcomes.
    { value: null, label: 'Unassigned' },
    ...dataDomains.value.map((domain) => ({ value: domain.id, label: domain.name })),
  ];
  const id = form.value.data_domain_id;
  if (id !== null && !dataDomains.value.some((domain) => domain.id === id))
    options.push({ value: id, label: props.system?.data_domain_name || `Data domain ${id}` });
  return options;
});
async function loadDomains() {
  // Preserve an existing association if domain discovery fails; retry before saving.
  domainsLoading.value = true;
  domainsError.value = '';
  try {
    dataDomains.value = await listDomains();
  } catch {
    domainsError.value = 'Unable to load data domains. Retry before saving.';
  } finally {
    domainsLoading.value = false;
  }
}
onMounted(loadDomains);
// Application context has its own choices and lifetime; changing it never changes Data Domain.
const applicationDomains = ref<ApplicationDomainReference[]>([]);
const applicationDomainsLoading = ref(true);
const applicationDomainsError = ref('');
const allowNoApplicationDomain = ref(false);
const applicationDomainRequiredMissing = computed(
  () => !allowNoApplicationDomain.value && form.value.application_domain_id === null,
);
const applicationDomainOptions = computed<AppSelectOption<number | null>[]>(() => {
  const options: AppSelectOption<number | null>[] = [
    ...(allowNoApplicationDomain.value ? [{ value: null, label: 'No Application Domain' }] : []),
    ...applicationDomains.value.map((domain) => ({ value: domain.id, label: domain.name })),
  ];
  const id = form.value.application_domain_id;
  if (id !== null && !applicationDomains.value.some((domain) => domain.id === id))
    options.push({
      value: id,
      label: props.system?.application_domain_name || `Application domain ${id}`,
    });
  return options;
});
async function loadApplicationDomains() {
  // Preserve the saved association during lookup failures and provide a retry before saving.
  applicationDomainsLoading.value = true;
  applicationDomainsError.value = '';
  try {
    const options = await getSourceSystemManagementOptions();
    if (!options.can_create) throw new Error('Source management is unavailable');
    applicationDomains.value = options.application_domains;
    allowNoApplicationDomain.value = options.allow_no_application_domain;
    // A single eligible branch is assigned automatically; otherwise the owner chooses explicitly.
    if (
      !props.system &&
      !options.allow_no_application_domain &&
      options.application_domains.length === 1
    ) {
      // Only the automatic default is clean; text entered while options load must remain protected.
      const wasClean = !draftGuard.dirty.value;
      form.value.application_domain_id = options.application_domains[0].id;
      if (wasClean) draftGuard.markSaved();
    }
  } catch {
    applicationDomainsError.value = 'Unable to load application domains. Retry before saving.';
  } finally {
    applicationDomainsLoading.value = false;
  }
}
onMounted(loadApplicationDomains);
const users = ref<UserIdentity[]>([]);
const ownersLoading = ref(true);
const ownersError = ref('');
const ownerOptions = computed<AppSelectOption<number | null>[]>(() => {
  const options: AppSelectOption<number | null>[] = [
    { value: null, label: 'None' },
    ...users.value.map((user) => ({
      value: user.id,
      label: [user.firstname, user.lastname].filter(Boolean).join(' ') || user.username,
      description: user.username,
    })),
  ];
  const ownerId = form.value.application_owner_id;
  if (ownerId !== null && !users.value.some((user) => user.id === ownerId))
    options.push({ value: ownerId, label: `User ${ownerId}` });
  return options;
});
async function loadOwners() {
  ownersLoading.value = true;
  ownersError.value = '';
  try {
    users.value = await getUserIdentities([form.value.application_owner_id]);
  } catch {
    ownersError.value = 'Unable to load application owners. Retry to choose a user.';
  } finally {
    ownersLoading.value = false;
  }
}
onMounted(loadOwners);
watch(
  () => form.value.application_owner_id,
  () => {
    // Keep the chosen person's name when the basics screen is remounted after Back.
    if (guided.value) void loadOwners();
  },
);
const saving = ref(false);
const error = ref('');
const urlError = ref('');
const typeError = ref('');
const connection = ref<{
  host: string;
  port: number;
  database_name: string;
  username: string;
  password: string;
  ssl_mode: string;
}>({
  host: '',
  port: 3306,
  database_name: '',
  username: '',
  password: '',
  ssl_mode: 'verify_identity',
});
// Setup strategy changes policy defaults, never the platform's Enterprise Shared meaning.
const multipleDomains = ref(props.initialMultiple ?? false);
const unmatched = ref<'source_default' | 'unassigned'>(props.initialUnmatched ?? 'source_default');
const authentication = ref('');
// Unity limits apply to the next run; an empty value inherits the operator default.
const requestRate = ref<number | string>('');
const unityConnection = computed(() => configuration.value?.code === 'unity_catalog');
const sodaConnection = computed(() => configuration.value?.code === 'soda');
const unityHttpsBearer = computed(
  () =>
    unityConnection.value &&
    authentication.value === 'bearer' &&
    (optionValues.value.protocol ?? 'https') === 'https',
);
// Only authenticated Databricks workspace connections expose SQL runtime collection.
const databricksConnection = computed(
  () =>
    unityHttpsBearer.value &&
    /\.(databricks\.com|azuredatabricks\.net|databricks\.us|azuredatabricks\.us)$/i.test(
      connection.value.host.trim(),
    ),
);
const showWarehouseField = computed(
  () =>
    nativeUnitySource.value ||
    (unityHttpsBearer.value && (!connection.value.host.trim() || databricksConnection.value)),
);
const warehouseRequired = computed(
  () =>
    nativeUnitySource.value ||
    !!optionValues.value.import_runtime_lineage ||
    !!optionValues.value.sql_enrichment_enabled,
);
// A saved warehouse remains recognizable by ID until the next test can resolve its name.
const discoveredWarehouses = ref<ConnectionTestResult['warehouses']>(null);
const warehouseId = computed(() => String(optionValues.value.sql_warehouse_id ?? ''));
const warehouseOptions = computed(() => {
  const discovered = discoveredWarehouses.value;
  if (!discovered)
    return warehouseId.value ? [{ value: warehouseId.value, label: warehouseId.value }] : [];
  return [
    ...(!warehouseRequired.value ? [{ value: '', label: 'No warehouse' }] : []),
    ...(!discovered.length && warehouseId.value
      ? [{ value: warehouseId.value, label: warehouseId.value }]
      : []),
    ...discovered.map(({ id, name, state }) => ({
      value: id,
      label: `${name} · ${id}`,
      badge: state?.toLowerCase().replace(/_/g, ' ') ?? 'Unknown status',
    })),
  ];
});
const runtimeValid = computed(
  () =>
    !warehouseRequired.value ||
    (databricksConnection.value && !!String(optionValues.value.sql_warehouse_id ?? '').trim()),
);
watch(databricksConnection, (available) => {
  // Keep the draft warehouse while the user types the hostname; unsupported endpoints never receive it.
  if (!available) {
    optionValues.value.import_runtime_lineage = false;
  }
});
function checkRuntimeLineage(draftOptions?: OptionValues) {
  // Draft edits reuse the saved PAT only through the authorized server-side endpoint.
  const options = draftOptions ?? optionValues.value;
  if (!connectionValid.value || !databricksConnection.value || !options.sql_warehouse_id) return;
  return runRuntimeCheck(() =>
    testRuntimeLineage(
      {
        ...connectionPayload(),
        connection_options_json: { ...optionValues.value, ...options },
      },
      props.system && savedConnection.value ? props.system.id : undefined,
    ),
  );
}
const unityOptions = computed(
  // Native registration requires the warehouse in both guided setup and embedded Source creation.
  () =>
    unityConnection.value &&
    (nativeUnitySource.value || (guided.value && screen.value === 'connection')),
);
// Guided Unity setup uses the same compact layout for REST and Databricks-native.
const compactUnityConnection = computed(() => guided.value && unityOptions.value);
const connectorDetailFields = computed(() =>
  unityOptions.value
    ? advancedOptionFields.value.filter(
        (field) => !['include_view_definitions', 'include_volumes'].includes(field.key),
      )
    : optionFields.value,
);
const requestRateValid = computed(
  () =>
    !unityConnection.value ||
    requestRate.value === '' ||
    (Number.isFinite(Number(requestRate.value)) &&
      Number(requestRate.value) >= 0.1 &&
      Number(requestRate.value) <= 1000),
);
// Workflow and credential behavior follow the selected profile independently of namespace structure.
const mappingFlow = computed(() => configuration.value?.flow === 'catalog_mapping');
const authenticationModes = computed(() => connectorAuthenticationModes(configuration.value));
const authenticationMode = computed(() =>
  authenticationModes.value.find((mode) => mode.code === authentication.value),
);
const nativeLineageOnly = computed(() => configuration.value?.lineage_provider_selection === false);
const savedConnection = ref(false);
const savedCredential = ref(false);
const legacySodaCredential = ref(false);
const retainingLegacySodaCredential = computed(
  () =>
    legacySodaCredential.value &&
    savedCredential.value &&
    !connection.value.username.trim() &&
    !connection.value.password,
);
const canReuseCredential = computed(
  () => savedCredential.value && (!legacySodaCredential.value || !connection.value.username.trim()),
);
const connectionLoading = ref(false);
const connectionLoadError = ref('');
const connectionBaseline = ref('');
const unchangedSavedConnection = computed(
  () =>
    guided.value &&
    !!props.system &&
    savedConnection.value &&
    !testResult.value &&
    !testError.value &&
    connectionBaseline.value === settingsSnapshot(),
);
// Existing discovery connectors retain their default; Soda imports are opt-in.
const scheduleEnabled = ref(form.value.source_type !== 'soda');
const lineageSettings = ref<SourceLineageSettings>({
  import_lineage: false,
  provider: 'native',
  fixture: null,
});
// Profiles may restrict collection to native evidence without exposing a provider choice.
const lineageForSave = computed<SourceLineageSettings>(() =>
  nativeLineageOnly.value
    ? { import_lineage: lineageSettings.value.import_lineage, provider: 'native', fixture: null }
    : lineageSettings.value,
);
const lineageCapability = ref<LineageCapability>();
const lineageCheckRevision = ref(0);
function checkLineageSupport() {
  // Retry the current capability lookup without changing the saved connector settings.
  lineageCheckRevision.value += 1;
}
// Capability information comes from the adapter API, including explicit unsupported results.
watch(
  [() => form.value.source_type, lineageCheckRevision],
  async ([sourceType], _previous, onCleanup) => {
    lineageCapability.value = undefined;
    if (!sourceType || manualSource.value || configurationOnly.value) return;
    let active = true;
    onCleanup(() => {
      active = false;
    });
    const capability = await getLineageCapability(sourceType).catch(() => undefined);
    if (active) lineageCapability.value = capability;
  },
  { immediate: true, flush: 'sync' },
);
const savedSchedule = ref<Awaited<ReturnType<typeof getSourceSchedule>>>();
const scheduleBaseline = ref(1440);
function settingsSnapshot() {
  // An unchanged stored connection can be tested without returning its secret to the browser.
  return JSON.stringify([
    connection.value,
    authentication.value,
    optionValues.value,
    requestRate.value,
  ]);
}
async function loadConnection() {
  if (!props.workflow || !props.system || manualSource.value) return;
  connectionLoading.value = true;
  connectionLoadError.value = '';
  try {
    const [stored, schedule, lineage] = await Promise.all([
      getSourceConnection(props.system.id),
      !configurationOnly.value || sodaConnection.value
        ? getSourceSchedule(props.system.id)
        : Promise.resolve(null),
      configurationOnly.value ? Promise.resolve(null) : getSourceLineage(props.system.id),
    ]);
    if (stored) {
      savedConnection.value = true;
      savedCredential.value = stored.credentials_configured;
      // Older Soda connections keep the combined credential hidden until both replacement fields are supplied.
      legacySodaCredential.value = sodaConnection.value && stored.username === 'token';
      const options = stored.connection_options_json;
      requestRate.value = '';
      Object.assign(connection.value, {
        host: stored.host,
        port: stored.port,
        database_name: stored.database_name || '',
        username: legacySodaCredential.value ? '' : stored.username,
        ssl_mode:
          stored.ssl_mode ||
          configuration.value?.default_ssl_mode ||
          (configuration.value ? '' : 'verify_identity'),
      });
      if (options) {
        const restored = restoreConnectorOptions(
          configuration.value,
          options,
          nativeUnitySource.value,
        );
        Object.assign(optionValues.value, restored.options);
        requestRate.value = restored.requestRate;
        if (restored.authentication !== undefined) authentication.value = restored.authentication;
      }
    }
    if (lineage) {
      lineageSettings.value = {
        import_lineage: lineage.import_lineage,
        provider: lineage.provider,
        fixture: lineage.fixture,
      };
      lineageCapability.value = lineage.capability;
    }
    savedSchedule.value = schedule;
    if (schedule) {
      intervalMinutes.value = schedule.interval_minutes || 1440;
      scheduleEnabled.value = schedule.is_enabled ?? false;
    } else scheduleEnabled.value = false;
    scheduleBaseline.value = intervalMinutes.value;
    connectionBaseline.value = settingsSnapshot();
    draftGuard.markSaved();
  } catch {
    connectionLoadError.value =
      'Unable to load saved connection settings. Retry before continuing.';
  } finally {
    connectionLoading.value = false;
  }
}
onMounted(loadConnection);
const intervalMinutes = ref(1440);
const showPassword = ref(false);
// Checks follow the exact draft; a replaced route or connector cannot keep an earlier result.
const sampleCatalog = ref('');
const connectionCheckDraft = () =>
  [
    props.system?.id,
    form.value.source_type,
    connection.value,
    authentication.value,
    optionValues.value,
    requestRate.value,
  ] as const;
const {
  pending: testing,
  result: testResult,
  error: testError,
  run: runConnectionCheck,
} = useConnectorCheck<ConnectionTestResult>(
  connectionCheckDraft,
  (caught) =>
    caught instanceof ApiError
      ? caught.message
      : 'Connection test unavailable. Check your settings and try again.',
  () => sampleCatalog.value.trim(),
);
const {
  pending: runtimeTesting,
  result: runtimeResult,
  error: runtimeError,
  run: runRuntimeCheck,
} = useConnectorCheck<RuntimeLineageTestResult>(connectionCheckDraft, (caught) =>
  caught instanceof ApiError
    ? caught.message
    : 'Runtime lineage test unavailable. Check your settings and retry.',
);
watch(sampleCatalog, () => {
  if (testResult.value?.metadata_samples?.length) {
    testResult.value = { ...testResult.value, metadata_samples: [] };
  }
});
// Only documented error codes select user-facing copy; arbitrary provider messages stay off the page.
const testFailure = computed(() => {
  // Native failures distinguish an empty workspace list from a warehouse that failed execution.
  if (nativeUnitySource.value && testResult.value?.warehouses?.length === 0)
    return 'No SQL warehouses are visible to this token. Check workspace access and test again.';
  if (
    nativeUnitySource.value &&
    testResult.value?.selected_warehouse_id &&
    ['permission_denied', 'invalid_configuration'].includes(testResult.value.error_code ?? '')
  )
    return 'Check CAN USE permission or select another SQL warehouse and test again.';
  const messages: Record<string, string> = {
    authentication_failed: sodaConnection.value
      ? 'Authentication failed. Check the API Key ID and API Key Secret.'
      : configuration.value?.credential_kind === 'token'
        ? 'Authentication failed. Check the authentication token.'
        : 'Authentication failed. Check the username and password.',
    extension_unavailable:
      'Provision the matching DuckDB httpfs and Quack extensions on the backend host.',
    protocol_incompatible:
      'Check that the DuckDB client, server and Quack extension versions are compatible.',
    request_timeout: 'The HTTP request timed out. Check reachability and the request timeout.',
    request_interrupted: 'The remote request was interrupted. Retry the connection test.',
    connection_unavailable: 'Unable to reach the source. Check the host, port and SSL settings.',
    permission_denied: 'The account lacks permission to read source metadata.',
    database_not_found: 'The configured database is missing or inaccessible to this account.',
    service_unavailable:
      'The Oracle service name is unavailable. Check the service/PDB name, not a SID.',
    account_locked: 'The database account is locked. Contact its database administrator.',
    account_expired: 'The database account password has expired. Update its stored credential.',
    unsupported_authentication:
      'This connector requires supported normal authentication in Oracle Thin mode.',
    driver_unavailable: 'Install Microsoft ODBC Driver 18 for SQL Server on the backend host.',
    certificate_validation_failed:
      'Server certificate validation failed. Configure a trusted certificate, or explicitly trust a local self-signed server.',
    invalid_configuration:
      'Connection configuration is invalid. Check the database and SSL settings.',
  };
  return (
    messages[testResult.value?.error_code ?? ''] ||
    'Connection test failed. Check your settings and try again.'
  );
});
const createdSource = ref<SourceSystem | null>(null);
// Availability is separate from syntax; an existing source may retain its own identifier.
const codeState = ref<'invalid' | 'checking' | 'available' | 'taken' | 'error'>('invalid');
const codeBlocked = computed(() => codeState.value !== 'available');
// Explain each format problem separately from whether another source already owns the code.
const codeFormatError = computed(() => {
  const code = form.value.code;
  const problems: string[] = [];
  if (code.length > 100) problems.push('Use no more than 100 characters.');
  if (/[A-Z]/.test(code))
    problems.push('Uppercase letters are not allowed. Use lowercase letters.');
  if (code && !/^[a-zA-Z]/.test(code)) problems.push('Start with a lowercase letter (a–z).');
  if (/-/.test(code)) problems.push('Dashes are not allowed. Replace “-” with “_”.');
  if (/\s/.test(code)) problems.push('Spaces are not allowed. Remove them or use “_”.');
  if (/[^a-zA-Z0-9_\s-]/.test(code))
    problems.push('Special characters are not allowed. Use only a–z, 0–9 and _.');
  return problems.join(' ');
});
const codeInvalid = computed(
  () => codeState.value === 'taken' || (codeState.value === 'invalid' && !!form.value.code),
);
const codeMessage = computed(() => {
  if (codeState.value === 'invalid') return codeFormatError.value;
  if (codeState.value === 'checking') return 'Checking code availability…';
  if (codeState.value === 'taken') return 'This code is already used by another source system.';
  if (codeState.value === 'error') return 'Unable to check code availability. Retry before saving.';
  if (form.value.code === props.system?.code || form.value.code === createdSource.value?.code)
    return 'This is the current source system code.';
  return 'Code is available.';
});
const showCodeMessage = computed(() => !!form.value.code);
// Offer a dash replacement only when it fixes the complete format; availability is checked afterwards.
const codeCorrection = computed(() => {
  const candidate = form.value.code.replace(/-/g, '_');
  return codeState.value === 'invalid' &&
    candidate !== form.value.code &&
    /^[a-z][a-z0-9_]*$/.test(candidate) &&
    candidate.length <= 100
    ? candidate
    : null;
});
const duplicateCodeExample = computed(() => `${form.value.code.slice(0, 98)}_2`);
function applyCodeCorrection() {
  // Keep the correction explicit and return keyboard focus to the source identity field.
  if (!codeCorrection.value) return;
  form.value.code = codeCorrection.value;
  void nextTick(() => document.getElementById('source-system-code')?.focus());
}
const codeCheckRevision = ref(0);
watch(
  [() => form.value.code, codeCheckRevision],
  ([code], _previous, onCleanup) => {
    if (!/^[a-z][a-z0-9_]*$/.test(code) || code.length > 100) {
      codeState.value = 'invalid';
      return;
    }
    if (code === props.system?.code || code === createdSource.value?.code) {
      codeState.value = 'available';
      return;
    }
    codeState.value = 'checking';
    const controller = new AbortController();
    let current = true;
    // Superseded responses must never enable Save for a different code or a closed form.
    onCleanup(() => {
      current = false;
      controller.abort();
    });
    void checkSourceSystemCode(code, props.system?.id, controller.signal).then(
      (result) => {
        if (current) codeState.value = result.available ? 'available' : 'taken';
      },
      () => {
        if (current) codeState.value = 'error';
      },
    );
  },
  { immediate: true, flush: 'sync' },
);
watch(
  () => form.value.source_type,
  (_type, previousType) => {
    if (!savedConnection.value) {
      if (previousType !== undefined) {
        connection.value.host = '';
        connection.value.database_name = '';
        connection.value.username = '';
        connection.value.password = '';
        // A different connector starts with its own request budget, even after returning to Unity.
        requestRate.value = '';
        showPassword.value = false;
        lineageSettings.value = { import_lineage: false, provider: 'native', fixture: null };
        multipleDomains.value = false;
        unmatched.value = 'source_default';
        scheduleEnabled.value = !sodaConnection.value;
        intervalMinutes.value = 1440;
      }
      connection.value.port = configuration.value?.default_port ?? 3306;
      connection.value.ssl_mode =
        configuration.value?.default_ssl_mode ?? (configuration.value ? '' : 'verify_identity');
      authentication.value =
        configuration.value?.default_authentication ?? authenticationModes.value[0]?.code ?? '';
      optionValues.value = defaultConnectorOptions(optionFields.value, nativeUnitySource.value);
      // Native setup uses Databricks HTTPS/PAT transport and requires a saved warehouse.
      if (nativeUnitySource.value) authentication.value = 'bearer';
    }
  },
  { immediate: true },
);
watch(
  () => connection.value.ssl_mode,
  (mode) => {
    // A profile's certificate-verification requirement stays consistent when the TLS mode changes.
    for (const field of optionFields.value) {
      if (field.required_ssl_modes?.includes(mode)) optionValues.value[field.key] = true;
    }
  },
  { flush: 'sync' },
);
// A different workspace or credential must rediscover which warehouses it can access.
watch(
  [
    () => connection.value.host,
    () => connection.value.port,
    () => connection.value.password,
    () => optionValues.value.protocol,
    authentication,
    nativeUnitySource,
  ],
  () => {
    discoveredWarehouses.value = null;
  },
);
// Adapter capabilities select token credentials without adding database-specific form branches.
const tokenCredentials = computed(() => authenticationMode.value?.credential_kind === 'token');
const needsUsername = computed(
  () => authenticationMode.value?.credential_kind === 'username_password',
);
const needsCredential = computed(
  () => !!authenticationMode.value && authenticationMode.value.credential_kind !== 'none',
);
// A named DSN supplies the endpoint, port and database on both backend processes.
const odbcConnection = computed(() => configuration.value?.code === 'odbc');
const hostError = computed(() => {
  const host = connection.value.host.trim();
  if (!host) return '';
  if (odbcConnection.value) {
    return /^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$/.test(host)
      ? ''
      : 'Enter a DSN of up to 32 letters, digits, dots, underscores or hyphens.';
  }
  return /^[^\s/@?#]+$/.test(host)
    ? ''
    : 'Enter a hostname or IP address without a URL scheme, path or spaces.';
});
const hostAlreadyRegistered = ref(false);
watch(
  () => {
    const host = connection.value.host.trim();
    return !props.system &&
      !manualSource.value &&
      !odbcConnection.value &&
      configuration.value &&
      (!guided.value || screen.value === 'connection') &&
      !hostError.value &&
      host.length <= 255
      ? host
      : '';
  },
  (host, _previous, onCleanup) => {
    // The advisory result belongs only to the current host. It never changes connection readiness.
    hostAlreadyRegistered.value = false;
    if (!host) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      void checkSourceSystemHost({ host }, controller.signal).then(
        (result) => {
          if (!controller.signal.aborted) hostAlreadyRegistered.value = result.already_registered;
        },
        () => {},
      );
    }, 250);
    onCleanup(() => {
      window.clearTimeout(timer);
      controller.abort();
    });
  },
);
// HTTP remains available for anonymous Unity Catalog, but cannot carry a token safely.
const unityPlaintext = computed(
  () => unityConnection.value && optionValues.value.protocol === 'http',
);
const unityBearerOverHttp = computed(
  () => unityPlaintext.value && authentication.value === 'bearer',
);
const connectionTestValid = computed(
  () =>
    !!configuration.value &&
    !!authenticationMode.value &&
    !unityBearerOverHttp.value &&
    optionsValid.value &&
    requestRateValid.value &&
    (!nativeUnitySource.value || databricksConnection.value) &&
    (!configuration.value?.database_required || !!connection.value.database_name) &&
    !!connection.value.host.trim() &&
    !hostError.value &&
    connection.value.host.trim().length <= 255 &&
    Number.isInteger(connection.value.port) &&
    connection.value.port >= 1 &&
    connection.value.port <= 65535 &&
    (!needsUsername.value ||
      !!connection.value.username.trim() ||
      retainingLegacySodaCredential.value) &&
    (!sodaConnection.value || !/[\s:]/.test(connection.value.username.trim())) &&
    connection.value.username.trim().length <= 255 &&
    (!!connection.value.password.trim() || !needsCredential.value || canReuseCredential.value) &&
    connection.value.database_name.trim().length <= 255,
);
// A native connection can be tested for discovery before it is valid for saving or running SQL.
const connectionValid = computed(
  () => connectionTestValid.value && (!nativeUnitySource.value || runtimeValid.value),
);
const createValid = computed(
  () =>
    !!form.value.name.trim() &&
    form.value.name.trim().length <= 255 &&
    /^[a-z][a-z0-9_]*$/.test(form.value.code) &&
    form.value.code.length <= 100 &&
    connectionValid.value &&
    Number.isInteger(intervalMinutes.value) &&
    intervalMinutes.value > 0 &&
    intervalMinutes.value <= 2147483647,
);
const scope = computed({
  get: () => (connection.value.database_name.trim() ? 'selected' : 'all'),
  set: (value: string) => {
    if (value === 'all') connection.value.database_name = '';
    else document.getElementById('source-connection-database')?.focus();
  },
});
function connectionPayload(): SourceSystemConnectionTest {
  const settings: SourceSystemConnectionTest = {
    connector_type: configuration.value?.code ?? form.value.source_type,
    host: connection.value.host.trim(),
    port: odbcConnection.value ? 1 : connection.value.port,
    database_name: odbcConnection.value ? null : blankToNull(connection.value.database_name),
    ...(needsUsername.value
      ? {
          username: retainingLegacySodaCredential.value
            ? 'token'
            : connection.value.username.trim(),
        }
      : {}),
    ...(connection.value.password ? { password: connection.value.password } : {}),
    ssl_mode:
      configuration.value && !configuration.value.ssl_modes?.length
        ? null
        : connection.value.ssl_mode,
    is_enabled: true,
  };
  const options = serializeConnectorOptions(configuration.value, optionValues.value, {
    authentication: authentication.value,
    requestRate: requestRate.value,
    databricks: databricksConnection.value,
    nativeUnity: nativeUnitySource.value,
  });
  if (options !== undefined) settings.connection_options_json = options;
  return settings;
}
// Only the native test requires a discovered warehouse and verifies it by default.
function testWarehouseConnection(catalog?: string) {
  const payload = connectionPayload();
  if (nativeUnitySource.value && !warehouseId.value) {
    payload.connection_options_json = {
      ...payload.connection_options_json,
      sql_enrichment_enabled: false,
      import_runtime_lineage: false,
    };
  }
  const discovery = nativeUnitySource.value ? 'required' : 'optional';
  return props.system && savedConnection.value
    ? testSourceDraftConnection(props.system.id, payload, catalog, discovery)
    : testDraftConnection(payload, catalog, discovery);
}
function testConnection() {
  if (saving.value || !connectionTestValid.value) return;
  const catalog = unityConnection.value ? sampleCatalog.value.trim() : '';
  // Only an unchanged saved connection uses its stored settings for the test.
  const sample = catalog ? ([catalog] as const) : ([] as const);
  return runConnectionCheck(
    () =>
      databricksConnection.value
        ? testWarehouseConnection(catalog || undefined)
        : props.system && savedConnection.value && !connection.value.password
          ? connectionBaseline.value === settingsSnapshot()
            ? testSourceConnection(props.system.id, ...sample)
            : testSourceDraftConnection(props.system.id, connectionPayload(), ...sample)
          : testDraftConnection(connectionPayload(), ...sample),
    (result) => {
      if (databricksConnection.value && result.warehouses != null) {
        // Keep choices available when SQL execution fails so another warehouse can be tested.
        discoveredWarehouses.value = result.warehouses;
        optionValues.value.sql_warehouse_id = result.selected_warehouse_id ?? '';
      }
    },
  );
}
// A warehouse choice does not invalidate a metadata-only REST connection test.
function selectWarehouse(id: string) {
  const validRestTest = warehouseRequired.value ? null : testResult.value;
  optionValues.value.sql_warehouse_id = id;
  if (validRestTest?.success) testResult.value = validRestTest;
}
// Preserve any saved adapter alias without advertising it as another connector choice.
// Order the displayed names together so Manual and connector variants are easy to find.
const typeOptions = computed(() =>
  [
    ...sourceTypeChoices(props.connectorConfigurations),
    ...(!props.system || props.system.source_type === 'manual'
      ? [{ code: 'manual', name: 'Manual' }]
      : []),
  ]
    .sort((left, right) => left.name.localeCompare(right.name))
    .map((option) => ({
      value:
        configuration.value?.code === option.code &&
        configuration.value.source_types.includes(form.value.source_type) &&
        !configuration.value.source_type_choices?.some(
          (choice) => choice.value === form.value.source_type,
        )
          ? form.value.source_type
          : option.code,
      label: option.name,
    })),
);
const unsupportedStoredType = computed(
  () =>
    !!props.system && !typeOptions.value.some((option) => option.value === form.value.source_type),
);
// Identity fields are frozen by the server once assets reference the system.
const identityLocked = computed(
  () => props.generalInformationLocked || (props.system?.asset_count ?? 0) > 0,
);

const blankToNull = (value: string) => value.trim() || null;

const pendingSodaTest = ref<SourceSystem>();
function finishSave(saved: SourceSystem, connectionChanged: boolean) {
  if (props.workflow)
    emit('saved', saved, {
      multiple: multipleDomains.value,
      unmatched: unmatched.value,
      connectionChanged,
    });
  else emit('saved', saved);
}
async function recordSodaConnectionTest(saved: SourceSystem) {
  // Draft tests never write health; test the stored connection to record its actual result.
  pendingSodaTest.value = saved;
  try {
    await testSourceConnection(saved.id);
  } catch (caught) {
    error.value = `Connection settings were saved, but the test result could not be recorded. ${
      caught instanceof ApiError ? caught.message : 'Retry the saved connection test.'
    }`;
    return;
  }
  pendingSodaTest.value = undefined;
  finishSave(saved, true);
}

async function save() {
  if (pendingSodaTest.value && !saving.value) {
    saving.value = true;
    error.value = '';
    try {
      await recordSodaConnectionTest(pendingSodaTest.value);
    } finally {
      saving.value = false;
    }
    return;
  }
  if (!runtimeValid.value || runtimeTesting.value) return;
  if (
    saving.value ||
    codeBlocked.value ||
    domainsLoading.value ||
    domainsError.value ||
    applicationDomainsLoading.value ||
    applicationDomainsError.value ||
    applicationDomainRequiredMissing.value
  )
    return;
  if (
    !manualSource.value &&
    (!props.system || props.workflow) &&
    (!createValid.value ||
      (!testResult.value?.success && !unchangedSavedConnection.value) ||
      testing.value ||
      connectionLoading.value ||
      connectionLoadError.value)
  )
    return;
  error.value = '';
  urlError.value = '';
  typeError.value = '';
  if (guided.value && props.system && mappingFlow.value && !draftGuard.dirty.value) {
    // Unchanged Unity Catalog connection settings can close without rewriting the saved configuration.
    emit('saved', props.system, {
      multiple: multipleDomains.value,
      unmatched: unmatched.value,
      connectionChanged: false,
    });
    return;
  }
  if (!form.value.source_type.trim()) {
    typeError.value = 'Select a source type.';
    return;
  }
  const externalUrl = blankToNull(form.value.external_url);
  if (externalUrl && !safeExternalUrl(externalUrl)) {
    urlError.value = 'Enter a valid http:// or https:// URL.';
    return;
  }
  const connectionChanged = !unchangedSavedConnection.value;
  // Ownership and connection edits preserve lifecycle status; new sources use the server's active default.
  const payload = {
    name: form.value.name.trim(),
    description: blankToNull(form.value.description),
    environment: blankToNull(form.value.environment),
    external_url: externalUrl,
    application_owner_id: form.value.application_owner_id,
    data_domain_id: form.value.data_domain_id,
    application_domain_id: form.value.application_domain_id,
  };
  saving.value = true;
  try {
    const schedulePayload = {
      is_enabled: scheduleEnabled.value,
      interval_minutes:
        savedSchedule.value?.cron_expression && intervalMinutes.value === scheduleBaseline.value
          ? null
          : intervalMinutes.value,
      ...(savedSchedule.value
        ? {
            cron_expression:
              intervalMinutes.value === scheduleBaseline.value
                ? savedSchedule.value.cron_expression
                : null,
          }
        : {}),
      timezone: savedSchedule.value?.timezone || 'UTC',
    };
    // Soda connection edits preserve an existing due time unless the schedule was changed.
    const saveSchedule =
      !configurationOnly.value ||
      (sodaConnection.value &&
        (scheduleEnabled.value !== (savedSchedule.value?.is_enabled ?? false) ||
          intervalMinutes.value !== scheduleBaseline.value));
    // Existing setup saves cancel/fence obsolete work and commit all settings in a single server transaction.
    const atomicSetup = !!props.system && props.workflow && !manualSource.value;
    let saved =
      atomicSetup && props.system
        ? await saveSourceSetup(props.system.id, {
            source: identityLocked.value
              ? payload
              : {
                  ...payload,
                  code: form.value.code.trim(),
                  source_type: form.value.source_type.trim(),
                },
            connection:
              savedConnection.value &&
              !connection.value.password &&
              connectionBaseline.value === settingsSnapshot()
                ? null
                : connectionPayload(),
            ...(saveSchedule ? { schedule: schedulePayload } : {}),
            ...(!configurationOnly.value ? { lineage: lineageForSave.value } : {}),
          })
        : props.system
          ? await updateSourceSystem(
              props.system.id,
              identityLocked.value
                ? payload
                : {
                    ...payload,
                    code: form.value.code.trim(),
                    source_type: form.value.source_type.trim(),
                  },
            )
          : createdSource.value;
    if (!props.system) {
      saved = saved
        ? await updateSourceSystem(saved.id, payload)
        : await createSourceSystem({
            ...payload,
            code: form.value.code.trim(),
            source_type: form.value.source_type.trim(),
          });
      createdSource.value = saved;
    }
    if (saved && !manualSource.value && (!props.system || props.workflow) && !atomicSetup) {
      if (savedConnection.value && !connection.value.password) {
        const settings = connectionPayload();
        delete settings.password;
        if (connectionBaseline.value !== settingsSnapshot())
          await updateSourceConnection(saved.id, settings);
      } else await setSourceConnection(saved.id, connectionPayload());
      if (saveSchedule) await setSourceSchedule(saved.id, schedulePayload);
      if (!configurationOnly.value) {
        await setSourceLineage(saved.id, lineageForSave.value);
      }
      connection.value.password = '';
      showPassword.value = false;
    }
    if (!saved) throw new Error('Source system was not saved');
    draftGuard.markSaved();
    if (sodaConnection.value && connectionChanged && (!props.system || props.workflow))
      await recordSodaConnectionTest(saved);
    else finishSave(saved, connectionChanged);
  } catch (caught) {
    // A concurrent creator can claim a previously available code; preserve server-side uniqueness feedback.
    if (
      caught instanceof ApiError &&
      caught.status === 409 &&
      caught.message === 'Source system code already exists'
    )
      codeState.value = 'taken';
    error.value = !props.system
      ? createdSource.value
        ? `Source system ${createdSource.value.id} was created, but configuration is incomplete. ${caught instanceof ApiError ? caught.message + ' ' : ''}Retry ${guided.value ? 'Create source system' : 'Save'} to finish the same source system; do not create another.`
        : caught instanceof ApiError
          ? caught.message
          : 'Unable to create source system. Check the name and code are unique and try again.'
      : caught instanceof Error
        ? caught.message
        : 'Unable to save source system.';
  } finally {
    saving.value = false;
  }
}
const draftGuard = useUnsavedChanges(
  () => ({
    form: form.value,
    connection: connection.value,
    interval: intervalMinutes.value,
    multiple: multipleDomains.value,
    unmatched: unmatched.value,
    authentication: authentication.value,
    requestRate: requestRate.value,
    scheduled: scheduleEnabled.value,
    lineage: lineageSettings.value,
    options: optionValues.value,
  }),
  { busy: () => saving.value },
);
// Late policy loading initializes the strategy without replacing anything the owner has edited.
watch([() => props.initialMultiple, () => props.initialUnmatched], ([multiple, action]) => {
  if (draftGuard.dirty.value) return;
  multipleDomains.value = multiple ?? false;
  unmatched.value = action ?? 'source_default';
  draftGuard.markSaved();
});
</script>

<template>
  <form
    ref="formElement"
    class="source-form"
    :class="[
      system ? 'source-form--edit' : 'source-form--create',
      { 'source-form--guided': guided },
      { 'source-form--basics': guided && screen === 'general' },
      { 'source-form--connection': connectionStep },
      { 'source-form--unity-connection': compactUnityConnection },
    ]"
    :aria-busy="saving"
    @submit.prevent="submit"
  >
    <div class="source-form-main">
      <section
        v-if="!guided || screen === 'general'"
        :class="{ 'glossary-edit-card': !system || guided }"
        :aria-labelledby="system && !guided ? undefined : 'source-general-title'"
        :inert="guided && connectionLoading"
      >
        <header v-if="!system || guided" class="glossary-edit-card__header">
          <h3 id="source-general-title" tabindex="-1">
            {{
              guided
                ? system
                  ? 'Review the basics'
                  : "Let's start with the basics"
                : 'General information'
            }}
          </h3>
          <p>
            {{
              guided
                ? system
                  ? 'Review saved source information, then continue to connection settings.'
                  : 'Select the source system type and provide a few key details. You can add more information later.'
                : 'Start with the basic information about the source system.'
            }}
          </p>
        </header>
        <div class="glossary-form-grid">
          <div
            v-if="guided"
            class="source-basics-half glossary-form-field glossary-form-field--full"
          >
            <AppSelect
              id="source-system-type"
              v-model="form.source_type"
              label="Source system type"
              placeholder="Select a source system type"
              :options="typeOptions"
              :error="typeError"
              :disabled="saving || testing || identityLocked || !!createdSource"
              required
              searchable
              :helper-text="
                identityLocked
                  ? 'Saved source type is read-only while assets or scan configuration reference it.'
                  : 'Choose a connector or select Manual to maintain Assets yourself.'
              "
            />
          </div>
          <div class="glossary-form-field">
            <label for="source-system-name">Name <span aria-hidden="true">*</span></label>
            <input
              id="source-system-name"
              v-model="form.name"
              class="glossary-form-control"
              maxlength="255"
              required
              placeholder="e.g. CRM Production"
              :aria-describedby="guided ? 'source-system-name-help' : undefined"
              :disabled="saving || generalInformationLocked"
            />
            <p v-if="guided" id="source-system-name-help" class="glossary-form-message">
              A clear, user-friendly name for this source system.
            </p>
          </div>
          <div class="glossary-form-field">
            <div class="source-code-label">
              <label for="source-system-code"
                >{{ guided ? 'Unique code' : 'Code' }} <span aria-hidden="true">*</span></label
              >
              <template v-if="guided">
                <button
                  type="button"
                  class="source-code-info"
                  ref="codeInfoTrigger"
                  aria-label="About the unique code"
                  aria-haspopup="dialog"
                  popovertarget="source-code-explanation"
                >
                  <Info aria-hidden="true" />
                </button>
                <div
                  id="source-code-explanation"
                  ref="codeHelp"
                  popover
                  role="dialog"
                  aria-labelledby="source-code-explanation-title"
                  class="source-code-help"
                  @toggle="positionCodeHelp"
                >
                  <header>
                    <h4 id="source-code-explanation-title">Why is this important?</h4>
                    <button
                      type="button"
                      class="source-code-info"
                      aria-label="Close unique code explanation"
                      popovertarget="source-code-explanation"
                      popovertargetaction="hide"
                    >
                      <X aria-hidden="true" />
                    </button>
                  </header>
                  <p>
                    The unique code is the stable identifier used by Marketplace to recognize this
                    source system. Choose a short, descriptive and unique value that can remain
                    unchanged even if the display name changes later.
                  </p>
                  <p>Example: <code>crm_prod</code> or <code>finance_databricks_prod</code></p>
                </div>
              </template>
            </div>
            <div
              class="source-code-input"
              :class="{ 'source-code-input--available': codeState === 'available' }"
            >
              <input
                id="source-system-code"
                v-model="form.code"
                class="glossary-form-control"
                maxlength="100"
                pattern="[a-z][a-z0-9_]*"
                title="Lowercase letters, digits and underscores, starting with a letter"
                :aria-describedby="`source-system-code-unique source-system-code-hint${showCodeMessage ? ' source-system-code-help source-system-code-status' : ''}`"
                :aria-invalid="codeInvalid ? true : undefined"
                :aria-busy="codeState === 'checking'"
                required
                :disabled="saving || identityLocked || !!createdSource"
                placeholder="e.g. mysql_crm_prod"
              />
              <CircleAlert
                v-if="codeInvalid || codeState === 'error'"
                class="source-code-input-icon source-code-error"
                aria-hidden="true"
              />
              <CircleCheck
                v-else-if="codeState === 'available'"
                class="source-code-input-icon source-code-success"
                aria-hidden="true"
              />
            </div>
            <p id="source-system-code-unique" class="glossary-form-message source-code-copy">
              Must be unique across all source systems.
            </p>
            <p
              v-if="showCodeMessage"
              id="source-system-code-help"
              class="glossary-form-message source-code-copy"
              :class="{
                'source-code-error': codeInvalid || codeState === 'error',
                'source-code-success': codeState === 'available',
              }"
              role="status"
            >
              {{ codeMessage }}
            </p>
            <button
              v-if="codeCorrection"
              type="button"
              class="secondary-button source-code-correction"
              :disabled="saving || identityLocked || !!createdSource"
              @click="applyCodeCorrection"
            >
              Use {{ codeCorrection }}
            </button>
            <button
              v-if="codeState === 'error'"
              type="button"
              class="secondary-button source-code-correction"
              :disabled="saving"
              @click="codeCheckRevision++"
            >
              Retry code check
            </button>
            <p v-if="codeState === 'taken'" class="glossary-form-message source-code-copy">
              Choose a different code, for example <code>{{ duplicateCodeExample }}</code
              >.
            </p>
            <p id="source-system-code-hint" class="glossary-form-message source-code-copy">
              Start with a lowercase letter. Use only a–z, 0–9 and _.<br />
              No spaces, dashes or other special characters. Maximum 100 characters.
            </p>
            <p
              v-if="showCodeMessage"
              id="source-system-code-status"
              class="glossary-form-message source-code-copy source-code-status"
            >
              <template v-if="codeState === 'invalid'">
                <Info aria-hidden="true" /> Availability not checked until the format is valid.
              </template>
              <template v-else><Check aria-hidden="true" /> Format is valid.</template>
            </p>
          </div>
          <div v-if="!guided" class="glossary-form-field">
            <label for="source-system-type"
              >{{ system ? 'Source type' : 'Source system type' }}
              <span aria-hidden="true">*</span></label
            >
            <AppSelect
              v-if="!unsupportedStoredType"
              id="source-system-type"
              v-model="form.source_type"
              :label="system ? 'Source type' : 'Source system type'"
              label-hidden
              :options="typeOptions"
              :error="typeError"
              :disabled="saving || testing || identityLocked || !!createdSource"
              required
              searchable
              :helper-text="
                generalInformationLocked
                  ? 'Saved source type is read-only during scan configuration.'
                  : identityLocked
                    ? 'Locked while assets reference this source system.'
                    : guided
                      ? undefined
                      : 'Choose a supported connector for metadata discovery.'
              "
            />
            <!-- Historical platforms stay readable without advertising an unsupported configuration choice. -->
            <input
              v-else
              id="source-system-type"
              class="glossary-form-control"
              :value="sourceTypeLabel(form.source_type, sourceTypes)"
              disabled
              aria-describedby="source-system-type-help"
            />
            <p
              v-if="unsupportedStoredType"
              id="source-system-type-help"
              class="glossary-form-message"
            >
              This saved source type is not supported for connection setup.
            </p>
          </div>
          <div
            class="glossary-form-field"
            :class="{ 'source-basics-half glossary-form-field--full': guided }"
          >
            <AppSelect
              v-if="guided"
              id="source-system-environment"
              v-model="form.environment"
              label="Environment"
              placeholder="Select an environment"
              :options="environmentOptions"
              :disabled="saving || generalInformationLocked"
              helper-text="E.g. development, test or production."
            />
            <label v-if="!guided" for="source-system-environment">Environment</label>
            <input
              v-if="!guided"
              id="source-system-environment"
              v-model="form.environment"
              class="glossary-form-control"
              maxlength="100"
              placeholder="e.g. production"
              :disabled="saving || generalInformationLocked"
            />
          </div>
          <component
            :is="guided ? 'details' : 'div'"
            class="source-additional"
            :class="{ 'source-additional--flat': !guided }"
            :open="guided ? additionalOpen : undefined"
            @toggle="toggleAdditional"
          >
            <summary v-if="guided" class="source-additional-summary">
              <Settings aria-hidden="true" />
              <span>
                <strong>Additional information (optional)</strong>
                <span>Set technical responsibility and business ownership.</span>
              </span>
              <ChevronDown class="source-additional-chevron" aria-hidden="true" />
            </summary>
            <div class="glossary-form-grid" :class="{ 'source-additional--flat': !guided }">
              <!-- Domain choices separate business ownership from technical operation of the source. -->
              <div
                class="glossary-form-field source-domain-field"
                :class="{ 'glossary-form-field--full': !guided }"
              >
                <div class="source-domain-heading">
                  <label for="source-system-data-domain">Data Domain (optional)</label>
                  <p>Business ownership</p>
                </div>
                <AppSelect
                  class="source-domain-select"
                  label-hidden
                  id="source-system-data-domain"
                  v-model="form.data_domain_id"
                  label="Data Domain (optional)"
                  :options="domainOptions"
                  :disabled="saving || generalInformationLocked || domainsLoading || !!domainsError"
                  :error="domainsError"
                  :helper-text="
                    domainsLoading
                      ? 'Loading data domains...'
                      : 'Select a Data Domain to automatically assign all discovered assets to it for business ownership.'
                  "
                  searchable
                  search-placeholder="Search data domains..."
                />
                <p class="source-domain-note">
                  <Info aria-hidden="true" />
                  <span
                    >Leave Unassigned (the default) for a shared source, or when databases and
                    schemas need to be assigned to different Data Domains.</span
                  >
                </p>
                <button
                  v-if="domainsError"
                  type="button"
                  class="source-system-type-toggle"
                  :disabled="domainsLoading || saving"
                  @click="loadDomains"
                >
                  Retry loading data domains
                </button>
              </div>
              <div
                class="glossary-form-field source-domain-field"
                :class="{ 'glossary-form-field--full': !guided }"
              >
                <div class="source-domain-heading">
                  <label for="source-system-application-domain">{{
                    allowNoApplicationDomain
                      ? 'Application Domain (optional)'
                      : 'Application Domain'
                  }}</label>
                  <p>Technical responsibility</p>
                </div>
                <AppSelect
                  class="source-domain-select"
                  label-hidden
                  v-if="
                    generalInformationLocked ||
                    allowNoApplicationDomain ||
                    applicationDomains.length > 1
                  "
                  id="source-system-application-domain"
                  v-model="form.application_domain_id"
                  :label="
                    allowNoApplicationDomain
                      ? 'Application Domain (optional)'
                      : 'Application Domain'
                  "
                  :required="!allowNoApplicationDomain"
                  placeholder="Select an Application Domain"
                  :options="applicationDomainOptions"
                  :disabled="
                    saving ||
                    generalInformationLocked ||
                    applicationDomainsLoading ||
                    !!applicationDomainsError
                  "
                  :error="applicationDomainsError"
                  :helper-text="
                    applicationDomainsLoading
                      ? 'Loading application domains...'
                      : 'Helps determine who operates this source system.\n\nDefines the technical boundary for managing scans, assigning Data Engineers and maintaining other technical aspects.'
                  "
                  searchable
                  search-placeholder="Search application domains..."
                />
                <div v-else id="source-system-application-domain">
                  <p class="glossary-form-message">
                    {{
                      applicationDomainOptions.find(
                        (option) => option.value === form.application_domain_id,
                      )?.label || 'Loading application domain...'
                    }}
                  </p>
                  <p
                    v-if="!applicationDomainsLoading && !applicationDomainsError"
                    class="glossary-form-message"
                  >
                    Automatically assigned to your Application Domain.
                  </p>
                  <p v-if="applicationDomainsError" class="glossary-form-error" role="alert">
                    {{ applicationDomainsError }}
                  </p>
                </div>
                <p
                  v-if="
                    !generalInformationLocked &&
                    !allowNoApplicationDomain &&
                    applicationDomains.length <= 1
                  "
                  class="source-domain-copy"
                >
                  Helps determine who operates this source system. Defines the technical boundary
                  for managing scans, assigning Data Engineers and maintaining other technical
                  aspects.
                </p>
                <button
                  v-if="applicationDomainsError"
                  type="button"
                  class="source-system-type-toggle"
                  :disabled="applicationDomainsLoading || saving"
                  @click="loadApplicationDomains"
                >
                  Retry loading application domains
                </button>
              </div>
              <div
                class="glossary-form-field source-additional-secondary"
                :class="{ 'glossary-form-field--full': !guided }"
              >
                <UserSelect
                  id="source-system-application-owner"
                  v-model="form.application_owner_id"
                  label="Application owner (optional)"
                  :options="ownerOptions"
                  :disabled="saving || generalInformationLocked || ownersLoading"
                  :error="ownersError"
                  :helper-text="
                    ownersLoading
                      ? 'Loading users...'
                      : guided
                        ? undefined
                        : 'Accountable for the application management, performance, security, compliance and lifecycle.'
                  "
                  searchable
                  search-placeholder="Search users..."
                />
                <button
                  v-if="ownersError"
                  type="button"
                  class="source-system-type-toggle"
                  :disabled="saving || generalInformationLocked || ownersLoading"
                  @click="loadOwners"
                >
                  Retry loading application owners
                </button>
              </div>
              <div v-if="system" class="glossary-form-field glossary-form-field--full">
                <label for="source-system-url">External URL</label>
                <input
                  id="source-system-url"
                  v-model="form.external_url"
                  class="glossary-form-control"
                  type="url"
                  maxlength="2048"
                  placeholder="https://"
                  :aria-invalid="urlError ? 'true' : undefined"
                  :aria-describedby="urlError ? 'source-system-url-error' : undefined"
                  :disabled="saving"
                />
                <p
                  v-if="urlError"
                  id="source-system-url-error"
                  class="glossary-edit-error"
                  role="alert"
                >
                  {{ urlError }}
                </p>
              </div>
              <div
                class="glossary-form-field source-additional-secondary"
                :class="{ 'glossary-form-field--full': !guided }"
              >
                <label for="source-system-description">Description (optional)</label>
                <textarea
                  id="source-system-description"
                  v-model="form.description"
                  class="glossary-form-control glossary-form-control--textarea"
                  :rows="guided ? 2 : 3"
                  placeholder="Describe the source system"
                  :disabled="saving"
                />
              </div>
            </div>
          </component>
          <p
            v-if="
              guided &&
              !additionalOpen &&
              (domainsError ||
                applicationDomainsError ||
                (!applicationDomainsLoading && applicationDomainRequiredMissing))
            "
            class="glossary-form-message glossary-form-message--error glossary-form-field--full"
            role="alert"
          >
            {{
              domainsError ||
              applicationDomainsError ||
              'Select an Application Domain in Additional information to continue.'
            }}
          </p>
        </div>
      </section>

      <section
        v-if="screen === 'manual'"
        class="glossary-edit-card"
        aria-labelledby="source-manual-title"
      >
        <header class="glossary-edit-card__header">
          <h3 id="source-manual-title" tabindex="-1">Maintain Assets manually</h3>
          <p>Marketplace cannot scan this Source system or keep its Asset metadata up to date.</p>
        </header>
        <p>
          Keep the catalogue current by updating Asset details in Marketplace as the source changes.
        </p>
        <p>Metadata uploads and External Application maintenance APIs are planned.</p>
      </section>
      <section
        v-if="!guided && workflow && mappingFlow"
        class="glossary-edit-card"
        aria-labelledby="source-domain-strategy"
      >
        <header class="glossary-edit-card__header">
          <h3 id="source-domain-strategy">Data domain setup</h3>
          <p>
            Keep one platform connection. Map its catalogs and schemas independently when needed.
          </p>
        </header>
        <fieldset class="source-strategy">
          <legend>How is this source organized?</legend>
          <label
            ><input v-model="multipleDomains" type="radio" :value="false" /> Single data domain
            <span>Use the source default; schema overrides remain available.</span></label
          >
          <label
            ><input v-model="multipleDomains" type="radio" :value="true" /> Multiple data domains
            <span>Map catalogs and schemas to their accountable domains.</span></label
          >
        </fieldset>
        <AppSelect
          id="source-unmatched-domain"
          v-model="unmatched"
          label="Unmatched containers"
          :options="[
            { value: 'source_default', label: 'Use source default' },
            { value: 'unassigned', label: 'Unassigned — no accountable domain yet' },
          ]"
          helper-text="Enterprise shared is a deliberate shared capability. Unassigned means ownership has not been established."
        />
      </section>
      <section
        v-if="!manualSource && (!system || workflow) && (!guided || screen === 'connection')"
        class="glossary-edit-card"
        aria-labelledby="source-connection-title"
        :inert="!!pendingSodaTest"
      >
        <header class="glossary-edit-card__header" :class="{ 'connector-header': connectionStep }">
          <div class="connector-heading">
            <ConnectorIcon v-if="connectionStep" />
            <div>
              <h3 id="source-connection-title" tabindex="-1">
                {{
                  guided
                    ? `${configuration?.name || 'Source system'} connection`
                    : 'Connection details'
                }}
              </h3>
              <p v-if="connectionStep">{{ presentation.connectionDescription }}</p>
              <p v-if="configuration?.protocol_label">
                Protocol: {{ configuration.protocol_label }}
              </p>
              <p v-if="!connectionStep && configuration?.connection_description">
                {{ configuration.connection_description }}
              </p>
              <p v-if="!guided">
                Provide the technical connection details. Credentials are encrypted and stored
                securely.
              </p>
            </div>
          </div>
          <span v-if="connectionStep && compactUnityConnection" class="connector-security">
            <Info aria-hidden="true" /> Credentials are encrypted and stored securely.
          </span>
          <SourceConnectionTest
            v-if="connectionStep && !unityOptions"
            compact
            guided
            :disabled="!connectionTestValid || saving"
            :testing="testing"
            v-model:catalog="sampleCatalog"
            :unity="unityConnection"
            :result="testResult"
            :error="testError"
            :failure="testFailure"
            :connector-name="configuration?.name"
            :saved-connection="unchangedSavedConnection"
            @test="testConnection"
          />
        </header>
        <p v-if="connectionLoading" role="status">Loading saved connection…</p>
        <p v-if="connectionLoadError" role="alert">
          {{ connectionLoadError }} <button type="button" @click="loadConnection">Retry</button>
        </p>
        <div class="source-connection-layout">
          <!-- Wait for saved settings before allowing edits, so a late response cannot overwrite a user's changes. -->
          <fieldset
            class="source-connection-fields"
            :disabled="saving || testing || connectionLoading || !!connectionLoadError"
          >
            <legend class="sr-only">Connector connection settings</legend>
            <header v-if="connectionStep" class="connector-section-header">
              <span class="connector-section-icon"><Database aria-hidden="true" /></span>
              <div>
                <h4>Connection details</h4>
                <p>Enter the required connection information.</p>
              </div>
              <span v-if="!compactUnityConnection" class="connector-security"
                ><Info aria-hidden="true" /> Credentials are encrypted and stored securely.</span
              >
            </header>
            <p
              v-if="connectionStep && configuration?.connection_description"
              class="glossary-form-message"
            >
              {{ configuration.connection_description }}
            </p>
            <div
              :class="{
                'source-host-row': !odbcConnection,
                'source-host-row--endpoint': !odbcConnection && configuration?.flow !== 'database',
              }"
            >
              <div class="glossary-form-field">
                <label for="source-connection-host">
                  {{ odbcConnection ? 'ODBC data source name (DSN) *' : 'Host / IP address *' }}
                </label>
                <input
                  id="source-connection-host"
                  v-model="connection.host"
                  class="glossary-form-control"
                  required
                  :maxlength="odbcConnection ? 32 : 255"
                  :placeholder="
                    odbcConnection ? 'e.g. reporting_odbc' : 'e.g. db.example.com or 10.0.1.25'
                  "
                  autocomplete="off"
                  :aria-invalid="!!hostError || undefined"
                  :aria-describedby="
                    hostError
                      ? 'source-connection-host-error'
                      : hostAlreadyRegistered
                        ? 'source-connection-host-warning'
                        : undefined
                  "
                />
                <p
                  v-if="hostError"
                  id="source-connection-host-error"
                  class="glossary-form-message glossary-form-message--error"
                  role="alert"
                >
                  {{ hostError }}
                </p>
                <p
                  v-else-if="hostAlreadyRegistered"
                  id="source-connection-host-warning"
                  class="glossary-form-message source-host-warning"
                  role="status"
                >
                  This hostname or IP address is already used by a registered Source system. You can
                  still continue if another registration is intentional.
                </p>
              </div>
              <div v-if="!odbcConnection" class="glossary-form-field">
                <label for="source-connection-port">Port *</label>
                <input
                  id="source-connection-port"
                  v-model.number="connection.port"
                  class="glossary-form-control"
                  type="number"
                  min="1"
                  max="65535"
                  required
                  :aria-describedby="guided ? undefined : 'source-port-help'"
                  :title="`Default port: ${configuration?.default_port ?? 3306}`"
                />
                <p v-if="!guided" id="source-port-help" class="glossary-form-message">
                  {{
                    configuration
                      ? `Default port is ${configuration.default_port}.`
                      : 'Choose a supported connector.'
                  }}
                </p>
              </div>
              <div
                v-if="!odbcConnection && configuration?.flow === 'database'"
                class="glossary-form-field"
              >
                <label for="source-connection-database"
                  >{{ configuration?.database_label || 'Database name'
                  }}{{ configuration?.database_required ? ' *' : '' }}</label
                >
                <input
                  id="source-connection-database"
                  v-model="connection.database_name"
                  :required="configuration?.database_required"
                  class="glossary-form-control"
                  maxlength="255"
                  placeholder="e.g. marketplace"
                  :aria-describedby="
                    !guided || configuration.database_help ? 'source-database-help' : undefined
                  "
                  title="Leave empty to scan all accessible databases, unless this connector requires a database."
                />
                <p
                  v-if="!guided || configuration.database_help"
                  id="source-database-help"
                  class="glossary-form-message"
                >
                  {{
                    configuration?.database_help ||
                    (configuration?.database_required
                      ? 'Connect to one database; select its schemas below if needed.'
                      : 'Leave empty to scan all databases.')
                  }}
                </p>
              </div>
              <!-- Keep the endpoint and its transport choices together. -->
              <ConnectorOptionFields
                v-if="compactUnityConnection && primaryOptionFields.length"
                v-model="optionValues"
                :fields="primaryOptionFields"
              />
            </div>
            <div
              class="glossary-form-grid"
              :class="{
                'source-auth-row--catalog': connectionStep && mappingFlow,
                'source-auth-row--unity': unityOptions,
              }"
            >
              <AppSelect
                v-if="authenticationModes.length > 1"
                id="source-authentication"
                v-model="authentication"
                label="Authentication"
                :options="
                  authenticationModes.map((mode) => ({ value: mode.code, label: mode.label }))
                "
              />
              <ConnectorOptionFields
                v-if="unityOptions && !compactUnityConnection && primaryOptionFields.length"
                v-model="optionValues"
                :fields="primaryOptionFields"
              />
              <div v-if="needsUsername" class="glossary-form-field">
                <label for="source-connection-username"
                  >{{ presentation.usernameLabel || 'Username' }}
                  {{ retainingLegacySodaCredential ? '(stored credential)' : '*' }}</label
                >
                <input
                  id="source-connection-username"
                  v-model="connection.username"
                  class="glossary-form-control"
                  :required="!retainingLegacySodaCredential"
                  maxlength="255"
                  autocomplete="username"
                  :placeholder="presentation.usernamePlaceholder || 'e.g. metadata_user'"
                />
              </div>
              <div v-if="needsCredential" class="glossary-form-field">
                <label for="source-connection-password"
                  >{{
                    configuration?.credential_label ||
                    (tokenCredentials ? 'Authentication token' : 'Password')
                  }}
                  {{ canReuseCredential ? '(leave blank to retain)' : '*' }}</label
                >
                <div class="source-password">
                  <input
                    id="source-connection-password"
                    v-model="connection.password"
                    class="glossary-form-control"
                    :type="showPassword ? 'text' : 'password'"
                    :required="!canReuseCredential"
                    :placeholder="savedCredential ? 'Stored credential configured' : undefined"
                    autocomplete="new-password"
                  />
                  <button
                    type="button"
                    class="secondary-button"
                    :aria-label="
                      sodaConnection
                        ? showPassword
                          ? 'Hide API Key Secret'
                          : 'Show API Key Secret'
                        : tokenCredentials
                          ? showPassword
                            ? 'Hide token'
                            : 'Show token'
                          : showPassword
                            ? 'Hide password'
                            : 'Show password'
                    "
                    :aria-pressed="showPassword"
                    :disabled="guided && savedCredential && !connection.password"
                    @click="showPassword = !showPassword"
                  >
                    <component
                      :is="showPassword ? EyeOff : Eye"
                      class="ui-icon"
                      aria-hidden="true"
                    />
                  </button>
                </div>
                <p v-if="legacySodaCredential" class="glossary-form-message">
                  A combined Soda credential is stored securely. Leave both API key fields blank to
                  retain it, or enter both the API Key ID and API Key Secret to replace it.
                </p>
              </div>
              <!-- Both Databricks setup variants discover warehouses through the connection test. -->
              <AppSelect
                v-if="showWarehouseField"
                id="unity-warehouse"
                class="glossary-form-field--full"
                :model-value="warehouseId"
                :options="warehouseOptions"
                label="SQL warehouse"
                placeholder="Select a warehouse"
                :disabled="testing || !warehouseOptions.length"
                :helper-text="
                  discoveredWarehouses?.length === 0
                    ? 'No warehouses found.'
                    : discoveredWarehouses
                      ? warehouseRequired
                        ? 'Test the connection again after changing the warehouse.'
                        : 'Optional for REST metadata scanning.'
                      : 'Test the connection to load SQL warehouses.'
                "
                show-selected-badge
                wrap-labels
                :required="warehouseRequired"
                @update:model-value="selectWarehouse"
              />
              <ConnectorOptionFields
                v-if="connectionStep && mappingFlow && !unityOptions && primaryOptionFields.length"
                v-model="optionValues"
                :fields="primaryOptionFields"
              />
              <p
                v-if="unityPlaintext"
                class="glossary-form-error glossary-form-field--full"
                role="status"
              >
                {{
                  unityBearerOverHttp
                    ? 'Bearer tokens require HTTPS. Select HTTPS or use anonymous access.'
                    : 'HTTP does not encrypt metadata in transit. Use HTTPS on shared networks.'
                }}
              </p>
            </div>
            <p
              v-if="
                needsCredential &&
                savedCredential &&
                !connection.password &&
                (guided || connectionBaseline !== settingsSnapshot())
              "
              class="glossary-form-message"
            >
              Stored credentials will be reused unless you enter a replacement.
            </p>
            <!-- The checkbox and its help describe the scan scope together. -->
            <div v-if="unityConnection" class="unity-scan-scope">
              <label>
                <input
                  id="unity-scan-all-catalogs"
                  v-model="optionValues.scan_all_catalogs"
                  type="checkbox"
                  aria-describedby="unity-scan-scope-help"
                />
                <strong>Scan all catalogs and assets</strong>
              </label>
              <p id="unity-scan-scope-help" class="glossary-form-message">
                By default, only catalogs included in a published mapping and assigned to a Data
                Domain are scanned. Enable this option to scan accessible catalogs even without a
                mapping. Unmapped assets stay unassigned, and exclusions still apply. If the
                connection has its own Data Domain, all accessible catalogs are already in scope.
              </p>
            </div>
            <ConnectorOptionFields
              v-if="optionFields.length && !guided"
              v-model="optionValues"
              :fields="optionFields"
            />
            <ConnectorOptionFields
              v-if="connectionStep && !mappingFlow && primaryOptionFields.length"
              v-model="optionValues"
              :fields="primaryOptionFields"
            />
            <details
              v-if="guided && !connectionStep && connectorDetailFields.length"
              class="source-advanced"
            >
              <summary>Connector options</summary>
              <ConnectorOptionFields v-model="optionValues" :fields="connectorDetailFields" />
            </details>
            <div
              v-if="!connectionStep && configuration?.ssl_modes?.length && optionFields.length"
              class="glossary-form-field"
            >
              <AppSelect
                id="source-ssl-mode"
                v-model="connection.ssl_mode"
                label="SSL mode"
                :options="
                  configuration.ssl_mode_choices?.length
                    ? configuration.ssl_mode_choices
                    : configuration.ssl_modes.map((value) => ({ value, label: value }))
                "
              />
            </div>
          </fieldset>
          <details
            v-if="
              !unityOptions &&
              (unityConnection ||
                (connectionStep &&
                  (advancedOptionFields.length || configuration?.ssl_modes?.length)))
            "
            class="source-advanced connector-advanced"
          >
            <summary>
              <Settings aria-hidden="true" /><span
                ><strong>Advanced options (optional)</strong
                ><span>{{ presentation.advancedDescription }}</span></span
              ><ChevronDown aria-hidden="true" />
            </summary>
            <fieldset :disabled="saving || testing || connectionLoading || !!connectionLoadError">
              <details v-if="unityConnection" class="source-advanced">
                <summary>Advanced request limits</summary>
                <div class="glossary-form-field">
                  <label for="source-request-rate">Request starts per second</label>
                  <input
                    id="source-request-rate"
                    v-model.number="requestRate"
                    type="number"
                    min="0.1"
                    max="1000"
                    step="any"
                    class="glossary-form-control"
                    placeholder="Operator default (initially 10)"
                    aria-describedby="source-request-rate-help"
                    :aria-invalid="!requestRateValid"
                  />
                  <p id="source-request-rate-help" class="glossary-form-message">
                    Applies to the next staged Unity scan. Requests per second limits request starts
                    across workers sharing the provider budget; it is separate from worker
                    concurrency. These are application limits, not provider guarantees. Higher rates
                    can increase provider throttling and database pressure. Leave empty to inherit
                    the operator default.
                  </p>
                  <p v-if="!requestRateValid" class="source-error" role="alert">
                    Enter a finite rate from 0.1 to 1000.
                  </p>
                </div>
              </details>
              <ConnectorOptionFields v-model="optionValues" :fields="advancedOptionFields" />
              <AppSelect
                v-if="configuration?.ssl_modes?.length"
                id="source-ssl-mode"
                v-model="connection.ssl_mode"
                label="SSL mode"
                :options="
                  configuration.ssl_mode_choices?.length
                    ? configuration.ssl_mode_choices
                    : configuration.ssl_modes.map((value) => ({ value, label: value }))
                "
              />
            </fieldset>
          </details>
          <!-- Verify the connection before opening optional scan settings. -->
          <SourceConnectionTest
            v-if="!connectionStep || unityOptions"
            :class="{ 'source-test--unity-setup': compactUnityConnection }"
            :guided="guided"
            :disabled="!connectionTestValid || saving"
            :testing="testing"
            v-model:catalog="sampleCatalog"
            :unity="unityConnection"
            :result="testResult"
            :error="testError"
            :failure="testFailure"
            :connector-name="configuration?.name"
            :saved-connection="unchangedSavedConnection"
            @test="testConnection"
          />
          <fieldset
            v-if="unityOptions"
            class="source-unity-options"
            :disabled="saving || testing || connectionLoading || !!connectionLoadError"
          >
            <legend class="sr-only">Optional Unity Catalog scan behavior</legend>
            <UnityCatalogAdvancedOptions
              v-model:rate="requestRate"
              v-model:options="optionValues"
              v-model:lineage="lineageSettings"
              v-model:scheduled="scheduleEnabled"
              v-model:interval="intervalMinutes"
              :databricks="databricksConnection || nativeUnitySource"
              :native="nativeUnitySource"
              :runtime-testing="runtimeTesting"
              :runtime-result="runtimeResult"
              :runtime-error="runtimeError"
              :runtime-ready="connectionValid"
              @test-runtime="checkRuntimeLineage"
              :rate-valid="requestRateValid"
              :capability="lineageCapability"
              @retry="checkLineageSupport"
            />
          </fieldset>
        </div>
      </section>
      <section
        v-if="
          !manualSource &&
          (!configurationOnly || sodaConnection) &&
          !unityOptions &&
          (!system || workflow) &&
          (!guided || screen === 'connection')
        "
        class="glossary-edit-card"
        :class="{ 'connector-scan': connectionStep }"
        aria-labelledby="source-scan-title"
        :inert="!!pendingSodaTest"
      >
        <header class="glossary-edit-card__header">
          <Search v-if="connectionStep" aria-hidden="true" />
          <div>
            <h3 id="source-scan-title">
              {{ sodaConnection ? 'Automatic scanning' : 'Scan settings' }}
            </h3>
            <p v-if="sodaConnection">
              Import the latest Soda evaluations for saved, mapped catalogs. Soda runs the
              underlying checks.
            </p>
            <p v-else-if="!guided || connectionStep">
              Configure how metadata is discovered from this source system.
            </p>
          </div>
        </header>
        <p v-if="configuration?.discovery_notice" class="glossary-form-message" role="note">
          {{ configuration.discovery_notice }}
        </p>
        <div :class="{ 'source-scan-switches': guided }">
          <details
            v-if="
              !configurationOnly &&
              (!simpleFlow || lineageCapability?.supported || !lineageCapability)
            "
            :open="!guided"
          >
            <summary>Lineage options</summary>
            <fieldset class="source-lineage-controls" :disabled="saving">
              <SourceLineageOptions
                v-model="lineageSettings"
                :capability="lineageCapability"
                :native-only="nativeLineageOnly"
                :help-text="configuration?.lineage_help_text ?? undefined"
                @retry="checkLineageSupport"
              />
            </fieldset>
          </details>
          <p
            v-if="simpleFlow && lineageCapability && !lineageCapability.supported"
            class="glossary-form-message"
          >
            Lineage import is not available for this connector. Views are imported as metadata
            without inferring dependencies.
          </p>
          <label v-if="workflow || guided || sodaConnection" class="source-system-active"
            ><input v-model="scheduleEnabled" type="checkbox" :disabled="saving" /> Enable automatic
            scans (requires the scheduler)</label
          >
        </div>
        <div class="glossary-form-grid">
          <div class="glossary-form-field">
            <label for="source-scan-interval">Polling interval *</label>
            <div class="source-interval">
              <input
                id="source-scan-interval"
                v-model.number="intervalMinutes"
                class="glossary-form-control"
                type="number"
                required
                min="1"
                max="2147483647"
                :disabled="saving"
                :aria-describedby="guided && !connectionStep ? undefined : 'source-interval-help'"
                title="Minutes between automatic scans. 1440 minutes = 1 day."
              />
              <span>minutes</span>
            </div>
            <p
              v-if="!guided || connectionStep || sodaConnection"
              id="source-interval-help"
              class="glossary-form-message"
            >
              {{
                sodaConnection
                  ? 'Minutes between Soda imports. 1440 minutes = 1 day.'
                  : 'How often to automatically scan for metadata changes. 1440 minutes = 1 day.'
              }}
            </p>
          </div>
          <AppSelect
            v-if="
              !odbcConnection &&
              configuration?.flow === 'database' &&
              !configuration?.database_required
            "
            id="source-scan-scope"
            v-model="scope"
            label="Initial scan scope"
            :disabled="saving"
            :options="[
              {
                value: 'all',
                label:
                  configuration?.container_kinds?.[0] === 'catalog'
                    ? 'All catalogs'
                    : 'All databases',
              },
              {
                value: 'selected',
                label:
                  configuration?.container_kinds?.[0] === 'catalog'
                    ? 'Selected catalog'
                    : 'Selected database',
                disabled: !connection.database_name.trim(),
              },
            ]"
            :helper-text="
              guided
                ? undefined
                : configuration?.container_kinds?.[0] === 'catalog'
                  ? 'Enter a remote catalog name above to scan only that catalog. System catalogs are excluded.'
                  : 'Enter a database name above to scan only that database. System databases are excluded.'
            "
          />
        </div>
      </section>

      <dl v-if="system && !guided" class="source-system-context">
        <div>
          <dt>Assets</dt>
          <dd>{{ system.asset_count.toLocaleString() }}</dd>
        </div>
        <div>
          <dt>Created</dt>
          <dd>
            <time :datetime="system.created_at">{{
              new Date(system.created_at).toLocaleDateString('en-GB')
            }}</time>
          </dd>
        </div>
        <div>
          <dt>Updated</dt>
          <dd>
            <time :datetime="system.updated_at">{{
              new Date(system.updated_at).toLocaleDateString('en-GB')
            }}</time>
          </dd>
        </div>
      </dl>
      <p v-if="error" class="glossary-edit-error" role="alert">
        {{ error }}
      </p>

      <footer class="glossary-form-actions">
        <button
          v-if="guided && screen !== 'general' && !pendingSodaTest"
          class="secondary-button"
          type="button"
          :disabled="saving || testing"
          @click="changeScreen('general')"
        >
          Back
        </button>
        <button
          v-else
          class="secondary-button"
          type="button"
          :disabled="saving || testing"
          @click="draftGuard.run(() => emit('cancel'))"
        >
          Cancel
        </button>
        <button
          class="save-button"
          type="submit"
          :formnovalidate="!!pendingSodaTest"
          :disabled="
            pendingSodaTest
              ? saving
              : guided
                ? primaryDisabled
                : saving ||
                  codeBlocked ||
                  domainsLoading ||
                  !!domainsError ||
                  applicationDomainsLoading ||
                  !!applicationDomainsError ||
                  applicationDomainRequiredMissing ||
                  (!manualSource &&
                    (!system || workflow) &&
                    (!createValid ||
                      !testResult?.success ||
                      testing ||
                      connectionLoading ||
                      !!connectionLoadError))
          "
        >
          {{
            saving
              ? guided
                ? system
                  ? 'Saving changes...'
                  : 'Creating source system...'
                : 'Saving...'
              : pendingSodaTest
                ? 'Retry saved connection test'
                : guided
                  ? nextScreen
                    ? 'Next'
                    : system
                      ? 'Save changes'
                      : 'Create source system'
                  : workflow && !simpleFlow && !configurationOnly
                    ? 'Save setup & continue'
                    : system
                      ? 'Save changes'
                      : 'Save source system'
          }}
          <MarketplaceIcon v-if="!saving" name="arrow" />
        </button>
      </footer>
    </div>
    <ConnectorSidebar
      v-if="connectionStep && configuration"
      :configuration="configuration"
      :lineage-supported="!!lineageCapability?.supported"
    />
    <aside
      v-if="guided && screen === 'general'"
      class="source-basics-guidance"
      aria-labelledby="source-guidance-title"
    >
      <h3 id="source-guidance-title"><Lightbulb aria-hidden="true" /> Good to know</h3>
      <ul>
        <li>
          <span class="source-guidance-icon"><Database aria-hidden="true" /></span>
          <div>
            <h4>{{ system ? 'Preserve the source identity' : 'Start with the source type' }}</h4>
            <p>
              {{
                system
                  ? 'Fields linked to discovered assets or saved scan configuration stay locked. Other source details remain available below.'
                  : 'The source system type determines which configuration options are available next.'
              }}
            </p>
          </div>
        </li>
        <li>
          <span class="source-guidance-icon"><CodeXml aria-hidden="true" /></span>
          <div>
            <h4>Use a meaningful unique code</h4>
            <p>
              The code is used internally to identify this source system across Marketplace. Choose
              a short, descriptive and unique value.
            </p>
          </div>
        </li>
        <li>
          <span class="source-guidance-icon"><Settings aria-hidden="true" /></span>
          <div>
            <h4>{{ system ? 'Your settings are already loaded' : 'You can add more later' }}</h4>
            <p>
              {{
                system
                  ? 'Review the saved connection without re-entering credentials. Stored passwords and tokens are retained unless you replace them.'
                  : 'Additional details such as data domain, application domain and owner are optional and can be updated later.'
              }}
            </p>
          </div>
        </li>
      </ul>
    </aside>
    <aside
      v-if="!system && !guided"
      class="glossary-edit-card source-information"
      aria-labelledby="source-information-title"
    >
      <h3 id="source-information-title">About source systems</h3>
      <p>
        Register a platform to discover technical metadata, including databases, tables, views and
        columns.
      </p>
      <p>Credentials are encrypted on the server and are never returned to the browser.</p>
      <h4>Supported types</h4>
      <ul>
        <li v-for="option in typeOptions" :key="option.value">
          {{ option.label }} <span>Available</span>
        </li>
      </ul>
      <h4>Need help?</h4>
      <p>
        Use a metadata-only account with access to the databases you want to discover. Scanning runs
        in a separate worker; a scheduler must be running for automatic scans.
      </p>
      <a href="#admin/technical-metadata/source-systems">Back to source systems</a>
    </aside>
  </form>
</template>

<style scoped src="../shared/editor-form.css"></style>
<style scoped>
.source-host-warning {
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  background: var(--status-warning-bg);
  color: var(--status-warning);
}

.source-unity-options {
  min-width: 0;
  padding: 0;
  margin: 0;
  border: 0;
}
/* Give dropdowns the same height as text inputs so fields in one row line up. */
.source-form {
  --form-select-height: var(--form-control-height);
}
.source-form.source-form--guided {
  display: block;
  width: 100%;
  min-width: 0;
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.source-form--guided .source-form-main {
  gap: var(--space-3);
}
.source-form--guided .glossary-edit-card {
  padding: 0;
  border: 0;
  border-radius: 0;
}
.source-form--guided .glossary-edit-card__header {
  margin-bottom: var(--space-3);
}
.source-form--guided .glossary-edit-card__header p {
  margin-bottom: 0;
}
.source-form--guided .glossary-form-grid {
  gap: var(--space-3) var(--space-4);
}
.source-form--guided .glossary-form-control--textarea {
  min-height: calc(var(--form-control-height) + var(--space-4));
}
/* The basics page pairs a compact form with guidance; connector pages keep their existing layout. */
.source-form.source-form--basics {
  display: grid;
  grid-template-columns: minmax(0, 1fr) min(30%, var(--layout-sidebar-source));
  gap: var(--space-5);
  padding: 0;
  border: 0;
  background: transparent;
}
.source-form--basics .source-form-main {
  padding: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.source-form--basics .source-basics-half {
  width: calc((100% - var(--space-4)) / 2);
}
/* Source identity feedback keeps format problems distinct from availability in every theme. */
.source-code-copy {
  margin: 0;
  overflow-wrap: anywhere;
}
.source-code-input {
  position: relative;
}
.source-code-input input {
  padding-inline-end: calc(var(--space-3) + var(--icon-size-control) + var(--space-2));
}
.source-code-input input[aria-invalid='true'] {
  border-color: var(--status-danger);
}
.source-code-input--available input:not(:disabled) {
  border-color: var(--status-success);
}
.source-code-input-icon {
  position: absolute;
  inset-inline-end: var(--space-3);
  top: 50%;
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  transform: translateY(-50%);
  pointer-events: none;
}
.source-code-error {
  color: var(--status-danger);
}
.source-code-success {
  color: var(--status-success);
}
.source-code-correction {
  justify-self: start;
  max-width: 100%;
  overflow-wrap: anywhere;
  white-space: normal;
}
.source-code-status {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
}
.source-code-status svg {
  flex-shrink: 0;
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.source-code-label {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.source-code-info {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: var(--entity-icon-lg);
  min-height: 0;
  height: var(--entity-icon-lg);
  padding: 0;
  border: 0;
  border-radius: var(--radius-pill);
  background: transparent;
  color: var(--fg-primary);
  cursor: pointer;
}
.source-code-info svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.source-code-info[popovertargetaction] {
  flex-shrink: 0;
}
.source-code-info[aria-haspopup] {
  margin-block: calc((var(--icon-size-control) - var(--entity-icon-lg)) / 2);
}
.source-code-info:hover {
  background: var(--bg-subtle);
}
.source-code-info:focus-visible,
.source-additional-summary:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.source-code-help {
  position: fixed;
  inset: auto;
  box-sizing: border-box;
  width: min(var(--layout-sidebar-source), calc(100vw - var(--space-6)));
  max-height: calc(100dvh - var(--space-6));
  overflow: auto;
  margin: 0;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.source-code-help header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}
.source-code-help h4,
.source-code-help p {
  margin: 0;
}
.source-code-help p {
  margin-top: var(--space-3);
}
.source-additional--flat {
  display: contents;
}
.source-additional:not(.source-additional--flat) {
  grid-column: 1 / -1;
  border: var(--border-width) solid
    color-mix(in srgb, var(--entity-data-domain-primary) 35%, var(--border-default));
  border-radius: var(--radius-md);
  background: color-mix(in srgb, var(--entity-data-domain-primary) 4%, var(--bg-surface));
}
.source-additional-summary {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  padding: var(--space-4);
  list-style: none;
  cursor: pointer;
  border-radius: inherit;
  background: color-mix(in srgb, var(--entity-data-domain-primary) 8%, transparent);
}
.source-form.source-form--basics .source-additional-summary {
  color: var(--fg-primary);
}
.source-additional-summary::-webkit-details-marker {
  display: none;
}
.source-additional-summary > svg {
  flex-shrink: 0;
  width: var(--entity-icon-lg);
  height: var(--entity-icon-lg);
  color: var(--entity-data-domain-color);
}
.source-additional-summary > span {
  display: grid;
  gap: var(--space-1);
}
.source-additional-summary span > span {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.source-additional-summary .source-additional-chevron {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  margin-left: auto;
}
.source-additional[open] .source-additional-chevron {
  transform: rotate(180deg);
}
.source-additional:not(.source-additional--flat) > .glossary-form-grid {
  padding: var(--space-4);
}
/* Keep the two ownership explanations readable and the optional metadata visually secondary. */
.source-domain-heading {
  display: grid;
  gap: var(--space-1);
}
.source-domain-heading p,
.source-domain-copy,
.source-domain-note {
  margin: 0;
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
  color: var(--fg-secondary);
}
.source-domain-select :deep(.app-select__helper) {
  white-space: pre-line;
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.source-domain-note {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: color-mix(in srgb, var(--entity-data-domain-primary) 10%, var(--bg-surface));
}
.source-domain-note svg {
  flex-shrink: 0;
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  color: var(--entity-data-domain-color);
}
.source-additional:not(.source-additional--flat) .source-additional-secondary {
  padding-top: var(--space-4);
  border-top: var(--border-width) solid var(--border-default);
}
.source-basics-guidance {
  min-width: 0;
  padding: var(--space-5);
  border-radius: var(--radius-card);
  background: color-mix(in srgb, var(--entity-data-domain-primary) 8%, var(--bg-surface));
}
.source-basics-guidance h3 {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  margin: 0 0 var(--space-5);
  color: var(--entity-data-domain-color);
  font-size: var(--font-size-body);
}
.source-basics-guidance h3 svg {
  width: var(--entity-icon-xl);
  height: var(--entity-icon-xl);
}
.source-basics-guidance ul {
  display: grid;
  gap: var(--space-5);
  margin: 0;
  padding: 0;
  list-style: none;
}
.source-basics-guidance li {
  display: grid;
  grid-template-columns: var(--space-7) minmax(0, 1fr);
  align-items: start;
  gap: var(--space-4);
}
.source-guidance-icon {
  display: grid;
  width: var(--space-7);
  height: var(--space-7);
  place-items: center;
  border-radius: var(--radius-pill);
  background: var(--status-info-bg);
  color: var(--link-color);
}
.source-guidance-icon svg {
  width: var(--entity-icon-lg);
  height: var(--entity-icon-lg);
}
.source-basics-guidance h4,
.source-basics-guidance p {
  margin: 0;
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.source-basics-guidance p {
  margin-top: var(--space-1);
  color: var(--fg-secondary);
}
@media (max-width: 1000px) {
  .source-form.source-form--basics {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 700px) {
  .source-form.source-form--basics {
    padding: 0;
  }
  .source-form--basics .source-form-main,
  .source-basics-guidance {
    padding: var(--space-4);
  }
  .source-form--basics .source-basics-half {
    width: 100%;
  }
}
.source-form--guided .source-connection-layout {
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-3);
}
.source-form--guided .source-connection-fields {
  gap: var(--space-3);
  grid-template-columns: repeat(2, minmax(0, 1fr));
  align-items: start;
}
.source-form--guided .source-connection-fields > .source-host-row,
.source-form--guided .source-connection-fields > .glossary-form-grid {
  grid-column: 1 / -1;
}
.source-form--guided .source-advanced {
  align-self: end;
}
.source-form--guided .source-advanced[open] {
  grid-column: 1 / -1;
}
.source-form--guided .source-host-row--endpoint {
  grid-template-columns: minmax(0, 3fr) minmax(0, 1fr);
}
.source-scan-switches {
  display: flex;
  flex-wrap: wrap;
  align-items: start;
  gap: var(--space-3) var(--space-5);
  margin-bottom: var(--space-3);
}
.source-scan-switches > details[open] {
  flex-basis: 100%;
}
.source-lineage-controls {
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
}
@media (max-width: 700px) {
  .source-form.source-form--guided:not(.source-form--basics):not(.source-form--connection) {
    padding: var(--space-4);
  }
  .source-form--guided .source-connection-fields {
    grid-template-columns: minmax(0, 1fr);
  }
  .source-form--guided .source-host-row--endpoint {
    grid-template-columns: minmax(0, 1fr);
  }
}
.source-form--guided summary {
  cursor: pointer;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.source-advanced[open] > :deep(.glossary-form-grid) {
  margin-top: var(--space-3);
}
.source-strategy {
  display: grid;
  gap: var(--space-3);
  border: 0;
  padding: 0;
  margin-bottom: var(--space-4);
}
.source-strategy label {
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.source-strategy span {
  display: block;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  margin-top: var(--space-2);
}
/* Editing keeps fields at a comfortable reading width instead of stretching across wide cards. */
.source-form--edit:not(.source-form--guided) .source-form-main {
  max-width: var(--editor-form-max-width);
}
.source-system-active {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.source-system-active input {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  margin: 0;
  accent-color: var(--action-bg);
}
.source-system-active label {
  order: 2;
}
.source-system-type-toggle {
  align-self: flex-start;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--link-color);
  font-size: var(--font-size-caption);
  text-decoration: underline;
}
/* Read-only facts about the source system, shown as a quiet summary panel. */
.source-system-context {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(8rem, 1fr));
  gap: var(--space-4);
  margin: 0;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-canvas);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.source-system-context dd {
  margin: var(--space-1) 0 0;
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.source-form--create {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 0.3fr);
  gap: var(--space-5);
  align-items: start;
}
/* Registration uses a shared shell while adapter profiles retain ownership of the controls. */
.source-form.source-form--connection {
  display: grid;
  grid-template-columns: minmax(0, 1fr) min(30%, var(--layout-sidebar-source));
  align-items: start;
  gap: var(--space-4);
  padding: 0;
  border: 0;
  background: transparent;
}
.source-form--connection .source-form-main {
  gap: 0;
  padding: 0;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.source-form--connection .source-form-main > .glossary-edit-card:first-child {
  border-radius: var(--radius-card) var(--radius-card) 0 0;
  background: transparent;
}
.source-form--connection .source-connection-fields > .connector-section-header,
.source-form--connection .source-connection-fields > .glossary-form-message {
  grid-column: 1 / -1;
}
.source-form--connection .connector-scan .glossary-edit-card__header h3 {
  font-size: var(--font-size-small);
}
.source-form--connection .connector-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
  padding: var(--space-2) var(--space-4);
  margin: 0;
  border-bottom: var(--border-width) solid var(--border-default);
}
.connector-heading {
  min-width: 0;
}
.source-form--connection .connector-header p,
.source-form--connection .connector-scan > header p {
  margin-top: 0;
  font-size: var(--font-size-caption);
}
.source-form--connection .connector-heading {
  display: flex;
  flex: 1;
  align-items: center;
  gap: var(--space-4);
}
.source-form--connection .connector-heading .connector-icon {
  width: var(--space-7);
  height: var(--space-7);
}
.source-form--connection .source-connection-layout {
  padding: var(--space-2);
  gap: var(--space-2);
}
.source-form--connection .source-connection-fields {
  gap: var(--space-2);
}
.source-form--connection .source-connection-fields .glossary-form-field,
.source-form--connection .connector-scan .glossary-form-field {
  gap: var(--space-1);
}
.unity-scan-scope {
  display: grid;
  grid-column: 1 / -1;
  gap: var(--space-2);
}
.unity-scan-scope label {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.source-form--connection .source-auth-row--catalog {
  grid-template-columns: minmax(0, 1fr) minmax(0, 2fr) minmax(0, 1fr);
}
.source-form--guided .source-auth-row--unity {
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) minmax(0, 2fr);
}
/* Match dropdown label spacing to the adjacent credential field in both Unity variants. */
.source-form--connection .source-auth-row--unity :deep(.app-select) {
  gap: var(--space-1);
}
.source-auth-row--catalog > :deep(.glossary-form-grid),
.source-auth-row--unity > :deep(.glossary-form-grid) {
  display: contents;
}
.source-form--connection .source-connection-fields,
.source-form--connection .connector-scan {
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
/* Keep the Unity form on a single surface with dividers between tasks. */
.source-form--unity-connection .source-connection-layout {
  padding: var(--space-3) var(--space-4);
  gap: var(--space-3);
}
.source-form--unity-connection .source-connection-fields {
  padding: 0;
  border: 0;
}
.source-form--unity-connection .source-host-row--endpoint {
  grid-template-columns: minmax(0, 3fr) minmax(0, 1fr) minmax(0, 1.5fr);
}
.source-form--unity-connection .source-host-row--endpoint > :deep(.glossary-form-grid) {
  display: contents;
}
.source-form--unity-connection :deep(.app-select) {
  gap: var(--space-1);
}
.source-form--unity-connection .source-auth-row--unity {
  grid-template-columns: minmax(0, 1fr) minmax(0, 2fr);
}
.source-form--unity-connection .unity-scan-scope,
.source-form--unity-connection .source-test--unity-setup,
.source-form--unity-connection .source-unity-options {
  padding-top: var(--space-3);
  border-top: var(--border-width) solid var(--border-default);
  border-radius: 0;
}
.connector-section-header,
.connector-scan > header {
  display: flex;
  align-items: start;
  gap: var(--space-3);
}
.connector-section-header h4,
.connector-section-header p {
  margin: 0;
  font-size: var(--font-size-small);
}
.connector-section-header p {
  margin-top: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.connector-section-icon {
  display: grid;
  place-items: center;
  width: var(--entity-icon-xl);
  height: var(--entity-icon-xl);
  flex-shrink: 0;
  border-radius: var(--radius-md);
  background: var(--status-info-bg);
  color: var(--link-color);
}
.connector-section-header svg,
.connector-scan > header > svg {
  width: var(--entity-icon-lg);
  height: var(--entity-icon-lg);
  flex-shrink: 0;
  color: var(--link-color);
}
.connector-security {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2);
  margin-left: auto;
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.connector-security svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.connector-advanced {
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-canvas);
}
.source-form .connector-advanced > summary {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-3);
  list-style: none;
  color: var(--fg-primary);
}
.connector-advanced > summary::-webkit-details-marker {
  display: none;
}
.connector-advanced > summary > span {
  display: grid;
}
.connector-advanced > summary > span > span {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.connector-advanced > summary > svg {
  width: var(--entity-icon-lg);
  height: var(--entity-icon-lg);
  flex-shrink: 0;
}
.connector-advanced > summary > svg:last-child {
  width: var(--icon-size-control);
  margin-left: auto;
}
.connector-advanced[open] > summary > svg:last-child {
  transform: rotate(180deg);
}
.connector-advanced > fieldset {
  display: grid;
  gap: var(--space-3);
  min-width: 0;
  padding: 0 var(--space-3) var(--space-3);
  margin: 0;
  border: 0;
}
.source-form--connection .connector-scan {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-2);
  margin: 0 var(--space-3);
}
.source-form--connection .connector-scan > header {
  margin: 0;
}
.source-form--connection .connector-scan > .glossary-form-grid,
.source-form--connection .connector-scan > .glossary-form-message {
  grid-column: 1 / -1;
}
.source-form--connection .connector-scan > .source-scan-switches {
  grid-column: 2;
  grid-row: 1;
  flex-direction: column;
  gap: var(--space-1);
  margin: 0;
}
.source-form--connection .connector-scan:has(details[open]) > .source-scan-switches {
  grid-column: 1 / -1;
  grid-row: auto;
}
.source-form--connection .source-interval {
  gap: 0;
  overflow: hidden;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.source-form--connection .source-interval input {
  border: 0;
  border-radius: 0;
}
.source-form--connection .source-interval span {
  display: flex;
  align-items: center;
  align-self: stretch;
  padding-inline: var(--space-3);
  background: var(--bg-canvas);
}
.source-form--connection .glossary-form-actions {
  padding: var(--space-2) var(--space-3);
  border: 0;
  margin: 0;
}
@media (max-width: 1000px) {
  .source-form.source-form--connection {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 700px) {
  .source-form--guided .source-auth-row--unity,
  .source-form--unity-connection .source-auth-row--unity,
  .source-form--unity-connection .source-host-row--endpoint,
  .source-form--connection .source-auth-row--catalog,
  .source-form--connection .connector-scan {
    grid-template-columns: minmax(0, 1fr);
  }
  .source-form--connection .connector-scan > .source-scan-switches {
    grid-column: 1;
    grid-row: auto;
  }
  .source-form--connection .connector-header {
    align-items: stretch;
    flex-direction: column;
    padding: var(--space-4);
  }
  .connector-section-header {
    flex-wrap: wrap;
  }
  .connector-security {
    flex-basis: 100%;
    margin-left: 0;
  }
}
.source-form-main {
  min-width: 0;
  display: grid;
  gap: var(--space-5);
}
.source-form .glossary-edit-card__header h3,
.source-information h3 {
  margin: 0;
  font-size: var(--font-size-card-title);
}
.source-form .glossary-form-message {
  margin: 0;
}
.source-connection-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 0.4fr);
  gap: var(--space-5);
}
.source-connection-fields {
  display: grid;
  gap: var(--space-4);
  min-width: 0;
  margin: 0;
  border: 0;
  padding: 0;
}
.source-host-row {
  display: grid;
  grid-template-columns: minmax(0, 1.3fr) minmax(0, 0.65fr) minmax(0, 1fr);
  gap: var(--space-3);
}
.source-password,
.source-interval {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}
.source-password button {
  padding-inline: var(--space-3);
}
.source-interval span {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.source-information h4 {
  margin: 0;
  font-size: var(--font-size-small);
}
.source-information p,
.source-information ul {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.source-information {
  display: grid;
  gap: var(--space-4);
}
.source-information ul {
  padding-left: var(--space-4);
  display: grid;
  gap: var(--space-2);
}
.source-information li span {
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.source-information a {
  color: var(--link-color);
  text-decoration: underline;
  font-size: var(--font-size-small);
}
/* The main column's grid gap already separates the actions from the fields above. */
.source-form .glossary-form-actions {
  margin-top: 0;
}
.source-form--create .glossary-form-actions {
  justify-content: space-between;
}
@media (max-width: 1100px) {
  .source-connection-layout {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 900px) {
  .source-form--create {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 700px) {
  .source-host-row {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

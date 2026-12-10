<script setup lang="ts">
import { confirmAction } from '../../composables/useActionConfirmation';
import { useAgentAvailability } from '../../composables/useAgentAvailability';
import { useProductReviewProgress } from '../../composables/useProductReviewProgress';
import { useContributionAccess } from '../../composables/useContributionAccess';
import ContributionNotice from '../shared/ContributionNotice.vue';
import { branding } from '../../services/branding';
import EntityIcon from '../shared/EntityIcon.vue';
import TechnicalAssetTypeIcon from '../shared/TechnicalAssetTypeIcon.vue';
import { lazyComponent } from '../shared/lazyComponent';
import {
  getProductPublicationDetail,
  type ProductPublicationDetail,
} from '../../services/dataProductPublications';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import type { User, UserIdentity } from '../../services/auth';
import { ApiError, getUserIdentities } from '../../services/auth';
import type { Domain } from '../../services/domains';
import { getDomain, listDomains } from '../../services/domains';
import {
  getEffectiveCapabilities,
  getEffectiveCapabilitiesForDomains,
} from '../../services/authorization';
import {
  createDataProduct,
  getDataProduct,
  listDataProductPredecessors,
  suggestDataProductDefinition,
  updateDataProduct,
} from '../../services/dataProducts';
import type { DataProduct, DataProductWrite } from '../../services/dataProducts';
import type { DataProductFormValue } from './DataProductForm.vue';
import DataProductForm from './DataProductForm.vue';
import GlossaryEditorShell from '../business_glossary/GlossaryEditorShell.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import RetryNotice from '../shared/RetryNotice.vue';
import DataProductAssetsManager from './DataProductAssetsManager.vue';
import DataProductDesignGuide from './DataProductDesignGuide.vue';
import DataProductBusinessContext from './DataProductBusinessContext.vue';
import AppSelect, { type AppSelectOption } from '../shared/AppSelect.vue';
import {
  getProductTableTypeId,
  listDataProductAssets,
  type AvailableDataProductAsset,
} from '../../services/dataProductAssets';
import { DEFAULT_DATA_PRODUCT_ICON, isValidDataProductIcon } from './dataProductIcons';
import { DATA_PRODUCT_STATUSES } from './dataProductStatuses';

const editorTabs = [
  { id: 'details', label: 'Details' },
  { id: 'assets', label: 'Data assets' },
  { id: 'business-context', label: 'Business context' },
  { id: 'quality', label: 'Quality' },
  { id: 'lineage', label: 'Lineage' },
  { id: 'usage', label: 'Usage' },
  { id: 'governance', label: 'Access & governance' },
  { id: 'related-content', label: 'Related content' },
] as const;
type EditorTab = (typeof editorTabs)[number]['id'];

const reviewProgress = useProductReviewProgress();
const props = defineProps<{ currentUser: User; productId?: number }>();
const emit = defineEmits<{ created: [id: number]; saved: []; cancel: [] }>();
// Creation guidance stays present in both modes and pins only while its full copy fits.
const guideFitsViewport = ref(false);
const product = ref<DataProduct | null>(null);
const publicationDetails = ref<ProductPublicationDetail | null>(null);
const publicationOpen = ref(false);
const pendingAssets = ref<AvailableDataProductAsset[]>([]);
const assetMotivation = ref('');
function stageAssets(assets: AvailableDataProductAsset[], motivation: string) {
  pendingAssets.value = assets;
  assetMotivation.value = motivation;
}
async function proposeAssetAddition() {
  if (!product.value) return;
  const productId = product.value.id;
  // The same release dialog handles first publication and subsequent validated additions.
  try {
    const details = await getProductPublicationDetail(productId);
    if (product.value?.id !== productId) return;
    publicationDetails.value = details;
  } catch {
    saveError.value = 'Publication details could not be loaded. Please try again.';
    return;
  }
  publicationOpen.value = true;
}
const DataProductPublicationDialog = lazyComponent(
  () => import('./DataProductPublicationDialog.vue'),
);
let loadGeneration = 0;
const domains = ref<Domain[]>([]);
const authorizedDomainIds = ref(new Set<number>());
const users = ref<UserIdentity[]>([]);
const loading = ref(true);
const saving = ref(false);
const loadError = ref('');
const saveError = ref('');
const activeTab = ref<EditorTab>('details');
const assetsVisited = ref(false);
const linkedAssetCount = ref<number | null>(null);
const assetSummaryError = ref('');
const assetSummaryLoading = ref(false);
let assetSummaryGeneration = 0;
async function loadAssetSummary() {
  const productId = props.productId;
  const generation = ++assetSummaryGeneration;
  linkedAssetCount.value = null;
  assetSummaryError.value = '';
  if (productId === undefined) return;
  assetSummaryLoading.value = true;
  try {
    const page = await listDataProductAssets(productId, { limit: 1 });
    if (generation === assetSummaryGeneration) linkedAssetCount.value = page.total;
  } catch {
    if (generation === assetSummaryGeneration)
      assetSummaryError.value = 'Linked data assets could not be loaded. Please try again.';
  } finally {
    if (generation === assetSummaryGeneration) assetSummaryLoading.value = false;
  }
}
function updateLinkedAssetCount(total: number | null) {
  // The management read supersedes any older summary request, including after a completed mutation.
  ++assetSummaryGeneration;
  linkedAssetCount.value = total;
  assetSummaryLoading.value = false;
  assetSummaryError.value =
    total === null ? 'Linked data assets could not be refreshed. Please try again.' : '';
}
async function manageDataAssets() {
  selectTab('assets');
  await nextTick();
  document.getElementById('data-product-editor-tab-assets')?.focus();
}
const overflowOpen = ref(false);
const isEdit = computed(() => props.productId !== undefined);
const canManage = ref(false);
const canEditOwner = ref(false);
const canCertify = ref(false);
const form = ref<DataProductFormValue>(emptyForm());
// Keep the server snapshot independent of the draft so conflict review can compare both.
const agentAvailable = useAgentAvailability();
const suggestingDefinition = ref(false);
const definitionSuggestionError = ref('');
const definitionSuggestionMessage = ref('');
let definitionSuggestionController: AbortController | undefined;
const originalForm = ref<DataProductFormValue | null>(null);
const reviewingConflict = ref(false);
const latestProduct = ref<DataProduct | null>(null);
const conflictLoadError = ref(false);
type MetadataField = keyof DataProductFormValue;
const conflictChoices = ref<Partial<Record<MetadataField, 'draft' | 'latest'>>>({});
const fieldLabels: Record<MetadataField, string> = {
  data_format: 'Data format',
  icon: 'Icon',
  name: 'Name',
  definition: 'Definition',
  type: 'Product type',
  status: 'Status',
  update_frequency: 'Update frequency',
  data_product_owner_id: 'Product Owner',
  domain_id: 'Data Domain',
  certification_status: 'Certification',
};
const metadataFields = Object.keys(fieldLabels) as MetadataField[];
const conflictFields = computed(() => {
  const original = originalForm.value;
  const latest = latestProduct.value;
  if (!original || !latest) return [];
  const latestForm = formFromProduct(latest);
  // Show the union of server and draft edits, and ask for a choice only where their values differ.
  const mine = new Set(changedMetadata(form.value, original));
  const theirs = new Set(changedMetadata(latestForm, original));
  return metadataFields
    .filter((field) => mine.has(field) || theirs.has(field))
    .map((field) => ({
      field,
      original: original[field],
      latest: latestForm[field],
      draft: form.value[field],
      mine: mine.has(field),
      overlaps:
        mine.has(field) &&
        theirs.has(field) &&
        metadataValue(latestForm, field) !== metadataValue(form.value, field),
    }));
});
const canReapply = computed(() =>
  conflictFields.value.every(({ field, overlaps }) => !overlaps || conflictChoices.value[field]),
);
const creationMode = ref<'independent' | 'successor'>('independent');
const predecessorId = ref<number | null>(null);
const selectedPredecessor = ref<DataProduct | null>(null);
const proposedVersion = ref('');
const predecessorOffset = ref(0);
const predecessorTotal = ref(0);
let predecessorQuery = '';
let predecessorSearchGeneration = 0;
const successorAssets = ref<number[]>([]);
const independentAssets = ref<number[]>([]);
watch(
  () => form.value.domain_id,
  () => {
    // Selections from an earlier domain cannot carry into a new independent Product.
    if (!isEdit.value) independentAssets.value = [];
  },
);
const predecessorLoading = ref(false);
const predecessorError = ref('');
const existingSuccessor = ref<{ id: number; name: string } | null>(null);
let predecessorGeneration = 0;
const predecessorOptions = computed<AppSelectOption<number | null>[]>(() =>
  selectedPredecessor.value
    ? [
        {
          value: selectedPredecessor.value.id,
          label: selectedPredecessor.value.name,
          description: `v${selectedPredecessor.value.current_published_version} · #${selectedPredecessor.value.id}`,
        },
      ]
    : [],
);

async function searchPredecessors(query: string, signal?: AbortSignal) {
  // AppSelect cancels stale typeahead results; eligibility and pagination stay on the server.
  const generation = ++predecessorSearchGeneration;
  if (query !== predecessorQuery) predecessorOffset.value = 0;
  predecessorQuery = query;
  const page = await listDataProductPredecessors(query, signal, predecessorOffset.value);
  if (signal?.aborted || generation !== predecessorSearchGeneration) return [];
  predecessorTotal.value = page.total;
  return page.items.map((item) => ({
    value: item.id,
    label: item.name,
    description: `v${item.current_published_version} · ${item.domain_name} · ${item.environment} · #${item.id}`,
  }));
}

async function loadPredecessor(id: number | null) {
  // A superseded detail or output read cannot overwrite a later predecessor selection.
  const generation = ++predecessorGeneration;
  selectedPredecessor.value = null;
  proposedVersion.value = '';
  successorAssets.value = [];
  predecessorError.value = '';
  saveError.value = '';
  existingSuccessor.value = null;
  predecessorLoading.value = false;
  if (creationMode.value !== 'successor' || id === null) return;
  predecessorLoading.value = true;
  try {
    const [selected, context, firstPage, tableTypeId] = await Promise.all([
      getDataProduct(id),
      getProductPublicationDetail(id),
      listDataProductAssets(id, { limit: 100 }),
      getProductTableTypeId(),
    ]);
    if (generation !== predecessorGeneration) return;
    if (!context.next_major.available) {
      const successor = context.siblings.find(
        (entry) => entry.major_version === selected.major_version + 1,
      );
      if (successor) existingSuccessor.value = { id: successor.id, name: successor.name };
      throw new Error(context.next_major.reason || 'This predecessor is no longer eligible.');
    }
    // Count every predecessor membership for pagination, then prefill eligible output tables.
    const memberships = [...firstPage.items];
    while (memberships.length < firstPage.total) {
      const page = await listDataProductAssets(id, { offset: memberships.length, limit: 100 });
      if (generation !== predecessorGeneration) return;
      if (!page.items.length)
        throw new Error('Predecessor outputs changed. Select the predecessor again.');
      memberships.push(...page.items);
    }
    const [owner, domain] = await Promise.all([
      getUserIdentities([selected.data_product_owner_id]),
      getDomain(selected.domain_id),
    ]);
    if (generation !== predecessorGeneration) return;
    if (!users.value.some((person) => person.id === selected.data_product_owner_id))
      users.value.push(...owner);
    if (!domains.value.some((item) => item.id === domain.id)) domains.value.push(domain);
    selectedPredecessor.value = selected;
    form.value.name = selected.name;
    proposedVersion.value = context.next_major.version;
    successorAssets.value = memberships
      .filter((item) => item.asset.asset_type_id === tableTypeId)
      .map((item) => item.asset.id);
  } catch (caught) {
    if (generation === predecessorGeneration)
      predecessorError.value =
        caught instanceof Error
          ? caught.message
          : 'Predecessor details could not be loaded. Select it again.';
  } finally {
    if (generation === predecessorGeneration) predecessorLoading.value = false;
  }
}
watch(predecessorId, (id) => void loadPredecessor(id));
watch(
  creationMode,
  (mode) => {
    saveError.value = '';
    // Returning to independent creation clears family context while preserving authored Product fields.
    if (mode === 'independent') {
      ++predecessorGeneration;
      ++predecessorSearchGeneration;
      predecessorOffset.value = 0;
      predecessorTotal.value = 0;
      predecessorQuery = '';
      predecessorId.value = null;
      selectedPredecessor.value = null;
      proposedVersion.value = '';
      successorAssets.value = [];
      predecessorError.value = '';
      predecessorLoading.value = false;
      existingSuccessor.value = null;
    }
  },
  { flush: 'sync' },
);

// Successors use the predecessor's Data Domain and the name entered for the new Product.
const definitionDomainId = computed(() =>
  creationMode.value === 'successor' ? selectedPredecessor.value?.domain_id : form.value.domain_id,
);

function cancelDefinitionSuggestion() {
  // A response for another Product, mode or Data Domain must never fill this form.
  definitionSuggestionController?.abort();
  definitionSuggestionController = undefined;
  suggestingDefinition.value = false;
  definitionSuggestionError.value = '';
  definitionSuggestionMessage.value = '';
}

watch(
  [() => props.productId, activeTab, creationMode, predecessorId, definitionDomainId],
  cancelDefinitionSuggestion,
  { flush: 'sync' },
);

async function suggestDefinition() {
  // Capture the current inputs before retrieving any missing domain metadata.
  const domainId = definitionDomainId.value;
  const name = form.value.name.trim();
  if (
    !agentAvailable.value ||
    !canManage.value ||
    !contributions.allowed.value ||
    loading.value ||
    saving.value ||
    reviewingConflict.value ||
    suggestingDefinition.value ||
    !domainId ||
    !name
  )
    return;
  const existingDefinition = form.value.definition.trim();
  const controller = new AbortController();
  definitionSuggestionController = controller;
  suggestingDefinition.value = true;
  definitionSuggestionError.value = '';
  definitionSuggestionMessage.value = '';
  try {
    const domain =
      domains.value.find((option) => option.id === domainId) ?? (await getDomain(domainId));
    if (controller.signal.aborted) return;
    const suggestion = await suggestDataProductDefinition(
      {
        product_id: props.productId,
        domain_id: domainId,
        name,
        domain_name: domain.name,
        domain_description: domain.description,
        existing_definition: existingDefinition || undefined,
      },
      controller.signal,
    );
    // Filling the field uses the same unsaved-changes tracking as manual typing.
    if (controller.signal.aborted) return;
    form.value.definition = suggestion.definition;
    definitionSuggestionMessage.value =
      'AI suggestion added. Review and edit the definition before saving.';
  } catch (caught) {
    if (!controller.signal.aborted) {
      definitionSuggestionError.value =
        caught instanceof Error
          ? caught.message
          : 'Unable to suggest a definition. Please try again.';
    }
  } finally {
    if (definitionSuggestionController === controller) {
      definitionSuggestionController = undefined;
      suggestingDefinition.value = false;
    }
  }
}

const lastUpdated = computed(() =>
  product.value ? formatDate(product.value.last_updated) : 'Automatically set after saving',
);
const breadcrumbItems = computed(() => [
  { label: 'Home', href: '#discover' },
  { label: 'Data products', href: '#products' },
  ...(product.value ? [{ label: product.value.name, href: `#products/${product.value.id}` }] : []),
  { label: isEdit.value ? 'Edit' : 'Create data product' },
]);
const clearAssetsForFormat = ref(false);
async function changeDataFormat(value: 'structured' | 'unstructured') {
  if (value === form.value.data_format) return;
  const hasAssets =
    independentAssets.value.length > 0 ||
    pendingAssets.value.length > 0 ||
    (isEdit.value && linkedAssetCount.value !== 0);
  if (
    hasAssets &&
    !(await confirmAction(
      'Changing the data format clears the existing asset selection.',
      'Change data format',
    ))
  )
    return;
  independentAssets.value = [];
  pendingAssets.value = [];
  clearAssetsForFormat.value = !!hasAssets;
  form.value.data_format = value;
}

function emptyForm(): DataProductFormValue {
  return {
    data_format: 'structured',
    icon: DEFAULT_DATA_PRODUCT_ICON,
    name: '',
    definition: '',
    type: null,
    status: 'ideation',
    update_frequency: null,
    data_product_owner_id: props.currentUser.id,
    domain_id: null,
    certification_status: canCertify.value ? null : false,
  };
}

function formFromProduct(record: DataProduct): DataProductFormValue {
  // The ownership editor displays a pending nominee when the viewer can manage that assignment.
  return {
    icon: isValidDataProductIcon(record.icon) ? record.icon : DEFAULT_DATA_PRODUCT_ICON,
    data_format: record.data_format ?? 'structured',
    name: record.name,
    definition: record.definition,
    type: record.type,
    status: record.status,
    update_frequency: record.update_frequency,
    data_product_owner_id:
      (canEditOwner.value && record.pending_data_product_owner_id) || record.data_product_owner_id,
    domain_id: record.domain_id,
    certification_status: record.certification_status,
  };
}
function metadataValue(values: DataProductFormValue, field: MetadataField) {
  // Match the submitted text normalization when deciding whether the editor changed a field.
  return field === 'name' || field === 'definition' ? values[field].trim() : values[field];
}
function changedMetadata(draft: DataProductFormValue, original: DataProductFormValue) {
  // Leave untouched fields out of the write, including normalized fallback values from older Products.
  return metadataFields.filter(
    (field) => metadataValue(draft, field) !== metadataValue(original, field),
  );
}
function displayMetadata(field: MetadataField, value: DataProductFormValue[MetadataField]) {
  // Show catalogue names where available and preserve an identifiable fallback for unseen choices.
  if (field === 'domain_id')
    return domains.value.find((domain) => domain.id === value)?.name ?? String(value);
  if (field === 'data_product_owner_id') {
    const owner = users.value.find((user) => user.id === value);
    return owner ? `${owner.firstname} ${owner.lastname}`.trim() : String(value);
  }
  if (field === 'certification_status') return value ? 'Certified' : 'Uncertified';
  return String(value ?? '');
}
async function loadConflictProduct() {
  // Recover against a fresh read without resetting the draft or any staged Assets.
  const id = props.productId;
  const generation = loadGeneration;
  if (id === undefined) return;
  conflictLoadError.value = false;
  try {
    const latest = await getDataProduct(id);
    if (generation === loadGeneration) latestProduct.value = latest;
  } catch {
    if (generation === loadGeneration) conflictLoadError.value = true;
  }
}
async function reapplyDraft() {
  // Adopt the latest server snapshot, layering only the author's explicitly retained values over it.
  const latest = latestProduct.value;
  if (!latest || !canReapply.value) return;
  const retained = conflictFields.value.filter(
    ({ field, mine, overlaps }) => mine && (!overlaps || conflictChoices.value[field] === 'draft'),
  );
  const baseline = formFromProduct(latest);
  product.value = latest;
  originalForm.value = baseline;
  form.value = {
    ...baseline,
    ...Object.fromEntries(retained.map(({ field, draft }) => [field, draft])),
  };
  latestProduct.value = null;
  reviewingConflict.value = false;
  conflictChoices.value = {};
  saveError.value = '';
  if (
    !changedMetadata(form.value, baseline).length &&
    !pendingAssets.value.length &&
    !assetMotivation.value
  )
    draftGuard.markSaved();
  await nextTick();
  document.getElementById('data-product-name')?.focus();
}

function formatDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }).format(
        date,
      );
}

function selectTab(tab: EditorTab) {
  activeTab.value = tab;
  // Keep the single manager alive after its first visit so in-flight membership changes still update Details.
  if (tab === 'assets') assetsVisited.value = true;
}

async function load() {
  const currentLoad = ++loadGeneration;
  loading.value = true;
  loadError.value = '';
  saveError.value = '';
  activeTab.value = 'details';
  assetsVisited.value = false;
  product.value = null;
  originalForm.value = null;
  reviewingConflict.value = false;
  latestProduct.value = null;
  conflictChoices.value = {};
  conflictLoadError.value = false;
  publicationDetails.value = null;
  publicationOpen.value = false;
  pendingAssets.value = [];
  independentAssets.value = [];
  assetMotivation.value = '';
  ++assetSummaryGeneration;
  linkedAssetCount.value = null;
  assetSummaryError.value = '';
  canManage.value = false;
  canEditOwner.value = false;
  canCertify.value = false;
  authorizedDomainIds.value = new Set();
  try {
    const [loadedDomains, loadedUsers, loadedProduct] = await Promise.all([
      listDomains(),
      getUserIdentities([props.currentUser.id]),
      props.productId === undefined ? Promise.resolve(null) : getDataProduct(props.productId),
    ]);
    if (currentLoad !== loadGeneration) return;
    domains.value = loadedDomains;
    users.value = loadedUsers;
    // Resolve the nominee alongside the released owner without duplicating the signed-in person's option.
    const ownerIds = [
      loadedProduct?.data_product_owner_id,
      loadedProduct?.pending_data_product_owner_id,
    ].filter((id): id is number => typeof id === 'number' && id !== props.currentUser.id);
    if (ownerIds.length) {
      const owners = await getUserIdentities([...new Set(ownerIds)]);
      if (currentLoad !== loadGeneration) return;
      users.value.push(...owners);
    }
    product.value = loadedProduct;
    if (loadedProduct?.current_published_version) {
      const details = await getProductPublicationDetail(loadedProduct.id);
      if (currentLoad !== loadGeneration) return;
      publicationDetails.value = details;
    }
    // Index domain metadata once while permissions arrive in bounded batches.
    const loadedDomainsById = new Map(loadedDomains.map((domain) => [domain.id, domain]));
    const domainCapabilities = await getEffectiveCapabilitiesForDomains(
      'data_product',
      loadedDomains.map((domain) => domain.id),
    ).then((result) =>
      result.items.map((item) => ({
        id: item.resource_id,
        domain: loadedDomainsById.get(item.resource_id)!,
        capabilities: item.capabilities,
      })),
    );
    if (currentLoad !== loadGeneration) return;
    authorizedDomainIds.value = new Set(
      domainCapabilities
        .filter(({ capabilities }) => capabilities.create === true)
        .map(({ id }) => id),
    );
    domains.value = loadedDomains.filter((domain) => authorizedDomainIds.value.has(domain.id));
    if (loadedProduct) {
      const capabilities = await getEffectiveCapabilities('data_product', {
        resourceId: loadedProduct.id,
      });
      if (currentLoad !== loadGeneration) return;
      canManage.value = capabilities.edit === true;
      canEditOwner.value = capabilities.manage_ownership === true;
      canCertify.value = capabilities.certify === true;
      if (canManage.value) void loadAssetSummary();
    } else {
      canManage.value = authorizedDomainIds.value.size > 0;
      const capabilities = await getEffectiveCapabilities('data_product');
      if (currentLoad !== loadGeneration) return;
      canEditOwner.value = capabilities.manage_ownership === true;
      canCertify.value = capabilities.certify === true;
    }
    form.value = loadedProduct ? formFromProduct(loadedProduct) : emptyForm();
    originalForm.value = loadedProduct ? { ...form.value } : null;
  } catch {
    if (currentLoad !== loadGeneration) return;
    loadError.value = isEdit.value
      ? 'Data product could not be loaded. Please try again.'
      : 'Data product choices could not be loaded. Please try again.';
  } finally {
    if (currentLoad === loadGeneration) loading.value = false;
  }
}

async function save() {
  if (!(await contributions.check())) return;
  if (saving.value || suggestingDefinition.value || reviewingConflict.value || !canManage.value)
    return;
  const predecessor =
    !isEdit.value && creationMode.value === 'successor' ? selectedPredecessor.value : null;
  if (
    !isEdit.value &&
    creationMode.value === 'successor' &&
    (!predecessor || predecessorLoading.value || !successorAssets.value.length)
  ) {
    saveError.value =
      'Select an eligible predecessor and at least one explicit output before creating the proposal.';
    return;
  }
  const value = predecessor
    ? {
        ...form.value,
        domain_id: predecessor.domain_id,
        data_product_owner_id: predecessor.data_product_owner_id,
        data_format: predecessor.data_format ?? 'structured',
        type: predecessor.type,
        update_frequency: predecessor.update_frequency,
        status: 'build' as const,
        certification_status: false,
      }
    : form.value;
  if (
    value.type === null ||
    value.update_frequency === null ||
    value.data_product_owner_id === null ||
    value.domain_id === null ||
    value.certification_status === null
  )
    return;

  const payload: DataProductWrite = {
    ...(value.data_format === 'unstructured' ||
    isEdit.value ||
    predecessor?.data_format === 'unstructured'
      ? { data_format: value.data_format ?? 'structured' }
      : {}),
    icon: isValidDataProductIcon(value.icon) ? value.icon : DEFAULT_DATA_PRODUCT_ICON,
    name: value.name.trim(),
    definition: value.definition.trim(),
    type: value.type,
    status: value.status,
    update_frequency: value.update_frequency,
    data_product_owner_id: value.data_product_owner_id,
    domain_id: value.domain_id,
    certification_status: value.certification_status,
  };
  saving.value = true;
  saveError.value = '';
  existingSuccessor.value = null;
  try {
    if (props.productId === undefined) {
      const created = await createDataProduct(
        predecessor
          ? {
              ...payload,
              predecessor_id: predecessor.id,
              exposed_asset_ids: successorAssets.value,
            }
          : independentAssets.value.length
            ? { ...payload, exposed_asset_ids: independentAssets.value }
            : payload,
      );
      draftGuard.markSaved();
      reviewProgress.trackProduct(created);
      emit('created', created.id);
    } else {
      // The accepted pending nomination is an explicit ownership action even when the selector is unchanged.
      const baseline = originalForm.value;
      const current = product.value;
      if (!baseline || !current) return;
      const changed = changedMetadata(value, baseline);
      if (
        !changed.includes('data_product_owner_id') &&
        canEditOwner.value &&
        current.pending_owner_acknowledged &&
        current.pending_data_product_owner_id === payload.data_product_owner_id
      ) {
        changed.push('data_product_owner_id');
      }
      const changes = {
        ...Object.fromEntries(changed.map((field) => [field, payload[field]])),
        ...(changed.includes('data_format')
          ? { clear_assets_for_format_change: clearAssetsForFormat.value }
          : {}),
      };
      const saved = await updateDataProduct(props.productId, changes, current.last_updated);
      reviewProgress.trackProduct(saved, current.last_updated);
      originalForm.value = { ...value };
      // First publication already includes the persisted draft assets and completes their setup.
      if (
        !current.current_published_version &&
        saved.current_published_version &&
        !pendingAssets.value.length
      ) {
        assetMotivation.value = '';
      }
      if (pendingAssets.value.length || assetMotivation.value) {
        // Saving ordinary metadata must not discard additions awaiting their own validated release.
        product.value = saved;
        saveError.value = 'Changes saved. Your pending assets still need a validated release.';
      } else if (saved.pending_data_product_owner_id) {
        draftGuard.markSaved();
        // Keep the nominated owner visible without suggesting that the current release already changed.
        await load();
      } else {
        draftGuard.markSaved();
        emit('saved');
      }
    }
  } catch (error) {
    if (error instanceof ApiError && error.status === 412) {
      reviewingConflict.value = true;
      activeTab.value = 'details';
      saveError.value =
        'This Data Product changed while you were editing. Review the latest values before saving again.';
      await nextTick();
      document.getElementById('data-product-save-warning')?.focus();
      await loadConflictProduct();
      return;
    }
    // Conflicts retain authored input and link only the authorized successor returned by the server.
    if (
      error instanceof ApiError &&
      error.detail &&
      typeof error.detail === 'object' &&
      'existing_successor' in error.detail
    ) {
      const target = error.detail.existing_successor;
      if (
        target &&
        typeof target === 'object' &&
        'id' in target &&
        typeof target.id === 'number' &&
        Number.isInteger(target.id) &&
        'name' in target &&
        typeof target.name === 'string'
      )
        existingSuccessor.value = { id: target.id, name: target.name };
    }
    // Show publication requirements from the API while preserving the author's edits.
    saveError.value =
      error instanceof ApiError && [403, 409, 422].includes(error.status)
        ? error.message
        : isEdit.value
          ? 'Data product could not be saved. Please try again.'
          : 'Data product could not be created. Please try again.';
    activeTab.value = 'details';
    await nextTick();
    document.getElementById('data-product-save-warning')?.focus();
  } finally {
    saving.value = false;
  }
}

async function managedPublished() {
  publicationOpen.value = false;
  pendingAssets.value = [];
  assetMotivation.value = '';
  if (!product.value) return;
  const targetId = product.value.id;
  saving.value = true;
  try {
    const latest = await getDataProduct(targetId);
    if (props.productId !== targetId) return;
    product.value = latest;
    form.value.name = latest.name;
    form.value.definition = latest.definition;
    // Reflect the committed lifecycle without discarding other unsaved steward fields.
    form.value.status = latest.status;
    const details = await getProductPublicationDetail(latest.id);
    if (props.productId !== targetId) return;
    publicationDetails.value = details;
    void loadAssetSummary();
    saveError.value =
      'Release published. Review and save any remaining steward metadata edits separately.';
  } catch {
    saveError.value =
      'The release was published, but its updated details could not be loaded. Reload before continuing.';
  } finally {
    saving.value = false;
  }
}

watch(() => props.productId, load, { immediate: true });
onBeforeUnmount(() => {
  // Disposed editors cannot apply delayed suggestions or Product reads.
  cancelDefinitionSuggestion();
  ++predecessorGeneration;
  ++predecessorSearchGeneration;
  ++loadGeneration;
  ++assetSummaryGeneration;
});
// Only confirmed saves or explicit discards advance the clean baseline.
const draftGuard = useUnsavedChanges(
  () => ({
    form: form.value,
    creationMode: creationMode.value,
    predecessorId: predecessorId.value,
    outputs: successorAssets.value,
    independentAssets: independentAssets.value,
    pendingAssets: pendingAssets.value,
    assetMotivation: assetMotivation.value,
  }),
  {
    ready: () => !loading.value,
    busy: () => saving.value,
  },
);
// Refresh contribution rights independently so open authoring values remain intact.
const contributions = useContributionAccess('data_product', () => ({
  resourceId: props.productId,
  domainId:
    (creationMode.value === 'successor'
      ? selectedPredecessor.value?.domain_id
      : form.value.domain_id) || undefined,
}));

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() =>
  editorTabs.map((item) => ({
    id: item.id,
    label: item.label,
    controlId: `data-product-editor-tab-${item.id}`,
    panelId: `data-product-editor-panel-${item.id}`,
  })),
);
</script>

<template>
  <GlossaryEditorShell
    hero-family="product"
    composition-pattern="collection"
    class="data-product-editor"
    :class="{
      'data-product-editor--create': !isEdit,
      'data-product-editor--guide-sticky': !isEdit && guideFitsViewport,
    }"
    :eyebrow="isEdit ? 'DATA PRODUCT' : 'Data product'"
    :title="isEdit ? 'Edit data product' : 'Create a data product'"
    :description="
      isEdit
        ? 'Update the details, metadata and linked data assets for this data product.'
        : `Make your data assets discoverable and reusable across ${branding.organization_short_name}.`
    "
    title-id="data-product-editor-title"
    :breadcrumb-items="breadcrumbItems"
    sidebar-label="Data product information and guidance"
    :full-width="isEdit"
    :compact-header="!isEdit"
    sidebar-variant="tools"
  >
    <template #leading>
      <EntityIcon class="data-product-icon" entity-type="data_product" size="lg" variant="soft" />
    </template>

    <template v-if="isEdit && product && !loading && !loadError && canManage" #metadata>
      <div class="data-product-editor__hero-metadata">
        <span
          class="data-product-editor__badge data-product-editor__badge--certification"
          :class="{ 'data-product-editor__badge--muted': !product.certification_status }"
          ><MarketplaceIcon :name="product.certification_status ? 'check' : 'clock'" />{{
            product.certification_status ? 'Certified' : 'Not certified'
          }}</span
        >
        <span class="data-product-editor__badge"
          ><MarketplaceIcon name="clock" />{{ DATA_PRODUCT_STATUSES[product.status].label }}</span
        >
        <span class="data-product-editor__badge"
          ><MarketplaceIcon name="calendar" />Updated {{ formatDate(product.last_updated) }}</span
        >
      </div>
    </template>

    <template v-if="isEdit && !loading && !loadError && canManage" #header-action>
      <button
        class="data-product-editor__cancel"
        type="button"
        @click="draftGuard.run(() => emit('cancel'))"
      >
        Cancel
      </button>
      <button
        class="data-product-editor__save"
        type="submit"
        form="data-product-form"
        :disabled="
          saving || suggestingDefinition || reviewingConflict || !contributions.allowed.value
        "
      >
        <MarketplaceIcon name="document" />{{ saving ? 'Saving...' : 'Save changes' }}
      </button>
      <div class="data-product-editor__menu">
        <button
          class="data-product-editor__menu-trigger"
          type="button"
          aria-label="More data product actions"
          aria-haspopup="menu"
          :aria-expanded="overflowOpen"
          @click="overflowOpen = !overflowOpen"
          @keydown.esc="overflowOpen = false"
        >
          <MarketplaceIcon name="menu" />
        </button>
        <div v-if="overflowOpen" class="data-product-editor__menu-panel" role="menu">
          <a :href="`#products/${productId}`" role="menuitem" @click="overflowOpen = false"
            >View data product</a
          >
        </div>
      </div>
    </template>

    <ContributionNotice :message="contributions.message.value" />
    <div v-if="loading" class="data-product-state" role="status">
      {{ isEdit ? 'Loading data product...' : 'Loading data product choices...' }}
    </div>
    <div v-else-if="loadError" class="data-product-state data-product-state--error">
      <p role="alert">
        {{ loadError }}
      </p>
      <button class="secondary-button button-secondary" type="button" @click="load">Retry</button>
    </div>
    <div v-else-if="!canManage" class="data-product-state data-product-state--error">
      <p role="alert">Only the data product owner or an admin can edit this data product.</p>
      <button
        class="secondary-button button-secondary"
        type="button"
        @click="draftGuard.run(() => emit('cancel'))"
      >
        Back to data products
      </button>
    </div>
    <template v-else-if="isEdit && product && canManage">
      <!-- Nomination leaves the currently published owner and YAML unchanged until acceptance and release. -->
      <p
        v-if="product.pending_data_product_owner_id"
        class="data-product-editor__warning"
        role="status"
      >
        {{
          product.pending_owner_acknowledged
            ? product.publication_method === 'programmatic'
              ? 'The nominated owner has accepted. Publish the updated declaration through API/MCP to complete the transfer as a minor release.'
              : canEditOwner
                ? 'The nominated owner has accepted. Save changes to publish the owner transfer as a minor release.'
                : 'The nominated owner has accepted. An administrator can publish the transfer as a minor release.'
            : 'Ownership transfer requested. The nominated owner must accept through My tasks before the transfer can be published.'
        }}
      </p>
      <!-- Keep save requirements visible near the primary action and available to keyboard users. -->
      <p
        v-if="saveError"
        id="data-product-save-warning"
        class="data-product-editor__warning"
        role="alert"
        tabindex="-1"
      >
        {{ saveError }}
      </p>
      <section
        v-if="reviewingConflict"
        class="data-product-editor__warning data-product-editor__conflict"
        aria-label="Review concurrent edits"
      >
        <template v-if="latestProduct">
          <p>Review your changes against the latest saved values.</p>
          <ul v-if="conflictFields.length">
            <li v-for="change in conflictFields" :key="change.field">
              <strong>{{ fieldLabels[change.field] }}</strong>
              <div>Original: {{ displayMetadata(change.field, change.original) }}</div>
              <div>Latest: {{ displayMetadata(change.field, change.latest) }}</div>
              <div v-if="change.mine">
                Your draft: {{ displayMetadata(change.field, change.draft) }}
              </div>
              <label v-if="change.overlaps">
                Choose value for {{ fieldLabels[change.field] }}
                <select v-model="conflictChoices[change.field]" :disabled="saving">
                  <option :value="undefined" disabled>Select a value</option>
                  <option value="draft">Keep my draft</option>
                  <option value="latest">Use latest saved value</option>
                </select>
              </label>
            </li>
          </ul>
          <button
            class="secondary-button"
            type="button"
            :disabled="saving || !canReapply"
            @click="reapplyDraft"
          >
            Reapply draft
          </button>
        </template>
        <template v-else-if="conflictLoadError">
          <p role="alert">
            The latest saved values could not be loaded. Your draft is still available.
          </p>
          <button class="secondary-button" type="button" @click="loadConflictProduct">
            Retry loading latest values
          </button>
        </template>
        <p v-else role="status">Loading latest saved values…</p>
      </section>
      <MarketplacePageNavigation
        scope="page"
        class="data-product-editor__tabs"
        aria-label="Data product editor sections"
        :items="pageNavigationItems"
        :active-id="activeTab"
        mode="tabs"
        @select="(id) => selectTab(id as Parameters<typeof selectTab>[0])"
      />

      <div
        v-if="activeTab === 'details'"
        id="data-product-editor-panel-details"
        class="data-product-editor__columns"
        role="tabpanel"
        tabindex="0"
        aria-labelledby="data-product-editor-tab-details"
      >
        <div class="data-product-editor__main-column">
          <DataProductForm
            v-model="form"
            @format-change="changeDataFormat"
            :domains="domains"
            :users="users"
            :current-user="currentUser"
            :can-edit-owner="canEditOwner"
            :can-certify="canCertify"
            :has-publication-history="
              !!product.current_published_version || !!product.predecessor_id
            "
            :persisted-status="product.status"
            :saving="saving || reviewingConflict"
            :submission-disabled="!contributions.allowed.value"
            :last-updated="lastUpdated"
            mode="edit"
            :agent-available="agentAvailable && contributions.allowed.value"
            :suggesting-definition="suggestingDefinition"
            :definition-suggestion-error="definitionSuggestionError"
            :definition-suggestion-message="definitionSuggestionMessage"
            @suggest-definition="suggestDefinition"
            @submit="save"
            @cancel="draftGuard.run(() => emit('cancel'))"
          />
          <section
            class="data-product-editor__features"
            aria-labelledby="data-product-features-title"
          >
            <h2 id="data-product-features-title">Key features</h2>
            <p>What makes this data product valuable?</p>
            <ul>
              <li>
                <span><MarketplaceIcon name="check" /></span>
                <div>
                  <strong>Trusted &amp; governed</strong
                  ><small>Curated with clear ownership and lifecycle information</small>
                </div>
              </li>
              <li>
                <span><MarketplaceIcon name="chart" /></span>
                <div>
                  <strong>Reusable</strong
                  ><small>Designed to support multiple business needs</small>
                </div>
              </li>
              <li>
                <span><MarketplaceIcon name="network" /></span>
                <div>
                  <strong>Comprehensive view</strong
                  ><small>Related data assets are brought together explicitly</small>
                </div>
              </li>
              <li>
                <span><MarketplaceIcon name="calendar" /></span>
                <div>
                  <strong>Business value</strong
                  ><small>Discoverable data supports informed decisions</small>
                </div>
              </li>
            </ul>
          </section>
        </div>
        <aside class="data-product-editor__asset-column" aria-label="Data assets summary">
          <section class="data-product-editor__asset-summary">
            <h2><TechnicalAssetTypeIcon type="database" /> Data assets</h2>
            <p v-if="assetSummaryLoading" role="status">Loading linked data assets...</p>
            <RetryNotice
              v-else-if="assetSummaryError"
              :message="assetSummaryError"
              @retry="loadAssetSummary"
            />
            <p v-else-if="linkedAssetCount === 0">
              No data assets are currently linked to this data product.
            </p>
            <p v-else-if="linkedAssetCount !== null">
              {{ linkedAssetCount }} data {{ linkedAssetCount === 1 ? 'asset is' : 'assets are' }}
              linked to this data product.
            </p>
            <button
              type="button"
              class="data-product-editor__manage-assets"
              @click="manageDataAssets"
            >
              {{ contributions.allowed.value ? 'Manage data assets' : 'View data assets'
              }}<template v-if="linkedAssetCount"> ({{ linkedAssetCount }})</template>
              <MarketplaceIcon name="arrow" />
            </button>
          </section>
        </aside>
      </div>
      <section
        v-if="assetsVisited"
        v-show="activeTab === 'assets'"
        id="data-product-editor-panel-assets"
        class="data-product-editor__asset-panel"
        role="tabpanel"
        tabindex="0"
        aria-labelledby="data-product-editor-tab-assets"
      >
        <DataProductAssetsManager
          :key="product.current_published_version ?? product.id"
          :product-id="product.id"
          :domain-id="product.domain_id"
          :domain-change-pending="form.domain_id !== product.domain_id"
          :format-change-pending="form.data_format !== (product.data_format ?? 'structured')"
          :data-format="product.data_format"
          :can-publish="
            product.current_published_version
              ? publicationDetails?.permissions.can_publish
              : canManage
          "
          :pending-assets="pendingAssets"
          :motivation="assetMotivation"
          @stage="stageAssets"
          @publish="proposeAssetAddition"
          @linked-total="updateLinkedAssetCount"
        />
      </section>
      <section
        v-if="activeTab === 'business-context'"
        id="data-product-editor-panel-business-context"
        class="data-product-editor__business-context"
        role="tabpanel"
        tabindex="0"
        aria-labelledby="data-product-editor-tab-business-context"
      >
        <DataProductBusinessContext
          :product-id="product.id"
          :current-user="currentUser"
          :users="users"
        />
      </section>
      <section
        v-else-if="activeTab !== 'details' && activeTab !== 'assets'"
        :id="`data-product-editor-panel-${activeTab}`"
        class="data-product-editor__unavailable"
        role="tabpanel"
        tabindex="0"
        :aria-labelledby="`data-product-editor-tab-${activeTab}`"
      >
        <h2>{{ editorTabs.find((tab) => tab.id === activeTab)?.label }}</h2>
        <p>This section is not available yet.</p>
      </section>
    </template>

    <DataProductForm
      v-else-if="!isEdit"
      v-model="form"
      @format-change="changeDataFormat"
      :domains="domains"
      :users="users"
      :current-user="currentUser"
      :can-edit-owner="canEditOwner"
      :can-certify="canCertify"
      :saving="saving"
      :last-updated="lastUpdated"
      mode="create"
      :agent-available="agentAvailable && contributions.allowed.value"
      :suggesting-definition="suggestingDefinition"
      :definition-suggestion-error="definitionSuggestionError"
      :definition-suggestion-message="definitionSuggestionMessage"
      @suggest-definition="suggestDefinition"
      :error="saveError"
      :successor-mode="creationMode === 'successor'"
      :successor="selectedPredecessor"
      :submission-disabled="predecessorLoading || !contributions.allowed.value"
      @submit="save"
      @cancel="draftGuard.run(() => emit('cancel'))"
    >
      <template #creation>
        <fieldset class="data-product-creation-choice" :disabled="saving">
          <legend>1. Creation type</legend>
          <div class="data-product-creation-grid">
            <label
              class="data-product-creation-card"
              :class="{ 'data-product-creation-card--selected': creationMode === 'independent' }"
            >
              <input
                v-model="creationMode"
                type="radio"
                name="creation-mode"
                value="independent"
                aria-labelledby="independent-title"
                aria-describedby="independent-description"
              />
              <span class="data-product-creation-card__content">
                <strong id="independent-title">New independent data product</strong>
                <span id="independent-description">
                  Give this product its own lifecycle and governance.
                </span>
              </span>
            </label>
            <label
              class="data-product-creation-card"
              :class="{ 'data-product-creation-card--selected': creationMode === 'successor' }"
            >
              <input
                v-model="creationMode"
                type="radio"
                name="creation-mode"
                value="successor"
                aria-labelledby="successor-title"
                aria-describedby="successor-description"
              />
              <span class="data-product-creation-card__content">
                <strong id="successor-title">New major version of an existing data product</strong>
                <span id="successor-description"> Continue an existing data product family. </span>
              </span>
            </label>
          </div>
        </fieldset>
        <section
          v-if="creationMode === 'successor'"
          class="data-product-successor"
          aria-label="Predecessor and proposed version"
        >
          <AppSelect
            id="data-product-predecessor"
            v-model="predecessorId"
            label="Predecessor data product"
            :options="predecessorOptions"
            :remote-search="searchPredecessors"
            searchable
            required
            :disabled="saving"
            search-placeholder="Search by product name or domain..."
            helper-text="Search eligible products by name or domain. Results are shown 20 at a time."
          >
            <template #footer="{ refresh, pending }">
              <nav
                v-if="predecessorTotal > 20"
                class="data-product-predecessor-pages"
                aria-label="Predecessor result pages"
              >
                <button
                  type="button"
                  class="secondary-button"
                  :disabled="pending || predecessorOffset === 0"
                  @click="
                    predecessorOffset -= 20;
                    refresh();
                  "
                >
                  Previous results
                </button>
                <span role="status"
                  >{{ predecessorOffset + 1 }}–{{
                    Math.min(predecessorOffset + 20, predecessorTotal)
                  }}
                  of {{ predecessorTotal }}</span
                >
                <button
                  type="button"
                  class="secondary-button"
                  :disabled="pending || predecessorOffset + 20 >= predecessorTotal"
                  @click="
                    predecessorOffset += 20;
                    refresh();
                  "
                >
                  Next results
                </button>
              </nav>
            </template>
          </AppSelect>
          <p v-if="predecessorLoading" role="status">Loading predecessor and explicit outputs…</p>
          <p v-if="predecessorError" class="glossary-edit-error" role="alert">
            {{ predecessorError }}
            <button class="text-link" type="button" @click="loadPredecessor(predecessorId)">
              Retry predecessor
            </button>
          </p>
          <template v-if="selectedPredecessor">
            <p>
              Based on
              <a :href="`#products/${selectedPredecessor.id}`">{{ selectedPredecessor.name }}</a> ·
              v{{ selectedPredecessor.current_published_version }}
            </p>
            <label for="data-product-proposed-version">Proposed version</label>
            <input
              id="data-product-proposed-version"
              class="glossary-form-control"
              :value="proposedVersion"
              readonly
            />
            <p>
              Creates a separate data product in the same family. The existing version and its data
              use contracts remain unchanged.
            </p>
            <p>
              The domain, owner, type and update frequency follow the predecessor. Ownership must be
              acknowledged again before publication.
            </p>
          </template>
        </section>
      </template>
      <!-- Basic information is completed before selecting either product's explicit outputs. -->
      <template #assets>
        <div v-show="creationMode === 'independent'">
          <DataProductAssetsManager
            :data-format="form.data_format"
            v-model:selection="independentAssets"
            :domain-id="form.domain_id"
            :domain-name="domains.find((domain) => domain.id === form.domain_id)?.name"
            creation
          >
            <template #information>
              <span>Selected assets are linked only when you create the data product.</span>
            </template>
          </DataProductAssetsManager>
        </div>
        <DataProductAssetsManager
          v-if="creationMode === 'successor' && selectedPredecessor"
          :key="selectedPredecessor.id"
          :product-id="selectedPredecessor.id"
          :domain-id="selectedPredecessor.domain_id"
          :data-format="selectedPredecessor.data_format"
          v-model:selection="successorAssets"
          new-major
          creation
        />
      </template>
      <template #error-action
        ><a v-if="existingSuccessor" :href="`#products/${existingSuccessor.id}`"
          >Open existing successor: {{ existingSuccessor.name }}</a
        ></template
      >
    </DataProductForm>

    <template v-if="!isEdit" #sidebar>
      <DataProductDesignGuide @fit-change="guideFitsViewport = $event" />
    </template>

    <DataProductPublicationDialog
      v-if="publicationOpen && product && publicationDetails"
      :key="product.id"
      :product="product"
      :details="publicationDetails"
      :initial-name="form.name.trim()"
      :initial-purpose="form.definition.trim()"
      :initial-asset-ids="pendingAssets.map((asset) => asset.id)"
      :initial-motivation="assetMotivation"
      :initial-assets="pendingAssets"
      @close="publicationOpen = false"
      @published="managedPublished"
    />
  </GlossaryEditorShell>
</template>

<style scoped src="../shared/editor-form.css"></style>

<style scoped>
/* Keep guidance in view on wide screens when its expanded content fits. */
.data-product-editor--create :deep(.glossary-editor-sidebar) {
  display: block;
  top: calc(var(--app-header-height) + var(--space-4));
}
.data-product-editor--guide-sticky :deep(.glossary-editor-sidebar) {
  position: sticky;
}
@media (max-width: 1100px) {
  .data-product-editor--create :deep(.glossary-editor-sidebar) {
    position: static;
  }
}

.data-product-creation-choice {
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
}
.data-product-creation-choice legend {
  margin-bottom: var(--space-3);
  padding: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
  font-weight: var(--font-weight-semibold);
}
.data-product-creation-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-4);
}
.data-product-creation-card {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  cursor: pointer;
  transition:
    border-color var(--motion),
    background var(--motion);
}
.data-product-creation-card:hover {
  border-color: var(--border-hover);
}
.data-product-creation-card--selected {
  border-color: var(--action-bg);
  background: color-mix(in srgb, var(--action-bg) 5%, var(--bg-surface));
}
.data-product-creation-card:focus-within {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.data-product-creation-card input {
  flex: 0 0 auto;
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  margin: 0;
  accent-color: var(--action-bg);
}
.data-product-creation-card__content {
  display: grid;
  min-width: 0;
  gap: var(--space-1);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
  overflow-wrap: anywhere;
}
.data-product-creation-card__content strong {
  color: var(--fg-heading);
  font-weight: var(--font-weight-semibold);
}
.data-product-creation-card__content > span {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.data-product-creation-choice:disabled .data-product-creation-card {
  opacity: var(--disabled-opacity);
  cursor: not-allowed;
}
.data-product-successor {
  display: grid;
  min-width: 0;
  gap: var(--space-3);
  margin-bottom: var(--space-6);
  padding-top: var(--space-6);
  border-top: var(--border-width) solid var(--border-subtle);
}
.data-product-successor > p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.data-product-successor > .glossary-edit-error {
  color: var(--status-danger);
}
.data-product-successor > label {
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.data-product-predecessor-pages {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: var(--space-3);
}
.data-product-editor__warning {
  padding: var(--space-4);
  margin: 0 0 var(--space-4);
  border: 1px solid var(--status-warning);
  border-radius: var(--radius-md);
  background: var(--status-warning-bg);
  color: var(--fg-primary);
  line-height: var(--line-height-body);
}
.data-product-editor__conflict {
  overflow-wrap: anywhere;
}
.data-product-editor__warning:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}

.data-product-editor :deep(.domains-hero) {
  align-items: center;
  margin-bottom: var(--space-5);
  padding-bottom: var(--space-5);
  border-bottom: 1px solid var(--border-subtle);
}
.data-product-editor :deep(.domains-hero__actions) {
  min-width: 0;
  flex-direction: row;
  align-items: center;
  justify-content: flex-end;
  gap: var(--space-2);
}
.data-product-editor :deep(.domains-hero__copy) {
  align-self: center;
}
.data-product-editor :deep(.domains-hero__eyebrow) {
  margin-bottom: var(--space-1);
}
.data-product-editor :deep(.domains-hero__description) {
  margin-top: var(--space-1);
}
.data-product-editor__hero-metadata {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-top: var(--space-3);
}
.data-product-editor__badge {
  display: inline-flex;
  min-height: 26px;
  align-items: center;
  gap: var(--space-1);
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
.data-product-editor__badge :deep(.icon) {
  width: 14px;
  height: 14px;
}
.data-product-editor__badge--certification {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.data-product-editor__badge--muted {
  background: var(--bg-subtle);
  color: var(--fg-secondary);
}
.data-product-editor__cancel,
.data-product-editor__save,
.data-product-editor__menu-trigger {
  display: inline-flex;
  min-height: 44px;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-4);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
  white-space: nowrap;
  cursor: pointer;
}
.data-product-editor__save {
  border-color: transparent;
  background: var(--action-bg);
  color: var(--action-text);
}
.data-product-editor__save:hover:not(:disabled) {
  background: var(--action-bg-hover);
}
.data-product-editor__save :deep(.icon) {
  width: 18px;
  height: 18px;
}
.data-product-editor__save:disabled {
  cursor: not-allowed;
  opacity: var(--disabled-opacity);
}
.data-product-editor__menu {
  position: relative;
}
.data-product-editor__menu-trigger {
  width: 44px;
  padding: var(--space-2);
}
.data-product-editor__menu-trigger :deep(.icon) {
  width: 20px;
  height: 20px;
}
.data-product-editor__menu-panel {
  position: absolute;
  z-index: 5;
  top: calc(100% + var(--space-1));
  right: 0;
  min-width: 12rem;
  padding: var(--space-1);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);
}
.data-product-editor__menu-panel a {
  display: block;
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  color: var(--fg-primary);
  font-size: var(--font-size-small);
  text-decoration: none;
}
.data-product-editor__menu-panel a:hover,
.data-product-editor__menu-panel a:focus-visible {
  background: var(--bg-hover);
}
.data-product-editor__cancel:focus-visible,
.data-product-editor__save:focus-visible,
.data-product-editor__menu-trigger:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}

.data-product-editor__columns {
  display: grid;
  grid-template-columns: minmax(0, 1.8fr) minmax(340px, 1fr);
  align-items: start;
  gap: var(--space-4);
}
.data-product-editor__main-column,
.data-product-editor__asset-column {
  display: grid;
  min-width: 0;
  gap: var(--space-3);
}
.data-product-editor__asset-panel {
  display: grid;
  gap: var(--space-3);
}
.data-product-editor__manage-assets {
  display: inline-flex;
  min-height: var(--form-select-height);
  align-items: center;
  gap: var(--space-1);
  padding: var(--space-2) 0;
  border: 0;
  background: transparent;
  color: var(--link-color);
  font: inherit;
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
  cursor: pointer;
}
.data-product-editor__manage-assets:hover {
  text-decoration: underline;
}
.data-product-editor__manage-assets:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.data-product-editor__manage-assets :deep(.icon) {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.data-product-editor__asset-panel,
.data-product-editor__unavailable {
  min-width: 0;
}
.data-product-editor__business-context {
  min-width: 0;
}
.data-product-editor__features,
.data-product-editor__asset-summary,
.data-product-editor__publication,
.data-product-editor__unavailable {
  padding: var(--space-4) var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.data-product-editor__features h2,
.data-product-editor__asset-summary h2,
.data-product-editor__publication h2,
.data-product-editor__unavailable h2 {
  margin: 0;
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
}
.data-product-editor__asset-summary h2 {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.data-product-editor__features > p,
.data-product-editor__asset-summary > p,
.data-product-editor__publication > p,
.data-product-editor__unavailable p {
  margin: var(--space-1) 0 var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.data-product-editor__features ul {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3) var(--space-5);
  padding: 0;
  margin: 0;
  list-style: none;
}
.data-product-editor__features li {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-3);
}
.data-product-editor__features li > span {
  display: grid;
  width: 36px;
  height: 36px;
  flex: 0 0 36px;
  place-items: center;
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  color: var(--link-color);
}
.data-product-editor__features li > span :deep(.icon) {
  width: 18px;
  height: 18px;
}
.data-product-editor__features li div {
  display: grid;
  min-width: 0;
  gap: var(--space-1);
}
.data-product-editor__features strong {
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
}
.data-product-editor__features small {
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  line-height: var(--line-height-body);
}
.data-product-icon {
  display: inline-grid;
  width: 92px;
  height: 92px;
  flex: 0 0 92px;
  place-items: center;
  border-radius: 15px;
  background: var(--bg-subtle);
  color: var(--link-color);
}
.data-product-icon :deep(.icon) {
  width: 38px;
  height: 38px;
}
.data-product-state {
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
.data-product-state p {
  margin: 0;
}
.data-product-state--error [role='alert'] {
  color: var(--status-danger);
}
.data-product-card {
  min-width: 0;
  padding: var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.data-product-card h2 {
  margin: 0 0 var(--space-3);
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
  line-height: var(--line-height-heading);
  font-weight: var(--font-weight-card-title);
}
.data-product-about > p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.data-product-about ul,
.data-product-information ul {
  display: grid;
  gap: var(--space-2);
  padding: 0;
  margin: var(--space-4) 0 0;
  list-style: none;
}
.data-product-about li {
  display: flex;
  min-height: 30px;
  align-items: center;
  gap: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.data-product-about li :deep(.icon) {
  width: 17px;
  height: 17px;
  flex: 0 0 17px;
  color: var(--link-color);
}
.data-product-information li {
  display: grid;
  min-height: 36px;
  grid-template-columns: 36px minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.data-product-information li > :deep(.icon) {
  width: 18px;
  height: 18px;
  justify-self: center;
  color: var(--link-color);
}
.data-product-information li strong {
  max-width: 10rem;
  overflow: hidden;
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
  text-align: right;
  text-overflow: ellipsis;
  white-space: nowrap;
}

@media (max-width: 700px) {
  .data-product-creation-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .data-product-editor :deep(.domains-hero) {
    align-items: start;
  }
  .data-product-editor :deep(.domains-hero__actions) {
    flex-wrap: wrap;
    justify-content: flex-start;
  }
  .data-product-editor__columns {
    grid-template-columns: minmax(0, 1fr);
  }
  .data-product-editor__features ul {
    grid-template-columns: minmax(0, 1fr);
  }

  .data-product-icon {
    width: 64px;
    height: 64px;
    flex-basis: 64px;
    border-radius: var(--radius-md);
  }
  .data-product-icon :deep(.icon) {
    width: 30px;
    height: 30px;
  }
  .data-product-card {
    padding: var(--space-4);
  }
}
</style>

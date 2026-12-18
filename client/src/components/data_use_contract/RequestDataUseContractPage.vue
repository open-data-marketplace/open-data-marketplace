<script setup lang="ts">
import { usePageHistory } from '../../composables/usePageHistory';
import {
  computed,
  defineAsyncComponent,
  nextTick,
  onBeforeUnmount,
  reactive,
  ref,
  shallowRef,
  watch,
} from 'vue';
import { BookOpen, FileText, Shield, Target, X } from '@lucide/vue';
import {
  getAccessRequest,
  saveAccessRequest,
  submitAccessRequest,
} from '../../services/accessRequests';
import type { AccessRequestResult } from '../../services/generated/access_request_result';
import { getEffectiveCapabilities } from '../../services/authorization';
import type { User } from '../../services/auth';
import { getDataProduct, queryDataProducts, type DataProduct } from '../../services/dataProducts';
import {
  getUseCase,
  listUseCases,
  type UseCase,
  type UseCaseDetailResponse,
} from '../../services/useCases';
import { listDomains, type Domain } from '../../services/domains';
import {
  listUseCaseActivities,
  type UseCaseActivityResponse,
} from '../../services/useCaseActivities';
import {
  createDataUseContract,
  previewDataUseContractScope,
  type DataUseContractCreate,
} from '../../services/dataUseContracts';
import { revisionError, type AccessPolicyDocumentInput } from '../../services/ducRevisions';
import type { RequestScopePreview } from '../../services/generated/request_scope_preview';
import OwnerScopeReview from './OwnerScopeReview.vue';
import DataUseContractDetailPage from './DataUseContractDetailPage.vue';
import AppSelect from '../shared/AppSelect.vue';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import MarketplacePage from '../shared/MarketplacePage.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';

const pageHistory = usePageHistory();
// Load review guidance when the requester reaches the scope review.
const DataMinimizationBanner = defineAsyncComponent(() => import('./DataMinimizationBanner.vue'));

const props = defineProps<{ currentUser: User; routeQuery: string }>();
const emit = defineEmits<{ navigate: [route: string] }>();
const products = ref<DataProduct[]>([]);
const domains = ref<Domain[]>([]);
const cases = ref<UseCase[]>([]);
const selectedCase = ref<UseCase | null>(null);
const activityId = ref<number | null>(null);
const activities = ref<UseCaseActivityResponse[]>([]);
const activitiesLoading = ref(false);
const activityError = ref('');
const activityReload = ref(0);
// Load the shared Activity form only when the requester opens it.
const UseCaseActivityDialog = defineAsyncComponent(
  () => import('../use_case/UseCaseActivityDialog.vue'),
);
const activityCreationCase = shallowRef<UseCaseDetailResponse>();
const activityDialogOpen = ref(false);

const addActivityButton = ref<HTMLButtonElement>();

async function closeActivityDialog() {
  // Returning focus to the trigger lets requesters resume after cancelling.
  activityDialogOpen.value = false;
  await nextTick();
  addActivityButton.value?.focus();
}

async function activityCreated(activity: UseCaseActivityResponse) {
  // Continue the request with the saved Activity and keep the form selections intact.
  activityDialogOpen.value = false;
  activities.value.push(activity);
  activityId.value = activity.id;
  await nextTick();
  document.getElementById('duc-activity')?.focus();
}
const activityOptions = computed(() =>
  activities.value.map((activity) => ({
    value: activity.id,
    label: activity.name,
    description: activity.description,
  })),
);
const selectedActivity = computed(() =>
  activities.value.find((activity) => activity.id === activityId.value),
);
const selectedProducts = ref<DataProduct[]>([]);
const useCaseSearch = ref('');
const search = ref('');
const domainId = ref<number | null>(null);
const format = ref<'structured' | 'unstructured' | null>(null);
const isUnstructured = (product: DataProduct) => product.data_format === 'unstructured';
const savedDraft = ref<AccessRequestResult>();
const savingDraft = ref(false);
const draftNotice = ref('');
let savedActivityId: number | undefined;
const casePage = ref(0);
const caseTotal = ref(0);
const casesLoading = ref(false);
const caseError = ref('');
const loading = ref(true);
const loadError = ref('');
const submitError = ref('');
const submitting = ref(false);
const reviewing = ref(false);
const preparingReview = ref(false);
const review = ref<RequestScopePreview | null>(null);
const scopePolicies = ref<AccessPolicyDocumentInput | null>(null);
let reviewController: AbortController | undefined;
let reviewedRequest = '';
let submissionPayload = '';
let submissionKey: string | undefined;
const includedBundles = computed(() =>
  (scopePolicies.value?.bundles ?? []).filter((row) => row.action === 'include'),
);
const excludedBundles = computed(() =>
  (scopePolicies.value?.bundles ?? []).filter((row) => row.action === 'exclude'),
);
const includedColumns = computed(() => {
  // A table exclusion overrides its individual column decisions in the request summary.
  const excluded = new Set(
    (scopePolicies.value?.tables ?? [])
      .filter((table) => table.action === 'exclude')
      .map((table) => `${table.data_product_id}:${table.table_asset_id}`),
  );
  return (scopePolicies.value?.columns ?? []).filter(
    (column) =>
      column.action !== 'exclude' &&
      !excluded.has(`${column.data_product_id}:${column.table_asset_id}`),
  );
});
const includedTables = computed(
  () =>
    new Set(
      includedColumns.value.map((column) => `${column.data_product_id}:${column.table_asset_id}`),
    ).size,
);
const requestRisk = computed(() => {
  // Derive the preview from the same classified output and approved full-redaction policy as submission.
  const classifications = new Map(
    review.value?.bindings.flatMap((table) =>
      (table.columns ?? []).map(
        (column) =>
          [
            `${table.data_product_id}:${table.table_asset_id}:${column.column_asset_id}`,
            [
              column.classification_code,
              table.classification_code,
              review.value?.product_classifications?.[table.data_product_id],
            ].find((code) => code && code !== 'UNCLASSIFIED'),
          ] as const,
      ),
    ),
  );
  let unmasked = 0;
  let uncertain = 0;
  for (const column of includedColumns.value) {
    if (
      column.action === 'mask' &&
      column.masking_policy_id === 'redact' &&
      column.masking_policy_version === '1'
    )
      continue;
    const code = classifications.get(
      `${column.data_product_id}:${column.table_asset_id}:${column.column_asset_id}`,
    );
    if (code === 'CONFIDENTIAL' || code === 'HIGHLY_CONFIDENTIAL') {
      if (column.action === 'mask') uncertain++;
      else unmasked++;
    } else if (!code) {
      uncertain++;
    }
  }
  if (unmasked)
    return {
      level: 'High',
      unmasked,
      reason:
        unmasked === 1
          ? '1 confidential column remains unmasked.'
          : `${unmasked} confidential columns remain unmasked.`,
    };
  for (const decision of includedBundles.value) {
    const bundle = review.value?.bundles?.find(
      (row) =>
        row.data_product_id === decision.data_product_id &&
        row.bundle_asset_id === decision.bundle_asset_id,
    );
    const code = [
      bundle?.classification_code,
      review.value?.product_classifications?.[decision.data_product_id],
    ].find((code) => code && code !== 'UNCLASSIFIED');
    if (code === 'CONFIDENTIAL' || code === 'HIGHLY_CONFIDENTIAL')
      return { level: 'High', unmasked, reason: 'An included knowledge bundle is confidential.' };
    if (!code || code === 'INTERNAL') uncertain++;
  }
  if (uncertain || !includedColumns.value.length)
    return {
      level: 'Medium',
      unmasked,
      reason: uncertain
        ? 'Some included data requires sensitivity review.'
        : includedBundles.value.length
          ? 'Knowledge content is unassessed.'
          : 'Include data to assess its sensitivity.',
    };
  return { level: 'Low', unmasked, reason: 'No sensitive data remains unmasked.' };
});
const submissionNotice = ref<HTMLElement | null>(null);
const submissionTakingLonger = ref(false);
const submittedContractId = ref<number | null>(null);
const justSubmitted = ref(false);
const form = reactive({ purpose: '', justification: '', startDate: '', endDate: '' });
const errors = reactive<Record<string, string>>({});
let generation = 0;
let caseGeneration = 0;
let timer: ReturnType<typeof setTimeout> | undefined;
const domainName = (id: number) =>
  domains.value.find((domain) => domain.id === id)?.name ?? 'Domain unavailable';
const productPage = ref(0);
const productTotal = ref(0);
const productsLoading = ref(false);
const productError = ref('');
let productGeneration = 0;
let productTimer: ReturnType<typeof setTimeout> | undefined;
watch(submitting, (pending, _previous, onCleanup) => {
  submissionTakingLonger.value = false;
  if (!pending) return;
  // Keep long contract preparation visible without inventing server-side progress.
  const slowTimer = setTimeout(() => {
    submissionTakingLonger.value = true;
  }, 10000);
  onCleanup(() => clearTimeout(slowTimer));
  void nextTick(() => submissionNotice.value?.focus());
});
async function loadProducts() {
  // Keep selection independent of the bounded product results shown on this page.
  const current = ++productGeneration;
  productsLoading.value = true;
  productError.value = '';
  try {
    const result = await queryDataProducts({
      search: search.value,
      nameDefinitionOnly: true,
      ...(format.value ? { dataFormat: format.value } : {}),
      forConsumption: true,
      domainIds: domainId.value === null ? [] : [String(domainId.value)],
      offset: productPage.value * 6,
      limit: 6,
    });
    if (current !== productGeneration) return;
    products.value = result.items;
    productTotal.value = result.total;
  } catch (caught) {
    if (current === productGeneration)
      productError.value =
        caught instanceof Error ? caught.message : 'Products could not be loaded.';
  } finally {
    if (current === productGeneration) productsLoading.value = false;
  }
}
watch([search, domainId, format], () => {
  // Invalidate old product choices immediately while the next search is debounced.
  productGeneration++;
  clearTimeout(productTimer);
  productPage.value = 0;
  if (!loading.value) {
    productsLoading.value = true;
    productTimer = setTimeout(() => void loadProducts(), 250);
  }
});
function changeProductPage(value: number) {
  // Paging changes the visible choices without losing selections on other pages.
  productPage.value = value;
  void loadProducts();
}
watch(
  [() => selectedCase.value?.id, activityReload],
  async ([useCaseId], _previous, onCleanup) => {
    // Changing the Use Case invalidates its Activity selection and any in-flight response.
    activityId.value = null;
    activities.value = [];
    activityCreationCase.value = undefined;
    activityDialogOpen.value = false;
    activityError.value = '';
    delete errors.useCase;
    delete errors.activity;
    activitiesLoading.value = !!useCaseId;
    if (!useCaseId) return;
    const controller = new AbortController();
    onCleanup(() => controller.abort());
    try {
      const result = await listUseCaseActivities(useCaseId, controller.signal);
      if (controller.signal.aborted) return;
      activities.value = result;
      if (savedActivityId && result.some((activity) => activity.id === savedActivityId)) {
        activityId.value = savedActivityId;
        savedActivityId = undefined;
      }
      if (!result.length) {
        // Keep Activity creation subject to the same Use Case edit permission as the Activities tab.
        const capability = await getEffectiveCapabilities('use_case', {
          resourceId: useCaseId,
        }).catch(() => null);
        if (controller.signal.aborted || capability?.edit !== true) return;
        const detail = await getUseCase(useCaseId).catch(() => undefined);
        if (!controller.signal.aborted) activityCreationCase.value = detail;
      }
    } catch (caught) {
      if (!controller.signal.aborted) activityError.value = message(caught);
    } finally {
      if (!controller.signal.aborted) activitiesLoading.value = false;
    }
  },
  { flush: 'sync' },
);
watch(activityId, () => {
  delete errors.activity;
});
watch(selectedProducts, () => {
  delete errors.products;
});
watch(
  () => form.purpose,
  () => {
    delete errors.purpose;
  },
);
watch(
  () => form.justification,
  () => {
    delete errors.justification;
  },
);
watch(
  () => [form.startDate, form.endDate],
  () => {
    delete errors.startDate;
    delete errors.endDate;
  },
);
const caseOptions = computed(() =>
  cases.value.map((item) => ({
    value: item.id,
    label: item.name,
    description: `${domainName(item.domain_id)} · ${item.description}`,
  })),
);
const caseId = computed({
  get: () => selectedCase.value?.id ?? null,
  set: (id: number | null) => {
    selectedCase.value = cases.value.find((item) => item.id === id) ?? null;
  },
});
const message = (error: unknown) =>
  error instanceof Error ? error.message : 'Unable to load request information.';

async function loadCases() {
  const current = ++caseGeneration;
  casesLoading.value = true;
  caseError.value = '';
  try {
    const page = await listUseCases({
      search: useCaseSearch.value,
      sort: 'name-asc',
      offset: casePage.value * 20,
      limit: 20,
    });
    if (current !== caseGeneration) return;
    cases.value = page.items;
    caseTotal.value = page.total;
  } catch (error) {
    if (current === caseGeneration) caseError.value = message(error);
  } finally {
    if (current === caseGeneration) casesLoading.value = false;
  }
}
watch(useCaseSearch, () => {
  clearTimeout(timer);
  caseGeneration++;
  casesLoading.value = true;
  caseError.value = '';
  if (casePage.value !== 0) casePage.value = 0;
  else if (!loading.value) timer = setTimeout(loadCases, 250);
});
watch(casePage, () => {
  if (!loading.value) void loadCases();
});

function routeId(params: URLSearchParams, name: string) {
  const value = params.get(name);
  if (value === null) return null;
  if (!/^[1-9]\d*$/.test(value) || !Number.isSafeInteger(Number(value)))
    throw new Error(`Invalid ${name} in request link.`);
  return Number(value);
}
async function load() {
  const current = ++generation;
  reviewController?.abort();
  reviewing.value = false;
  preparingReview.value = false;
  review.value = null;
  scopePolicies.value = null;
  reviewedRequest = '';
  submissionPayload = '';
  submissionKey = undefined;
  caseGeneration++;
  productGeneration++;
  clearTimeout(productTimer);
  clearTimeout(timer);
  loading.value = true;
  loadError.value = '';
  submitError.value = '';
  submitting.value = false;
  Object.assign(form, { purpose: '', justification: '', startDate: '', endDate: '' });
  useCaseSearch.value = '';
  search.value = '';
  domainId.value = null;
  format.value = null;
  savedDraft.value = undefined;
  draftNotice.value = '';
  savedActivityId = undefined;
  productPage.value = 0;
  casePage.value = 0;
  selectedCase.value = null;
  selectedProducts.value = [];
  submittedContractId.value = null;
  justSubmitted.value = false;
  Object.keys(errors).forEach((key) => delete errors[key]);
  try {
    const params = new URLSearchParams(props.routeQuery);
    submittedContractId.value = routeId(params, 'contractId');
    if (submittedContractId.value) return;
    const draftId = routeId(params, 'draftId');
    if (draftId) {
      const draft = await getAccessRequest(draftId);
      if (current !== generation) return;
      if (draft.contract_id) {
        submittedContractId.value = draft.contract_id;
        return;
      }
      const [directory, useCase, selections] = await Promise.all([
        listDomains(),
        getUseCase(draft.summary.use_case_id),
        Promise.all(draft.information.data_product_ids.map(getDataProduct)),
      ]);
      if (current !== generation) return;
      domains.value = directory;
      selectedProducts.value = selections;
      savedDraft.value = draft;
      savedActivityId = draft.information.use_case_activity_id;
      selectedCase.value = useCase;
      Object.assign(form, {
        purpose: draft.information.purpose,
        justification: draft.information.justification,
        startDate: draft.information.start_date,
        endDate: draft.information.end_date ?? '',
      });
      if (draft.scope_preview && draft.information.reviewed_scope) {
        review.value = draft.scope_preview;
        scopePolicies.value = draft.information.reviewed_scope.policies;
        reviewedRequest = JSON.stringify(requestData(draft.information.use_case_activity_id));
        reviewing.value = true;
      }
      await Promise.all([loadCases(), loadProducts()]);
      return;
    }
    const productId = routeId(params, 'dataProductId');
    const useCaseId = routeId(params, 'useCaseId');
    const [directory, initialProduct, initialCase] = await Promise.all([
      listDomains(),
      productId ? getDataProduct(productId) : Promise.resolve(null),
      useCaseId ? getUseCase(useCaseId) : Promise.resolve(null),
    ]);
    if (current !== generation) return;
    domains.value = directory;
    selectedProducts.value = initialProduct ? [initialProduct] : [];
    selectedCase.value = initialCase;
    await Promise.all([loadCases(), loadProducts()]);
  } catch (error) {
    if (current === generation) loadError.value = message(error);
  } finally {
    if (current === generation) loading.value = false;
  }
}
watch(() => props.routeQuery, load, { immediate: true });
onBeforeUnmount(() => {
  reviewController?.abort();
  generation++;
  caseGeneration++;
  productGeneration++;
  clearTimeout(productTimer);
  clearTimeout(timer);
});
function toggleProduct(product: DataProduct) {
  selectedProducts.value = selectedProducts.value.some((item) => item.id === product.id)
    ? selectedProducts.value.filter((item) => item.id !== product.id)
    : [...selectedProducts.value, product];
}
function cancel() {
  const params = new URLSearchParams(props.routeQuery);
  if (params.has('dataProductId')) emit('navigate', `products/${params.get('dataProductId')}`);
  else if (params.has('useCaseId')) emit('navigate', `use-cases/${params.get('useCaseId')}`);
  else emit('navigate', 'discover');
}
function requestData(activityId: number): DataUseContractCreate {
  // The same selection is sent to the read-only preview and to final submission.
  return {
    use_case_activity_id: activityId,
    data_product_ids: selectedProducts.value.map((product) => product.id),
    purpose: form.purpose.trim(),
    justification: form.justification.trim(),
    start_date: form.startDate,
    end_date: form.endDate || null,
  };
}

async function continueRequest() {
  // Validate the first step before fetching the complete projection for every selected Product.
  Object.keys(errors).forEach((key) => delete errors[key]);
  if (!selectedCase.value) errors.useCase = 'Select one use case.';
  if (selectedCase.value && !selectedActivity.value)
    errors.activity = 'Select one Use Case Activity.';
  if (!selectedProducts.value.length) errors.products = 'Select at least one data product.';
  if (!form.purpose.trim()) errors.purpose = 'Describe how the data will be used.';
  if (!form.justification.trim()) errors.justification = 'Explain why the data is needed.';
  if (!form.startDate) errors.startDate = 'Choose a start date.';
  if (form.endDate && form.startDate && form.endDate < form.startDate)
    errors.endDate = 'End date must not be before start date.';
  const activity = selectedActivity.value;
  if (Object.keys(errors).length || !activity) {
    await nextTick();
    document.querySelector<HTMLElement>('.duc-request [aria-invalid="true"]')?.focus();
    return;
  }

  preparingReview.value = true;
  submitError.value = '';
  const data = requestData(activity.id);
  const payload = JSON.stringify(data);
  const controller = new AbortController();
  reviewController = controller;
  try {
    const result = await previewDataUseContractScope(data, controller.signal);
    if (controller.signal.aborted) return;
    // Keep draft decisions when returning from selection and the reviewed inputs still match.
    if (review.value?.fingerprint !== result.fingerprint || reviewedRequest !== payload) {
      // Retain a bundle choice only while its exact selected release and asset are still present.
      const prior = scopePolicies.value?.bundles ?? [];
      const previousBindings = review.value?.bundles ?? [];
      const bundles = result.policies.bundles?.map((decision) => {
        const previous = previousBindings.find(
          (binding) =>
            binding.data_product_id === decision.data_product_id &&
            binding.bundle_asset_id === decision.bundle_asset_id,
        );
        const sameRelease = result.bundles?.some(
          (binding) =>
            binding.data_product_id === decision.data_product_id &&
            binding.bundle_asset_id === decision.bundle_asset_id &&
            binding.release_id === previous?.release_id,
        );
        return sameRelease
          ? (prior.find(
              (item) =>
                item.data_product_id === decision.data_product_id &&
                item.bundle_asset_id === decision.bundle_asset_id,
            ) ?? decision)
          : decision;
      });
      scopePolicies.value = bundles ? { ...result.policies, bundles } : result.policies;
    }
    review.value = result;
    reviewedRequest = payload;
    reviewing.value = true;
    await focusStep();
  } catch (error) {
    if (!controller.signal.aborted)
      submitError.value = revisionError(error, 'Could not load the requested data.');
  } finally {
    if (!controller.signal.aborted) preparingReview.value = false;
  }
}

async function focusStep() {
  // Announce the step change for keyboard and screen-reader users.
  await nextTick();
  const title = document.getElementById('duc-request-title');
  title?.setAttribute('tabindex', '-1');
  title?.focus();
  window.scrollTo({ top: 0 });
}

function backToSelection() {
  // Retain both the selection form and the last reviewed draft while navigating between steps.
  reviewing.value = false;
  submitError.value = '';
  void focusStep();
}

function updateScope(productId: number, policies: AccessPolicyDocumentInput) {
  // Each shared editor owns one Product; merge only its decisions into the complete request.
  const previous = scopePolicies.value;
  if (!previous) return;
  scopePolicies.value = {
    ...previous,
    columns: [
      ...(previous.columns ?? []).filter((row) => row.data_product_id !== productId),
      ...(policies.columns ?? []).filter((row) => row.data_product_id === productId),
    ],
    tables: [
      ...(previous.tables ?? []).filter((row) => row.data_product_id !== productId),
      ...(policies.tables ?? []).filter((row) => row.data_product_id === productId),
    ],
    ...(previous.bundles?.length
      ? {
          bundles: [
            ...previous.bundles.filter((row) => row.data_product_id !== productId),
            ...(policies.bundles ?? []).filter((row) => row.data_product_id === productId),
          ],
        }
      : {}),
    row_filters: [
      ...(previous.row_filters ?? []).filter((row) => row.data_product_id !== productId),
      ...(policies.row_filters ?? []).filter((row) => row.data_product_id === productId),
    ],
  };
}

async function saveDraft() {
  // Saving does not submit or require an effective allowlist; a draft can be reopened and narrowed.
  if (!review.value || !scopePolicies.value || !selectedActivity.value || savingDraft.value) return;
  const current = generation;
  savingDraft.value = true;
  submitError.value = '';
  try {
    const draft = await saveAccessRequest(
      {
        ...requestData(selectedActivity.value.id),
        reviewed_scope: { fingerprint: review.value.fingerprint, policies: scopePolicies.value },
      },
      savedDraft.value,
    );
    if (current !== generation) return;
    savedDraft.value = draft;
    pageHistory.replace(`#data-use-contracts/request?draftId=${draft.id}`);
    draftNotice.value = 'Draft saved.';
  } catch (error) {
    submitError.value = revisionError(error, 'Could not save your draft.');
  } finally {
    savingDraft.value = false;
  }
}

async function submit() {
  // Only the review step can submit, and retries of an unchanged draft use the same request key.
  if (submitting.value || preparingReview.value || savingDraft.value || submittedContractId.value)
    return;
  if (!reviewing.value) return continueRequest();
  const activity = selectedActivity.value;
  if (!activity || !review.value || !scopePolicies.value) return;
  if (
    selectedProducts.value.some(
      (product) =>
        isUnstructured(product) &&
        !includedBundles.value.some((bundle) => bundle.data_product_id === product.id),
    )
  ) {
    submitError.value =
      'Include at least one knowledge bundle or remove this data product from your request.';
    return;
  }
  if (
    selectedProducts.value.some(
      (product) =>
        !isUnstructured(product) &&
        !includedColumns.value.some((column) => column.data_product_id === product.id),
    )
  ) {
    submitError.value =
      'Keep at least one output column for each Data Product, or go back and remove that Product.';
    return;
  }
  const data = {
    ...requestData(activity.id),
    reviewed_scope: { fingerprint: review.value.fingerprint, policies: scopePolicies.value },
  };
  const payload = JSON.stringify(data);
  if (submissionPayload !== payload) {
    submissionPayload = payload;
    submissionKey = crypto.randomUUID();
  }
  submitting.value = true;
  submitError.value = '';
  const current = generation;
  try {
    let contractId: number;
    if (savedDraft.value) {
      const draft = await saveAccessRequest(data, savedDraft.value);
      savedDraft.value = draft;
      const submitted = await submitAccessRequest(draft);
      if (!submitted.contract_id) throw new Error('The saved request has no contract receipt.');
      contractId = submitted.contract_id;
    } else {
      contractId = (await createDataUseContract(data, submissionKey)).id;
    }
    if (current !== generation) return;
    justSubmitted.value = true;
    submittedContractId.value = contractId;
    pageHistory.replace(`#data-use-contracts/request?contractId=${contractId}`);
  } catch (error) {
    if (current === generation)
      submitError.value = revisionError(error, 'Could not submit the request.');
  } finally {
    if (current === generation) submitting.value = false;
  }
}
</script>

<template>
  <DataUseContractDetailPage
    v-if="submittedContractId"
    :key="submittedContractId"
    :contract-id="submittedContractId"
    :current-user="currentUser"
    :just-submitted="justSubmitted"
    @navigate="emit('navigate', $event)"
  />
  <MarketplacePage
    v-else
    class="duc-request"
    hero-family="use-case"
    :title="reviewing ? 'Review requested data' : 'Request data use contract'"
    title-id="duc-request-title"
    :description="
      reviewing
        ? undefined
        : 'Request access to one or more Data Products for a specific Use Case Activity. Each Data Product Owner must approve the requested usage.'
    "
    :breadcrumbs="[
      { label: 'Home', href: '#discover' },
      { label: 'My requests', href: '#requests' },
      { label: 'Request new contract' },
    ]"
  >
    <template #leading>
      <!-- Keep the contract symbol in the request workflow's amber header palette. -->
      <EntityIcon
        class="entity-hero-icon"
        style="color: var(--entity-accent-color)"
        entity-type="data_use_contract"
        size="xl"
        variant="soft"
      />
    </template>
    <template #default>
      <p v-if="loading" role="status">Loading request information…</p>
      <div v-else-if="loadError" class="glossary-edit-card">
        <p role="alert">
          {{ loadError }}
        </p>
        <button class="button button-secondary" @click="load">Retry</button>
      </div>
      <div v-else class="duc-layout">
        <DataMinimizationBanner
          v-if="reviewing"
          :bundles="selectedProducts.some(isUnstructured)"
          :structured="selectedProducts.some((product) => !isUnstructured(product))"
        />
        <form class="duc-form" novalidate @submit.prevent="submit">
          <fieldset
            v-show="!reviewing"
            :disabled="submitting || preparingReview || reviewing"
            :aria-busy="preparingReview"
          >
            <section class="glossary-edit-card" aria-labelledby="duc-use-case-title">
              <div class="duc-section-heading">
                <Target />
                <div>
                  <h2 id="duc-use-case-title">Use case</h2>
                  <p>Select a Use Case, then choose the Activity that needs the data.</p>
                </div>
              </div>
              <div v-if="selectedCase" class="duc-selected-case">
                <EntityIconBadge entity-type="use_case" size="medium" />
                <div>
                  <strong>{{ selectedCase.name }}</strong>
                  <p>{{ selectedCase.description }}</p>
                  <div class="duc-chips">
                    <MarketplaceStatusBadge
                      :label="domainName(selectedCase.domain_id)"
                    /><MarketplaceStatusBadge :label="selectedCase.status" /><MarketplaceStatusBadge
                      :label="selectedCase.type"
                    />
                  </div>
                </div>
                <button
                  class="icon-button"
                  type="button"
                  aria-label="Change use case"
                  @click="selectedCase = null"
                >
                  <X />
                </button>
              </div>
              <template v-else>
                <label class="duc-search-label" for="duc-case-search">Search use cases</label>
                <input
                  id="duc-case-search"
                  v-model="useCaseSearch"
                  class="glossary-form-control"
                  type="search"
                  placeholder="Search by name, description or domain…"
                />
                <p v-if="casesLoading" role="status">Searching use cases…</p>
                <p v-if="caseError" role="alert">
                  {{ caseError }}
                  <button type="button" class="text-link" @click="loadCases">Retry</button>
                </p>
                <AppSelect
                  v-if="!useCaseSearch.trim()"
                  id="duc-case"
                  v-model="caseId"
                  label="Use case"
                  :options="caseOptions"
                  placeholder="Select a use case"
                  :error="errors.useCase"
                  :disabled="submitting || casesLoading"
                  required
                />
                <template v-else>
                  <template v-if="!casesLoading && !caseError">
                    <ul
                      v-if="cases.length"
                      class="duc-case-results"
                      aria-label="Matching use cases"
                    >
                      <li v-for="item in cases" :key="item.id">
                        <button
                          type="button"
                          class="duc-case-option"
                          :disabled="submitting"
                          @click="selectedCase = item"
                        >
                          <strong>{{ item.name }}</strong>
                          <span>{{ domainName(item.domain_id) }} · {{ item.description }}</span>
                        </button>
                      </li>
                    </ul>
                    <p v-else role="status">No use cases match your search.</p>
                  </template>
                  <p v-if="errors.useCase" role="alert">{{ errors.useCase }}</p>
                </template>
                <div v-if="caseTotal > 20" class="duc-pagination">
                  <button
                    type="button"
                    class="text-link"
                    :disabled="casePage === 0 || casesLoading"
                    @click="casePage--"
                  >
                    Previous use cases</button
                  ><span>{{ casePage + 1 }} / {{ Math.ceil(caseTotal / 20) }}</span
                  ><button
                    type="button"
                    class="text-link"
                    :disabled="(casePage + 1) * 20 >= caseTotal || casesLoading"
                    @click="casePage++"
                  >
                    More use cases
                  </button>
                </div>
              </template>
              <div v-if="selectedCase" class="duc-activity-picker">
                <p v-if="activitiesLoading" role="status">Loading activities…</p>
                <p v-else-if="activityError" role="alert">
                  {{ activityError }}
                  <button type="button" class="text-link" @click="activityReload++">Retry</button>
                </p>
                <AppSelect
                  id="duc-activity"
                  v-model="activityId"
                  label="Use Case Activity"
                  :options="activityOptions"
                  placeholder="Select an activity"
                  :disabled="submitting || activitiesLoading || !activities.length"
                  :error="errors.activity"
                  required
                />
                <template v-if="!activitiesLoading && !activityError && !activities.length">
                  <p>
                    This Use Case has no activities.
                    <a
                      v-if="!activityCreationCase"
                      :href="`#use-cases/${selectedCase.id}?tab=activities`"
                    >
                      View its Activities tab
                    </a>
                  </p>
                  <button
                    v-if="activityCreationCase"
                    ref="addActivityButton"
                    type="button"
                    class="button button-secondary duc-add-activity"
                    @click="activityDialogOpen = true"
                  >
                    Add activity
                  </button>
                </template>
              </div>
            </section>
            <section class="glossary-edit-card" aria-labelledby="duc-products-title">
              <div class="duc-section-heading">
                <EntityIcon entity-type="data_product" size="lg" />
                <div>
                  <h2 id="duc-products-title">Data products</h2>
                  <p>Select one or more data products required by this activity.</p>
                </div>
              </div>
              <div class="duc-toolbar">
                <div>
                  <label class="sr-only" for="duc-product-search">Search data products</label
                  ><input
                    id="duc-product-search"
                    v-model="search"
                    class="glossary-form-control"
                    type="search"
                    placeholder="Search by name or definition…"
                  />
                </div>
                <AppSelect
                  id="duc-domain"
                  mode="tree"
                  v-model="domainId"
                  label="Domain"
                  label-hidden
                  :disabled="submitting"
                  :options="[
                    { value: null, label: 'All domains' },
                    ...domains.map((domain) => ({
                      value: domain.id,
                      label: domain.name,
                      parentValue: domain.parent_domain_id,
                    })),
                  ]"
                />
                <AppSelect
                  id="duc-format"
                  v-model="format"
                  label="Data format"
                  label-hidden
                  :options="[
                    { value: null, label: 'All formats' },
                    { value: 'structured', label: 'Structured' },
                    { value: 'unstructured', label: 'Unstructured' },
                  ]"
                />
              </div>
              <div
                class="duc-table-wrap"
                role="group"
                aria-label="Data product selection"
                tabindex="-1"
                :aria-invalid="!!errors.products"
                :aria-describedby="errors.products ? 'duc-products-error' : undefined"
              >
                <table class="duc-table">
                  <thead>
                    <tr>
                      <th scope="col">
                        <span class="sr-only">Select</span>
                      </th>
                      <th scope="col">Name</th>
                      <th scope="col">Domain</th>
                      <th scope="col">Type</th>
                      <th scope="col">Format</th>
                      <th scope="col">Update frequency</th>
                      <th scope="col">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr
                      v-for="product in productsLoading || productError ? [] : products"
                      :key="product.id"
                      :class="{
                        'is-selected': selectedProducts.some((item) => item.id === product.id),
                      }"
                    >
                      <td>
                        <input
                          type="checkbox"
                          :aria-label="`Select ${product.name}`"
                          :checked="selectedProducts.some((item) => item.id === product.id)"
                          :aria-invalid="!!errors.products"
                          :aria-describedby="errors.products ? 'duc-products-error' : undefined"
                          @change="toggleProduct(product)"
                        />
                      </td>
                      <td>
                        <div class="duc-product-name">
                          <BookOpen v-if="isUnstructured(product)" aria-hidden="true" />
                          <EntityIconBadge v-else entity-type="data_product" size="small" />
                          <div>
                            <strong>{{ product.name }}</strong>
                            <p>{{ product.definition }}</p>
                          </div>
                        </div>
                      </td>
                      <td>{{ domainName(product.domain_id) }}</td>
                      <td>{{ product.type }}</td>
                      <td>{{ isUnstructured(product) ? 'Unstructured' : 'Structured' }}</td>
                      <td>{{ product.update_frequency }}</td>
                      <td>
                        <MarketplaceStatusBadge
                          :label="product.status"
                          :tone="product.status === 'published' ? 'success' : 'neutral'"
                        />
                      </td>
                    </tr>
                  </tbody>
                </table>
                <p v-if="!products.length && !productsLoading && !productError" class="duc-empty">
                  No data products match your search.
                </p>
              </div>
              <p v-if="productsLoading" role="status">Loading data products...</p>
              <p v-if="productError" class="duc-error" role="alert">
                {{ productError }}
                <button type="button" class="text-link" @click="loadProducts">
                  Retry products
                </button>
              </p>
              <p v-if="errors.products" id="duc-products-error" class="duc-error" role="alert">
                {{ errors.products }}
              </p>
              <div v-if="productTotal > 6" class="duc-pagination">
                <button
                  class="text-link"
                  type="button"
                  :disabled="productsLoading || productPage === 0"
                  @click="changeProductPage(productPage - 1)"
                >
                  Previous products</button
                ><span>{{ productPage + 1 }} / {{ Math.ceil(productTotal / 6) }}</span
                ><button
                  class="text-link"
                  type="button"
                  :disabled="productsLoading || (productPage + 1) * 6 >= productTotal"
                  @click="changeProductPage(productPage + 1)"
                >
                  More products
                </button>
              </div>
            </section>
            <section class="glossary-edit-card" aria-labelledby="duc-purpose-title">
              <div class="duc-section-heading">
                <FileText />
                <div>
                  <h2 id="duc-purpose-title">Purpose and justification</h2>
                  <p>Explain why you need the data and how it will be used.</p>
                </div>
              </div>
              <div class="glossary-form-grid">
                <div
                  v-for="field in ['purpose', 'justification'] as const"
                  :key="field"
                  class="glossary-form-field"
                >
                  <label :for="`duc-${field}`"
                    >{{ field === 'purpose' ? 'Purpose' : 'Justification' }}
                    <span aria-hidden="true">*</span></label
                  >
                  <textarea
                    :id="`duc-${field}`"
                    v-model="form[field]"
                    class="glossary-form-control glossary-form-control--textarea"
                    required
                    :placeholder="
                      field === 'purpose'
                        ? 'Describe how these data products will be used by the selected use case…'
                        : 'Explain the business value, expected outcome or reason for needing the data…'
                    "
                    :aria-invalid="!!errors[field]"
                    :aria-describedby="errors[field] ? `duc-${field}-error` : undefined"
                  />
                  <p v-if="errors[field]" :id="`duc-${field}-error`" class="duc-error" role="alert">
                    {{ errors[field] }}
                  </p>
                </div>
                <div class="glossary-form-field">
                  <label for="duc-start">Planned start date <span aria-hidden="true">*</span></label
                  ><input
                    id="duc-start"
                    v-model="form.startDate"
                    class="glossary-form-control"
                    type="date"
                    required
                    :aria-invalid="!!errors.startDate"
                    :aria-describedby="errors.startDate ? 'duc-start-error' : undefined"
                  />
                  <p v-if="errors.startDate" id="duc-start-error" class="duc-error" role="alert">
                    {{ errors.startDate }}
                  </p>
                </div>
                <div class="glossary-form-field">
                  <label for="duc-end">Planned end date (optional)</label
                  ><input
                    id="duc-end"
                    v-model="form.endDate"
                    class="glossary-form-control"
                    type="date"
                    :min="form.startDate || undefined"
                    :aria-invalid="!!errors.endDate"
                    :aria-describedby="errors.endDate ? 'duc-end-error' : undefined"
                  />
                  <p v-if="errors.endDate" id="duc-end-error" class="duc-error" role="alert">
                    {{ errors.endDate }}
                  </p>
                </div>
              </div>
            </section>
          </fieldset>
          <template v-if="reviewing && review && scopePolicies">
            <section
              v-for="product in selectedProducts"
              :key="product.id"
              class="glossary-edit-card"
            >
              <header class="duc-section-heading">
                <BookOpen v-if="isUnstructured(product)" aria-hidden="true" />
                <EntityIcon v-else entity-type="data_product" size="lg" />
                <div>
                  <h2>{{ product.name }}</h2>
                  <p v-if="isUnstructured(product)">
                    Unstructured · Review the knowledge bundles required for your activity.
                  </p>
                  <p v-else>Expand a table to review its columns and row filters.</p>
                </div>
              </header>
              <OwnerScopeReview
                :product-id="product.id"
                :request-scope="review"
                :request-policies="scopePolicies"
                :disabled="submitting"
                @scope-changed="updateScope(product.id, $event)"
              />
            </section>
          </template>
          <section
            v-if="submitting"
            ref="submissionNotice"
            class="duc-submission-notice duc-info"
            tabindex="-1"
            role="status"
            aria-live="polite"
            aria-atomic="true"
            aria-labelledby="duc-submission-title"
          >
            <FileText aria-hidden="true" />
            <div>
              <h2 id="duc-submission-title">Submitting your request</h2>
              <p>
                Preparing and saving the contract and requested data specifications for
                {{ selectedProducts.length }}
                {{ selectedProducts.length === 1 ? 'Data Product' : 'Data Products' }}. This can
                take a little while.
              </p>
              <progress aria-label="Submitting request" />
              <p v-if="submissionTakingLonger">
                Still waiting for the server to finish. Please keep this page open; you do not need
                to submit again.
              </p>
              <p v-else>Please keep this page open. We will confirm when your request is saved.</p>
            </div>
          </section>
          <p v-if="submitError" role="alert" class="duc-error">
            {{ submitError }}
          </p>
          <p v-if="draftNotice" role="status">
            {{ draftNotice }}
            <a v-if="savedDraft" :href="savedDraft.review_url" class="text-link"
              >Open saved review</a
            >
          </p>
          <div class="duc-actions">
            <button
              v-if="reviewing"
              type="button"
              class="button button-secondary"
              :disabled="savingDraft || submitting || preparingReview"
              @click="saveDraft"
            >
              {{ savingDraft ? 'Saving draft…' : 'Save draft' }}
            </button>
            <button
              type="button"
              class="button button-secondary"
              :disabled="submitting || preparingReview"
              @click="reviewing ? backToSelection() : cancel()"
            >
              {{ reviewing ? 'Back to selection' : 'Cancel' }}</button
            ><button
              type="submit"
              class="button button-primary"
              :disabled="submitting || preparingReview || savingDraft"
            >
              {{
                submitting
                  ? 'Submitting…'
                  : preparingReview
                    ? 'Loading requested data…'
                    : reviewing
                      ? 'Submit request for approval'
                      : 'Continue request'
              }}<MarketplaceIcon name="arrow" />
            </button>
          </div>
        </form>
        <aside class="duc-summary" aria-label="Request summary">
          <section class="glossary-edit-card">
            <div class="duc-section-heading">
              <FileText />
              <h2>Your request</h2>
            </div>
            <section
              v-if="reviewing && review"
              class="duc-risk"
              :data-level="requestRisk.level"
              aria-label="Request risk"
            >
              <div class="duc-risk__heading">
                <Shield aria-hidden="true" />
                <h3>Request risk</h3>
                <strong class="duc-risk__badge">{{ requestRisk.level }}</strong>
              </div>
              <div class="duc-risk__scale" aria-hidden="true">
                <span
                  v-for="level in ['Low', 'Medium', 'High']"
                  :key="level"
                  :class="{ 'duc-risk__active': requestRisk.level === level }"
                  >{{ level }}</span
                >
              </div>
              <p>Updates as you change the requested scope.</p>
              <strong role="status">{{ requestRisk.reason }}</strong>
            </section>
            <h3>Use case</h3>
            <div v-if="selectedCase" class="duc-summary-item">
              <EntityIconBadge entity-type="use_case" size="medium" />
              <div>
                <strong>{{ selectedCase.name }}</strong>
                <p>{{ selectedCase.description }}</p>
              </div>
            </div>
            <p v-else class="duc-empty">Choose a use case to give your request context.</p>
            <h3>Use Case Activity</h3>
            <p v-if="selectedActivity">{{ selectedActivity.name }}</p>
            <p v-else class="duc-empty">Choose the activity that needs data.</p>
            <h3>Selected data products ({{ selectedProducts.length }})</h3>
            <p v-if="!selectedProducts.length" class="duc-empty">
              Select the data products you need.
            </p>
            <div v-for="product in selectedProducts" :key="product.id" class="duc-summary-item">
              <EntityIconBadge entity-type="data_product" size="small" />
              <div>
                <strong>{{ product.name }}</strong>
                <p>{{ domainName(product.domain_id) }}</p>
              </div>
              <button
                v-if="!reviewing"
                type="button"
                class="icon-button"
                :disabled="submitting || preparingReview"
                :aria-label="`Remove ${product.name}`"
                @click="toggleProduct(product)"
              >
                <X />
              </button>
            </div>
            <dl
              v-if="reviewing && selectedProducts.some((product) => !isUnstructured(product))"
              class="duc-review-counts"
            >
              <div>
                <dt>Tables included</dt>
                <dd>{{ includedTables }}</dd>
              </div>
              <div>
                <dt>Columns included</dt>
                <dd>{{ includedColumns.length }}</dd>
              </div>
              <div>
                <dt>Unmasked confidential columns</dt>
                <dd>{{ requestRisk.unmasked }}</dd>
              </div>
            </dl>
            <dl v-if="reviewing && review?.bundles?.length" class="duc-review-counts">
              <div>
                <dt>Knowledge bundles requested</dt>
                <dd>{{ review.bundles.length }}</dd>
              </div>
              <div>
                <dt>Knowledge bundles included</dt>
                <dd>{{ includedBundles.length }}</dd>
              </div>
              <div>
                <dt>Knowledge bundles excluded</dt>
                <dd>{{ excludedBundles.length }}</dd>
              </div>
            </dl>
          </section>
        </aside>
      </div>
    </template>
  </MarketplacePage>
  <UseCaseActivityDialog
    v-if="activityDialogOpen && activityCreationCase"
    :use-case="activityCreationCase"
    :activities="activities"
    @close="closeActivityDialog"
    @saved="activityCreated"
  />
</template>

<style scoped>
@import '../shared/editor-form.css';
.duc-section-heading p,
.duc-selected-case p,
.duc-summary p,
.duc-info p,
.duc-product-name p {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  margin: var(--space-1) 0 0;
}
.duc-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(280px, 30%);
  gap: var(--space-4);
  align-items: start;
}
.duc-form,
.duc-form fieldset,
.duc-summary {
  display: grid;
  gap: var(--space-4);
  min-width: 0;
}
.duc-form fieldset {
  padding: 0;
  margin: 0;
  border: 0;
}
.duc-form .glossary-edit-card {
  padding: var(--space-4);
}
.duc-section-heading {
  display: flex;
  align-items: flex-start;
  gap: var(--space-4);
  margin-bottom: var(--space-4);
}
.duc-section-heading > svg,
.duc-info > svg {
  color: var(--link-color);
  flex-shrink: 0;
}
.duc-section-heading h2,
.duc-summary h2 {
  font-size: var(--font-size-body);
  margin: 0;
}
.duc-selected-case,
.duc-summary-item {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  min-width: 0;
}
.duc-selected-case {
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.duc-selected-case > div,
.duc-summary-item > div {
  min-width: 0;
  flex: 1;
  overflow-wrap: anywhere;
}
.duc-chips {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-top: var(--space-2);
}
.duc-search-label {
  display: block;
  margin-bottom: var(--space-2);
  font-size: var(--font-size-small);
}
#duc-case-search {
  margin-bottom: var(--space-3);
}
.duc-case-results {
  display: grid;
  gap: var(--space-2);
  padding: 0;
  margin: 0;
  list-style: none;
}
.duc-case-option {
  display: grid;
  gap: var(--space-1);
  width: 100%;
  padding: var(--space-3);
  text-align: left;
  white-space: normal;
  overflow-wrap: anywhere;
  background: var(--bg-surface);
  color: var(--fg-primary);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.duc-case-option span {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.duc-case-option:hover:not(:disabled) {
  background: var(--bg-subtle);
}
.duc-case-option:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.duc-toolbar {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 25%) minmax(0, 25%);
  gap: var(--space-3);
  margin-bottom: var(--space-3);
}
.duc-table-wrap {
  overflow: auto;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.duc-table {
  width: 100%;
  border-collapse: collapse;
  text-align: left;
  font-size: var(--font-size-caption);
}
.duc-table th {
  font-weight: var(--font-weight-semibold);
  background: var(--bg-canvas);
}
.duc-table th,
.duc-table td {
  padding: var(--space-1) var(--space-2);
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.duc-table tr:last-child td {
  border-bottom: 0;
}
.duc-table td {
  color: var(--fg-secondary);
}
.duc-table strong {
  color: var(--fg-primary);
}
.duc-table .is-selected {
  background: var(--bg-subtle);
}
.duc-table input {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  accent-color: var(--action-bg);
}
.duc-product-name {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  min-width: 180px;
}
.duc-product-name p {
  font-size: var(--font-size-caption);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.duc-info {
  display: flex;
  gap: var(--space-4);
  padding: var(--space-4);
  background: var(--bg-subtle);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
}
.duc-info h2 {
  color: var(--link-color);
  font-size: var(--font-size-small);
  margin: 0;
}
/* Keep contract preparation calm while preserving its focused status announcement. */
.duc-submission-notice {
  background: var(--status-success-bg);
}
.duc-submission-notice:focus {
  outline: none;
}
.duc-submission-notice:focus-visible {
  outline: var(--border-width) solid var(--status-success);
  outline-offset: var(--focus-offset);
}
.duc-submission-notice > svg,
.duc-submission-notice h2 {
  color: var(--status-success);
}
.duc-submission-notice > div {
  min-width: 0;
  flex: 1;
}
.duc-submission-notice progress {
  display: block;
  width: 100%;
  margin-top: var(--space-3);
  accent-color: var(--status-success);
}
.duc-risk {
  --risk-fg: var(--status-success);
  --risk-bg: var(--status-success-bg);
  display: grid;
  gap: var(--space-2);
  padding: var(--space-3);
  border: var(--border-width) solid color-mix(in srgb, var(--risk-fg) 48%, var(--bg-surface));
  border-radius: var(--radius-md);
  background: color-mix(in srgb, var(--risk-bg) 55%, var(--bg-surface));
  font-size: var(--font-size-small);
}
.duc-risk[data-level='Medium'] {
  --risk-fg: var(--status-warning);
  --risk-bg: var(--status-warning-bg);
}
.duc-risk[data-level='High'] {
  --risk-fg: var(--status-danger);
  --risk-bg: var(--status-danger-bg);
}
.duc-risk__heading {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.duc-risk__heading svg {
  width: var(--space-5);
  height: var(--space-5);
  color: var(--risk-fg);
}
.duc-risk__heading h3,
.duc-risk p {
  margin: 0;
}
.duc-risk__badge {
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-pill);
  color: var(--risk-fg);
  background: var(--risk-bg);
}
.duc-risk__scale {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: var(--space-1);
  font-size: var(--font-size-caption);
  text-align: center;
}
.duc-risk__scale span::before {
  display: block;
  height: var(--space-1);
  margin-bottom: var(--space-1);
  border-radius: var(--radius-pill);
  background: var(--border-default);
  content: '';
}
.duc-risk__scale .duc-risk__active {
  font-weight: var(--font-weight-semibold);
}
.duc-risk__scale .duc-risk__active::before {
  background: var(--risk-fg);
}
.duc-summary > section > h3 {
  font-size: var(--font-size-small);
  border-top: var(--border-width) solid var(--border-subtle);
  padding-top: var(--space-4);
  margin-block: var(--space-4);
}
.duc-summary-item {
  margin-block: var(--space-3);
  font-size: var(--font-size-small);
}
.duc-empty {
  padding-block: var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.duc-error {
  color: var(--status-danger);
  font-size: var(--font-size-small);
}
.duc-actions,
.duc-pagination {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-3);
}
.duc-actions {
  border-top: var(--border-width) solid var(--border-default);
  padding-top: var(--space-4);
}
.duc-pagination {
  font-size: var(--font-size-caption);
  margin-top: var(--space-3);
}
@media (max-width: 1100px) {
  .duc-layout {
    grid-template-columns: minmax(0, 1fr) 280px;
  }
  .duc-table th:nth-child(4),
  .duc-table td:nth-child(4),
  .duc-table th:nth-child(5),
  .duc-table td:nth-child(5) {
    display: none;
  }
}
@media (max-width: 800px) {
  .duc-layout {
    grid-template-columns: minmax(0, 1fr);
  }
  .duc-toolbar {
    grid-template-columns: minmax(0, 1fr);
  }
  .duc-table th:nth-child(3),
  .duc-table td:nth-child(3) {
    display: none;
  }
  .duc-product-name {
    min-width: 0;
  }
  .duc-table :deep(.entity-icon-badge) {
    display: none;
  }
}
.duc-activity-picker {
  display: grid;
  gap: var(--space-2);
  margin-top: var(--space-4);
}
.duc-add-activity {
  justify-self: start;
}
.duc-review-counts {
  display: grid;
  gap: var(--space-2);
  margin: var(--space-4) 0 0;
  padding-top: var(--space-4);
  border-top: var(--border-width) solid var(--border-default);
}
.duc-review-counts > div {
  display: flex;
  align-items: baseline;
  gap: var(--space-3);
}
.duc-review-counts dd {
  order: -1;
  min-width: var(--space-5);
  margin: 0;
  font-weight: var(--font-weight-semibold);
}
@media (width <= 560px) {
  .duc-table th:nth-child(4),
  .duc-table td:nth-child(4),
  .duc-table th:nth-child(6),
  .duc-table td:nth-child(6) {
    display: none;
  }
}
</style>

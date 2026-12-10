<script setup lang="ts">
import MarketplacePage from '../shared/MarketplacePage.vue';
import { lazyComponent } from '../shared/lazyComponent';
import { formatExactDateTime } from '../../utils/relativeDateTime';
import OwnerScopeReview from './OwnerScopeReview.vue';
import OdcsContractWorkspace from './OdcsContractWorkspace.vue';
import type { ApprovalScope } from '../../services/ducRevisions';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import MarketplaceDetailLayout from '../shared/MarketplaceDetailLayout.vue';
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { ApiError, type User } from '../../services/auth';
import {
  adminApproveDataUseContractProduct,
  approveDataUseContractProduct,
  getDataUseContract,
  type DataUseContractDetailResponse,
} from '../../services/dataUseContracts';
import { formatDate, userName } from '../use_case/useCasePresentation';
import EntityIcon from '../shared/EntityIcon.vue';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import AppBreadcrumb from '../shared/AppBreadcrumb.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import UserLink from '../shared/UserLink.vue';
import DescriptionPreview from '../shared/DescriptionPreview.vue';
import { dataUseContractStatusLabels, dataUseContractStatusTones } from './dataUseContractStatuses';
import {
  ArrowLeft,
  ArrowRight,
  CalendarDays,
  Check,
  CircleCheck,
  CircleX,
  Clock3,
  Ellipsis,
  FileText,
  History,
  Info,
  List,
  Network,
  Target,
  UserRound,
  X,
} from '@lucide/vue';

// Deployment controls load only for contracts with deployment state.
const ContractViewDeployment = lazyComponent(() => import('./ContractViewDeployment.vue'));

const props = defineProps<{
  contractId: number;
  currentUser: User;
  justSubmitted?: boolean;
  routeQuery?: string;
}>();
const emit = defineEmits<{ navigate: [route: string] }>();
type ContractSection = 'overview' | 'data-products' | 'data-contract' | 'revisions';
const activeSection = computed<ContractSection>(() => {
  // Canonical section links make the ODCS workspace and history directly addressable.
  const section = new URLSearchParams(props.routeQuery).get('section');
  return section === 'data-products' || section === 'data-contract' || section === 'revisions'
    ? section
    : 'overview';
});
const contract = ref<DataUseContractDetailResponse | null>(null);
const loading = ref(false);
const error = ref('');
const actionError = ref('');
const notice = ref('');
const heading = ref<HTMLElement | null>(null);
const approvalsHeading = ref<HTMLElement | null>(null);
const overviewSection = ref<HTMLElement | null>(null);
const scopeHeading = ref<HTMLElement | null>(null);
const productsSection = ref<HTMLElement | null>(null);
const expanded = ref<Record<'purpose' | 'justification', boolean>>({
  purpose: false,
  justification: false,
});
const approvalDialog = ref<HTMLDialogElement | null>(null);
const selectedApproval = ref<DataUseContractDetailResponse['data_products'][number] | null>(null);
const approvalReason = ref('');
const adminScope = ref<ApprovalScope | null>(null);
const adminReview = ref<InstanceType<typeof OwnerScopeReview> | null>(null);
let adminDecisionKey = crypto.randomUUID();
let lastApprovalIntent = '';
const approving = ref(false);
const approvalProgress = ref<HTMLElement | null>(null);
let generation = 0;

watch(approving, async (pending) => {
  // Bring the saving confirmation into view within the scrollable approval modal.
  if (!pending) return;
  await nextTick();
  approvalProgress.value?.focus();
});

const reference = computed(
  () => `DUC-${String(contract.value?.id ?? props.contractId).padStart(4, '0')}`,
);
const isAdmin = computed(() => props.currentUser.role === 'admin');
// Shared contract details return every reader to the discoverable catalogue.
const backRoute = computed(() => 'data-use-contracts');
const overallLabel = computed(() => {
  const status = contract.value?.status;
  return status === 'proposed' ? 'Proposed' : status ? dataUseContractStatusLabels[status] : '';
});
const contractPeriod = computed(() => {
  if (!contract.value) return '';
  const start = formatDate(contract.value.start_date);
  return contract.value.end_date
    ? `${start} – ${formatDate(contract.value.end_date)}`
    : `From ${start}`;
});
const approvalLabels = { pending: 'Pending', approved: 'Approved', rejected: 'Rejected' } as const;
const approvalTones = { pending: 'warning', approved: 'success', rejected: 'danger' } as const;
// Present the saved lifecycle and review counts without inferring implementation from approvals.
const approvalGuidance = computed(() => {
  switch (contract.value?.status) {
    case 'implemented':
      return { title: 'Contract implemented', text: 'The approved terms have been implemented.' };
    case 'approved':
      return {
        title: 'Contract approved',
        text: 'All required Data Product approvals are recorded.',
      };
    case 'rejected':
      return {
        title: 'Contract rejected',
        text: 'A Data Product rejection keeps the contract Rejected.',
      };
    default:
      return {
        title: 'Approval required',
        text: 'All required Data Product approvals must be approved before the contract can become Approved. A rejection keeps the contract Rejected.',
      };
  }
});
const expandedDecision = ref<number | null>(null);
const approvalIcons = { pending: Clock3, approved: CircleCheck, rejected: CircleX } as const;
const timestamp = formatExactDateTime;

function updateDeployment(saved: DataUseContractDetailResponse) {
  // A deployment refresh must not replace the result of a newer approval.
  if (
    contract.value?.id === saved.id &&
    (saved.current_revision_id ?? 0) >= (contract.value.current_revision_id ?? 0)
  )
    contract.value = saved;
}

async function load(scrollToLinkedSection = true): Promise<boolean> {
  const current = ++generation;
  loading.value = true;
  error.value = '';
  try {
    const saved = await getDataUseContract(props.contractId);
    if (current !== generation) return false;
    contract.value = saved;
    return true;
  } catch (cause) {
    if (current === generation)
      error.value = cause instanceof Error ? cause.message : 'Unable to load contract details.';
    return false;
  } finally {
    if (current === generation) {
      loading.value = false;
      // A section URL still scrolls to its content when the Contract first opens.
      if (scrollToLinkedSection && new URLSearchParams(props.routeQuery).has('section')) {
        await nextTick();
        if (current === generation) scrollSection(activeSection.value);
      }
    }
  }
}

watch(
  () => props.contractId,
  () => {
    generation++;
    contract.value = null;
    approvalDialog.value?.close?.();
    selectedApproval.value = null;
    approvalReason.value = '';
    expanded.value = { purpose: false, justification: false };
    expandedDecision.value = null;
    notice.value = '';
    actionError.value = '';
    void load();
  },
  { immediate: true },
);

onBeforeUnmount(() => {
  generation++;
  approvalDialog.value?.close?.();
});

function sectionRoute(section: ContractSection): string {
  // Section destinations stay inside this Contract and retain unrelated route context.
  const query = new URLSearchParams(props.routeQuery);
  query.set('section', section);
  return `data-use-contracts/${props.contractId}?${query}`;
}

function scrollSection(section: ContractSection) {
  // Scroll to the linked content independently of where keyboard focus starts.
  const target =
    section === 'overview'
      ? overviewSection.value
      : section === 'data-products'
        ? productsSection.value
        : section === 'data-contract'
          ? scopeHeading.value
          : null;
  target?.scrollIntoView?.({ block: 'start' });
}

function focusSection(section: ContractSection) {
  // Scope links open the saved, read-only view and give keyboard users a clear starting point.
  if (section === 'data-contract') {
    (scopeHeading.value ?? heading.value)?.focus();
    return;
  }
  if (section === 'revisions') return;
  scrollSection(section);
  (section === 'overview' ? overviewSection.value : approvalsHeading.value)?.focus({
    preventScroll: true,
  });
}

function selectSection(section: ContractSection, event?: MouseEvent) {
  // Native modified clicks still open the canonical section URL in another tab or window.
  if (
    event &&
    (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey)
  )
    return;
  event?.preventDefault();
  if (new URLSearchParams(props.routeQuery).get('section') === section) focusSection(section);
  else emit('navigate', sectionRoute(section));
}

watch(
  () => props.routeQuery,
  async (query) => {
    // Browser history restores section state without fetching or replacing the current Contract.
    await nextTick();
    if (query !== props.routeQuery || loading.value || !contract.value) return;
    focusSection(activeSection.value);
  },
);

async function openApproval(approval: DataUseContractDetailResponse['data_products'][number]) {
  if (
    (!isAdmin.value && !approval.can_review) ||
    approval.approval_status !== 'pending' ||
    approving.value
  )
    return;
  selectedApproval.value = approval;
  approvalReason.value = '';
  adminScope.value = null;
  adminDecisionKey = crypto.randomUUID();
  lastApprovalIntent = '';
  actionError.value = '';
  await nextTick();
  if (approvalDialog.value && !approvalDialog.value.open) {
    if (typeof approvalDialog.value.showModal === 'function') approvalDialog.value.showModal();
    else approvalDialog.value.setAttribute('open', '');
  }
  // Start at the review heading so asynchronously loaded policy controls are not hidden above a focused reason field.
  approvalDialog.value?.querySelector<HTMLHeadingElement>('h2')?.focus({ preventScroll: true });
}

function closeApproval(event?: Event) {
  event?.preventDefault();
  if (approving.value) return;
  // Closing a review must not silently discard a staged column or row-policy addendum.
  const close = () => {
    approvalDialog.value?.close?.();
    selectedApproval.value = null;
    approvalReason.value = '';
    actionError.value = '';
  };
  if (adminReview.value) void adminReview.value.confirmDiscard(close);
  else close();
}

async function approveAsAdmin() {
  const approval = selectedApproval.value;
  const reason = approvalReason.value.trim();
  if (
    !approval ||
    (!isAdmin.value && !approval.can_review) ||
    (isAdmin.value && !reason) ||
    approving.value ||
    (contract.value?.current_revision_id && !adminScope.value)
  )
    return;
  approving.value = true;
  actionError.value = '';
  notice.value = '';
  const contractId = props.contractId;
  try {
    const body = {
      approval_comment: reason || null,
      ...(adminScope.value
        ? {
            ...adminReview.value?.approvalFields(),
          }
        : {}),
    };
    const intent = JSON.stringify(body);
    if (intent !== lastApprovalIntent) {
      adminDecisionKey = crypto.randomUUID();
      lastApprovalIntent = intent;
    }
    const confirmed = {
      ...body,
      ...(adminScope.value ? { idempotency_key: adminDecisionKey } : {}),
    };
    // Administrator overrides keep their separate accountability reason; owners approve without that field.
    if (isAdmin.value)
      await adminApproveDataUseContractProduct(contractId, approval.data_product_id, {
        ...confirmed,
        approval_comment: reason,
      });
    else await approveDataUseContractProduct(contractId, approval.data_product_id, confirmed);
    if (contractId !== props.contractId) return;
    approvalDialog.value?.close?.();
    selectedApproval.value = null;
    approvalReason.value = '';
    if (await load(false)) {
      notice.value = `${approval.data_product.name} usage approved${isAdmin.value ? ' by an administrator' : ''}.`;
    } else {
      actionError.value =
        'Approval was saved, but the contract details could not be refreshed. Retry loading the details.';
    }
  } catch (cause) {
    if (contractId !== props.contractId) return;
    if (cause instanceof ApiError && (cause.status === 404 || cause.status === 409)) {
      approvalDialog.value?.close?.();
      selectedApproval.value = null;
      approvalReason.value = '';
      const refreshed = await load(false);
      actionError.value = refreshed
        ? 'This approval has changed since the page was loaded. Contract details have been refreshed; review the current status.'
        : 'This approval has changed since the page was loaded, and the updated details could not be retrieved. Retry loading the contract.';
    } else {
      actionError.value = cause instanceof Error ? cause.message : 'Unable to save the approval.';
    }
  } finally {
    approving.value = false;
  }
}

function approvalLabel(approval: DataUseContractDetailResponse['data_products'][number]) {
  if (approval.approval_status === 'pending') return 'Awaiting review';
  if (approval.is_admin_override) {
    return approval.decision_actor
      ? `Administrator override by ${userName(approval.decision_actor)}`
      : 'Administrator override';
  }
  return `Decision recorded${approval.decision_actor ? ` by ${userName(approval.decision_actor)}` : ''}`;
}

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() =>
  [
    { id: 'overview', label: 'Overview' },
    { id: 'revisions', label: 'Revisions' },
  ].map((item) => ({
    ...item,
    controlId: `duc-section-${item.id}`,
    href: `#${sectionRoute(item.id as ContractSection)}`,
  })),
);
</script>

<template>
  <section
    class="duc-detail"
    :class="{ container: !contract, 'duc-detail--recovery': !contract }"
    :aria-busy="loading"
  >
    <AppBreadcrumb
      v-if="!contract"
      :items="[
        { label: 'Home', href: '#discover' },
        { label: 'Data use contracts', href: `#${backRoute}` },
        { label: reference },
      ]"
    />
    <template v-if="!contract">
      <section class="glossary-edit-card detail-recovery">
        <EntityIconBadge entity-type="data_use_contract" />
        <h1 ref="heading" tabindex="-1" class="page-header__title">
          Data use contract {{ reference }}
        </h1>
        <p v-if="justSubmitted" role="status">
          Request submitted successfully. {{ reference }} has been saved.
        </p>
        <p v-if="loading" role="status">Loading saved contract details…</p>
        <template v-else-if="error">
          <p role="alert">Details for {{ reference }} could not be loaded. {{ error }}</p>
          <div class="detail-actions">
            <button class="button button-secondary" type="button" @click="() => load()">
              Retry details
            </button>
            <a class="text-link" :href="`#${backRoute}`">Back to contracts</a>
          </div>
        </template>
      </section>
    </template>
    <MarketplacePage
      v-else
      hero-family="data-use-contract"
      title-id="duc-detail-title"
      eyebrow="Data use contract"
      :description="`Access to data products for ${contract.use_case_activity.name}.`"
      :breadcrumbs="[
        { label: 'Home', href: '#discover' },
        { label: 'Data use contracts', href: `#${backRoute}` },
        { label: reference },
      ]"
    >
      <template #title>
        <div class="detail-title__row">
          <h1 id="duc-detail-title" ref="heading" tabindex="-1" class="page-header__title">
            {{ reference }}
          </h1>
          <MarketplaceStatusBadge
            :label="overallLabel"
            :tone="dataUseContractStatusTones[contract.status]"
            with-indicator
          />
        </div>
      </template>
      <template #hero-metadata>
        <p v-if="justSubmitted" class="detail-submitted-notice" role="status">
          <Check aria-hidden="true" /> Request submitted successfully. Each Data Product Owner will
          review the requested usage.
        </p>
      </template>
      <template v-if="isAdmin" #actions>
        <button
          class="button button-secondary"
          type="button"
          @click="selectSection('data-products')"
        >
          Manage approvals
        </button>
      </template>
      <template #navigation
        ><div class="detail-navigation">
          <MarketplacePageNavigation
            scope="page"
            class="detail-tabs"
            aria-label="Data use contract sections"
            :items="pageNavigationItems"
            :active-id="activeSection === 'data-products' ? 'overview' : activeSection"
            mode="links"
            @select="(id, event) => selectSection(id as Parameters<typeof selectSection>[0], event)"
            current="location"
            ><template #label="{ item }"
              ><List v-if="item.id === 'overview'" aria-hidden="true" /><History
                v-else
                aria-hidden="true"
              />{{ item.label }}</template
            ></MarketplacePageNavigation
          >
        </div></template
      >
      <p v-if="notice" class="detail-notice" role="status">{{ notice }}</p>
      <p v-if="actionError && !selectedApproval" class="detail-error" role="alert">
        {{ actionError }}
      </p>
      <p v-if="error" class="detail-error" role="alert">
        Contract details could not be refreshed. {{ error }}
        <button class="text-link" type="button" @click="() => load(false)">Retry details</button>
      </p>
      <h2
        v-if="contract.current_revision_id && activeSection === 'data-contract'"
        ref="scopeHeading"
        class="detail-scope-heading"
        tabindex="-1"
      >
        Contract scope
      </h2>
      <OdcsContractWorkspace
        v-if="contract.current_revision_id"
        v-show="activeSection === 'data-contract' || activeSection === 'revisions'"
        :contract="contract"
        :requester="contract.requested_by_user_id === currentUser.id"
        :section="activeSection === 'revisions' ? 'revisions' : 'data-contract'"
        @saved="load(false)"
      />
      <section
        v-else-if="activeSection === 'data-contract' || activeSection === 'revisions'"
        class="glossary-edit-card detail-purpose"
      >
        <h2>No ODCS revisions captured</h2>
        <p>This historical contract remains readable with its existing product approval records.</p>
      </section>
      <MarketplaceDetailLayout
        v-show="activeSection === 'overview' || activeSection === 'data-products'"
        sidebar="compact"
        class="detail-layout"
      >
        <section
          id="overview"
          ref="overviewSection"
          class="glossary-edit-card detail-summary"
          aria-labelledby="detail-summary-title"
          tabindex="-1"
        >
          <header class="detail-summary-heading">
            <h2 id="detail-summary-title">Contract summary</h2>
            <a
              v-if="contract.current_revision_id"
              class="text-link detail-scope-link"
              :href="`#${sectionRoute('data-contract')}`"
              @click="selectSection('data-contract', $event)"
            >
              <FileText aria-hidden="true" /> View contract scope
            </a>
          </header>
          <div class="detail-summary-item">
            <div class="detail-summary-item__icon"><Target aria-hidden="true" /></div>
            <div>
              <span class="submitted-label">Use case</span>
              <h3>
                <a class="detail-view-link" :href="`#use-cases/${contract.use_case_id}`">
                  {{ contract.use_case.name }} <ArrowRight aria-hidden="true" />
                </a>
              </h3>
              <p>{{ contract.use_case.description }}</p>
              <span class="submitted-label">Use Case Activity</span>
              <strong>{{ contract.use_case_activity.name }}</strong>
              <p>{{ contract.use_case_activity.description }}</p>
            </div>
          </div>
          <!-- Keep the requester and contract dates together for a quick scan. -->
          <div class="detail-metadata">
            <div class="detail-summary-item">
              <div class="detail-summary-item__icon"><UserRound aria-hidden="true" /></div>
              <div>
                <span class="submitted-label">Requested by</span>
                <UserLink
                  v-if="contract.requested_by"
                  class="detail-requester"
                  :user-id="contract.requested_by.id"
                  :display-name="userName(contract.requested_by)"
                  show-avatar
                />
                <UserLink
                  v-else
                  class="detail-requester"
                  :display-name="contract.requested_by_agent_name || 'External agent'"
                  is-agent
                  show-avatar
                />
              </div>
            </div>
            <div class="detail-summary-item">
              <div class="detail-summary-item__icon"><CalendarDays aria-hidden="true" /></div>
              <div>
                <span class="submitted-label">Submitted on</span>
                <time :datetime="contract.created_at">{{ timestamp(contract.created_at) }}</time>
              </div>
            </div>
            <div class="detail-summary-item">
              <div class="detail-summary-item__icon"><CalendarDays aria-hidden="true" /></div>
              <div>
                <span class="submitted-label">Last updated</span>
                <time :datetime="contract.updated_at">{{ timestamp(contract.updated_at) }}</time>
              </div>
            </div>
            <div class="detail-summary-item">
              <div class="detail-summary-item__icon"><CalendarDays aria-hidden="true" /></div>
              <div>
                <span class="submitted-label">Contract period</span>
                <strong>{{ contractPeriod }}</strong>
              </div>
            </div>
          </div>
          <div class="detail-purpose__grid">
            <div v-for="field in ['purpose', 'justification'] as const" :key="field">
              <h3>{{ field === 'purpose' ? 'Purpose' : 'Justification' }}</h3>
              <p
                :id="`detail-${field}`"
                :class="{
                  'detail-copy-clamp': contract[field].length > 240 && !expanded[field],
                }"
              >
                {{ contract[field] || '—' }}
              </p>
              <button
                v-if="contract[field].length > 240"
                class="text-link detail-expand"
                type="button"
                :aria-expanded="expanded[field]"
                :aria-controls="`detail-${field}`"
                :aria-label="`${expanded[field] ? 'Show less' : 'Show more'} ${field}`"
                @click="expanded[field] = !expanded[field]"
              >
                {{ expanded[field] ? 'Show less' : 'Show more' }}
              </button>
            </div>
          </div>
        </section>

        <aside class="detail-side">
          <section
            class="glossary-edit-card detail-side-card"
            aria-labelledby="detail-progress-title"
          >
            <h2 id="detail-progress-title"><Network aria-hidden="true" /> Approval progress</h2>
            <p class="detail-progress-count">
              <strong
                >{{ contract.approval_summary.approved }} of
                {{ contract.approval_summary.total }}</strong
              >
              approved
            </p>
            <progress
              v-if="contract.approval_summary.total"
              :value="contract.approval_summary.approved"
              :max="contract.approval_summary.total"
              aria-label="Data Product approval progress"
            />
            <ul class="detail-counts">
              <li v-for="state in ['approved', 'pending', 'rejected'] as const" :key="state">
                <span class="detail-approval-status">
                  <component
                    :is="approvalIcons[state]"
                    class="detail-approval-icon"
                    :data-status="state"
                    aria-hidden="true"
                  />
                  <MarketplaceStatusBadge
                    :label="approvalLabels[state]"
                    :tone="approvalTones[state]"
                  />
                </span>
                <strong>{{ contract.approval_summary[state] }}</strong>
              </li>
            </ul>
            <div
              v-if="contract.status !== 'implemented' || contract.deployment_state !== 'deployed'"
              class="detail-governance"
            >
              <Info aria-hidden="true" />
              <div>
                <h3>{{ approvalGuidance.title }}</h3>
                <p>{{ approvalGuidance.text }}</p>
              </div>
            </div>
          </section>

          <ContractViewDeployment
            v-if="contract.deployment_state"
            :key="contract.id"
            :contract="contract"
            :is-admin="isAdmin"
            @updated="updateDeployment"
          />
        </aside>

        <!-- The approval table uses both columns so its decision details have room to breathe. -->
        <section
          id="data-products"
          ref="productsSection"
          class="detail-products"
          aria-labelledby="detail-products-title"
        >
          <header class="detail-section-heading">
            <EntityIcon entity-type="data_product" size="lg" />
            <div>
              <h2 id="detail-products-title" ref="approvalsHeading" tabindex="-1">
                Data products in this contract ({{ contract.data_products.length }})
              </h2>
              <p>All data products included in this data use contract and their approval status.</p>
            </div>
          </header>
          <p class="detail-table-hint">
            Scroll horizontally to view all product and approval details.
          </p>
          <MarketplaceTableSurface
            v-if="contract.data_products.length"
            label="Data products and approvals in this contract"
            compact
          >
            <colgroup>
              <col class="detail-product-column" />
              <col class="detail-domain-column" />
              <col class="detail-type-column" />
              <col class="detail-owner-column" />
              <col class="detail-approval-column" />
              <col class="detail-date-column" />
              <col class="detail-decision-column" />
            </colgroup>
            <thead>
              <tr>
                <th scope="col">Data product</th>
                <th scope="col">Domain</th>
                <th scope="col">Type</th>
                <th scope="col">Data Product Owner</th>
                <th scope="col">Approval status</th>
                <th scope="col">Decision date</th>
                <th scope="col">Actions</th>
              </tr>
            </thead>
            <tbody>
              <template v-for="approval in contract.data_products" :key="approval.id">
                <tr class="detail-product-row">
                  <td>
                    <div class="submitted-product">
                      <EntityIconBadge entity-type="data_product" size="small" />
                      <div>
                        <a class="text-link" :href="`#products/${approval.data_product_id}`">{{
                          approval.data_product.name
                        }}</a>
                        <p v-if="approval.data_product.data_format === 'unstructured'">
                          Unstructured
                        </p>
                        <!-- Approval decisions need a short preview, with the full definition still available. -->
                        <DescriptionPreview
                          class="detail-product-definition"
                          :text="approval.data_product.definition"
                        />
                      </div>
                    </div>
                  </td>
                  <td>
                    <a class="detail-domain-link" :href="`#domains/${approval.domain.id}`">{{
                      approval.domain.name
                    }}</a>
                  </td>
                  <td>{{ approval.data_product.type || '—' }}</td>
                  <td>
                    <div class="submitted-person">
                      <UserLink
                        :user-id="approval.data_product_owner.id"
                        :display-name="userName(approval.data_product_owner)"
                        show-avatar
                      />
                    </div>
                  </td>
                  <td>
                    <button
                      v-if="
                        (isAdmin || approval.can_review) && approval.approval_status === 'pending'
                      "
                      type="button"
                      class="detail-approval-button"
                      :aria-label="`Pending approval for ${approval.data_product.name}; ${isAdmin ? 'approve as administrator' : 'approve usage'}`"
                      @click="openApproval(approval)"
                    >
                      <component
                        :is="approvalIcons[approval.approval_status]"
                        class="detail-approval-icon"
                        :data-status="approval.approval_status"
                        aria-hidden="true"
                      />
                      <MarketplaceStatusBadge
                        :label="approvalLabels[approval.approval_status]"
                        :tone="approvalTones[approval.approval_status]"
                      />
                    </button>
                    <span v-else class="detail-approval-status">
                      <component
                        :is="approvalIcons[approval.approval_status]"
                        class="detail-approval-icon"
                        :data-status="approval.approval_status"
                        aria-hidden="true"
                      />
                      <MarketplaceStatusBadge
                        :label="approvalLabels[approval.approval_status]"
                        :tone="approvalTones[approval.approval_status]"
                      />
                    </span>
                  </td>
                  <td>
                    <time
                      v-if="approval.approved_or_rejected_at"
                      :datetime="approval.approved_or_rejected_at"
                      >{{ timestamp(approval.approved_or_rejected_at) }}</time
                    >
                    <span v-else>—</span>
                  </td>
                  <td>
                    <!-- The saved actor and comment remain available without increasing every row's height. -->
                    <button
                      type="button"
                      class="icon-button detail-decision-button"
                      :aria-label="`Approval details for ${approval.data_product.name}`"
                      :aria-expanded="expandedDecision === approval.id"
                      :aria-controls="`decision-${approval.id}`"
                      @click="
                        expandedDecision = expandedDecision === approval.id ? null : approval.id
                      "
                    >
                      <Ellipsis aria-hidden="true" />
                    </button>
                  </td>
                </tr>
                <tr
                  v-show="expandedDecision === approval.id"
                  :id="`decision-${approval.id}`"
                  class="detail-decision"
                >
                  <td colspan="7">
                    <div class="detail-decision__copy">
                      <p>{{ approvalLabel(approval) }}</p>
                      <p
                        v-if="approval.is_admin_override && approval.decision_actor"
                        class="detail-actor"
                      >
                        Recorded by
                        <UserLink
                          :user-id="approval.decision_actor.id"
                          :display-name="userName(approval.decision_actor)"
                        />
                        (Administrator)
                      </p>
                      <p v-if="approval.approval_comment" class="detail-comment">
                        {{ approval.approval_comment }}
                      </p>
                    </div>
                  </td>
                </tr>
              </template>
            </tbody>
          </MarketplaceTableSurface>
          <p v-else class="detail-empty">No Data Products are included in this contract.</p>
        </section>

        <footer class="detail-footer">
          <a class="text-link submitted-back" :href="`#${backRoute}`"
            ><ArrowLeft aria-hidden="true" /> Back to all data use contracts</a
          >
        </footer>
      </MarketplaceDetailLayout></MarketplacePage
    >

    <dialog
      v-if="selectedApproval"
      ref="approvalDialog"
      class="detail-approval-dialog"
      aria-labelledby="detail-approval-title"
      :aria-busy="approving"
      @cancel="closeApproval"
    >
      <form @submit.prevent="approveAsAdmin">
        <header>
          <span class="detail-dialog-icon" aria-hidden="true"><Check /></span>
          <div class="detail-dialog-heading">
            <h2 id="detail-approval-title" tabindex="-1">Approve data product usage?</h2>
            <p>
              Review the requested data scope. Your selections and reason form the addendum, which
              is saved when you approve usage. The assigned Data Product Owner remains unchanged;
              approval may change the overall Data Use Contract status.
            </p>
          </div>
          <button
            class="icon-button"
            type="button"
            aria-label="Close approval dialog"
            :disabled="approving"
            @click="closeApproval"
          >
            <X aria-hidden="true" />
          </button>
        </header>
        <dl>
          <div>
            <dt>Contract</dt>
            <dd>{{ reference }}</dd>
          </div>
          <div>
            <dt>Use case</dt>
            <dd>{{ contract?.use_case.name }}</dd>
          </div>
          <div>
            <dt>Use Case Activity</dt>
            <dd>{{ contract?.use_case_activity.name }}</dd>
          </div>
          <div>
            <dt>Data product</dt>
            <dd>{{ selectedApproval.data_product.name }}</dd>
          </div>
          <div>
            <dt>Assigned Data Product Owner</dt>
            <dd>
              <UserLink
                :user-id="selectedApproval.data_product_owner.id"
                :display-name="userName(selectedApproval.data_product_owner)"
              />
            </dd>
          </div>
          <div>
            <dt>Approval</dt>
            <dd>Pending → Approved</dd>
          </div>
        </dl>
        <OwnerScopeReview
          v-if="contract?.current_revision_id && selectedApproval"
          ref="adminReview"
          :contract-id="contractId"
          :product-id="selectedApproval.data_product_id"
          :editable="selectedApproval.can_edit_scope === true"
          :show-decisions="false"
          :disabled="approving"
          :product-name="selectedApproval.data_product.name"
          :owner-name="userName(selectedApproval.data_product_owner)"
          :inert="approving"
          @ready="adminScope = $event"
          @saved="load(false)"
        />
        <p v-else class="detail-notice">
          This historical contract has no ODCS revision. Column addendums and row filters require a
          submitted ODCS request with captured tables and columns; historical scope is not inferred.
        </p>
        <label v-if="isAdmin" for="detail-approval-reason"
          >Administrator approval reason (required)</label
        >
        <textarea
          v-if="isAdmin"
          id="detail-approval-reason"
          v-model="approvalReason"
          rows="4"
          required
          :disabled="approving"
        />
        <p v-if="actionError" class="detail-error" role="alert">{{ actionError }}</p>
        <section
          v-if="approving"
          ref="approvalProgress"
          class="detail-approval-progress"
          role="status"
          aria-live="polite"
          aria-labelledby="detail-approval-progress-title"
          tabindex="-1"
        >
          <h3 id="detail-approval-progress-title">Saving your approval</h3>
          <p>
            Saving your decision and reviewed data specifications. Please keep this dialog open.
          </p>
          <progress aria-label="Saving approval" />
        </section>
        <footer>
          <button
            class="button button-secondary"
            type="button"
            :disabled="approving"
            @click="closeApproval"
          >
            Cancel
          </button>
          <button
            class="button button-primary"
            type="submit"
            :disabled="
              approving ||
              (isAdmin && !approvalReason.trim()) ||
              (!!contract?.current_revision_id && !adminScope)
            "
          >
            {{ approving ? 'Approving…' : 'Approve usage' }}
          </button>
        </footer>
      </form>
    </dialog>
  </section>
</template>

<style scoped>
.duc-detail {
  display: grid;
  gap: var(--space-4);
}
.duc-detail--recovery {
  margin-top: var(--space-5);
}
.duc-detail h2 {
  margin: 0;
  font-size: var(--font-size-card-title);
}
.duc-detail h3 {
  margin: 0 0 var(--space-1);
  font-size: var(--font-size-small);
}
.duc-detail p,
.duc-detail a {
  overflow-wrap: anywhere;
}

.duc-detail :deep(.marketplace-page-frame__content) {
  padding-top: 0;
}

/* The summary and approval rail share the top row; the table and return link span both tracks. */
.detail-products,
.detail-footer {
  grid-column: 1 / -1;
}
@media (min-width: 1101px) {
  .detail-layout {
    grid-template-columns: minmax(0, 2.8fr) minmax(var(--layout-sidebar-compact), 1fr);
  }
}
.detail-title__row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
}
.detail-submitted-notice {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: var(--space-3) 0 0;
  color: var(--status-success);
  font-size: var(--font-size-small);
}
.detail-submitted-notice svg {
  flex: 0 0 auto;
}

.detail-tabs :deep([aria-current='location']) {
  border-bottom-color: var(--data-product-publication-accent);
}
.detail-side {
  display: grid;
  align-items: start;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-3);
}
.detail-summary {
  display: grid;
  gap: var(--space-3);
}
.detail-summary-heading {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}
.detail-scope-link {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
.detail-scope-link svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.duc-detail .detail-scope-heading {
  margin-bottom: var(--space-3);
}
.detail-summary-item {
  display: flex;
  min-width: 0;
  align-items: flex-start;
  gap: var(--space-2);
}
.detail-summary-item > div:last-child {
  min-width: 0;
}
.detail-summary-item__icon {
  display: grid;
  width: var(--space-6);
  height: var(--space-6);
  flex: 0 0 auto;
  place-items: center;
  border-radius: var(--radius-pill);
  background: var(--entity-data-product-background);
  color: var(--entity-data-product-color);
}
.detail-summary-item__icon svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.detail-summary-item h3 {
  margin-bottom: 0;
}
.detail-summary-item p {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.detail-summary-item time,
.detail-summary-item strong {
  display: block;
}
.detail-summary-item time,
.detail-summary-item strong,
.detail-requester {
  font-size: var(--font-size-small);
  line-height: var(--line-height-heading);
}
.detail-summary-item p + .submitted-label {
  margin-top: var(--space-2);
}
.detail-view-link {
  display: inline;
  color: var(--fg-heading);
}
.detail-view-link svg {
  display: inline-block;
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  vertical-align: middle;
  color: var(--entity-data-product-color);
}
.submitted-label {
  display: block;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.submitted-person,
.submitted-product {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.detail-metadata {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-3);
}
.detail-metadata,
.detail-purpose__grid {
  padding-top: var(--space-3);
  border-top: var(--border-width) solid var(--border-subtle);
}
.detail-metadata > div + div {
  padding-inline-start: var(--space-3);
  border-inline-start: var(--border-width) solid var(--border-subtle);
}
.detail-summary,
.detail-purpose,
.detail-side-card {
  padding: var(--space-3) var(--space-4);
  margin: 0;
  box-shadow: var(--shadow-xs);
}
.detail-purpose__grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
}
.detail-purpose__grid > div {
  min-width: 0;
  padding-inline: var(--space-5);
  border-left: var(--border-width) solid var(--border-subtle);
}
.detail-purpose__grid > div:first-child {
  padding-left: 0;
  border-left: 0;
}
.detail-purpose__grid p {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-heading);
  white-space: pre-wrap;
}
.detail-copy-clamp {
  display: -webkit-box;
  overflow: hidden;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
}
.detail-expand {
  margin-top: var(--space-2);
  padding: 0;
  border: 0;
  background: transparent;
  font: inherit;
  font-size: var(--font-size-small);
  cursor: pointer;
}
.detail-section-heading {
  align-items: flex-start;
  margin-bottom: var(--space-2);
}
.detail-section-heading p {
  margin-top: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.detail-products {
  container-type: inline-size;
}
.detail-products :deep(table) {
  /* Keep approval columns readable inside the shared, locally scrolling table surface. */
  font-size: var(--font-size-caption);
  line-height: var(--line-height-heading);
}
.detail-products :deep(th) {
  height: auto;
  white-space: normal;
}
.detail-products :deep(:is(th, td)) {
  padding-inline: var(--space-2);
}
.detail-products :deep(:is(th, td):first-child) {
  padding-inline-start: var(--space-4);
}
.detail-products :deep(.marketplace-table-scroll) {
  box-shadow: var(--shadow-xs);
}
.detail-product-column {
  width: 30%;
}
.detail-domain-column {
  width: 10%;
}
.detail-owner-column {
  width: 17%;
}
.detail-approval-column {
  width: 14%;
}
.detail-type-column {
  width: 9%;
}
.detail-date-column {
  width: 12%;
}
.detail-decision-column {
  width: 8%;
}
.detail-products :deep(.user-link) {
  color: var(--fg-primary);
  overflow-wrap: anywhere;
}
.submitted-product {
  align-items: flex-start;
}
.submitted-product > div {
  min-width: 0;
}
.submitted-product a {
  color: var(--fg-heading);
  font-size: inherit;
  line-height: inherit;
  font-weight: var(--font-weight-semibold);
}
.detail-product-definition,
.detail-products td time,
.detail-actor {
  display: block;
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.detail-comment {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.detail-approval-button,
.detail-approval-status {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
.detail-approval-button {
  padding: 0;
  border: 0;
  border-radius: var(--radius-pill);
  background: transparent;
  cursor: pointer;
}
.detail-approval-icon {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  flex: 0 0 auto;
  color: var(--fg-secondary);
}
.detail-approval-button :deep(.marketplace-status-badge) {
  transition:
    box-shadow var(--motion),
    filter var(--motion);
}
.detail-approval-button:hover :deep(.marketplace-status-badge) {
  box-shadow: 0 0 0 var(--focus-offset) var(--border-hover);
  filter: brightness(0.98);
}
.detail-approval-button:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.detail-table-hint {
  display: none;
  margin-bottom: var(--space-3) !important;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.detail-side-card > p {
  margin-top: var(--space-1);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.detail-progress-count {
  padding-block: var(--space-2);
  color: var(--fg-secondary);
}
.detail-progress-count strong {
  margin-inline-end: var(--space-1);
  color: var(--fg-primary);
  font-size: var(--font-size-section-heading);
}
.detail-side-card progress {
  display: block;
  width: 100%;
  height: var(--space-2);
  border: 0;
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  accent-color: var(--status-success);
}
.detail-side-card progress::-webkit-progress-bar {
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
}
.detail-side-card progress::-webkit-progress-value {
  border-radius: var(--radius-pill);
  background: var(--status-success);
}
.detail-side-card progress::-moz-progress-bar {
  border-radius: var(--radius-pill);
  background: var(--status-success);
}
.detail-counts {
  display: grid;
  gap: var(--space-1);
  margin: var(--space-3) 0;
  padding: 0;
  list-style: none;
}
.detail-counts li {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.detail-governance {
  display: flex;
  gap: var(--space-2);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.detail-governance h3 {
  margin: 0;
  color: var(--fg-heading);
}
.detail-governance svg {
  flex: none;
  width: var(--icon-size-control);
  color: var(--status-info);
}
.detail-footer {
  padding-block: var(--space-1);
}
.submitted-back {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
.submitted-back svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
/* Section glyphs mark the three kinds of context without adding another surface. */
.detail-purpose h2,
.detail-side-card h2,
.detail-section-heading {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}
.detail-purpose h2 svg,
.detail-side-card h2 svg {
  flex: none;
  width: var(--space-5);
  height: var(--space-5);
  color: var(--entity-data-product-color);
}
.detail-domain-link {
  display: inline-block;
  padding-inline: var(--space-1);
  border-radius: var(--radius-pill);
  background: var(--status-info-bg);
  color: var(--fg-heading);
  font-size: var(--font-size-badge);
  font-weight: var(--font-weight-semibold);
}
.detail-approval-icon[data-status='approved'] {
  color: var(--status-success);
}
.detail-approval-icon[data-status='pending'] {
  color: var(--status-warning);
}
.detail-approval-icon[data-status='rejected'] {
  color: var(--status-danger);
}
.detail-decision td,
.detail-empty {
  background: var(--bg-subtle);
  color: var(--fg-secondary);
}
/* Keep expanded decision text in view when a reader scrolls to Actions on a small screen. */
.detail-decision__copy {
  position: sticky;
  inset-inline-start: var(--space-4);
  max-inline-size: calc(100cqi - var(--space-6));
}
.detail-empty {
  padding: var(--space-4);
  border-radius: var(--radius-card);
}
.detail-decision-button {
  display: inline-grid;
  min-width: var(--space-6);
  min-height: var(--space-6);
  place-items: center;
}
.detail-products :deep(.owner-avatar),
.detail-summary :deep(.owner-avatar) {
  width: var(--space-6);
  height: var(--space-6);
  flex: none;
  font-size: var(--font-size-badge);
}
.detail-notice,
.detail-error {
  padding: var(--space-3);
  border-radius: var(--radius-md);
  font-size: var(--font-size-small);
}
.detail-notice {
  margin-bottom: var(--space-2);
  background: var(--status-success-bg);
  color: var(--status-success);
}
.detail-error {
  background: var(--status-danger-bg);
  color: var(--status-danger);
}
/* Recovery actions must stay readable on the semantic error surface in either theme. */
.detail-error .text-link {
  color: var(--fg-heading);
}
.detail-recovery {
  display: grid;
  justify-items: start;
  gap: var(--space-3);
  padding: var(--space-5);
}
.detail-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
}
.detail-approval-dialog {
  /* Reviewing table and column policies needs a broad workspace within the available viewport. */
  width: min(calc(100% - var(--space-6)), var(--usage-review-dialog-width));
  max-width: calc(100vw - var(--space-6));
  max-height: 90dvh;
  padding: 0;
  overflow: hidden;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--shadow-xs);
}
.detail-approval-dialog form {
  display: grid;
  gap: var(--space-4);
  max-height: calc(90dvh - 2 * var(--border-width));
  overflow-y: auto;
  padding: var(--space-5);
}
.detail-approval-dialog header {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
}
.detail-approval-dialog header p {
  margin-top: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.detail-dialog-heading {
  flex: 1;
  min-width: 0;
}
.detail-dialog-icon {
  display: grid;
  width: var(--feature-icon-size);
  height: var(--feature-icon-size);
  flex: 0 0 auto;
  place-items: center;
  border-radius: var(--radius-pill);
  background: var(--status-success-bg);
  color: var(--status-success);
}
.detail-approval-dialog dl {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3);
  margin: 0;
  padding: var(--space-4);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
}
.detail-approval-dialog dt {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.detail-approval-dialog dd {
  margin: 0;
  overflow-wrap: anywhere;
}
.detail-approval-dialog label {
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.detail-approval-dialog textarea {
  width: 100%;
  min-height: var(--form-textarea-height);
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  resize: vertical;
}
.detail-approval-dialog textarea:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.detail-approval-dialog footer {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-2);
}
/* A quiet in-modal confirmation keeps long approval saves visible without obscuring the review. */
.detail-approval-progress {
  padding: var(--space-3) var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--status-success-bg);
  font-size: var(--font-size-small);
}
.detail-approval-progress:focus {
  outline: var(--border-width) solid var(--status-success);
  outline-offset: var(--focus-offset);
}
.detail-approval-progress h3 {
  margin: 0;
  color: var(--status-success);
  font-size: inherit;
}
.detail-approval-progress p {
  margin-block: var(--space-1) var(--space-2);
  color: var(--fg-secondary);
}
.detail-approval-progress progress {
  display: block;
  width: 100%;
  accent-color: var(--status-success);
}
.detail-approval-dialog button:disabled {
  opacity: var(--disabled-opacity);
  cursor: not-allowed;
}
@media (max-width: 1100px) {
  .detail-side {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 800px) {
  .detail-metadata {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .detail-metadata > div:nth-child(odd) {
    padding-inline-start: 0;
    border-inline-start: 0;
  }
  .detail-table-hint {
    display: block;
  }
}
@media (max-width: 640px) {
  .detail-side {
    grid-template-columns: minmax(0, 1fr);
  }
  /* The avatar already identifies the requester; leave more room for their name on phones. */
  .detail-metadata > :first-child .detail-summary-item__icon {
    display: none;
  }
  .detail-purpose__grid {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-4);
  }
  .detail-purpose__grid > div {
    padding: 0;
    border: 0;
  }
}
</style>

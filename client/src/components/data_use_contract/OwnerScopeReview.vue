<script setup lang="ts">
import '../shared/editor-form.css';
import KnowledgeBundleReview from './KnowledgeBundleReview.vue';
import type { BundleDecision } from '../../services/generated/bundle_decision';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { Filter } from '@lucide/vue';
import { ApiError } from '../../services/auth';
import {
  approvalScope,
  currentRevision,
  maskingCatalog,
  validatePolicies,
  revisionError,
  type AccessPolicyDocumentInput,
  type ApprovalScope,
  type MaskingPolicyOption,
  type RevisionResponse,
} from '../../services/ducRevisions';
import {
  approveDataUseContractProduct,
  rejectDataUseContractProduct,
} from '../../services/dataUseContracts';
import type { RequestScopePreview } from '../../services/generated/request_scope_preview';
import type { ColumnPolicy } from '../../services/generated/column_policy';
import type { RowFilterPolicyInput } from '../../services/generated/row_filter_policy_input';
import type { FilterComparison } from '../../services/generated/filter_comparison';
import type { FilterGroupInput } from '../../services/generated/filter_group_input';
import type { FilterPreview } from '../../services/generated/filter_preview';
import type { DataUseContractApproveRequest } from '../../services/generated/data_use_contract_approve_request';
import OwnerPredicateEditor from './OwnerPredicateEditor.vue';
import OdcsSchemaExplorer from './OdcsSchemaExplorer.vue';
import { confirmAction } from '../../composables/useActionConfirmation';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';

const props = withDefaults(
  defineProps<{
    disabled?: boolean;
    sidebarTarget?: string;
    productName?: string;
    ownerName?: string;
    contractId?: number;
    requestScope?: RequestScopePreview;
    requestPolicies?: AccessPolicyDocumentInput;
    productId: number;
    editable?: boolean;
    showDecisions?: boolean;
    approvalStatus?: 'pending' | 'approved' | 'rejected';
  }>(),
  { editable: true, showDecisions: true, approvalStatus: 'pending', disabled: false },
);
const emit = defineEmits<{
  ready: [scope: ApprovalScope | null];
  saved: [];
  scopeChanged: [policies: AccessPolicyDocumentInput];
}>();
const current = ref<RevisionResponse | null>(null);
// Both reviewers edit the same table and column controls against a selected projection.
const editorRevision = computed(() => props.requestScope ?? current.value);
const policies = ref<AccessPolicyDocumentInput | null>(null);
const bundles = computed(() =>
  (editorRevision.value?.bundles ?? []).filter(
    (bundle) => bundle.data_product_id === props.productId,
  ),
);
const bundleDecisions = computed(() =>
  (policies.value?.bundles ?? []).filter(
    (decision) => decision.data_product_id === props.productId,
  ),
);
const requesterBundles = computed(() =>
  props.requestScope
    ? undefined
    : (current.value?.requester_bundle_decisions ?? []).filter(
        (decision) => decision.data_product_id === props.productId,
      ),
);
function setBundleAccess(id: number, action: BundleDecision['action']) {
  // The UI mirrors the backend boundary for roots excluded by the requester.
  if (
    requesterBundles.value?.some(
      (decision) => decision.bundle_asset_id === id && decision.action === 'exclude',
    )
  )
    return;
  const decision = bundleDecisions.value.find((row) => row.bundle_asset_id === id);
  if (!decision) return;
  decision.action = action;
  changed();
}
const catalog = ref<MaskingPolicyOption[]>([]);
const confirmation = ref<ApprovalScope | null>(null);
const reason = ref('');
const busy = ref(false);
// A historical snapshot read must finish before further local owner edits can be accepted.
const blocked = computed(() => busy.value || props.disabled);
const error = ref('');
const notice = ref('');
// Reverting a local policy decision restores readiness without inventing a new revision event.
const dirty = computed(() => modifications.value > 0);
const previews = ref<FilterPreview[]>([]);
let generation = 0;
let retryKey: string | undefined;
let retryPayload = '';
const draftGuard = useUnsavedChanges(() => ({ policies: policies.value, reason: reason.value }), {
  ready: () => !!current.value,
  busy: () => busy.value,
});
// A containing approval dialog must honor the same unsaved-policy protection as page navigation.
defineExpose({
  confirmDiscard: (action: () => void) => draftGuard.confirm(action),
  approvalFields,
});
const modifications = computed(() => {
  // Count changed decisions in this Product only; other owners' policies never enter the review summary.
  const original = current.value?.policies;
  return (
    bundleDecisions.value.filter(
      (decision) =>
        decision.action !==
        original?.bundles?.find(
          (saved) =>
            saved.data_product_id === props.productId &&
            saved.bundle_asset_id === decision.bundle_asset_id,
        )?.action,
    ).length +
    tables.value.filter(
      (table) =>
        tableAction(policies.value, table.table_asset_id) !==
        tableAction(original, table.table_asset_id),
    ).length +
    (policies.value?.columns ?? []).filter(
      (item) =>
        item.data_product_id === props.productId &&
        JSON.stringify(item) !==
          JSON.stringify(
            original?.columns?.find(
              (before) =>
                before.column_asset_id === item.column_asset_id &&
                before.data_product_id === props.productId,
            ),
          ),
    ).length +
    new Set(
      [...filtersFor(original), ...filtersFor(policies.value)]
        .map((row) => row.filter_id)
        .filter(
          (id) =>
            JSON.stringify(filtersFor(original).find((row) => row.filter_id === id)) !==
            JSON.stringify(filtersFor(policies.value).find((row) => row.filter_id === id)),
        ),
    ).size +
    Number(
      JSON.stringify(
        original?.product_conditions?.find((item) => item.data_product_id === props.productId)
          ?.conditions ?? [],
      ) !==
        JSON.stringify(
          policies.value?.product_conditions?.find(
            (item) => item.data_product_id === props.productId,
          )?.conditions ?? [],
        ),
    )
  );
});
function filtersFor(value: AccessPolicyDocumentInput | null | undefined) {
  // Table restrictions remain separate from column projection decisions.
  return value?.row_filters?.filter((row) => row.data_product_id === props.productId) ?? [];
}
const tables = computed(
  () =>
    editorRevision.value?.bindings?.filter((table) => table.data_product_id === props.productId) ??
    [],
);
const filters = (table: number) =>
  policies.value?.row_filters?.filter(
    (row) => row.data_product_id === props.productId && row.table_asset_id === table,
  ) ?? [];
const conditions = computed(
  () =>
    policies.value?.product_conditions
      ?.find((item) => item.data_product_id === props.productId)
      ?.conditions?.join('\n') ?? '',
);

async function load() {
  // Load the actual reviewed revision and fingerprint together; a race requires an explicit refresh.
  const token = ++generation;
  if (props.requestScope) {
    // Requester edits are local until the complete request is submitted.
    policies.value = JSON.parse(
      JSON.stringify(props.requestPolicies ?? props.requestScope.policies),
    );
    catalog.value = props.requestScope.masking_catalog;
    return;
  }
  const contractId = props.contractId;
  if (contractId === undefined) return;
  busy.value = true;
  error.value = '';
  confirmation.value = null;
  emit('ready', null);
  try {
    const [revision, masks, scope] = await Promise.all([
      currentRevision(contractId),
      maskingCatalog(contractId),
      approvalScope(contractId, props.productId),
    ]);
    if (token !== generation) return;
    if (revision.id !== scope.revision_id)
      throw new Error('The revision changed while loading. Refresh the review.');
    current.value = revision;
    policies.value = structuredClone(revision.policies ?? null);
    catalog.value = masks;
    confirmation.value = scope;
    draftGuard.markSaved();
    // Persisted previews are display-only and remain associated with this assigned Product.
    const entries = revision.odcs_document?.customProperties;
    const extension = Array.isArray(entries)
      ? entries.find(
          (entry) =>
            entry &&
            typeof entry === 'object' &&
            !Array.isArray(entry) &&
            entry.vendor === 'marketplace' &&
            entry.property === 'contractScope',
        )
      : null;
    const value =
      extension && typeof extension === 'object' && !Array.isArray(extension)
        ? extension.value
        : null;
    const saved =
      value && typeof value === 'object' && !Array.isArray(value) ? value.filter_previews : null;
    previews.value = Array.isArray(saved)
      ? saved.flatMap((item) => {
          if (
            !item ||
            typeof item !== 'object' ||
            Array.isArray(item) ||
            item.data_product_id !== props.productId ||
            typeof item.filter_id !== 'string' ||
            typeof item.table_asset_id !== 'number' ||
            typeof item.where_preview !== 'string' ||
            !item.parameters ||
            typeof item.parameters !== 'object' ||
            Array.isArray(item.parameters)
          )
            return [];
          const parameters: FilterPreview['parameters'] = {};
          for (const [key, parameter] of Object.entries(item.parameters)) {
            if (
              parameter === null ||
              typeof parameter === 'string' ||
              typeof parameter === 'number' ||
              typeof parameter === 'boolean'
            )
              parameters[key] = parameter;
            else return [];
          }
          return [
            {
              filter_id: item.filter_id,
              data_product_id: props.productId,
              table_asset_id: item.table_asset_id,
              where_preview: item.where_preview,
              parameters,
            },
          ];
        })
      : [];
    retryKey = undefined;
    retryPayload = '';
    emit('ready', scope);
  } catch (cause) {
    if (token === generation)
      error.value = cause instanceof Error ? cause.message : 'Unable to load owner scope.';
  } finally {
    if (token === generation) {
      busy.value = false;
    }
  }
}
watch(() => [props.contractId, props.productId], load, { immediate: true });
onBeforeUnmount(() => {
  generation++;
});

function changed() {
  // Edits remain local until approval; a motivation completes a staged addendum.
  previews.value = [];
  notice.value = '';
  if (props.requestScope && policies.value)
    emit('scopeChanged', JSON.parse(JSON.stringify(policies.value)));
}
watch(
  () => [busy.value, dirty.value, reason.value, confirmation.value] as const,
  () =>
    emit('ready', busy.value || (dirty.value && !reason.value.trim()) ? null : confirmation.value),
);
function columnPolicy(id: number): ColumnPolicy | undefined {
  // Keep projection edits attached to the bound stable column identity.
  return policies.value?.columns?.find(
    (column) => column.data_product_id === props.productId && column.column_asset_id === id,
  );
}
function setAction(id: number, action: ColumnPolicy['action']) {
  // Clear obsolete transformation details when the owner changes a projection decision.
  const column = columnPolicy(id);
  if (!column) return;
  column.action = action;
  column.masking_policy_id = null;
  column.masking_policy_version = null;
  column.parameters = {};
  column.expected_output_type = null;
  if (action === 'mask') setMask(id, catalog.value[0]?.policy_id ?? '');
  changed();
}
function setMask(id: number, policyId: string) {
  // The picker uses only the server registry and its reviewed parameter defaults.
  const column = columnPolicy(id);
  const mask = catalog.value.find((item) => item.policy_id === policyId);
  if (!column || !mask) return;
  column.masking_policy_id = mask.policy_id;
  column.masking_policy_version = mask.version;
  column.expected_output_type = mask.output_type;
  column.parameters = { replacement: '[REDACTED]' };
  changed();
}
function columnInfo(tableId: number) {
  // Labels and type editors follow bound standard ODCS properties; stable IDs remain the policy references.
  const table = tables.value.find((item) => item.table_asset_id === tableId);
  const objects = editorRevision.value?.odcs_document?.schema;
  const object = Array.isArray(objects)
    ? objects.find(
        (item) =>
          item &&
          typeof item === 'object' &&
          !Array.isArray(item) &&
          item.id === table?.odcs_object_id,
      )
    : null;
  const properties =
    object &&
    typeof object === 'object' &&
    !Array.isArray(object) &&
    Array.isArray(object.properties)
      ? object.properties
      : [];
  return (
    table?.columns?.map((binding) => {
      const property = properties.find(
        (item) =>
          item &&
          typeof item === 'object' &&
          !Array.isArray(item) &&
          item.id === binding.odcs_property_id,
      );
      const metadata =
        property && typeof property === 'object' && !Array.isArray(property) ? property : {};
      return {
        id: binding.column_asset_id,
        name: String(metadata.name ?? binding.column_asset_id),
        type: String(metadata.logicalType ?? 'string'),
        classification: binding.classification_code,
      };
    }) ?? []
  );
}
function tableAction(value: AccessPolicyDocumentInput | null | undefined, tableId: number) {
  // Older contracts without table decisions retain their requested Include access.
  return (
    value?.tables?.find(
      (table) => table.data_product_id === props.productId && table.table_asset_id === tableId,
    )?.action ?? 'include'
  );
}
function setTableAccess(tableId: number, action: 'include' | 'exclude') {
  // Only bound tables in this review can enter its local, unsaved addendum.
  if (!policies.value || !tables.value.some((table) => table.table_asset_id === tableId)) return;
  const remaining = (policies.value.tables ?? []).filter(
    (table) => table.data_product_id !== props.productId || table.table_asset_id !== tableId,
  );
  const original = (props.requestScope?.policies ?? current.value?.policies)?.tables?.find(
    (table) => table.data_product_id === props.productId && table.table_asset_id === tableId,
  );
  policies.value.tables = [
    ...remaining,
    ...(action === (original?.action ?? 'include')
      ? original
        ? [{ ...original }]
        : []
      : [
          {
            data_product_id: props.productId,
            table_asset_id: tableId,
            action,
            reason: props.requestScope ? 'Requester data minimization' : 'Table access review',
          },
        ]),
  ];
  if (!policies.value.tables.length && !current.value?.policies?.tables)
    delete policies.value.tables;
  changed();
}
function addFilter(tableId: number) {
  // New table restrictions start as an explicit AND group within the requested columns.
  const id = columnInfo(tableId)[0]?.id;
  if (!id || !policies.value) return;
  const parameter = `v${crypto.randomUUID().replace(/-/g, '')}`;
  (policies.value.row_filters ??= []).push({
    filter_id: crypto.randomUUID(),
    data_product_id: props.productId,
    table_asset_id: tableId,
    predicate: { op: 'and', arguments: [{ op: 'eq', column_asset_id: id, parameter }] },
    parameters: {},
    referenced_column_asset_ids: [id],
    reason: props.requestScope ? 'Requester row restriction' : 'Owner row restriction',
  });
  changed();
}
function updatePredicate(
  row: RowFilterPolicyInput,
  predicate: FilterComparison | FilterGroupInput,
) {
  // Derived references and parameter names are rebuilt from the tree rather than trusted editor summaries.
  row.predicate = predicate;
  const leaves: FilterComparison[] = [];
  const walk = (node: FilterComparison | FilterGroupInput) => {
    if ('arguments' in node) node.arguments.forEach(walk);
    else leaves.push(node);
  };
  walk(predicate);
  row.referenced_column_asset_ids = [...new Set(leaves.map((leaf) => leaf.column_asset_id))].sort(
    (a, b) => a - b,
  );
  const names = new Set(leaves.map((leaf) => leaf.parameter).filter(Boolean));
  row.parameters = Object.fromEntries(
    Object.entries(row.parameters ?? {}).filter(([key]) => names.has(key)),
  );
  changed();
}
function removeFilter(id: string) {
  // Removing a row restriction is recorded by the next immutable owner commit.
  if (policies.value)
    policies.value.row_filters = policies.value.row_filters?.filter((row) => row.filter_id !== id);
  changed();
}
function setConditions(text: string) {
  // Usage restrictions belong to this assigned Product only.
  if (!policies.value) return;
  policies.value.product_conditions = [
    ...(policies.value.product_conditions ?? []).filter(
      (item) => item.data_product_id !== props.productId,
    ),
    {
      data_product_id: props.productId,
      conditions: text
        .split('\n')
        .map((line) => line.trim())
        .filter(Boolean),
    },
  ];
  changed();
}
async function validate() {
  // Backend checks provide source-aware diagnostics and read-only parameterized previews.
  if (!current.value || !policies.value || props.contractId === undefined) return;
  busy.value = true;
  error.value = '';
  try {
    const result = await validatePolicies(props.contractId, current.value.id, policies.value);
    previews.value = (result.previews ?? []).filter(
      (preview) => preview.data_product_id === props.productId,
    );
    if (!result.valid) {
      error.value = 'These policies did not pass validation. Review the highlighted configuration.';
      return false;
    }
    notice.value = 'Policies validated. Approve usage to save your changes and decision.';
    return true;
  } catch (cause) {
    error.value = revisionError(cause, 'Policy validation failed.');
  } finally {
    busy.value = false;
  }
}
function approvalFields(): Pick<
  DataUseContractApproveRequest,
  'expected_revision_id' | 'approved_scope_hash' | 'policies' | 'addendum_reason'
> {
  // All approval surfaces submit the same stable baseline and local addendum, without an intermediate save.
  if (!confirmation.value || !policies.value)
    throw new Error('Wait for the requested scope to load before approving.');
  const baseline = {
    expected_revision_id: confirmation.value.revision_id,
    approved_scope_hash: confirmation.value.scope_hash,
  };
  if (!dirty.value) return baseline;
  if (!reason.value.trim()) throw new Error('Enter a reason for your scope changes.');
  // Copy the decisions whose reasons change; nested reactive predicates remain read-only and serialize normally.
  const proposed: AccessPolicyDocumentInput = {
    ...policies.value,
    tables: policies.value.tables?.map((table) => ({ ...table })),
    bundles: policies.value.bundles?.map((bundle) => ({ ...bundle })),
    columns: policies.value.columns?.map((column) => ({ ...column })),
    row_filters: policies.value.row_filters?.map((row) => ({ ...row })),
  };
  for (const table of proposed.tables ?? [])
    if (
      table.data_product_id === props.productId &&
      table.action !== tableAction(current.value?.policies, table.table_asset_id)
    )
      table.reason = reason.value.trim();
  for (const bundle of proposed.bundles ?? [])
    if (
      bundle.data_product_id === props.productId &&
      bundle.action !==
        current.value?.policies?.bundles?.find(
          (saved) =>
            saved.data_product_id === props.productId &&
            saved.bundle_asset_id === bundle.bundle_asset_id,
        )?.action
    )
      bundle.reason = reason.value.trim();
  for (const column of proposed.columns ?? [])
    if (
      column.data_product_id === props.productId &&
      JSON.stringify(column) !==
        JSON.stringify(
          current.value?.policies?.columns?.find(
            (item) =>
              item.column_asset_id === column.column_asset_id &&
              item.data_product_id === props.productId,
          ),
        )
    )
      column.reason = reason.value.trim();
  for (const row of proposed.row_filters ?? [])
    if (
      row.data_product_id === props.productId &&
      JSON.stringify(row) !==
        JSON.stringify(
          current.value?.policies?.row_filters?.find((item) => item.filter_id === row.filter_id),
        )
    )
      row.reason = reason.value.trim();
  return { ...baseline, policies: proposed, addendum_reason: reason.value.trim() };
}
function scopeSummary() {
  // Confirmation describes the resulting projection separately from independent row restrictions and usage terms.
  const own =
    policies.value?.columns?.filter((column) => column.data_product_id === props.productId) ?? [];
  return `${tables.value.filter((table) => tableAction(policies.value, table.table_asset_id) === 'exclude').length} tables excluded (overriding column decisions); column decisions: ${own.filter((column) => column.action === 'include').length} included, ${own.filter((column) => column.action === 'exclude').length} excluded, ${own.filter((column) => column.action === 'mask').length} masked; ${filtersFor(policies.value).length} row filters; ${conditions.value.split('\n').filter(Boolean).length} usage restrictions.`;
}
async function decide(reject = false) {
  // Decisions bind the displayed immutable revision and Product fingerprint, with a stable retry key.
  if (
    props.contractId === undefined ||
    !confirmation.value ||
    blocked.value ||
    ((dirty.value || reject) && !reason.value.trim())
  )
    return;
  if (
    !(await confirmAction(
      `${reject ? 'Reject' : 'Approve'} ${props.productName ?? 'this Data Product'} at revision ${current.value?.revision_number}. ${scopeSummary()} ${dirty.value && !reject ? `Save the addendum with this approval. Reason: ${reason.value.trim()}` : ''}`,
      reject ? 'Reject my scope' : 'Approve usage',
      reject,
    ))
  )
    return;
  busy.value = true;
  error.value = '';
  const body = {
    ...(reject
      ? {
          expected_revision_id: confirmation.value.revision_id,
          approved_scope_hash: confirmation.value.scope_hash,
        }
      : approvalFields()),
    approval_comment: reason.value.trim() || null,
  };
  const payload = JSON.stringify({ reject, ...body });
  if (retryPayload !== payload) {
    retryKey = crypto.randomUUID();
    retryPayload = payload;
  }
  try {
    if (reject)
      await rejectDataUseContractProduct(props.contractId, props.productId, {
        ...body,
        approval_comment: reason.value.trim(),
        idempotency_key: retryKey,
      });
    else
      await approveDataUseContractProduct(props.contractId, props.productId, {
        ...body,
        idempotency_key: retryKey,
      });
    emit('saved');
    await load();
    notice.value = reject ? 'Product rejected.' : 'Product approved.';
  } catch (cause) {
    error.value =
      cause instanceof ApiError && cause.status === 409
        ? 'This revision changed. Refresh and review the latest scope.'
        : revisionError(cause, 'Unable to save decision.');
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <section
    class="owner-review"
    :aria-busy="blocked"
    :aria-label="requestScope ? 'Requested data' : 'Owner ODCS scope review'"
  >
    <header v-if="!sidebarTarget && !requestScope">
      <h3>ODCS owner review</h3>
      <p v-if="current">Revision {{ current.revision_number }} · {{ current.revision_status }}</p>
    </header>
    <p v-if="!current && blocked" role="status">Loading requested data…</p>
    <p v-if="!current && error" role="alert">{{ error }}</p>
    <template v-if="editorRevision && policies">
      <KnowledgeBundleReview
        v-if="bundles.length"
        :bundles="bundles"
        :decisions="bundleDecisions"
        :requester-decisions="requesterBundles"
        :editable="editable"
        :busy="blocked"
        @decision="setBundleAccess"
      />
      <OdcsSchemaExplorer
        v-else
        :revision="editorRevision"
        :requester="!!requestScope"
        :policies="policies"
        :product-id="productId"
        :editable="editable"
        :catalog="catalog"
        :busy="blocked"
        @action="setAction"
        @table-access="setTableAccess"
        @add-filter="addFilter"
        @mask="setMask"
        @replacement="
          (id, value) => {
            const column = columnPolicy(id);
            if (column) {
              column.parameters = { replacement: value };
              changed();
            }
          }
        "
      >
        <template #filters="{ table }">
          <section
            v-for="row in filters(table.table_asset_id)"
            :key="row.filter_id"
            class="row-filter-editor"
            aria-label="Table row filter"
          >
            <header class="row-filter-header">
              <div class="row-filter-heading">
                <Filter aria-hidden="true" />
                <h4>Row filter</h4>
                <span>Applies to this table</span>
              </div>
              <button
                v-if="editable"
                type="button"
                class="text-link"
                :disabled="blocked"
                @click="removeFilter(row.filter_id)"
              >
                Remove row filter
              </button>
            </header>
            <p>You can filter on requested columns even if they’re excluded from the output.</p>
            <OwnerPredicateEditor
              :expression="row.predicate"
              :parameters="row.parameters"
              :columns="columnInfo(table.table_asset_id)"
              :disabled="blocked || !editable"
              @change="updatePredicate(row, $event)"
              @parameters="
                row.parameters = $event;
                changed();
              "
            />
            <div
              v-for="preview in previews.filter((item) => item.filter_id === row.filter_id)"
              :key="preview.filter_id"
              class="scope-preview"
            >
              <strong>Read-only WHERE preview</strong><code>{{ preview.where_preview }}</code>
              <pre>{{ JSON.stringify(preview.parameters, null, 2) }}</pre>
            </div>
          </section>
        </template>
      </OdcsSchemaExplorer>
      <Teleport
        v-if="!requestScope && current"
        :to="sidebarTarget ?? 'body'"
        :disabled="!sidebarTarget"
        defer
      >
        <!-- Keep teleported review controls attributable to their checked Product scope. -->
        <section class="scope-review-panel" :data-review-product="productId" aria-label="My review">
          <header>
            <h3>My review{{ productName ? ` — ${productName}` : '' }}</h3>
            <span class="review-state">{{ approvalStatus }}</span>
          </header>
          <p v-if="ownerName">{{ ownerName }}</p>
          <p>
            Your selections and reason form the addendum. Approve usage to save the addendum and
            your approval together.
          </p>
          <p v-if="error" class="scope-error" role="alert">{{ error }}</p>
          <p v-if="notice" class="scope-notice" role="status">{{ notice }}</p>
          <p>
            <strong>{{ modifications }}</strong> unsaved modifications · Revision
            {{ current.revision_number }}
          </p>
          <p v-if="bundles.length" class="review-policy-summary">
            {{ bundleDecisions.filter((decision) => decision.action === 'include').length }}
            included bundles ·
            {{ bundleDecisions.filter((decision) => decision.action === 'exclude').length }}
            excluded bundles
          </p>
          <p v-else class="review-policy-summary">
            {{
              tables.filter((table) => tableAction(policies, table.table_asset_id) === 'exclude')
                .length
            }}
            excluded tables ·
            {{
              policies.columns?.filter(
                (column) => column.data_product_id === productId && column.action === 'exclude',
              ).length ?? 0
            }}
            excluded columns ·
            {{
              policies.columns?.filter(
                (column) => column.data_product_id === productId && column.action === 'mask',
              ).length ?? 0
            }}
            masked · {{ filtersFor(policies).length }} row filters ·
            {{ conditions.split('\n').filter(Boolean).length }} restrictions
          </p>
          <fieldset :disabled="blocked || !editable">
            <details>
              <summary>Product usage restrictions</summary>
              <label
                >Product usage restrictions (one per line)<textarea
                  class="glossary-form-control"
                  :value="conditions"
                  rows="2"
                  @input="setConditions(($event.target as HTMLTextAreaElement).value)"
                />
              </label>
            </details>
          </fieldset>
          <label
            >Reason for changes or rejection<textarea
              class="glossary-form-control"
              v-model="reason"
              name="addendum-reason"
              :disabled="blocked || (!editable && !showDecisions)"
              rows="3"
              maxlength="4000"
            />
          </label>
          <p v-if="dirty" class="scope-unsaved">
            Unsaved changes · These will be saved when you approve usage.
          </p>
          <ul v-if="policies.shared_conditions?.length">
            <li v-for="condition in policies.shared_conditions" :key="condition">
              {{ condition }}
            </li>
          </ul>
          <div v-if="editable || showDecisions" class="scope-actions">
            <button
              type="button"
              class="button button-secondary"
              :disabled="blocked || !dirty"
              v-if="editable"
              @click="validate"
            >
              Validate policies
            </button>
            <template v-if="showDecisions"
              ><button
                type="button"
                class="button button-primary"
                :disabled="
                  blocked ||
                  (dirty && !reason.trim()) ||
                  !confirmation ||
                  approvalStatus !== 'pending'
                "
                @click="decide()"
              >
                Approve usage</button
              ><button
                type="button"
                class="button button-secondary"
                :disabled="
                  blocked ||
                  dirty ||
                  !confirmation ||
                  approvalStatus !== 'pending' ||
                  !reason.trim()
                "
                @click="decide(true)"
              >
                Reject with reason
              </button></template
            >
          </div>
          <button
            type="button"
            class="text-link"
            :disabled="blocked"
            @click="draftGuard.confirm(load)"
          >
            Refresh scope
          </button>
          <details v-if="confirmation && !dirty" class="scope-fingerprint">
            <summary>Approval fingerprint</summary>
            <code>{{ confirmation.scope_hash }}</code>
          </details>
        </section>
      </Teleport>
    </template>
  </section>
</template>
<style scoped>
.owner-review {
  min-width: 0;
}
.scope-review-panel,
.row-filter-editor {
  display: grid;
  min-width: 0;
  gap: var(--space-3);
  padding: var(--space-4);
}
.scope-review-panel {
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.scope-review-panel header {
  display: flex;
  justify-content: space-between;
  align-items: start;
  gap: var(--space-2);
}
.scope-review-panel h3,
.row-filter-editor h4 {
  margin: 0;
  font-size: var(--font-size-small);
  color: var(--fg-heading);
}
.scope-review-panel p,
.row-filter-editor p {
  margin: 0;
  font-size: var(--font-size-caption);
  color: var(--fg-secondary);
}
.review-state {
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--status-warning-bg);
  color: var(--status-warning);
  font-size: var(--font-size-caption);
}
.scope-review-panel fieldset {
  display: grid;
  gap: var(--space-3);
  min-width: 0;
  padding: 0;
  border: 0;
}
.scope-review-panel label {
  display: grid;
  gap: var(--space-1);
  min-width: 0;
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
}
.scope-review-panel textarea {
  min-height: 0;
  width: 100%;
  resize: vertical;
}
.scope-actions {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--space-2);
}
.scope-actions .button {
  font-size: var(--font-size-caption);
  padding: var(--space-2);
  min-height: var(--space-7);
}
.scope-preview {
  display: grid;
  gap: var(--space-2);
  padding: var(--space-3);
  background: var(--status-info-bg);
  color: var(--status-info);
  border-radius: var(--radius-md);
  font-size: var(--font-size-caption);
}
.scope-preview code,
.scope-preview pre,
.scope-fingerprint code {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.scope-fingerprint {
  font-size: var(--font-size-caption);
}
.scope-fingerprint code {
  display: block;
}
.scope-error {
  color: var(--status-danger) !important;
}
.scope-notice {
  color: var(--status-success) !important;
}
.scope-unsaved {
  color: var(--status-warning) !important;
}
/* Keep the row restriction inside its table, with one clear heading and removal action. */
.row-filter-header,
.row-filter-heading {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-3);
}
.row-filter-header {
  justify-content: space-between;
}
.row-filter-heading span {
  padding-inline-start: var(--space-3);
  border-inline-start: var(--border-width) solid var(--border-default);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.row-filter-heading svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  color: var(--entity-data-product-color);
}
.row-filter-header .text-link {
  min-height: var(--space-6);
  margin-inline-start: auto;
}
.row-filter-editor {
  margin-block: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-canvas);
}
</style>

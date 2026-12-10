<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { Code2, Database, FileCode2, LockKeyhole, Table2, Users } from '@lucide/vue';
import type { DataUseContractDetailResponse } from '../../services/dataUseContracts';
import {
  amendBundles,
  currentRevision,
  revisionError,
  readRevision,
  revisionHistory,
  type RevisionResponse,
} from '../../services/ducRevisions';
import type { BundleDecision } from '../../services/generated/bundle_decision';
import { record } from '../../services/odcsPresentation';
import { userName } from '../use_case/useCasePresentation';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import UserLink from '../shared/UserLink.vue';
import DescriptionPreview from '../shared/DescriptionPreview.vue';
import KnowledgeBundleReview from './KnowledgeBundleReview.vue';
import OdcsSchemaExplorer from './OdcsSchemaExplorer.vue';
import OdcsYamlDialog from './OdcsYamlDialog.vue';
const props = defineProps<{
  contract: DataUseContractDetailResponse;
  requester?: boolean;
  section: 'data-contract' | 'revisions';
}>();
const emit = defineEmits<{ saved: [] }>();
const current = ref<RevisionResponse | null>(null);
const selected = ref<RevisionResponse | null>(null);
const effective = ref<RevisionResponse | null>(null);
const revisions = ref<RevisionResponse[]>([]);
const total = ref(0);
const loadingHistory = ref(false);
const requested = ref<RevisionResponse | null>(null);
const implemented = ref<RevisionResponse | null>(null);
const availableRevisions = computed(() =>
  [
    ...new Map(
      [...revisions.value, requested.value, effective.value, implemented.value]
        .filter((item): item is RevisionResponse => !!item)
        .map((item) => [item.id, item]),
    ).values(),
  ].sort((a, b) => b.revision_number - a.revision_number),
);
const busy = ref(false);
const revisionConflict = ref(false);
const error = ref('');
const yamlOpen = ref(false);
const yamlRevisionId = ref(0);
const collapsed = ref(new Set<number>());
let generation = 0;
const amendment = ref<BundleDecision[]>();
const amendmentReason = ref('');
const amending = ref(false);
const amendmentError = ref('');
let amendmentKey: string | undefined;
let amendmentPayload = '';
const canAmend = computed(
  () =>
    props.requester &&
    ['approved', 'implemented'].includes(props.contract.status) &&
    selected.value?.id === props.contract.effective_revision_id &&
    selected.value?.id === props.contract.current_revision_id &&
    !!selected.value?.bundles?.length,
);
function startAmendment() {
  // Stage a copy so pending decisions cannot alter the approved view or the immutable snapshot.
  amendment.value = selected.value?.policies?.bundles?.map((row) => ({ ...row }));
  amendmentReason.value = '';
  amendmentError.value = '';
}
function setBundleDecision(product: number, root: number, action: BundleDecision['action']) {
  const decision = amendment.value?.find(
    (row) => row.data_product_id === product && row.bundle_asset_id === root,
  );
  if (decision) decision.action = action;
}
async function submitAmendment() {
  if (
    !canAmend.value ||
    !selected.value ||
    !amendment.value ||
    !amendmentReason.value.trim() ||
    amending.value
  )
    return;
  const revision = selected.value;
  const reason = amendmentReason.value.trim();
  const bundles = amendment.value.map((row) => ({
    ...row,
    reason:
      revision.policies?.bundles?.find(
        (before) =>
          before.data_product_id === row.data_product_id &&
          before.bundle_asset_id === row.bundle_asset_id,
      )?.action === row.action
        ? row.reason
        : reason,
  }));
  const payload = JSON.stringify({ revision: revision.id, reason, bundles });
  if (amendmentPayload !== payload) {
    amendmentPayload = payload;
    amendmentKey = crypto.randomUUID();
  }
  amending.value = true;
  amendmentError.value = '';
  try {
    await amendBundles(props.contract.id, {
      expected_revision_id: revision.id,
      idempotency_key: amendmentKey!,
      reason,
      bundles,
    });
    amendment.value = undefined;
    emit('saved');
  } catch (cause) {
    amendmentError.value = revisionError(cause, 'The amendment could not be submitted.');
  } finally {
    amending.value = false;
  }
}
watch(
  () => selected.value?.id,
  () => {
    amendment.value = undefined;
  },
);
const bindings = computed(() => selected.value?.bindings ?? []);
const columns = computed(() => selected.value?.policies?.columns ?? []);
const bundlesFor = (id: number) =>
  (selected.value?.bundles ?? []).filter((row) => row.data_product_id === id);
const bundleDecisions = (id: number) =>
  (amendment.value ?? selected.value?.policies?.bundles ?? []).filter(
    (row) => row.data_product_id === id,
  );
function bundleReviewCounts(productId: number) {
  // The revision carries the latest submitted intent independently from its owner decisions.
  const requestedRoots = (selected.value?.requester_bundle_decisions ?? []).filter(
    (row) => row.data_product_id === productId && row.action === 'include',
  );
  const excludedByOwner = new Set(
    (selected.value?.policies?.bundles ?? [])
      .filter((row) => row.data_product_id === productId && row.action === 'exclude')
      .map((row) => row.bundle_asset_id),
  );
  return {
    requested: requestedRoots.length,
    excludedByOwner: requestedRoots.filter((row) => excludedByOwner.has(row.bundle_asset_id))
      .length,
  };
}
const approvedBundles = computed(
  () => (effective.value?.policies?.bundles ?? []).filter((row) => row.action === 'include').length,
);
const selectedIsCurrent = computed(
  () =>
    // Retain the selected snapshot context while its latest evidence is refreshed.
    selected.value?.id === props.contract.current_revision_id ||
    (busy.value && selected.value?.id === current.value?.id),
);
// The approved output count remains part of the contract projection, independently of comparison.
const approvedColumns = computed(
  () =>
    effective.value?.policies?.columns?.filter(
      (item) =>
        item.action !== 'exclude' &&
        !effective.value?.policies?.tables?.some(
          (table) =>
            table.data_product_id === item.data_product_id &&
            table.table_asset_id === item.table_asset_id &&
            table.action === 'exclude',
        ),
    ).length ?? 0,
);
const filteredTables = computed(
  () =>
    new Set(
      selected.value?.policies?.row_filters?.map(
        (row) => `${row.data_product_id}:${row.table_asset_id}`,
      ),
    ).size,
);
const selectionOptions = computed(() =>
  availableRevisions.value.map((item) => ({
    id: item.id,
    label: `R${item.revision_number} · ${item.revision_type}${item.is_current ? ' · Current' : ''}${item.is_effective ? ' · Approved effective' : ''}${item.id === props.contract.implemented_revision_id ? ' · Implemented' : ''}`,
  })),
);
async function load() {
  // Refresh saved contract evidence while retaining the reader’s expansion and scroll positions.
  const token = ++generation;
  busy.value = true;
  error.value = '';
  try {
    const [latest, history, approved, deployed] = await Promise.all([
      currentRevision(props.contract.id),
      revisionHistory(props.contract.id),
      props.contract.effective_revision_id
        ? readRevision(props.contract.id, props.contract.effective_revision_id)
        : Promise.resolve(null),
      props.contract.implemented_revision_id
        ? readRevision(props.contract.id, props.contract.implemented_revision_id)
        : Promise.resolve(null),
    ]);
    // Fetch the original request independently of the history window so Requested vs Approved works for long histories.
    const original =
      history.items?.find((item) => item.revision_number === 1) ??
      (history.total > (history.items?.length ?? 0)
        ? (await revisionHistory(props.contract.id, history.total - 1)).items[0]
        : null);
    if (token !== generation) return;
    requested.value = original ?? null;
    implemented.value = deployed;
    current.value = latest;
    effective.value = approved;
    revisions.value = history.items ?? [];
    total.value = history.total ?? 0;
    selected.value = latest;
    revisionConflict.value = latest.id !== props.contract.current_revision_id;
    if (revisionConflict.value) emit('saved');
  } catch (cause) {
    if (token === generation)
      error.value = cause instanceof Error ? cause.message : 'Unable to load ODCS revisions.';
  } finally {
    if (token === generation) busy.value = false;
  }
}
async function select(id: number) {
  // Reading another immutable snapshot never creates or changes a contract decision.
  if (id === selected.value?.id) return;
  await loadSelection(id);
}

async function loadSelection(id: number) {
  const token = ++generation;
  busy.value = true;
  error.value = '';
  try {
    const revision = await readRevision(props.contract.id, id);
    if (token === generation) selected.value = revision;
  } catch (cause) {
    if (token === generation)
      error.value = cause instanceof Error ? cause.message : 'Unable to load revision.';
  } finally {
    if (token === generation) busy.value = false;
  }
}
async function moreHistory() {
  // Serialize page requests so repeated clicks cannot duplicate historical revisions or merge another Contract's history.
  if (loadingHistory.value || busy.value) return;
  const token = generation;
  loadingHistory.value = true;
  error.value = '';
  try {
    const page = await revisionHistory(props.contract.id, revisions.value.length);
    if (token !== generation) return;
    revisions.value.push(...page.items);
    total.value = page.total;
  } catch (cause) {
    if (token === generation)
      error.value = cause instanceof Error ? cause.message : 'Unable to load older revisions.';
  } finally {
    loadingHistory.value = false;
  }
}
function viewYaml(id = selected.value?.id) {
  // Export controls always name a persisted revision, independent of unsaved owner controls.
  if (!id) return;
  yamlRevisionId.value = id;
  yamlOpen.value = true;
}
function toggle(id: number) {
  // Product disclosure state remains independent of revision refreshes.
  if (collapsed.value.has(id)) collapsed.value.delete(id);
  else collapsed.value.add(id);
}
function scopeLabel(approval: DataUseContractDetailResponse['data_products'][number]) {
  // Explain read-only history or completed review without suggesting that accountability transferred to another owner.
  if (!selectedIsCurrent.value) return 'Historical revision · Read only';
  if (props.contract.status !== 'proposed') return `Contract ${props.contract.status} · Read only`;
  return approval.approval_status === 'pending'
    ? 'Pending approval · Read only'
    : 'Read only · Decision recorded';
}
function actor(revision: RevisionResponse) {
  // Resolve recorded actors through contract participants, without inventing missing names.
  if (revision.author?.agent_id) return `Agent ${revision.author.agent_id}`;
  const id = revision.author?.user_id;
  const user =
    props.contract.data_products.find((item) => item.data_product_owner.id === id)
      ?.data_product_owner ??
    (props.contract.requested_by?.id === id ? props.contract.requested_by : null);
  return user ? userName(user) : id ? `User ${id}` : 'Author not captured';
}
function timestamp(value: string) {
  // Stored server timestamps are UTC when the transport omits an explicit zone.
  return value
    ? new Date(/(?:Z|[+-]\d{2}:\d{2})$/.test(value) ? value : `${value}Z`).toLocaleString()
    : '';
}
function previews(product: number, table: number) {
  // Only validated previews captured in the selected immutable extension are shown for read-only scopes.
  const entries = selected.value?.odcs_document?.customProperties;
  const extension = Array.isArray(entries)
    ? entries.find(
        (entry) =>
          record(entry).vendor === 'marketplace' && record(entry).property === 'contractScope',
      )
    : null;
  const values = record(record(extension).value).filter_previews;
  return Array.isArray(values)
    ? values
        .map((value) => record(value))
        .filter((value) => value.data_product_id === product && value.table_asset_id === table)
    : [];
}
watch(() => [props.contract.id, props.contract.current_revision_id], load, { immediate: true });
onBeforeUnmount(() => {
  generation++;
});
</script>
<template>
  <section class="odcs-workspace" aria-label="Data Contract workspace" :aria-busy="busy">
    <p v-if="!contract.current_revision_id" class="workspace-card">
      This historical contract has no ODCS revision. Its original approval records remain available.
    </p>
    <template v-else>
      <p v-if="revisionConflict" role="status">
        Refreshing changed contract details…
        <button class="text-link" type="button" @click="emit('saved')">
          Refresh contract details
        </button>
      </p>
      <p v-if="error" role="alert" class="workspace-error">
        {{ error }} <button class="text-link" type="button" @click="load">Retry revisions</button>
      </p>
      <p v-if="busy && !selected" role="status">Loading Data Contract…</p>
      <template v-if="selected">
        <div v-if="section === 'data-contract'" class="revision-context workspace-card">
          <label
            >Viewing revision<select
              :value="selected.id"
              aria-label="Selected ODCS revision"
              @change="select(Number(($event.target as HTMLSelectElement).value))"
            >
              <option v-for="option in selectionOptions" :key="option.id" :value="option.id">
                {{ option.label }}
              </option>
            </select></label
          ><span
            >Current: <strong>R{{ current?.revision_number }}</strong></span
          ><span
            >Approved effective:
            <button v-if="effective" type="button" class="text-link" @click="select(effective.id)">
              R{{ effective.revision_number }}</button
            ><strong v-else>Awaiting approval</strong></span
          ><span
            >Implemented:
            <strong>{{
              contract.implemented_revision_id
                ? (selectionOptions.find((option) => option.id === contract.implemented_revision_id)
                    ?.label ?? `Revision ID ${contract.implemented_revision_id}`)
                : 'Not provisioned'
            }}</strong></span
          >
        </div>
        <div class="contract-grid" v-show="section === 'data-contract'">
          <div class="contract-main">
            <section class="contract-metrics workspace-card" aria-label="Contract summary metrics">
              <div>
                <Database aria-hidden="true" /><span
                  ><strong>{{ contract.data_products.length }}</strong
                  ><small>data products</small></span
                >
              </div>
              <div>
                <Table2 aria-hidden="true" /><span
                  ><strong>{{ bindings.length }}</strong
                  ><small>tables requested</small></span
                >
              </div>
              <div>
                <FileCode2 aria-hidden="true" /><span
                  ><strong>{{ columns.length }}</strong
                  ><small>requested columns</small></span
                >
              </div>
              <div>
                <Users aria-hidden="true" /><span
                  ><strong
                    >{{ contract.approval_summary.approved }} of
                    {{ contract.approval_summary.total }}</strong
                  ><small>owners approved</small></span
                >
              </div>
              <div>
                <MarketplaceStatusBadge
                  :label="`ODCS ${selected.odcs_api_version}`"
                  :tone="selected.validation_status === 'valid' ? 'success' : 'warning'"
                /><small>{{
                  selected.validation_status === 'valid' ? 'Valid' : 'Not validated'
                }}</small>
              </div>
              <button class="button button-secondary" type="button" @click="viewYaml()">
                <Code2 aria-hidden="true" />View as ODCS
              </button>
            </section>
            <section v-if="canAmend" class="workspace-card">
              <button
                v-if="!amendment"
                type="button"
                class="button button-secondary"
                @click="startAmendment"
              >
                Amend bundle scope
              </button>
              <form v-else @submit.prevent="submitAmendment">
                <h2>Amend bundle scope</h2>
                <p>
                  The existing approved scope stays in effect until the changed product owners
                  approve the amendment.
                </p>
                <label for="bundle-amendment-reason">Reason for amendment</label>
                <textarea
                  id="bundle-amendment-reason"
                  v-model="amendmentReason"
                  required
                  class="glossary-form-control"
                  :disabled="amending"
                />
                <p v-if="amendmentError" role="alert">{{ amendmentError }}</p>
                <button
                  type="button"
                  class="button button-secondary"
                  :disabled="amending"
                  @click="amendment = undefined"
                >
                  Cancel amendment
                </button>
                <button type="submit" class="button button-primary" :disabled="amending">
                  Submit amendment
                </button>
              </form>
            </section>
            <div class="projection-summary">
              <template v-if="bindings.length || !selected.bundles?.length">
                <span>{{ approvedColumns }} approved output columns</span>
                <span
                  >{{
                    columns.filter((column) => column.action === 'exclude').length
                  }}
                  excluded</span
                >
                <span
                  >{{ columns.filter((column) => column.action === 'mask').length }} masked</span
                >
                <span>{{ filteredTables }} tables with row filters</span>
              </template>
              <span v-if="selected.bundles?.length"
                >{{ approvedBundles }} approved knowledge bundles</span
              ><span v-if="!selectedIsCurrent">Historical snapshot · read only</span>
            </div>
            <article
              v-for="approval in contract.data_products"
              :key="approval.id"
              :data-review-product="approval.data_product_id"
              class="product-schema-card workspace-card"
              :aria-label="`${approval.data_product.name} schema`"
            >
              <header class="product-schema-heading">
                <EntityIconBadge entity-type="data_product" size="small" />
                <div class="product-schema-identity">
                  <div>
                    <!-- Contract references open catalogue details without leaving the saved scope. -->
                    <h2>
                      <a
                        class="text-link"
                        :href="`#products/${approval.data_product_id}`"
                        target="_blank"
                        rel="noopener noreferrer"
                        :aria-label="`View ${approval.data_product.name} data product details (opens in a new tab)`"
                        >{{ approval.data_product.name }}</a
                      >
                    </h2>
                    <a
                      class="text-link"
                      :href="`#domains/${approval.domain.id}`"
                      target="_blank"
                      rel="noopener noreferrer"
                      :aria-label="`View ${approval.domain.name} domain details (opens in a new tab)`"
                    >
                      <MarketplaceStatusBadge :label="approval.domain.name" tone="neutral" />
                    </a>
                  </div>
                  <div class="product-description">
                    <DescriptionPreview :text="approval.data_product.definition" />
                  </div>
                  <small v-if="bundlesFor(approval.data_product_id).length">
                    Unstructured · {{ bundlesFor(approval.data_product_id).length }} available ·
                    {{ bundleReviewCounts(approval.data_product_id).requested }} requested
                    <template v-if="bundleReviewCounts(approval.data_product_id).excludedByOwner">
                      · {{ bundleReviewCounts(approval.data_product_id).excludedByOwner }} excluded
                      by owner
                    </template>
                  </small>
                  <small v-else
                    >{{
                      bindings.filter((table) => table.data_product_id === approval.data_product_id)
                        .length
                    }}
                    tables ·
                    {{
                      columns.filter(
                        (column) => column.data_product_id === approval.data_product_id,
                      ).length
                    }}
                    columns ·
                    {{
                      revisions.filter(
                        (revision) =>
                          revision.revision_type === 'addendum' &&
                          revision.revision_status !== 'draft' &&
                          revision.committed_changes?.some(
                            (change) => change.data_product_id === approval.data_product_id,
                          ),
                      ).length
                    }}
                    {{ revisions.length < total ? 'loaded addendums' : 'addendums' }}</small
                  >
                </div>
                <div class="product-owner">
                  <small>Assigned Data Product Owner</small
                  ><UserLink
                    :user-id="approval.data_product_owner.id"
                    :display-name="userName(approval.data_product_owner)"
                    show-avatar
                  /><MarketplaceStatusBadge
                    :label="approval.approval_status"
                    :tone="
                      approval.approval_status === 'approved'
                        ? 'success'
                        : approval.approval_status === 'rejected'
                          ? 'danger'
                          : 'warning'
                    "
                  />
                </div>
                <span class="scope-capability"
                  ><LockKeyhole aria-hidden="true" />{{ scopeLabel(approval) }}</span
                ><button
                  class="product-toggle"
                  type="button"
                  :aria-label="`${collapsed.has(approval.data_product_id) ? 'Expand' : 'Collapse'} ${approval.data_product.name}`"
                  :aria-expanded="!collapsed.has(approval.data_product_id)"
                  @click="toggle(approval.data_product_id)"
                >
                  {{ collapsed.has(approval.data_product_id) ? '+' : '−' }}
                </button>
              </header>
              <div v-show="!collapsed.has(approval.data_product_id)">
                <!-- The scope view presents saved evidence; decisions belong in Overview dialogs. -->
                <KnowledgeBundleReview
                  v-if="bundlesFor(approval.data_product_id).length"
                  class="product-schema-explorer"
                  :bundles="bundlesFor(approval.data_product_id)"
                  :decisions="bundleDecisions(approval.data_product_id)"
                  :requester-decisions="
                    amendment
                      ? undefined
                      : selected.requester_bundle_decisions?.filter(
                          (row) => row.data_product_id === approval.data_product_id,
                        )
                  "
                  :editable="!!amendment && canAmend"
                  :busy="amending"
                  @decision="
                    (id, action) => setBundleDecision(approval.data_product_id, id, action)
                  "
                />
                <OdcsSchemaExplorer
                  v-else-if="selected.policies"
                  class="product-schema-explorer"
                  :revision="selected"
                  :policies="selected.policies"
                  :product-id="approval.data_product_id"
                  ><template #filters="{ table }"
                    ><div
                      v-for="preview in previews(approval.data_product_id, table.table_asset_id)"
                      :key="String(preview.filter_id)"
                      class="saved-preview"
                    >
                      <strong>Validated row filter</strong><code>{{ preview.where_preview }}</code>
                      <pre>{{ JSON.stringify(preview.parameters, null, 2) }}</pre>
                    </div></template
                  ></OdcsSchemaExplorer
                >
                <section
                  v-if="
                    selected.policies?.product_conditions?.find(
                      (item) => item.data_product_id === approval.data_product_id,
                    )?.conditions?.length
                  "
                  class="saved-preview"
                  aria-label="Product usage restrictions"
                >
                  <strong>Product usage restrictions</strong>
                  <ul>
                    <li
                      v-for="condition in selected.policies.product_conditions.find(
                        (item) => item.data_product_id === approval.data_product_id,
                      )?.conditions"
                      :key="condition"
                    >
                      {{ condition }}
                    </li>
                  </ul>
                </section>
              </div>
            </article>
          </div>
          <aside class="contract-sidebar" aria-label="Contract scope and revision history">
            <section class="workspace-card">
              <h2>Read-only contract scope</h2>
              <p>
                Explore the saved request and approved scope. Approval decisions are available on
                Overview.
              </p>
            </section>
            <section class="workspace-card approval-progress">
              <header>
                <h2>Approval progress</h2>
                <small
                  >{{ contract.approval_summary.approved }} of
                  {{ contract.approval_summary.total }} approved</small
                >
              </header>
              <progress
                :value="contract.approval_summary.approved"
                :max="contract.approval_summary.total"
                aria-label="Product approvals"
              />
              <div
                v-for="approval in contract.data_products"
                :key="approval.id"
                class="approval-person"
              >
                <UserLink
                  :user-id="approval.data_product_owner.id"
                  :display-name="userName(approval.data_product_owner)"
                  show-avatar
                /><MarketplaceStatusBadge
                  :label="approval.approval_status"
                  :tone="
                    approval.approval_status === 'approved'
                      ? 'success'
                      : approval.approval_status === 'rejected'
                        ? 'danger'
                        : 'warning'
                  "
                /><small>{{ approval.data_product.name }}</small>
              </div>
            </section>
            <section class="workspace-card">
              <header class="history-heading">
                <h2>Revision history</h2>
              </header>
              <ol class="revision-timeline">
                <li
                  v-for="revision in revisions"
                  :key="revision.id"
                  :class="{ 'timeline-current': revision.id === selected.id }"
                >
                  <button
                    type="button"
                    :aria-label="`View revision ${revision.revision_number}`"
                    @click="select(revision.id)"
                  >
                    <strong>R{{ revision.revision_number }} · {{ revision.revision_type }}</strong
                    ><span>{{ actor(revision) }}</span
                    ><small>{{ timestamp(revision.created_at) }}</small
                    ><span>{{ revision.change_summary }}</span>
                  </button>
                </li>
              </ol>
              <button
                v-if="revisions.length < total"
                class="text-link"
                type="button"
                :disabled="loadingHistory || busy"
                @click="moreHistory"
              >
                Load older revisions
              </button>
            </section>
          </aside>
        </div>
        <section v-if="section === 'revisions'" class="workspace-card">
          <h2>Immutable revision history</h2>
          <ol class="revision-timeline">
            <li v-for="revision in revisions" :key="revision.id">
              <button type="button" @click="viewYaml(revision.id)">
                <strong>R{{ revision.revision_number }} · {{ revision.revision_type }}</strong
                ><span>{{ actor(revision) }} · {{ timestamp(revision.created_at) }}</span
                ><span>{{ revision.change_summary }}</span>
              </button>
            </li>
          </ol>
          <button
            v-if="revisions.length < total"
            class="text-link"
            type="button"
            :disabled="loadingHistory || busy"
            @click="moreHistory"
          >
            Load older revisions
          </button>
        </section>
      </template>
      <OdcsYamlDialog
        v-if="yamlRevisionId"
        :open="yamlOpen"
        :contract-id="contract.id"
        :revision-id="yamlRevisionId"
        :revisions="availableRevisions"
        @close="yamlOpen = false"
      />
    </template>
  </section>
</template>
<style scoped>
.odcs-workspace {
  display: grid;
  gap: var(--space-4);
  min-width: 0;
}
.workspace-card {
  min-width: 0;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.workspace-card h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-small);
}
.workspace-card p {
  margin: var(--space-2) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.revision-context,
.projection-summary {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-3);
  font-size: var(--font-size-caption);
}
.revision-context {
  padding-block: var(--space-2);
}
.revision-context label {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.revision-context select {
  min-width: 0;
  max-width: 100%;
  padding: var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
}
.contract-grid {
  display: grid;
  grid-template-columns: minmax(0, 2.2fr) minmax(300px, 0.95fr);
  align-items: start;
  gap: var(--space-5);
}
.contract-main,
.contract-sidebar {
  display: grid;
  gap: var(--space-4);
  min-width: 0;
}
.contract-metrics {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3);
}
.contract-metrics > div {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding-right: var(--space-3);
  border-right: var(--border-width) solid var(--border-subtle);
}
.contract-metrics > div:nth-last-child(2) {
  flex-direction: column;
  gap: var(--space-1);
}
.contract-metrics span {
  display: grid;
  gap: var(--space-1);
}
.contract-metrics svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  flex-shrink: 0;
  color: var(--status-info);
}
.contract-metrics strong {
  color: var(--fg-heading);
  font-size: var(--font-size-small);
}
.contract-metrics small,
.projection-summary,
.product-schema-heading small {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.contract-metrics .button {
  margin-left: auto;
  padding: var(--space-2);
  min-height: var(--space-7);
  font-size: var(--font-size-caption);
}
.projection-summary {
  gap: var(--space-4);
  padding-inline: var(--space-2);
}
.product-schema-card {
  margin-bottom: var(--space-4);
  padding: 0;
  overflow: hidden;
}
/* Give neighboring Data Products extra separation within the saved scope. */
.product-schema-card + .product-schema-card {
  margin-block-start: var(--space-2);
}
/* Visible Product card edges group the saved tables below their Product details. */
.product-schema-explorer {
  padding-inline: var(--space-5);
  padding-block-end: var(--space-3);
}
/* Compact the read-only summaries within each table card. */
.product-schema-explorer :deep(.schema-tools),
.product-schema-explorer :deep(.schema-table-heading) {
  padding-block: var(--space-2);
}
.product-schema-heading {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  align-items: center;
  padding: var(--space-2) var(--space-3);
}
.product-schema-identity {
  flex: 1;
  min-width: min(100%, 12rem);
}
.product-schema-identity > div {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.product-description {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  margin-block: var(--space-1);
}
.product-schema-identity p {
  display: -webkit-box;
  overflow: hidden;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  margin-block: var(--space-1);
}
.product-owner {
  display: grid;
  gap: var(--space-1);
  padding-left: var(--space-3);
  border-left: var(--border-width) solid var(--border-subtle);
}
.product-owner :deep(.user-link) {
  font-size: var(--font-size-caption);
}
.product-owner > :deep(.marketplace-status-badge) {
  justify-self: start;
}
.scope-capability {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-1);
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--bg-canvas);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.scope-capability svg,
.history-heading svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.product-toggle {
  padding: var(--space-2);
  border: 0;
  background: transparent;
  color: var(--fg-heading);
  font: inherit;
  cursor: pointer;
}
.approval-progress header,
.history-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.approval-progress progress {
  width: 100%;
  height: var(--space-1);
  margin-block: var(--space-3);
  accent-color: var(--status-success);
}
.approval-person {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-2);
  padding-block: var(--space-3);
  border-bottom: var(--border-width) solid var(--border-subtle);
  font-size: var(--font-size-caption);
}
.approval-person > small {
  grid-column: 1 / -1;
  color: var(--fg-secondary);
}
.history-heading .button {
  padding: var(--space-2);
  min-height: 0;
  font-size: var(--font-size-caption);
}
.revision-timeline {
  display: grid;
  gap: var(--space-3);
  list-style: none;
  padding: var(--space-4) 0 var(--space-4) var(--space-3);
  margin: 0;
}
.revision-timeline li {
  padding-left: var(--space-3);
  border-left: var(--border-width) solid var(--border-default);
}
.revision-timeline .timeline-current {
  border-color: var(--action-bg);
}
.revision-timeline button {
  display: grid;
  gap: var(--space-1);
  min-width: 0;
  width: 100%;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  text-align: left;
  cursor: pointer;
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
}
.revision-timeline small {
  color: var(--fg-secondary);
}
.saved-preview {
  display: grid;
  gap: var(--space-2);
  margin: var(--space-3);
  padding: var(--space-3);
  background: var(--status-info-bg);
  color: var(--status-info);
  font-size: var(--font-size-caption);
}
.saved-preview code,
.saved-preview pre {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.workspace-error {
  color: var(--status-danger);
}
@media (max-width: 1080px) {
  .contract-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .contract-sidebar {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 720px) {
  .product-schema-explorer {
    padding-inline: var(--space-2);
    padding-block-end: var(--space-2);
  }
  .contract-sidebar {
    grid-template-columns: minmax(0, 1fr);
  }
  .product-owner {
    border: 0;
    padding: 0;
  }
  .revision-context label {
    flex-wrap: wrap;
  }
  .contract-metrics > div {
    flex: 1 1 25%;
  }
  .contract-metrics .button {
    margin: 0;
  }
}
</style>

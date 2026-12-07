<script setup lang="ts">
import { computed, ref } from 'vue';
import { ChevronDown, ChevronRight, Table2, Filter, Search, Check, Ban } from '@lucide/vue';
import type {
  RevisionResponse,
  AccessPolicyDocumentInput,
  MaskingPolicyOption,
} from '../../services/ducRevisions';
import type { ColumnPolicy } from '../../services/generated/column_policy';
import { schemaColumns, schemaObject } from '../../services/odcsPresentation';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
const props = defineProps<{
  revision: Pick<RevisionResponse, 'odcs_document' | 'bindings'>;
  policies: AccessPolicyDocumentInput;
  productId: number;
  editable?: boolean;
  catalog?: MaskingPolicyOption[];
  busy?: boolean;
  requester?: boolean;
}>();
const emit = defineEmits<{
  action: [id: number, action: ColumnPolicy['action']];
  tableAccess: [id: number, action: 'include' | 'exclude'];
  addFilter: [id: number];
  mask: [id: number, policy: string];
  replacement: [id: number, value: string];
}>();
const query = ref('');
const decision = ref('all');
// Contract readers and approvers choose which table to inspect; every table starts collapsed.
const collapsed = ref(
  new Set(
    (props.revision.bindings ?? [])
      .filter((table) => table.data_product_id === props.productId)
      .map((table) => table.table_asset_id),
  ),
);
const tables = computed(() =>
  (props.revision.bindings ?? []).filter((table) => table.data_product_id === props.productId),
);
const visibleTables = computed(() =>
  tables.value.filter((table) => !query.value || columns(table).length),
);
function policy(id: number) {
  // Policies are looked up by stable column identity within this Product's requested projection.
  return props.policies.columns?.find(
    (item) => item.data_product_id === props.productId && item.column_asset_id === id,
  );
}
function tableAccess(id: number): 'include' | 'exclude' {
  // Table exclusion overrides output access without changing any column editor beneath the header.
  return (
    props.policies.tables?.find(
      (table) => table.data_product_id === props.productId && table.table_asset_id === id,
    )?.action ?? 'include'
  );
}
function columns(table: (typeof tables.value)[number]) {
  // Search and decision filters hide rows without modifying the request or forgetting expansion state.
  return schemaColumns(props.revision, table).filter(
    (column) =>
      (!query.value ||
        `${column.name} ${column.description} ${table.canonical_location} ${schemaObject(props.revision, table).businessName ?? schemaObject(props.revision, table).name}`
          .toLowerCase()
          .includes(query.value.toLowerCase())) &&
      (decision.value === 'all' || policy(column.id)?.action === decision.value),
  );
}
function toggle(id: number) {
  // Expansion survives policy changes and refreshed snapshots because table identities remain stable.
  if (collapsed.value.has(id)) collapsed.value.delete(id);
  else collapsed.value.add(id);
}
function confidentialLabel(table: (typeof tables.value)[number]) {
  // Flag sensitive columns even before a requester expands the table.
  const count =
    table.columns?.filter((column) =>
      ['CONFIDENTIAL', 'HIGHLY_CONFIDENTIAL'].includes(column.classification_code ?? ''),
    ).length ?? 0;
  return count ? `${count} confidential ${count === 1 ? 'column' : 'columns'}` : '';
}
function count(tableId: number, action: ColumnPolicy['action']) {
  // Display projection decisions separately from independent table row restrictions.
  return (
    props.policies.columns?.filter(
      (item) =>
        item.data_product_id === props.productId &&
        item.table_asset_id === tableId &&
        item.action === action,
    ).length ?? 0
  );
}
</script>
<template>
  <div class="schema-explorer">
    <div class="schema-tools">
      <label class="schema-search"
        ><Search aria-hidden="true" /><input
          v-model="query"
          aria-label="Search tables and columns"
          placeholder="Search tables and columns…"
      /></label>
      <select v-model="decision" aria-label="Filter column decisions">
        <option value="all">All decisions</option>
        <option value="include">Included</option>
        <option value="exclude">Excluded</option>
        <option value="mask">Masked</option>
      </select>
    </div>
    <p v-if="!tables.length" class="schema-empty">No table bindings captured for this Product.</p>
    <p v-if="tables.length && !visibleTables.length" class="schema-empty">
      No tables or columns match these filters.
    </p>
    <section
      v-for="table in visibleTables"
      :key="table.table_asset_id"
      class="schema-table"
      :class="{ 'schema-table--expanded': !collapsed.has(table.table_asset_id) }"
    >
      <header
        class="schema-table-heading"
        :class="{
          'schema-table-heading--excluded': tableAccess(table.table_asset_id) === 'exclude',
        }"
      >
        <!-- Open asset details independently of table disclosure, preserving any approval draft. -->
        <div class="table-heading-identity">
          <button
            type="button"
            class="table-toggle"
            :aria-expanded="!collapsed.has(table.table_asset_id)"
            :aria-label="`${collapsed.has(table.table_asset_id) ? 'Expand' : 'Collapse'} ${schemaObject(revision, table).name ?? `Table ${table.table_asset_id}`}`"
            @click="toggle(table.table_asset_id)"
          >
            <component
              :is="collapsed.has(table.table_asset_id) ? ChevronRight : ChevronDown"
              aria-hidden="true"
            /><Table2 aria-hidden="true" />
          </button>
          <div class="table-identity">
            <a
              class="text-link"
              :href="`#assets/${table.table_asset_id}`"
              target="_blank"
              rel="noopener noreferrer"
              :aria-label="`View ${schemaObject(revision, table).name ?? `Table ${table.table_asset_id}`} table details (opens in a new tab)`"
              ><strong>{{
                schemaObject(revision, table).businessName ??
                schemaObject(revision, table).name ??
                `Table ${table.table_asset_id}`
              }}</strong></a
            >
            <small>{{ schemaObject(revision, table).description }}</small>
          </div>
        </div>
        <div class="table-classification">
          <MarketplaceStatusBadge
            :label="table.classification_code ?? 'UNCLASSIFIED'"
            tone="neutral"
          />
        </div>
        <!-- Keep access controls beside the accordion button so selecting never changes expansion. -->
        <div
          v-if="editable || tableAccess(table.table_asset_id) === 'exclude'"
          class="table-access-controls"
        >
          <label
            v-if="editable"
            class="table-access"
            title="Table exclusion takes precedence over all column decisions. Column choices are preserved and apply again when the table is included."
          >
            <span>Table access</span>
            <component
              :is="tableAccess(table.table_asset_id) === 'exclude' ? Ban : Check"
              aria-hidden="true"
            />
            <select
              aria-description="Table exclusion takes precedence over all column decisions. Column choices are preserved and apply again when the table is included."
              :aria-label="`Table access for ${schemaObject(revision, table).name ?? table.table_asset_id}`"
              :value="tableAccess(table.table_asset_id)"
              :disabled="busy"
              @change="
                emit(
                  'tableAccess',
                  table.table_asset_id,
                  ($event.target as HTMLSelectElement).value as 'include' | 'exclude',
                )
              "
            >
              <option value="include">Include</option>
              <option value="exclude">Exclude</option>
            </select>
          </label>
          <MarketplaceStatusBadge
            v-if="tableAccess(table.table_asset_id) === 'exclude'"
            label="Table excluded"
            tone="danger"
            title="No access to this table or its columns. Individual column decisions are preserved."
          />
        </div>
        <!-- Keep original snapshot identifiers readable without expanding the column editors. -->
        <div class="table-summary-details">
          <dl class="table-source-metadata">
            <dt>Qualified name</dt>
            <dd>
              <code class="table-qualified-name">{{
                schemaObject(revision, table).physicalName ?? 'Not captured'
              }}</code>
            </dd>
            <dt>Source URI</dt>
            <dd>
              <code class="table-source-uri">{{ table.canonical_location ?? 'Not captured' }}</code>
            </dd>
          </dl>
          <div class="table-summary" aria-label="Column decision counts">
            <span>{{ table.columns?.length ?? 0 }} requested</span
            ><span>{{ count(table.table_asset_id, 'include') }} included</span
            ><span>{{ count(table.table_asset_id, 'exclude') }} excluded</span
            ><span>{{ count(table.table_asset_id, 'mask') }} masked</span
            ><span
              v-if="
                policies.row_filters?.some(
                  (row) =>
                    row.table_asset_id === table.table_asset_id &&
                    row.data_product_id === productId,
                )
              "
              ><Filter aria-hidden="true" /> Row filter active</span
            >
          </div>
        </div>
        <MarketplaceStatusBadge
          v-if="requester && confidentialLabel(table)"
          class="table-confidential-warning"
          :label="confidentialLabel(table)"
          tone="warning"
        />
      </header>
      <div v-show="!collapsed.has(table.table_asset_id)" class="table-content">
        <!-- Name the bound table again so adjacent expanded cards retain their context. -->
        <h4 class="columns-heading">
          Columns in {{ schemaObject(revision, table).name ?? `Table ${table.table_asset_id}` }}
          <span>{{ table.columns?.length ?? 0 }}</span>
        </h4>
        <p v-if="!columns(table).length" class="schema-empty">No columns match these filters.</p>
        <table class="column-grid">
          <caption class="sr-only">
            Columns in
            {{
              schemaObject(revision, table).name ?? `Table ${table.table_asset_id}`
            }}
          </caption>
          <colgroup>
            <col class="column-name-track" />
            <col />
            <col class="column-classification-track" />
            <col class="column-decision-track" />
          </colgroup>
          <thead>
            <tr>
              <th scope="col">Column</th>
              <th scope="col">Type</th>
              <th scope="col">Classification</th>
              <th scope="col">Decision</th>
            </tr>
          </thead>
          <tbody
            v-for="column in columns(table)"
            :key="column.id"
            class="column-row"
            :class="`column-row--${policy(column.id)?.action ?? 'include'}`"
          >
            <tr class="column-values">
              <td class="column-identity">
                <a
                  class="text-link"
                  :href="`#assets/${column.id}`"
                  target="_blank"
                  rel="noopener noreferrer"
                  :aria-label="`View ${column.name} column details (opens in a new tab)`"
                  ><strong>{{ column.name }}</strong></a
                >
                <small v-if="column.description" class="column-description">{{
                  column.description
                }}</small>
              </td>
              <td class="column-type" data-label="Type">
                {{ column.type
                }}<template v-if="column.physicalType"> · {{ column.physicalType }}</template>
              </td>
              <td class="column-classification" data-label="Classification">
                <MarketplaceStatusBadge
                  :label="column.classification ?? 'UNCLASSIFIED'"
                  :tone="
                    requester &&
                    ['CONFIDENTIAL', 'HIGHLY_CONFIDENTIAL'].includes(column.classification ?? '')
                      ? 'warning'
                      : 'neutral'
                  "
                />
              </td>
              <td class="column-policy" data-label="Decision">
                <label v-if="editable" class="policy-select"
                  ><span class="sr-only">{{ column.name }} access</span
                  ><select
                    :aria-label="`${column.name} access`"
                    :value="policy(column.id)?.action"
                    :disabled="busy"
                    @change="
                      emit(
                        'action',
                        column.id,
                        ($event.target as HTMLSelectElement).value as ColumnPolicy['action'],
                      )
                    "
                  >
                    <option value="include">Include</option>
                    <option value="exclude">Exclude</option>
                    <option v-if="catalog?.length && column.type === 'string'" value="mask">
                      Mask
                    </option>
                  </select></label
                >
                <MarketplaceStatusBadge
                  v-else
                  class="column-decision"
                  :label="policy(column.id)?.action ?? 'include'"
                  :tone="
                    policy(column.id)?.action === 'exclude'
                      ? 'danger'
                      : policy(column.id)?.action === 'mask'
                        ? 'warning'
                        : 'success'
                  "
                />
              </td>
            </tr>
            <tr v-if="policy(column.id)?.action === 'mask'" class="column-mask-row">
              <td colspan="4">
                <div v-if="editable" class="mask-configuration">
                  <strong>Mask configuration · {{ column.name }}</strong>
                  <p>
                    Only server-approved transformations are available.
                    <template v-if="!requester"
                      >Explain this change in the addendum reason.</template
                    >
                  </p>
                  <p v-if="policy(column.id)?.masking_policy_id === 'redact'">
                    Full redaction requirement: replace the complete string with the configured
                    value during provisioning.
                  </p>
                  <label
                    >Approved masking policy<select
                      :disabled="busy || !editable"
                      :value="policy(column.id)?.masking_policy_id"
                      @change="emit('mask', column.id, ($event.target as HTMLSelectElement).value)"
                    >
                      <option
                        v-for="mask in catalog"
                        :key="`${mask.policy_id}:${mask.version}`"
                        :value="mask.policy_id"
                      >
                        {{ mask.policy_id }} v{{ mask.version }} → {{ mask.output_type }}
                      </option>
                      <option
                        v-if="!catalog?.length"
                        :value="policy(column.id)?.masking_policy_id ?? ''"
                      >
                        {{ policy(column.id)?.masking_policy_id }} v{{
                          policy(column.id)?.masking_policy_version
                        }}
                      </option>
                    </select></label
                  >
                  <label
                    >Replacement value<input
                      :disabled="busy || !editable"
                      :value="policy(column.id)?.parameters?.replacement ?? ''"
                      maxlength="255"
                      @input="
                        emit('replacement', column.id, ($event.target as HTMLInputElement).value)
                      " /></label
                  ><small
                    >Expected output: {{ policy(column.id)?.expected_output_type }} ·
                    {{ column.classification }}</small
                  >
                  <code v-if="policy(column.id)?.masking_policy_id === 'redact'" class="mask-intent"
                    >Intended output:
                    {{ JSON.stringify(policy(column.id)?.parameters?.replacement ?? '') }}</code
                  >
                </div>
                <!-- Readers see the saved transformation without disabled editing controls. -->
                <div
                  v-if="policy(column.id)?.action === 'mask' && !editable"
                  class="mask-configuration"
                >
                  <strong>Mask configuration · {{ column.name }}</strong>
                  <p>
                    {{ policy(column.id)?.masking_policy_id }}
                    v{{ policy(column.id)?.masking_policy_version }} · Expected output:
                    {{ policy(column.id)?.expected_output_type }}
                  </p>
                  <pre class="mask-intent">{{
                    JSON.stringify(policy(column.id)?.parameters ?? {}, null, 2)
                  }}</pre>
                  <p v-if="policy(column.id)?.reason">{{ policy(column.id)?.reason }}</p>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
        <slot name="filters" :table="table" />
        <footer v-if="editable" class="table-actions">
          <button
            class="button button-secondary"
            type="button"
            :disabled="busy"
            @click="emit('addFilter', table.table_asset_id)"
          >
            <Filter aria-hidden="true" /> Add table row filter
          </button>
        </footer>
      </div>
    </section>
  </div>
</template>
<style scoped>
.schema-explorer {
  container-type: inline-size;
  min-width: 0;
}
.schema-tools,
.schema-search,
.table-summary,
.table-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.schema-tools {
  padding: var(--space-3);
}
.schema-search {
  flex: 1;
  min-width: 0;
}
.schema-search input {
  width: 100%;
}
.schema-explorer input,
.schema-explorer select {
  min-width: 0;
  max-width: 100%;
  padding: var(--space-1) var(--space-2);
  min-height: var(--space-5);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-caption);
}
.schema-explorer svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  flex-shrink: 0;
}
/* The summary, bound columns and actions form one enclosed table card. */
.schema-table {
  overflow: hidden;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
/* Separate neighboring table blocks without adding space within their column editors. */
.schema-table + .schema-table {
  margin-block-start: var(--space-1);
}
.schema-table--expanded .schema-table-heading {
  border-bottom: var(--border-width) solid var(--border-subtle);
}
/* Stable summary columns align classifications and decisions despite uneven table names. */
.schema-table-heading {
  display: grid;
  grid-template-columns:
    minmax(0, 1fr) var(--table-date-width)
    calc(var(--table-action-width) + var(--table-navigation-width));
  align-items: start;
  gap: var(--space-2) var(--space-3);
  padding: var(--space-3);
  background: var(--bg-canvas);
}
.table-classification {
  padding-block: var(--space-1);
  grid-column: 2;
  justify-self: start;
}
.table-classification :deep(.marketplace-status-badge) {
  max-width: 100%;
  white-space: normal;
  overflow-wrap: anywhere;
}
.table-confidential-warning {
  grid-column: 1 / -1;
  justify-self: start;
}
.schema-table-heading--excluded {
  box-shadow: inset var(--border-width) 0 var(--status-danger);
}
.table-access {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto var(--table-navigation-width);
  align-items: center;
  width: 100%;
  gap: var(--space-1);
  font-size: var(--font-size-caption);
  color: var(--fg-secondary);
}
.table-access-controls {
  padding-block: var(--space-1);
  grid-column: 3;
  min-width: 0;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
  width: 100%;
}
.table-access select:focus-visible {
  outline: var(--border-width) solid var(--focus-ring);
  outline-offset: var(--space-1);
}
/* Align glyphs to the first title line while keeping a full keyboard and touch target. */
.table-toggle {
  display: flex;
  flex: 0 0 auto;
  align-items: start;
  gap: var(--space-2);
  min-width: 0;
  min-height: var(--form-select-height);
  padding: calc(
      var(--space-1) +
        (var(--font-size-body) * var(--line-height-body) - var(--icon-size-control)) / 2
    )
    0;
  border: 0;
  background: transparent;
  color: var(--fg-heading);
  text-align: left;
  font: inherit;
  font-size: var(--font-size-small);
  cursor: pointer;
}
.table-heading-identity {
  display: flex;
  align-items: start;
  gap: var(--space-2);
  min-width: 0;
}
.table-identity {
  padding-block: var(--space-1);
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: var(--space-1) var(--space-3);
  min-width: 0;
}
.table-identity small {
  min-width: 0;
  font-size: var(--font-size-small);
  overflow-wrap: anywhere;
  font-weight: normal;
  color: var(--fg-secondary);
}
.schema-explorer .text-link {
  font-size: inherit;
  line-height: inherit;
  overflow-wrap: anywhere;
}
/* Identifiers retain their original separators and wrap instead of being truncated. */
.table-summary-details {
  grid-column: 1 / -1;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  align-items: end;
  gap: var(--space-2) var(--space-4);
  min-width: 0;
}
.table-source-metadata {
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  gap: var(--space-1) var(--space-5);
  min-width: 0;
  margin: 0;
  font-size: var(--font-size-caption);
}
.table-source-metadata dt {
  color: var(--fg-secondary);
}
.table-source-metadata dd {
  margin: 0;
}
.table-source-metadata code {
  font-family: monospace;
  font-size: inherit;
  color: var(--fg-primary);
  white-space: normal;
  overflow-wrap: anywhere;
}
.table-summary {
  flex-wrap: wrap;
  gap: var(--space-1);
  max-width: 100%;
  justify-self: end;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.table-summary > span + span::before {
  content: '·';
}
/* Container widths reflect the actual editor space in both pages and approval dialogs. */
@container (min-width: 64rem) {
  .table-summary-details {
    grid-template-columns: minmax(0, 1fr) auto;
  }
}
@container (max-width: 48rem) {
  .schema-table-heading {
    grid-template-columns: minmax(0, 1fr) calc(
        var(--table-action-width) + var(--table-navigation-width)
      );
  }
  .table-heading-identity {
    grid-column: 1 / -1;
  }
  .table-classification {
    grid-column: 1;
  }
  .table-access-controls {
    grid-column: 2;
  }
}
@container (max-width: 32rem) {
  .schema-table-heading {
    grid-template-columns: minmax(0, 1fr);
  }
  .table-access-controls {
    grid-column: 1;
  }
  .table-source-metadata {
    column-gap: var(--space-2);
  }
}
.table-summary span {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
}
/* The inset rule connects each column and row-filter editor to its table identity. */
.table-content {
  min-width: 0;
  margin: var(--space-4);
  padding-inline-start: var(--space-3);
  border-inline-start: calc(var(--border-width) * 2) solid var(--border-default);
}
.columns-heading {
  margin: 0 0 var(--space-2);
  font-size: var(--font-size-small);
  color: var(--fg-heading);
  overflow-wrap: anywhere;
}
.columns-heading span {
  margin-inline-start: var(--space-2);
  color: var(--fg-secondary);
}
.column-grid {
  width: 100%;
  table-layout: fixed;
  border-collapse: collapse;
  font-size: var(--font-size-caption);
}
.column-name-track {
  width: 38%;
}
.column-classification-track {
  width: var(--table-date-width);
}
.column-decision-track {
  width: var(--table-navigation-width);
}
.column-grid th,
.column-grid td {
  padding: var(--space-1) var(--space-2);
  border-bottom: var(--border-width) solid var(--border-subtle);
  text-align: start;
  vertical-align: top;
  overflow-wrap: anywhere;
}
.column-grid th {
  color: var(--fg-secondary);
  font-weight: var(--font-weight-semibold);
}
.column-classification :deep(.marketplace-status-badge) {
  max-width: 100%;
  white-space: normal;
  overflow-wrap: anywhere;
}
.column-type {
  color: var(--fg-secondary);
}
.column-row--exclude {
  background: var(--revision-deleted-background);
}
.column-row--exclude .column-identity strong {
  text-decoration: line-through;
  color: var(--revision-deleted-color);
}
.column-row--mask {
  background: var(--status-warning-bg);
}
.column-description {
  display: block;
  margin-block-start: var(--space-1);
  color: var(--fg-secondary);
}
.policy-select select {
  width: 100%;
  font-weight: var(--font-weight-semibold);
}
.mask-configuration {
  grid-column: 1 / -1;
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--space-2);
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
}
.mask-configuration > strong,
.mask-configuration > p,
.mask-configuration > small {
  grid-column: 1 / -1;
}
.mask-configuration p {
  margin: 0;
  color: var(--fg-secondary);
}
.mask-configuration label {
  display: grid;
  gap: var(--space-1);
}
.mask-intent {
  grid-column: 1 / -1;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}
.table-actions {
  flex-wrap: wrap;
  justify-content: end;
  padding: var(--space-3);
}
.table-actions .button {
  min-height: 0;
  padding: var(--space-2);
  font-size: var(--font-size-caption);
}
.schema-empty {
  padding: var(--space-3);
  color: var(--fg-secondary);
}
/* Stack a column's metadata within the card rather than introducing sideways scrolling. */
@container (max-width: 48rem) {
  .column-grid,
  .column-grid tbody,
  .column-grid td {
    display: block;
  }
  .column-grid colgroup {
    display: none;
  }
  .column-grid thead {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }
  .column-values {
    display: grid;
    grid-template-columns: minmax(0, 1fr) var(--table-navigation-width);
    border-bottom: var(--border-width) solid var(--border-subtle);
  }
  .column-grid td {
    min-width: 0;
    border-bottom: 0;
  }
  .column-identity {
    grid-column: 1 / -1;
  }
  .column-type,
  .column-classification {
    grid-column: 1;
  }
  .column-policy {
    grid-column: 2;
    grid-row: 2 / 4;
  }
  .column-grid td[data-label]::before {
    display: block;
    margin-block-end: var(--space-1);
    color: var(--fg-secondary);
    content: attr(data-label);
  }
  .column-mask-row {
    display: block;
  }
}
@media (max-width: 720px) {
  .schema-explorer select,
  .schema-explorer input,
  .table-actions .button,
  .table-toggle {
    min-height: var(--form-select-height);
  }
  .schema-tools {
    flex-wrap: wrap;
  }
  .schema-search {
    flex-basis: 100%;
  }
  .mask-configuration {
    grid-template-columns: 1fr;
  }
}
</style>

<script setup lang="ts">
import { computed, ref } from 'vue';
import {
  CircleAlert,
  CircleCheck,
  CircleX,
  Database,
  TriangleAlert,
  Copy,
  Layers,
  X,
} from '@lucide/vue';
import type { ScanHistoryRead } from '../../services/sourceOperationHistory';
import SourceLineageOutcome from './SourceLineageOutcome.vue';
import SourceSqlWarehouseOutcome from './SourceSqlWarehouseOutcome.vue';
import SourceScanScopeReport from './SourceScanScopeReport.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import { scanStatus, scanTone } from './scanHistory';
import {
  operationName,
  operationTimestamp,
  operationDuration,
  operationRequester,
  operationOrigin,
  operationNumber,
  operationSeconds,
  diagnosticTitle,
  diagnosticStage,
} from './operationHistory';
import './source-operation-detail.css';
const props = defineProps<{
  operation: ScanHistoryRead;
  settingsAvailable?: boolean;
  sourceName?: string;
}>();
const emit = defineEmits<{ close: []; settings: [] }>();
const copied = ref('');
const missingAssessed = ref(false);
const listing = computed(() => props.operation.operation === 'catalog_listing');
const metadata = computed(
  () =>
    props.operation.operation === 'metadata_scan' &&
    props.operation.connector_type !== 'databricks_sql_warehouse',
);
const successfulMetadata = computed(() => metadata.value && props.operation.status === 'succeeded');
const lineageExtraction = computed(() => props.operation.operation === 'lineage_extraction');
const successfulLineage = computed(
  () => lineageExtraction.value && props.operation.status === 'succeeded',
);
// Only a completed listing with recorded measurements can claim that catalogs were returned.
const successfulListing = computed(
  () =>
    listing.value &&
    props.operation.status === 'succeeded' &&
    props.operation.inventory_complete !== false &&
    'catalogs_discovered' in props.operation.counts,
);
// An empty diagnostic list alone does not prove that error and warning totals were recorded.
const noDiagnostics = computed(
  () => props.operation.errors === 0 && props.operation.warnings === 0,
);

// Specific guidance is justified only when the retained request proves this unsupported Unity scope.
const invalidDatabaseScope = computed(() => {
  const operation = props.operation;
  const requested = operation.context.requested_scope;
  const databases =
    operation.effective_scope?.databases ??
    (requested && typeof requested === 'object' && !Array.isArray(requested)
      ? requested.databases
      : null);
  return (
    operation.connector_type.includes('unity') &&
    operation.error_code === 'invalid_configuration' &&
    Array.isArray(databases) &&
    databases.length > 0
  );
});
// The short summary never turns missing evidence into measured zero or an unchanged-inventory claim.
const recorded = computed(() => Object.keys(props.operation.counts).length > 0);
const empty = computed(() => {
  const measurements = Object.entries(props.operation.counts).filter(
    ([key]) => key !== 'containers_excluded',
  );
  return (
    !lineageExtraction.value &&
    !listing.value &&
    measurements.length > 0 &&
    measurements.every(([, value]) => value === 0)
  );
});
const metrics = computed(() => {
  if (metadata.value) {
    return [
      { key: 'assets_discovered', label: 'Observed' },
      { key: 'assets_created', label: 'Created' },
      { key: 'assets_updated', label: 'Updated' },
      { key: 'assets_unchanged', label: 'Unchanged' },
      { key: 'assets_marked_missing', label: 'Marked missing' },
    ].map(({ key, label }) => ({
      key,
      label,
      value:
        key === 'assets_marked_missing' &&
        !missingAssessed.value &&
        props.operation.counts[key] === 0
          ? undefined
          : props.operation.counts[key],
    }));
  }
  const keys = lineageExtraction.value
    ? ['relationships_created']
    : listing.value
      ? ['catalogs_discovered']
      : props.operation.connector_type.includes('unity')
        ? [
            'catalogs_discovered',
            'schemas_discovered',
            'tables_discovered',
            'views_discovered',
            'columns_discovered',
          ]
        : props.operation.connector_type === 'mongodb'
          ? ['databases_discovered', 'collections_discovered', 'fields_discovered']
          : [
              'databases_discovered',
              'schemas_discovered',
              'tables_discovered',
              'views_discovered',
              'columns_discovered',
            ];
  return keys
    .filter((key) => key in props.operation.counts)
    .map((key) => ({
      key,
      label: listing.value
        ? 'Catalogs returned'
        : key.replace(/_discovered$/, '').replace(/_/g, ' '),
      value: props.operation.counts[key],
    }));
});
const noticeTitle = computed(() =>
  lineageExtraction.value
    ? props.operation.status === 'failed'
      ? 'Lineage extraction failed'
      : props.operation.status === 'partially_succeeded'
        ? 'Some lineage could not be collected'
        : 'Lineage extraction completed'
    : invalidDatabaseScope.value
      ? 'Scan could not start'
      : props.operation.status === 'failed'
        ? listing.value
          ? 'Catalog listing failed'
          : 'Scan failed'
        : props.operation.status === 'partially_succeeded'
          ? 'Some metadata could not be retrieved'
          : 'Operation details',
);
const noticeMessage = computed(() =>
  invalidDatabaseScope.value
    ? 'This request used a database scope. Unity Catalog requires a catalog scope.'
    : props.operation.message ||
      (props.operation.inventory_complete === false
        ? 'Observed results are available, but the inventory is incomplete.'
        : ''),
);
// Copy support references without exposing provider credentials or individual object messages.
async function copyCorrelation() {
  if (!props.operation.correlation_id) return;
  try {
    await navigator.clipboard.writeText(props.operation.correlation_id);
    copied.value = 'Correlation ID copied';
  } catch {
    copied.value = 'Copy the correlation ID from Support details.';
  }
}
</script>
<template>
  <div class="source-operation-detail">
    <header class="sod-header">
      <div>
        <div class="sod-title">
          <h2 id="scan-operation-title">
            {{ operationName(operation.operation, operation.connector_type) }} #{{
              operation.run_id ?? operation.id
            }}
          </h2>
          <MarketplaceStatusBadge
            :label="scanStatus(operation.status)"
            :tone="scanTone(operation.status)"
          />
        </div>
        <p>{{ sourceName || `Source #${operation.source_system_id}` }}</p>
      </div>
      <button type="button" class="sod-close" aria-label="Close details" @click="emit('close')">
        <X aria-hidden="true" :size="20" />
      </button>
    </header>
    <div class="sod-body" role="region" tabindex="0" aria-label="Operation detail content">
      <section
        v-if="
          successfulListing ||
          successfulLineage ||
          successfulMetadata ||
          noticeMessage ||
          operation.status === 'failed'
        "
        class="sod-notice"
        :class="
          successfulListing || successfulLineage || successfulMetadata
            ? 'sod-notice--success'
            : operation.status === 'failed'
              ? 'sod-notice--error'
              : 'sod-notice--warning'
        "
        aria-label="Operation outcome"
      >
        <component
          :is="
            successfulListing || successfulLineage || successfulMetadata ? CircleCheck : CircleAlert
          "
          :size="28"
          aria-hidden="true"
        />
        <div>
          <h3>
            {{
              successfulListing
                ? 'Catalog listing completed'
                : successfulMetadata
                  ? 'Metadata scan completed'
                  : noticeTitle
            }}
          </h3>
          <p v-if="successfulListing">
            {{ operationNumber(operation.counts.catalogs_discovered) }} catalogs returned. No
            metadata was imported.
          </p>
          <p v-else-if="successfulLineage">
            Only lineage relationships were processed. The existing Asset hierarchy is unchanged.
          </p>
          <p v-else-if="successfulMetadata">
            Committed metadata results are shown below; unavailable measurements and incomplete
            absence assessments remain explicit.
          </p>
          <p v-else>{{ noticeMessage }}</p>
          <p v-if="listing && operation.status === 'failed'">
            No inventory was published. The previous inventory remains unchanged.
          </p>
        </div>
      </section>
      <div class="sod-facts">
        <section class="sod-card">
          <h3>Timing</h3>
          <dl>
            <div
              v-for="fact in [
                ['Requested', operationTimestamp(operation.requested_at)],
                ['Started', operationTimestamp(operation.started_at)],
                ['Finished', operationTimestamp(operation.completed_at)],
              ]"
              :key="fact[0]"
            >
              <dt>{{ fact[0] }}</dt>
              <dd>{{ fact[1] }}</dd>
            </div>
          </dl>
        </section>
        <section class="sod-card">
          <h3>Request</h3>
          <dl>
            <div>
              <dt>Origin</dt>
              <dd>{{ operationOrigin(operation.origin) }}</dd>
            </div>
            <div>
              <dt>Requested by</dt>
              <dd>{{ operationRequester(operation) }}</dd>
            </div>
            <div>
              <dt>Queue / execution</dt>
              <dd>
                {{ operationSeconds(operation.queue_seconds) }} / {{ operationDuration(operation) }}
              </dd>
            </div>
          </dl>
        </section>
      </div>
      <section class="sod-card sod-results">
        <h3>Results</h3>
        <div v-if="empty || !recorded" class="sod-result-message">
          <Layers :size="28" aria-hidden="true" />
          <div>
            <strong>{{
              empty
                ? ['queued', 'running'].includes(operation.status)
                  ? 'No metadata imported yet'
                  : 'No metadata imported'
                : listing
                  ? 'Inventory unavailable'
                  : 'Results not recorded'
            }}</strong>
            <p v-if="empty && operation.status === 'failed'">
              No metadata changes were recorded. Existing inventory is unchanged.
            </p>
            <p v-else-if="empty">
              {{
                operation.no_op_reason
                  ? operation.no_op_reason.replace(/_/g, ' ')
                  : 'No metadata changes were recorded for this operation.'
              }}
            </p>
            <p v-else>Result measurements are unavailable for this operation.</p>
          </div>
        </div>
        <dl v-else class="sod-metrics" :class="{ 'sod-metrics--metadata': metadata }">
          <div v-for="metric in metrics" :key="metric.key">
            <Database :size="24" aria-hidden="true" />
            <dt>{{ metric.label }}</dt>
            <dd>
              {{
                metric.value == null && metadata
                  ? metric.key === 'assets_marked_missing'
                    ? 'Not assessed'
                    : 'Not recorded'
                  : operationNumber(metric.value)
              }}
            </dd>
          </div>
          <div v-if="metadata">
            <TriangleAlert :size="24" aria-hidden="true" />
            <dt>Issues</dt>
            <dd>
              {{
                operation.errors == null || operation.warnings == null
                  ? 'Not recorded'
                  : operationNumber(operation.errors + operation.warnings)
              }}
            </dd>
          </div>
          <div
            v-for="signal in metadata
              ? []
              : [
                  { label: 'Errors', value: operation.errors, icon: CircleX },
                  { label: 'Warnings', value: operation.warnings, icon: TriangleAlert },
                ]"
            :key="signal.label"
          >
            <component :is="signal.icon" :size="24" aria-hidden="true" />
            <dt>{{ signal.label }}</dt>
            <dd>{{ operationNumber(signal.value) }}</dd>
          </div>
        </dl>
        <p v-if="metadata && !empty && recorded" class="sod-note sod-muted">
          Metadata Assets, not source rows. Observed counts successfully applied metadata. Missing
          totals cover assessed scopes only.
        </p>
        <details v-if="recorded && !empty" class="sod-counter-details">
          <summary>All recorded counters</summary>
          <dl>
            <div v-for="(value, key) in operation.counts" :key="key">
              <dt>{{ String(key).replace(/_/g, ' ') }}</dt>
              <dd>{{ operationNumber(value) }}</dd>
            </div>
          </dl>
        </details>
      </section>
      <SourceScanScopeReport
        v-if="metadata && operation.run_id != null"
        :key="operation.id"
        :source-id="operation.source_system_id"
        :operation-id="operation.id"
        @assessment="missingAssessed = $event"
      />
      <details class="sod-disclosure">
        <summary>
          <strong>Grouped diagnostics</strong>
          <span
            >{{ operationNumber(operation.errors) }}
            {{ operation.errors === 1 ? 'error' : 'errors' }} ·
            {{ operationNumber(operation.warnings) }}
            {{ operation.warnings === 1 ? 'warning' : 'warnings' }}</span
          >
        </summary>
        <div class="sod-disclosure-content">
          <article
            v-for="diagnostic in operation.diagnostics"
            :key="`${diagnostic.stage}-${diagnostic.severity}-${diagnostic.code}`"
            class="sod-card sod-diagnostic"
          >
            <header>
              <MarketplaceStatusBadge
                :label="diagnostic.severity === 'error' ? 'Error' : 'Warning'"
                :tone="diagnostic.severity === 'error' ? 'danger' : 'warning'"
              />
              <div>
                <h4>{{ diagnosticTitle(diagnostic.code) }}</h4>
                <code>{{ diagnostic.code }}</code>
              </div>
            </header>
            <p class="sod-diagnostic-meta">
              Stage: {{ diagnosticStage(diagnostic.stage) }} <span>·</span> Occurrences:
              {{ operationNumber(diagnostic.occurrences) }}
            </p>
            <p>
              {{
                invalidDatabaseScope && diagnostic.code === 'invalid_configuration'
                  ? 'A database selection is not supported by this connector.'
                  : diagnostic.message
              }}
            </p>
            <div class="sod-resolution">
              <strong>How to resolve</strong>
              <ol v-if="invalidDatabaseScope && diagnostic.code === 'invalid_configuration'">
                <li>Select one or more Unity Catalog catalogs.</li>
                <li>Remove the database scope and start a new scan.</li>
              </ol>
              <p v-else>{{ diagnostic.action }}</p>
            </div>
          </article>
          <div
            v-if="!operation.diagnostics.length"
            class="sod-diagnostics-empty"
            :class="{ 'sod-diagnostics-empty--success': noDiagnostics }"
          >
            <CircleCheck v-if="noDiagnostics" :size="24" aria-hidden="true" />
            <span>{{
              noDiagnostics
                ? operation.runtime_lineage_result
                  ? 'No metadata errors or warnings recorded.'
                  : 'No errors or warnings recorded.'
                : 'No grouped diagnostics recorded.'
            }}</span>
          </div>
          <div v-if="!operation.diagnostics.length && operation.action" class="sod-resolution">
            <strong>How to resolve</strong>
            <p>{{ operation.action }}</p>
          </div>
        </div>
      </details>
      <section
        v-if="lineageExtraction && operation.lineage_result"
        aria-label="Declared lineage"
        class="sod-card"
      >
        <h3>Declared lineage</h3>
        <SourceLineageOutcome :outcome="operation.lineage_result" />
      </section>
      <section
        v-if="operation.runtime_lineage_result"
        aria-label="Runtime lineage"
        class="sod-card"
      >
        <h3>Runtime lineage</h3>
        <SourceLineageOutcome :outcome="operation.runtime_lineage_result" />
      </section>
      <section
        v-if="operation.sql_warehouse_result"
        class="sod-card"
        :aria-label="
          operation.operation === 'lineage_extraction'
            ? 'Lineage extraction'
            : 'SQL Warehouse enrichment'
        "
      >
        <h3>
          {{
            operation.operation === 'lineage_extraction'
              ? 'Lineage extraction'
              : 'Databricks SQL Warehouse enrichment'
          }}
        </h3>
        <SourceSqlWarehouseOutcome
          :outcome="operation.sql_warehouse_result"
          :lineage="operation.operation === 'lineage_extraction'"
        />
      </section>
      <details class="sod-disclosure">
        <summary>
          <strong>Scope &amp; configuration</strong
          ><span
            >{{
              operation.connector_type.includes('unity')
                ? 'Unity Catalog'
                : operation.connector_type
            }}
            · {{ listing ? 'Catalog names only' : 'Configuration captured at request time' }}</span
          >
        </summary>
        <div class="sod-disclosure-content">
          <p>Connector: {{ operation.connector_type }}</p>
          <p>Configuration revision: {{ operation.configuration_revision || 'Not recorded' }}</p>
          <p>Application revision: {{ operation.application_revision || 'Not recorded' }}</p>
          <pre>{{
            JSON.stringify(
              { scope: operation.effective_scope, context: operation.context },
              null,
              2,
            )
          }}</pre>
        </div>
      </details>
      <div class="sod-support">
        <details class="sod-disclosure">
          <summary>
            <strong>Support details</strong
            ><span
              >Operation #{{ operation.id
              }}<template v-if="operation.run_id != null">
                · Run {{ operation.run_id }}</template
              ></span
            >
          </summary>
          <div class="sod-disclosure-content">
            <p>Correlation ID: {{ operation.correlation_id || 'Not recorded' }}</p>
          </div>
        </details>
      </div>
      <p class="sod-muted sod-note">
        Diagnostics are grouped signals. Individual object messages are not stored.
      </p>
      <p class="sr-only" role="status">{{ copied }}</p>
    </div>
    <footer class="sod-footer">
      <button
        v-if="operation.correlation_id"
        class="sod-copy"
        type="button"
        @click="copyCorrelation"
      >
        <Copy :size="18" aria-hidden="true" /> Copy correlation ID
      </button>
      <div class="sod-footer-actions">
        <button
          v-if="settingsAvailable && ['failed', 'partially_succeeded'].includes(operation.status)"
          type="button"
          class="button button-secondary sod-settings"
          @click="emit('settings')"
        >
          View source settings
        </button>
        <button type="button" class="button button-secondary" @click="emit('close')">Close</button>
      </div>
    </footer>
  </div>
</template>

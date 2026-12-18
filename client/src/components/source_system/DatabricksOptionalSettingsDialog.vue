<script setup lang="ts">
import { computed, ref, useId } from 'vue';
import { ChevronRight } from '@lucide/vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import SqlWarehouseOptions from './SqlWarehouseOptions.vue';
import type { OptionValues } from './connectorOptions';
import type { RuntimeLineageTestResult } from '../../services/generated/runtime_lineage_test_result';
import type { SourceLineageSettings } from '../../services/generated/source_lineage_settings';
const props = defineProps<{
  options: OptionValues;
  lineage: SourceLineageSettings;
  rate: number | string;
  scheduled: boolean;
  interval: number;
  native?: boolean;
  runtimeTesting?: boolean;
  runtimeReady?: boolean;
  runtimeResult?: RuntimeLineageTestResult | null;
  runtimeError?: string;
}>();
const emit = defineEmits<{
  close: [];
  'test-runtime': [options: OptionValues];
  save: [
    options: OptionValues,
    lineage: SourceLineageSettings,
    rate: number | string,
    scheduled: boolean,
    interval: number,
  ];
}>();
// Dialog edits stay private until Save settings; closing never changes the Source form or its saved credential.
const options = ref<OptionValues>({ ...props.options });
const declared = ref(props.lineage.import_lineage);
const rate = ref(props.rate);
const scheduled = ref(props.scheduled);
const interval = ref(props.interval);
const form = ref<HTMLFormElement>();
const warehouseSection = ref<HTMLDetailsElement>();
const formId = useId();
const error = ref('');
const bounds = [
  ['sql_lineage_lookback_days', 30, 1, 365],
  ['sql_audit_lookback_days', 7, 1, 90],
  ['sql_audit_retention_days', 30, 1, 365],
  ['sql_statement_timeout_seconds', 300, 10, 900],
  ['sql_maximum_rows', 50000, 500, 1000000],
  ['sql_file_maximum_depth', 10, 1, 100],
  ['sql_file_maximum_files', 10000, 1, 1000000],
] as const;
// Summaries reflect the current draft so collapsed sections still show what will be saved.
const warehouseSummary = computed(() => {
  const lineage = options.value.import_runtime_lineage ? 'on' : 'off';
  if (props.native) return `SQL warehouse required · Runtime lineage ${lineage}`;
  if (!options.value.sql_enrichment_enabled && !options.value.import_runtime_lineage) {
    return 'SQL enrichment and runtime lineage are off';
  }
  const enrichment = options.value.sql_enrichment_enabled ? 'on' : 'off';
  return `SQL enrichment ${enrichment} · Runtime lineage ${lineage}`;
});
const scanSummary = computed(() => {
  if (!scheduled.value) return 'Automatic scans are off';
  const minutes = Number(interval.value);
  if (!Number.isInteger(minutes) || minutes < 1) return 'Automatic scans are on';
  const amount = minutes % 60 === 0 ? minutes / 60 : minutes;
  const unit = minutes % 60 === 0 ? 'hour' : 'minute';
  return `Automatic scans every ${amount} ${unit}${amount === 1 ? '' : 's'}`;
});
function revealInvalidField(event: Event) {
  // Reveal the field before the browser focuses it and displays its validation message.
  const field = event.target;
  const section = field instanceof HTMLElement ? field.closest('details') : null;
  if (section) section.open = true;
}
function save() {
  // Invalid warehouse settings should be visible when the administrator corrects them.
  error.value = '';
  // Hidden limits retain their values and validation; disabling a capability cannot bypass its saved constraints.
  const valid = bounds.every(([key, fallback, min, max]) => {
    const value = Number(options.value[key] ?? fallback);
    return Number.isInteger(value) && value >= min && value <= max;
  });
  if (!valid) {
    if (warehouseSection.value) warehouseSection.value.open = true;
    error.value =
      'Review the extraction limits. Enable the associated option to correct any hidden invalid values.';
    return;
  }
  if (
    options.value.import_runtime_lineage &&
    options.value.sql_table_lineage === false &&
    options.value.sql_column_lineage === false
  ) {
    if (warehouseSection.value) warehouseSection.value.open = true;
    error.value = 'Select observed table or column lineage before enabling runtime lineage.';
    return;
  }
  if (!form.value?.reportValidity()) return;
  emit(
    'save',
    { ...options.value },
    declared.value === props.lineage.import_lineage
      ? { ...props.lineage }
      : { import_lineage: declared.value, provider: 'native', fixture: null },
    rate.value,
    scheduled.value,
    interval.value,
  );
}
</script>
<template>
  <MarketplaceDialog
    class="databricks-settings-dialog"
    title="Optional settings"
    :description="native ? 'Databricks' : 'Unity Catalog (REST)'"
    wide
    @close="emit('close')"
  >
    <form :id="formId" ref="form" @submit.prevent="save" @invalid.capture="revealInvalidField">
      <p v-if="error" role="alert" class="glossary-form-message--error">{{ error }}</p>
      <!-- REST collection is visible first so setup can be reviewed without opening advanced controls. -->
      <details class="settings-section" open>
        <summary>
          <ChevronRight aria-hidden="true" />
          <span class="settings-section-title">REST metadata</span>
        </summary>
        <div class="settings-section-body">
          <label class="rest-check"
            ><input id="unity-import-lineage" v-model="declared" type="checkbox" />Import declared
            lineage</label
          >
          <label class="rest-check"
            ><input
              id="source-option-include_view_definitions"
              type="checkbox"
              :checked="!!options.include_view_definitions"
              @change="
                options.include_view_definitions = ($event.target as HTMLInputElement).checked
              "
            />Collect view definitions</label
          >
          <label class="rest-check"
            ><input
              id="source-option-include_volumes"
              type="checkbox"
              :checked="!!options.include_volumes"
              @change="options.include_volumes = ($event.target as HTMLInputElement).checked"
            />Scan volumes and files</label
          >
        </div>
      </details>

      <!-- Keep runtime checks and execution limits next to their SQL Warehouse settings. -->
      <details ref="warehouseSection" class="settings-section">
        <summary>
          <ChevronRight aria-hidden="true" />
          <span>
            <span class="settings-section-title">SQL Warehouse &amp; lineage</span>
            <span class="settings-section-description">{{ warehouseSummary }}</span>
          </span>
        </summary>
        <div class="settings-section-body">
          <SqlWarehouseOptions v-model="options" :native="native">
            <p
              v-if="
                (options.sql_enrichment_enabled || options.import_runtime_lineage) &&
                !options.sql_warehouse_id
              "
              class="glossary-form-message"
            >
              Enter a SQL warehouse ID in the connection settings before saving the connection.
            </p>
            <button
              type="button"
              class="secondary-button runtime-test"
              :disabled="
                !options.import_runtime_lineage ||
                !options.sql_warehouse_id ||
                !runtimeReady ||
                runtimeTesting
              "
              @click="emit('test-runtime', { ...options })"
            >
              {{ runtimeTesting ? 'Testing runtime lineage…' : 'Test runtime lineage' }}
            </button>
            <p v-if="runtimeResult || runtimeError" role="status" class="glossary-form-message">
              {{
                runtimeResult ? runtimeResult.message + ' ' + runtimeResult.action : runtimeError
              }}
            </p>
          </SqlWarehouseOptions>
        </div>
      </details>

      <!-- Scan frequency and request rate can be adjusted independently of collection options. -->
      <details class="settings-section">
        <summary>
          <ChevronRight aria-hidden="true" />
          <span>
            <span class="settings-section-title">Scan controls</span>
            <span class="settings-section-description">{{ scanSummary }}</span>
          </span>
        </summary>
        <div class="settings-section-body scan-controls">
          <label class="compact-field"
            ><span>Request starts per second</span
            ><input
              id="source-request-rate"
              v-model.number="rate"
              class="glossary-form-control"
              type="number"
              min="0.1"
              max="1000"
              step="any"
              placeholder="Operator default"
            /><span class="unit">requests / sec</span></label
          >
          <p>Leave blank to use the operator default (initially 10).</p>
          <label class="rest-check"
            ><input id="unity-automatic-scans" v-model="scheduled" type="checkbox" />Enable
            automatic scans</label
          >
          <label class="compact-field"
            ><span>Polling interval</span
            ><input
              id="source-scan-interval"
              v-model.number="interval"
              class="glossary-form-control"
              type="number"
              required
              min="1"
              max="2147483647"
              :disabled="!scheduled"
            /><span class="unit">minutes</span></label
          >
        </div>
      </details>
    </form>
    <template #footer>
      <button type="button" class="secondary-button" @click="emit('close')">Cancel</button>
      <button type="submit" :form="formId" class="save-button">Save settings</button>
    </template>
  </MarketplaceDialog>
</template>
<style scoped src="../shared/editor-form.css"></style>
<style scoped>
.databricks-settings-dialog {
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  box-shadow: var(--shadow-xs);
}
.databricks-settings-dialog :deep(.tag-dialog__heading) {
  border-bottom: var(--border-width) solid var(--border-default);
  margin-bottom: var(--space-4);
}
.databricks-settings-dialog :deep(.tag-dialog__heading h2) {
  font-size: var(--font-size-page-title);
}
.databricks-settings-dialog form {
  display: grid;
  min-width: 0;
  gap: var(--space-4);
}

/* Neutral headers keep the three settings groups easy to scan in either theme. */
.settings-section {
  overflow: clip;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
}
.settings-section summary {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  border-radius: inherit;
  background: var(--bg-canvas);
  cursor: pointer;
  list-style: none;
}
.settings-section summary::-webkit-details-marker {
  display: none;
}
.settings-section summary:hover {
  box-shadow: inset 0 0 0 var(--border-width) var(--border-hover);
}
.settings-section summary:focus-visible {
  outline: var(--border-width) solid var(--focus-ring);
  outline-offset: calc(-1 * var(--border-width));
}
.settings-section summary svg {
  flex: none;
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  margin-top: var(--space-1);
}
.settings-section[open] > summary {
  border-end-start-radius: 0;
  border-end-end-radius: 0;
}
.settings-section[open] > summary svg {
  transform: rotate(90deg);
}
.settings-section-title,
.settings-section-description {
  display: block;
}
.settings-section-title {
  color: var(--fg-heading);
  font-weight: var(--font-weight-semibold);
}
.settings-section-description {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.settings-section-body {
  display: grid;
  gap: var(--space-3);
  padding: var(--space-4);
}
.rest-check {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--font-size-small);
}
.scan-controls p {
  margin: 0;
}
.scan-controls p,
.unit {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.compact-field {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
  font-size: var(--font-size-small);
}
.compact-field input {
  width: calc(var(--space-9) * 3);
  min-height: var(--space-7);
  height: var(--space-7);
  padding-inline: var(--space-2);
}
@media (max-width: 700px) {
  .databricks-settings-dialog :deep(.tag-dialog__heading h2) {
    font-size: var(--font-size-section-title);
  }
  .compact-field {
    align-items: start;
  }
  .compact-field input {
    max-width: 100%;
  }
}
</style>

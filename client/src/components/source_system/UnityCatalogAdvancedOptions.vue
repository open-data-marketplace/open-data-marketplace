<script setup lang="ts">
import { computed, ref } from 'vue';
import DatabricksOptionalSettingsDialog from './DatabricksOptionalSettingsDialog.vue';
import { ChevronDown, Settings } from '@lucide/vue';
import type { OptionValues } from './connectorOptions';
import type { SourceLineageSettings } from '../../services/generated/source_lineage_settings';
import type { RuntimeLineageTestResult } from '../../services/generated/runtime_lineage_test_result';
import type { LineageCapability } from '../../services/generated/lineage_capability';

defineProps<{
  rateValid: boolean;
  capability?: LineageCapability;
  databricks?: boolean;
  native?: boolean;
  runtimeTesting?: boolean;
  runtimeReady?: boolean;
  runtimeResult?: RuntimeLineageTestResult | null;
  runtimeError?: string;
}>();
const dialogOpen = ref(false);
const emit = defineEmits<{ retry: []; 'test-runtime': [options?: OptionValues] }>();
const rate = defineModel<number | string>('rate', { required: true });
const options = defineModel<OptionValues>('options', { required: true });
const lineage = defineModel<SourceLineageSettings>('lineage', { required: true });
const scheduled = defineModel<boolean>('scheduled', { required: true });
const interval = defineModel<number>('interval', { required: true });
const intervalDescription = computed(() => {
  if (!Number.isInteger(interval.value) || interval.value < 1) return '';
  const hours = interval.value / 60;
  return interval.value % 60 === 0
    ? `Every ${hours} ${hours === 1 ? 'hour' : 'hours'}`
    : `Every ${interval.value} ${interval.value === 1 ? 'minute' : 'minutes'}`;
});
</script>

<template>
  <section class="unity-options" aria-labelledby="unity-options-title">
    <button
      v-if="databricks"
      type="button"
      class="unity-options-trigger"
      aria-haspopup="dialog"
      @click="dialogOpen = true"
    >
      <Settings aria-hidden="true" /><span
        ><strong>Optional settings</strong
        ><span
          >Configure lineage, SQL warehouse access, metadata collection, and automatic scans.</span
        ></span
      ><ChevronDown aria-hidden="true" />
    </button>
    <Teleport to="body"
      ><DatabricksOptionalSettingsDialog
        v-if="databricks && dialogOpen"
        :options="options"
        :lineage="lineage"
        :rate="rate"
        :scheduled="scheduled"
        :interval="interval"
        :native="native"
        :runtime-testing="runtimeTesting"
        :runtime-ready="runtimeReady"
        :runtime-result="runtimeResult"
        :runtime-error="runtimeError"
        @test-runtime="emit('test-runtime', $event)"
        @close="dialogOpen = false"
        @save="
          (nextOptions, nextLineage, nextRate, nextScheduled, nextInterval) => {
            options = nextOptions;
            lineage = nextLineage;
            rate = nextRate;
            scheduled = nextScheduled;
            interval = nextInterval;
            dialogOpen = false;
          }
        "
    /></Teleport>
    <details v-if="!databricks">
      <summary>
        <Settings aria-hidden="true" />
        <div>
          <h4 id="unity-options-title">Optional settings</h4>
          <p>
            {{
              databricks
                ? 'Configure lineage, SQL warehouse access, metadata collection, and automatic scans.'
                : 'Configure declared lineage, metadata collection, and automatic scans.'
            }}
          </p>
        </div>
        <ChevronDown class="unity-options-chevron" aria-hidden="true" />
      </summary>
      <div class="unity-option-row">
        <div>
          <h4>Lineage adapter</h4>
          <p class="unity-option-check-help">
            Run or schedule lineage independently from Source settings. Metadata and SQL enrichment
            scans do not collect lineage.
          </p>
          <label class="unity-option-check">
            <input
              id="unity-import-lineage"
              type="checkbox"
              :checked="lineage.import_lineage"
              aria-describedby="unity-lineage-help"
              @change="
                lineage = {
                  import_lineage: ($event.target as HTMLInputElement).checked,
                  provider: 'native',
                  fixture: null,
                }
              "
            />
            Import declared lineage
          </label>
          <p id="unity-lineage-help" class="unity-option-check-help">
            Extract explicit table and view dependencies reported by the deployed Unity Catalog
            implementation.
          </p>
          <p v-if="capability && !capability.supported" role="status">
            Native lineage is unavailable. {{ capability.reason }}
          </p>
          <p v-if="!capability" role="status">
            Lineage capability is unavailable.
            <button type="button" class="secondary-button" @click="emit('retry')">
              Check lineage support
            </button>
          </p>
          <p v-if="lineage.provider === 'fixture_file'" role="status">
            Saving setup switches collection to the connector's native provider; existing
            relationships are preserved.
          </p>
          <template v-if="databricks">
            <label class="unity-option-check">
              <input
                id="unity-import-runtime-lineage"
                type="checkbox"
                :checked="!!options.import_runtime_lineage"
                @change="
                  options = {
                    ...options,
                    import_runtime_lineage: ($event.target as HTMLInputElement).checked,
                  }
                "
              />
              Import runtime lineage
            </label>
            <p class="unity-option-check-help">
              Import relationships observed in Databricks workloads.
            </p>
            <div v-if="options.import_runtime_lineage" class="unity-lineage-sql">
              <label class="unity-option-check">
                <input
                  type="checkbox"
                  :checked="options.sql_table_lineage === undefined || !!options.sql_table_lineage"
                  @change="options.sql_table_lineage = ($event.target as HTMLInputElement).checked"
                />
                Import observed table lineage
              </label>
              <label class="unity-option-check">
                <input
                  type="checkbox"
                  :checked="
                    options.sql_column_lineage === undefined || !!options.sql_column_lineage
                  "
                  @change="options.sql_column_lineage = ($event.target as HTMLInputElement).checked"
                />
                Import observed column lineage
              </label>
              <label for="unity-lineage-lookback">Initial lineage lookback (days)</label>
              <input
                id="unity-lineage-lookback"
                class="glossary-form-control"
                type="number"
                min="1"
                max="365"
                required
                :value="options.sql_lineage_lookback_days ?? 30"
                @input="
                  options.sql_lineage_lookback_days = Number(
                    ($event.target as HTMLInputElement).value,
                  )
                "
              />
              <p class="unity-option-check-help">
                The runtime provider uses this Source’s saved warehouse and credential. Previously
                imported lineage is retained when collection is disabled.
              </p>
            </div>
            <div
              v-if="options.import_runtime_lineage || (!native && options.sql_enrichment_enabled)"
              class="unity-runtime"
            >
              <div class="unity-runtime-controls">
                <button
                  type="button"
                  class="secondary-button"
                  :disabled="!options.import_runtime_lineage || !runtimeReady || runtimeTesting"
                  @click="emit('test-runtime')"
                >
                  {{ runtimeTesting ? 'Testing runtime lineage…' : 'Test runtime lineage' }}
                </button>
              </div>
              <p
                v-if="!String(options.sql_warehouse_id ?? '').trim()"
                class="glossary-form-message--error"
              >
                Enter a SQL warehouse ID in the connection settings.
              </p>
              <div
                v-if="runtimeResult || runtimeError || runtimeTesting"
                role="status"
                aria-live="polite"
                class="unity-runtime-result"
              >
                <template v-if="runtimeTesting">Reading runtime lineage metadata…</template>
                <template v-else-if="runtimeResult"
                  ><strong>{{ runtimeResult.message }}</strong>
                  <p>{{ runtimeResult.action }}</p></template
                >
                <template v-else>{{ runtimeError }}</template>
              </div>
            </div>
          </template>
        </div>
      </div>
      <div class="unity-option-row">
        <div>
          <h4>Metadata collection</h4>
          <label class="unity-option-check">
            <input
              id="source-option-include_view_definitions"
              type="checkbox"
              :checked="!!options.include_view_definitions"
              aria-describedby="unity-view-help"
              @change="
                options = {
                  ...options,
                  include_view_definitions: ($event.target as HTMLInputElement).checked,
                }
              "
            />
            Collect view definitions
          </label>
          <p id="unity-view-help" class="unity-option-check-help">
            Store SQL or metric-view definitions. Never executed or used to infer lineage.
          </p>
          <label class="unity-option-check">
            <input
              id="source-option-include_volumes"
              type="checkbox"
              :checked="!!options.include_volumes"
              aria-describedby="unity-volume-help"
              @change="
                options = {
                  ...options,
                  include_volumes: ($event.target as HTMLInputElement).checked,
                }
              "
            />
            Scan volumes and files
          </label>
          <p id="unity-volume-help" class="unity-option-check-help">
            Import volumes, directories and file metadata.
          </p>
        </div>
      </div>
      <div class="unity-option-row">
        <div>
          <h4>Scan controls</h4>
          <label for="source-request-rate">Request starts per second</label>
          <p id="source-request-rate-help">
            Limit request starts across scan workers. Leave blank to use the operator default.
          </p>
        </div>
        <div class="unity-option-value">
          <div class="unity-option-input">
            <input
              id="source-request-rate"
              v-model.number="rate"
              class="glossary-form-control"
              type="number"
              min="0.1"
              max="1000"
              step="any"
              placeholder="Operator default"
              aria-describedby="source-request-rate-help source-request-rate-default"
              :aria-invalid="!rateValid"
            />
            <span>requests / sec</span>
          </div>
          <p id="source-request-rate-default">Operator default (initially 10)</p>
          <p v-if="!rateValid" class="glossary-form-message--error" role="alert">
            Enter a finite rate from 0.1 to 1000.
          </p>
        </div>
      </div>
      <div class="unity-option-row">
        <div>
          <label class="unity-option-check">
            <input
              id="unity-automatic-scans"
              v-model="scheduled"
              type="checkbox"
              aria-describedby="unity-schedule-help"
            />
            Enable automatic scans
          </label>
          <p id="unity-schedule-help" class="unity-option-check-help">
            Run scans at a regular interval. Requires the scheduler.
          </p>
        </div>
        <div class="unity-option-value">
          <label for="source-scan-interval">Polling interval *</label>
          <div class="unity-option-input">
            <input
              id="source-scan-interval"
              v-model.number="interval"
              class="glossary-form-control"
              type="number"
              required
              min="1"
              max="2147483647"
              :disabled="!scheduled"
              aria-describedby="unity-interval-help"
            />
            <span>minutes</span>
          </div>
          <p id="unity-interval-help">
            {{ scheduled ? intervalDescription : 'Retained while automatic scans are disabled.' }}
          </p>
        </div>
      </div>
    </details>
  </section>
</template>

<style scoped src="../shared/editor-form.css"></style>
<style scoped>
/* SQL lineage choices remain independent from metadata enrichment and share its existing transport. */
.unity-lineage-sql {
  display: grid;
  gap: var(--space-2);
  margin-block: var(--space-3);
}
.unity-options {
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
}
.unity-options-trigger {
  display: flex;
  width: 100%;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3);
  border: 0;
  border-radius: var(--radius-md);
  background: var(--bg-canvas);
  color: var(--fg-primary);
  text-align: left;
  cursor: pointer;
}
.unity-options-trigger > span {
  display: grid;
  gap: var(--space-1);
}
.unity-options-trigger > span > span {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.unity-options-trigger svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  flex: none;
}
.unity-options-trigger svg:last-child {
  margin-left: auto;
}
.unity-options summary {
  padding: var(--space-3);
  background: var(--bg-canvas);
  border-radius: var(--radius-md);
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  cursor: pointer;
  list-style: none;
}
.unity-options summary::-webkit-details-marker {
  display: none;
}
.unity-options summary:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.unity-options summary svg {
  flex: none;
  width: var(--entity-icon-lg);
  height: var(--entity-icon-lg);
  color: var(--fg-heading);
}
.unity-options summary .unity-options-chevron {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  margin-left: auto;
  align-self: center;
}
.unity-options details[open] .unity-options-chevron {
  transform: rotate(180deg);
}
.unity-options h4 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-body);
}
.unity-options p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.unity-option-row {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(0, 1fr);
  gap: var(--space-4);
  align-items: start;
  padding: var(--space-3);
}
.unity-option-row + .unity-option-row {
  border-top: var(--border-width) solid var(--border-default);
}

.unity-option-row > div:first-child {
  grid-column: 1 / -1;
}
.unity-option-row:has(.unity-option-value) > div:first-child {
  grid-column: 1;
}
.unity-option-row label {
  color: var(--fg-heading);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.unity-option-row .unity-option-check {
  font-weight: inherit;
}
.unity-option-check {
  display: flex;
  gap: var(--space-4);
  align-items: center;
  cursor: pointer;
}
.unity-option-check input {
  flex: none;
  width: var(--space-4);
  height: var(--space-4);
  margin: 0;
  accent-color: var(--brand-action);
}
.unity-options .unity-option-check-help {
  margin-left: var(--space-6);
}
.unity-option-value {
  display: grid;
  gap: var(--space-1);
  width: 100%;
  max-width: var(--tag-table-width);
  justify-self: end;
}
.unity-option-input {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: var(--space-3);
  align-items: center;
}
.unity-option-input span {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.unity-option-input input:disabled {
  opacity: var(--disabled-opacity);
}
@media (max-width: 700px) {
  .unity-option-row {
    grid-template-columns: minmax(0, 1fr);
  }
  .unity-option-value {
    max-width: none;
  }
}
</style>

<style scoped>
/* SQL lineage choices remain independent from metadata enrichment and share its existing transport. */
.unity-lineage-sql {
  display: grid;
  gap: var(--space-2);
  margin-block: var(--space-3);
}
/* Keep warehouse access directly under the independent runtime switch. */
.unity-runtime {
  margin-top: var(--space-3);
  margin-left: var(--space-6);
}
.unity-runtime-controls {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: var(--space-2);
  align-items: stretch;
}
.unity-runtime-controls button {
  white-space: nowrap;
}
.unity-option-check {
  margin-top: var(--space-2);
}
.unity-runtime-result {
  padding: var(--space-2);
  margin-top: var(--space-2);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  font-size: var(--font-size-caption);
}
@media (max-width: 700px) {
  .unity-runtime-controls {
    grid-template-columns: minmax(0, 1fr);
  }
  .unity-runtime {
    margin-left: 0;
  }
}
</style>

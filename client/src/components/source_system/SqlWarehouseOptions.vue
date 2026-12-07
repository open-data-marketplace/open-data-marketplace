<script setup lang="ts">
import { LockKeyhole } from '@lucide/vue';
import type { OptionValues } from './connectorOptions';
defineProps<{ native?: boolean }>();
const options = defineModel<OptionValues>({ required: true });
// Provider options retain their existing defaults when no explicit value has been saved.
const metadata = [
  ['sql_structural_metadata', 'Catalogs, schemas, tables and columns', true],
  ['sql_view_definitions', 'Authorized view definitions', false],
  ['sql_constraints', 'Declared constraints', true],
  ['sql_tags', 'Governance tags', true],
  ['sql_privileges', 'Reported privileges', false],
] as const;
const auditLimits = [
  ['sql_audit_lookback_days', 'Audit lookback', 7, 1, 90, 'days'],
  ['sql_audit_retention_days', 'Audit retention', 30, 1, 365, 'days'],
] as const;
const fileLimits = [
  ['sql_file_maximum_depth', 'Maximum file recursion depth', 10, 1, 100, ''],
  ['sql_file_maximum_files', 'Maximum file entries per volume', 10000, 1, 1000000, ''],
] as const;
const executionLimits = [
  ['sql_statement_timeout_seconds', 'Statement timeout', 300, 10, 900, 'sec'],
  ['sql_maximum_rows', 'Maximum rows per phase', 50000, 500, 1000000, ''],
] as const;
</script>
<template>
  <section class="sql-options" aria-labelledby="sql-options-heading">
    <header class="sql-introduction">
      <h3 id="sql-options-heading">Databricks SQL Warehouse enrichment</h3>
      <p v-if="native" class="sql-required">
        <LockKeyhole aria-hidden="true" /> Required for this source
      </p>
      <label v-else class="sql-option">
        <input
          type="checkbox"
          :checked="!!options.sql_enrichment_enabled"
          @change="options.sql_enrichment_enabled = ($event.target as HTMLInputElement).checked"
        />
        Enable SQL Warehouse enrichment
      </label>
      <p>
        {{
          native
            ? 'Scans structural metadata through the SQL warehouse. These options add enrichment afterward.'
            : 'Enriches REST-discovered assets after metadata scanning.'
        }}
        Published catalog mappings and Filter Groups apply.
      </p>
    </header>
    <div class="sql-columns">
      <section class="sql-group" aria-labelledby="sql-metadata-heading">
        <h4 id="sql-metadata-heading">Metadata &amp; governance</h4>
        <label v-for="[key, label, fallback] in metadata" :key="key" class="sql-option">
          <input
            type="checkbox"
            :disabled="!options.sql_enrichment_enabled"
            :checked="options[key] === undefined ? fallback : !!options[key]"
            @change="options[key] = ($event.target as HTMLInputElement).checked"
          />{{ label }}
        </label>
        <p class="sql-note">Declared constraints may be unenforced.</p>
      </section>
      <section class="sql-group" aria-labelledby="sql-lineage-heading">
        <h4 id="sql-lineage-heading">Lineage, files &amp; audit</h4>
        <label class="sql-option"
          ><input
            id="unity-import-runtime-lineage"
            type="checkbox"
            :checked="!!options.import_runtime_lineage"
            @change="options.import_runtime_lineage = ($event.target as HTMLInputElement).checked"
          />Import runtime lineage</label
        >
        <label
          v-for="[key, label] in [
            ['sql_table_lineage', 'Observed table lineage'],
            ['sql_column_lineage', 'Observed column lineage'],
          ]"
          :key="key"
          class="sql-option"
        >
          <input
            type="checkbox"
            :disabled="!options.import_runtime_lineage"
            :checked="options[key] === undefined || !!options[key]"
            @change="options[key] = ($event.target as HTMLInputElement).checked"
          />{{ label }}
        </label>
        <label
          v-if="
            options.import_runtime_lineage &&
            (options.sql_table_lineage !== false || options.sql_column_lineage !== false)
          "
          class="sql-number"
        >
          <span>Initial lineage lookback</span
          ><input
            id="unity-lineage-lookback"
            class="glossary-form-control"
            type="number"
            min="1"
            max="365"
            required
            :value="options.sql_lineage_lookback_days ?? 30"
            @input="
              options.sql_lineage_lookback_days = Number(($event.target as HTMLInputElement).value)
            "
          /><span class="sql-unit">days</span>
        </label>
        <p class="sql-note sql-note--inline">Lineage runs independently from Source settings.</p>
        <label class="sql-option"
          ><input
            type="checkbox"
            :disabled="!options.sql_enrichment_enabled"
            :checked="!!options.sql_volume_files"
            @change="options.sql_volume_files = ($event.target as HTMLInputElement).checked"
          />Inventory files in existing volumes</label
        >
        <template v-if="options.sql_volume_files && options.sql_enrichment_enabled">
          <label
            v-for="[key, label, fallback, min, max, unit] in fileLimits"
            :key="key"
            class="sql-number"
            ><span>{{ label }}</span
            ><input
              :id="key"
              class="glossary-form-control"
              type="number"
              :min="min"
              :max="max"
              required
              :value="options[key] ?? fallback"
              @input="options[key] = Number(($event.target as HTMLInputElement).value)"
            /><span v-if="unit" class="sql-unit">{{ unit }}</span></label
          >
        </template>
        <label class="sql-option"
          ><input
            type="checkbox"
            :disabled="!options.sql_enrichment_enabled"
            :checked="!!options.sql_audit"
            @change="options.sql_audit = ($event.target as HTMLInputElement).checked"
          />Collect minimized audit events</label
        >
        <template v-if="options.sql_audit && options.sql_enrichment_enabled">
          <label
            v-for="[key, label, fallback, min, max, unit] in auditLimits"
            :key="key"
            class="sql-number"
            ><span>{{ label }}</span
            ><input
              :id="key"
              class="glossary-form-control"
              type="number"
              :min="min"
              :max="max"
              required
              :value="options[key] ?? fallback"
              @input="options[key] = Number(($event.target as HTMLInputElement).value)"
            /><span class="sql-unit">{{ unit }}</span></label
          >
        </template>
        <p class="sql-note">Raw requests, responses and SQL text are excluded.</p>
      </section>
    </div>
    <slot />
    <section class="sql-execution" aria-labelledby="sql-execution-heading">
      <h4 id="sql-execution-heading">Execution limits</h4>
      <label
        v-for="[key, label, fallback, min, max, unit] in executionLimits"
        :key="key"
        class="sql-number"
        ><span>{{ label }}</span
        ><input
          :id="key"
          class="glossary-form-control"
          type="number"
          :min="min"
          :max="max"
          required
          :value="options[key] ?? fallback"
          @input="options[key] = Number(($event.target as HTMLInputElement).value)"
        /><span v-if="unit" class="sql-unit">{{ unit }}</span></label
      >
    </section>
  </section>
</template>
<style scoped src="../shared/editor-form.css"></style>
<style scoped>
.sql-options {
  display: grid;
  gap: var(--space-5);
}
.sql-options h3,
.sql-options h4,
.sql-options p {
  margin: 0;
}
.sql-options h3 {
  font-size: var(--font-size-section-title);
}
.sql-options h4 {
  font-size: var(--font-size-card-title);
}
.sql-introduction {
  display: grid;
  gap: var(--space-2);
  padding-bottom: var(--space-4);
  border-bottom: var(--border-width) solid var(--border-default);
}
.sql-introduction p,
.sql-note {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.sql-required {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.sql-required svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.sql-columns {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-5);
}
.sql-group {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: var(--space-3);
}
.sql-group + .sql-group {
  padding-left: var(--space-5);
  border-left: var(--border-width) solid var(--border-default);
}
.sql-group h4 {
  margin-bottom: var(--space-1);
}
.sql-option {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  font-size: var(--font-size-body);
}
.sql-option input {
  flex: none;
  accent-color: var(--action-bg);
}
.sql-options .sql-note {
  margin-top: auto;
  padding-top: var(--space-2);
}
.sql-options .sql-note--inline {
  margin-top: 0;
  padding: 0;
  font-size: var(--font-size-caption);
}
.sql-number {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
  font-size: var(--font-size-small);
}
.sql-number input {
  width: calc(var(--space-9) * 2);
  min-width: 0;
  min-height: var(--space-7);
  height: var(--space-7);
  padding-inline: var(--space-2);
}
.sql-unit {
  color: var(--fg-secondary);
}
.sql-execution {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  background: var(--bg-canvas);
}
@media (max-width: 700px) {
  .sql-columns {
    grid-template-columns: minmax(0, 1fr);
  }
  .sql-group + .sql-group {
    padding: var(--space-4) 0 0;
    border-left: 0;
    border-top: var(--border-width) solid var(--border-default);
  }
  .sql-execution {
    align-items: stretch;
    flex-direction: column;
  }
  .sql-number {
    justify-content: space-between;
  }
}
</style>

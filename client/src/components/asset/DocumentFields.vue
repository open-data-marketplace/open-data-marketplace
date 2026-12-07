<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { ChevronDown, ChevronRight } from '@lucide/vue';
import MarketplaceTableSurface from '../shared/MarketplaceTableSurface.vue';
import type { AssetDetailRead } from '../../services/generated/asset_detail_read';
import type { AssetRead } from '../../services/generated/asset_read';
import { listDocumentFields } from '../../services/assets';

const props = defineProps<{ asset: AssetDetailRead }>();
const rows = ref<AssetRead[]>([]);
const loading = ref(false);
const error = ref('');
const search = ref('');
const expanded = ref(new Set<string>());
let revision = 0;
function object(value: unknown): Record<string, unknown> {
  // Extension metadata is inspected as data, never evaluated as document queries or arbitrary code.
  return value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}
function properties(asset: AssetRead) {
  // Discovery evidence uses the same provenance envelope as other source-owned technical metadata.
  return object(object(asset.metadata_json?._source_sync).properties);
}
function path(asset: AssetRead): (string | null)[] {
  // Structured paths distinguish literal dotted keys and array markers without parsing display labels.
  const value = properties(asset).path;
  return Array.isArray(value)
    ? value.filter((v): v is string | null => v === null || typeof v === 'string')
    : [];
}
function key(asset: AssetRead) {
  // Path keys also identify expanded rows independently of mutable field labels.
  return JSON.stringify(path(asset));
}
function evidence(asset: AssetRead, kind: 'declared' | 'observed') {
  return object(properties(asset)[kind]);
}
function types(asset: AssetRead, kind: 'declared' | 'observed') {
  // Declared and observed types remain separate, including null and mixed types.
  const value = evidence(asset, kind).types;
  return Array.isArray(value)
    ? value.filter((v) => typeof v === 'string').join(' | ') || 'Unknown'
    : 'Not collected';
}
function observedTime(asset: AssetRead) {
  // Localized dates keep evidence readable; the full provider timestamp stays available in metadata.
  const value = evidence(asset, 'observed').observed_at;
  return typeof value === 'string' ? new Date(value).toLocaleString() : 'Unknown';
}
function children(asset: AssetRead) {
  // Direct dataset membership supports fast loading; parent paths provide the independent nested navigation tree.
  const own = path(asset);
  return rows.value.some(
    (r) =>
      path(r).length === own.length + 1 &&
      JSON.stringify(path(r).slice(0, -1)) === JSON.stringify(own),
  );
}
function visible(asset: AssetRead) {
  // Search includes descendants directly, while the normal tree respects every collapsed ancestor.
  if (search.value)
    return asset.name.toLocaleLowerCase().includes(search.value.toLocaleLowerCase());
  const own = path(asset);
  for (let index = 1; index < own.length; index++) {
    if (!expanded.value.has(JSON.stringify(own.slice(0, index)))) return false;
  }
  return true;
}
function toggle(asset: AssetRead) {
  // Native buttons retain keyboard activation and report expansion state to assistive technology.
  const next = new Set(expanded.value);
  if (next.has(key(asset))) next.delete(key(asset));
  else next.add(key(asset));
  expanded.value = next;
}
const shown = computed(() => rows.value.filter(visible));
const info = computed(() => properties(props.asset));
function presence(asset: AssetRead) {
  // Presence is sample evidence with an explicit denominator, never whole-collection completeness.
  const observed = evidence(asset, 'observed');
  if (!Object.keys(observed).length) return 'Not sampled';
  const basis =
    observed.presence_basis === 'sampled_documents'
      ? 'sampled documents'
      : observed.presence_basis === 'array_elements'
        ? 'inspected elements'
        : 'parent objects';
  return `${observed.occurrences ?? 0} / ${observed.presence_denominator ?? 0} ${basis}; sample ${observed.sample_size ?? 0} documents; ${observed.null_observations ?? 0} nulls`;
}
function required(asset: AssetRead) {
  // Validator presence requirements are independent of nullability and observed sample frequencies.
  const value = evidence(asset, 'declared').required;
  return value === true ? 'Required' : value === false ? 'Optional' : 'Unknown';
}
async function load() {
  // Paginated ordinary Asset reads work for catalogue readers without source-administration privileges.
  const current = ++revision;
  error.value = '';
  loading.value = true;
  try {
    if (props.asset.asset_type.code === 'field') {
      rows.value = [props.asset];
      return;
    }
    const result: AssetRead[] = [];
    for (let offset = 0; offset < 10000; offset += 100) {
      const page = await listDocumentFields(props.asset.id, offset, 100);
      if (current !== revision) return;
      result.push(...page.items);
      if (result.length >= page.total) break;
    }
    rows.value = result.sort((a, b) => {
      // Compare path segments before depth so a parent always appears before its expanded descendants.
      const left = path(a);
      const right = path(b);
      for (let index = 0; index < Math.min(left.length, right.length); index++) {
        const difference = JSON.stringify(left[index]).localeCompare(JSON.stringify(right[index]));
        if (difference) return difference;
      }
      return left.length - right.length;
    });
  } catch {
    if (current === revision)
      error.value = 'Unable to load document fields. Retry to refresh this dataset.';
  } finally {
    if (current === revision) loading.value = false;
  }
}
watch(
  () => props.asset.id,
  () => {
    expanded.value = new Set();
    search.value = '';
    void load();
  },
  { immediate: true },
);
</script>

<template>
  <section class="asset-detail-card document-fields" aria-label="Document structure">
    <header>
      <h2>{{ asset.asset_type.code === 'field' ? 'Field evidence' : 'Document fields' }}</h2>
      <p>
        Declared structure and bounded observations are separate evidence. Sample presence is not a
        Data Quality score.
      </p>
      <p v-if="Object.keys(object(info.validator)).length && info.validation_action">
        Validator: {{ info.validation_level }} · {{ info.validation_action }}. Validators may be
        partial; this is not an exhaustive schema.
      </p>
      <p v-if="info.sample_strategy">
        Sampling: {{ info.sample_strategy }} · {{ info.sample_size ?? 0 }} documents. Views are not
        sampled.
      </p>
      <p v-if="Array.isArray(info.limitations) && info.limitations.length" role="status">
        Discovery limitations: {{ info.limitations.join(', ') }}
      </p>
    </header>
    <p v-if="loading" role="status">Loading document fields…</p>
    <p v-else-if="error" role="alert">
      {{ error }} <button type="button" class="button button-secondary" @click="load">Retry</button>
    </p>
    <template v-else>
      <div v-if="rows.length > 1" class="document-field-controls">
        <label
          >Search fields
          <input
            v-model="search"
            type="search"
            placeholder="Search fields…"
            class="glossary-form-control"
        /></label>
        <button
          type="button"
          class="button button-secondary"
          @click="expanded = new Set(rows.map(key))"
        >
          Expand all fields
        </button>
        <button type="button" class="button button-secondary" @click="expanded = new Set()">
          Collapse fields
        </button>
      </div>
      <MarketplaceTableSurface v-if="rows.length" label="Document field evidence" compact>
        <thead>
          <tr>
            <th scope="col">Field</th>
            <th scope="col">Declared BSON types</th>
            <th scope="col">Observed BSON types</th>
            <th scope="col">Required by validator</th>
            <th scope="col">Evidence</th>
            <th scope="col">Sample presence</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="field in shown" :key="field.id">
            <td>
              <span
                :style="{
                  paddingInlineStart: `calc(${Math.min(path(field).length - 1, 12)} * var(--space-4))`,
                }"
              >
                <button
                  v-if="children(field)"
                  type="button"
                  class="document-expand"
                  :aria-label="`${expanded.has(key(field)) ? 'Collapse' : 'Expand'} ${field.name}`"
                  :aria-expanded="expanded.has(key(field))"
                  @click="toggle(field)"
                >
                  <component
                    :is="expanded.has(key(field)) ? ChevronDown : ChevronRight"
                    :size="16"
                  />
                </button>
                <a :href="`#assets/${field.id}`">{{ field.display_name || field.name }}</a>
              </span>
              <small v-if="field.description">{{ field.description }}</small>
            </td>
            <td>{{ types(field, 'declared') }}</td>
            <td>{{ types(field, 'observed') }}</td>
            <td>{{ required(field) }}</td>
            <td>
              {{
                Object.keys(evidence(field, 'declared')).length
                  ? Object.keys(evidence(field, 'observed')).length
                    ? 'Declared and observed'
                    : 'Declared'
                  : 'Observed'
              }}<small v-if="evidence(field, 'observed').declared_observed_disagreement"
                >Declared and observed types differ</small
              ><small v-if="evidence(field, 'observed').observed_at"
                >Last observed {{ observedTime(field) }}</small
              >
            </td>
            <td>{{ presence(field) }}</td>
          </tr>
        </tbody>
      </MarketplaceTableSurface>
      <p v-else>
        No declared or observed fields. Empty or unvalidated collections have unknown structure in
        metadata-only mode.
      </p>
    </template>
    <details v-if="info.view_source">
      <summary>Declared view metadata</summary>
      <p>
        Source: {{ info.view_source }}. Pipelines are metadata, not executed for field discovery or
        inferred lineage.
      </p>
      <pre>{{ JSON.stringify(info.view_pipeline, null, 2) }}</pre>
    </details>
    <p>
      Document values are not stored. Native document queries and SQL checks are not executed by
      this metadata integration.
    </p>
  </section>
</template>
<style scoped src="../shared/editor-form.css"></style>
<style scoped>
/* Evidence stays readable without widening the page on narrow viewports. */
.document-fields {
  min-width: 0;
}
.document-fields h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
.document-fields p {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.document-field-controls {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: var(--space-3);
  margin-block: var(--space-4);
}
.document-field-controls label {
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}
.document-fields small {
  display: block;
  color: var(--fg-secondary);
}
.document-expand {
  display: inline-flex;
  align-items: center;
  border: 0;
  background: transparent;
  color: var(--fg-primary);
  cursor: pointer;
}
.document-expand:focus-visible {
  outline: var(--border-width) solid var(--focus-ring);
  outline-offset: var(--space-1);
}
.document-fields pre {
  overflow-x: auto;
}
</style>

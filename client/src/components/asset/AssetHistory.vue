<script setup lang="ts">
import { ref, watch, onBeforeUnmount } from 'vue';
import { History, Database, UserRound, ChevronDown, ArrowRight } from '@lucide/vue';
import { anonymousVisitor, requestSignIn } from '../../services/accessState';
import { getAssetHistory } from '../../services/assetHistory';
import type { AssetRevision } from '../../services/generated/asset_revision';

const props = defineProps<{ assetId: number; systemId: number | null }>();
// Keep revision numbers stable while older pages are appended.
const rows = ref<AssetRevision[]>([]);
const fields = ref<string[]>([]);
const field = ref('');
const source = ref<AssetRevision['source'] | ''>('');
const days = ref('');
const expanded = ref(new Set<number>());
const loading = ref(false);
const failed = ref(false);
const more = ref(false);
let controller: AbortController | undefined;
const formatter = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric',
  month: 'short',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  timeZone: 'UTC',
});

async function load(append = false) {
  // Cancel superseded filters and discard any prior signed-in data on sign-out.
  controller?.abort();
  const current = new AbortController();
  controller = current;
  failed.value = false;
  loading.value = false;
  if (!append) {
    rows.value = [];
    more.value = false;
    expanded.value.clear();
  }
  if (anonymousVisitor.value) return;
  const params = new URLSearchParams();
  if (field.value) params.set('field', field.value);
  if (source.value) params.set('source', source.value);
  if (days.value) params.set('days', days.value);
  const last = rows.value[rows.value.length - 1];
  if (append && last) params.set('before', String(last.revision));
  loading.value = true;
  try {
    const page = await getAssetHistory(props.assetId, params, current.signal);
    if (current.signal.aborted) return;
    fields.value = page.fields;
    rows.value.push(...page.items);
    more.value = page.more;
    if (!append && page.items[0]) expanded.value.add(page.items[0].revision);
  } catch {
    if (!current.signal.aborted) failed.value = true;
  } finally {
    if (!current.signal.aborted) loading.value = false;
  }
}
watch([field, source, days, anonymousVisitor], () => load(), { immediate: true });
onBeforeUnmount(() => controller?.abort());
function toggle(id: number) {
  // Readers can compare multiple open revisions.
  if (expanded.value.has(id)) expanded.value.delete(id);
  else expanded.value.add(id);
}
function summary(row: AssetRevision) {
  // Summarize related changes once per revision.
  return [...new Set(row.changes.map((change) => change.field))].join(', ') || 'Other metadata';
}
</script>
<template>
  <section class="history" aria-label="Asset history">
    <header>
      <h2><History aria-hidden="true" />Asset history</h2>
      <div v-if="!anonymousVisitor" class="filters">
        <select v-model="field" aria-label="Filter by field">
          <option value="">All fields</option>
          <option v-for="name in fields" :key="name">{{ name }}</option>
        </select>
        <select v-model="source" aria-label="Filter by source">
          <option value="">All sources</option>
          <option value="scan">Scans</option>
          <option value="user">User edits</option>
          <option value="api">API</option>
          <option value="system">System</option>
          <option value="publication">Publication</option>
        </select>
        <select v-model="days" aria-label="Filter by date">
          <option value="">All dates</option>
          <option value="7">Last 7 days</option>
          <option value="30">Last 30 days</option>
          <option value="90">Last 90 days</option>
          <option value="365">Last year</option>
        </select>
      </div>
    </header>
    <button v-if="anonymousVisitor" type="button" @click="requestSignIn()">
      Sign in to view asset history
    </button>
    <template v-else>
      <article v-for="row in rows" :key="row.revision">
        <div class="entry">
          <button
            type="button"
            :aria-expanded="expanded.has(row.revision)"
            @click="toggle(row.revision)"
          >
            <component :is="row.source === 'scan' ? Database : UserRound" aria-hidden="true" />
            <span
              ><strong>{{ row.actor }}</strong
              ><small v-if="!expanded.has(row.revision)">{{ summary(row) }} updated</small></span
            >

            <ChevronDown aria-hidden="true" />
          </button>
          <template v-if="row.run_id">
            <a
              v-if="row.operation_id && systemId"
              :href="`#admin/technical-metadata/source-systems/${systemId}/history?operation=${row.operation_id}`"
              >Run #{{ row.run_id }}</a
            >
            <span v-else>Run #{{ row.run_id }}</span>
          </template>
          <time :datetime="row.recorded_at"
            >{{ formatter.format(new Date(row.recorded_at)) }} UTC</time
          >
        </div>
        <template v-if="expanded.has(row.revision)">
          <table v-if="row.changes.length" :aria-label="`Revision ${row.revision}`">
            <thead>
              <tr>
                <th>Field</th>
                <th>Previous value</th>
                <th>New value</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(change, index) in row.changes" :key="index">
                <th scope="row">{{ change.field }}</th>
                <td>{{ change.previous ?? 'Not set' }}<ArrowRight aria-hidden="true" /></td>
                <td>{{ change.current ?? 'Not set' }}</td>
              </tr>
            </tbody>
          </table>
          <p v-else>Additional metadata changed. Field details are unavailable.</p>
        </template>
      </article>
      <p v-if="loading" role="status">Loading history…</p>
      <p v-else-if="failed" role="alert">
        Unable to load history. <button type="button" @click="load(!!rows.length)">Retry</button>
      </p>
      <button v-else-if="more" type="button" @click="load(true)">Show older changes</button>
      <p v-else-if="!rows.length" role="status">
        {{
          field || source || days ? 'No changes match these filters.' : 'No changes recorded yet.'
        }}
      </p>
    </template>
  </section>
</template>
<style scoped>
.history {
  font-size: var(--font-size-small);
  overflow-wrap: anywhere;
}
header,
h2,
.filters,
.entry,
button {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}
header,
.filters {
  flex-wrap: wrap;
}
header {
  justify-content: space-between;
  padding-bottom: var(--space-4);
}
h2 {
  font-size: var(--font-size-card-title);
  margin: 0;
}
select,
table {
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  color: inherit;
  background: var(--bg-surface);
  font: inherit;
}
select {
  padding: var(--space-2);
  max-width: 100%;
}
article {
  border-top: 1px solid var(--border-default);
  padding-block: var(--space-4);
}
button {
  cursor: pointer;
  background: transparent;
  border: 0;
  color: var(--entity-data-asset-color);
  font: inherit;
  padding: 0;
  text-align: start;
}
button:hover,
a:hover {
  text-decoration: underline;
}
.entry {
  padding-inline-end: var(--space-6);
  position: relative;
}
.entry button::after {
  content: '';
  position: absolute;
  inset: 0;
}
.entry a {
  position: relative;
  color: var(--entity-data-asset-color);
  text-decoration: underline;
}
.entry button svg:last-child {
  position: absolute;
  right: 0;
}
.entry button {
  color: var(--fg-heading);
  min-width: 0;
}
.entry button:hover {
  background: var(--bg-hover);
}
.entry a,
.entry > span {
  white-space: nowrap;
}
time,
small {
  display: block;
  color: var(--fg-secondary);
  font-size: inherit;
}
time {
  margin-left: auto;
  white-space: nowrap;
}
h2 svg,
button svg:first-child {
  box-sizing: border-box;
  width: var(--space-7);
  height: var(--space-7);
  padding: var(--space-2);
  border-radius: var(--radius-md);
  background: var(--entity-data-asset-background);
  color: var(--entity-data-asset-color);
  flex: none;
}
button svg:last-child,
td svg {
  width: var(--space-4);
  height: var(--space-4);
  flex: none;
}
button[aria-expanded='true'] svg:last-child {
  transform: rotate(180deg);
}
table {
  width: 100%;
  table-layout: fixed;
  border-spacing: 0;
  overflow: hidden;
  margin-top: var(--space-4);
}
th,
td {
  text-align: start;
  padding: var(--space-3);
  white-space: pre-wrap;
}
thead {
  background: var(--bg-subtle);
}
thead th:first-child {
  width: 24%;
}
tbody :is(th, td) {
  border-top: 1px solid var(--border-default);
}
td:last-child {
  background: var(--status-success-bg);
}
td svg {
  float: right;
}
@media (max-width: 960px) {
  .entry {
    flex-wrap: wrap;
  }
  time {
    width: 100%;
  }
  thead th:first-child {
    width: 28%;
  }
  th,
  td {
    padding: var(--space-2) var(--space-1);
  }
  td svg {
    display: none;
  }
}
</style>

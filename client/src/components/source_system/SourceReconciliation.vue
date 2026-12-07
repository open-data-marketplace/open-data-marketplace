<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import { ChevronDown, ChevronRight, Search } from '@lucide/vue';
import type { UnityReconciliationFinding } from '../../services/generated/unity_reconciliation_finding';
import type { UnityReconciliationRead } from '../../services/generated/unity_reconciliation_read';
import type { ReconciliationDecision } from '../../services/generated/reconciliation_decision';
import ReconciliationImpactDialog from './ReconciliationImpactDialog.vue';
import { request } from '../../services/auth';
import AssetTypeIcon from '../asset/AssetTypeIcon.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';

const props = defineProps<{ sourceId: number }>();
const report = ref<UnityReconciliationRead>();
const loading = ref(true);
const error = ref(false);
const search = ref('');
const selectedName = ref('');
const collapsed = ref(new Set<string>());
const reviewing = ref<UnityReconciliationFinding>();
const refresh = ref(0);
const notice = ref('');
const heading = ref<HTMLElement>();
let reviewTrigger: HTMLElement | null = null;

// Restore focus to the finding after cancellation, or the page heading after a change.
function openReview(row: UnityReconciliationFinding, event: MouseEvent) {
  reviewTrigger = event.currentTarget as HTMLElement;
  reviewing.value = row;
}
async function closeReview(saved?: ReconciliationDecision['decision']) {
  reviewing.value = undefined;
  if (saved) {
    notice.value =
      saved === 'confirm_source_removal'
        ? 'Source removal confirmed.'
        : 'Assets retired from Marketplace.';
    refresh.value += 1;
  }
  await nextTick();
  if (!saved && reviewTrigger?.isConnected) reviewTrigger.focus();
  else heading.value?.focus();
  reviewTrigger = null;
}

type Catalog = {
  name: string;
  own: UnityReconciliationFinding[];
  schemas: Map<string, UnityReconciliationFinding[]>;
  total: number;
};

const status = {
  access_denied: { label: 'Access denied', tone: 'warning' },
  not_seen: { label: 'Not seen', tone: 'warning' },
  confirmed_missing: { label: 'Confirmed missing', tone: 'danger' },
} as const;

// Give each Catalog one entry, with healthy ancestors present only for navigation.
const catalogs = computed(() => {
  const groups = new Map<string, Catalog>();
  for (const finding of report.value?.findings ?? []) {
    const [name, schema] = finding.path;
    if (!name) continue;
    const catalog: Catalog = groups.get(name) ?? { name, own: [], schemas: new Map(), total: 0 };
    catalog.total += 1;
    groups.set(name, catalog);
    if (!schema) {
      catalog.own.push(finding);
      continue;
    }
    const rows = catalog.schemas.get(schema) ?? [];
    rows.push(finding);
    catalog.schemas.set(schema, rows);
  }
  return [...groups.values()].sort((a, b) => a.name.localeCompare(b.name));
});
const visible = computed(() =>
  catalogs.value.filter((catalog) =>
    catalog.name.toLowerCase().includes(search.value.trim().toLowerCase()),
  ),
);
const selected = computed(
  () => visible.value.find((catalog) => catalog.name === selectedName.value) ?? visible.value[0],
);
const sections = computed(() =>
  [...(selected.value?.schemas ?? [])]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([name, findings]) => ({
      name,
      own: findings.filter((row) => row.kind === 'schema'),
      children: findings
        .filter((row) => row.kind !== 'schema')
        .sort((a, b) =>
          (a.path[a.path.length - 1] ?? '').localeCompare(b.path[b.path.length - 1] ?? ''),
        ),
    })),
);

// Catalog selection and Schema disclosure only change the current view.
function selectCatalog(name: string) {
  selectedName.value = name;
  collapsed.value = new Set();
}
function toggleSchema(name: string) {
  if (collapsed.value.has(name)) collapsed.value.delete(name);
  else collapsed.value.add(name);
}

function evidence(finding: UnityReconciliationFinding) {
  // Display the evidence recorded for this finding, including the scope of access denials.
  if (finding.status === 'access_denied') {
    return finding.kind === 'catalog' ? 'Schema listing denied' : 'Table and view listing denied';
  }
  if (finding.status === 'confirmed_missing') return 'Absence verified';
  return `Unseen in ${finding.scan_ids.length} comparable scans`;
}

function lastSeen(value: string | null) {
  // Last seen is a UTC scan timestamp, shown in the viewer’s local date and time.
  return value
    ? new Date(value + (/Z|[+-]\d\d:\d\d$/.test(value) ? '' : 'Z')).toLocaleString('en-GB', {
        dateStyle: 'medium',
        timeStyle: 'short',
      })
    : '—';
}

watch(
  () => [props.sourceId, refresh.value] as const,
  async ([id], previous, onCleanup) => {
    // Switching Source Systems discards in-flight evidence from the previous source.
    const controller = new AbortController();
    onCleanup(() => controller.abort());
    report.value = undefined;
    loading.value = true;
    error.value = false;
    if (previous?.[0] !== id) {
      search.value = '';
      notice.value = '';
      reviewing.value = undefined;
      selectCatalog('');
    }
    try {
      const result = await request<UnityReconciliationRead>(
        `/source-systems/${id}/reconciliation`,
        'GET',
        undefined,
        undefined,
        controller.signal,
      );
      if (!controller.signal.aborted) report.value = result;
    } catch {
      if (!controller.signal.aborted) error.value = true;
    } finally {
      if (!controller.signal.aborted) loading.value = false;
    }
  },
  { immediate: true },
);
</script>

<template>
  <section class="reconciliation" aria-labelledby="reconciliation-title">
    <header>
      <h2 id="reconciliation-title" ref="heading" tabindex="-1">Reconciliation</h2>
      <p>Review Unity Catalog assets with unresolved scan findings.</p>
    </header>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="loading" role="status">Loading reconciliation findings…</p>
    <p v-else-if="error" role="alert">Could not load reconciliation findings.</p>
    <template v-else>
      <p v-if="!report?.evidence_available" role="status">
        Recent scan evidence is unavailable. Only recorded missing assets can be shown.
      </p>
      <p v-if="!catalogs.length" role="status">No reconciliation findings to show.</p>
      <div v-else class="reconciliation-workspace">
        <section class="reconciliation-panel" aria-labelledby="reconciliation-catalogs">
          <h3 id="reconciliation-catalogs">Catalogs needing attention</h3>
          <label class="reconciliation-search">
            <Search aria-hidden="true" />
            <input
              v-model="search"
              type="search"
              placeholder="Search catalogs"
              aria-label="Search catalogs"
            />
          </label>
          <p v-if="!visible.length" role="status">No catalogs match your search.</p>
          <ul v-else class="reconciliation-catalogs">
            <li v-for="catalog in visible" :key="catalog.name">
              <button
                type="button"
                class="reconciliation-catalog"
                :aria-current="selected?.name === catalog.name ? 'true' : undefined"
                @click="selectCatalog(catalog.name)"
              >
                <span class="reconciliation-identity">
                  <AssetTypeIcon code="catalog" />
                  <strong>{{ catalog.name }}</strong>
                </span>
                <MarketplaceStatusBadge
                  v-if="catalog.own.some((row) => row.status === 'access_denied')"
                  label="Access denied"
                  tone="warning"
                />
                <MarketplaceStatusBadge
                  v-else
                  :label="`${catalog.total} ${catalog.total === 1 ? 'finding' : 'findings'}`"
                />
                <ChevronRight class="reconciliation-chevron" aria-hidden="true" />
              </button>
            </li>
          </ul>
        </section>

        <section
          v-if="selected"
          class="reconciliation-panel"
          aria-labelledby="reconciliation-selected"
        >
          <h3 id="reconciliation-selected">{{ selected.name }}</h3>
          <p>{{ selected.total }} {{ selected.total === 1 ? 'finding' : 'findings' }}</p>
          <div class="reconciliation-scroll">
            <table role="table" aria-labelledby="reconciliation-selected">
              <thead role="rowgroup">
                <tr role="row">
                  <th role="columnheader" scope="col">Asset</th>
                  <th role="columnheader" scope="col">Status</th>
                  <th role="columnheader" scope="col">Last seen</th>
                  <th role="columnheader" scope="col">Scan evidence</th>
                </tr>
              </thead>
              <tbody role="rowgroup" v-if="selected.own.length">
                <tr role="row" v-for="(row, index) in selected.own" :key="index">
                  <th role="rowheader" scope="row">
                    <span class="reconciliation-identity"
                      ><AssetTypeIcon code="catalog" />{{ selected.name }}</span
                    >
                  </th>
                  <td role="cell"><MarketplaceStatusBadge v-bind="status[row.status]" /></td>
                  <td role="cell">
                    <span class="reconciliation-mobile-label">Last seen </span
                    >{{ lastSeen(row.last_seen_at) }}
                  </td>
                  <td role="cell">
                    <div class="reconciliation-evidence">
                      <span>{{ evidence(row) }}</span>
                      <button
                        type="button"
                        class="button button-secondary"
                        @click="openReview(row, $event)"
                      >
                        Review finding
                      </button>
                    </div>
                  </td>
                </tr>
              </tbody>
              <tbody role="rowgroup" v-for="section in sections" :key="section.name">
                <tr role="row" v-if="section.children.length" class="reconciliation-schema">
                  <th role="cell" colspan="4">
                    <button
                      type="button"
                      class="reconciliation-disclosure"
                      :aria-expanded="!collapsed.has(section.name)"
                      @click="toggleSchema(section.name)"
                    >
                      <span class="reconciliation-identity"
                        ><AssetTypeIcon code="schema" />{{ section.name }}</span
                      >
                      <component
                        :is="collapsed.has(section.name) ? ChevronRight : ChevronDown"
                        class="reconciliation-chevron"
                        aria-hidden="true"
                      />
                    </button>
                  </th>
                </tr>
                <tr role="row" v-for="(row, index) in section.own" :key="`schema-${index}`">
                  <th role="rowheader" scope="row">
                    <span class="reconciliation-identity"
                      ><AssetTypeIcon code="schema" />{{ section.name }}</span
                    >
                  </th>
                  <td role="cell"><MarketplaceStatusBadge v-bind="status[row.status]" /></td>
                  <td role="cell">
                    <span class="reconciliation-mobile-label">Last seen </span
                    >{{ lastSeen(row.last_seen_at) }}
                  </td>
                  <td role="cell">
                    <div class="reconciliation-evidence">
                      <span>{{ evidence(row) }}</span>
                      <button
                        type="button"
                        class="button button-secondary"
                        @click="openReview(row, $event)"
                      >
                        Review finding
                      </button>
                    </div>
                  </td>
                </tr>
                <template v-if="!collapsed.has(section.name)">
                  <tr role="row" v-for="(row, index) in section.children" :key="`asset-${index}`">
                    <th role="rowheader" scope="row" class="reconciliation-child">
                      <span class="reconciliation-identity">
                        <AssetTypeIcon :code="row.kind" />
                        {{ row.path[row.path.length - 1] }}
                        <span class="reconciliation-kind">{{
                          row.kind === 'view' ? 'View' : 'Table'
                        }}</span>
                      </span>
                    </th>
                    <td role="cell"><MarketplaceStatusBadge v-bind="status[row.status]" /></td>
                    <td role="cell">
                      <span class="reconciliation-mobile-label">Last seen </span
                      >{{ lastSeen(row.last_seen_at) }}
                    </td>
                    <td role="cell">
                      <div class="reconciliation-evidence">
                        <span>{{ evidence(row) }}</span>
                        <button
                          type="button"
                          class="button button-secondary"
                          @click="openReview(row, $event)"
                        >
                          Review finding
                        </button>
                      </div>
                    </td>
                  </tr>
                </template>
              </tbody>
            </table>
          </div>
          <p class="reconciliation-note">Confirmed missing requires evidence of absence.</p>
        </section>
      </div>
    </template>
    <ReconciliationImpactDialog
      v-if="reviewing"
      :source-id="sourceId"
      :finding="reviewing"
      @close="closeReview()"
      @saved="closeReview"
    />
  </section>
</template>

<style scoped>
.reconciliation,
.reconciliation-panel {
  display: grid;
  align-content: start;
  gap: var(--space-3);
  min-width: 0;
}

.reconciliation :is(h2, h3, p) {
  margin: 0;
}

.reconciliation h2 {
  font-size: var(--font-size-section-heading);
}

.reconciliation p,
.reconciliation-kind {
  color: var(--fg-muted);
}

.reconciliation-kind {
  font-size: var(--font-size-badge);
  font-weight: 400;
}

.reconciliation-workspace {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 2.4fr);
  gap: var(--space-3);
}

.reconciliation-panel {
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
}

.reconciliation-search,
.reconciliation-identity,
.reconciliation-catalog,
.reconciliation-disclosure {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.reconciliation-search {
  padding-inline: var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
}

.reconciliation-search input {
  flex: 1;
  min-width: 0;
  min-height: var(--space-7);
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
}

.reconciliation-search svg,
.reconciliation-chevron {
  flex: none;
  width: var(--space-4);
  height: var(--space-4);
}

.reconciliation-catalogs {
  display: grid;
  gap: var(--space-1);
  margin: 0;
  padding: 0;
  list-style: none;
}

.reconciliation-catalog,
.reconciliation-disclosure {
  justify-content: space-between;
  width: 100%;
  padding: var(--space-2);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: start;
  cursor: pointer;
}

.reconciliation-catalog:hover,
.reconciliation-disclosure:hover,
.reconciliation-schema,
.reconciliation thead {
  background: var(--bg-subtle);
}

.reconciliation-catalog[aria-current='true'] {
  background: var(--entity-data-domain-background);
}

.reconciliation :is(input, button):focus-visible {
  outline: var(--border-width) solid var(--focus-ring);
  outline-offset: var(--border-width);
}

.reconciliation-identity {
  min-width: 0;
  overflow-wrap: anywhere;
}

.reconciliation-scroll {
  overflow-x: auto;
  border: var(--border-width) solid var(--border-subtle);
  border-radius: var(--radius-sm);
}

.reconciliation table {
  width: 100%;
  border-collapse: collapse;
  text-align: start;
  font-size: var(--font-size-badge);
}

.reconciliation th {
  text-align: start;
}

.reconciliation :is(th, td) {
  padding: var(--space-2);
  border-bottom: var(--border-width) solid var(--border-subtle);
  vertical-align: middle;
}

.reconciliation-schema th {
  padding: 0;
}

.reconciliation th.reconciliation-child {
  padding-inline-start: var(--space-6);
}

.reconciliation-evidence {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}

.reconciliation-note {
  font-size: var(--font-size-badge);
}

.reconciliation-mobile-label {
  display: none;
}

@media (width <= 900px) {
  .reconciliation-workspace {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (width <= 600px) {
  .reconciliation table,
  .reconciliation tbody {
    display: block;
  }

  .reconciliation thead {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }

  .reconciliation tr {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    border-bottom: var(--border-width) solid var(--border-subtle);
  }

  .reconciliation :is(th, td) {
    border-bottom: 0;
  }

  .reconciliation-schema th,
  .reconciliation td:last-child {
    grid-column: 1 / -1;
  }

  .reconciliation th.reconciliation-child {
    padding-inline-start: var(--space-2);
  }

  .reconciliation-mobile-label {
    display: inline;
    color: var(--fg-muted);
  }
}
</style>

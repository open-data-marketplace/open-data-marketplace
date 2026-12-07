<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import {
  ChevronRight,
  ChevronDown,
  Database,
  Layers,
  Plus,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Trash2,
} from '@lucide/vue';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import ScanPolicySummary from './ScanPolicySummary.vue';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import { listDomains, type Domain } from '../../services/domains';
import {
  containerDecisions,
  type DraftPolicy,
  type PolicyRead,
  type ContainerPage,
} from '../../services/sourceScanPolicies';
import type { ContainerDecision } from '../../services/generated/container_decision';
import type { ScopeRuleInput } from '../../services/generated/scope_rule_input';
import type { DomainRuleInput } from '../../services/generated/domain_rule_input';
import type { SourceSystem } from '../../services/sourceSystems';

const props = defineProps<{
  source: SourceSystem;
  catalogOnly?: boolean;
  focus?: string;
  record: PolicyRead;
  initialPage?: ContainerPage;
  busy: boolean;
  jobActive: boolean;
  discovering?: boolean;
  dirty: boolean;
  testRule: (category: 'scope' | 'domain', index: number) => Promise<ContainerPage | undefined>;
}>();
const emit = defineEmits<{ save: []; discover: []; page: [page: ContainerPage] }>();
const model = defineModel<DraftPolicy>({ required: true });
const domains = ref<Domain[]>([]);
const domainsError = ref('');
const catalogOnly = computed(() => props.catalogOnly === true);
const unityCatalog = computed(() =>
  ['unity_catalog', 'databricks_unity_catalog'].includes(props.source.source_type),
);
const tab = ref<'containers' | 'rules'>('containers');
const page = ref<ContainerPage>();
const search = ref(props.focus || '');
const status = ref('');
const offset = ref(0);
const loading = ref(false);
const refreshing = ref(false);
const error = ref('');
const selected = ref<number[]>([]);
const expanded = ref<Record<number, ContainerPage>>({});
const childrenLoading = ref<number>();
const childOffsets = ref<Record<number, number>>({});
const category = ref<'scope' | 'domain'>('domain');
const editingIndex = ref<number>();
// A rule editor holds input only; all resulting matches are evaluated by the server.
const editor = ref<
  Pick<ScopeRuleInput, 'name' | 'kind' | 'pattern'> & {
    match: NonNullable<ScopeRuleInput['match']>;
    parent_identity: string;
    enabled: boolean;
    action: string;
    domain_id: string;
  }
>({
  name: '',
  kind: 'catalog',
  match: 'glob',
  pattern: '',
  parent_identity: '',
  enabled: true,
  action: 'domain',
  domain_id: '',
});
const testResults = ref<ContainerPage>();
const testing = ref(false);
const editorError = ref('');
const ruleDirty = ref(false);
const editorGuard = useUnsavedChanges(() => editor.value, {
  busy: () => props.busy || testing.value,
});
const visibleRows = computed(() => {
  const rows: ContainerDecision[] = [];
  for (const row of page.value?.items || []) {
    rows.push(row);
    rows.push(...(expanded.value[row.id]?.items || []));
  }
  return rows;
});
const selectedRows = computed(() =>
  visibleRows.value.filter((row) => selected.value.includes(row.id)),
);
const scopeRules = computed(() =>
  model.value.scope_rules.map((rule, index) => ({ rule, index, category: 'scope' as const })),
);
const domainRules = computed(() =>
  model.value.domain_rules.map((rule, index) => ({ rule, index, category: 'domain' as const })),
);
const rules = computed(() => [...scopeRules.value, ...domainRules.value]);
const statuses = [
  ['', 'All decisions'],
  ['included', 'Included'],
  ['excluded', 'Excluded'],
  ['pending', 'Pending'],
  ['unmapped', 'Unmapped'],
  ['conflicting', 'Conflicting'],
  ['newly_discovered', 'Newly discovered'],
];
let changedControl: HTMLSelectElement | undefined;
let requestId = 0;
let debounce: ReturnType<typeof setTimeout> | undefined;
let controller: AbortController | undefined;
onBeforeUnmount(() => {
  clearTimeout(debounce);
  controller?.abort();
  requestId++;
});
async function loadDomains() {
  // Domain choices come from the directory; the save API independently enforces assignment authority.
  try {
    domains.value = await listDomains();
    domainsError.value = '';
  } catch {
    domainsError.value = 'Unable to load data domains.';
  }
}
async function load(preserveContext = false) {
  // Saved assignments refresh decisions in place; navigation alone clears the current selection and tree.
  const id = ++requestId;
  controller?.abort();
  controller = new AbortController();
  loading.value = true;
  refreshing.value = preserveContext;
  error.value = '';
  if (!preserveContext) {
    selected.value = [];
    expanded.value = {};
  }
  try {
    const result = await containerDecisions(
      props.source.id,
      props.record.id,
      {
        search: search.value,
        kind: catalogOnly.value ? 'catalog' : undefined,
        status: status.value,
        offset: offset.value,
        limit: 15,
        ...(!search.value && !status.value ? { parent_id: 0 } : {}),
      },
      controller.signal,
    );
    if (id === requestId) {
      page.value = result;
      if (preserveContext) {
        // Expanded schemas use the same saved revision; never leave inherited domain values stale.
        const parents = result.items.filter((row) => expanded.value[row.id]);
        const children = await Promise.all(
          parents.map(async (row) => ({
            id: row.id,
            page: await containerDecisions(
              props.source.id,
              props.record.id,
              {
                parent_id: row.id,
                offset: childOffsets.value[row.id] || 0,
                limit: 15,
              },
              controller?.signal,
            ),
          })),
        );
        if (id !== requestId) return;
        expanded.value = Object.fromEntries(children.map((child) => [child.id, child.page]));
        selected.value = selected.value.filter((selectedId) =>
          visibleRows.value.some((row) => row.id === selectedId),
        );
      }
      emit('page', result);
    }
  } catch (caught) {
    if (id === requestId)
      error.value =
        caught instanceof Error ? caught.message : 'Container decisions unavailable. Retry.';
  } finally {
    if (id === requestId) loading.value = false;
  }
}
watch([search, status], () => {
  offset.value = 0;
  clearTimeout(debounce);
  debounce = setTimeout(load, 250);
});
watch(
  () => props.record.revision,
  () => {
    testResults.value = undefined;
    void load(true);
  },
);
watch(
  () => props.initialPage,
  (value) => {
    // The parent echoes our page event; that acknowledgement must not clear selections or expanded schemas.
    if (value === page.value) return;
    if (value && !search.value && !status.value && !offset.value) {
      page.value = value;
      expanded.value = {};
      selected.value = [];
    }
  },
);
watch(
  () => props.busy,
  async (busy) => {
    if (busy || !changedControl) return;
    // Saving temporarily disables the select; return keyboard focus without moving the page or stealing another control's focus.
    const control = changedControl;
    changedControl = undefined;
    await nextTick();
    if (control.isConnected && !control.disabled && document.activeElement === document.body)
      control.focus({ preventScroll: true });
  },
);
onMounted(() => {
  void loadDomains();
  void load();
});
async function toggle(row: ContainerDecision, more = false) {
  // Each expanded parent has its own bounded child page, including large schema collections.
  if (expanded.value[row.id] && !more) {
    delete expanded.value[row.id];
    return;
  }
  childrenLoading.value = row.id;
  error.value = '';
  const childOffset = more ? (childOffsets.value[row.id] || 0) + 15 : 0;
  try {
    expanded.value[row.id] = await containerDecisions(props.source.id, props.record.id, {
      parent_id: row.id,
      offset: childOffset,
      limit: 15,
    });
    childOffsets.value[row.id] = childOffset;
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'Schemas unavailable.';
  } finally {
    childrenLoading.value = undefined;
  }
}
function domainLabel(kind: string, id?: number | null) {
  // Enterprise shared and Unassigned remain distinct even though neither has a domain ID.
  return kind === 'enterprise_shared'
    ? 'Enterprise shared'
    : kind === 'unassigned'
      ? 'Unassigned'
      : domains.value.find((d) => d.id === id)?.name ||
        (id === props.source.data_domain_id ? props.source.data_domain_name : null) ||
        `Data domain ${id}`;
}
function exact(rule: ScopeRuleInput | DomainRuleInput, row: ContainerDecision) {
  // Manual selections are exact, parent-qualified rules; patterns and inherited rules remain intact.
  return (
    rule.match === 'exact' &&
    rule.kind === row.kind &&
    rule.pattern === row.name &&
    (rule.parent_identity || null) === (row.parent_identity || null)
  );
}
function scopeValue(row: ContainerDecision) {
  // An exact selection is editable independently of inherited pattern decisions.
  return model.value.scope_rules.find((rule) => exact(rule, row))?.action || 'inherit';
}
function domainValue(row: ContainerDecision) {
  // Show the saved selection while keeping effective assignment server-owned.
  const rule = model.value.domain_rules.find((rule) => exact(rule, row));
  return !rule ? 'inherit' : rule.action === 'domain' ? String(rule.domain_id) : rule.action;
}
function applyRows(rows: ContainerDecision[], decision?: string, assignment?: string) {
  // Bulk actions touch only the visibly selected names; descendant inheritance remains a server rule.
  const next = {
    ...model.value,
    scope_rules: [...model.value.scope_rules],
    domain_rules: [...model.value.domain_rules],
  };
  for (const row of rows) {
    const target = {
      name: `${row.kind} · ${row.name}`,
      kind: row.kind,
      match: 'exact' as const,
      pattern: row.name,
      parent_identity: row.parent_identity,
      enabled: true,
    };
    if (decision) {
      next.scope_rules = next.scope_rules.filter((rule) => !exact(rule, row));
      if (decision !== 'inherit')
        next.scope_rules.push({ ...target, action: decision as 'include' | 'exclude' });
    }
    if (assignment) {
      next.domain_rules = next.domain_rules.filter((rule) => !exact(rule, row));
      if (assignment !== 'inherit') {
        const action =
          assignment === 'enterprise_shared' || assignment === 'unassigned' ? assignment : 'domain';
        next.domain_rules.push({
          ...target,
          action,
          domain_id: action === 'domain' ? Number(assignment) : null,
        });
      }
    }
  }
  model.value = next;
  testResults.value = undefined;
}
async function changeRow(row: ContainerDecision, event: Event, kind: 'scope' | 'domain') {
  const control = event.target as HTMLSelectElement;
  const value = control.value;
  changedControl = document.activeElement === control ? control : undefined;
  applyRows([row], kind === 'scope' ? value : undefined, kind === 'domain' ? value : undefined);
  await nextTick();
  emit('save');
}
async function bulk(event: Event) {
  const value = (event.target as HTMLSelectElement).value;
  if (value.startsWith('domain:')) applyRows(selectedRows.value, undefined, value.slice(7));
  else applyRows(selectedRows.value, value);
  await nextTick();
  emit('save');
  (event.target as HTMLSelectElement).value = '';
  selected.value = [];
}
function edit(
  rule?: ScopeRuleInput | DomainRuleInput,
  index?: number,
  type: 'scope' | 'domain' = 'domain',
) {
  // Existing rules can be revised without changing their order or silently picking a conflict winner.
  category.value = type;
  editingIndex.value = index;
  testResults.value = undefined;
  editorError.value = '';
  ruleDirty.value = false;
  editor.value = {
    name: rule?.name || '',
    kind: rule?.kind || 'catalog',
    match: rule?.match || 'glob',
    pattern: rule?.pattern || '',
    parent_identity: rule?.parent_identity || '',
    enabled: rule?.enabled ?? true,
    action: rule?.action || (type === 'scope' ? 'include' : 'domain'),
    domain_id: rule && 'domain_id' in rule ? String(rule.domain_id || '') : '',
  };
  editorGuard.markSaved();
}
async function commitRule() {
  // Validate required inputs locally; regex safety and assignment grants are server-validated.
  if (unityCatalog.value && editor.value.match === 'regex') {
    editorError.value = 'Choose Exact or Glob for Unity Catalog mapping rules.';
    return undefined;
  }
  if (
    !editor.value.name.trim() ||
    !editor.value.pattern.trim() ||
    (category.value === 'domain' && editor.value.action === 'domain' && !editor.value.domain_id)
  ) {
    editorError.value = 'Enter a rule name, expression and applicable data domain.';
    return undefined;
  }
  const target = {
    name: editor.value.name.trim(),
    kind: editor.value.kind,
    match: editor.value.match,
    pattern: editor.value.pattern,
    parent_identity: editor.value.parent_identity.trim() || null,
    enabled: editor.value.enabled,
  };
  const next = {
    ...model.value,
    scope_rules: [...model.value.scope_rules],
    domain_rules: [...model.value.domain_rules],
  };
  const index =
    editingIndex.value ??
    (category.value === 'scope' ? next.scope_rules.length : next.domain_rules.length);
  if (category.value === 'scope')
    next.scope_rules[index] = { ...target, action: editor.value.action as 'include' | 'exclude' };
  else
    next.domain_rules[index] = {
      ...target,
      action: editor.value.action as DomainRuleInput['action'],
      domain_id: editor.value.action === 'domain' ? Number(editor.value.domain_id) : null,
    };
  model.value = next;
  editingIndex.value = index;
  ruleDirty.value = false;
  editorGuard.markSaved();
  await nextTick();
  return index;
}
async function saveRule(test = false) {
  const index = await commitRule();
  if (index === undefined) return;
  if (!test) {
    emit('save');
    return;
  }
  testing.value = true;
  testResults.value = await props.testRule(category.value, index);
  testing.value = false;
}
async function removeRule(type: 'scope' | 'domain', index: number) {
  // Removing a draft rule restores policy inheritance; it never deletes discovered metadata.
  const next = {
    ...model.value,
    scope_rules: [...model.value.scope_rules],
    domain_rules: [...model.value.domain_rules],
  };
  (type === 'scope' ? next.scope_rules : next.domain_rules).splice(index, 1);
  model.value = next;
  edit();
  await nextTick();
  emit('save');
}
function hasMoreChildren(row: ContainerDecision) {
  // Child pagination has an independent cursor under each expanded catalog.
  return (childOffsets.value[row.id] || 0) + 15 < (expanded.value[row.id]?.total || 0);
}
function navigatePage(delta: number) {
  // Paging clears selections so bulk actions cannot accidentally include hidden rows.
  offset.value += delta;
  void load();
}

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() =>
  [
    { id: 'containers', label: props.catalogOnly ? 'Catalogs' : 'Catalogs & schemas' },
    { id: 'rules', label: 'Rules', count: rules.value.length },
  ].map((item) => ({
    ...item,
    controlId: `scan-mapping-${item.id}-tab`,
    panelId: `scan-mapping-${item.id}-panel`,
  })),
);
</script>
<template>
  <div class="scan-mapping">
    <ScanPolicySummary :summary="page?.summary" />
    <div class="scan-notice">
      <SlidersHorizontal :size="18" aria-hidden="true" /><span
        >Exclusions always win, including parent exclusions. A data domain assignment never makes an
        excluded container eligible.</span
      >
    </div>
    <div class="scan-defaults scan-card">
      <label
        >Default scan action<select
          :value="model.default_scan_action"
          @change="
            model = {
              ...model,
              default_scan_action: ($event.target as HTMLSelectElement)
                .value as DraftPolicy['default_scan_action'],
            }
          "
          :disabled="busy"
        >
          <option value="include">Include unless excluded</option>
          <option value="exclude">Exclude unless included</option>
        </select></label
      >
      <label
        >Unmatched data domain<select
          :value="model.unmatched_domain_action"
          @change="
            model = {
              ...model,
              unmatched_domain_action: ($event.target as HTMLSelectElement)
                .value as DraftPolicy['unmatched_domain_action'],
            }
          "
          :disabled="busy"
        >
          <option value="source_default">Use source default</option>
          <option value="unassigned">Unassigned</option>
        </select></label
      >
      <p>
        New containers follow these defaults and your saved matching rules.
        <strong v-if="dirty">Save draft to refresh server decisions.</strong>
      </p>
    </div>
    <div class="scan-mapping-layout">
      <section class="scan-card scan-containers" aria-label="Container mapping">
        <MarketplacePageNavigation
          scope="section"
          :items="pageNavigationItems"
          :active-id="tab"
          mode="tabs"
          @select="(id) => (tab = id as typeof tab)"
          aria-label="Scan mapping views"
        />
        <div
          :id="`scan-mapping-${tab}-panel`"
          role="tabpanel"
          :aria-labelledby="`scan-mapping-${tab}-tab`"
        >
          <template v-if="tab === 'containers'">
            <p v-if="catalogOnly" class="scan-context">
              Catalog names only. Schemas, tables, views, columns and asset counts are collected by
              metadata scans.
            </p>
            <div class="scan-toolbar">
              <label class="scan-search"
                ><Search :size="16" aria-hidden="true" /><input
                  v-model="search"
                  :aria-label="catalogOnly ? 'Search catalogs' : 'Search catalogs and schemas'"
                  :placeholder="catalogOnly ? 'Search catalogs…' : 'Search catalogs and schemas…'"
                  type="search" /></label
              ><label class="sr-only" for="scan-status">Container status</label
              ><select id="scan-status" v-model="status">
                <option v-for="[value, label] in statuses" :key="value" :value="value">
                  {{ label }}
                </option></select
              ><button
                type="button"
                class="secondary-button"
                :disabled="busy || (!catalogOnly && jobActive)"
                @click="emit('discover')"
              >
                <RefreshCw :size="15" />
                {{
                  (catalogOnly ? discovering : jobActive)
                    ? 'Discovering…'
                    : catalogOnly
                      ? 'Discover catalogs'
                      : 'Refresh discovery'
                }}
              </button>
            </div>
            <p v-if="error" class="scan-notice scan-notice--error" role="alert">
              {{ error }} <button type="button" @click="load(true)">Retry</button>
            </p>
            <p v-if="catalogOnly && discovering && !page?.total" role="status">
              Fetching catalogs from Unity Catalog…
            </p>
            <p
              v-if="loading && !discovering"
              role="status"
              :class="{ 'sr-only': !!page && refreshing }"
            >
              {{
                page && refreshing
                  ? 'Updating container decisions…'
                  : 'Loading container decisions…'
              }}
            </p>
            <p v-if="!loading && !discovering && !page?.total" class="scan-empty">
              {{
                search || status
                  ? 'No containers match these filters.'
                  : catalogOnly
                    ? 'No catalogs discovered yet. Discover catalogs to fetch names without importing assets.'
                    : 'No catalogs or schemas discovered yet. Refresh discovery to inventory names without importing assets.'
              }}
            </p>
            <template v-if="page?.total && (!loading || refreshing)">
              <div class="scan-selection">
                <label
                  ><input
                    type="checkbox"
                    :checked="!!visibleRows.length && selected.length === visibleRows.length"
                    @change="
                      selected = ($event.target as HTMLInputElement).checked
                        ? visibleRows.map((row) => row.id)
                        : []
                    "
                  />
                  Select this visible page</label
                ><span
                  >{{ selected.length }} selected · selections clear on page or filter changes</span
                ><select
                  aria-label="Bulk action on selected containers"
                  :disabled="!selected.length || busy || !!domainsError"
                  @change="bulk"
                >
                  <option value="">Bulk actions…</option>
                  <option value="include">Include selected</option>
                  <option value="exclude">Exclude selected</option>
                  <option value="inherit">Inherit scan decision</option>
                  <option value="domain:enterprise_shared">Assign Enterprise shared</option>
                  <option value="domain:unassigned">Assign Unassigned</option>
                  <option v-for="domain in domains" :key="domain.id" :value="`domain:${domain.id}`">
                    Assign {{ domain.name }}
                  </option>
                </select>
              </div>
              <div class="scan-table-scroll" :aria-busy="loading">
                <table class="scan-table">
                  <thead>
                    <tr>
                      <th scope="col"><span class="sr-only">Select</span></th>
                      <th scope="col">Container</th>
                      <th scope="col">Scan decision</th>
                      <th scope="col">Effective data domain</th>
                      <th scope="col">Assignment source</th>
                    </tr>
                  </thead>
                  <tbody>
                    <template v-for="row in visibleRows" :key="row.id"
                      ><tr :class="{ 'scan-row-excluded': row.state === 'excluded' }">
                        <td>
                          <input
                            v-model="selected"
                            type="checkbox"
                            :value="row.id"
                            :aria-label="`Select ${row.kind} ${row.name}`"
                          />
                        </td>
                        <td>
                          <div
                            class="scan-container-name"
                            :class="{ 'scan-container-name--child': row.parent_id }"
                          >
                            <button
                              v-if="!catalogOnly && row.children_count && !search && !status"
                              type="button"
                              class="scan-expand"
                              :aria-expanded="!!expanded[row.id]"
                              :aria-label="`${expanded[row.id] ? 'Collapse' : 'Expand'} ${row.name}`"
                              :disabled="childrenLoading === row.id"
                              @click="toggle(row)"
                            >
                              <ChevronDown v-if="expanded[row.id]" :size="16" /><ChevronRight
                                v-else
                                :size="16"
                              /></button
                            ><component
                              :is="row.kind === 'catalog' ? Layers : Database"
                              :size="17"
                              aria-hidden="true"
                            />
                            <div>
                              <strong>{{ row.name }}</strong
                              ><small
                                >{{ row.kind
                                }}<template v-if="row.newly_discovered"> · New</template></small
                              >
                            </div>
                          </div>
                          <small v-if="row.parent_id" class="scan-parent">{{
                            decodeURIComponent(row.parent_identity?.split('/').slice(-1)[0] || '')
                          }}</small>
                        </td>
                        <td>
                          <span class="scan-state" :class="`scan-state--${row.state}`">{{
                            row.state
                          }}</span
                          ><select
                            :aria-label="`Scan decision for ${row.name}`"
                            :value="scopeValue(row)"
                            :disabled="busy"
                            @change="changeRow(row, $event, 'scope')"
                          >
                            <option value="inherit">Inherit decision</option>
                            <option value="include">Include</option>
                            <option value="exclude">Exclude</option></select
                          ><small v-if="row.state === 'pending'">{{
                            row.pending_reason === 'review'
                              ? 'Excluded by default; awaiting an explicit scan decision.'
                              : 'Enumeration incomplete; refresh discovery.'
                          }}</small>
                          <details v-else>
                            <summary>Why?</summary>
                            <small>{{ (row.decision.explanation || []).join('; ') }}</small>
                          </details>
                        </td>
                        <td>
                          <strong>{{
                            domainLabel(row.decision.domain_kind, row.decision.domain_id)
                          }}</strong
                          ><select
                            :aria-label="`Data domain for ${row.name}`"
                            :value="domainValue(row)"
                            :disabled="busy || !!domainsError"
                            @change="changeRow(row, $event, 'domain')"
                          >
                            <option value="inherit">Inherit assignment</option>
                            <option value="enterprise_shared">Enterprise shared</option>
                            <option value="unassigned">Unassigned</option>
                            <option
                              v-for="domain in domains"
                              :key="domain.id"
                              :value="String(domain.id)"
                            >
                              {{ domain.name }}
                            </option>
                          </select>
                        </td>
                        <td>
                          <small>{{ row.assignment_source }}</small
                          ><span v-if="row.decision.conflict" class="scan-conflict"
                            >Held out: resolve conflicting mappings.</span
                          >
                        </td>
                      </tr>
                      <tr v-if="expanded[row.id] && (expanded[row.id]?.total || 0) > 15">
                        <td colspan="5">
                          <span
                            >{{ childOffsets[row.id] || 0 }}–{{
                              Math.min(
                                (childOffsets[row.id] || 0) + 15,
                                expanded[row.id]?.total || 0,
                              )
                            }}
                            of {{ expanded[row.id]?.total || 0 }} schemas under {{ row.name }}</span
                          ><button
                            type="button"
                            class="secondary-button"
                            @click="toggle(row, hasMoreChildren(row))"
                          >
                            {{ hasMoreChildren(row) ? 'Next schemas' : 'Collapse' }}
                          </button>
                        </td>
                      </tr></template
                    >
                  </tbody>
                </table>
              </div>
              <div class="scan-pagination">
                <span
                  >{{ offset + 1 }}–{{ Math.min(offset + 15, page.total) }} of {{ page.total }}
                  {{ !search && !status ? 'root containers' : 'matching containers' }}</span
                ><button
                  type="button"
                  class="secondary-button"
                  :disabled="!offset || loading"
                  @click="navigatePage(-15)"
                >
                  Previous</button
                ><button
                  type="button"
                  class="secondary-button"
                  :disabled="offset + 15 >= page.total || loading"
                  @click="navigatePage(15)"
                >
                  Next
                </button>
              </div>
            </template>
          </template>
          <template v-else
            ><div class="scan-toolbar">
              <p>
                Exact mappings and patterns are evaluated together. Rule order never resolves a
                conflict.
              </p>
              <button type="button" class="secondary-button" @click="edit()">
                <Plus :size="16" /> Add rule
              </button>
            </div>
            <p v-if="!rules.length" class="scan-empty">
              No rules yet. Use the editor to add a mapping or exclusion.
            </p>
            <ul v-else class="scan-rule-list">
              <li v-for="entry in rules" :key="`${entry.category}:${entry.index}`">
                <button type="button" @click="edit(entry.rule, entry.index, entry.category)">
                  <strong>{{ entry.rule.name }}</strong
                  ><small
                    >{{ entry.category }} · {{ entry.rule.kind }} · {{ entry.rule.match }} “{{
                      entry.rule.pattern
                    }}” · {{ entry.rule.action
                    }}{{ entry.rule.enabled ? '' : ' · Disabled' }}</small
                  ></button
                ><button
                  type="button"
                  class="scan-expand"
                  :aria-label="`Remove ${entry.rule.name}`"
                  :disabled="busy"
                  @click="removeRule(entry.category, entry.index)"
                >
                  <Trash2 :size="16" />
                </button>
              </li></ul
          ></template>
        </div>
      </section>
      <aside class="scan-card scan-rule-editor" aria-labelledby="scan-rule-editor-title">
        <header>
          <h3 id="scan-rule-editor-title">
            {{ editingIndex === undefined ? 'Add a rule' : 'Edit rule' }}
          </h3>
          <button type="button" class="secondary-button" @click="edit()">
            <Plus :size="14" /> New
          </button>
        </header>
        <form @submit.prevent="saveRule()" @input="ruleDirty = true">
          <label
            >Rule name<input
              v-model="editor.name"
              required
              maxlength="255"
              placeholder="e.g. Finance production catalogs"
          /></label>
          <div class="scan-form-pair">
            <label
              >Rule purpose<select
                v-model="category"
                @change="editor.action = category === 'scope' ? 'include' : 'domain'"
              >
                <option value="domain">Domain assignment</option>
                <option value="scope">Scan scope</option>
              </select></label
            ><label
              >Target<select v-model="editor.kind">
                <option value="catalog">Catalog</option>
                <option value="database">Database</option>
                <option value="schema">Schema</option>
              </select></label
            >
          </div>
          <label
            >Exact parent scope (optional)<input
              v-model="editor.parent_identity"
              placeholder="Source-qualified parent identity"
              list="scan-parent-options"
              maxlength="700"
            /><datalist id="scan-parent-options">
              <option
                v-for="row in page?.items || []"
                :key="row.id"
                :value="row.canonical_identity"
              >
                {{ row.name }}
              </option>
            </datalist></label
          >
          <label
            >Match type<select v-model="editor.match">
              <option value="exact">Exact name</option>
              <option value="glob">Glob pattern</option>
              <option v-if="!unityCatalog" value="regex">Bounded regex</option>
            </select></label
          >
          <label
            >Expression<input
              v-model="editor.pattern"
              required
              maxlength="256"
              placeholder="e.g. prod_finance*"
              spellcheck="false" /></label
          ><small>{{
            editor.match === 'regex'
              ? 'Full-name match. No groups, alternatives or backreferences; at most one repetition.'
              : editor.match === 'glob'
                ? 'Use * for any characters and ? for one character. Names are case-sensitive.'
                : 'Match the original container name exactly, including case.'
          }}</small>
          <label
            >Action<select v-model="editor.action">
              <template v-if="category === 'scope'"
                ><option value="include">Include</option>
                <option value="exclude">Exclude</option></template
              ><template v-else
                ><option value="domain">Assign data domain</option>
                <option value="enterprise_shared">Enterprise shared</option>
                <option value="unassigned">Unassigned</option></template
              >
            </select></label
          >
          <label v-if="category === 'domain' && editor.action === 'domain'"
            >Data domain<select v-model="editor.domain_id" required :disabled="!!domainsError">
              <option value="" disabled>Select a data domain</option>
              <option v-for="domain in domains" :key="domain.id" :value="String(domain.id)">
                {{ domain.name }}
              </option>
            </select></label
          >
          <p v-if="domainsError" role="alert">
            {{ domainsError }} <button type="button" @click="loadDomains">Retry</button>
          </p>
          <label class="scan-checkbox"
            ><input v-model="editor.enabled" type="checkbox" /> Enabled</label
          >
          <p v-if="editorError" role="alert" class="scan-conflict">{{ editorError }}</p>
          <small v-if="ruleDirty">Rule changes have not been saved to the draft.</small>
          <div class="scan-editor-actions">
            <button
              type="button"
              class="secondary-button"
              :disabled="busy || testing"
              @click="saveRule(true)"
            >
              {{ testing ? 'Testing…' : 'Test rule' }}</button
            ><button type="submit" class="save-button" :disabled="busy || testing">
              Save rule
            </button>
          </div>
        </form>
        <div v-if="testResults" class="scan-rule-test" role="status">
          <strong>{{ testResults.total }} actual matching containers</strong>
          <p v-if="!testResults.total">
            No discovered names match this rule. Future names may match.
          </p>
          <ul>
            <li v-for="row in testResults.items" :key="row.id">
              {{ row.name }} ·
              {{
                row.decision.conflict
                  ? 'Conflicting — held out'
                  : row.decision.eligible
                    ? 'Included'
                    : 'Excluded'
              }}
            </li>
          </ul>
          <small v-if="testResults.total > testResults.items.length"
            >Showing first {{ testResults.items.length }} matches.</small
          >
        </div>
      </aside>
    </div>
  </div>
</template>

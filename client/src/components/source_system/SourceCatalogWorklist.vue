<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { Layers, MoreHorizontal, Pencil, Trash2, Search, RefreshCw, Undo2 } from '@lucide/vue';
import {
  catalogSnapshot,
  validateCatalogSnapshot,
  saveCatalogOperation,
  getCatalogEditor,
  type CatalogOperation,
  type CatalogWorklist,
} from '../../services/catalogReview';
import {
  copyCatalogDraft,
  projectCatalogWorkspace,
  removeRegexCatalogRules,
  stageCatalogOperation,
  suggestCatalogRuleName,
} from '../../services/catalogWorkspace';
import {
  editablePolicy,
  type DraftPolicy,
  type PolicyRead,
} from '../../services/sourceScanPolicies';
import type { CatalogRuleRead } from '../../services/generated/catalog_rule_read';
import type { CatalogConflict } from '../../services/generated/catalog_conflict';
import {
  testSourceConnection,
  type ConnectionTestResult,
  type SourceSystem,
} from '../../services/sourceSystems';
import SourceConnectionTest from './SourceConnectionTest.vue';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import { blankCatalogEditor } from '../../composables/useCatalogEditorSession';
import { ApiError } from '../../services/auth';
import { confirmAction } from '../../composables/useActionConfirmation';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import AppSelect, { type AppSelectOption } from '../shared/AppSelect.vue';
import { listDomains, type Domain } from '../../services/domains';

const props = defineProps<{
  source: SourceSystem;
  record: PolicyRead;
  busy: boolean;
  discovering: boolean;
}>();
const emit = defineEmits<{ changed: [policy: PolicyRead]; busy: [value: boolean]; discover: [] }>();
// Catalog samples use the saved connection without changing the working copy or its rules.
const sample = ref<{ catalog: string; result: ConnectionTestResult | null; error: string }>();
const sampling = ref(false);
async function testCatalog(catalog: string) {
  if (sampling.value) return;
  sampling.value = true;
  const current = { catalog, result: null, error: '' };
  sample.value = current;
  try {
    sample.value = { ...current, result: await testSourceConnection(props.source.id, catalog) };
  } catch {
    sample.value = {
      ...current,
      error: 'Connection test unavailable. Check the saved connection and try again.',
    };
  } finally {
    sampling.value = false;
  }
}
const snapshot = ref<CatalogWorklist>();
const working = ref<DraftPolicy>(editablePolicy(props.record));
const validatedDraft = ref('');
const category = ref('needs_review');
const search = ref('');
const searchInput = ref<HTMLInputElement>();
const offset = ref(0);
const tab = ref<'catalogs' | 'rules'>('catalogs');
// Counts describe the staged rule list while tab changes retain all pending catalog decisions.
const worklistTabs = computed(() => [
  {
    id: 'catalog-worklist-catalogs-tab',
    label: 'Catalogs',
    panelId: 'catalog-worklist-catalogs-panel',
  },
  {
    id: 'catalog-worklist-rules-tab',
    label: 'Rules',
    panelId: 'catalog-worklist-rules-panel',
    count: page.value?.rules.length ?? 0,
  },
]);
const selected = ref<number[]>([]);
const detail = ref<number>();
const loading = ref(props.discovering);
const inventoryReady = ref(false);
const restoringEditor = ref(true);
const restoredEditorRevision = ref<number>();
const saving = ref(false);
const error = ref('');
const feedback = ref('');
const undo = ref<DraftPolicy>();
const pendingMutation = ref<CatalogOperation>();
const validationIssues = ref<CatalogConflict[]>([]);
const editor = ref(blankCatalogEditor());
const ruleError = ref('');
const domainDirectory = ref<Domain[]>([]);
const domainsLoading = ref(true);
const domainsError = ref('');
// The directory supplies hierarchy only; the catalog snapshot remains the authority for selectable Domains.
const domainOptions = computed<AppSelectOption<string>[]>(() => {
  const allowed = new Set((page.value?.domains ?? []).map((domain) => domain.id));
  const parents = new Map(
    domainDirectory.value.map((domain) => [domain.id, domain.parent_domain_id]),
  );
  return [
    ...(page.value?.allow_shared
      ? [{ value: 'enterprise_shared', label: 'Enterprise shared' }]
      : []),
    ...(page.value?.allow_unassigned ? [{ value: 'unassigned', label: 'Unassigned' }] : []),
    ...(page.value?.domains ?? []).map((domain) => {
      const parent = parents.get(domain.id);
      return {
        value: String(domain.id),
        label: domain.name,
        parentValue: parent != null && allowed.has(parent) ? String(parent) : undefined,
      };
    }),
  ];
});
async function loadDomainHierarchy() {
  // Show directory failures explicitly instead of presenting a misleading flat ownership list.
  domainsLoading.value = true;
  domainsError.value = '';
  try {
    domainDirectory.value = await listDomains();
  } catch {
    domainsError.value = 'Unable to load the Data Domain hierarchy. Retry to choose a domain.';
  } finally {
    domainsLoading.value = false;
  }
}

const serialize = () => JSON.stringify(working.value);
const guard = useUnsavedChanges(serialize, {
  ready: () => !!snapshot.value,
  busy: () => saving.value,
});
const editorGuard = useUnsavedChanges(() => JSON.stringify(editor.value), {
  busy: () => saving.value,
});
const projection = computed(() =>
  snapshot.value
    ? projectCatalogWorkspace(
        snapshot.value,
        working.value,
        props.source,
        serialize() !== validatedDraft.value,
      )
    : undefined,
);
const visibleValidation = computed(() =>
  validationIssues.value.length ? validationIssues.value : (projection.value?.validation ?? []),
);
const canReview = computed(
  () =>
    !!snapshot.value &&
    inventoryReady.value &&
    !loading.value &&
    !restoringEditor.value &&
    !saving.value &&
    !visibleValidation.value.some((issue) => issue.blocking),
);
const filtered = computed(
  () =>
    projection.value?.items.filter(
      (row) =>
        (category.value === 'all' || row.state === category.value) &&
        row.name.toLocaleLowerCase().includes(search.value.toLocaleLowerCase()),
    ) ?? [],
);
const page = computed(() =>
  projection.value
    ? {
        ...projection.value,
        items: filtered.value.slice(offset.value, offset.value + 15),
        total: filtered.value.length,
      }
    : undefined,
);
const editing = computed(() => tab.value === 'rules' || category.value === 'needs_review');
const blocked = computed(
  () =>
    props.busy || saving.value || loading.value || restoringEditor.value || !!pendingMutation.value,
);
const progress = computed(() =>
  page.value?.counts.all
    ? Math.round((100 * page.value.counts.resolved) / page.value.counts.all)
    : 0,
);
const categories = [
  ['needs_review', 'Needs review'],
  ['included', 'Included'],
  ['excluded', 'Excluded'],
  ['conflicts', 'Conflicts'],
  ['all', 'All'],
] as const;
let controller: AbortController | undefined;
let sequence = 0;
let editorRestored = false;
let editorRestoration: Promise<void> = Promise.resolve();
onBeforeUnmount(() => {
  sequence++;
  controller?.abort();
});
watch([category, search, tab], () => {
  offset.value = 0;
  selected.value = [];
  detail.value = undefined;
});
watch([() => props.source.id, () => props.record.id], () => {
  snapshot.value = undefined;
  inventoryReady.value = false;
  editor.value = blankCatalogEditor();
  ruleError.value = '';
  editorGuard.markSaved();
  editorRestored = false;
  editorRestoration = restoreEditor();
  if (!props.discovering) void load();
});
watch(
  () => props.discovering,
  (value) => {
    if (value) {
      sequence++;
      controller?.abort();
      loading.value = true;
      inventoryReady.value = false;
    }
  },
);
function message(caught: unknown) {
  return caught instanceof Error ? caught.message : 'Unable to update catalog rules. Retry.';
}
async function load(preserve = false) {
  const request = ++sequence;
  controller?.abort();
  controller = new AbortController();
  loading.value = true;
  inventoryReady.value = false;
  error.value = '';
  try {
    const result = await catalogSnapshot(props.source.id, props.record.id, controller.signal);
    if (request !== sequence) return;
    if (preserve && result.policy.revision !== props.record.revision)
      throw new Error(
        'The shared draft changed. Local work is preserved. Reload explicitly to discard it.',
      );
    snapshot.value = result;
    if (!preserve) {
      working.value = editablePolicy(result.policy);
      validatedDraft.value = serialize();
      pendingMutation.value = undefined;
      undo.value = undefined;
      validationIssues.value = result.validation ?? [];
      emit('changed', result.policy);
      guard.markSaved();
      working.value = removeRegexCatalogRules(working.value);
      if (guard.dirty.value) {
        validationIssues.value = [];
        feedback.value =
          'Existing Regex rules were removed from this working copy. Publish to apply their removal.';
      }
      if (
        !working.value.catalog_review_enabled &&
        !working.value.scope_rules.length &&
        !working.value.domain_rules.length &&
        !result.delegated_rule_keys?.length &&
        !result.items.some((item) => item.decision.filter_group_id)
      ) {
        // An empty editor starts unresolved without changing the published legacy default.
        working.value = stageCatalogOperation(
          working.value,
          { revision: result.policy.revision, operation: 'convert' },
          result.items,
        );
        validationIssues.value = [];
        feedback.value =
          'This empty working copy starts with all catalogs in Needs review. Published behavior stays unchanged until Publish.';
      }
    } else {
      // Discovery refreshes inventory, never silently replaces staged rule changes.
      validatedDraft.value = JSON.stringify(editablePolicy(result.policy));
    }
    if (preserve) {
      const previousSelection = selected.value.length;
      const available = new Set(
        projection.value?.items
          .filter((item) => item.state === 'needs_review')
          .map((item) => item.id),
      );
      selected.value = selected.value.filter((id) => available.has(id));
      if (previousSelection !== selected.value.length)
        feedback.value =
          'Catalogs no longer available for review were removed from the selection. Staged rules and rule form values are preserved.';
      offset.value = Math.min(
        offset.value,
        Math.max(0, Math.ceil(filtered.value.length / 15) - 1) * 15,
      );
    } else {
      selected.value = [];
      offset.value = 0;
    }
    inventoryReady.value = true;
    return true;
  } catch (caught) {
    if (request === sequence && !(caught instanceof DOMException && caught.name === 'AbortError'))
      error.value = message(caught);
    return false;
  } finally {
    if (request === sequence) loading.value = false;
  }
}
async function reload() {
  await guard.confirm(() => void load());
}
async function restoreEditor() {
  const sourceId = props.source.id,
    policyId = props.record.id;
  restoringEditor.value = true;
  try {
    // Older unfinished editor work is restored once, but new typing stays local.
    const saved = await getCatalogEditor(sourceId, policyId);
    if (sourceId !== props.source.id || policyId !== props.record.id) return;
    if (saved.content) {
      if (saved.content.match !== 'regex')
        editor.value = {
          ...blankCatalogEditor(),
          ...saved.content,
          key: saved.content.key ?? undefined,
        };
      else
        feedback.value =
          'An unfinished Regex rule was discarded. Choose Exact or Glob for new rules.';
      restoredEditorRevision.value = saved.revision;
    }
    editorRestored = true;
  } catch (caught) {
    if (sourceId === props.source.id && policyId === props.record.id) error.value = message(caught);
  } finally {
    if (sourceId === props.source.id && policyId === props.record.id) restoringEditor.value = false;
  }
}
onMounted(async () => {
  void loadDomainHierarchy();
  editorRestoration = restoreEditor();
  if (!props.discovering) await load();
  await editorRestoration;
});
async function prepareInventory() {
  // The fetching dialog covers both provider discovery and complete rule/inventory classification.
  if (!editorRestored && !restoringEditor.value) editorRestoration = restoreEditor();
  const loaded = await load(!!snapshot.value);
  await editorRestoration;
  if (!loaded || !editorRestored)
    throw new Error('Unable to prepare the complete catalog workspace. Retry fetching.');
}
function operation(): CatalogOperation {
  const value = editor.value;
  return {
    revision: props.record.revision,
    operation: 'upsert',
    key: value.key,
    rule: {
      name: value.name.trim(),
      action: value.action,
      match: value.match,
      expression: value.ids.length || value.names.length > 1 ? '' : value.expression,
      container_ids: value.ids,
      names: value.names.length > 1 ? value.names : [],
      domain_kind:
        value.action === 'exclude'
          ? null
          : value.domain === 'enterprise_shared' || value.domain === 'unassigned'
            ? value.domain
            : value.domain
              ? 'domain'
              : null,
      domain_id:
        value.action === 'include' && /^\d+$/.test(value.domain) ? Number(value.domain) : null,
    },
  };
}
function stage(data: CatalogOperation) {
  try {
    const next = removeRegexCatalogRules(
      stageCatalogOperation(working.value, data, snapshot.value?.items ?? []),
    );
    undo.value = copyCatalogDraft(working.value);
    working.value = next;
    selected.value = [];
    offset.value = 0;
    validationIssues.value = [];
    error.value = '';
    feedback.value = 'Changes staged locally. Publish to activate them.';
    return true;
  } catch (caught) {
    error.value = message(caught);
    return false;
  }
}
function saveRule() {
  if (blocked.value || !editing.value) return;
  ruleError.value = '';
  if (stage(operation())) {
    editor.value = blankCatalogEditor();
    editorGuard.markSaved();
  } else {
    ruleError.value = error.value;
    error.value = '';
  }
}
async function resetEditor(rule?: CatalogRuleRead) {
  await editorGuard.run(() => {
    ruleError.value = '';
    editor.value = rule
      ? {
          key: rule.key,
          name: rule.name,
          action: rule.action,
          match: rule.match,
          expression: rule.names.length > 1 ? rule.names.join(', ') : rule.expression,
          ids: [],
          names: rule.names.length > 1 ? rule.names : [],
          domain: rule.domain_kind === 'domain' ? String(rule.domain_id) : (rule.domain_kind ?? ''),
        }
      : blankCatalogEditor();
    editorGuard.markSaved();
  });
}
function changeSelection(event: Event, catalogId?: number) {
  const checkbox = event.currentTarget as HTMLInputElement;
  const { checked } = checkbox;
  const next =
    catalogId === undefined
      ? checked
        ? (page.value?.items.map((row) => row.id) ?? [])
        : []
      : checked
        ? [...selected.value, catalogId]
        : selected.value.filter((id) => id !== catalogId);

  if (!checked || !editorGuard.dirty.value) {
    selected.value = next;
    return;
  }

  // Keep the selection and rule intact until the user confirms switching to catalog selection.
  checkbox.checked = false;
  void editorGuard.run(() => {
    editor.value = blankCatalogEditor();
    editorGuard.markSaved();
    selected.value = next;
  });
}
async function prefillSelected(action: 'include' | 'exclude') {
  if (category.value !== 'needs_review' || !selected.value.length || blocked.value) return;
  const ids = [...selected.value];
  const names =
    snapshot.value?.items.filter((row) => ids.includes(row.id)).map((row) => row.name) ?? [];
  if (
    !(await editorGuard.run(() => {
      ruleError.value = '';
      editor.value = {
        ...blankCatalogEditor(),
        action,
        name: suggestCatalogRuleName(action, names, [
          ...working.value.scope_rules.map((rule) => rule.name),
          ...working.value.domain_rules.map((rule) => rule.name),
          ...(page.value?.rules.map((rule) => rule.name) ?? []),
        ]),
        match: 'exact',
        ids,
        expression: names.join(', '),
      };
    }))
  )
    return;
}
watch(
  () => editor.value.action,
  (action) => {
    if (action === 'exclude') editor.value.domain = '';
  },
);
async function removeRule(rule: CatalogRuleRead) {
  if (
    await confirmAction(
      `Remove draft rule “${rule.name}”? Catalogs may return to Needs review.`,
      'Remove catalog rule',
    )
  )
    stage({ revision: props.record.revision, operation: 'delete', key: rule.key });
}
function explainConflict(caught: unknown) {
  if (
    caught instanceof ApiError &&
    caught.detail &&
    typeof caught.detail === 'object' &&
    'issues' in caught.detail &&
    Array.isArray(caught.detail.issues)
  )
    validationIssues.value = caught.detail.issues as CatalogConflict[];
}
async function validate() {
  if (blocked.value) return;
  saving.value = true;
  emit('busy', true);
  error.value = '';
  const candidate = serialize();
  try {
    const result = await validateCatalogSnapshot(props.source.id, props.record.id, {
      revision: props.record.revision,
      operation: 'restore',
      restore: copyCatalogDraft(working.value),
    });
    if (serialize() !== candidate) return;
    snapshot.value = result;
    validatedDraft.value = candidate;
    validationIssues.value = result.validation ?? [];
    feedback.value =
      'Staged rules validated against the server. Nothing has been saved or published.';
  } catch (caught) {
    error.value = message(caught);
    explainConflict(caught);
  } finally {
    saving.value = false;
    emit('busy', false);
  }
}
async function prepareReview(): Promise<boolean> {
  if (loading.value || saving.value || restoringEditor.value) return false;
  if (!snapshot.value || !inventoryReady.value) {
    error.value = 'Load the catalog snapshot successfully before publishing.';
    return false;
  }
  if (visibleValidation.value.some((issue) => issue.blocking)) {
    error.value = 'Resolve conflicting catalog rules before publishing.';
    return false;
  }
  if (
    !(await editorGuard.run(() => {
      editor.value = blankCatalogEditor();
      editorGuard.markSaved();
    }))
  )
    return false;
  if (!guard.dirty.value && !pendingMutation.value && restoredEditorRevision.value === undefined)
    return true;
  saving.value = true;
  emit('busy', true);
  error.value = '';
  const request = pendingMutation.value ?? {
    revision: props.record.revision,
    operation: 'restore' as const,
    restore: copyCatalogDraft(working.value),
    request_id: crypto.randomUUID(),
    editor_revision: restoredEditorRevision.value,
  };
  pendingMutation.value = request;
  try {
    const result = await saveCatalogOperation(props.source.id, props.record.id, request);
    pendingMutation.value = undefined;
    restoredEditorRevision.value = undefined;
    working.value = editablePolicy(result.policy);
    guard.markSaved();
    emit('changed', result.policy);
    await nextTick();
    return true;
  } catch (caught) {
    error.value = message(caught);
    explainConflict(caught);
    if (caught instanceof ApiError && caught.status < 500) pendingMutation.value = undefined;
    return false;
  } finally {
    saving.value = false;
    emit('busy', false);
  }
}
function domainLabel(rule: CatalogRuleRead) {
  return rule.action === 'exclude'
    ? '—'
    : rule.domain_kind === 'enterprise_shared'
      ? 'Enterprise shared'
      : rule.domain_kind === 'unassigned'
        ? 'Unassigned'
        : (page.value?.domains.find((domain) => domain.id === rule.domain_id)?.name ??
          `Data domain ${rule.domain_id}`);
}

function focusSearch() {
  searchInput.value?.focus();
}
defineExpose({ prepareReview, prepareInventory, canReview, focusSearch });
</script>
<template>
  <section class="catalog-resolution" aria-label="Catalog resolution workspace">
    <p
      v-if="
        !working.scope_rules.some(
          (rule) => rule.enabled !== false && rule.action === 'include' && rule.kind === 'catalog',
        )
      "
      class="scan-notice"
      role="status"
    >
      No catalogs are enabled by this draft. Create and publish an Include rule to start retrieving
      assets. Catalog discovery remains available.
    </p>
    <p v-if="error" role="alert" class="scan-notice scan-notice--error">
      {{ error }}
      <button type="button" class="secondary-button" :disabled="saving" @click="reload">
        Reload current draft
      </button>
    </p>
    <p v-if="pendingMutation" role="alert" class="scan-notice scan-notice--warning">
      The batch save was not acknowledged. Your changes are retained. Use Publish again to safely
      recover the result.
    </p>
    <p v-if="guard.dirty.value" class="scan-notice" role="status">
      Unpublished local changes. Overview decisions are provisional until server validation.
    </p>
    <p v-if="projection?.uncertain" class="scan-notice scan-notice--warning" role="status">
      Some local effects need server validation. Those catalogs retain their last validated overview
      status. Use Validate staged rules or Publish for authoritative decisions.
    </p>
    <section v-if="page && !page.enabled" class="scan-notice" aria-label="Legacy policy migration">
      <div>
        <strong>Published rules remain active while you edit.</strong>
        <p>
          Convert this local draft before staging catalog rules. Published rules remain unchanged
          until publication.
        </p>
        <button
          type="button"
          class="secondary-button"
          :disabled="blocked"
          @click="stage({ revision: record.revision, operation: 'convert' })"
        >
          Stage conversion to catalog review
        </button>
      </div>
    </section>
    <section
      v-if="visibleValidation.length"
      class="catalog-rule-validation"
      aria-label="Rule compatibility"
      aria-live="polite"
    >
      <article
        v-for="(issue, index) in visibleValidation"
        :key="index"
        :class="{ 'is-blocking': issue.blocking }"
      >
        <strong>{{
          issue.code.includes('uncertain') || issue.code === 'analysis_limit'
            ? 'Cannot verify overlap'
            : issue.blocking
              ? 'Conflicting catalog rules'
              : 'Allowed overlap'
        }}</strong>
        <p>{{ issue.message }}</p>
        <ul>
          <li v-for="rule in issue.rules" :key="`${rule.name}:${rule.expression}`">
            {{ rule.name }} ·
            {{
              rule.match === 'regex' ? 'Regex (bounded)' : rule.match === 'glob' ? 'Glob' : 'Exact'
            }}
            “{{ rule.expression }}”
            <span v-if="rule.filter_group_name"> · Filter Group: {{ rule.filter_group_name }}</span>
          </li>
        </ul>
        <p v-if="issue.example_catalogs?.length">
          Matching catalogs: {{ issue.example_catalogs.join(', ') }}
        </p>
        <p v-else-if="issue.possible_name">
          Possible future catalog name: {{ issue.possible_name }}
        </p>
      </article>
    </section>
    <div class="resolution-grid" :class="{ 'resolution-grid--overview': !editing }">
      <section class="resolution-panel worklist-panel" aria-label="Catalog worklist">
        <MarketplacePageNavigation
          scope="section"
          mode="tabs"
          :items="worklistTabs"
          :active-id="`catalog-worklist-${tab}-tab`"
          aria-label="Catalog configuration"
          @select="(id) => (tab = id === 'catalog-worklist-rules-tab' ? 'rules' : 'catalogs')"
        />
        <div
          :id="`catalog-worklist-${tab}-panel`"
          class="worklist-content"
          role="tabpanel"
          :aria-labelledby="`catalog-worklist-${tab}-tab`"
        >
          <template v-if="tab === 'catalogs'">
            <div class="resolution-overview">
              <div class="decision-filters" role="group" aria-label="Filter by catalog decision">
                <button
                  v-for="[value, label] in categories"
                  :key="value"
                  type="button"
                  :aria-pressed="category === value"
                  @click="category = value"
                >
                  {{ label }} <span>{{ page?.counts[value] ?? '—' }}</span>
                </button>
              </div>
              <div class="resolution-progress">
                <div>
                  <span
                    >{{ page?.counts.resolved ?? 0 }} of {{ page?.counts.all ?? 0 }} catalogs
                    resolved</span
                  ><strong>{{ progress }}%</strong>
                </div>
                <progress
                  :value="page?.counts.resolved ?? 0"
                  :max="page?.counts.all || 1"
                  aria-label="Catalog resolution progress"
                ></progress>
              </div>
            </div>
            <p v-if="!editing" class="scope-note">
              Read-only overview. Use Needs review for uncovered catalogs, or Rules to edit
              mappings.
            </p>
            <div class="catalog-toolbar">
              <label class="scan-search"
                ><Search :size="16" aria-hidden="true" /><input
                  v-model="search"
                  ref="searchInput"
                  type="search"
                  aria-label="Search catalogs"
                  placeholder="Search catalogs…"
              /></label>
              <button
                type="button"
                class="secondary-button"
                :disabled="blocked || discovering"
                @click="emit('discover')"
              >
                <RefreshCw :size="15" />{{ discovering ? 'Discovering…' : 'Refresh discovery' }}
              </button>
            </div>
            <div
              v-if="editing && selected.length"
              class="bulk-toolbar"
              aria-label="Selected catalog actions"
            >
              <strong>{{ selected.length }} selected on this page</strong>
              <button
                type="button"
                class="secondary-button"
                :disabled="blocked || !page?.enabled"
                @click="prefillSelected('include')"
              >
                Include &amp; assign domain
              </button>
              <button
                type="button"
                class="secondary-button"
                :disabled="blocked || !page?.enabled"
                @click="prefillSelected('exclude')"
              >
                Exclude
              </button>
              <button type="button" class="secondary-button" @click="selected = []">Clear</button>
            </div>
            <p v-if="loading" role="status">Loading catalog snapshot…</p>
            <div class="catalog-table-wrapper" :aria-busy="loading || discovering">
              <table class="catalog-table">
                <thead>
                  <tr>
                    <th v-if="editing" class="selection-column">
                      <input
                        type="checkbox"
                        aria-label="Select visible page"
                        :checked="!!page?.items.length && selected.length === page.items.length"
                        :disabled="blocked || !page?.items.length || !page?.enabled"
                        @change="changeSelection($event)"
                      />
                    </th>
                    <th>Catalog</th>
                    <th>Status</th>
                    <th><span class="sr-only">Details</span></th>
                  </tr>
                </thead>
                <tbody>
                  <template v-for="row in page?.items ?? []" :key="row.id">
                    <tr :class="{ 'is-selected': editing && selected.includes(row.id) }">
                      <td v-if="editing">
                        <input
                          type="checkbox"
                          :value="row.id"
                          :checked="selected.includes(row.id)"
                          :aria-label="`Select catalog ${row.name}`"
                          :disabled="blocked || !page?.enabled"
                          @change="changeSelection($event, row.id)"
                        />
                      </td>
                      <td>
                        <span class="catalog-name" :title="row.name"
                          ><Layers :size="16" aria-hidden="true" />{{ row.name }}</span
                        >
                      </td>
                      <td>
                        <span class="status-pill" :class="`status-pill--${row.state}`">{{
                          categories.find(([value]) => value === row.state)?.[1]
                        }}</span>
                      </td>
                      <td>
                        <button
                          type="button"
                          class="catalog-detail-button"
                          :aria-label="`Details for ${row.name}`"
                          :aria-expanded="detail === row.id"
                          @click="detail = detail === row.id ? undefined : row.id"
                        >
                          <MoreHorizontal :size="16" />
                        </button>
                      </td>
                    </tr>
                    <tr v-if="detail === row.id">
                      <td :colspan="editing ? 4 : 3">
                        <p>{{ row.decision.explanation?.join('; ') }}</p>
                        <p>
                          Effective domain:
                          {{
                            row.decision.domain_kind === 'domain'
                              ? (page?.domains.find(
                                  (domain) => domain.id === row.decision.domain_id,
                                )?.name ?? `Data domain ${row.decision.domain_id}`)
                              : row.decision.domain_kind === 'enterprise_shared'
                                ? 'Enterprise shared'
                                : 'Unassigned'
                          }}
                        </p>
                        <SourceConnectionTest
                          unity
                          catalog-selected
                          guided
                          saved-connection
                          :disabled="blocked"
                          :testing="sampling && sample?.catalog === row.name"
                          :result="sample?.catalog === row.name ? sample.result : null"
                          :error="sample?.catalog === row.name ? sample.error : ''"
                          failure="Check the saved credentials and metadata access."
                          @test="testCatalog(row.name)"
                        />
                      </td>
                    </tr>
                  </template>
                </tbody>
              </table>
            </div>
            <p v-if="!loading && !page?.total" class="scan-empty">
              {{
                search
                  ? 'No catalogs match this search.'
                  : !page?.counts.all
                    ? 'No catalog names discovered. Refresh discovery to get started.'
                    : category === 'needs_review'
                      ? 'No catalogs need review. Use the other tabs for read-only insights.'
                      : 'No catalogs in this category.'
              }}
            </p>
            <div class="table-footer">
              <span
                >{{ page?.total ? offset + 1 : 0 }}–{{ Math.min(offset + 15, page?.total ?? 0) }} of
                {{ page?.total ?? 0 }} matching catalogs<span v-if="editing">
                  · selections cover the visible page only</span
                ></span
              >
              <div>
                <button
                  type="button"
                  class="secondary-button"
                  :disabled="!offset || loading"
                  @click="
                    offset -= 15;
                    selected = [];
                  "
                >
                  Previous
                </button>
                <button
                  type="button"
                  class="secondary-button"
                  :disabled="offset + 15 >= (page?.total ?? 0) || loading"
                  @click="
                    offset += 15;
                    selected = [];
                  "
                >
                  Next
                </button>
              </div>
            </div>
          </template>
          <template v-else>
            <div class="catalog-table-wrapper">
              <table class="catalog-table">
                <thead>
                  <tr>
                    <th>Name</th>
                    <th>Action</th>
                    <th>Match</th>
                    <th>Expression / selection</th>
                    <th>Domain</th>
                    <th>Matches</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="rule in page?.rules ?? []" :key="rule.key">
                    <td>{{ rule.name }}</td>
                    <td>{{ rule.action }}</td>
                    <td>{{ rule.match }}</td>
                    <td :title="rule.names.join(', ')">
                      {{ rule.names.length > 1 ? rule.names.join(', ') : rule.expression }}
                    </td>
                    <td>{{ domainLabel(rule) }}</td>
                    <td>
                      {{
                        rule.matching_catalogs < 0
                          ? 'Pending validation'
                          : `${rule.matching_catalogs} current matches`
                      }}
                      <p v-if="rule.matching_catalogs === 0" class="scope-note">
                        Applies to future matching catalogs.
                      </p>
                    </td>
                    <td>
                      <div class="catalog-rule-actions">
                        <button
                          type="button"
                          class="catalog-detail-button"
                          :aria-label="`Edit rule ${rule.name}`"
                          :disabled="blocked"
                          @click="resetEditor(rule)"
                        >
                          <Pencil :size="16" />
                        </button>
                        <button
                          type="button"
                          class="catalog-detail-button"
                          :aria-label="`Delete rule ${rule.name}`"
                          :disabled="blocked"
                          @click="removeRule(rule)"
                        >
                          <Trash2 :size="16" />
                        </button>
                      </div>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p v-if="!page?.rules.length" class="scan-empty">No catalog rules staged yet.</p>
          </template>
          <div v-if="feedback" class="rule-feedback" role="status">
            <span>{{ feedback }}</span>
            <button
              v-if="editing && undo"
              type="button"
              class="secondary-button"
              :disabled="blocked"
              @click="
                working = undo;
                undo = undefined;
                feedback = 'Previous local draft restored.';
              "
            >
              <Undo2 :size="14" />Undo
            </button>
          </div>
          <p class="scope-note">Unresolved catalogs will not be scanned.</p>
          <template v-if="editing">
            <button type="button" class="secondary-button" :disabled="blocked" @click="validate">
              Validate staged rules
            </button>
          </template>
        </div>
      </section>
      <aside
        v-if="editing"
        class="resolution-panel rule-editor-panel"
        aria-labelledby="catalog-rule-title"
      >
        <header>
          <h3 id="catalog-rule-title">{{ editor.key ? 'Edit rule' : 'Create rule' }}</h3>
          <button type="button" class="secondary-button" :disabled="blocked" @click="resetEditor()">
            New rule
          </button>
        </header>
        <p class="rule-help">
          Rules are staged in this editor only. Publish validates, saves and activates the complete
          change set.
        </p>
        <form
          class="simplified-rule-form"
          novalidate
          :aria-describedby="ruleError ? 'catalog-rule-error' : undefined"
          @submit.prevent="saveRule"
        >
          <fieldset :disabled="blocked || !page?.enabled">
            <label
              >Rule name<input
                v-model="editor.name"
                type="text"
                required
                maxlength="255"
                placeholder="e.g. Exclude development catalogs"
            /></label>
            <fieldset class="action-fieldset">
              <legend>Action</legend>
              <div class="action-options">
                <label :class="{ 'is-active': editor.action === 'include' }"
                  ><input
                    v-model="editor.action"
                    class="sr-only"
                    type="radio"
                    name="catalog-rule-action"
                    value="include"
                  />Include</label
                >
                <label :class="{ 'is-active': editor.action === 'exclude' }"
                  ><input
                    v-model="editor.action"
                    class="sr-only"
                    type="radio"
                    name="catalog-rule-action"
                    value="exclude"
                  />Exclude</label
                >
              </div>
            </fieldset>
            <label
              >Match type<select
                v-model="editor.match"
                :disabled="!!editor.ids.length || editor.names.length > 1"
              >
                <option value="exact">Exact</option>
                <option value="glob">Glob</option>
              </select></label
            >
            <p v-if="editor.ids.length || editor.names.length > 1">
              {{ editor.ids.length || editor.names.length }} exact catalog names selected.
            </p>
            <label
              >Catalog name/expression<input
                v-model="editor.expression"
                type="text"
                :required="!editor.ids.length && !editor.names.length"
                :readonly="!!editor.ids.length || editor.names.length > 1"
                :maxlength="editor.ids.length || editor.names.length > 1 ? undefined : 256"
                placeholder="e.g. dev_*"
            /></label>
            <div v-if="editor.action === 'include'" class="catalog-domain-field">
              <AppSelect
                id="catalog-rule-data-domain"
                v-model="editor.domain"
                label="Data domain"
                mode="tree"
                size="compact"
                :options="domainOptions"
                placeholder="Choose a domain decision…"
                search-placeholder="Search data domains…"
                :disabled="blocked || domainsLoading || !!domainsError"
                :error="domainsError"
                :helper-text="
                  domainsLoading
                    ? 'Loading Data Domain hierarchy…'
                    : 'Select one domain. Expand a domain to see its subdomains.'
                "
                required
              />
              <button
                v-if="domainsError"
                type="button"
                class="secondary-button"
                :disabled="domainsLoading"
                @click="loadDomainHierarchy"
              >
                Retry domain hierarchy
              </button>
            </div>
            <p class="rule-help">
              Exact selections cover only the selected names. Patterns also apply to future matching
              catalogs. Server validation checks all overlaps.
            </p>
            <div class="rule-editor-actions">
              <p v-if="ruleError" id="catalog-rule-error" class="glossary-edit-error" role="alert">
                {{ ruleError }}
              </p>
              <button type="submit" class="save-button" :disabled="blocked">Stage rule</button>
            </div>
          </fieldset>
        </form>
      </aside>
    </div>
  </section>
</template>
<style scoped src="../shared/editor-form.css"></style>
<style scoped src="./catalog-resolution.css"></style>

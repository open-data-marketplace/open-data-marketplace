<script setup lang="ts">
import { usePageHistory } from '../../composables/usePageHistory';
import { computed, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue';
import { Database, Filter, Info, Pencil, Trash2, Users, X } from '@lucide/vue';
import { confirmAction } from '../../composables/useActionConfirmation';
import { anchoredPanel } from '../shared/anchoredPanel';
import AppSelect, { type AppSelectOption } from '../shared/AppSelect.vue';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import SourceLevelRulesDialog from './SourceLevelRulesDialog.vue';
import FilterGroupContainers from './FilterGroupContainers.vue';
import FilterGroupRules from './FilterGroupRules.vue';
import FilterGroupHistory from './FilterGroupHistory.vue';
import FilterGroupMembers from './FilterGroupMembers.vue';
import { listDomains } from '../../services/domains';
import {
  groupWorkspace,
  ensureConnectionFilterGroup,
  groupPolicies,
  createFilterGroup,
  updateFilterGroup,
  deleteFilterGroup,
  type GroupRead,
  setGroupMembers,
  saveGroupFilters,
  copyGroupSettings,
  cloneGroupSettings,
  type FilterGroupPolicyRead,
} from '../../services/sourceFilterGroups';
import type { GroupWorkspace } from '../../services/generated/group_workspace';
import type { SourceSystemDetailRead } from '../../services/generated/source_system_detail_read';
import type { GroupDraft } from '../../services/sourceFilterGroups';
import type { Domain } from '../../services/generated/domain';
import './filter-groups.css';

const pageHistory = usePageHistory();
const props = defineProps<{ source: SourceSystemDetailRead }>();
const emit = defineEmits<{ changed: [] }>();
// The introduction explains delegated scan ownership before either administrator or team actions.
const introductionTitleId = useId();
const inheritanceHelpId = useId();
const inheritanceTrigger = ref<HTMLButtonElement>();
const inheritanceHelp = ref<HTMLElement>();

function positionInheritanceHelp() {
  // Keep the optional scope explanation beside its label and inside narrow viewports.
  const panel = inheritanceHelp.value;
  const trigger = inheritanceTrigger.value;
  if (!panel?.matches(':popover-open') || !trigger) return;
  const bounds = panel.getBoundingClientRect();
  const styles = getComputedStyle(panel);
  const margin = parseFloat(styles.getPropertyValue('--space-4'));
  const gap = parseFloat(styles.getPropertyValue('--space-2'));
  const position = anchoredPanel(
    trigger.getBoundingClientRect(),
    bounds.width,
    panel.scrollHeight,
    margin,
    gap,
    true,
  );
  Object.assign(panel.style, position.style);
}

const initial = new URLSearchParams(window.location.hash.split('?')[1] ?? '');
const workspace = ref<GroupWorkspace>();
// Published catalog inclusions already carry the assignment required to establish Filter Group scope.
const creatableRuleKeys = computed(() =>
  workspace.value?.can_create ? workspace.value.inclusion_rules.map((rule) => rule.key) : [],
);
const canCreateGroup = computed(() => creatableRuleKeys.value.length > 0);
const selectedId = ref(Number(initial.get('group')) || 0);
const requestedGroup = ref(initial.has('group'));
const groupTab = ref(initial.get('groupTab') ?? 'containers');
const selected = computed(() =>
  workspace.value?.groups.find((group) => group.id === selectedId.value),
);
const search = ref('');
const visibleGroups = computed(
  () =>
    workspace.value?.groups.filter((group) =>
      `${group.name} ${group.source_rule?.name ?? ''}`
        .toLocaleLowerCase()
        .includes(search.value.toLocaleLowerCase()),
    ) ?? [],
);
const showSourceRules = ref(false);
const showGroupForm = ref(false);
const editingGroup = ref(false);
const domainScoped = computed(() =>
  ['unity_catalog', 'databricks_unity_catalog'].includes(props.source.source_type),
);
// A connection-owned Domain is fixed; its group is initialized before loading the ordinary workspace.
const connectionOwned = computed(() => domainScoped.value && props.source.data_domain_id != null);
const form = ref({
  name: '',
  description: '',
  source_rule_key: null as string | null,
  domain_id: null as number | null,
  active: true,
});
const policies = ref<FilterGroupPolicyRead[]>([]);
const current = ref<FilterGroupPolicyRead>();
const settings = ref<GroupDraft>(copyGroupSettings());
const members = ref<number[]>([]);
const domains = ref<Domain[]>([]);
const domainsLoading = ref(false);
const domainsError = ref('');
// Keep ancestor domains visible for navigation while only mapped, unclaimed domains can be selected.
const domainOptions = computed<AppSelectOption<number | null>[]>(() => {
  const scopes = new Map(
    (workspace.value?.inclusion_rules ?? []).map((scope) => [scope.domain_id, scope]),
  );
  const directory = new Map(domains.value.map((domain) => [domain.id, domain]));
  const visible = new Set<number>();
  for (const id of scopes.keys()) {
    let next = id;
    while (next != null && !visible.has(next)) {
      visible.add(next);
      next = directory.get(next)?.parent_domain_id ?? null;
    }
  }
  return [...visible].map((id) => {
    const domain = directory.get(id);
    const scope = scopes.get(id);
    const parent = domain?.parent_domain_id;
    return {
      value: id,
      label: domain?.name ?? scope?.domain_name ?? `Data Domain ${id}`,
      parentValue: parent != null && visible.has(parent) ? parent : undefined,
      disabled:
        !scope ||
        (!!scope.connected_group_id &&
          scope.connected_group_id !== (editingGroup.value ? selectedId.value : 0)),
      badge:
        scope?.connected_group_id &&
        scope.connected_group_id !== (editingGroup.value ? selectedId.value : 0)
          ? 'Already connected'
          : undefined,
    };
  });
});
const loading = ref(true);
const busy = ref(false);
const error = ref('');
const notice = ref('');
const refresh = ref(0);
const regexFilters = computed(() =>
  props.source.connector_configuration?.code === 'unity_catalog' &&
  current.value?.id === selected.value?.active_policy_id
    ? settings.value.scope_rules.filter((rule) => rule.match === 'regex')
    : [],
);
const canRetireRegexFilters = computed(
  () => selected.value?.capabilities.edit_policy && selected.value.capabilities.publish_policy,
);
let alive = true;
let serial = 0;
let workspaceSerial = 0;
const tabs = computed(() => [
  ['containers', 'Catalogs & schemas'],
  ['rules', 'Additional filters'],
  ...(selected.value?.capabilities.administer
    ? [
        ['members', 'Authorized users'],
        ['history', 'History'],
      ]
    : []),
]);

function message(caught: unknown) {
  // Keep backend validation explanations visible without replacing rejected local input.
  return caught instanceof Error ? caught.message : 'Unable to update the Filter Group.';
}
function remember() {
  // Share identifiers in navigation; saved versions and permissions remain server-owned.
  const query = new URLSearchParams();
  if (selectedId.value) {
    query.set('group', String(selectedId.value));
    query.set('groupTab', groupTab.value);
  }
  if (current.value) query.set('groupPolicy', String(current.value.id));
  pageHistory.replace(
    `${window.location.hash.split('?')[0]}${query.size ? '?' + query.toString() : ''}`,
  );
}
function domainName(id: number | null) {
  // Source-level overrides can assign a more specific domain than the parent inclusion.
  return (
    domains.value.find((domain) => domain.id === id)?.name ??
    (id ? `Data Domain ${id}` : 'Unassigned')
  );
}
async function loadSelection() {
  // Opening a group loads its active saved filters; historical drafts never enter this flow.
  const generation = ++serial;
  current.value = undefined;
  policies.value = [];
  settings.value = copyGroupSettings();
  if (!selected.value) {
    members.value = [];
    return;
  }
  const id = selected.value.id;
  if (!tabs.value.some(([key]) => key === groupTab.value)) groupTab.value = 'containers';
  const result = await groupPolicies(props.source.id, id);
  if (!alive || generation !== serial) return;
  policies.value = result.filter((policy) => policy.status === 'published');
  const requested = Number(
    new URLSearchParams(window.location.hash.split('?')[1] ?? '').get('groupPolicy'),
  );
  if (
    requested &&
    !selected.value?.capabilities.administer &&
    requested !== selected.value?.active_policy_id
  ) {
    selectedId.value = 0;
    throw new Error('Filter version not available.');
  }
  current.value =
    policies.value.find((policy) => policy.id === requested) ??
    policies.value.find((policy) => policy.id === selected.value?.active_policy_id);
  settings.value = copyGroupSettings(current.value);
  members.value = selected.value.members.map((member) => member.user_id);
  refresh.value++;
  remember();
}
async function load() {
  // Explicit group capabilities define this workspace independently of Application Domain responsibilities.
  const generation = ++workspaceSerial;
  loading.value = true;
  error.value = '';
  try {
    if (connectionOwned.value) await ensureConnectionFilterGroup(props.source.id);
    if (!alive || generation !== workspaceSerial) return;
    const result = await groupWorkspace(props.source.id);
    if (!alive || generation !== workspaceSerial) return;
    workspace.value = result;
    if (!result.groups.some((group) => group.id === selectedId.value)) {
      if (requestedGroup.value) {
        selectedId.value = 0;
        throw new Error('Filter Group not available.');
      }
      selectedId.value = result.groups[0]?.id ?? 0;
    }
    await loadSelection();
  } catch (caught) {
    if (alive && generation === workspaceSerial) error.value = message(caught);
  } finally {
    if (alive && generation === workspaceSerial) loading.value = false;
  }
}
function viewPolicy(policy: FilterGroupPolicyRead) {
  // Historical versions remain selected explicitly, without making immutable history editable.
  current.value = policy;
  settings.value = copyGroupSettings(policy);
  groupTab.value = 'rules';
  remember();
}
function restoreCurrentFilters() {
  // Historical versions are read-only; returning to the active version resumes immediate editing.
  current.value = policies.value.find((policy) => policy.id === selected.value?.active_policy_id);
  settings.value = copyGroupSettings(current.value);
  remember();
}
async function selectGroup(id: number) {
  // Fetch the selected group's saved filters before its controls become editable.
  selectedId.value = id;
  requestedGroup.value = true;
  showGroupForm.value = false;
  error.value = '';
  // An explicit switch starts at the group's active version, never a sibling's saved version.
  current.value = undefined;
  remember();
  busy.value = true;
  try {
    await loadSelection();
  } catch (caught) {
    error.value = message(caught);
  } finally {
    busy.value = false;
  }
}
function choose(id: number) {
  // Navigation changes the local editor immediately; no draft or discard confirmation is involved.
  void selectGroup(id);
}
function tab(value: string) {
  // Sections share the selected saved version in the URL.
  groupTab.value = value;
  remember();
}
function openForm(edit = false, ruleKey = '') {
  // Administrators connect new groups only to published catalog mappings with an assignment.
  if (!edit && (!canCreateGroup.value || (ruleKey && !creatableRuleKeys.value.includes(ruleKey))))
    return;
  editingGroup.value = edit;
  form.value =
    edit && selected.value
      ? {
          name: selected.value.name,
          description: selected.value.description ?? '',
          source_rule_key: selected.value.source_rule_key ?? null,
          domain_id: selected.value.domain_id ?? null,
          active: selected.value.active !== false,
        }
      : {
          name: '',
          description: '',
          source_rule_key: domainScoped.value ? null : ruleKey || null,
          domain_id: domainScoped.value && ruleKey ? Number(ruleKey) : null,
          active: true,
        };
  showSourceRules.value = false;
  showGroupForm.value = true;
}
function editGroup(id: number) {
  // Each card opens its own group editor directly.
  void selectGroup(id).then(() => openForm(true));
}
function requestGroupDeletion(group: GroupRead) {
  // Group deletion retains its explicit destructive-action confirmation.
  void removeGroup(group);
}
async function removeGroup(group: GroupRead) {
  // Removing delegation leaves the administrator's source inclusion and retained Assets intact.
  const sourceId = props.source.id;
  const accepted = await confirmAction(
    `Delete “${group.name}”? Its authorized users and additional filters will be removed. Matching catalogs will follow the source-level rule without this group's filters. Source rules, scanned assets and published policy history will be kept.`,
    'Delete Filter Group',
  );
  if (!accepted || !alive || sourceId !== props.source.id) return;
  busy.value = true;
  error.value = '';
  try {
    await deleteFilterGroup(sourceId, group.id, group.revision);
    showGroupForm.value = false;
    if (selectedId.value === group.id) {
      selectedId.value = 0;
      requestedGroup.value = false;
    }
    await load();
    remember();
    notice.value = `Filter Group “${group.name}” removed. Mapping rules continue to apply.`;
    emit('changed');
  } catch (caught) {
    error.value = message(caught);
  } finally {
    busy.value = false;
  }
}
async function saveGroup() {
  // A Domain must be chosen before the administrator can authorize its additional filters.
  if (domainScoped.value && form.value.domain_id == null) {
    error.value = 'Choose a Data Domain with mapped catalogs.';
    document.getElementById('filter-group-data-domain')?.focus();
    return;
  }
  busy.value = true;
  error.value = '';
  try {
    // Unity Catalog names come from the selected Domain; only other connectors accept a name.
    const payload = { ...form.value, name: domainScoped.value ? undefined : form.value.name };
    const result =
      editingGroup.value && selected.value
        ? await updateFilterGroup(props.source.id, selected.value.id, {
            ...payload,
            revision: selected.value.revision,
          })
        : await createFilterGroup(props.source.id, payload);
    selectedId.value = result.id;
    requestedGroup.value = true;
    showGroupForm.value = false;
    groupTab.value = 'members';
    await load();
    notice.value = 'Filter Group saved. Add authorized users to delegate filtering.';
    emit('changed');
  } catch (caught) {
    error.value = message(caught);
  } finally {
    busy.value = false;
  }
}
async function saveMembers() {
  // Only administrators can approve editors; a revision protects against another membership change.
  if (!selected.value) return;
  busy.value = true;
  error.value = '';
  try {
    await setGroupMembers(props.source.id, selectedId.value, {
      revision: selected.value.revision,
      user_ids: members.value,
    });
    await load();
    notice.value = 'Authorized users saved.';
  } catch (caught) {
    error.value = message(caught);
  } finally {
    busy.value = false;
  }
}
async function saveFilters(value: GroupDraft) {
  // One server transaction validates, activates and reconciles saved exclusions.
  if (!selected.value) return false;
  busy.value = true;
  error.value = '';
  try {
    const saved = await saveGroupFilters(props.source.id, selectedId.value, {
      settings: value,
      group_revision: selected.value.revision,
      active_policy_id: selected.value.active_policy_id,
    });
    current.value = saved;
    settings.value = copyGroupSettings(saved);
    remember();
    await load();
    notice.value = 'Filters validated and saved. Changes apply immediately.';
    emit('changed');
    return true;
  } catch (caught) {
    error.value = message(caught);
    return false;
  } finally {
    busy.value = false;
  }
}
async function retireRegexFilters() {
  if (
    !alive ||
    busy.value ||
    loading.value ||
    !canRetireRegexFilters.value ||
    !regexFilters.value.length
  )
    return;
  const groupId = selectedId.value;
  const policyId = current.value?.id;
  if (
    !(await confirmAction(
      'Removing saved Regex exclusions may broaden scan scope. Exact and Glob filters are unchanged. Remove the legacy Regex filters?',
      'Remove Regex filters',
    ))
  )
    return;
  if (!alive || busy.value || selectedId.value !== groupId || current.value?.id !== policyId)
    return;
  const clean = cloneGroupSettings(settings.value);
  clean.scope_rules = clean.scope_rules.filter((rule) => rule.match !== 'regex');
  // Use the ordinary fenced, versioned save so removal reconciles Assets and preserves filter history.
  if ((await saveFilters(clean)) && alive && selectedId.value === groupId)
    notice.value = 'Existing Regex filters removed. Exact and Glob filters are unchanged.';
}
async function loadDomains() {
  // Domain selection waits for the hierarchy so a failed read cannot silently flatten subdomains.
  domainsLoading.value = true;
  domainsError.value = '';
  try {
    const result = await listDomains();
    if (alive) domains.value = result;
  } catch {
    if (alive) domainsError.value = 'Unable to load the Data Domain hierarchy.';
  } finally {
    if (alive) domainsLoading.value = false;
  }
}
watch(
  () => props.source.id,
  () => {
    readNavigation();
    void load();
    void loadDomains();
  },
  { immediate: true },
);
function readNavigation() {
  const query = new URLSearchParams(window.location.hash.split('?')[1] ?? '');
  requestedGroup.value = query.has('group');
  selectedId.value = Number(query.get('group')) || 0;
  groupTab.value = query.get('groupTab') ?? 'containers';
}
function navigateGroup() {
  readNavigation();
  void load();
}
onMounted(() => {
  // The explanation follows its label while the workspace scrolls or changes viewport size.
  window.addEventListener('resize', positionInheritanceHelp);
  window.addEventListener('scroll', positionInheritanceHelp, true);
  window.addEventListener('hashchange', navigateGroup);
});
onBeforeUnmount(() => {
  window.removeEventListener('resize', positionInheritanceHelp);
  window.removeEventListener('scroll', positionInheritanceHelp, true);
  window.removeEventListener('hashchange', navigateGroup);
  alive = false;
  serial++;
  workspaceSerial++;
});

// The page owns available sections, labels and business scope; navigation owns their controls.
const pageNavigationItems = computed(() =>
  tabs.value.map(([id, label]) => ({
    id,
    label,
    controlId: `filter-group-${id}-tab`,
    panelId: `filter-group-${id}-panel`,
  })),
);
</script>
<template>
  <SourceLevelRulesDialog
    v-if="showSourceRules"
    :source="source"
    :creatable-rule-keys="domainScoped ? [] : creatableRuleKeys"
    @close="showSourceRules = false"
    @create="(key) => openForm(false, key)"
  />
  <section class="mg-workspace" aria-label="Filter Groups">
    <header class="mg-heading">
      <div>
        <h2>Filter Groups</h2>
      </div>
      <div class="mg-toolbar">
        <button
          v-if="workspace?.can_view_platform_policy"
          class="button button-secondary secondary-button"
          type="button"
          @click="showSourceRules = true"
        >
          View Mapping rules</button
        ><button
          v-if="canCreateGroup"
          class="button button-secondary save-button"
          type="button"
          @click="openForm()"
        >
          Create Filter Group
        </button>
      </div>
    </header>
    <aside class="mg-introduction" :aria-labelledby="introductionTitleId">
      <div class="mg-introduction__layout">
        <div class="mg-introduction__identity" aria-hidden="true">
          <span><Filter :size="36" /><Users :size="28" /></span>
        </div>
        <div>
          <h3 :id="introductionTitleId">Let teams refine what gets scanned</h3>
          <p>
            {{
              connectionOwned
                ? 'This connection assigns all catalogs to its Data Domain. Its Filter Group can narrow what gets scanned.'
                : domainScoped
                  ? 'A Filter Group belongs to one Data Domain and covers all catalogs mapped to it in this connection.'
                  : 'A Filter Group is linked to a Mapping group and inherits its assigned catalogs and Data Domain.'
            }}
            Administrators and authorized group members can add more fine-grained scan filters
            within that scope.
          </p>
          <ol class="mg-introduction__steps" aria-label="How Filter Groups work">
            <li>
              <strong>{{
                connectionOwned ? 'Start with connection ownership' : 'Start with mapped catalogs'
              }}</strong>
              <p>
                {{
                  connectionOwned
                    ? 'The connection’s Data Domain applies to all its catalogs.'
                    : domainScoped
                      ? 'Published mappings define which catalogs belong to the Data Domain.'
                      : 'The Mapping group defines which catalogs belong to the team.'
                }}
              </p>
            </li>
            <li>
              <strong>Refine the scan scope</strong>
              <p>Add filters to select the schemas, tables and views that need to be scanned.</p>
            </li>
            <li>
              <strong>Manage as a team</strong>
              <p>Administrators and authorized group members can maintain the filters.</p>
            </li>
          </ol>
        </div>
      </div>
      <p class="mg-introduction__boundary">
        Filters can narrow the assigned scope. They cannot add catalogs outside
        {{ domainScoped ? 'the Data Domain' : 'the Mapping group' }} or replace the Source system’s
        configured Data Domain mappings.
      </p>
    </aside>
    <p v-if="loading" role="status">Loading Filter Groups…</p>
    <div v-if="error" role="alert" class="mg-error">
      {{ error }}
      <button v-if="!workspace" class="button button-secondary" type="button" @click="load">
        Retry
      </button>
    </div>
    <p v-if="notice" role="status" class="mg-success">{{ notice }}</p>
    <p
      v-if="workspace?.can_create && !canCreateGroup && !loading && !error"
      class="mg-info"
      role="status"
    >
      To create Filter Groups and add filter rules, first create and publish a catalog Mapping rule
      with a Data Domain assignment.
    </p>
    <form
      v-if="showGroupForm && (editingGroup || canCreateGroup)"
      aria-label="Filter Group form"
      class="mg-card mg-stack"
      @submit.prevent="saveGroup"
    >
      <h3>{{ editingGroup ? 'Edit Filter Group' : 'Create Filter Group' }}</h3>
      <AppSelect
        v-if="domainScoped"
        id="filter-group-data-domain"
        v-model="form.domain_id"
        label="Data domain"
        mode="tree"
        :options="domainOptions"
        :disabled="connectionOwned || domainsLoading || !!domainsError"
        :error="domainsError"
        placeholder="Choose a data domain…"
        search-placeholder="Search data domains…"
        :helper-text="
          connectionOwned
            ? 'Inherited from the Unity Catalog connection.'
            : 'Select one domain with mapped catalogs. Expand a domain to see its subdomains.'
        "
        required
      />
      <button
        v-if="domainScoped && domainsError"
        class="button button-secondary"
        type="button"
        @click="loadDomains"
      >
        Retry domain hierarchy
      </button>
      <label v-if="!domainScoped"
        >Group name<input v-model="form.name" required maxlength="255"
      /></label>
      <label>Description<textarea v-model="form.description" maxlength="2000" /></label>
      <label v-if="!domainScoped"
        >Connected source inclusion<select v-model="form.source_rule_key" required>
          <option value="" disabled>Select a published inclusion rule</option>
          <option
            v-if="editingGroup && selected && !selected.source_rule"
            :value="selected.source_rule_key"
          >
            Unavailable source inclusion (retained)
          </option>
          <option
            v-for="rule in workspace?.inclusion_rules ?? []"
            :key="rule.key"
            :value="rule.key"
            :disabled="
              !!rule.connected_group_id &&
              rule.connected_group_id !== (editingGroup ? selectedId : 0)
            "
          >
            {{ rule.name }} → {{ rule.domain_name
            }}{{
              rule.connected_group_id && rule.connected_group_id !== selectedId
                ? ' (already connected)'
                : ''
            }}
          </option>
        </select></label
      >
      <label class="mg-checkbox"
        ><input v-model="form.active" type="checkbox" />Enable delegated filtering</label
      >
      <p class="mg-note">
        Disabling this group suspends its additional filters. The source-level inclusion and
        assignment remain in effect.
      </p>
      <div class="mg-toolbar">
        <button class="button button-primary save-button" type="submit" :disabled="busy">
          Save Filter Group</button
        ><button
          class="button button-secondary secondary-button"
          type="button"
          :disabled="busy"
          @click="showGroupForm = false"
        >
          Cancel
        </button>
      </div>
    </form>
    <template v-if="workspace">
      <p
        v-if="!workspace.groups.length && !loading && (!workspace.can_create || canCreateGroup)"
        class="mg-info"
      >
        No Filter Groups yet.
        {{
          domainScoped
            ? 'Choose a Data Domain with mapped catalogs'
            : 'Create one from a published Mapping rule inclusion'
        }}
        to authorize users to add filters. Mapping rules apply unchanged until filters are saved.
      </p>
      <div v-if="workspace.groups.length" class="mg-layout">
        <aside class="mg-card mg-stack">
          <h3>Filter Groups</h3>
          <label
            >Find Filter Group<input
              v-model="search"
              type="search"
              placeholder="Search Filter Groups or Mapping rules"
          /></label>
          <ul class="mg-group-list">
            <li
              v-for="group in visibleGroups"
              :key="group.id"
              class="mg-group-entry"
              :class="{ 'is-selected': group.id === selectedId }"
            >
              <button
                type="button"
                class="mg-group-choice"
                :aria-label="`Select Filter Group ${group.name}`"
                :aria-current="group.id === selectedId ? 'true' : undefined"
                :disabled="busy || loading"
                @click="choose(group.id)"
              >
                <strong>{{ group.name }}</strong
                ><small>{{ group.source_rule?.name ?? 'Source inclusion unavailable' }}</small
                ><small
                  >{{ group.scope_count }} matching catalogs<span
                    v-if="group.capabilities.administer"
                  >
                    · {{ group.members.length }} authorized users</span
                  ></small
                >
              </button>
              <div v-if="group.capabilities.administer" class="mg-group-actions">
                <button
                  class="mg-icon-button"
                  type="button"
                  :aria-label="`Edit ${group.name}`"
                  :title="`Edit ${group.name}`"
                  :disabled="busy || loading"
                  @click="editGroup(group.id)"
                >
                  <Pencil aria-hidden="true" />
                </button>
                <button
                  v-if="!connectionOwned"
                  class="mg-icon-button mg-group-delete"
                  type="button"
                  :aria-label="`Delete ${group.name}`"
                  :title="`Delete ${group.name}`"
                  :disabled="busy || loading"
                  @click="requestGroupDeletion(group)"
                >
                  <Trash2 aria-hidden="true" />
                </button>
              </div>
            </li>
          </ul>
        </aside>
        <div v-if="selected" class="mg-selected">
          <header class="mg-heading">
            <div>
              <h3>{{ selected.name }}</h3>
              <p>
                {{
                  selected.source_rule
                    ? (domainScoped ? 'Data domain: ' : 'Connected to ') + selected.source_rule.name
                    : 'No published catalog mappings are available for this group.'
                }}
              </p>
            </div>
            <div class="mg-toolbar">
              <MarketplaceStatusBadge
                :label="
                  !selected.source_rule
                    ? 'Source inclusion unavailable'
                    : selected.active
                      ? selected.published_version
                        ? `Saved filters v${selected.published_version}`
                        : connectionOwned
                          ? 'Connection domain inherited'
                          : 'Source rule inherited'
                      : 'Filtering disabled'
                "
                :tone="selected.active ? 'info' : 'neutral'"
              />
            </div>
          </header>
          <div class="mg-summary">
            <section class="mg-summary-item">
              <Database :size="24" aria-hidden="true" />
              <div>
                <small>Inherited catalog scope</small
                ><strong>{{ selected.scope_count }} matching catalogs</strong
                ><small>{{
                  connectionOwned
                    ? 'All catalogs in this connection'
                    : selected.source_rule?.rules.map((rule) => rule.pattern).join(', ') ||
                      'No active inclusion'
                }}</small>
              </div>
            </section>
            <section class="mg-summary-item">
              <Filter :size="24" aria-hidden="true" />
              <div>
                <div class="mg-inheritance-label">
                  <small>Inherited Data Domain</small>
                  <button
                    ref="inheritanceTrigger"
                    class="mg-icon-button mg-inheritance-info"
                    type="button"
                    aria-label="About inherited scope and assignment"
                    aria-haspopup="dialog"
                    :popovertarget="inheritanceHelpId"
                  >
                    <Info aria-hidden="true" />
                  </button>
                </div>
                <div
                  :id="inheritanceHelpId"
                  ref="inheritanceHelp"
                  class="mg-card mg-inheritance-help"
                  popover
                  role="dialog"
                  aria-label="Inherited scope and assignment"
                  @toggle="positionInheritanceHelp"
                >
                  <header>
                    <strong>Inherited scope and assignment</strong>
                    <button
                      class="mg-icon-button mg-inheritance-info"
                      type="button"
                      aria-label="Close inheritance explanation"
                      :popovertarget="inheritanceHelpId"
                      popovertargetaction="hide"
                    >
                      <X aria-hidden="true" />
                    </button>
                  </header>
                  <p>
                    {{
                      domainScoped
                        ? 'All catalogs mapped to this Data Domain in this connection automatically enter this scope.'
                        : 'New catalogs matching the connected inclusion automatically enter this scope.'
                    }}
                    With no additional filters, the source inclusion and assignment apply unchanged.
                    Source-level exclusions always apply.
                  </p>
                </div>
                <strong>{{
                  selected.source_rule?.domain_name ?? 'Source inclusion unavailable'
                }}</strong>
              </div>
            </section>
            <section v-if="selected.capabilities.administer" class="mg-summary-item">
              <Users :size="24" aria-hidden="true" />
              <div>
                <small>Authorized users</small><strong>{{ selected.members.length }}</strong
                ><small>Explicit group membership</small>
              </div>
            </section>
          </div>
          <MarketplacePageNavigation
            scope="section"
            aria-label="Group sections"
            :items="pageNavigationItems"
            :active-id="groupTab"
            mode="tabs"
            @select="tab"
          />
          <div
            :id="`filter-group-${groupTab}-panel`"
            class="mg-section-panel"
            role="tabpanel"
            :aria-labelledby="`filter-group-${groupTab}-tab`"
          >
            <p
              v-if="groupTab === 'rules' && current && current.id !== selected.active_policy_id"
              class="mg-note"
            >
              Viewing saved version {{ current.version }}. Historical filters are read-only.
              <button
                class="button button-secondary save-button"
                type="button"
                @click="restoreCurrentFilters"
              >
                Return to current filters
              </button>
            </p>
            <FilterGroupContainers
              v-if="groupTab === 'containers'"
              :source-id="source.id"
              :group="selected"
              :domain-name="domainName"
              :refresh="refresh"
            />
            <template v-else-if="groupTab === 'rules'">
              <p v-if="regexFilters.length" class="mg-notice" role="status">
                {{
                  busy || loading
                    ? 'Loading or saving filters…'
                    : canRetireRegexFilters
                      ? 'Existing Regex filters must be removed before editing.'
                      : 'An editor with permission to apply filters must remove the existing Regex filters.'
                }}
                <button
                  v-if="canRetireRegexFilters && !busy && !loading"
                  type="button"
                  class="button button-secondary"
                  @click="retireRegexFilters"
                >
                  Remove legacy Regex filters
                </button>
              </p>
              <FilterGroupRules
                v-else
                :key="`${selected.id}-${current?.id ?? 0}`"
                :settings="settings"
                :editable="
                  selected.capabilities.edit_policy &&
                  (!current || current.id === selected.active_policy_id)
                "
                :busy="busy || loading"
                :save="saveFilters"
                :source="source"
                :group="selected"
                :policy-id="current?.id"
              />
            </template>
            <FilterGroupMembers
              v-else-if="groupTab === 'members' && selected.capabilities.administer"
              :key="selected.id"
              v-model="members"
              :source-id="source.id"
              :group="selected"
              :busy="busy || loading"
              @save="saveMembers"
            />
            <FilterGroupHistory
              v-else-if="groupTab === 'history' && selected.capabilities.administer"
              :key="selected.id"
              :source-id="source.id"
              :group-id="selected.id"
              :policies="policies"
              :policies-loading="loading || busy"
              @view="viewPolicy"
            />
          </div>
        </div>
      </div>
    </template>
  </section>
</template>

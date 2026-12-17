<script setup lang="ts">
import { computed, nextTick, ref } from 'vue';
import {
  BookOpen,
  Database,
  Folder,
  Info,
  Package,
  Search,
  ShieldCheck,
  SlidersHorizontal,
  X,
  ChevronRight,
  TriangleAlert,
  Users,
} from '@lucide/vue';
import AppSelect from '../shared/AppSelect.vue';
import MarketplaceConfirmationDialog from '../shared/MarketplaceConfirmationDialog.vue';
import type { AgentToolOption } from '../../services/generated/agent_tool_option';

const props = defineProps<{
  modelValue: string[];
  tools: AgentToolOption[];
  prefix: string;
  disabled?: boolean;
  domainRole?: string;
}>();
const emit = defineEmits<{ 'update:modelValue': [value: string[]] }>();
// Filters describe a view of the parent-owned draft, never a second permission store.
const query = ref('');
const category = ref('all');
const status = ref<'all' | 'enabled' | 'disabled'>('all');
const details = ref<string | null>(null);
const reviewing = ref(false);
const search = ref<HTMLInputElement | null>(null);
const reviewPanel = ref<HTMLElement | null>(null);
const reviewButton = ref<HTMLButtonElement | null>(null);
const detailPanel = ref<HTMLElement | null>(null);
const detailTrigger = ref<HTMLElement | null>(null);
const pending = ref<AgentToolOption[] | null>(null);
const bulkTrigger = ref<HTMLElement | null>(null);
const legacyCategories = [
  { id: 'discovery', label: 'Discovery' },
  { id: 'products_assets', label: 'Data products & assets' },
  { id: 'quality', label: 'Data quality' },
  { id: 'governance', label: 'Governance & maturity' },
  { id: 'workflows', label: 'Issues & workflows' },
  { id: 'other', label: 'Other tools' },
];
// Current business groups come from the backend; old fixtures and saved metadata keep their fallback labels.
const categories = computed(() => {
  const areas = [
    ...new Set(
      props.tools.map((tool) => tool.business_area).filter((value): value is string => !!value),
    ),
  ];
  if (
    areas.length &&
    (props.tools.some((tool) => !tool.business_area) ||
      props.modelValue.some((name) => !props.tools.some((tool) => tool.name === name))) &&
    !areas.includes('Other')
  )
    areas.push('Other');
  return areas.length
    ? areas.map((label) => ({ id: label.toLowerCase().replace(/ /g, '-'), label }))
    : legacyCategories;
});
const scopeLabels: Record<string, string> = {
  all_domains: 'All domains',
  assigned_domain: 'Assigned domain',
  own_requests: 'Own requests',
  enterprise: 'Enterprise',
  restricted: 'Restricted',
  unspecified: 'Scope unspecified',
};
const typeLabels: Record<string, string> = {
  read: 'READ',
  action: 'ACTION',
  capability: 'CAPABILITY',
  unclassified: 'UNCLASSIFIED',
};
const selected = computed(() => new Set(props.modelValue));
const allTools = computed(() => {
  // A saved, unavailable identifier stays visible until deliberately removed; never silently drop grants.
  const result = new Map(props.tools.map((tool) => [tool.name, tool]));
  for (const name of props.modelValue) {
    if (!result.has(name))
      result.set(name, {
        name,
        label: name,
        description:
          'Saved permission is not in the current catalog. Remove it or refresh the catalog before saving.',
        available: false,
        category: 'other',
        permission_type: 'unclassified',
        scope: 'unspecified',
      });
  }
  return [...result.values()];
});
function groupOf(tool: AgentToolOption) {
  // Unknown metadata has a visible fallback instead of a guessed name-based classification.
  if (tool.business_area) return tool.business_area.toLowerCase().replace(/ /g, '-');
  return categories.value.some((item) => item.id === tool.category) ? tool.category! : 'other';
}
function labelOf(id: string) {
  // A stable group label is used in search and accessible category controls.
  return categories.value.find((item) => item.id === id)?.label ?? 'Other tools';
}
function typeOf(tool: AgentToolOption) {
  // Missing classification is uncertainty, never implied read-only authority.
  return tool.action
    ? tool.action.toUpperCase()
    : (typeLabels[tool.permission_type ?? 'unclassified'] ?? 'UNCLASSIFIED');
}
function blockers(tool: AgentToolOption) {
  // Missing authority is explained without auto-selecting prerequisites or deleting a saved grant.
  const missing = (tool.required_permissions ?? []).filter(
    (code) => code !== tool.name && !selected.value.has(code),
  );
  const role = { reader: 'Reader', steward: 'Steward', lead_data_steward: 'Lead Data Steward' }[
    props.domainRole ?? 'reader'
  ];
  const roles = tool.required_roles ?? [];
  return [
    missing.length ? `Requires permissions: ${missing.join(', ')}` : '',
    roles.length && !roles.includes(role ?? '') ? `Requires role: ${roles.join(' or ')}` : '',
  ]
    .filter(Boolean)
    .join('. ');
}
function scopeOf(tool: AgentToolOption) {
  // Scope text comes from reviewed metadata and does not authorize a request.
  return scopeLabels[tool.scope ?? 'unspecified'] ?? 'Scope unspecified';
}
const groups = computed(() =>
  categories.value
    .map((item) => ({
      ...item,
      tools: allTools.value.filter((tool) => groupOf(tool) === item.id),
    }))
    .filter((item) => item.tools.length),
);
// The matrix summarizes the same draft as the searchable, individual tool editor.
const browsing = ref(false);
const hasAreas = computed(() => props.tools.some((tool) => tool.business_area));
const matrix = computed(
  () =>
    hasAreas.value &&
    !browsing.value &&
    !query.value.trim() &&
    status.value === 'all' &&
    !reviewing.value,
);
const actions = ['read', 'write', 'publish'] as const;
const icons: Record<string, typeof Folder> = {
  'Data Assets': Database,
  'Data Products': Package,
  'Data Quality': ShieldCheck,
  'Data Issues': TriangleAlert,
  Glossaries: BookOpen,
  'Business Terms': BookOpen,
  'Data Domains': Users,
};
const matrixRows = computed(() =>
  groups.value.map((group) => {
    // Only selectable classified grants participate in group toggles.
    const cells = actions.map((action) => {
      const tools = group.tools.filter((tool) => tool.available && tool.action === action);
      const count = tools.filter((tool) => selected.value.has(tool.name)).length;
      return {
        action,
        tools,
        count,
        checked: count === tools.length,
        partial: count > 0 && count < tools.length,
      };
    });
    const attention = group.tools.filter(
      (tool) => selected.value.has(tool.name) && (!tool.available || blockers(tool)),
    ).length;
    return { ...group, cells, attention };
  }),
);
const custom = ref(false);
const presets = computed(() =>
  [
    {
      label: 'Catalogue reader',
      icon: BookOpen,
      areas: ['Data Assets', 'Data Products', 'Business Terms', 'Glossaries', 'Data Domains'],
    },
    { label: 'Quality reader', icon: ShieldCheck, areas: ['Data Quality'] },
    { label: 'Issue reader', icon: TriangleAlert, areas: ['Data Issues'] },
  ].map((preset) => ({
    ...preset,
    tools: eligible.value.filter(
      (tool) => tool.action === 'read' && preset.areas.includes(tool.business_area ?? ''),
    ),
  })),
);
function matches(tools: AgentToolOption[]) {
  // Extra grants make this a custom selection even after applying a preset.
  return (
    tools.length > 0 &&
    tools.length === selected.value.size &&
    tools.every((tool) => selected.value.has(tool.name))
  );
}
async function browse(id: string) {
  // Drill into a complete business area without resetting any grants.
  category.value = id;
  browsing.value = true;
  await nextTick();
  search.value?.focus();
}
function overview() {
  // Returning from tool details clears view filters only.
  browsing.value = false;
  details.value = null;
  category.value = 'all';
  query.value = '';
  status.value = 'all';
}
const enabled = computed(() => allTools.value.filter((tool) => selected.value.has(tool.name)));
const eligible = computed(() => allTools.value.filter((tool) => tool.available === true));
const categoryTools = computed(() =>
  category.value === 'all'
    ? allTools.value
    : allTools.value.filter((tool) => groupOf(tool) === category.value),
);
const stateCounts = computed(() => ({
  all: categoryTools.value.length,
  enabled: categoryTools.value.filter((tool) => selected.value.has(tool.name)).length,
  disabled: categoryTools.value.filter((tool) => !selected.value.has(tool.name)).length,
}));
const filtered = computed(() => {
  // The loaded catalog supports immediate local search without replacing or blurring its input.
  const text = query.value.trim().toLocaleLowerCase();
  return categoryTools.value.filter((tool) => {
    const checked = selected.value.has(tool.name);
    const searchText = [
      tool.name,
      tool.label,
      tool.description,
      labelOf(groupOf(tool)),
      scopeOf(tool),
      typeOf(tool),
      ...(tool.restrictions ?? []),
      ...(tool.required_permissions ?? []),
    ]
      .join(' ')
      .toLocaleLowerCase();
    return (
      (!text || searchText.includes(text)) &&
      (status.value === 'all' || (status.value === 'enabled' ? checked : !checked))
    );
  });
});
const visibleGroups = computed(() =>
  groups.value
    .map((item) => ({
      ...item,
      visible: filtered.value.filter((tool) => groupOf(tool) === item.id),
    }))
    .filter((item) => item.visible.length),
);
const reviewGroups = computed(() =>
  groups.value
    .map((item) => ({
      ...item,
      visible: item.tools.filter((tool) => selected.value.has(tool.name)),
    }))
    .filter((item) => item.visible.length),
);
const currentDetail = computed(() => allTools.value.find((tool) => tool.name === details.value));
const summaries = computed(() => ({
  read: enabled.value.filter((tool) => tool.permission_type === 'read').length,
  action: enabled.value.filter((tool) => tool.permission_type === 'action').length,
  capability: enabled.value.filter((tool) => tool.permission_type === 'capability').length,
  unknown: enabled.value.filter(
    (tool) => !tool.permission_type || tool.permission_type === 'unclassified',
  ).length,
}));
const pendingMessage = computed(() => {
  const rows = pending.value ?? [];
  const actions = rows.filter((tool) => tool.permission_type === 'action').length;
  return `Enable ${rows.length} permissions, including ${actions} action permissions and ${rows.filter((tool) => tool.permission_type !== 'read' && tool.permission_type !== 'action').length} capability or unclassified permissions? ${rows.map((tool) => tool.label).join(', ')}. The listed permissions will be added to this draft. Nothing is saved until you save the agent.`;
});
function toggle(tool: AgentToolOption, checked: boolean) {
  // Availability limits adding a grant; previously saved unavailable grants may still be removed.
  if (props.disabled || (checked && tool.available !== true)) return;
  const next = new Set(props.modelValue);
  if (checked) next.add(tool.name);
  else next.delete(tool.name);
  emit('update:modelValue', [...next].sort());
}
function categoryState(id: string) {
  // Bulk scope is the full category, independent of the current filtered view.
  const tools = allTools.value.filter((tool) => groupOf(tool) === id && tool.available === true);
  const count = tools.filter((tool) => selected.value.has(tool.name)).length;
  return {
    tools,
    checked: tools.length > 0 && count === tools.length,
    partial: count > 0 && count < tools.length,
  };
}
function applyBulk(rows: AgentToolOption[], checked: boolean) {
  // Other categories and unsupported saved identifiers are preserved exactly.
  if (props.disabled) return;
  const next = new Set(props.modelValue);
  for (const tool of rows) {
    if (tool.available !== true) continue;
    if (checked) next.add(tool.name);
    else next.delete(tool.name);
  }
  emit('update:modelValue', [...next].sort());
}
function bulk(id: string, checked: boolean, event: Event, state = categoryState(id)) {
  // Action, capability and uncertain grants require a separate explicit decision before bulk enabling.
  const rows = state.tools;
  const additions = rows.filter((tool) => !selected.value.has(tool.name));
  if (
    checked &&
    additions.some(
      (tool) => tool.permission_type !== 'read' || (tool.action && tool.action !== 'read'),
    )
  ) {
    // Native checkbox activation precedes the decision; show the unchanged draft until confirmation.
    const input = event.target as HTMLInputElement;
    input.checked = state.checked;
    input.indeterminate = state.partial;
    bulkTrigger.value = input;
    pending.value = additions;
  } else applyBulk(rows, checked);
}
async function decideBulk(accepted: boolean) {
  // Apply only the reviewed additions, then return keyboard focus to the category control.
  if (accepted && pending.value) applyBulk(pending.value, true);
  pending.value = null;
  await nextTick();
  if (bulkTrigger.value?.isConnected) bulkTrigger.value.focus();
  else search.value?.focus();
}
async function showDetails(tool: AgentToolOption, event: Event) {
  // Details are a non-modal expandable panel; opening it never toggles the adjacent checkbox.
  details.value = tool.name;
  detailTrigger.value = event.currentTarget as HTMLElement;
  await nextTick();
  detailPanel.value?.focus();
}
async function closeDetails() {
  // Escape and the close button restore the exact information control that opened this panel.
  details.value = null;
  await nextTick();
  if (detailTrigger.value?.isConnected) detailTrigger.value.focus();
  else search.value?.focus();
}
async function review() {
  // Review is a separate view of the draft, with its own focus target.
  details.value = null;
  reviewing.value = !reviewing.value;
  await nextTick();
  if (reviewing.value) reviewPanel.value?.focus();
  else reviewButton.value?.focus();
}
async function clearFilters() {
  // Restore the full view without changing any pending permission.
  query.value = '';
  status.value = 'all';
  category.value = 'all';
  await nextTick();
  search.value?.focus();
}
</script>

<template>
  <section
    class="mcp-permissions"
    :aria-labelledby="`${prefix}-tools-title`"
    :aria-describedby="`${prefix}-tools-description`"
  >
    <h3 class="sr-only" :id="`${prefix}-tools-title`">Allowed MCP tools</h3>
    <p class="sr-only" :id="`${prefix}-tools-description`">
      Select individual tools or all available permissions for an action in a business area.
    </p>
    <div
      v-if="hasAreas && !reviewing"
      class="application-config__presets"
      role="group"
      aria-label="Permission preset"
    >
      <span>Permission preset</span>
      <div>
        <button
          type="button"
          :disabled="disabled"
          :aria-pressed="custom || !presets.some((p) => matches(p.tools))"
          @click="
            custom = true;
            overview();
          "
        >
          <SlidersHorizontal aria-hidden="true" />Custom
        </button>
        <button
          v-for="preset in presets"
          :key="preset.label"
          type="button"
          :disabled="disabled || !preset.tools.length"
          :aria-pressed="!custom && matches(preset.tools)"
          @click="
            custom = false;
            applyBulk(preset.tools, true);
          "
        >
          <component :is="preset.icon" aria-hidden="true" />{{ preset.label }}
        </button>
      </div>
    </div>
    <div v-show="!reviewing" class="mcp-tools-toolbar">
      <button v-if="hasAreas && !matrix" type="button" class="text-link" @click="overview">
        Back to matrix
      </button>
      <label class="mcp-tool-search"
        ><Search aria-hidden="true" /><span class="sr-only">Search MCP tools</span
        ><input
          ref="search"
          v-model="query"
          type="search"
          placeholder="Search MCP tools…"
          @input="details = null"
          @keydown.enter.prevent
          @keydown.esc.stop.prevent="query = ''"
      /></label>
      <button v-if="matrix" type="button" class="text-link" @click="browse('all')">
        Browse all tools
      </button>
      <div
        v-show="!matrix"
        class="mcp-state-filters"
        role="group"
        aria-label="Filter tools by permission state"
      >
        <button
          v-for="item in ['all', 'enabled', 'disabled'] as const"
          :key="item"
          type="button"
          :aria-pressed="status === item"
          @click="
            status = item;
            details = null;
          "
        >
          {{ item === 'all' ? 'All' : item === 'enabled' ? 'Enabled' : 'Disabled' }}
          <span>{{ stateCounts[item] }}</span>
        </button>
      </div>
    </div>
    <div
      v-if="matrix"
      class="agent-matrix"
      role="region"
      aria-label="MCP permission matrix"
      tabindex="0"
    >
      <table>
        <thead>
          <tr>
            <th>Business area</th>
            <th>Read</th>
            <th>Write</th>
            <th>Publish</th>
            <th><span class="sr-only">Tools</span></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in matrixRows" :key="row.id">
            <th scope="row">
              <div>
                <component :is="icons[row.label] ?? Folder" aria-hidden="true" />{{ row.label }}
              </div>
              <small v-if="row.attention"
                >{{ row.attention }} {{ row.attention === 1 ? 'needs' : 'need' }} review</small
              >
            </th>
            <td v-for="cell in row.cells" :key="cell.action" :data-action="cell.action">
              <label v-if="cell.tools.length">
                <input
                  type="checkbox"
                  :aria-label="`Select all ${cell.action} permissions for ${row.label}`"
                  :checked="cell.checked"
                  :indeterminate="cell.partial"
                  :disabled="disabled"
                  @change="bulk(row.id, ($event.target as HTMLInputElement).checked, $event, cell)"
                />
                {{ cell.count }} of {{ cell.tools.length }}</label
              ><span v-else>—</span>
            </td>
            <td>
              <button
                type="button"
                class="text-link"
                :aria-label="`View tools for ${row.label}`"
                @click="browse(row.id)"
              >
                View tools <ChevronRight aria-hidden="true" />
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="mcp-mobile-category" v-show="!matrix && !reviewing">
      <AppSelect
        :id="`${prefix}-category`"
        label="MCP tool category"
        :model-value="category"
        :options="[
          { value: 'all', label: 'All tools' },
          ...groups.map((item) => ({
            value: item.id,
            label: `${item.label} (${item.tools.length})`,
          })),
        ]"
        @update:model-value="
          category = $event ?? 'all';
          details = null;
        "
      />
    </div>
    <div v-show="!matrix" class="mcp-tools-workspace">
      <nav v-show="!reviewing" class="mcp-categories" aria-label="MCP tool categories">
        <button
          type="button"
          :aria-current="category === 'all' ? 'true' : undefined"
          @click="
            category = 'all';
            details = null;
          "
        >
          All tools <span>{{ allTools.length }}</span>
        </button>
        <button
          v-for="item in groups"
          :key="item.id"
          type="button"
          :aria-current="category === item.id ? 'true' : undefined"
          @click="
            category = item.id;
            details = null;
          "
        >
          {{ item.label }}
          <span
            >{{ item.tools.filter((tool) => selected.has(tool.name)).length }}/{{
              item.tools.length
            }}</span
          >
        </button>
      </nav>
      <div
        v-if="reviewing"
        ref="reviewPanel"
        class="mcp-tool-list mcp-review"
        tabindex="-1"
        role="region"
        aria-label="Selected MCP permissions"
        @keydown.esc.stop.prevent="review"
      >
        <h4>Review permissions</h4>
        <p>
          {{ enabled.length }} permissions selected. Broad scopes and additional capabilities are
          informational; backend restrictions still apply.
        </p>
        <section v-for="item in reviewGroups" :key="item.id">
          <h4>{{ item.label }}</h4>
          <div v-for="tool in item.visible" :key="tool.name" class="mcp-review-row">
            <strong>{{ tool.label }}</strong
            ><code>{{ tool.name }}</code
            ><span class="mcp-tool-badge" :class="tool.permission_type">{{ typeOf(tool) }}</span
            ><span
              class="mcp-tool-badge scope"
              :class="{ broad: ['all_domains', 'enterprise'].includes(tool.scope ?? '') }"
              >{{ scopeOf(tool) }}</span
            ><span v-if="!tool.available" class="mcp-tool-badge">Unavailable selection</span>
          </div>
        </section>
        <p v-if="!enabled.length">No permissions selected. This agent cannot invoke any tool.</p>
      </div>
      <div
        v-else
        v-show="!currentDetail"
        class="mcp-tool-list"
        tabindex="0"
        role="region"
        aria-label="MCP tool permissions"
      >
        <section
          v-for="item in visibleGroups"
          :key="item.id"
          class="mcp-category-group"
          :aria-label="item.label"
        >
          <header class="mcp-category-header">
            <h4>
              {{ item.label }} <span>{{ item.tools.length }}</span>
            </h4>
            <label class="mcp-bulk"
              ><input
                type="checkbox"
                :checked="categoryState(item.id).checked"
                :indeterminate="categoryState(item.id).partial"
                :aria-describedby="
                  query.trim() || status !== 'all' ? `${prefix}-bulk-scope-${item.id}` : undefined
                "
                :disabled="disabled || !categoryState(item.id).tools.length"
                @change="bulk(item.id, ($event.target as HTMLInputElement).checked, $event)"
              />Select all in {{ item.label }}</label
            ><small v-if="query.trim() || status !== 'all'" :id="`${prefix}-bulk-scope-${item.id}`"
              >All selectable permissions in this category, including those hidden by
              filters.</small
            >
          </header>
          <div
            v-for="tool in item.visible"
            :key="tool.name"
            class="mcp-tool-row"
            :class="{ unavailable: tool.available !== true }"
          >
            <label class="mcp-tool-selection" :for="`${prefix}-${tool.name}`"
              ><input
                :id="`${prefix}-${tool.name}`"
                type="checkbox"
                :checked="selected.has(tool.name)"
                :aria-describedby="`${prefix}-metadata-${tool.name}`"
                :disabled="disabled || (tool.available !== true && !selected.has(tool.name))"
                @change="toggle(tool, ($event.target as HTMLInputElement).checked)"
              /><span :title="tool.label">{{ tool.label }}</span></label
            >
            <div :id="`${prefix}-metadata-${tool.name}`" class="mcp-tool-metadata">
              <span class="mcp-tool-badge" :class="tool.permission_type">{{ typeOf(tool) }}</span
              ><span class="mcp-tool-badge scope">{{ scopeOf(tool) }}</span>
              <span v-if="tool.available !== true" class="mcp-tool-badge">Unavailable</span>
              <small v-if="selected.has(tool.name) && blockers(tool)">{{ blockers(tool) }}</small>
            </div>
            <button
              type="button"
              class="mcp-tool-info"
              :aria-label="`View ${tool.label} details`"
              :aria-expanded="details === tool.name"
              :aria-controls="`${prefix}-tool-details`"
              @click="showDetails(tool, $event)"
            >
              <Info aria-hidden="true" />
            </button>
          </div>
        </section>
        <div v-if="!filtered.length" class="mcp-empty">
          <p>No MCP tools match your search.</p>
          <button class="button button-secondary" type="button" @click="clearFilters">
            Clear filters
          </button>
        </div>
      </div>
      <section
        v-if="currentDetail"
        :id="`${prefix}-tool-details`"
        ref="detailPanel"
        class="mcp-tool-details"
        tabindex="-1"
        role="region"
        :aria-labelledby="`${prefix}-details-title`"
        @keydown.esc.stop.prevent="closeDetails"
      >
        <header>
          <h4 :id="`${prefix}-details-title`">{{ currentDetail.label }}</h4>
          <button
            class="mcp-tool-info"
            type="button"
            aria-label="Close tool details"
            @click="closeDetails"
          >
            <X aria-hidden="true" />
          </button>
        </header>
        <dl>
          <dt>Technical identifier</dt>
          <dd>
            <code>{{ currentDetail.name }}</code>
          </dd>
          <dt>Description</dt>
          <dd>{{ currentDetail.description }}</dd>
          <dt>Permission type</dt>
          <dd>{{ typeOf(currentDetail) }}</dd>
          <dt>Access scope</dt>
          <dd>{{ scopeOf(currentDetail) }}</dd>
          <dt v-if="currentDetail.scope_policy">Scope policy</dt>
          <dd v-if="currentDetail.scope_policy">{{ currentDetail.scope_policy }}</dd>
          <dt v-if="currentDetail.transport">Transport</dt>
          <dd v-if="currentDetail.transport">{{ currentDetail.transport }}</dd>
          <dt v-if="currentDetail.confirmation">Confirmation</dt>
          <dd v-if="currentDetail.confirmation">{{ currentDetail.confirmation }}</dd>
          <dt v-if="currentDetail.human_approval?.length">Human approval</dt>
          <dd v-if="currentDetail.human_approval?.length">
            {{ currentDetail.human_approval.join(' ') }}
          </dd>
          <dt v-if="currentDetail.source_tool">Reference</dt>
          <dd v-if="currentDetail.source_tool">
            <a
              :href="`/#developer-portal?section=mcp&tool=${encodeURIComponent(currentDetail.source_tool)}`"
              target="_blank"
              rel="noopener noreferrer"
              >View affected MCP tool (opens in a new tab)</a
            >
          </dd>
          <template v-if="currentDetail.restrictions?.length"
            ><dt>Restrictions</dt>
            <dd>
              <ul>
                <li v-for="restriction in currentDetail.restrictions" :key="restriction">
                  {{ restriction }}
                </li>
              </ul>
            </dd></template
          ><template v-if="currentDetail.required_permissions?.length"
            ><dt>Required permissions</dt>
            <dd>{{ currentDetail.required_permissions.join(', ') }}</dd></template
          ><template v-if="currentDetail.required_roles?.length"
            ><dt>Required roles</dt>
            <dd>{{ currentDetail.required_roles.join(' or ') }}</dd></template
          ><template v-if="!currentDetail.available"
            ><dt>Availability</dt>
            <dd>
              Not selectable for this external agent. No permission is granted by displaying this
              tool.
            </dd></template
          >
        </dl>
      </section>
    </div>

    <p v-if="matrix" class="application-config__scope">
      Presets add read permissions. Select a checkbox to toggle all available tools in that cell, or
      view tools to choose individually. Some reads span all domains.
    </p>
    <footer class="mcp-permission-summary">
      <div>
        <ShieldCheck aria-hidden="true" /><strong class="mcp-tools-count"
          >{{ enabled.length }} of {{ eligible.length }} enabled</strong
        ><span>{{ summaries.read }} read-only</span
        ><span>{{ summaries.action }} {{ summaries.action === 1 ? 'action' : 'actions' }}</span
        ><span v-if="summaries.capability"
          >{{ summaries.capability }}
          {{ summaries.capability === 1 ? 'capability' : 'capabilities' }}</span
        ><span v-if="summaries.unknown">{{ summaries.unknown }} unclassified</span>
      </div>
      <button ref="reviewButton" type="button" class="text-link" @click="review">
        {{ reviewing ? 'Back to tools' : 'Review permissions' }}
      </button>
    </footer>
    <MarketplaceConfirmationDialog
      :open="pending !== null"
      title="Review category permissions"
      :message="pendingMessage"
      confirm-label="Enable reviewed permissions"
      @decide="decideBulk"
    />
  </section>
</template>

<style scoped>
.mcp-permissions {
  display: grid;
  gap: var(--space-3);
  min-width: 0;
}
.mcp-tools-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}
.mcp-tool-search {
  display: flex;
  flex: 1 1 14rem;
  align-items: center;
  position: relative;
  min-width: 0;
}
.mcp-tool-search svg {
  position: absolute;
  left: var(--space-3);
  width: var(--icon-size-small);
  color: var(--fg-muted);
  pointer-events: none;
}
.mcp-tool-search input {
  width: 100%;
  min-height: var(--form-select-height);
  padding: var(--space-2) var(--space-3) var(--space-2) var(--space-7);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-caption);
}
.mcp-state-filters {
  display: flex;
  gap: var(--space-1);
}
.mcp-state-filters button {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-pill);
  background: var(--bg-canvas);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  cursor: pointer;
}
.mcp-state-filters button[aria-pressed='true'] {
  background: var(--status-info-bg);
  color: var(--status-info);
  border-color: var(--status-info);
}
.mcp-tools-workspace {
  display: grid;
  grid-template-columns: 12rem minmax(0, 1fr);
  min-width: 0;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  overflow: hidden;
}
.mcp-categories {
  background: var(--bg-canvas);
  border-right: var(--border-width) solid var(--border-default);
  min-height: 0;
  overflow-y: auto;
}
.mcp-categories button {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-2);
  width: 100%;
  min-height: var(--form-control-height);
  padding: var(--space-2) var(--space-3);
  border: 0;
  border-left: var(--space-1) solid transparent;
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-caption);
  text-align: left;
  cursor: pointer;
}
.mcp-categories button[aria-current] {
  background: var(--bg-hover);
  border-left-color: var(--action-bg);
  color: var(--fg-heading);
  font-weight: var(--font-weight-semibold);
}
.mcp-categories span {
  color: var(--fg-secondary);
  white-space: nowrap;
  font-size: var(--font-size-caption);
}
.mcp-tool-list {
  min-width: 0;
  max-height: clamp(15rem, 37dvh, 28rem);
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-gutter: stable;
}
.mcp-category-header {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  background: var(--bg-canvas);
  border-bottom: var(--border-width) solid var(--border-default);
}
.mcp-category-header h4 {
  margin: 0;
  font-size: var(--font-size-small);
}
.mcp-category-header h4 span {
  margin-left: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.mcp-category-header small {
  width: 100%;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.mcp-bulk {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--font-size-caption);
}
.mcp-permissions input[type='checkbox'] {
  flex: 0 0 auto;
  width: var(--space-4);
  height: var(--space-4);
  margin: 0;
  accent-color: var(--action-bg);
}
.mcp-tool-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto var(--space-6);
  align-items: center;
  gap: var(--space-2);
  min-height: var(--form-control-height);
  padding: var(--space-1) var(--space-3);
  border-bottom: var(--border-width) solid var(--border-subtle);
  background: var(--bg-surface);
}
.mcp-tool-row:hover {
  background: var(--bg-hover);
}
.mcp-tool-selection {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  min-width: 0;
  cursor: pointer;
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
}
.mcp-tool-selection span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.mcp-tool-metadata {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
  align-items: center;
}
.mcp-tool-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-sm);
  background: var(--bg-canvas);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  line-height: var(--line-height-heading);
}
.mcp-tool-badge.read {
  background: var(--status-info-bg);
  color: var(--status-info);
}
.mcp-tool-badge.action,
.mcp-tool-badge.capability,
.mcp-tool-badge.broad {
  background: var(--status-warning-bg);
  color: var(--status-warning);
}
.mcp-tool-badge.scope {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.mcp-tool-info {
  display: inline-flex;
  justify-content: center;
  align-items: center;
  width: var(--space-6);
  height: var(--space-6);
  min-height: var(--space-6);
  padding: var(--space-1);
  border: 0;
  border-radius: var(--radius-sm);
  color: var(--fg-secondary);
  background: transparent;
  cursor: pointer;
}
.mcp-tool-info svg {
  width: var(--space-4);
  height: var(--space-4);
}
.mcp-tool-info:hover {
  background: var(--status-info-bg);
  color: var(--status-info);
}
.mcp-tool-row.unavailable .mcp-tool-selection {
  color: var(--fg-muted);
}
.mcp-permission-summary {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-1) var(--space-3);
  border-radius: var(--radius-md);
  color: var(--status-info);
  background: var(--status-info-bg);
  font-size: var(--font-size-caption);
}
.mcp-permission-summary > div {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-3);
}
.mcp-permission-summary svg {
  width: var(--space-4);
  height: var(--space-4);
}
.mcp-tool-details,
.mcp-review {
  padding: var(--space-4);
  font-size: var(--font-size-small);
}
.mcp-tool-details {
  grid-column: 2;
  min-height: 0;
  overflow-y: auto;
  max-height: clamp(15rem, 37dvh, 28rem);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  overflow-wrap: anywhere;
}
.mcp-tool-details header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}
.mcp-tool-details h4,
.mcp-review h4 {
  margin: 0 0 var(--space-2);
  color: var(--fg-heading);
}
.mcp-tool-details dl {
  margin: 0;
}
.mcp-tool-details dt {
  font-weight: var(--font-weight-semibold);
  margin-top: var(--space-3);
}
.mcp-tool-details dd {
  margin: var(--space-1) 0 0;
  white-space: pre-line;
}
.mcp-tool-details ul {
  padding-left: var(--space-5);
}
.mcp-review {
  grid-column: 1 / -1;
}
.mcp-review-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-3) 0;
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.mcp-review-row code {
  flex: 1 1 100%;
  overflow-wrap: anywhere;
}
.mcp-empty {
  padding: var(--space-6);
  text-align: center;
}
.mcp-mobile-category {
  display: none;
}
@media (width <= 60rem) {
  .mcp-tools-workspace {
    grid-template-columns: 10rem minmax(0, 1fr);
  }
  .mcp-tool-row {
    grid-template-columns: minmax(0, 1fr) var(--space-6);
  }
  .mcp-tool-metadata {
    grid-column: 1;
    padding-left: var(--space-7);
    padding-bottom: var(--space-2);
  }
  .mcp-tool-info {
    grid-column: 2;
    grid-row: 1 / 3;
  }
}
@media (width <= 40rem) {
  .mcp-tool-details {
    grid-column: 1;
  }
  .mcp-categories {
    display: none;
  }
  .mcp-mobile-category {
    display: block;
  }
  .mcp-tools-workspace {
    grid-template-columns: minmax(0, 1fr);
  }
  .mcp-tool-info {
    min-height: var(--form-select-height);
  }
  .mcp-tool-selection span {
    white-space: normal;
    overflow-wrap: anywhere;
  }
  .mcp-state-filters {
    flex-wrap: wrap;
  }
}

.mcp-tool-badge.scope.broad {
  background: var(--status-warning-bg);
  color: var(--status-warning);
}

.agent-matrix {
  max-height: clamp(17rem, 40dvh, 30rem);
  overflow: auto;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  scroll-padding-block-start: var(--space-8);
}
.agent-matrix table {
  width: 100%;
  border-spacing: 0;
  font-size: var(--font-size-caption);
  text-align: left;
}
.agent-matrix thead th {
  position: sticky;
  top: 0;
  background: var(--bg-canvas);
}
.agent-matrix :is(td, th) {
  padding: var(--space-2) var(--space-3);
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.agent-matrix :is(label, button, th div) {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.agent-matrix label {
  cursor: pointer;
  white-space: nowrap;
}
.agent-matrix button {
  min-height: var(--space-6);
  white-space: nowrap;
  margin-inline-start: auto;
  font-size: inherit;
}
.agent-matrix svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.agent-matrix small {
  color: var(--status-warning);
}
.agent-matrix tbody tr:hover {
  background: var(--bg-hover);
}
@container application-config (width >= 41rem) {
  .agent-matrix tbody :is(td, th) {
    padding-block: var(--space-1);
  }
}
@container application-config (width < 46rem) {
  .application-config__presets > span {
    position: absolute;
    clip-path: inset(50%);
  }
}
@container application-config (width < 41rem) {
  .agent-matrix button svg {
    display: none;
  }
  .mcp-tool-search {
    flex-basis: 10rem;
  }
  .agent-matrix :is(table, tbody) {
    display: block;
  }
  .agent-matrix thead {
    display: none;
  }
  .agent-matrix tr {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    border-bottom: var(--border-width) solid var(--border-default);
  }
  .agent-matrix :is(th, td) {
    border: 0;
    padding: var(--space-2);
  }
  .agent-matrix th {
    grid-column: 1/3;
  }
  .agent-matrix td:last-child {
    grid-column: 3;
    justify-self: end;
    grid-row: 1;
  }
  .agent-matrix td[data-action]::before {
    content: attr(data-action);
    display: block;
    text-transform: capitalize;
    color: var(--fg-secondary);
    margin-bottom: var(--space-1);
  }
}
</style>
<style scoped src="./access-configuration.css"></style>

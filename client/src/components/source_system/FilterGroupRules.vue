<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue';
import { Database, Info, Plus, Table2, Trash2, X } from '@lucide/vue';
import { anchoredPanel } from '../shared/anchoredPanel';
import type { GroupDraft } from '../../services/sourceFilterGroups';
import type { GroupFilterInput } from '../../services/generated/group_filter_input';
import type { FilterPreviewInput } from '../../services/generated/filter_preview_input';
import type { SourceSystemDetailRead } from '../../services/generated/source_system_detail_read';
import type { GroupRead } from '../../services/generated/group_read';
import FilterGroupPreview from './FilterGroupPreview.vue';
import { cloneGroupSettings } from '../../services/sourceFilterGroups';

const props = defineProps<{
  settings: GroupDraft;
  source: SourceSystemDetailRead;
  group: GroupRead;
  policyId?: number;
  editable: boolean;
  busy: boolean;
  save: (settings: GroupDraft) => Promise<boolean>;
}>();
const helpId = useId();
const helpTrigger = ref<HTMLButtonElement>();
const help = ref<HTMLElement>();
function positionHelp() {
  // Explain inherited filtering boundaries on demand without reserving a permanent notice row.
  if (!help.value?.matches(':popover-open') || !helpTrigger.value) return;
  const styles = getComputedStyle(help.value);
  const position = anchoredPanel(
    helpTrigger.value.getBoundingClientRect(),
    help.value.getBoundingClientRect().width,
    help.value.scrollHeight,
    parseFloat(styles.getPropertyValue('--space-4')),
    parseFloat(styles.getPropertyValue('--space-2')),
    true,
  );
  Object.assign(help.value.style, position.style);
}
onMounted(() => {
  // Keep the explanation attached to its heading while the editor scrolls or resizes.
  window.addEventListener('resize', positionHelp);
  window.addEventListener('scroll', positionHelp, true);
});
onBeforeUnmount(() => {
  window.removeEventListener('resize', positionHelp);
  window.removeEventListener('scroll', positionHelp, true);
});
const index = ref<number>();
const form = ref<HTMLFormElement>();
const initial = (): GroupFilterInput => ({
  name: '',
  kind: targets.value[0] ?? 'catalog',
  match: 'glob',
  pattern: '',
  parent_identity: null,
  enabled: true,
  action: 'exclude',
});
const targets = computed(() => {
  // Connector-owned namespace metadata controls which exclusion targets are meaningful.
  const kinds = props.source.connector_configuration?.container_kinds ?? [];
  return [
    ...kinds,
    ...(props.source.connector_configuration?.dataset_type === 'table' ? ['table' as const] : []),
  ];
});
const editor = ref<GroupFilterInput>(initial());
const rules = computed(() => props.settings.scope_rules);
const unityCatalog = computed(() => props.source.connector_configuration?.code === 'unity_catalog');
const canSuspendDomain = computed(() => unityCatalog.value && props.group.capabilities?.administer);
const canEditFilter = computed(
  () => props.editable && (!editor.value.suspend_inherited_domain || canSuspendDomain.value),
);
const previewRequest = ref<FilterPreviewInput>();
const expressionLabel = computed(() =>
  editor.value.kind === 'table'
    ? 'Table name expression'
    : editor.value.kind === 'catalog'
      ? 'Catalog name expression'
      : 'Database / schema name expression',
);
const guidance = computed(
  () =>
    `Case-sensitive simple names. ${editor.value.match === 'regex' ? 'Regex matches the whole name.' : editor.value.match === 'glob' ? 'Use * for any number of characters and ? for one character.' : 'Enter the full name exactly.'}${editor.value.kind === 'table' ? ' Includes views and columns.' : ' Excludes descendants too.'}`,
);
const scopeGuidance = computed(() => {
  // Show the inherited boundary alongside the expression without imposing catalog prefixes on child names.
  const expressions = props.group.source_rule?.rules.map((rule) => `“${rule.pattern}”`).join(', ');
  if (!expressions) return '';
  return editor.value.kind === 'catalog'
    ? `Must be able to match catalogs within ${expressions}. Broader expressions apply only within this scope.`
    : `Matches ${editor.value.kind === 'table' ? 'table and view' : 'database / schema'} names inside catalogs matching ${expressions}; these names do not need the catalog prefix.`;
});

function targetLabel(kind: string) {
  // Database and schema are connector-specific names for the same namespace selection.
  return kind === 'catalog' ? 'Catalog' : kind === 'table' ? 'Table' : 'Database / schema';
}
function fresh() {
  // New filter clears local input immediately; unsaved values never become a persisted draft.
  index.value = undefined;
  editor.value = initial();
}
function edit(position: number) {
  // Selecting a saved filter replaces local input without a navigation confirmation.
  const rule = rules.value[position];
  if (!rule) return;
  index.value = position;
  editor.value = { ...rule, enabled: rule.enabled !== false };
}
function candidate() {
  // Catalog patterns are unqualified; optional parent identities only constrain child names.
  return {
    ...editor.value,
    action: 'exclude' as const,
    suspend_inherited_domain:
      editor.value.kind === 'schema' && editor.value.suspend_inherited_domain === true,
    parent_identity: editor.value.kind === 'catalog' ? null : editor.value.parent_identity || null,
  };
}
function preview() {
  // Preview deliberately bypasses Save: current values are evaluated against the saved filters.
  if (!form.value?.reportValidity()) return;
  previewRequest.value = {
    candidate: candidate(),
    existing_filter_id: index.value === undefined ? null : editor.value.id,
    policy_id: props.policyId,
  };
}
async function saveFilter() {
  // A successful save immediately applies this complete filter set; invalid input stays in the editor.
  const settings = cloneGroupSettings(props.settings);
  const position = editor.value.id
    ? settings.scope_rules.findIndex((rule) => rule.id === editor.value.id)
    : (index.value ?? settings.scope_rules.length);
  if (position < 0) return;
  settings.scope_rules.splice(position, index.value === undefined ? 0 : 1, candidate());
  if (await props.save(settings)) {
    index.value = position;
    editor.value = { ...(props.settings.scope_rules[position] ?? candidate()) };
  }
}
async function remove(position: number) {
  // Removing the last saved filter immediately restores the inherited source behavior.
  const settings = cloneGroupSettings(props.settings);
  settings.scope_rules.splice(position, 1);
  if (await props.save(settings)) {
    index.value = undefined;
    editor.value = initial();
  }
}
watch(
  rules,
  (loaded) => {
    // Select the first filter when asynchronous filter loading finishes, preserving an unsaved new filter.
    if (index.value === undefined && !editor.value.name && !editor.value.pattern && loaded.length)
      edit(0);
  },
  { immediate: true },
);
</script>
<template>
  <section aria-label="Additional filters" class="mg-stack">
    <div class="mg-rule-layout">
      <section class="mg-card mg-filter-list" aria-label="Filter list">
        <header class="mg-filter-panel-heading">
          <h3>Additional filters ({{ rules.length }})</h3>
          <button
            v-if="editable"
            class="button button-secondary save-button"
            type="button"
            :disabled="busy"
            @click="fresh"
          >
            <Plus :size="16" aria-hidden="true" /> New filter
          </button>
        </header>
        <p v-if="!rules.length">
          No additional filters. The source inclusion and assignment apply unchanged.
        </p>
        <ul class="mg-rule-list">
          <li
            v-for="(rule, position) in rules"
            :key="rule.id ?? position"
            :class="{ 'mg-filter-selected': index === position }"
          >
            <button
              class="mg-rule-choice"
              type="button"
              :aria-pressed="index === position"
              :disabled="busy"
              @click="edit(position)"
            >
              <Database v-if="rule.kind !== 'table'" :size="20" aria-hidden="true" /><Table2
                v-else
                :size="20"
                aria-hidden="true"
              />
              <span
                ><strong>{{ rule.name }}</strong
                ><small
                  >{{ targetLabel(rule.kind) }} ·
                  {{
                    rule.match === 'regex'
                      ? 'Regex (bounded)'
                      : rule.match === 'glob'
                        ? 'Glob'
                        : 'Exact'
                  }}<span v-if="rule.enabled === false"> · Disabled</span></small
                ></span
              >
            </button>
            <button
              v-if="editable && (!rule.suspend_inherited_domain || canSuspendDomain)"
              class="mg-icon-button"
              type="button"
              :disabled="busy"
              :aria-label="`Remove ${rule.name}`"
              @click="remove(position)"
            >
              <Trash2 :size="16" aria-hidden="true" />
            </button>
          </li>
        </ul>
      </section>
      <form
        ref="form"
        class="mg-card mg-rule-editor"
        aria-label="Group filter editor"
        @submit.prevent="saveFilter"
      >
        <div class="mg-inheritance-label mg-rule-heading">
          <h3>{{ editable ? 'Edit filter' : 'Filter details' }}</h3>
          <button
            ref="helpTrigger"
            class="mg-icon-button mg-inheritance-info"
            type="button"
            aria-label="About exclusion filters"
            aria-haspopup="dialog"
            :popovertarget="helpId"
          >
            <Info aria-hidden="true" />
          </button>
        </div>
        <div
          :id="helpId"
          ref="help"
          class="mg-card mg-inheritance-help"
          popover
          role="dialog"
          aria-label="About exclusion filters"
          @toggle="positionHelp"
        >
          <header>
            <strong>About exclusion filters</strong
            ><button
              class="mg-icon-button mg-inheritance-info"
              type="button"
              aria-label="Close exclusion filter explanation"
              :popovertarget="helpId"
              popovertargetaction="hide"
            >
              <X aria-hidden="true" />
            </button>
          </header>
          <p>
            These filters can only exclude supported catalogs, databases, schemas or tables within
            the connected source inclusion. With no filters, the source rule applies unchanged. The
            Data Domain assignment is inherited. Source-level exclusions always apply.
          </p>
        </div>
        <fieldset :disabled="!canEditFilter || busy || !targets.length">
          <label>Filter name<input v-model="editor.name" required maxlength="255" /></label>
          <div class="mg-form-grid">
            <label
              >Target<select v-model="editor.kind" aria-label="Target">
                <option v-for="target in targets" :key="target" :value="target">
                  {{ targetLabel(target) }}
                </option>
              </select></label
            >
            <label
              >Match type<select v-model="editor.match" aria-label="Match type">
                <option value="exact">Exact</option>
                <option value="glob">Glob</option>
                <option
                  v-if="!unityCatalog || (!editable && editor.match === 'regex')"
                  value="regex"
                >
                  Regex (bounded)
                </option>
              </select></label
            >
          </div>
          <label
            >{{ expressionLabel
            }}<input
              v-model="editor.pattern"
              :aria-label="expressionLabel"
              required
              maxlength="256"
              :placeholder="
                editor.kind === 'catalog'
                  ? editor.match === 'glob'
                    ? group.source_rule?.rules[0]?.pattern
                    : 'Full catalog name' + (editor.match === 'regex' ? ' regex' : '')
                  : editor.match === 'regex'
                    ? '^tmp_.*'
                    : editor.match === 'glob'
                      ? 'tmp_*'
                      : 'tmp_snapshot'
              "
              :aria-describedby="`${helpId}-expression`"
            /><small :id="`${helpId}-expression`">{{ guidance }} {{ scopeGuidance }}</small></label
          >
          <details
            v-if="editor.kind !== 'catalog'"
            :open="!!editor.parent_identity"
            class="mg-filter-parent"
          >
            <summary>Limit to a parent (optional)</summary>
            <label
              >Parent identity<input
                v-model="editor.parent_identity"
                placeholder="Exact canonical parent identity"
              /><small
                >Leave empty to apply across this group's inherited scope. Use the parent connector
                URI with URL-encoded names.</small
              ></label
            >
          </details>
          <label class="mg-checkbox"
            ><input v-model="editor.enabled" type="checkbox" />Enabled</label
          >
          <label
            v-if="editor.kind === 'schema' && (canSuspendDomain || editor.suspend_inherited_domain)"
            class="mg-checkbox"
          >
            <input v-model="editor.suspend_inherited_domain" type="checkbox" />
            Suspend inherited Data Domain while excluded
          </label>
          <div v-if="canEditFilter" class="mg-toolbar">
            <button
              class="button button-secondary save-button"
              type="button"
              :disabled="!editor.name || !editor.pattern"
              @click="preview"
            >
              Preview filter</button
            ><button class="button button-primary save-button" type="submit">
              Validate and save
            </button>
          </div>
        </fieldset>
      </form>
    </div>
    <FilterGroupPreview
      v-if="previewRequest"
      :source-id="source.id"
      :group-id="group.id"
      :group-name="group.name"
      :request="previewRequest"
      @close="previewRequest = undefined"
    />
  </section>
</template>
<style scoped>
/* Selected filters and the editor share aligned panels, with restrained compact row actions. */
.mg-rule-layout {
  align-items: stretch;
}
.mg-filter-parent {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.mg-filter-parent summary {
  cursor: pointer;
}
.mg-filter-parent label {
  margin-top: var(--space-3);
}
.mg-filter-panel-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin-bottom: var(--space-4);
}
.mg-filter-panel-heading h3 {
  margin: 0;
}
.mg-filter-panel-heading button {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
.mg-filter-list .mg-rule-list li {
  align-items: center;
  flex-wrap: nowrap;
  gap: var(--space-1);
  padding: var(--space-2);
  border: var(--border-width) solid transparent;
  border-radius: var(--radius-sm);
}
.mg-filter-list .mg-rule-list li.mg-filter-selected {
  background: var(--bg-hover);
  border-inline-start-color: var(--action-bg);
}
.mg-filter-list .mg-rule-choice {
  display: flex;
  align-items: center;
  min-width: 0;
  background: transparent;
}
.mg-rule-choice > span {
  display: grid;
  gap: var(--space-1);
  overflow-wrap: anywhere;
}
.mg-rule-choice svg {
  flex: none;
}
.mg-rule-editor label small {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-weight: normal;
}
</style>

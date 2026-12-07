<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import MarketplaceIcon from './MarketplaceIcon.vue';
import type { FilterOption } from './FilterDropdown.vue';
import { buildFilterTree, treeSelection } from './filterTree';

const props = withDefaults(
  defineProps<{
    id: string;
    label: string;
    options: FilterOption[];
    modelValue: string[];
    query: string;
    selectionMode?: 'multiple' | 'single' | 'independent';
  }>(),
  { selectionMode: 'multiple' },
);
const emit = defineEmits<{ 'update:modelValue': [values: string[]]; change: [] }>();
const tree = computed(() => buildFilterTree(props.options));
const selection = computed(() =>
  props.selectionMode !== 'multiple'
    ? {
        values: props.modelValue,
        states: new Map(
          tree.value.ordered.map(({ option }) => [
            option.value,
            { checked: props.modelValue.includes(option.value), mixed: false },
          ]),
        ),
      }
    : treeSelection(tree.value, props.modelValue),
);
const expanded = ref(new Set<string>());
const searchExpanded = ref(new Set<string>());
const normalizedQuery = computed(() => props.query.trim().toLocaleLowerCase());
const matches = computed(() => {
  const included = new Set<string>();
  const branches = new Set<string>();
  // First include matching branches, then retain every matching child's ancestor path.
  for (const node of tree.value.ordered) {
    if (
      node.option.label.toLocaleLowerCase().includes(normalizedQuery.value) ||
      (node.parent && branches.has(node.parent.option.value))
    ) {
      included.add(node.option.value);
      branches.add(node.option.value);
    }
  }
  for (const node of tree.value.postorder) {
    if (node.children.some((child) => included.has(child.option.value)))
      included.add(node.option.value);
  }
  return included;
});
watch(
  [matches, normalizedQuery],
  () => {
    searchExpanded.value = new Set(
      tree.value.ordered
        .filter((node) => node.children.some((child) => matches.value.has(child.option.value)))
        .map((node) => node.option.value),
    );
  },
  { immediate: true },
);
const activeExpansion = computed(() =>
  normalizedQuery.value ? searchExpanded.value : expanded.value,
);
const rows = computed(() => {
  const result: { node: (typeof tree.value.ordered)[number]; depth: number; path: string }[] = [];
  const ancestors = new Map<string, { depth: number; path: string; visible: boolean }>();
  for (const node of tree.value.ordered) {
    const parent = node.parent && ancestors.get(node.parent.option.value);
    const depth = parent ? parent.depth + 1 : 0;
    const path = parent ? `${parent.path} / ${node.option.label}` : node.option.label;
    const visible = Boolean(
      (!parent || (parent.visible && activeExpansion.value.has(node.parent!.option.value))) &&
      (!normalizedQuery.value || matches.value.has(node.option.value)),
    );
    ancestors.set(node.option.value, { depth, path, visible });
    if (visible) result.push({ node, depth, path });
  }
  return result;
});

// Normalizing a draft must not apply an immediate filter before the user changes a choice.
watch(
  selection,
  ({ values }) => {
    if (
      values.length !== props.modelValue.length ||
      values.some((value, i) => value !== props.modelValue[i])
    )
      emit('update:modelValue', values);
  },
  { immediate: true },
);

function toggle(value: string) {
  // Exact-scope filters must not select descendants or promote a completed branch.
  if (props.selectionMode !== 'multiple') {
    const values =
      props.selectionMode === 'single'
        ? [value]
        : props.modelValue.includes(value)
          ? props.modelValue.filter((selected) => selected !== value)
          : [...props.modelValue, value];
    emit('update:modelValue', values);
    emit('change');
    return;
  }
  const node = tree.value.nodes.get(value)!;
  const selected = new Set(selection.value.values);
  const select = !selection.value.states.get(value)!.checked;
  const pending = [node];
  while (pending.length) {
    const current = pending.pop()!;
    if (!current.option.disabled) {
      if (select) selected.add(current.option.value);
      else selected.delete(current.option.value);
    }
    pending.push(...current.children);
  }
  // A partial branch excludes its ancestors' direct scope until all children are reselected.
  let parent = node.parent;
  while (parent) {
    if (!parent.option.disabled) selected.delete(parent.option.value);
    parent = parent.parent;
  }
  emit('update:modelValue', treeSelection(tree.value, [...selected]).values);
  emit('change');
}

function disclose(value: string) {
  const expansion = activeExpansion.value;
  if (expansion.has(value)) expansion.delete(value);
  else expansion.add(value);
}
</script>

<template>
  <div
    class="filter-tree"
    :role="selectionMode === 'single' ? 'radiogroup' : 'group'"
    :aria-label="label"
  >
    <p v-if="tree.issues.length" class="filter-tree__notice" role="alert">
      Some domain relationships are invalid. Invalid parent links have been detached.
    </p>
    <p v-if="!rows.length" class="filter-tree__empty" role="status">No domains found</p>
    <ul v-else class="filter-tree__list">
      <li
        v-for="{ node, depth, path } in rows"
        :key="node.option.value"
        class="filter-tree__row"
        :class="{
          'filter-tree__row--expanded':
            node.children.length && activeExpansion.has(node.option.value),
          'filter-tree__row--parent': node.children.length,
          'filter-tree__row--single': selectionMode === 'single',
          'filter-tree__row--selected':
            selectionMode !== 'single' && selection.states.get(node.option.value)?.checked,
        }"
        :style="{ '--tree-depth': depth }"
      >
        <input
          :id="`${id}-option-${node.option.value}`"
          :type="selectionMode === 'single' ? 'radio' : 'checkbox'"
          :name="selectionMode === 'single' ? id : undefined"
          :value="node.option.value"
          :checked="selection.states.get(node.option.value)?.checked"
          :indeterminate="selection.states.get(node.option.value)?.mixed"
          :aria-checked="selection.states.get(node.option.value)?.mixed ? 'mixed' : undefined"
          :aria-describedby="depth ? `${id}-path-${node.option.value}` : undefined"
          :disabled="node.option.disabled"
          @change="toggle(node.option.value)"
        />
        <button
          v-if="node.children.length"
          class="filter-tree__disclosure"
          type="button"
          :aria-label="`${activeExpansion.has(node.option.value) ? 'Collapse' : 'Expand'} ${node.option.label}`"
          :aria-expanded="activeExpansion.has(node.option.value)"
          @click="disclose(node.option.value)"
        >
          <MarketplaceIcon
            name="chevron"
            :class="{ 'filter-tree__chevron--collapsed': !activeExpansion.has(node.option.value) }"
          />
        </button>
        <span v-else class="filter-tree__spacer" aria-hidden="true" />
        <!-- Keep the single-select menu open until the label activates its radio. -->
        <label
          :for="`${id}-option-${node.option.value}`"
          :title="node.option.label"
          @mousedown="selectionMode === 'single' && $event.preventDefault()"
          >{{ node.option.label }}</label
        >
        <span v-if="node.option.count !== undefined" class="filter-tree__count">{{
          node.option.count
        }}</span>
        <span v-if="depth" :id="`${id}-path-${node.option.value}`" class="sr-only">{{ path }}</span>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.filter-tree {
  min-height: 0;
  overflow: auto;
}
.filter-tree__list {
  padding: 0;
  margin: 0;
  list-style: none;
}
.filter-tree__row {
  display: grid;
  grid-template-columns: auto auto minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-2);
  min-height: var(--space-6);
  padding: 0 var(--space-2) 0 calc(var(--space-2) + var(--tree-depth) * var(--space-5));
  border-radius: var(--radius-md);
  font-size: var(--font-size-small);
}
.filter-tree__row:hover {
  background: var(--bg-hover);
}
.filter-tree__row--expanded,
.filter-tree__row--selected {
  background: var(--bg-subtle);
}
.filter-tree__row input {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
  margin: 0;
  accent-color: var(--action-bg);
}
.filter-tree__row label {
  align-self: stretch;
  align-content: center;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  cursor: pointer;
}
.filter-tree__row--parent label {
  font-weight: var(--font-weight-semibold);
}
.filter-tree__row input:disabled ~ label {
  opacity: var(--disabled-opacity);
  cursor: not-allowed;
}
/* Extend the radio label across the row while leaving the radio and disclosure directly operable. */
.filter-tree__row--single {
  position: relative;
}
.filter-tree__row--single label::after {
  position: absolute;
  inset: 0;
  content: '';
}
.filter-tree__row--single :is(input, .filter-tree__disclosure) {
  position: relative;
  z-index: 1;
}
.filter-tree__disclosure,
.filter-tree__spacer {
  width: var(--space-5);
  height: var(--space-6);
}
.filter-tree__disclosure {
  display: flex;
  min-height: 0;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-secondary);
  cursor: pointer;
}
.filter-tree__disclosure svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.filter-tree__chevron--collapsed {
  transform: rotate(-90deg);
}
.filter-tree__count {
  margin-left: auto;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-variant-numeric: tabular-nums;
  text-align: right;
}
.filter-tree__notice,
.filter-tree__empty {
  padding: var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}

@media (pointer: coarse) {
  .filter-tree__row {
    min-height: var(--form-select-height);
  }
  .filter-tree__disclosure,
  .filter-tree__spacer {
    height: var(--form-select-height);
  }
}
</style>

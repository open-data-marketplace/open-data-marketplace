<script setup lang="ts">
import '../shared/editor-form.css';
import type { FilterComparison } from '../../services/generated/filter_comparison';
import type { FilterGroupInput } from '../../services/generated/filter_group_input';
import type { RowFilterPolicyInput } from '../../services/generated/row_filter_policy_input';

// Predicate controls expose catalogue columns and typed values, never editable SQL.
const props = defineProps<{
  expression: FilterComparison | FilterGroupInput;
  parameters: RowFilterPolicyInput['parameters'];
  columns: { id: number; name: string; type: string }[];
  disabled?: boolean;
  depth?: number;
}>();
const emit = defineEmits<{
  change: [value: FilterComparison | FilterGroupInput];
  parameters: [value: RowFilterPolicyInput['parameters']];
}>();
const operators: FilterComparison['op'][] = [
  'eq',
  'ne',
  'gt',
  'gte',
  'lt',
  'lte',
  'in',
  'not_in',
  'is_null',
  'is_not_null',
];

// Business labels describe the comparison without changing the saved policy vocabulary.
const operatorLabels: Record<FilterComparison['op'], string> = {
  eq: 'equals',
  ne: 'does not equal',
  gt: 'is greater than',
  gte: 'is at least',
  lt: 'is less than',
  lte: 'is at most',
  in: 'is one of',
  not_in: 'is not one of',
  is_null: 'has no value',
  is_not_null: 'has a value',
};

function leaf(): FilterComparison {
  // Each comparison receives its own parameter name, even when the same column is used twice.
  return {
    op: 'eq',
    column_asset_id: props.columns[0]?.id ?? 0,
    parameter: `v${crypto.randomUUID().replace(/-/g, '')}`,
  };
}
function changeLeaf(column: number, op: FilterComparison['op']) {
  // Column and operator changes retain only a parameter meaningful to the selected comparison.
  if ('arguments' in props.expression) return;
  emit('change', {
    ...props.expression,
    column_asset_id: column,
    op,
    parameter: ['is_null', 'is_not_null'].includes(op)
      ? null
      : props.expression.parameter || leaf().parameter,
  });
}
function updateChild(index: number, expression: FilterComparison | FilterGroupInput) {
  // Parent ownership keeps nested edits observable and prevents mutating incoming props.
  if (!('arguments' in props.expression)) return;
  const argumentsCopy = [...props.expression.arguments];
  argumentsCopy[index] = expression;
  emit('change', { ...props.expression, arguments: argumentsCopy });
}
function append(group = false) {
  // Explicit nesting expresses precedence without accepting executable expressions.
  if (!('arguments' in props.expression)) return;
  emit('change', {
    ...props.expression,
    arguments: [...props.expression.arguments, group ? { op: 'and', arguments: [leaf()] } : leaf()],
  });
}
function remove(index: number) {
  // A retained group always contains at least one deliberate condition.
  if ('arguments' in props.expression && props.expression.arguments.length > 1)
    emit('change', {
      ...props.expression,
      arguments: props.expression.arguments.filter((_, i) => i !== index),
    });
}
function setValue(text: string) {
  // Numeric and boolean editors create typed parameters; the server validates authoritative source types again.
  if ('arguments' in props.expression || !props.expression.parameter) return;
  const expression = props.expression;
  const type = props.columns.find((column) => column.id === expression.column_asset_id)?.type;
  const convert = (value: string) => {
    if (type === 'integer' || type === 'number') return value.trim() ? Number(value) : value;
    if (type === 'boolean') return value === 'true' ? true : value === 'false' ? false : value;
    return value;
  };
  const value =
    expression.op === 'in' || expression.op === 'not_in'
      ? text.split(',').map((item) => convert(item.trim()))
      : convert(text);
  emit('parameters', { ...props.parameters, [props.expression.parameter]: value });
}
function valueText(): string {
  // Bound values are displayed independently of the generated WHERE expression.
  if ('arguments' in props.expression || !props.expression.parameter) return '';
  const value = props.parameters?.[props.expression.parameter];
  return Array.isArray(value) ? value.join(', ') : String(value ?? '');
}
function booleanValue(): boolean {
  // Boolean source columns use an explicit true/false choice rather than accepting ambiguous text.
  const expression = props.expression;
  return (
    !('arguments' in expression) &&
    !['in', 'not_in'].includes(expression.op) &&
    props.columns.some(
      (column) => column.id === expression.column_asset_id && column.type === 'boolean',
    )
  );
}
function inputType(): string {
  // Native editors follow the source column's reviewed logical type.
  if ('arguments' in props.expression || ['in', 'not_in'].includes(props.expression.op))
    return 'text';
  const expression = props.expression;
  const type = props.columns.find((column) => column.id === expression.column_asset_id)?.type;
  return type === 'integer' || type === 'number'
    ? 'number'
    : type === 'date'
      ? 'date'
      : type === 'timestamp'
        ? 'datetime-local'
        : type === 'time'
          ? 'time'
          : 'text';
}
</script>

<template>
  <fieldset
    class="predicate"
    :class="{ 'predicate--nested': !!depth && 'arguments' in expression }"
    :disabled="disabled"
  >
    <legend :class="{ 'sr-only': !depth || !('arguments' in expression) }">
      {{ 'arguments' in expression ? 'Condition group' : 'Condition' }}
    </legend>
    <template v-if="'arguments' in expression">
      <div class="predicate-group-heading">
        <label class="group-match">
          <span>Keep rows that match</span>
          <select
            class="glossary-form-control"
            :value="expression.op"
            @change="
              emit('change', {
                ...expression,
                op: ($event.target as HTMLSelectElement).value as 'and' | 'or',
              })
            "
          >
            <option value="and">All conditions (AND)</option>
            <option value="or">Any condition (OR)</option>
          </select>
        </label>
        <div v-if="$slots.remove" class="group-remove"><slot name="remove" /></div>
      </div>
      <div class="predicate-children">
        <OwnerPredicateEditor
          v-for="(child, index) in expression.arguments"
          :key="index"
          :expression="child"
          :parameters="parameters"
          :columns="columns"
          :depth="(depth ?? 0) + 1"
          :disabled="disabled"
          @change="updateChild(index, $event)"
          @parameters="emit('parameters', $event)"
        >
          <!-- Each removal remains owned by its immediate group and preserves one condition. -->
          <template #remove>
            <button
              type="button"
              class="button button-secondary"
              :disabled="expression.arguments.length <= 1"
              @click="remove(index)"
            >
              {{ 'arguments' in child ? 'Remove group' : 'Remove condition' }}
            </button>
          </template>
        </OwnerPredicateEditor>
      </div>
      <div class="predicate-actions">
        <button type="button" class="text-link" @click="append()">
          <span aria-hidden="true" /> Add condition
        </button>
        <button v-if="(depth ?? 0) < 5" type="button" class="text-link" @click="append(true)">
          <span aria-hidden="true" /> Add AND/OR group
        </button>
      </div>
    </template>
    <div v-else class="condition-fields">
      <label>
        Column<select
          class="glossary-form-control"
          aria-label="Column"
          :value="expression.column_asset_id"
          @change="changeLeaf(Number(($event.target as HTMLSelectElement).value), expression.op)"
        >
          <option v-for="column in columns" :key="column.id" :value="column.id">
            {{ column.name }} ({{ column.type }})
          </option>
        </select>
      </label>
      <label>
        Operator<select
          class="glossary-form-control"
          aria-label="Operator"
          :value="expression.op"
          @change="
            changeLeaf(
              expression.column_asset_id,
              ($event.target as HTMLSelectElement).value as FilterComparison['op'],
            )
          "
        >
          <option v-for="operator in operators" :key="operator" :value="operator">
            {{ operatorLabels[operator] }}
          </option>
        </select>
      </label>
      <label v-if="!['is_null', 'is_not_null'].includes(expression.op)">
        Value{{ ['in', 'not_in'].includes(expression.op) ? ' (comma separated)' : '' }}
        <select
          v-if="booleanValue()"
          class="glossary-form-control"
          aria-label="Value"
          :value="valueText()"
          @change="setValue(($event.target as HTMLSelectElement).value)"
        >
          <option disabled value="">Choose true or false</option>
          <option value="true">true</option>
          <option value="false">false</option>
        </select>
        <input
          v-else
          class="glossary-form-control"
          aria-label="Value"
          :value="valueText()"
          :type="inputType()"
          step="any"
          placeholder="Enter a value"
          @input="setValue(($event.target as HTMLInputElement).value)"
        />
      </label>
      <div v-if="$slots.remove" class="condition-remove"><slot name="remove" /></div>
    </div>
  </fieldset>
</template>

<style scoped>
/* One condition reads from left to right; nested groups retain their own matching rule. */
.predicate {
  container-type: inline-size;
  display: grid;
  gap: var(--space-2);
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
  font-size: var(--font-size-small);
}
.predicate--nested {
  padding-inline-start: var(--space-3);
  border-inline-start: var(--border-width) solid var(--border-default);
}
.predicate legend {
  margin-block-end: var(--space-2);
  color: var(--fg-secondary);
  font-weight: var(--font-weight-semibold);
}
.predicate-children {
  display: grid;
  gap: var(--space-3);
  min-width: 0;
}
.predicate-group-heading,
.group-match {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2) var(--space-3);
  min-width: 0;
}
.predicate-group-heading {
  justify-content: space-between;
}
.group-match {
  flex: 1 1 auto;
  max-width: calc(var(--table-date-width) * 3);
  font-weight: var(--font-weight-semibold);
}
.group-match select {
  flex: 1 1 var(--table-date-width);
  width: auto;
}
.condition-fields {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(0, 1fr) minmax(0, 2fr) auto;
  align-items: end;
  gap: var(--space-2);
}
.condition-fields label {
  display: grid;
  gap: var(--space-1);
  min-width: 0;
}
.condition-remove {
  grid-column: 4;
}
.predicate .glossary-form-control {
  width: 100%;
  min-width: 0;
  min-height: var(--form-select-height);
  padding: var(--space-1) var(--space-2);
  font-size: var(--font-size-small);
}
.predicate .button {
  min-height: var(--form-select-height);
  padding: var(--space-2);
  font-size: var(--font-size-caption);
}
.predicate-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-5);
}
.predicate-actions .text-link {
  min-height: var(--space-6);
}
/* Decorative markers leave the existing action names unchanged for assistive tools. */
.predicate-actions [aria-hidden='true']::before {
  content: '+';
}
/* Conditions wrap in the same reading order at the editor's actual available width. */
@container (max-width: 48rem) {
  .condition-fields {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .condition-remove {
    grid-column: auto;
  }
}
@container (max-width: 28rem) {
  .condition-fields {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

import { defineComponent, h, ref } from 'vue'
import { enableAutoUnmount, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'
import OwnerPredicateEditor from './OwnerPredicateEditor.vue'
import type { FilterComparison } from '../../services/generated/filter_comparison'
import type { FilterGroupInput } from '../../services/generated/filter_group_input'
import type { RowFilterPolicyInput } from '../../services/generated/row_filter_policy_input'

enableAutoUnmount(afterEach)
type Expression = FilterComparison | FilterGroupInput
const columns = [
  { id: 1, name: 'email_address', type: 'string' },
  { id: 2, name: 'age', type: 'integer' },
  { id: 3, name: 'amount', type: 'number' },
  { id: 4, name: 'active', type: 'boolean' },
  { id: 5, name: 'effective_date', type: 'date' },
  { id: 6, name: 'updated_at', type: 'timestamp' },
  { id: 7, name: 'cutoff_time', type: 'time' },
]
function mountEditor(
  initial: Expression = {
    op: 'and',
    arguments: [{ op: 'eq', column_asset_id: 1, parameter: 'v1' }],
  },
  disabled = false,
  depth = 0,
) {
  // Real parent feedback exercises nested edits and typed values without changing policy semantics.
  const expression = ref<Expression>(structuredClone(initial))
  const parameters = ref<RowFilterPolicyInput['parameters']>({ v1: 'saved' })
  const wrapper = mount(
    defineComponent({
      setup: () => () =>
        h(OwnerPredicateEditor, {
          expression: expression.value,
          parameters: parameters.value,
          columns,
          disabled,
          depth,
          onChange: (value: Expression) => {
            expression.value = value
          },
          onParameters: (value: RowFilterPolicyInput['parameters']) => {
            parameters.value = value
          },
        }),
    }),
  )
  return { wrapper, expression, parameters }
}

describe('Business row filter conditions', () => {
  it('presents all existing operators in plain language without changing their stored values', async () => {
    // Friendly wording is presentation only; null and list operators retain their original controls.
    const { wrapper, expression } = mountEditor()
    const operator = wrapper.get('select[aria-label="Operator"]')
    const expected = [
      ['eq', 'equals'],
      ['ne', 'does not equal'],
      ['gt', 'is greater than'],
      ['gte', 'is at least'],
      ['lt', 'is less than'],
      ['lte', 'is at most'],
      ['in', 'is one of'],
      ['not_in', 'is not one of'],
      ['is_null', 'has no value'],
      ['is_not_null', 'has a value'],
    ]
    expect(
      operator.findAll('option').map((option) => [option.attributes('value'), option.text()]),
    ).toEqual(expected)
    expect(wrapper.text()).not.toContain('Predicate')
    expect(wrapper.get('.group-match').text()).toContain('Keep rows that match')
    for (const [value] of expected) {
      await operator.setValue(value)
      const group = expression.value as FilterGroupInput
      const condition = group.arguments[0] as FilterComparison
      expect(condition.op).toBe(value)
      const nullComparison = ['is_null', 'is_not_null'].includes(value)
      expect(wrapper.find('[aria-label="Value"]').exists()).toBe(!nullComparison)
      if (nullComparison) expect(condition.parameter).toBeNull()
      else expect(condition.parameter).toBeTruthy()
      if (['in', 'not_in'].includes(value)) expect(wrapper.text()).toContain('comma separated')
    }
  })

  it.each([
    { id: 2, inputType: 'number', text: '42', expected: 42 },
    { id: 3, inputType: 'number', text: '2.5', expected: 2.5 },
    { id: 5, inputType: 'date', text: '2026-11-21', expected: '2026-11-21' },
    { id: 6, inputType: 'datetime-local', text: '2026-11-21T10:30', expected: '2026-11-21T10:30' },
    { id: 7, inputType: 'time', text: '10:30', expected: '10:30' },
  ])('retains the typed editor for column $id', async ({ id, inputType, text, expected }) => {
    // Source types still determine native entry controls and the saved parameter type.
    const { wrapper, parameters } = mountEditor()
    await wrapper.get('select[aria-label="Column"]').setValue(String(id))
    const input = wrapper.get('input[aria-label="Value"]')
    expect(input.attributes('type')).toBe(inputType)
    await input.setValue(text)
    expect(parameters.value?.v1).toBe(expected)
  })

  it('retains boolean choices and typed list values from saved filters', async () => {
    // Boolean equality uses explicit choices, while membership continues to accept comma-separated values.
    const { wrapper, parameters } = mountEditor()
    await wrapper.get('select[aria-label="Column"]').setValue('4')
    await wrapper.get('select[aria-label="Value"]').setValue('false')
    expect(parameters.value?.v1).toBe(false)
    await wrapper.get('select[aria-label="Operator"]').setValue('in')
    await wrapper.get('input[aria-label="Value"]').setValue('true, false')
    expect(parameters.value?.v1).toEqual([true, false])
    await wrapper.get('select[aria-label="Column"]').setValue('2')
    await wrapper.get('input[aria-label="Value"]').setValue('1, 2, 3')
    expect(parameters.value?.v1).toEqual([1, 2, 3])
    expect(wrapper.get('input').element.value).toBe('1, 2, 3')
  })

  it('keeps nested AND/OR edits and every removal scoped to the immediate group', async () => {
    // Removing a condition or a group must never empty a retained group or change its parent match rule.
    const { wrapper, expression } = mountEditor()
    const action = (name: string) =>
      wrapper.findAll('button').find((button) => button.text() === name)!
    expect(action('Remove condition').attributes('disabled')).toBeDefined()
    await action('Add condition').trigger('click')
    await action('Add AND/OR group').trigger('click')
    expect(wrapper.find('.predicate--nested').exists()).toBe(true)
    await wrapper.findAll('.group-match select')[1].setValue('or')
    const group = expression.value as FilterGroupInput
    expect(group.op).toBe('and')
    expect((group.arguments[2] as FilterGroupInput).op).toBe('or')
    const nested = wrapper.get('.predicate--nested')
    expect(nested.get('legend').text()).toBe('Condition group')
    expect(
      nested
        .findAll('button')
        .find((button) => button.text() === 'Remove condition')!
        .attributes('disabled'),
    ).toBeDefined()
    await action('Remove condition').trigger('click')
    expect((expression.value as FilterGroupInput).arguments).toHaveLength(2)
    await action('Remove group').trigger('click')
    expect((expression.value as FilterGroupInput).arguments).toHaveLength(1)
    expect(action('Remove condition').attributes('disabled')).toBeDefined()
  })

  it('preserves disabled controls and the existing group depth limit', () => {
    // Read-only reviews cannot change condition structure, and deeply nested filters cannot grow further groups.
    const { wrapper } = mountEditor(undefined, true, 5)
    expect(
      wrapper
        .findAll('input, select, button')
        .every((control) => control.element.matches(':disabled')),
    ).toBe(true)
    expect(wrapper.findAll('button').some((button) => button.text() === 'Add AND/OR group')).toBe(
      false,
    )
  })
})

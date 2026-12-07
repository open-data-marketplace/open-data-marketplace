import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import AssistantComposer from './AssistantComposer.vue'

describe('shared assistant composer', () => {
  it('sends on Enter but not during composition or with Shift', async () => {
    const wrapper = mount(AssistantComposer, {
      props: {
        modelValue: 'Customer coverage',
        label: 'Question',
        placeholder: 'Ask',
        submitting: false,
      },
    })
    const input = wrapper.get('textarea')
    await input.trigger('keydown', { key: 'Enter', isComposing: true })
    await input.trigger('keydown', { key: 'Enter', shiftKey: true })
    expect(wrapper.emitted('send')).toBeUndefined()
    await input.trigger('keydown', { key: 'Enter' })
    expect(wrapper.emitted('send')).toHaveLength(1)
  })

  it('disables empty and pending submissions', async () => {
    const wrapper = mount(AssistantComposer, {
      props: { modelValue: '  ', label: 'Question', placeholder: 'Ask', submitting: false },
    })
    expect(wrapper.get('button').attributes('disabled')).toBeDefined()
    await wrapper.setProps({ modelValue: 'Question', submitting: true })
    expect(wrapper.get('textarea').attributes('disabled')).toBeDefined()
    expect(wrapper.get('button').attributes('disabled')).toBeDefined()
  })
})

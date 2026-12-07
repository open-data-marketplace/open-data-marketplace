import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import EntityIconField from './EntityIconField.vue'
import { DATA_PRODUCT_ICONS, DEFAULT_DATA_PRODUCT_ICON } from '../data_product/dataProductIcons'

describe('EntityIconField', () => {
  it('filters icons and applies a pending choice only after confirmation', async () => {
    const wrapper = mount(EntityIconField, {
      props: {
        modelValue: DEFAULT_DATA_PRODUCT_ICON,
        icons: DATA_PRODUCT_ICONS,
        label: 'data product icon',
        title: 'Choose a data product icon',
        helperText: 'Choose an icon that best represents this data product.',
        defaultIcon: DEFAULT_DATA_PRODUCT_ICON,
      },
      attachTo: document.body,
    })

    await wrapper.get('.entity-icon-field__copy button').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.icon-picker__item')).toHaveLength(32)

    await wrapper.get('#icon-picker-search').setValue('network')
    expect(
      wrapper.findAll('.icon-picker__item').map((item) => item.attributes('aria-label')),
    ).toEqual(['Network', 'Workflow', 'Branch'])
    const networkButton = wrapper.get('[aria-label="Network"]')
    const networkButtonElement = networkButton.element as HTMLButtonElement
    networkButtonElement.focus()
    await networkButton.trigger('keydown', { key: 'ArrowRight' })
    expect(document.activeElement).toBe(wrapper.get('[aria-label="Workflow"]').element)
    await wrapper.get('[aria-label="Branch"]').trigger('click')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    expect(wrapper.get('[aria-label="Branch"]').attributes('aria-pressed')).toBe('true')

    await wrapper.get('.icon-picker__actions .secondary-button').trigger('click')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()

    await wrapper.get('.entity-icon-field__copy button').trigger('click')
    await flushPromises()
    await wrapper.get('#icon-picker-search').setValue('cloud')
    expect(
      wrapper.findAll('.icon-picker__item').map((item) => item.attributes('aria-label')),
    ).toEqual(['Cloud', 'Cloud settings'])
    await wrapper.get('[aria-label="Cloud settings"]').trigger('click')
    await wrapper.get('.icon-picker__actions .save-button').trigger('click')
    expect(wrapper.emitted('update:modelValue')).toEqual([['cloud-settings']])
    wrapper.unmount()
  })
})

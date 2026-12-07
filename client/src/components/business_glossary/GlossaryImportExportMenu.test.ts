import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import Menu from './GlossaryImportExportMenu.vue'

describe('Glossary import/export menu', () => {
  it('preserves taxonomy import and keyboard navigation', async () => {
    // All import actions remain explicit, and closing the menu restores focus to its persistent trigger.
    const wrapper = mount(Menu, { props: { canManage: true }, attachTo: document.body })
    const trigger = wrapper.get('button')
    await trigger.trigger('click')
    const items = wrapper.findAll('[role="menuitem"]')
    expect(items.map((item) => item.text())).toEqual([
      'Import taxonomy',
      'Export glossary to Excel',
      'Import Excel glossary',
    ])
    expect(document.activeElement).toBe(items[0].element)
    await wrapper.get('[role="menu"]').trigger('keydown', { key: 'End' })
    expect(document.activeElement).toBe(items[2].element)
    await wrapper.get('[role="menu"]').trigger('keydown', { key: 'Escape' })
    expect(trigger.attributes('aria-expanded')).toBe('false')
    expect(document.activeElement).toBe(trigger.element)
    await trigger.trigger('click')
    await wrapper.get('[role="menuitem"]').trigger('click')
    expect(wrapper.emitted('taxonomy')).toHaveLength(1)
    wrapper.unmount()
  })
  it('offers only export to readers and disables repeated exports', async () => {
    // Import permissions come from server capabilities, independently of read access to the workbook.
    const wrapper = mount(Menu, { props: { canManage: false } })
    await wrapper.get('button').trigger('click')
    expect(wrapper.findAll('[role="menuitem"]')).toHaveLength(1)
    await wrapper.get('[role="menuitem"]').trigger('click')
    expect(wrapper.emitted('export')).toHaveLength(1)
    await wrapper.setProps({ exporting: true })
    expect(wrapper.get('button').attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })
})

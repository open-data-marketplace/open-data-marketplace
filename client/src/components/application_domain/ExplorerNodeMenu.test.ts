import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'
import ExplorerNodeMenu from './ExplorerNodeMenu.vue'

afterEach(() => {
  document.body.innerHTML = ''
})
describe('explorer node menus', () => {
  it('supports keyboard traversal, Escape, actions and outside-click dismissal', async () => {
    const wrapper = mount(ExplorerNodeMenu, {
      attachTo: document.body,
      props: { label: 'Source actions' },
      slots: {
        default:
          '<button role="menuitem">View</button><button role="menuitem" disabled>Edit</button><button role="menuitem">Reassign</button>',
      },
    })
    const trigger = wrapper.get('[aria-haspopup="menu"]')
    await trigger.trigger('click')
    const items = wrapper.findAll('[role="menuitem"]')
    expect(document.activeElement).toBe(items[0].element)
    await items[0].trigger('keydown', { key: 'ArrowDown' })
    expect(document.activeElement).toBe(items[2].element)
    await items[2].trigger('keydown', { key: 'Home' })
    expect(document.activeElement).toBe(items[0].element)
    await items[0].trigger('keydown', { key: 'End' })
    expect(document.activeElement).toBe(items[2].element)
    await items[2].trigger('keydown', { key: 'Escape' })
    expect(wrapper.find('[role="menu"]').exists()).toBe(false)
    expect(document.activeElement).toBe(trigger.element)
    await trigger.trigger('click')
    await wrapper.get('[role="menuitem"]').trigger('click')
    expect(wrapper.find('[role="menu"]').exists()).toBe(false)
    await trigger.trigger('click')
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[role="menu"]').exists()).toBe(false)
    wrapper.unmount()
  })
})

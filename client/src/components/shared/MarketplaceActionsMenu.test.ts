import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import MarketplaceActionsMenu from './MarketplaceActionsMenu.vue'

describe('Marketplace action menu', () => {
  it('preserves the default Actions trigger and supports an Export trigger without duplicating menu behavior', async () => {
    const wrapper = mount(MarketplaceActionsMenu, {
      props: { label: 'Export formats' },
      slots: {
        label: 'Export',
        icon: '<svg aria-label="Download icon" />',
        default: '<button role="menuitem">DBML (.dbml)</button>',
      },
      attachTo: document.body,
    })
    const trigger = wrapper.get('.actions-trigger')
    expect(trigger.text()).toBe('Export')
    await trigger.trigger('keydown', { key: 'ArrowDown' })
    expect(wrapper.get('[role="menuitem"]').element).toBe(document.activeElement)
    await wrapper.get('[role="menu"]').trigger('keydown', { key: 'Escape' })
    expect(wrapper.find('[role="menu"]').exists()).toBe(false)
    expect(trigger.element).toBe(document.activeElement)
    await trigger.trigger('click')
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[role="menu"]').exists()).toBe(false)
    await wrapper.setProps({ disabled: true })
    expect(trigger.attributes('disabled')).toBeDefined()
    await trigger.trigger('click')
    expect(wrapper.find('[role="menu"]').exists()).toBe(false)
    wrapper.unmount()
    const defaults = mount(MarketplaceActionsMenu, { props: { label: 'Record actions' } })
    expect(defaults.get('.actions-trigger').text()).toBe('Actions')
    defaults.unmount()
  })
})

it.each(['scroll', 'resize'])(
  'dismisses compact row actions on %s and restores the trigger',
  async (event) => {
    // Floating table actions must not remain attached to old viewport coordinates.
    const wrapper = mount(MarketplaceActionsMenu, {
      props: { label: 'Row actions', compact: true },
      slots: {
        default:
          '<button role="menuitem" disabled>Unavailable</button><button role="menuitem">View record</button>',
      },
      attachTo: document.body,
    })
    let top = 0
    const bounds = vi
      .spyOn(wrapper.get('button').element, 'getBoundingClientRect')
      .mockImplementation(() => new DOMRect(0, top, 44, 44))
    await wrapper.get('button').trigger('click')
    wrapper.get('[role="menu"]').element.removeAttribute('popover')
    ;(wrapper.findAll('[role="menuitem"]').slice(-1)[0].element as HTMLButtonElement).focus()
    expect(document.activeElement?.textContent).toBe('View record')
    if (event === 'scroll') {
      // A scroll queued before opening must not immediately hide the newly positioned menu.
      document.dispatchEvent(new Event('scroll'))
      await wrapper.vm.$nextTick()
      expect(wrapper.find('[role="menu"]').exists()).toBe(true)
      top = 20
    }
    ;(event === 'scroll' ? document : window).dispatchEvent(new Event(event))
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[role="menu"]').exists()).toBe(false)
    expect(document.activeElement).toBe(wrapper.get('button').element)
    bounds.mockRestore()
    wrapper.unmount()
  },
)

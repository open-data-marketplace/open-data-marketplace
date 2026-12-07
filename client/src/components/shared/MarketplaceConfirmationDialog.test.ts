import { mount } from '@vue/test-utils'
import { afterEach, expect, it } from 'vitest'
import MarketplaceConfirmationDialog from './MarketplaceConfirmationDialog.vue'

afterEach(() => {
  document.body.innerHTML = ''
})

it.each([false, true])(
  'preserves default decisions with optional workflow actions set to %s',
  async (actions) => {
    // Extra workflow checks belong before confirmation while ordinary dialogs keep their original buttons.
    const wrapper = mount(MarketplaceConfirmationDialog, {
      attachTo: document.body,
      props: {
        open: true,
        title: 'Move assets',
        message: 'Review the move.',
        confirmLabel: 'Move assets',
      },
      slots: actions ? { actions: '<button type="button">Validate</button>' } : {},
      global: { stubs: { teleport: true } },
    })
    expect(wrapper.findAll('button').map((button) => button.text())).toEqual(
      actions ? ['Cancel', 'Validate', 'Move assets'] : ['Cancel', 'Move assets'],
    )
    if (actions) {
      await wrapper.findAll('button')[1].trigger('click')
      expect(wrapper.emitted('decide')).toBeUndefined()
    }
    await wrapper.findAll('button')[0].trigger('click')
    expect(wrapper.emitted('decide')).toEqual([[false]])
    wrapper.unmount()
  },
)

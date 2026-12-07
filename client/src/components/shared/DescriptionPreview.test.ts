import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import DescriptionPreview from './DescriptionPreview.vue'

describe('Asset description previews', () => {
  it('shows short descriptions without truncation and provides an empty state', () => {
    // Short explanations remain readable without a redundant expansion control.
    const wrapper = mount(DescriptionPreview, {
      props: { text: 'CRM organization reference for billing correspondence.' },
    })
    expect(wrapper.text()).toBe('CRM organization reference for billing correspondence.')
    expect(wrapper.find('details').exists()).toBe(false)
    wrapper.unmount()
    const empty = mount(DescriptionPreview)
    expect(empty.text()).toBe('—')
    empty.unmount()
  })

  it('expands complete long content without interpreting HTML-like descriptions', async () => {
    // Presentation never truncates the stored meaning, including unbroken strings and literal markup.
    const text = '<script>not executable</script> ' + 'UnbrokenCustomerReference'.repeat(30)
    const wrapper = mount(DescriptionPreview, { props: { text } })
    expect(wrapper.get('summary').text()).toContain('Read full description')
    expect(wrapper.get('.description-preview__excerpt').text()).toBe(text)
    expect(wrapper.find('script').exists()).toBe(false)
    const details = wrapper.get('details').element as HTMLDetailsElement
    details.open = true
    await wrapper.get('details').trigger('toggle')
    expect(wrapper.get('.description-preview__full').text()).toBe(text)
    expect(wrapper.get('summary').text()).toContain('Show less')
    await wrapper.setProps({ text: 'A different asset' })
    expect(wrapper.find('details').exists()).toBe(false)
    expect(wrapper.text()).toBe('A different asset')
    wrapper.unmount()
  })
})

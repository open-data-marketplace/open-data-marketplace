import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ContractYamlDocument from './ContractYamlDocument.vue'
enableAutoUnmount(afterEach)
const scroll = vi.fn()
beforeEach(() => {
  // Browser layout and motion are checked in Playwright; component tests verify navigation targets.
  vi.stubGlobal('matchMedia', () => ({ matches: false }))
  HTMLElement.prototype.scrollIntoView = scroll
  scroll.mockClear()
})
afterEach(() => vi.unstubAllGlobals())
const shared = Array.from({ length: 30 }, (_, index) => `context: ${index}`).join('\n')
function documentView(mode: 'yaml' | 'changes' = 'changes') {
  return mount(ContractYamlDocument, {
    props: {
      mode,
      text: `name: new\n${shared}\nrule: new\n`,
      baseText: `name: old\n${shared}\nrule: old\n`,
      filename: 'contract.yaml',
      targetLabel: 'Revision 2',
      baseLabel: 'Revision 1',
      comparisonReady: true,
      searchable: true,
      sections: [
        { key: 'general', label: 'General', line: 1 },
        { key: 'policy', label: 'Access policies', line: 32 },
      ],
      baseSections: [
        { key: 'general', label: 'General', line: 1 },
        { key: 'policy', label: 'Access policies', line: 32 },
      ],
    },
  })
}
describe('shared contract document', () => {
  it('shows real counts, markers, token emphasis and expandable unchanged ranges', async () => {
    const wrapper = documentView()
    expect(wrapper.text()).toContain('2 changes')
    expect(wrapper.text()).toContain('+2 additions')
    expect(wrapper.text()).toContain('−2 removals')
    expect(wrapper.findAll('.contract-diff-added')).toHaveLength(2)
    expect(wrapper.findAll('.contract-diff-removed')).toHaveLength(2)
    expect(wrapper.get('.contract-diff-added .contract-diff-marker').text()).toBe('+')
    expect(wrapper.find('.contract-diff-token').exists()).toBe(true)
    await wrapper.get('.contract-fold').trigger('click')
    expect(wrapper.findAll('.contract-diff-unchanged')).toHaveLength(30)
    expect(wrapper.get('.contract-fold').attributes('aria-expanded')).toBe('true')
    await wrapper.get('.contract-fold').trigger('click')
    expect(wrapper.get('.contract-fold').attributes('aria-expanded')).toBe('false')
  })
  it('wraps change navigation and jumps to the first change in a section', async () => {
    const wrapper = documentView()
    await wrapper.get('[aria-label="Next change"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('2 of 2')
    expect(scroll).toHaveBeenCalled()
    await wrapper.get('[aria-label="Next change"]').trigger('click')
    expect(wrapper.text()).toContain('1 of 2')
    await wrapper.findAll('nav button')[1].trigger('click')
    expect(wrapper.text()).toContain('2 of 2')
  })
  it('searches both added and removed visible rows without rendering content as HTML', async () => {
    const wrapper = documentView()
    await wrapper.get('input').setValue('name:')
    expect(wrapper.text()).toContain('2 matching lines')
    expect(wrapper.findAll('.yaml-match')).toHaveLength(2)
    await wrapper.get('input').trigger('keydown.enter')
    expect(scroll).toHaveBeenCalled()
    await wrapper.setProps({ text: 'name: "<script id=unsafe>bad</script>"\n' })
    expect(wrapper.find('script').exists()).toBe(false)
  })
  it('searches the complete YAML beyond the initial rendering window', async () => {
    const wrapper = documentView('yaml')
    await wrapper.setProps({ text: `${'line\n'.repeat(1200)}needle\n` })
    expect(wrapper.findAll('.contract-yaml-line')).toHaveLength(1000)
    await wrapper.get('input').setValue('needle')
    await wrapper.get('input').trigger('keydown.enter')
    await flushPromises()
    expect(wrapper.findAll('.yaml-match')).toHaveLength(1)
  })
  it('explains identical, empty and unavailable comparisons without false statistics', async () => {
    const wrapper = documentView()
    await wrapper.setProps({ baseText: '', text: '' })
    expect(wrapper.text()).toContain('No YAML changes between Revision 1 and Revision 2')
    await wrapper.setProps({ mode: 'yaml' })
    expect(wrapper.text()).toContain('contains empty YAML')
    await wrapper.setProps({ mode: 'changes', comparisonReady: false })
    expect(wrapper.find('.contract-change-summary').exists()).toBe(false)
  })
})

// Historical section metadata may be ambiguous; missing evidence must not look like zero changes.
it('omits counts for ambiguous section anchors', async () => {
  const wrapper = documentView()
  await wrapper.setProps({
    sections: [
      { key: 'a', label: 'Ambiguous section', line: 1 },
      { key: 'b', label: 'Other ambiguous section', line: 1 },
    ],
  })
  const button = wrapper.findAll('nav button').find((item) => item.text() === 'Ambiguous section')!
  expect(button.find('span').exists()).toBe(false)
  expect(button.attributes('aria-label')).toBeUndefined()
})

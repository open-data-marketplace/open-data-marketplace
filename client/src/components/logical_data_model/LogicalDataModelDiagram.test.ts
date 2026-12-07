import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../../services/auth'
import {
  downloadLogicalModelDbml,
  getLogicalDataModelDiagram,
} from '../../services/logicalDataModels'
import LogicalDataModelDiagram from './LogicalDataModelDiagram.vue'
import { diagramFixture } from './logicalDiagramFixtures'

vi.mock('../../services/logicalDataModels', () => ({
  getLogicalDataModelDiagram: vi.fn(),
  downloadLogicalModelDbml: vi.fn(),
}))
const stubs = { LogicalDiagramCanvas: { props: ['graph'], template: '<div data-test="canvas" />' } }
beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(getLogicalDataModelDiagram).mockResolvedValue(diagramFixture())
})
describe('Logical Data Model diagram page', () => {
  it('shows loaded metadata, functional tabs and a DBML-only Export menu with no layout controls', async () => {
    const wrapper = mount(LogicalDataModelDiagram, { props: { modelId: 7 }, global: { stubs } })
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Policy model 7')
    expect(wrapper.text()).toContain('2 entities · 4 attributes')
    const trigger = wrapper.get('.logical-model-diagram__export button')
    expect(trigger.attributes('disabled')).toBeUndefined()
    await trigger.trigger('click')
    expect(wrapper.findAll('[role="menuitem"]').map((item) => item.text())).toEqual([
      'DBML (.dbml)',
    ])
    expect(
      wrapper.get('.logical-model-workspace__tabs [aria-current="page"]').attributes('href'),
    ).toBe('#logical-data-models/7/diagram')
    expect(wrapper.text()).not.toContain('Auto layout')
    expect(wrapper.text()).not.toContain('Attributes tab')
    wrapper.unmount()
  })
  it('uses the diagram scope, blocks duplicate exports and restores state after failure', async () => {
    const fixture = diagramFixture()
    fixture.scope = 'one_hop'
    vi.mocked(getLogicalDataModelDiagram).mockResolvedValue(fixture)
    let reject!: (reason: Error) => void
    vi.mocked(downloadLogicalModelDbml).mockReturnValueOnce(
      new Promise((_, fail) => {
        reject = fail
      }),
    )
    const wrapper = mount(LogicalDataModelDiagram, { props: { modelId: 7 }, global: { stubs } })
    await flushPromises()
    await wrapper.get('.logical-model-diagram__export button').trigger('click')
    await wrapper.get('[role="menuitem"]').trigger('click')
    expect(downloadLogicalModelDbml).toHaveBeenCalledWith(7, true, expect.any(AbortSignal))
    expect(
      wrapper.get('.logical-model-diagram__export button').attributes('disabled'),
    ).toBeDefined()
    expect(wrapper.text()).toContain('Preparing DBML download')
    await wrapper.get('.logical-model-diagram__export button').trigger('click')
    expect(downloadLogicalModelDbml).toHaveBeenCalledTimes(1)
    reject(new Error('Export size exceeded.'))
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Export size exceeded.')
    expect(
      wrapper.get('.logical-model-diagram__export button').attributes('disabled'),
    ).toBeUndefined()
    wrapper.unmount()
  })
  it('aborts downloads when the selected model changes or the page unmounts', async () => {
    let resolve!: () => void
    vi.mocked(downloadLogicalModelDbml).mockReturnValueOnce(
      new Promise<void>((done) => {
        resolve = done
      }),
    )
    const wrapper = mount(LogicalDataModelDiagram, { props: { modelId: 7 }, global: { stubs } })
    await flushPromises()
    await wrapper.get('.logical-model-diagram__export button').trigger('click')
    await wrapper.get('[role="menuitem"]').trigger('click')
    const signal = vi.mocked(downloadLogicalModelDbml).mock.calls[0][2]
    await wrapper.setProps({ modelId: 8 })
    await flushPromises()
    expect(signal.aborted).toBe(true)
    resolve()
    await flushPromises()
    await wrapper.get('.logical-model-diagram__export button').trigger('click')
    vi.mocked(downloadLogicalModelDbml).mockReturnValueOnce(new Promise<void>(() => {}))
    await wrapper.get('[role="menuitem"]').trigger('click')
    const nextSignal = vi.mocked(downloadLogicalModelDbml).mock.calls[1][2]
    wrapper.unmount()
    expect(nextSignal.aborted).toBe(true)
  })
  it('aborts stale requests and does not let earlier models replace the current graph', async () => {
    let resolveOld!: (value: ReturnType<typeof diagramFixture>) => void
    vi.mocked(getLogicalDataModelDiagram).mockReturnValueOnce(
      new Promise((resolve) => {
        resolveOld = resolve
      }),
    )
    const wrapper = mount(LogicalDataModelDiagram, { props: { modelId: 7 }, global: { stubs } })
    const oldSignal = vi.mocked(getLogicalDataModelDiagram).mock.calls[0][2]
    vi.mocked(getLogicalDataModelDiagram).mockResolvedValue(diagramFixture(8))
    await wrapper.setProps({ modelId: 8 })
    await flushPromises()
    expect(oldSignal?.aborted).toBe(true)
    resolveOld(diagramFixture(7))
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Policy model 8')
    wrapper.unmount()
  })
  it.each([
    [401, 'Sign in'],
    [403, 'permission'],
    [404, 'not available'],
    [413, 'supported diagram size'],
    [500, 'could not be loaded'],
  ])('shows a controlled %s error and offers Retry', async (status, text) => {
    vi.mocked(getLogicalDataModelDiagram).mockRejectedValue(new ApiError('Request failed', status))
    const wrapper = mount(LogicalDataModelDiagram, { props: { modelId: 7 }, global: { stubs } })
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain(text)
    expect(wrapper.find('[data-test="canvas"]').exists()).toBe(false)
    vi.mocked(getLogicalDataModelDiagram).mockResolvedValue(diagramFixture())
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Policy model 7')
    wrapper.unmount()
  })
  it('surfaces incomplete content and empty models without mock cards', async () => {
    const fixture = diagramFixture()
    fixture.nodes = []
    fixture.edges = []
    fixture.completeness = {
      is_complete: false,
      scope: 'model',
      warnings: [{ code: 'hidden_endpoint', message: 'Some content is not published.' }],
    }
    vi.mocked(getLogicalDataModelDiagram).mockResolvedValue(fixture)
    const wrapper = mount(LogicalDataModelDiagram, { props: { modelId: 7 }, global: { stubs } })
    await flushPromises()
    expect(wrapper.text()).toContain('This diagram is incomplete')
    expect(wrapper.text()).toContain('no published entities')
    expect(wrapper.find('[data-test="canvas"]').exists()).toBe(false)
    wrapper.unmount()
  })
})

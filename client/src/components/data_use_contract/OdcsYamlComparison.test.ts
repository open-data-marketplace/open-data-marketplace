import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import OdcsYamlDialog from './OdcsYamlDialog.vue'
import { readRevision, revisionHistory } from '../../services/ducRevisions'
import { downloadYaml } from '../../services/odcsPresentation'
import { ApiError } from '../../services/auth'
import { snapshot } from '../../test/fixtures/ducRevision'
vi.mock('../../services/ducRevisions', () => ({ readRevision: vi.fn(), revisionHistory: vi.fn() }))
vi.mock('../../services/odcsPresentation', async (original) => ({
  ...(await original<object>()),
  downloadYaml: vi.fn(),
}))
enableAutoUnmount(afterEach)
const first = { ...snapshot(), odcs_yaml: 'name: old\nschema:\n  value: old\n', is_current: false }
const second = {
  ...first,
  id: 2,
  revision_number: 2,
  parent_revision_id: 1,
  is_current: true,
  odcs_yaml: '# Target formatting\r\nname: new\r\nschema:\r\n  value: new\r\n',
}
const clipboard = vi.fn()
function viewer() {
  // The dialog shell's real keyboard and focus lifecycle is exercised in the browser suite.
  return mount(OdcsYamlDialog, {
    props: { open: true, contractId: 42, revisionId: 2, revisions: [second, first] },
    global: {
      stubs: {
        Teleport: true,
        MarketplaceDialog: {
          template:
            '<section><slot name="heading" title-id="duc-heading"/><slot/><slot name="footer"/></section>',
        },
      },
    },
  })
}
beforeEach(() => {
  vi.resetAllMocks()
  vi.stubGlobal('matchMedia', () => ({ matches: false }))
  HTMLElement.prototype.scrollIntoView = vi.fn()
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: { writeText: clipboard },
  })
  clipboard.mockResolvedValue(undefined)
  vi.mocked(readRevision).mockImplementation(async (_, id) => (id === 2 ? second : first))
  vi.mocked(revisionHistory).mockResolvedValue({
    items: [second, first],
    total: 2,
    offset: 0,
    limit: 25,
  })
})
afterEach(() => vi.unstubAllGlobals())
describe('DUC modal revision comparison', () => {
  it('keeps comparison in the modal, uses the persisted parent and exports the exact target', async () => {
    const wrapper = viewer()
    await flushPromises()
    expect(wrapper.get('.contract-modes button').attributes('aria-pressed')).toBe('true')
    await wrapper.get('.contract-modes button:nth-child(2)').trigger('click')
    await flushPromises()
    expect(readRevision).toHaveBeenCalledWith(42, 1)
    expect(wrapper.get('[aria-label="Base revision"]').element).toHaveProperty('value', '1')
    expect(wrapper.find('.contract-diff-added').exists()).toBe(true)
    expect(wrapper.emitted('close')).toBeUndefined()
    expect(wrapper.emitted('compare')).toBeUndefined()
    await wrapper.get('.contract-viewer-tools button').trigger('click')
    expect(clipboard).toHaveBeenCalledWith(second.odcs_yaml)
    await wrapper.get('.contract-viewer-tools button:nth-child(2)').trigger('click')
    expect(downloadYaml).toHaveBeenCalledWith(second.odcs_yaml, 'DUC-0042-R2.yaml')
    await wrapper.get('.contract-modes button').trigger('click')
    expect(wrapper.get('[aria-label="YAML revision"]').element).toHaveProperty('value', '2')
    expect(readRevision).toHaveBeenCalledTimes(2)
    expect(wrapper.text()).toContain('Valid')
  })
  it('handles identical content and no predecessor explicitly', async () => {
    vi.mocked(readRevision)
      .mockResolvedValueOnce(second)
      .mockResolvedValueOnce({ ...first, odcs_yaml: second.odcs_yaml })
    const wrapper = viewer()
    await flushPromises()
    await wrapper.get('.contract-modes button:nth-child(2)').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('No YAML changes between Revision 1 and Revision 2')
    await wrapper.get('[aria-label="Target revision"]').setValue(1)
    await flushPromises()
    expect(wrapper.text()).toContain('No earlier persisted revision')
    expect(wrapper.find('.contract-change-summary').exists()).toBe(false)
  })
  it.each([403, 404])('separates base %s errors from target exports', async (status) => {
    vi.mocked(readRevision)
      .mockResolvedValueOnce(second)
      .mockRejectedValueOnce(new ApiError('Unavailable', status))
    const wrapper = viewer()
    await flushPromises()
    await wrapper.get('.contract-modes button:nth-child(2)').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain(
      status === 403 ? 'permission to read the base revision' : 'Unable to load the base revision',
    )
    expect(wrapper.get('.contract-viewer-tools button').attributes('disabled')).toBeUndefined()
  })
  it('keeps target loading independent from history and missing base YAML', async () => {
    vi.mocked(revisionHistory).mockRejectedValueOnce(new Error('offline'))
    vi.mocked(readRevision)
      .mockResolvedValueOnce(second)
      .mockResolvedValueOnce({ ...first, odcs_yaml: null })
    const wrapper = viewer()
    await flushPromises()
    expect(wrapper.text()).toContain('Revision history could not be loaded')
    expect(wrapper.get('.contract-editor').text()).toContain('name: new')
    await wrapper.get('.contract-modes button:nth-child(2)').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Stored ODCS YAML is unavailable for the base revision')
  })
  it('shows target permission errors and accepts an empty persisted artifact', async () => {
    vi.mocked(readRevision).mockRejectedValueOnce(new ApiError('Forbidden', 403))
    const wrapper = viewer()
    await flushPromises()
    expect(wrapper.text()).toContain('permission to read the target revision')
    vi.mocked(readRevision).mockResolvedValueOnce({ ...second, odcs_yaml: '' })
    await wrapper.get('.contract-viewer-message .text-link').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('contains empty YAML')
    expect(wrapper.get('.contract-viewer-tools button').attributes('disabled')).toBeUndefined()
  })
  it('ignores stale requests after rapid target and mode switches, and resets on reopening', async () => {
    let finish!: (value: typeof first) => void
    vi.mocked(readRevision)
      .mockResolvedValueOnce(second)
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            finish = resolve
          }),
      )
    const wrapper = viewer()
    await flushPromises()
    await wrapper.get('[aria-label="YAML revision"]').setValue(1)
    await wrapper.get('[aria-label="YAML revision"]').setValue(2)
    await wrapper.get('.contract-modes button:nth-child(2)').trigger('click')
    await wrapper.get('.contract-modes button').trigger('click')
    finish(first)
    await flushPromises()
    expect(wrapper.get('.contract-editor').text()).toContain('name: new')
    await wrapper.setProps({ open: false })
    await wrapper.setProps({ open: true })
    await flushPromises()
    expect(wrapper.get('.contract-modes button').attributes('aria-pressed')).toBe('true')
  })
})

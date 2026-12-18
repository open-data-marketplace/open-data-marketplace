import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DataProductYamlDialog from './DataProductYamlDialog.vue'
import {
  currentSummary,
  publicationDetails,
  publicationProduct,
  yamlReceipt,
} from './publicationFixtures'
import { getPublicationYaml, getReleaseSummaries } from '../../services/dataProductPublications'
import { ApiError } from '../../services/auth'
import { downloadYaml } from '../../services/odcsPresentation'

vi.mock('../../services/dataProductPublications', () => ({
  getPublicationYaml: vi.fn(),
  getReleaseSummaries: vi.fn(),
}))
vi.mock('../../services/odcsPresentation', () => ({ downloadYaml: vi.fn() }))

const original = '# Preserve this comment\r\nname: "<script id=unsafe>alert(1)</script>"\r\n\r\n'
const historical = '# Historical formatting\nname: Old\n'
const writeText = vi.fn()
function viewer() {
  return mount(DataProductYamlDialog, {
    props: { product: publicationProduct, details: publicationDetails },
    global: {
      stubs: {
        Teleport: true,
        MarketplaceDialog: {
          template:
            '<section><slot name="heading" title-id="contract-heading" /><slot /><slot name="footer" /></section>',
        },
      },
    },
  })
}
beforeEach(() => {
  vi.clearAllMocks()
  vi.stubGlobal('matchMedia', () => ({ matches: false }))
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
  writeText.mockResolvedValue(undefined)
  vi.mocked(getPublicationYaml).mockImplementation(async (_, version) =>
    yamlReceipt(version, version === '1.1.0' ? original : historical),
  )
  vi.mocked(getReleaseSummaries).mockResolvedValue({
    items: [currentSummary, { ...currentSummary, id: 11, version: '1.0.0' }],
    total: 2,
    offset: 0,
    limit: 20,
  })
})
afterEach(() => {
  vi.unstubAllGlobals()
})

describe('immutable Data Product YAML viewer', () => {
  it('copies and downloads exact selected text, preserving comments, CRLF and trailing whitespace', async () => {
    const wrapper = viewer()
    try {
      await flushPromises()
      expect(wrapper.find('script#unsafe').exists()).toBe(false)
      expect(wrapper.get('.product-contract-editor').text()).toContain('<script id=unsafe>')
      await wrapper.get('.contract-viewer-tools button').trigger('click')
      expect(writeText).toHaveBeenLastCalledWith(original)
      await wrapper.get('.contract-viewer-tools button:nth-child(2)').trigger('click')
      expect(downloadYaml).toHaveBeenLastCalledWith(
        original,
        'application-platform-portfolio-v1.1.0.yaml',
      )
      await wrapper.get('#publication-release-selector').setValue('1.0.0')
      await flushPromises()
      await wrapper.get('.contract-viewer-tools button').trigger('click')
      expect(writeText).toHaveBeenLastCalledWith(historical)
      expect(publicationDetails.current_release?.version).toBe('1.1.0')
      expect(wrapper.text()).toContain('Historical')
    } finally {
      wrapper.unmount()
    }
  })

  it('does not paint unknown or initial recorded evidence as passed', async () => {
    const wrapper = viewer()
    try {
      await flushPromises()
      expect(wrapper.findAll('[data-check-status="passed"]')).toHaveLength(0)
      expect(wrapper.findAll('[data-check-status="unknown"]')).toHaveLength(3)
      expect(wrapper.text()).toContain('Checks at publication')
      expect(wrapper.text()).toContain('Initial release')
      expect(wrapper.text()).toContain('Live catalog drift: not checked')
      const line = wrapper.get<HTMLElement>('[data-line="1"]').element
      line.scrollIntoView = vi.fn()
      await wrapper.get('.contract-document-sidebar nav button').trigger('click')
      expect(line.scrollIntoView).toHaveBeenCalled()
    } finally {
      wrapper.unmount()
    }
  })

  it('clears old text during a release request and ignores its late response after another selection', async () => {
    let resolveOlder: ((value: ReturnType<typeof yamlReceipt>) => void) | undefined
    const older = new Promise<ReturnType<typeof yamlReceipt>>((resolve) => {
      resolveOlder = resolve
    })
    vi.mocked(getPublicationYaml)
      .mockResolvedValueOnce(yamlReceipt('1.1.0', original))
      .mockReturnValueOnce(older)
      .mockResolvedValueOnce(yamlReceipt('1.1.0', original))
    const wrapper = viewer()
    try {
      await flushPromises()
      await wrapper.get('#publication-release-selector').setValue('1.0.0')
      expect(wrapper.find('.product-contract-editor').exists()).toBe(false)
      expect(wrapper.get('.contract-viewer-tools button').attributes('disabled')).toBeDefined()
      await wrapper.get('#publication-release-selector').setValue('1.1.0')
      await flushPromises()
      if (!resolveOlder) throw new Error('Deferred receipt was not initialized')
      resolveOlder(yamlReceipt('1.0.0', historical))
      await flushPromises()
      expect(wrapper.get('.product-contract-editor').text()).not.toContain('Historical formatting')
      await wrapper.get('.contract-viewer-tools button').trigger('click')
      expect(writeText).toHaveBeenLastCalledWith(original)
    } finally {
      wrapper.unmount()
    }
  })

  it('shows missing declarations and explicit clipboard failure without a success-shaped fallback', async () => {
    const receipt = yamlReceipt('1.1.0', original)
    vi.mocked(getPublicationYaml).mockResolvedValueOnce({
      ...receipt,
      yaml_text: null,
      unavailable_reason: 'No submitted declaration was retained.',
    })
    const missing = viewer()
    try {
      await flushPromises()
      expect(missing.text()).toContain('No submitted declaration was retained.')
      expect(missing.get('.contract-viewer-tools button').attributes('disabled')).toBeDefined()
    } finally {
      missing.unmount()
    }
    writeText.mockRejectedValueOnce(new Error('Clipboard denied'))
    const wrapper = viewer()
    try {
      await flushPromises()
      await wrapper.get('.contract-viewer-tools button').trigger('click')
      await flushPromises()
      expect(wrapper.get('[role="status"]').text()).toContain('Clipboard access failed')
    } finally {
      wrapper.unmount()
    }
  })
})

describe('Data Product contract release changes', () => {
  it('defaults to YAML, resolves the previous published release and exports only the target', async () => {
    // Entering Changes fetches just the base; mode switches keep the same target response.
    HTMLElement.prototype.scrollIntoView = vi.fn()
    const wrapper = viewer()
    try {
      await flushPromises()
      expect(wrapper.get('.contract-modes button').attributes('aria-pressed')).toBe('true')
      await wrapper.get('.contract-modes button:nth-child(2)').trigger('click')
      await flushPromises()
      expect(wrapper.get('#publication-base-selector').element).toHaveProperty('value', '1.0.0')
      expect(getPublicationYaml).toHaveBeenCalledWith(30, '1.0.0')
      expect(getPublicationYaml).toHaveBeenCalledTimes(2)
      expect(wrapper.find('.contract-diff-added').exists()).toBe(true)
      await wrapper.get('.contract-viewer-tools button').trigger('click')
      expect(writeText).toHaveBeenLastCalledWith(original)
      await wrapper.get('.contract-viewer-tools button:nth-child(2)').trigger('click')
      expect(downloadYaml).toHaveBeenLastCalledWith(
        original,
        'application-platform-portfolio-v1.1.0.yaml',
      )
      await wrapper.get('.contract-modes button').trigger('click')
      expect(wrapper.get('#publication-release-selector').element).toHaveProperty('value', '1.1.0')
      expect(getPublicationYaml).toHaveBeenCalledTimes(2)
    } finally {
      wrapper.unmount()
    }
  })
  it('loads only enough ordered history to find a target outside the first page and its predecessor', async () => {
    // Neither a partial page nor a duplicated boundary can supply a false predecessor.
    HTMLElement.prototype.scrollIntoView = vi.fn()
    const summary = (version: string, id: number) => ({ ...currentSummary, version, id })
    vi.mocked(getReleaseSummaries).mockReset()
    vi.mocked(getReleaseSummaries)
      .mockResolvedValueOnce({ items: [summary('1.3.0', 15)], total: 4, offset: 0, limit: 1 })
      .mockResolvedValueOnce({
        items: [summary('1.2.0', 14), currentSummary],
        total: 4,
        offset: 1,
        limit: 2,
      })
      .mockResolvedValueOnce({ items: [summary('1.0.0', 11)], total: 4, offset: 3, limit: 1 })
    const wrapper = viewer()
    try {
      await flushPromises()
      await wrapper.get('.contract-modes button:nth-child(2)').trigger('click')
      await flushPromises()
      expect(getReleaseSummaries).toHaveBeenNthCalledWith(2, 30, 1)
      expect(getReleaseSummaries).toHaveBeenNthCalledWith(3, 30, 3)
      expect(wrapper.get('#publication-base-selector').element).toHaveProperty('value', '1.0.0')
      expect(getPublicationYaml).toHaveBeenCalledTimes(2)
    } finally {
      wrapper.unmount()
    }
  })
  it('explains a single release without showing zero-change statistics', async () => {
    vi.mocked(getReleaseSummaries).mockResolvedValue({
      items: [currentSummary],
      total: 1,
      offset: 0,
      limit: 20,
    })
    const wrapper = viewer()
    try {
      await flushPromises()
      await wrapper.get('.contract-modes button:nth-child(2)').trigger('click')
      await flushPromises()
      expect(wrapper.text()).toContain('No earlier published release')
      expect(wrapper.find('.contract-change-summary').exists()).toBe(false)
    } finally {
      wrapper.unmount()
    }
  })
  it('keeps the target export available when base access is denied', async () => {
    vi.mocked(getPublicationYaml).mockImplementation(async (_, version) => {
      if (version === '1.0.0') throw new ApiError('Forbidden', 403)
      return yamlReceipt(version, original)
    })
    const wrapper = viewer()
    try {
      await flushPromises()
      await wrapper.get('.contract-modes button:nth-child(2)').trigger('click')
      await flushPromises()
      expect(wrapper.text()).toContain('permission to read the base release')
      expect(wrapper.get('.contract-viewer-tools button').attributes('disabled')).toBeUndefined()
    } finally {
      wrapper.unmount()
    }
  })
  it('handles a missing target, history failure and unavailable base independently', async () => {
    vi.mocked(getPublicationYaml).mockRejectedValueOnce(new ApiError('Forbidden', 403))
    vi.mocked(getReleaseSummaries).mockRejectedValueOnce(new Error('offline'))
    const denied = viewer()
    await flushPromises()
    expect(denied.text()).toContain('permission to read this release')
    expect(denied.text()).toContain('Published release choices could not be loaded')
    denied.unmount()
    vi.mocked(getPublicationYaml).mockImplementation(async (_, version) => ({
      ...yamlReceipt(version, original),
      yaml_text: version === '1.0.0' ? null : original,
    }))
    const wrapper = viewer()
    try {
      await flushPromises()
      await wrapper.get('.contract-modes button:nth-child(2)').trigger('click')
      await flushPromises()
      expect(wrapper.text()).toContain('No declaration was retained for the base release')
    } finally {
      wrapper.unmount()
    }
  })
  it('ignores a late base response after leaving comparison', async () => {
    let finish!: (value: ReturnType<typeof yamlReceipt>) => void
    vi.mocked(getPublicationYaml).mockImplementation(async (_, version) =>
      version === '1.0.0'
        ? new Promise((resolve) => {
            finish = resolve
          })
        : yamlReceipt(version, original),
    )
    const wrapper = viewer()
    try {
      await flushPromises()
      await wrapper.get('.contract-modes button:nth-child(2)').trigger('click')
      await flushPromises()
      await wrapper.get('.contract-modes button').trigger('click')
      finish(yamlReceipt('1.0.0', 'late: true'))
      await flushPromises()
      expect(wrapper.get('.product-contract-editor').text()).not.toContain('late: true')
    } finally {
      wrapper.unmount()
    }
  })
})

it('does not let delayed predecessor history overwrite an explicit base choice', async () => {
  // A reader may intentionally compare backwards before older history has finished loading.
  HTMLElement.prototype.scrollIntoView = vi.fn()
  let finish!: (page: Awaited<ReturnType<typeof getReleaseSummaries>>) => void
  vi.mocked(getReleaseSummaries).mockReset()
  vi.mocked(getReleaseSummaries)
    .mockResolvedValueOnce({
      items: [{ ...currentSummary, id: 15, version: '1.3.0' }],
      total: 3,
      offset: 0,
      limit: 1,
    })
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve
        }),
    )
  const wrapper = viewer()
  try {
    await flushPromises()
    await wrapper.get('.contract-modes button:nth-child(2)').trigger('click')
    await flushPromises()
    await wrapper.get('#publication-base-selector').setValue('1.3.0')
    await flushPromises()
    finish({
      items: [currentSummary, { ...currentSummary, id: 11, version: '1.0.0' }],
      total: 3,
      offset: 1,
      limit: 20,
    })
    await flushPromises()
    expect(wrapper.get('#publication-base-selector').element).toHaveProperty('value', '1.3.0')
    expect(getPublicationYaml).not.toHaveBeenCalledWith(30, '1.0.0')
  } finally {
    wrapper.unmount()
  }
})

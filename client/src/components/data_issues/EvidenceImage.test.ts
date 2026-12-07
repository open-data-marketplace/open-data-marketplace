import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import EvidenceImage from './EvidenceImage.vue'
import EvidenceImageViewer from './EvidenceImageViewer.vue'
import { getIssueEvidenceFile } from '../../services/dataIssues'

vi.mock('../../services/dataIssues', () => ({ getIssueEvidenceFile: vi.fn() }))
enableAutoUnmount(afterEach)
const createUrl = vi.fn(() => 'blob:evidence')
const revokeUrl = vi.fn()
beforeEach(() => {
  // Browser-managed URLs keep private images out of public catalogue routes.
  vi.clearAllMocks()
  vi.stubGlobal(
    'URL',
    Object.assign(URL, { createObjectURL: createUrl, revokeObjectURL: revokeUrl }),
  )
})

describe('image evidence', () => {
  it('previews a selected file locally and releases it when removed', async () => {
    // Reviewing a selection must never upload a draft or request stored evidence.
    const wrapper = mount(EvidenceImage, {
      props: { filename: 'proof.png', file: new File(['image'], 'proof.png') },
    })
    await flushPromises()
    expect(wrapper.get('img').attributes('src')).toBe('blob:evidence')
    expect(getIssueEvidenceFile).not.toHaveBeenCalled()
    wrapper.unmount()
    expect(revokeUrl).toHaveBeenCalledWith('blob:evidence')
  })

  it('loads retained evidence through authenticated issue access and opens the viewer', async () => {
    vi.mocked(getIssueEvidenceFile).mockResolvedValue(new Blob(['image']))
    const wrapper = mount(EvidenceImage, {
      props: { filename: 'proof.jpg', issueId: 7, evidenceId: 12 },
      global: { stubs: { EvidenceImageViewer: true } },
    })
    await flushPromises()
    expect(getIssueEvidenceFile).toHaveBeenCalledWith(7, 12)
    await wrapper.get('button').trigger('click')
    expect(wrapper.findComponent(EvidenceImageViewer).exists()).toBe(true)
  })

  it('does not fetch documents and reports unavailable image evidence without a broken image', async () => {
    const document = mount(EvidenceImage, {
      props: { filename: 'proof.pdf', issueId: 7, evidenceId: 12 },
    })
    expect(document.find('button').exists()).toBe(false)
    expect(getIssueEvidenceFile).not.toHaveBeenCalled()
    vi.mocked(getIssueEvidenceFile).mockRejectedValue(new Error('Forbidden'))
    const image = mount(EvidenceImage, {
      props: { filename: 'proof.png', issueId: 7, evidenceId: 12 },
    })
    await flushPromises()
    expect(image.text()).toContain('Image preview unavailable')
    expect(image.find('img').exists()).toBe(false)
  })

  it('ignores a stored image that finishes loading after navigating away', async () => {
    // A late response must not create an orphaned private object URL.
    let resolve!: (value: Blob) => void
    vi.mocked(getIssueEvidenceFile).mockReturnValue(
      new Promise((done) => {
        resolve = done
      }),
    )
    const wrapper = mount(EvidenceImage, {
      props: { filename: 'proof.png', issueId: 7, evidenceId: 12 },
    })
    wrapper.unmount()
    resolve(new Blob(['late']))
    await flushPromises()
    expect(createUrl).not.toHaveBeenCalled()
  })
})

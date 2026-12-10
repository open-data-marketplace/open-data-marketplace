import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../../services/auth'
import * as api from '../../services/businessReferences'
import type { BusinessTerm } from '../../services/businessTerms'
import VirtualReferenceDialog from './VirtualReferenceDialog.vue'

vi.mock('../../services/businessReferences', () => ({
  getReferenceTargets: vi.fn(),
  createBusinessReference: vi.fn(),
  getCollectionReferenceTargets: vi.fn(),
  importCollectionReferences: vi.fn(),
}))
enableAutoUnmount(afterEach)

const term: BusinessTerm = {
  id: 358,
  glossary_id: 20,
  kind: 'business_attribute',
  name: 'Personal ID',
  definition: 'Authoritative definition',
  business_term_owner_id: 1,
  parent_id: null,
  parent: null,
  archived: false,
  status: 'published',
  current: true,
  version: 1,
  published_revision_id: 80,
  working_revision_id: null,
  row_version: 1,
  created_at: '2026-01-01',
  updated_at: '2026-01-01',
}
const glossary = {
  id: 20,
  name: 'AMLR',
  description: '',
  domain_id: 10,
  glossary_owner_id: 1,
  status: 'public' as const,
  allow_incoming_cross_glossary_relationships: false,
  allow_outgoing_cross_glossary_relationships: false,
}
const insurance: api.BusinessReferenceTarget = {
  id: 21,
  name: 'Insurance',
  domain_id: 10,
  domain_name: 'Finance',
  owner_id: 1,
  owner_name: 'Alice Example',
  visibility: 'public',
}
const life = { ...insurance, id: 22, name: 'Life', visibility: 'private' as const }
const reference = { ...term, id: 400, glossary_id: 21, is_imported: true }
const render = () =>
  mount(VirtualReferenceDialog, {
    props: { term, glossary, domainName: 'Finance' },
    attachTo: document.body,
  })

beforeEach(() => {
  vi.resetAllMocks()
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value() {
      this.setAttribute('open', '')
    },
  })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    value() {
      this.removeAttribute('open')
    },
  })
  vi.mocked(api.getReferenceTargets).mockResolvedValue({ items: [insurance, life], total: 2 })
  vi.mocked(api.createBusinessReference).mockResolvedValue(reference)
  vi.mocked(api.getCollectionReferenceTargets).mockResolvedValue({
    items: [insurance, life],
    total: 2,
  })
  vi.mocked(api.importCollectionReferences).mockResolvedValue({
    created_count: 54,
    skipped_count: 0,
  })
})
afterEach(() => vi.useRealTimers())

describe('Virtual reference dialog', () => {
  it.each(['business_object', 'business_attribute', undefined] as const)(
    'uses Collection wording for kind %s and bulk imports',
    async (kind) => {
      // References use Collection vocabulary in visible copy and accessible destination controls.
      const wrapper = mount(VirtualReferenceDialog, {
        props: { glossary, term: kind ? { ...term, kind } : undefined },
        attachTo: document.body,
      })
      await flushPromises()
      expect(wrapper.get('h3').text()).toBe('Select target Collection')
      expect(wrapper.text()).not.toMatch(/\bglossar(?:y|ies)\b/i)
      expect(wrapper.get('input[type="search"]').attributes('placeholder')).toBe(
        'Search Collections by name...',
      )
      expect(wrapper.get('caption').text()).toBe(
        'Eligible target Collections. Select one Collection.',
      )
    },
  )
  it('imports the entire Collection with the existing dialog and a single atomic request', async () => {
    const wrapper = mount(VirtualReferenceDialog, {
      props: { glossary, domainName: 'Finance' },
      attachTo: document.body,
    })
    await flushPromises()
    expect(wrapper.get('h2').text()).toBe('Import as virtual references')
    expect(wrapper.text()).toContain('All Objects & Attributes')
    expect(wrapper.text()).toContain(
      'Existing references and their local definitions are preserved',
    )
    expect(api.getCollectionReferenceTargets).toHaveBeenCalledExactlyOnceWith(
      20,
      '',
      0,
      expect.any(AbortSignal),
    )
    await wrapper.get('input[aria-label="Select Insurance"]').setValue(true)
    await wrapper.get('.virtual-reference-import').trigger('click')
    await flushPromises()
    expect(api.importCollectionReferences).toHaveBeenCalledExactlyOnceWith(20, 21)
    expect(api.createBusinessReference).not.toHaveBeenCalled()
    expect(wrapper.emitted('collectionImported')).toEqual([
      [{ created_count: 54, skipped_count: 0 }, insurance],
    ])
    expect(wrapper.emitted('created')).toBeUndefined()
  })

  it('retains the dialog and refreshes Collection targets when a bulk import is rejected', async () => {
    vi.mocked(api.importCollectionReferences).mockRejectedValueOnce(
      new ApiError('Source changed', 409),
    )
    const wrapper = mount(VirtualReferenceDialog, { props: { glossary }, attachTo: document.body })
    await flushPromises()
    await wrapper.get('input[type="radio"]').setValue(true)
    await wrapper.get('.virtual-reference-import').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('Source changed')
    expect(api.getCollectionReferenceTargets).toHaveBeenCalledTimes(2)
    expect(wrapper.findAll('input:checked')).toHaveLength(0)
    expect(wrapper.emitted('collectionImported')).toBeUndefined()
    expect(wrapper.emitted('close')).toBeUndefined()
  })

  it('closes on Escape even when the native search field contains text', async () => {
    const wrapper = render()
    await flushPromises()
    await wrapper.get('input[type="search"]').setValue('Credit')
    await wrapper.get('input[type="search"]').trigger('keydown', { key: 'Escape' })
    expect(wrapper.emitted('close')).toEqual([[]])
  })

  it('loads authoritative context and imports exactly one selected destination', async () => {
    const wrapper = render()
    expect(wrapper.text()).toContain('Loading eligible Collections')
    expect(wrapper.get('.virtual-reference-import').attributes('disabled')).toBeDefined()
    await flushPromises()
    expect(wrapper.text()).toContain('Business Attribute · AMLR (Finance)')
    expect(wrapper.text()).toContain('Restricted')
    expect(document.activeElement).toBe(wrapper.get('input[type="search"]').element)
    await wrapper.get('input[aria-label="Select Insurance"]').setValue(true)
    await wrapper.get('input[aria-label="Select Life"]').setValue(true)
    expect(wrapper.findAll('input:checked')).toHaveLength(1)
    await wrapper.get('.virtual-reference-import').trigger('click')
    await flushPromises()
    expect(api.createBusinessReference).toHaveBeenCalledExactlyOnceWith(358, 22)
    expect(wrapper.emitted('created')).toEqual([[reference, life]])
  })

  it('debounces searches and immediately invalidates an old selection', async () => {
    vi.useFakeTimers()
    const wrapper = render()
    await flushPromises()
    await wrapper.get('input[type="radio"]').setValue(true)
    await wrapper.get('input[type="search"]').setValue('Li')
    await vi.advanceTimersByTimeAsync(200)
    await wrapper.get('input[type="search"]').setValue('Life')
    expect(wrapper.get('.virtual-reference-import').attributes('disabled')).toBeDefined()
    await vi.advanceTimersByTimeAsync(249)
    expect(api.getReferenceTargets).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1)
    await flushPromises()
    expect(api.getReferenceTargets).toHaveBeenLastCalledWith(
      358,
      'Life',
      0,
      expect.any(AbortSignal),
    )
    expect(wrapper.findAll('input:checked')).toHaveLength(0)
  })

  it('ignores a stale response even if its transport does not honor abort', async () => {
    vi.useFakeTimers()
    let resolve!: (value: { items: api.BusinessReferenceTarget[]; total: number }) => void
    vi.mocked(api.getReferenceTargets).mockReturnValueOnce(
      new Promise((done) => {
        resolve = done
      }),
    )
    const wrapper = render()
    await wrapper.get('input[type="search"]').setValue('Life')
    await vi.advanceTimersByTimeAsync(250)
    await flushPromises()
    resolve({ items: [], total: 0 })
    await flushPromises()
    expect(wrapper.text()).toContain('Insurance')
    expect(wrapper.text()).not.toContain('No Collections match')
  })

  it.each([false, true])('shows an explicit empty state (searched: %s)', async (searched) => {
    vi.useFakeTimers()
    vi.mocked(api.getReferenceTargets).mockResolvedValue({ items: [], total: 0 })
    const wrapper = render()
    if (searched) {
      await wrapper.get('input[type="search"]').setValue('missing')
      await vi.advanceTimersByTimeAsync(250)
    }
    await flushPromises()
    expect(wrapper.text()).toContain(
      searched ? 'No Collections match your search.' : 'No eligible Collections are available',
    )
    expect(wrapper.get('.virtual-reference-import').attributes('disabled')).toBeDefined()
  })

  it('allows a failed destination request to be retried', async () => {
    vi.mocked(api.getReferenceTargets).mockRejectedValueOnce(new Error('Load unavailable'))
    const wrapper = render()
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('Load unavailable')
    await wrapper.get('.reference-state button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Insurance')
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  })

  it.each([403, 404, 409])('refreshes and clears a rejected destination (%s)', async (status) => {
    vi.mocked(api.createBusinessReference).mockRejectedValueOnce(
      new ApiError('Destination is no longer eligible', status),
    )
    const wrapper = render()
    await flushPromises()
    await wrapper.get('input[type="radio"]').setValue(true)
    vi.mocked(api.getReferenceTargets).mockResolvedValue({ items: [life], total: 1 })
    await wrapper.get('.virtual-reference-import').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('Destination is no longer eligible')
    expect(wrapper.findAll('input:checked')).toHaveLength(0)
    expect(wrapper.text()).not.toContain('Insurance')
    expect(wrapper.get('.virtual-reference-import').attributes('disabled')).toBeDefined()
    expect(wrapper.emitted('close')).toBeUndefined()
    expect(wrapper.emitted('created')).toBeUndefined()
  })

  it('keeps selection on other creation errors and prevents duplicate submission or busy close', async () => {
    let reject!: (reason: Error) => void
    vi.mocked(api.createBusinessReference).mockReturnValueOnce(
      new Promise((_resolve, fail) => {
        reject = fail
      }),
    )
    const wrapper = render()
    await flushPromises()
    await wrapper.get('input[type="radio"]').setValue(true)
    await wrapper.get('.virtual-reference-import').trigger('click')
    await wrapper.get('.virtual-reference-import').trigger('click')
    await wrapper.get('dialog').trigger('cancel')
    expect(wrapper.emitted('close')).toBeUndefined()
    expect(api.createBusinessReference).toHaveBeenCalledTimes(1)
    expect(wrapper.get('input[type="search"]').attributes('disabled')).toBeDefined()
    reject(new ApiError('Import unavailable', 500))
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('Import unavailable')
    expect(wrapper.findAll('input:checked')).toHaveLength(1)
    expect(wrapper.get('.virtual-reference-import').attributes('disabled')).toBeUndefined()
    await wrapper.get('dialog').trigger('cancel')
    expect(wrapper.emitted('close')).toEqual([[]])
  })

  it('clears selection when paging and requests only the next bounded page', async () => {
    vi.mocked(api.getReferenceTargets).mockResolvedValue({ items: [insurance], total: 8 })
    const wrapper = render()
    await flushPromises()
    await wrapper.get('input[type="radio"]').setValue(true)
    await wrapper.get('.tag-pagination button:last-child').trigger('click')
    await flushPromises()
    expect(api.getReferenceTargets).toHaveBeenLastCalledWith(358, '', 7, expect.any(AbortSignal))
    expect(wrapper.findAll('input:checked')).toHaveLength(0)
    expect(wrapper.text()).toContain('8–8 of 8')
    expect(wrapper.get('.tag-pagination').attributes('aria-label')).toBe('Target Collection pages')
  })
})

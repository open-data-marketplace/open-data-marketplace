import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import LogicalModelImportPage from './LogicalModelImportPage.vue'
import {
  getLogicalImportOptions,
  previewLogicalImport,
  commitLogicalImport,
} from '../../services/logicalModelImport'

vi.mock('../../services/logicalModelImport', () => ({
  getLogicalImportOptions: vi.fn(),
  previewLogicalImport: vi.fn(),
  commitLogicalImport: vi.fn(),
}))

beforeEach(() => {
  // Each test has an explicit authorized target and a fresh read-only preview.
  vi.resetAllMocks()
  vi.mocked(getLogicalImportOptions).mockResolvedValue({
    can_import: true,
    domains: [{ id: 1, name: 'Customer' }],
    application_domains: [],
    models: [
      {
        id: 7,
        name: 'Customer & Party',
        description: 'Customer structure',
        data_domain_id: 1,
        application_domain_id: null,
        data_domain_name: 'Customer',
        application_domain_name: null,
        can_set_data_domain: true,
        can_set_application_domain: false,
      },
    ],
  })
  vi.mocked(previewLogicalImport).mockResolvedValue({
    preview_token: 'review-signature',
    changes: [{ object_type: 'attribute', name: 'party.legacy', action: 'remove' }],
    warnings: ['Matched codes preserve identities.'],
    errors: [],
    added: 1,
    updated: 2,
    removed: 1,
    retained: 0,
    status: 'published',
  })
  vi.mocked(commitLogicalImport).mockResolvedValue({
    model_id: 7,
    name: 'Customer & Party',
    status: 'published',
  })
})

async function configure() {
  // Filling the real form exercises target selection, metadata and accessible file selection together.
  const wrapper = mount(LogicalModelImportPage)
  await flushPromises()
  await wrapper.get('input[value="update"]').setValue(true)
  await wrapper.get('#import-target').setValue('7')
  const file = new File(['Table party { id int }'], 'party.dbml')
  Object.defineProperty(file, 'arrayBuffer', {
    value: async () => new TextEncoder().encode('Table party { id int }').buffer,
  })
  Object.defineProperty(wrapper.get('input[type="file"]').element, 'files', { value: [file] })
  await wrapper.get('input[type="file"]').trigger('change')
  return wrapper
}

describe('Logical Data Model import', () => {
  it('reviews before publishing and requires explicit removal confirmation', async () => {
    // Destructive confirmation remains unavailable until the reviewed removal list is acknowledged.
    const wrapper = await configure()
    expect((wrapper.get('#import-name').element as HTMLInputElement).value).toBe('Customer & Party')
    expect((wrapper.get('#import-domain').element as HTMLSelectElement).value).toBe('1')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(previewLogicalImport).toHaveBeenCalledWith(
      expect.objectContaining({ model_id: 7, mode: 'merge', content: 'Table party { id int }' }),
    )
    expect(commitLogicalImport).not.toHaveBeenCalled()
    expect(wrapper.get('.logical-import__button--commit').attributes('disabled')).toBeDefined()
    await wrapper.get('input[type="checkbox"]').setValue(true)
    await wrapper.get('.logical-import__button--commit').trigger('click')
    await flushPromises()
    expect(commitLogicalImport).toHaveBeenCalledWith(
      expect.objectContaining({ preview_token: 'review-signature', confirm_removals: true }),
    )
    expect(wrapper.text()).toContain('Logical Data Model imported')
    expect(wrapper.get('a[href="#logical-data-models/7/entities"]').attributes('href')).toBe(
      '#logical-data-models/7/entities',
    )
    wrapper.unmount()
  })
  it('requires a fresh review after returning to configuration', async () => {
    // Editing invalidates the old review and its destructive confirmation.
    const wrapper = await configure()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    await wrapper.get('input[type="checkbox"]').setValue(true)
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Back to configuration')!
      .trigger('click')
    expect(wrapper.find('form').exists()).toBe(true)
    expect(wrapper.find('.logical-import__button--commit').exists()).toBe(false)
    expect(commitLogicalImport).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('shows permission denial and retryable options failures', async () => {
    // A failed or denied target read cannot be treated as authorization to import.
    vi.mocked(getLogicalImportOptions).mockRejectedValueOnce(new Error('Unavailable'))
    const wrapper = mount(LogicalModelImportPage)
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Unavailable')
    vi.mocked(getLogicalImportOptions).mockResolvedValueOnce({
      can_import: false,
      domains: [],
      application_domains: [],
      models: [],
    })
    await wrapper.get('button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Import is unavailable')
    expect(wrapper.find('form').exists()).toBe(false)
    wrapper.unmount()
  })
  it('shows DBML validation errors without publishing', async () => {
    // Validation failures preserve the form so the person can correct and retry the file.
    const wrapper = await configure()
    vi.mocked(previewLogicalImport).mockRejectedValueOnce(new Error('DBML line 2: Unknown Table.'))
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('DBML line 2')
    expect(wrapper.find('form').exists()).toBe(true)
    expect(commitLogicalImport).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})

describe('Logical Data Model domain assignments', () => {
  it('prefills the single eligible Data Domain and requires at least one domain', async () => {
    // Removing the only domain prevents a review request even when all other metadata is valid.
    const wrapper = await configure()
    expect(wrapper.get('#import-application-domain').attributes('disabled')).toBeDefined()
    await wrapper.get('#import-domain').setValue('')
    expect(wrapper.get('.logical-import__button--review').attributes('disabled')).toBeDefined()
    await wrapper.get('form').trigger('submit')
    expect(previewLogicalImport).not.toHaveBeenCalled()
    await wrapper.get('#import-domain').setValue('1')
    expect(wrapper.get('.logical-import__button--review').attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })

  it('allows an Application Domain alone and prefills a single custody assignment', async () => {
    // Custodians can create a model without acquiring Data Domain stewardship.
    vi.mocked(getLogicalImportOptions).mockResolvedValue({
      can_import: true,
      domains: [],
      application_domains: [{ id: 2, name: 'CRM' }],
      models: [],
    })
    const wrapper = mount(LogicalModelImportPage)
    await flushPromises()
    expect((wrapper.get('#import-application-domain').element as HTMLSelectElement).value).toBe('2')
    expect(wrapper.get('#import-domain').attributes('disabled')).toBeDefined()
    await wrapper.get('#import-name').setValue('CRM structure')
    const file = new File(['Table party { id int }'], 'party.dbml')
    Object.defineProperty(file, 'arrayBuffer', {
      value: async () => new TextEncoder().encode('Table party { id int }').buffer,
    })
    Object.defineProperty(wrapper.get('input[type="file"]').element, 'files', { value: [file] })
    await wrapper.get('input[type="file"]').trigger('change')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(previewLogicalImport).toHaveBeenCalledWith(
      expect.objectContaining({
        mode: 'create',
        data_domain_id: null,
        application_domain_id: 2,
      }),
    )
    wrapper.unmount()
  })

  it('retains the other team’s saved domain in a disabled selector', async () => {
    // A steward can review contents while preserving an Application Domain outside their custody.
    const base = await vi.mocked(getLogicalImportOptions)()
    vi.mocked(getLogicalImportOptions).mockResolvedValue({
      ...base,
      models: base.models.map((model) => ({
        ...model,
        application_domain_id: 2,
        application_domain_name: 'CRM',
      })),
    })
    const wrapper = await configure()
    expect(wrapper.get('#import-application-domain').attributes('disabled')).toBeDefined()
    expect(wrapper.get('#import-application-domain').text()).toContain('CRM')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(previewLogicalImport).toHaveBeenCalledWith(
      expect.objectContaining({
        data_domain_id: 1,
        application_domain_id: 2,
      }),
    )
    wrapper.unmount()
  })

  it('lets people with both responsibilities select either domain or both', async () => {
    // Eligible selections are independent and clearing one keeps the other valid.
    const base = await vi.mocked(getLogicalImportOptions)()
    vi.mocked(getLogicalImportOptions).mockResolvedValue({
      ...base,
      application_domains: [
        { id: 2, name: 'CRM' },
        { id: 3, name: 'Claims' },
      ],
      models: base.models.map((model) => ({ ...model, can_set_application_domain: true })),
    })
    const wrapper = await configure()
    await wrapper.get('#import-application-domain').setValue('2')
    await wrapper.get('#import-domain').setValue('')
    expect(wrapper.get('.logical-import__button--review').attributes('disabled')).toBeUndefined()
    await wrapper.get('#import-domain').setValue('1')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(previewLogicalImport).toHaveBeenCalledWith(
      expect.objectContaining({
        data_domain_id: 1,
        application_domain_id: 2,
      }),
    )
    wrapper.unmount()
  })
})

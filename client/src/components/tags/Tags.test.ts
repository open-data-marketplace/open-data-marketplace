import { resolveUnsavedDecision, unsavedDecision } from '../../composables/useUnsavedChanges'
import * as classifications from '../../services/classifications'
vi.mock('../../services/classifications', async (original) => ({
  ...(await original<typeof import('../../services/classifications')>()),
  // Page fixtures return server decisions; components never synthesize inherited levels.
  getEffectiveClassifications: vi.fn(
    async (targets: import('../../services/classifications').TargetReference[]) =>
      targets.map((target) => ({
        ...target,
        direct_classification: null,
        direct_assignment_id: null,
        effective_classification: { code: 'UNCLASSIFIED', rank: null },
        is_inherited: false,
        inherited_from: [],
      })),
  ),
  getPropagationSummary: vi.fn(
    async (target: import('../../services/classifications').TargetReference) => ({
      ...target,
      classification: { code: 'UNCLASSIFIED', rank: null },
      total: 0,
      counts_by_type: {},
    }),
  ),
}))
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import TagsCard from './TagsCard.vue'
import AssignTagsDialog from './AssignTagsDialog.vue'
import ManageTagsDialog from './ManageTagsDialog.vue'
import EditTagDialog from './EditTagDialog.vue'
import { ApiError } from '../../services/auth'
import * as api from '../../services/tags'
import type { Tag, EntityType } from '../../services/tags'

vi.mock('../../services/tags', async (original) => ({
  ...(await original<typeof import('../../services/tags')>()),
  getEntityTags: vi.fn(),
  getTagPermissions: vi.fn(),
  listTags: vi.fn(),
  saveEntityTags: vi.fn(),
  createTag: vi.fn(),
  updateTag: vi.fn(),
  deleteTag: vi.fn(),
}))
const gdpr: Tag = {
  id: 1,
  name: 'GDPR',
  slug: 'gdpr',
  description: 'Personal data regulations',
  color: '#dde5ff',
  is_active: true,
  created_at: '2026-10-01',
  updated_at: '2026-10-01',
}
const customer: Tag = {
  ...gdpr,
  id: 2,
  name: 'Customer data',
  slug: 'customer-data',
  color: '#dceee3',
}
const permissions = {
  can_assign: true,
  contexts: [
    {
      label: 'Data Steward',
      scope_type: 'data_domain' as const,
      scope_id: 2,
      scope_name: 'Customer Analytics',
    },
  ],
}
const mounted: { unmount: () => void }[] = []
function track<T extends { unmount: () => void }>(wrapper: T): T {
  // Every dialog fixture restores focus and body scrolling when it leaves the document.
  mounted.push(wrapper)
  return wrapper
}
beforeEach(() => {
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
  vi.mocked(api.getEntityTags).mockResolvedValue([gdpr])
  vi.mocked(api.getTagPermissions).mockResolvedValue(permissions)
  vi.mocked(api.listTags).mockResolvedValue({ items: [gdpr, customer], total: 2 })
  vi.mocked(api.saveEntityTags).mockResolvedValue({ items: [gdpr, customer], total: 2 })
  vi.mocked(api.createTag).mockResolvedValue(customer)
  vi.mocked(api.updateTag).mockResolvedValue(customer)
  vi.mocked(api.deleteTag).mockResolvedValue(undefined)
})
afterEach(() => {
  mounted.splice(0).forEach((wrapper) => wrapper.unmount())
  vi.useRealTimers()
})

describe('Tags card', () => {
  it.each<EntityType>([
    'business_term',
    'glossary',
    'use_case',
    'data_product',
    'data_asset',
    'critical_data_element',
  ])('loads %s assignments and authoritative permissions', async (entityType) => {
    const wrapper = track(
      mount(TagsCard, { props: { entityType, entityId: 42, entityName: 'Customers' } }),
    )
    expect(wrapper.text()).toContain('Loading tags')
    await flushPromises()
    expect(wrapper.text()).toContain('GDPR')
    expect(wrapper.get('a[href="#tags/1"]').text()).toBe('GDPR')
    expect(wrapper.text()).toContain('Manage tags')
    expect(api.getTagPermissions).toHaveBeenCalledWith(entityType, 42, expect.any(AbortSignal))
  })
  it('shows discovered and inherited values without adding them to the manual selection', async () => {
    vi.mocked(api.getEntityTags).mockResolvedValue([
      {
        ...gdpr,
        manually_assigned: false,
        source_assignments: [{ source_system_id: 12, value: 'confidential' }],
      },
      {
        ...gdpr,
        id: 3,
        name: 'portfolio',
        slug: 'portfolio',
        manually_assigned: false,
        source_assignments: [
          { source_system_id: 12, value: 'customer', inherited_from_asset_id: 19 },
        ],
      },
      customer,
    ])
    const wrapper = track(
      mount(TagsCard, {
        props: { entityType: 'data_asset', entityId: 42, entityName: 'Customers' },
      }),
    )
    await flushPromises()
    expect(wrapper.text()).toContain('confidential')
    expect(wrapper.text()).toContain('Discovered')
    expect(wrapper.get('a[href="#tags/3"]').text()).toBe('Portfolio')
    expect(wrapper.text()).toContain('(Inherited)')
    await wrapper.get('button.tags-card__manage').trigger('click')
    await flushPromises()
    expect(
      wrapper.findComponent(AssignTagsDialog).find('[aria-label="Remove GDPR"]').exists(),
    ).toBe(false)
    expect(
      wrapper.findComponent(AssignTagsDialog).find('[aria-label="Remove Portfolio"]').exists(),
    ).toBe(false)
    expect(
      wrapper.findComponent(AssignTagsDialog).find('[aria-label="Remove Customer data"]').exists(),
    ).toBe(true)
  })
  it('is read-only when backend permission is denied', async () => {
    vi.mocked(api.getTagPermissions).mockResolvedValue({ can_assign: false, contexts: [] })
    const wrapper = track(
      mount(TagsCard, {
        props: { entityType: 'data_asset', entityId: 42, entityName: 'Customers' },
      }),
    )
    await flushPromises()
    expect(wrapper.text()).toContain('GDPR')
    expect(wrapper.text()).not.toContain('Manage tags')
  })
  it('shows an appropriate empty state and permission errors fail closed', async () => {
    vi.mocked(api.getEntityTags).mockResolvedValue([])
    vi.mocked(api.getTagPermissions).mockRejectedValue(new Error('Unavailable'))
    const wrapper = track(
      mount(TagsCard, { props: { entityType: 'glossary', entityId: 42, entityName: 'Customer' } }),
    )
    await flushPromises()
    expect(wrapper.text()).toContain('No tags assigned')
    expect(wrapper.text()).toContain('Tags are read-only')
    expect(wrapper.text()).not.toContain('Manage tags')
  })
  it('clears a previous entity save notice when the card navigates to another entity', async () => {
    // Success feedback belongs to the entity that was edited, not the next reused detail card.
    const wrapper = track(
      mount(TagsCard, {
        props: { entityType: 'data_asset', entityId: 42, entityName: 'Customers' },
      }),
    )
    await flushPromises()
    await wrapper.get('.tags-card__manage').trigger('click')
    await flushPromises()
    wrapper.findComponent(AssignTagsDialog).vm.$emit('saved', [gdpr, customer])
    // Parent consumers refresh metadata that can inherit through the new Tag selection.
    expect(wrapper.emitted('saved')).toEqual([[]])
    await nextTick()
    expect(wrapper.text()).toContain('Tags updated.')
    await wrapper.setProps({ entityId: 43, entityName: 'Accounts' })
    await flushPromises()
    expect(wrapper.text()).not.toContain('Tags updated.')
  })
  it('shows a retryable read error', async () => {
    vi.mocked(api.getEntityTags).mockRejectedValueOnce(new Error('Connection lost'))
    const wrapper = track(
      mount(TagsCard, { props: { entityType: 'use_case', entityId: 42, entityName: 'Retention' } }),
    )
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Connection lost')
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('GDPR')
  })
})

describe('Assign Tags dialog', () => {
  function open(assigned = [gdpr]) {
    return track(
      mount(AssignTagsDialog, {
        attachTo: document.body,
        props: {
          entityType: 'data_asset',
          entityId: 42,
          entityName: 'customers',
          assigned,
          permissions,
        },
      }),
    )
  }
  it('preselects existing tags and saves multiple changes atomically', async () => {
    const wrapper = open()
    await flushPromises()
    expect((wrapper.findAll('input[type="checkbox"]')[0].element as HTMLInputElement).checked).toBe(
      true,
    )
    expect(wrapper.text()).toContain('Data Steward')
    expect(wrapper.text()).toContain('Data domain: Customer Analytics')
    await wrapper.findAll('input[type="checkbox"]')[1].setValue(true)
    await wrapper.get('button.tag-button--primary').trigger('click')
    await flushPromises()
    expect(api.saveEntityTags).toHaveBeenCalledWith('data_asset', 42, [1, 2], [1])
    expect(wrapper.emitted('saved')?.[0]).toEqual([[gdpr, customer]])
    expect(api.createTag).not.toHaveBeenCalled()
  })
  it('keeps selections and the original baseline after a save error', async () => {
    vi.mocked(api.saveEntityTags).mockRejectedValue(new Error('Tags changed. Reload.'))
    const wrapper = open()
    await flushPromises()
    await wrapper.findAll('input[type="checkbox"]')[1].setValue(true)
    await wrapper.get('button.tag-button--primary').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Your selection is kept')
    expect(wrapper.text()).toContain('Selected tags (2)')
    expect(wrapper.emitted('saved')).toBeUndefined()
  })
  it('retains the draft but disables writes when assignment authority is revoked', async () => {
    // A stale dialog cannot treat a permission failure as an ordinary retryable selection conflict.
    vi.mocked(api.saveEntityTags).mockRejectedValueOnce(new ApiError('Forbidden', 403))
    const wrapper = open()
    await flushPromises()
    await wrapper.findAll('input[type="checkbox"]')[1].setValue(true)
    await wrapper.get('button.tag-button--primary').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Your permission to manage tags changed')
    expect(wrapper.text()).toContain('Selected tags (2)')
    expect(wrapper.get('button.tag-button--primary').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).not.toContain('Reload tags')
    expect(wrapper.emitted('saved')).toBeUndefined()
  })
  it('removes selected pills locally and Cancel performs no writes', async () => {
    const wrapper = open([gdpr, customer])
    await flushPromises()
    await wrapper.get('[aria-label="Remove GDPR"]').trigger('click')
    expect(wrapper.text()).toContain('Selected tags (1)')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Cancel')!
      .trigger('click')
    expect(wrapper.emitted('close')).toBeFalsy()
    expect(unsavedDecision.value).not.toBeNull()
    resolveUnsavedDecision(true)
    await flushPromises()
    expect(wrapper.emitted('close')).toBeTruthy()
    expect(api.saveEntityTags).not.toHaveBeenCalled()
  })
  it('debounces global searches while preserving existing selected tags', async () => {
    vi.useFakeTimers()
    const wrapper = open()
    await flushPromises()
    vi.mocked(api.listTags).mockResolvedValue({ items: [customer], total: 1 })
    await wrapper.get('input[type="search"]').setValue('Customer')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(api.listTags).toHaveBeenLastCalledWith(
      expect.objectContaining({ search: 'Customer', isActive: true }),
      expect.any(AbortSignal),
    )
    expect(wrapper.text()).toContain('Selected tags (1)')
    expect(wrapper.find('[aria-label="Remove GDPR"]').exists()).toBe(true)
  })
  it('retains inactive existing assignments and handles an empty catalogue', async () => {
    vi.mocked(api.listTags).mockResolvedValue({ items: [], total: 0 })
    const wrapper = open([{ ...gdpr, is_active: false }])
    await flushPromises()
    expect(wrapper.text()).toContain('(inactive)')
    expect(wrapper.text()).toContain('No active tags match')
  })
  it('blocks dismissal during an in-flight save', async () => {
    let finish!: (value: { items: Tag[]; total: number }) => void
    vi.mocked(api.saveEntityTags).mockImplementation(
      () =>
        new Promise((resolve) => {
          finish = resolve
        }),
    )
    const wrapper = open()
    await flushPromises()
    await wrapper.findAll('input[type="checkbox"]')[1].setValue(true)
    await wrapper.get('button.tag-button--primary').trigger('click')
    await wrapper.get('dialog').trigger('cancel')
    expect(wrapper.emitted('close')).toBeUndefined()
    finish({ items: [gdpr, customer], total: 2 })
    await flushPromises()
  })
})

describe('Global Tag management', () => {
  it('uses the shared catalogue without domain availability controls', async () => {
    const wrapper = track(mount(ManageTagsDialog, { attachTo: document.body }))
    await flushPromises()
    expect(wrapper.text()).toContain('One shared tag catalogue')
    expect(wrapper.text()).toContain('Personal data regulations')
    expect(wrapper.text()).not.toContain('Available in this domain')
    // Row actions stay hidden until the menu for that Tag is opened.
    expect(wrapper.find('[aria-label="Deactivate GDPR"]').exists()).toBe(false)
    await wrapper.get('[aria-label="More actions for GDPR"]').trigger('click')
    await wrapper.get('[aria-label="Deactivate GDPR"]').trigger('click')
    await flushPromises()
    expect(api.updateTag).toHaveBeenCalledWith(1, { is_active: false })
    expect(wrapper.text()).toContain('Existing assignments are preserved')
  })
  it('confirms global assignment impact before deletion', async () => {
    const wrapper = track(mount(ManageTagsDialog, { attachTo: document.body }))
    await flushPromises()
    // Row actions stay hidden until the menu for that Tag is opened.
    expect(wrapper.find('[aria-label="Delete GDPR"]').exists()).toBe(false)
    await wrapper.get('[aria-label="More actions for GDPR"]').trigger('click')
    await wrapper.get('[aria-label="Delete GDPR"]').trigger('click')
    await nextTick()
    expect(wrapper.text()).toContain('every assigned entity')
    expect(api.deleteTag).not.toHaveBeenCalled()
    const confirm = wrapper.findAll('button').find((button) => button.text() === 'Delete tag')!
    await confirm.trigger('click')
    await flushPromises()
    expect(api.deleteTag).toHaveBeenCalledWith(1)
  })
  it('validates hexadecimal colors and preserves duplicate errors', async () => {
    const wrapper = track(mount(EditTagDialog, { attachTo: document.body }))
    await flushPromises()
    await wrapper.get('input[autofocus]').setValue('Customer data')
    await wrapper.get('#tag-hex').setValue('#bad')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.text()).toContain('six-digit hexadecimal')
    expect(api.createTag).not.toHaveBeenCalled()
    await wrapper.get('#tag-hex').setValue('#dceee3')
    vi.mocked(api.createTag).mockRejectedValue(new Error('Tag already exists'))
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('Tag already exists')
  })
  it('edits a definition without renaming its slug', async () => {
    const wrapper = track(mount(EditTagDialog, { attachTo: document.body, props: { tag: gdpr } }))
    await wrapper.get('input[autofocus]').setValue('Privacy')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.updateTag).toHaveBeenCalledWith(
      1,
      expect.objectContaining({ name: 'Privacy', is_active: true }),
    )
    expect(api.updateTag).toHaveBeenCalledWith(
      1,
      expect.not.objectContaining({ slug: expect.anything() }),
    )
  })
  it('sends only one tag definition when submit is triggered repeatedly', async () => {
    // A second Enter or queued submit must not race another global definition write.
    let finish!: (tag: Tag) => void
    vi.mocked(api.createTag)
      .mockClear()
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            finish = resolve
          }),
      )
    const wrapper = track(mount(EditTagDialog, { attachTo: document.body }))
    await wrapper.get('input[autofocus]').setValue('Reporting')
    await wrapper.get('form').trigger('submit')
    await wrapper.get('form').trigger('submit')
    expect(api.createTag).toHaveBeenCalledTimes(1)
    finish(customer)
    await flushPromises()
    expect(wrapper.emitted('saved')).toHaveLength(1)
  })
})

it('shows direct Tag confidentiality separately from definition editing', async () => {
  // Global administrators maintain labels through the existing shared classification dialog.
  const wrapper = track(mount(ManageTagsDialog))
  await flushPromises()
  expect(wrapper.find('thead').text()).toContain('Direct classification')
  expect(wrapper.findAll('tbody [data-classification="UNCLASSIFIED"]')).toHaveLength(2)
  expect(wrapper.find('[aria-label="Manage classification for GDPR"]').exists()).toBe(true)
  expect(classifications.getEffectiveClassifications).toHaveBeenLastCalledWith(
    [
      { target_type: 'TAG', target_id: 1 },
      { target_type: 'TAG', target_id: 2 },
    ],
    expect.any(AbortSignal),
  )
})

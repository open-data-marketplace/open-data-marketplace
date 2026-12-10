import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ClassificationBadge from './ClassificationBadge.vue'
import ClassificationCard from './ClassificationCard.vue'
import ManageClassificationDialog from './ManageClassificationDialog.vue'
import ClassificationImpactPreview from './ClassificationImpactPreview.vue'
import * as api from '../../services/classifications'
import { ApiError } from '../../services/auth'

vi.mock('../../services/classifications', async (original) => ({
  ...(await original<typeof import('../../services/classifications')>()),
  getClassifications: vi.fn(),
  getDirectClassification: vi.fn(),
  getEffectiveClassification: vi.fn(),
  previewClassification: vi.fn(),
  createClassification: vi.fn(),
  updateClassification: vi.fn(),
  removeClassification: vi.fn(),
}))
const target = { target_type: 'DATA_ASSET' as const, target_id: 7 }
const levels: api.ClassificationResponse[] = [
  'PUBLIC',
  'INTERNAL',
  'CONFIDENTIAL',
  'HIGHLY_CONFIDENTIAL',
].map((code, index) => ({
  id: index + 1,
  code,
  name: api.classificationLabels[code],
  rank: index + 1,
  description: `Reference definition for ${code}`,
}))
const direct: api.AssignmentResponse = {
  ...target,
  id: 12,
  classification_id: 2,
  classification: levels[1],
  created_by: 1,
  row_version: 4,
  created_at: '2026-10-24T00:00:00Z',
  updated_at: '2026-10-24T00:00:00Z',
}
const resolved: api.EffectiveClassification = {
  ...target,
  direct_classification: { code: 'INTERNAL', rank: 2 },
  direct_assignment_id: 12,
  effective_classification: { code: 'CONFIDENTIAL', rank: 3 },
  is_inherited: true,
  inherited_from: [
    {
      target_type: 'DATA_ASSET',
      target_id: 8,
      target_name: 'Customer Analytics',
      asset_type: 'database',
      classification: { code: 'CONFIDENTIAL', rank: 3 },
      path: [
        {
          target_type: 'DATA_ASSET',
          target_id: 8,
          target_name: 'Customer Analytics',
          asset_type: 'database',
        },
        { ...target, target_name: 'Customers', asset_type: 'table' },
      ],
    },
  ],
  sources_redacted: false,
  sources_truncated: false,
}
const wrappers: { unmount: () => void }[] = []

it('names impact examples and explains groups outside the bounded sample', () => {
  // Counts describe the whole footprint; an Asset-only sample must not imply missing Tag data.
  const wrapper = mount(ClassificationImpactPreview, {
    props: {
      loading: false,
      error: '',
      preview: {
        total: 12,
        counts_by_type: { DATA_ASSET: 11, TAG: 1 },
        sample_truncated: true,
        sample: [
          {
            ...target,
            target_name: 'Customers',
            asset_type: 'table',
            previous: { code: 'HIGHLY_CONFIDENTIAL', rank: 4 },
            proposed: { code: 'CONFIDENTIAL', rank: 3 },
          },
        ],
      },
    },
  })
  wrappers.push(wrapper)
  expect(wrapper.get('a').text()).toBe('Table: Customers')
  expect(wrapper.text()).toContain('Tag (1)')
  expect(wrapper.text()).toContain('No examples of this type are included in the current sample.')
})
function renderDialog() {
  // Native modal behavior is exercised by Playwright; unit tests retain its accessible contract.
  const wrapper = mount(ManageClassificationDialog, {
    props: { target, entityName: 'Customers', entityLabel: 'Data asset' },
    attachTo: document.body,
  })
  wrappers.push(wrapper)
  return wrapper
}
beforeEach(() => {
  vi.clearAllMocks()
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
  vi.mocked(api.getClassifications).mockResolvedValue(levels)
  vi.mocked(api.getDirectClassification).mockResolvedValue(direct)
  vi.mocked(api.getEffectiveClassification).mockResolvedValue(resolved)
  vi.mocked(api.previewClassification).mockResolvedValue({
    total: 0,
    counts_by_type: {},
    sample: [],
    sample_truncated: false,
  })
  vi.mocked(api.updateClassification).mockResolvedValue(direct)
  vi.mocked(api.createClassification).mockResolvedValue(direct)
  vi.mocked(api.removeClassification).mockResolvedValue(undefined)
})
afterEach(() => {
  wrappers.splice(0).forEach((wrapper) => wrapper.unmount())
})
describe('shared confidentiality UI', () => {
  it.each(['PUBLIC', 'INTERNAL', 'CONFIDENTIAL', 'HIGHLY_CONFIDENTIAL', 'UNCLASSIFIED'])(
    'renders an accessible %s badge',
    (code) => {
      // The calculated empty state is visually explicit and distinct from unavailable data.
      const wrapper = mount(ClassificationBadge, { props: { code } })
      expect(wrapper.get('.classification-badge').attributes('aria-label')).toBe(
        `Confidentiality: ${api.classificationLabels[code]}`,
      )
    },
  )
  it('shows server effective levels, readable source links and read-only actions', async () => {
    // Direct Internal never changes the Confidential result supplied by the server.
    const wrapper = mount(ClassificationCard, {
      props: {
        target,
        entityName: 'Customers',
        result: resolved,
        loading: false,
        error: '',
        canManage: false,
      },
    })
    wrappers.push(wrapper)
    expect(wrapper.find('[data-classification="CONFIDENTIAL"]').exists()).toBe(true)
    expect(wrapper.find('[data-classification="INTERNAL"]').exists()).toBe(true)
    expect(wrapper.get('a[href="#assets/8"]').text()).toBe('Database: Customer Analytics')
    expect(wrapper.get('a[href="#assets/8"]').attributes('href')).toBe('#assets/8')
    expect(wrapper.text()).not.toContain('Manage classification')
    await wrapper.get('.classification-link').trigger('click')
    expect(wrapper.find('ol').text()).toContain('Table: Customers')
  })
  it('distinguishes loading, failure and unclassified results', async () => {
    // A network failure must never be presented as a Public or Unclassified classification.
    const wrapper = mount(ClassificationCard, {
      props: { target, entityName: 'Customers', loading: true, error: '' },
    })
    wrappers.push(wrapper)
    expect(wrapper.text()).toContain('Loading classification')
    await wrapper.setProps({ loading: false, error: 'Unavailable' })
    expect(wrapper.find('[role="alert"]').exists()).toBe(true)
    await wrapper.setProps({
      error: '',
      result: {
        ...resolved,
        direct_classification: null,
        is_inherited: false,
        inherited_from: [],
        effective_classification: { code: 'UNCLASSIFIED', rank: null },
      },
    })
    expect(wrapper.text()).toContain('Not assigned')
    expect(wrapper.text()).toContain('Unclassified')
  })
  it('changes the direct classification after a read-only impact preview', async () => {
    // The server keeps the higher inherited classification authoritative throughout the draft.
    const wrapper = renderDialog()
    await flushPromises()
    await wrapper.find('input[value="1"]').setValue()
    await flushPromises()
    expect(api.previewClassification).toHaveBeenLastCalledWith(
      { ...target, classification_id: 1, sample_limit: 10 },
      expect.any(AbortSignal),
    )
    expect(wrapper.find('[data-classification="CONFIDENTIAL"]').exists()).toBe(true)
    const save = wrapper
      .findAll('button')
      .find((button) => button.text() === 'Save classification')!
    await save.trigger('click')
    await flushPromises()
    expect(api.updateClassification).toHaveBeenCalledWith(direct, { classification_id: 1 })
    expect(wrapper.emitted('saved')).toBeTruthy()
  })
  it('creates an initial direct decision and confirms removal separately', async () => {
    // Creation has no row-version token; later removal must use the reviewed assignment row.
    vi.mocked(api.getDirectClassification).mockResolvedValueOnce(null)
    const wrapper = renderDialog()
    await flushPromises()
    await wrapper.find('input[value="3"]').setValue()
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Save classification')!
      .trigger('click')
    await flushPromises()
    expect(api.createClassification).toHaveBeenCalledWith({ ...target, classification_id: 3 })
    wrapper.unmount()
    const second = renderDialog()
    await flushPromises()
    await second
      .findAll('button')
      .find((button) => button.text() === 'Remove direct classification')!
      .trigger('click')
    await flushPromises()
    expect(api.previewClassification).toHaveBeenLastCalledWith(
      { ...target, classification_id: null, sample_limit: 10 },
      expect.any(AbortSignal),
    )
    expect(api.removeClassification).not.toHaveBeenCalled()
    await second
      .findAll('button')
      .find((button) => button.text() === 'Confirm removal')!
      .trigger('click')
    await flushPromises()
    expect(api.removeClassification).toHaveBeenCalledWith(direct)
  })
  it('does not save a replacement level while confirming removal', async () => {
    // A pending replacement and a direct-assignment removal are different decisions with different previews.
    const wrapper = renderDialog()
    await flushPromises()
    await wrapper.find('input[value="1"]').setValue()
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Remove direct classification')!
      .trigger('click')
    await flushPromises()
    expect(
      wrapper
        .findAll('button')
        .find((button) => button.text() === 'Save classification')!
        .attributes('disabled'),
    ).toBeDefined()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Cancel removal')!
      .trigger('click')
    await flushPromises()
    expect(api.previewClassification).toHaveBeenLastCalledWith(
      { ...target, classification_id: 1, sample_limit: 10 },
      expect.any(AbortSignal),
    )
    expect(api.removeClassification).not.toHaveBeenCalled()
  })
  it('preserves selection on stale edits and offers explicit reload', async () => {
    // A conflicting administrator edit cannot silently overwrite another decision.
    vi.mocked(api.updateClassification).mockRejectedValue(new ApiError('Changed', 412))
    const wrapper = renderDialog()
    await flushPromises()
    await wrapper.find('input[value="1"]').setValue()
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Save classification')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Reload')
    expect((wrapper.get('input[value="1"]').element as HTMLInputElement).checked).toBe(true)
    expect(
      wrapper
        .findAll('button')
        .find((button) => button.text() === 'Save classification')!
        .attributes('disabled'),
    ).toBeDefined()
  })
})

it('uses a compact direct-only card for Tags without duplicating the management workflow', () => {
  // Tags have no upstream confidentiality origins, so their header summarizes the direct designation.
  const wrapper = mount(ClassificationCard, {
    props: {
      target: { target_type: 'TAG', target_id: 7 },
      entityName: 'GDPR',
      compact: true,
      loading: false,
      error: '',
      canManage: true,
      result: { ...resolved, target_type: 'TAG', is_inherited: false, inherited_from: [] },
    },
  })
  wrappers.push(wrapper)
  expect(wrapper.findAll('[data-classification]')).toHaveLength(1)
  expect(wrapper.text()).toContain('Direct classification')
  expect(wrapper.text()).not.toContain('Effective classification')
  expect(wrapper.get('button').text()).toBe('Manage classification')
})

it('shows product confidentiality guidance only in the effective badge tooltip', async () => {
  const wrapper = mount(ClassificationCard, {
    props: {
      target: { target_type: 'DATA_PRODUCT', target_id: 7 },
      entityName: 'Customer portfolio',
      loading: false,
      error: '',
      result: { ...resolved, target_type: 'DATA_PRODUCT' },
    },
  })
  wrappers.push(wrapper)
  const guidance = 'Applicable confidentiality propagates to linked Data Assets'
  expect(wrapper.text()).not.toContain(guidance)
  await wrapper.get('.classification-levels a').trigger('focus')
  const tooltip = wrapper.get('[aria-describedby]').attributes('aria-describedby')
  expect(wrapper.get(`[id="${tooltip}"]`).text()).toContain(guidance)
  expect(wrapper.get(`[id="${tooltip}"]`).text()).toContain(
    'Highest applicable classification takes precedence.',
  )
})

it('explains authoritative inheritance on hover, preserves links and supports Escape', async () => {
  // The winning source and its path come from the existing authorized page batch.
  const wrapper = mount(ClassificationBadge, {
    props: { code: 'CONFIDENTIAL', linked: true, result: resolved },
  })
  wrappers.push(wrapper)
  expect(wrapper.text()).not.toContain('Inherited assignment')
  await wrapper.get('a').trigger('mouseenter')
  expect(wrapper.get('[role="tooltip"]').text()).toContain('Inherited assignment')
  expect(wrapper.get('[role="tooltip"]').text()).toContain('Database: Customer Analytics')
  expect(wrapper.get('[role="tooltip"]').text()).toContain('Table: Customers')
  expect(wrapper.get('a').attributes('href')).toBe('#classifications/confidential')
  expect(wrapper.get('a').attributes('aria-describedby')).toBe(
    wrapper.get('[role="tooltip"]').attributes('id'),
  )
  const escape = new KeyboardEvent('keydown', { key: 'Escape', cancelable: true })
  window.dispatchEvent(escape)
  expect(escape.defaultPrevented).toBe(true)
  await flushPromises()
  expect(wrapper.get('a').attributes('aria-describedby')).toBeUndefined()
})
it('distinguishes direct, tied, unclassified and redacted assignment explanations', async () => {
  // Lower direct assignments must never be described as the winning inherited classification.
  const wrapper = mount(ClassificationBadge, {
    props: { code: 'INTERNAL', linked: true, result: resolved, direct: true },
  })
  wrappers.push(wrapper)
  await wrapper.get('a').trigger('focus')
  expect(wrapper.get('[role="tooltip"]').text()).toContain('Direct assignment')
  expect(wrapper.get('[role="tooltip"]').text()).not.toContain('Inherited from')
  await wrapper.setProps({
    direct: false,
    code: 'CONFIDENTIAL',
    result: {
      ...resolved,
      direct_classification: resolved.effective_classification,
      inherited_from: [],
      sources_redacted: true,
    },
  })
  await wrapper.get('a').trigger('focus')
  expect(wrapper.get('[role="tooltip"]').text()).toContain('Direct and inherited assignment')
  expect(wrapper.get('[role="tooltip"]').text()).toContain(
    'Some inheritance sources are not available',
  )
  await wrapper.setProps({
    code: 'UNCLASSIFIED',
    result: {
      ...resolved,
      direct_classification: null,
      effective_classification: { code: 'UNCLASSIFIED', rank: null },
      is_inherited: false,
      inherited_from: [],
    },
  })
  await wrapper.get('.classification-badge').trigger('focus')
  expect(wrapper.get('[role="tooltip"]').text()).toContain(
    'No direct or inherited classification applies',
  )
})
it('loads source details only on inspection and permits retry after failure', async () => {
  // Discovery does not issue a provenance request for every rendered result row.
  vi.mocked(api.getEffectiveClassification)
    .mockRejectedValueOnce(new Error('Unavailable'))
    .mockResolvedValueOnce(resolved)
  const wrapper = mount(ClassificationBadge, {
    props: { code: 'CONFIDENTIAL', linked: true, target },
  })
  wrappers.push(wrapper)
  expect(api.getEffectiveClassification).not.toHaveBeenCalled()
  await wrapper.get('a').trigger('focus')
  await flushPromises()
  expect(wrapper.get('[role="tooltip"]').text()).toContain('Assignment details are unavailable')
  window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
  await flushPromises()
  await wrapper.get('a').trigger('focus')
  await flushPromises()
  expect(wrapper.get('[role="tooltip"]').text()).toContain('Database: Customer Analytics')
})

it('keeps one explanation open and prevents Escape from opening a badge exposed underneath', async () => {
  // Dismissing a hover panel must last until deliberate pointer movement, while focus still works.
  const first = mount(ClassificationBadge, {
    props: { code: 'CONFIDENTIAL', linked: true, result: resolved },
  })
  const second = mount(ClassificationBadge, {
    props: { code: 'CONFIDENTIAL', linked: true, result: resolved },
  })
  wrappers.push(first, second)
  await first.get('a').trigger('mouseenter')
  await second.get('a').trigger('mouseenter')
  expect(first.get('a').attributes('aria-describedby')).toBeUndefined()
  expect(second.get('a').attributes('aria-describedby')).toBeDefined()
  window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
  await flushPromises()
  await first.get('a').trigger('mouseenter')
  expect(first.get('a').attributes('aria-describedby')).toBeUndefined()
  window.dispatchEvent(new MouseEvent('pointermove'))
  await first.get('a').trigger('mouseenter')
  expect(first.get('a').attributes('aria-describedby')).toBeDefined()
})

it('keeps sidebar classification evidence available through a read-only disclosure', async () => {
  // Compact Asset context distinguishes effective and direct labels without dropping inherited sources.
  const wrapper = mount(ClassificationCard, {
    props: {
      target,
      entityName: 'Customers',
      assetType: 'table',
      result: resolved,
      loading: false,
      error: '',
      sidebar: true,
    },
  })
  wrappers.push(wrapper)
  expect(wrapper.get('.classification-levels').text()).toContain('Effective')
  expect(wrapper.findAll('.classification-levels [data-classification]')).toHaveLength(2)
  expect(wrapper.find('a[href="#assets/8"]').exists()).toBe(false)
  const action = wrapper.get('button[aria-label="View classification details"]')
  expect(action.attributes('aria-expanded')).toBe('false')
  await action.trigger('click')
  expect(action.attributes('aria-expanded')).toBe('true')
  expect(wrapper.get('a[href="#assets/8"]').text()).toContain('Customer Analytics')
  expect(wrapper.text()).not.toContain('Manage classification')
  await action.trigger('click')
  expect(wrapper.find('a[href="#assets/8"]').exists()).toBe(false)
})

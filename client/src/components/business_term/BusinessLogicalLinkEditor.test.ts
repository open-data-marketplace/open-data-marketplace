import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, expect, it, vi } from 'vitest'
import Editor from './BusinessLogicalLinkEditor.vue'
import AppSelect from '../shared/AppSelect.vue'
import type { BusinessTerm } from '../../services/businessTerms'
import { ApiError } from '../../services/auth'
import {
  getBusinessLogicalEditor,
  searchBusinessLogicalOptions,
  updateBusinessLogicalLink,
} from '../../services/businessLogicalLinks'
import { resolveUnsavedDecision } from '../../composables/useUnsavedChanges'

vi.mock('../../services/businessLogicalLinks', () => ({
  getBusinessLogicalEditor: vi.fn(),
  searchBusinessLogicalOptions: vi.fn(),
  updateBusinessLogicalLink: vi.fn(),
}))
const term = { id: 101, kind: 'business_object' } as BusinessTerm
const state = {
  version: 'a'.repeat(64),
  model: {
    id: 3,
    name: 'Customer Model',
    kind: 'logical_data_model' as const,
    model_id: 3,
    context: 'CUSTOMER',
  },
  logical: {
    id: 11,
    name: 'Customer',
    kind: 'logical_entity' as const,
    model_id: 3,
    context: 'Customer Model · CUSTOMER',
  },
  logical_count: 1,
}
beforeEach(() => {
  // Every business editor starts with a clean canonical selection and no pending navigation decision.
  vi.mocked(getBusinessLogicalEditor).mockReset().mockResolvedValue(state)
  vi.mocked(searchBusinessLogicalOptions).mockReset().mockResolvedValue([])
  vi.mocked(updateBusinessLogicalLink).mockReset().mockResolvedValue(state)
  resolveUnsavedDecision(false)
})
it('restores model scope and requires a reviewed target after scope changes', async () => {
  // The scope filters the lookup but cannot silently retire the existing logical representation.
  const page = mount(Editor, { props: { term } })
  await flushPromises()
  expect(page.findAllComponents(AppSelect)[0]?.props()).toMatchObject({ modelValue: 3 })
  expect(page.findAllComponents(AppSelect)[1]?.props()).toMatchObject({
    modelValue: 11,
    label: 'Logical Entity',
  })
  page.findAllComponents(AppSelect)[0]?.vm.$emit('update:modelValue', 4)
  await flushPromises()
  expect(page.findAllComponents(AppSelect)[1]?.props()).toMatchObject({ modelValue: null })
  expect(page.get('button[type="submit"]').attributes('disabled')).toBeDefined()
  const targetProps = page.findAllComponents(AppSelect)[1]?.props() as {
    remoteSearch: (query: string) => Promise<unknown>
  }
  await targetProps.remoteSearch('Policy')
  expect(searchBusinessLogicalOptions).toHaveBeenLastCalledWith(
    101,
    'logical',
    'Policy',
    undefined,
    4,
  )
  page.findAllComponents(AppSelect)[1]?.vm.$emit('update:modelValue', 12)
  await flushPromises()
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(updateBusinessLogicalLink).toHaveBeenCalledWith(101, {
    version: state.version,
    logical_concept_id: 12,
    logical_model_id: 4,
  })
  expect(page.emitted('busy')).toEqual([[true], [false]])
  expect(page.get('[role="status"]').text()).toContain('Logical representation saved')
  page.unmount()
})
it('uses the Attribute level and resolves multiple legacy links explicitly', async () => {
  // Multiple canonical mappings are shown as ambiguity until an author chooses one or No link.
  vi.mocked(getBusinessLogicalEditor).mockResolvedValue({
    ...state,
    model: null,
    logical: null,
    logical_count: 2,
  })
  const page = mount(Editor, { props: { term: { ...term, kind: 'business_attribute' } } })
  await flushPromises()
  expect(page.text()).toContain('2 current links')
  expect(page.findAllComponents(AppSelect)[1]?.props()).toMatchObject({
    label: 'Logical Attribute',
  })
  page.findAllComponents(AppSelect)[1]?.vm.$emit('update:modelValue', null)
  await flushPromises()
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(updateBusinessLogicalLink).toHaveBeenCalledWith(101, {
    version: state.version,
    logical_concept_id: null,
  })
  page.unmount()
})
it('keeps failed selections and blocks a stale save until links are reloaded', async () => {
  // A conflict never overwrites a link edited from the logical side.
  vi.mocked(updateBusinessLogicalLink).mockRejectedValue(new ApiError('Changed elsewhere', 409))
  const page = mount(Editor, { props: { term } })
  await flushPromises()
  page.findAllComponents(AppSelect)[1]?.vm.$emit('update:modelValue', null)
  await flushPromises()
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(page.get('[role="alert"]').text()).toContain('Changed elsewhere')
  expect(page.get('button[type="submit"]').attributes('disabled')).toBeDefined()
  expect(page.findAllComponents(AppSelect)[1]?.props()).toMatchObject({ modelValue: null })
  page.unmount()
})
it('ignores reads and saves that finish after leaving the business editor', async () => {
  // Requests cannot update notices or busy state on a subsequently opened business concept.
  let finish: ((value: typeof state) => void) | undefined
  vi.mocked(updateBusinessLogicalLink).mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve
      }),
  )
  const busy = vi.fn()
  const page = mount(Editor, { props: { term, onBusy: busy } })
  await flushPromises()
  page.findAllComponents(AppSelect)[1]?.vm.$emit('update:modelValue', null)
  await flushPromises()
  await page.get('form').trigger('submit')
  page.unmount()
  finish?.(state)
  await flushPromises()
  expect(busy.mock.calls).toEqual([[true]])
})

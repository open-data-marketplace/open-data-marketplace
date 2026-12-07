import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, expect, it, vi } from 'vitest'
import Editor from './LogicalConceptLinkEditor.vue'
import AppSelect from '../shared/AppSelect.vue'
import { ApiError } from '../../services/auth'
import {
  getLogicalLinkEditor,
  searchLogicalLinkOptions,
  updateLogicalLinks,
} from '../../services/logicalDataModels'
import { resolveUnsavedDecision, unsavedDecision } from '../../composables/useUnsavedChanges'
import type { LogicalLinkEditor } from '../../services/generated/logical_link_editor'

vi.mock('../../services/logicalDataModels', () => ({
  getLogicalLinkEditor: vi.fn(),
  searchLogicalLinkOptions: vi.fn(),
  updateLogicalLinks: vi.fn(),
}))
const state: LogicalLinkEditor = {
  row_version: 4,
  business_count: 1,
  physical_count: 1,
  business: {
    id: 101,
    name: 'Customer',
    kind: 'business_object',
    context: 'Customer collection',
    qualified_name: null,
  },
  physical: {
    id: 401,
    name: 'customer_master',
    kind: 'table',
    context: 'CRM',
    qualified_name: 'crm.customer_master',
  },
}
beforeEach(() => {
  // Each editor opens cleanly against a known reviewed version.
  vi.mocked(getLogicalLinkEditor).mockReset().mockResolvedValue(state)
  vi.mocked(searchLogicalLinkOptions).mockReset().mockResolvedValue([])
  vi.mocked(updateLogicalLinks).mockReset().mockResolvedValue(state)
  window.history.replaceState(null, '', '/#logical-data-models/3/entities/11/edit')
})
it('edits two links with separate scope filters and submits no imported properties', async () => {
  // Imported fields are not represented by writable inputs or mutation properties.
  const page = mount(Editor, { props: { modelId: 3, conceptId: 11, kind: 'entities' } })
  await flushPromises()
  const selects = page.findAllComponents(AppSelect)
  expect(selects).toHaveLength(5)
  expect(page.findAll('input, textarea')).toHaveLength(0)
  expect(page.get('button[type="submit"]').attributes('disabled')).toBeDefined()
  selects[1]?.vm.$emit('update:modelValue', 102)
  await flushPromises()
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(updateLogicalLinks).toHaveBeenCalledWith(3, 'entities', 11, {
    row_version: 4,
    business_term_id: 102,
    asset_id: 401,
  })
  expect(window.location.hash).toBe('#logical-data-models/3/entities/11')
  page.unmount()
})
it('requires both ambiguous legacy selections to be reviewed explicitly', async () => {
  // Choosing No link is explicit even when several previous mappings made the initial draft blank.
  vi.mocked(getLogicalLinkEditor).mockResolvedValue({
    ...state,
    business: null,
    physical: null,
    business_count: 2,
    physical_count: 3,
  })
  const page = mount(Editor, { props: { modelId: 3, conceptId: 11, kind: 'entities' } })
  await flushPromises()
  expect(page.text()).toContain('2 current links')
  const selects = page.findAllComponents(AppSelect)
  selects[1]?.vm.$emit('update:modelValue', null)
  await flushPromises()
  expect(page.get('button[type="submit"]').attributes('disabled')).toBeDefined()
  selects[4]?.vm.$emit('update:modelValue', 401)
  await flushPromises()
  expect(page.get('button[type="submit"]').attributes('disabled')).toBeUndefined()
  page.unmount()
})
it('retains selections after a conflict and protects Cancel with the existing draft guard', async () => {
  // Failed saves never replace the reviewed version or discard the chosen targets.
  vi.mocked(updateLogicalLinks).mockRejectedValue(new ApiError('Changed elsewhere', 409))
  const page = mount(Editor, { props: { modelId: 3, conceptId: 11, kind: 'entities' } })
  await flushPromises()
  page.findAllComponents(AppSelect)[4]?.vm.$emit('update:modelValue', null)
  await flushPromises()
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(page.get('[role="alert"]').text()).toContain('Changed elsewhere')
  expect(page.findAllComponents(AppSelect)[4]?.props()).toMatchObject({ modelValue: null })
  expect(page.get('button[type="submit"]').attributes('disabled')).toBeDefined()
  await page
    .findAll('button')
    .find((button) => button.text() === 'Cancel')
    ?.trigger('click')
  expect(unsavedDecision.value).not.toBeNull()
  resolveUnsavedDecision(false)
  await flushPromises()
  expect(window.location.hash).toContain('/edit')
  page.unmount()
})
it('ends a closed editor without navigating after its save completes', async () => {
  // Leaving a saving page invalidates its continuation even if a transport later finishes.
  let finish: ((value: LogicalLinkEditor) => void) | undefined
  vi.mocked(updateLogicalLinks).mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve
      }),
  )
  const page = mount(Editor, { props: { modelId: 3, conceptId: 31, kind: 'attributes' } })
  await flushPromises()
  page.findAllComponents(AppSelect)[1]?.vm.$emit('update:modelValue', null)
  await flushPromises()
  await page.get('form').trigger('submit')
  page.unmount()
  window.location.hash = 'discover'
  finish?.(state)
  await flushPromises()
  expect(window.location.hash).toBe('#discover')
})

it('clears dependent choices and requires a reviewed target after a scope change', async () => {
  // Database/Schema filters scope lookup requests and never silently save a physical unlink.
  const page = mount(Editor, { props: { modelId: 3, conceptId: 11, kind: 'entities' } })
  await flushPromises()
  const database = page.findAllComponents(AppSelect)[2]
  database?.vm.$emit('update:modelValue', 501)
  await flushPromises()
  expect(page.findAllComponents(AppSelect)[3]?.props()).toMatchObject({ modelValue: null })
  expect(page.findAllComponents(AppSelect)[4]?.props()).toMatchObject({ modelValue: null })
  expect(page.text()).toContain('Scope changed')
  expect(page.get('button[type="submit"]').attributes('disabled')).toBeDefined()
  page.findAllComponents(AppSelect)[3]?.vm.$emit('update:modelValue', 601)
  await flushPromises()
  page.findAllComponents(AppSelect)[4]?.vm.$emit('update:modelValue', 402)
  await flushPromises()
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(updateLogicalLinks).toHaveBeenLastCalledWith(3, 'entities', 11, {
    row_version: 4,
    business_term_id: 101,
    asset_id: 402,
    database_id: 501,
    schema_id: 601,
  })
  page.unmount()
})
it('requires an existing View link to be explicitly replaced or cleared', async () => {
  // Legacy metadata remains reviewable even though new Entity links accept Tables only.
  vi.mocked(getLogicalLinkEditor).mockResolvedValue({
    ...state,
    physical: { ...state.physical!, kind: 'view' },
  })
  const page = mount(Editor, { props: { modelId: 3, conceptId: 11, kind: 'entities' } })
  await flushPromises()
  expect(page.text()).toContain('Views cannot be linked')
  page.findAllComponents(AppSelect)[1]?.vm.$emit('update:modelValue', 102)
  await flushPromises()
  expect(page.get('button[type="submit"]').attributes('disabled')).toBeDefined()
  page.findAllComponents(AppSelect)[4]?.vm.$emit('update:modelValue', null)
  await flushPromises()
  expect(page.get('button[type="submit"]').attributes('disabled')).toBeUndefined()
  page.unmount()
})

it('scopes business lookup and requires an explicit choice after changing Collection', async () => {
  // A changed Collection must never silently retire the existing Business representation.
  const page = mount(Editor, { props: { modelId: 3, conceptId: 11, kind: 'entities' } })
  await flushPromises()
  page.findAllComponents(AppSelect)[0]?.vm.$emit('update:modelValue', 701)
  await flushPromises()
  expect(page.findAllComponents(AppSelect)[1]?.props()).toMatchObject({ modelValue: null })
  expect(page.text()).toContain('Scope changed. Choose a Business Object')
  expect(page.get('button[type="submit"]').attributes('disabled')).toBeDefined()
  const businessProps = page.findAllComponents(AppSelect)[1]?.props() as {
    remoteSearch: (query: string) => Promise<unknown>
  }
  const search = businessProps.remoteSearch
  await search?.('Customer')
  expect(searchLogicalLinkOptions).toHaveBeenLastCalledWith(
    3,
    'entities',
    11,
    'business',
    'Customer',
    undefined,
    { collectionId: 701 },
  )
  page.findAllComponents(AppSelect)[1]?.vm.$emit('update:modelValue', 102)
  await flushPromises()
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(updateLogicalLinks).toHaveBeenLastCalledWith(3, 'entities', 11, {
    row_version: 4,
    business_term_id: 102,
    asset_id: 401,
    collection_id: 701,
  })
  page.unmount()
})

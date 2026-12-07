import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import Page from './LogicalConceptDetailPage.vue'
import { ApiError } from '../../services/auth'
import { getLogicalConceptDetail, listLogicalAttributes } from '../../services/logicalDataModels'
import type { LogicalEntityDetail } from '../../services/generated/logical_entity_detail'
import type { LogicalAttributeDetail } from '../../services/generated/logical_attribute_detail'
import type { LogicalAttributeBrowsePage } from '../../services/generated/logical_attribute_browse_page'
import fixtures from '../../../e2e/fixtures/logical-detail-responses.json'

vi.mock('../../services/logicalDataModels', () => ({
  getLogicalConceptDetail: vi.fn(),
  listLogicalAttributes: vi.fn(),
}))
const entity = fixtures.entity as LogicalEntityDetail
const attribute = fixtures.attribute as LogicalAttributeDetail
const attributes = fixtures.attributes as LogicalAttributeBrowsePage
beforeEach(() => {
  // Each visit starts with a published Entity and one explicit implementation at either level.
  vi.mocked(getLogicalConceptDetail).mockReset().mockResolvedValue(entity)
  vi.mocked(listLogicalAttributes).mockReset().mockResolvedValue(attributes)
})
afterEach(() => vi.restoreAllMocks())
it('frames Entity facts with model styling and links to the Attribute and mapped records', async () => {
  // The detail provides navigation without adding management actions or graph content.
  const page = mount(Page, { props: { modelId: 3, conceptId: 11, kind: 'entities' } })
  await flushPromises()
  expect(page.get('[data-hero-family]').attributes('data-hero-family')).toBe('logical-data-model')
  expect(page.get('[data-breadcrumb-placement]').attributes('data-breadcrumb-placement')).toBe(
    'integrated',
  )
  expect(page.get('h1').text()).toBe('Customer')
  expect(page.get('a[href="#logical-data-models/3/attributes/31"]').text()).toBe(
    'Customer identifier',
  )
  expect(page.get('a[href="#business-terms/101"]').text()).toBe('Customer')
  expect(page.get('a[href="#assets/401"]').text()).toBe('customer_master')
  expect(page.text()).toContain('Customer management')
  expect(
    page.findAll('button').some((button) => /Create|Edit|Data Explorer/.test(button.text())),
  ).toBe(false)
  expect(page.text()).not.toContain('Data Explorer')
  page.unmount()
})
it('renders independent Attribute flags and zero values and links back to its Entity', async () => {
  // An Attribute can be mandatory or identifying independently of its other stored flags.
  vi.mocked(getLogicalConceptDetail).mockResolvedValue(attribute)
  const page = mount(Page, { props: { modelId: 3, conceptId: 31, kind: 'attributes' } })
  await flushPromises()
  const properties = page.get('section[aria-label="Attribute properties"]')
  expect(properties.text()).toContain('Precision0')
  expect(properties.text()).toContain('GDPR ratingNot specified')
  expect(properties.get('[aria-label="Primary identifier"]').text()).toBe('PK')
  expect(properties.get('a').attributes('href')).toBe('#logical-data-models/3/entities/11')
  expect(listLogicalAttributes).not.toHaveBeenCalled()
  page.unmount()
})
it('shows unavailable and empty mappings explicitly and supports retry', async () => {
  // A missing or hidden identity must not show stale catalogue information.
  vi.mocked(getLogicalConceptDetail).mockRejectedValueOnce(new ApiError('Missing', 404))
  const page = mount(Page, { props: { modelId: 3, conceptId: 11, kind: 'entities' } })
  await flushPromises()
  expect(page.get('[role="alert"]').text()).toContain('not found')
  vi.mocked(getLogicalConceptDetail).mockResolvedValue({
    ...entity,
    business_mappings: { ...entity.business_mappings, items: [], total: 0 },
  })
  await page.get('button').trigger('click')
  await flushPromises()
  expect(page.text()).toContain('No readable active business mappings')
  page.unmount()
})
it('keeps paging independent and ignores a response from an earlier record', async () => {
  // Route changes invalidate even an adapter response that completes after cancellation.
  let finish: ((value: LogicalEntityDetail) => void) | undefined
  vi.mocked(getLogicalConceptDetail).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve
      }),
  )
  const page = mount(Page, { props: { modelId: 3, conceptId: 11, kind: 'entities' } })
  vi.mocked(getLogicalConceptDetail).mockResolvedValue(attribute)
  await page.setProps({ conceptId: 31, kind: 'attributes' })
  await flushPromises()
  finish?.(entity)
  await flushPromises()
  expect(page.get('h1').text()).toBe('Customer identifier')
  page.unmount()
})
it('paginates explicit mappings without changing the selected Entity', async () => {
  // Separate mapping offsets prevent business pagination from moving physical implementations.
  vi.mocked(getLogicalConceptDetail).mockResolvedValue({
    ...entity,
    business_mappings: { ...entity.business_mappings, total: 11 },
  })
  const page = mount(Page, { props: { modelId: 3, conceptId: 11, kind: 'entities' } })
  await flushPromises()
  const next = page
    .get('section[aria-label="Business context"]')
    .findAll('button')
    .find((button) => button.text() === 'Next')
  await next?.trigger('click')
  await flushPromises()
  expect(getLogicalConceptDetail).toHaveBeenLastCalledWith(
    3,
    'entities',
    11,
    10,
    0,
    expect.any(AbortSignal),
  )
  expect(listLogicalAttributes).toHaveBeenCalledTimes(1)
  page.unmount()
})

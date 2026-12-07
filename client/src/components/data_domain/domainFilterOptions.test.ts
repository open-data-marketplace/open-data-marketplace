import { expect, it } from 'vitest'
import { domainFilterOptions } from './domainFilterOptions'

it('aggregates direct parent and descendant Product counts once across every level', () => {
  const domains = [
    { id: 1, name: 'Parent' },
    { id: 2, name: 'Child', parent_domain_id: 1 },
    { id: 3, name: 'Grandchild', parent_domain_id: 2 },
    { id: 4, name: 'Other' },
  ]
  const options = domainFilterOptions(
    domains,
    new Map([
      [1, 2],
      [2, 3],
      [3, 5],
      [4, 7],
    ]),
  )
  expect(options.find((option) => option.value === '1')?.count).toBe(10)
  expect(options.find((option) => option.value === '2')?.count).toBe(8)
  expect(options.find((option) => option.value === '3')?.count).toBe(5)
  expect(options.find((option) => option.value === '4')?.count).toBe(7)
  expect(domainFilterOptions(domains).every((option) => option.count === undefined)).toBe(true)
})

it('keeps several hundred domains reachable and bounds malformed count aggregation', () => {
  const domains = Array.from({ length: 600 }, (_, index) => ({
    id: index + 1,
    name: `Domain ${index}`,
    parent_domain_id: index ? 1 : 2,
  }))
  const options = domainFilterOptions(domains, new Map(domains.map((domain) => [domain.id, 1])))
  expect(options).toHaveLength(600)
  expect(options.find((option) => option.value === '2')?.count).toBe(600)
  expect(options.find((option) => option.value === '1')?.count).toBe(599)
})

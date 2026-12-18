import { expect, it } from 'vitest'
import { technicalDestination, sourceRoute, createSource, sourceList } from './destinations'

it.each([
  'overview',
  'catalog-mapping',
  'catalogs',
  'databases',
  'tables',
  'columns',
  'relationships',
  'history',
  'settings',
  'edit',
  'filter-groups',
  'mapping-catalogs',
  'marketplace-catalogs',
  'reconciliation',
] as const)('round trips the %s source tab', (source) => {
  // Bookmarks can spell out overview even though the catalogue emits the shorter URL.
  const path = 'admin/technical-metadata/source-systems/17'
  expect(sourceRoute(17, source)).toBe(source === 'overview' ? path : path + '/' + source)
  expect(technicalDestination(sourceRoute(17, source))).toEqual({
    tab: 'source-systems',
    id: 17,
    creating: false,
    source,
  })
  expect(technicalDestination(path + '/' + source)).toEqual(
    technicalDestination(sourceRoute(17, source)),
  )
})

it('distinguishes browsing, creating and other administrative sections', () => {
  // The list and the editor have no existing source ID, but only one requires create access.
  expect(technicalDestination(sourceList)).toMatchObject({ creating: false, id: 0 })
  expect(technicalDestination(createSource)).toMatchObject({ creating: true, id: 0 })
  for (const tab of [
    'move-assets',
    'scan-queue',
    'metamodel-overview',
    'asset-types',
    'relationship-types',
    'attribute-definitions',
  ])
    expect(technicalDestination('admin/technical-metadata/' + tab)?.tab).toBe(tab)
})

it.each([
  '/',
  '/create/edit',
  '/1/',
  '/1/history/edit',
  '/1/unknown',
  '/1/constructor',
  '/-1',
  '/abc',
  '//edit',
])('rejects malformed source suffix %s', (suffix) => {
  // Unknown paths must reach the missing page rather than an authorized fallback.
  expect(technicalDestination(sourceList + suffix)).toBeNull()
})

import { expect, it, vi } from 'vitest'
import { request } from '../../services/auth'
import { assetTypeIcon } from '../shared/assetTypeIcons'
import { assetPath, searchScopeOptions } from './mappingOptions'

vi.mock('../../services/auth', () => ({ request: vi.fn() }))

it('preserves qualified names and ordered nested paths without missing parents', () => {
  // Qualified paths take precedence over individual ancestor names.
  const parents = [{ name: 'warehouse' }, null, {}, { name: 'reporting' }]
  expect(assetPath({ parents })).toBe('warehouse / reporting')
  expect(assetPath({ parents, qualified_name: 'db.table' })).toBe('db.table')
  expect(assetPath({ parents: null })).toBe('')
})

it.each([
  ['physical', 'logical-data-models'],
  ['glossary', 'glossaries'],
] as const)(
  'maps %s asset results in server order with an abortable request',
  async (kind, root) => {
    // A stale type does not drop the asset or borrow the previous row's icon.
    const signal = new AbortController().signal
    vi.mocked(request)
      .mockResolvedValueOnce({ items: [{ id: 5, code: 'table', name: 'Table' }] })
      .mockResolvedValueOnce({
        items: [
          {
            id: 9,
            asset_type_id: 5,
            display_name: 'Orders',
            external_qualified_name: 'db.orders',
            source_system_id: 3,
          },
          { id: 4, asset_type_id: 8, name: 'old' },
        ],
      })
    const options = await searchScopeOptions(kind, 1, 'a & b', signal)
    expect(request).toHaveBeenLastCalledWith(
      '/' + root + '/1/ai-mapping-analyses/available-assets?search=a+%26+b&limit=20',
      'GET',
      undefined,
      undefined,
      signal,
    )
    expect(options).toEqual([
      {
        value: 9,
        label: 'Orders',
        badge: 'Table',
        description: 'db.orders · Source system #3',
        icon: assetTypeIcon('table'),
      },
      {
        value: 4,
        label: 'old',
        badge: undefined,
        description: 'Asset #4',
        icon: assetTypeIcon(''),
      },
    ])
  },
)

it('preserves models with no scope description', async () => {
  // Collection analysis searches logical models without fetching asset types.
  const signal = new AbortController().signal
  vi.mocked(request).mockResolvedValueOnce([{ id: 6, name: 'Billing', context: null }])
  expect(await searchScopeOptions('collection', 4, 'bill', signal)).toEqual([
    { value: 6, label: 'Billing', description: '', badge: 'Logical data model' },
  ])
  expect(request).toHaveBeenLastCalledWith(
    '/collections/4/ai-mapping-analyses/available-models?search=bill',
    'GET',
    undefined,
    undefined,
    signal,
  )
})

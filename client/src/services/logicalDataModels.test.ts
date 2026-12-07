import { describe, expect, it, vi } from 'vitest'
import { request } from './auth'
import {
  getLogicalDataModelDiagram,
  deleteLogicalDataModel,
  listLogicalDataModels,
  listLogicalEntities,
  listLogicalAttributes,
  listLogicalModelAttributes,
} from './logicalDataModels'

vi.mock('./auth', () => ({ request: vi.fn() }))

describe('Logical Data Model browse API client', () => {
  it('deletes the selected model without expecting a response body', async () => {
    await deleteLogicalDataModel(7)
    expect(request).toHaveBeenCalledWith('/logical-data-models/7', 'DELETE')
  })
  it('combines model-wide Attribute filters and forwards cancellation', async () => {
    const signal = new AbortController().signal
    await listLogicalModelAttributes(
      7,
      { search: 'name & code', entityId: 11, identifier: 'both', offset: 10, limit: 10 },
      signal,
    )
    expect(request).toHaveBeenCalledWith(
      '/logical-data-models/7/attributes?search=name+%26+code&entity_id=11&identifier=both&offset=10&limit=10',
      'GET',
      undefined,
      undefined,
      signal,
    )
  })
  it('loads one selected entity’s attributes with server search and paging', async () => {
    const signal = new AbortController().signal
    await listLogicalAttributes(11, { search: 'ID', offset: 25, limit: 25 }, signal)
    expect(request).toHaveBeenCalledWith(
      '/logical-entities/11/attributes?search=ID&offset=25&limit=25',
      'GET',
      undefined,
      undefined,
      signal,
    )
  })
  it('fetches one bounded graph with optional external expansion and cancellation', async () => {
    const signal = new AbortController().signal
    await getLogicalDataModelDiagram(7, true, signal)
    expect(vi.mocked(request)).toHaveBeenCalledWith(
      '/logical-data-models/7/diagram?include_external=true',
      'GET',
      undefined,
      undefined,
      signal,
    )
  })
  it('sends bounded model search and supported filters to the generated API contract', async () => {
    await listLogicalDataModels({
      search: 'party',
      domain: 'unassigned',
      status: 'published',
      offset: 25,
      limit: 25,
    })

    expect(vi.mocked(request)).toHaveBeenCalledWith(
      '/logical-data-models?search=party&domain=unassigned&status=published&offset=25&limit=25',
      'GET',
      undefined,
      undefined,
      undefined,
    )
  })

  it('keeps entity search, ordering and pagination within its selected model', async () => {
    const signal = new AbortController().signal
    await listLogicalEntities(
      42,
      {
        search: 'customer',
        sortBy: 'name',
        sortDirection: 'desc',
        offset: 25,
        limit: 25,
      },
      signal,
    )

    expect(vi.mocked(request)).toHaveBeenCalledWith(
      '/logical-data-models/42/entities?search=customer&sort_by=name&sort_direction=desc&offset=25&limit=25',
      'GET',
      undefined,
      undefined,
      signal,
    )
  })
})

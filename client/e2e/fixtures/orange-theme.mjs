import { readFile } from 'node:fs/promises'
import vm from 'node:vm'
import { uxCatalogue } from './ux-regression.mjs'

// Extend the October audit's recorded projections; no inspection request reaches live APIs.
const responses = {}
for (const file of ['page-header-responses.json', 'hero-responses.json'])
  Object.assign(responses, JSON.parse(await readFile(new URL(file, import.meta.url), 'utf8')))
// Clean checkouts use the versioned fixtures; an explicitly supplied capture can extend an audit.
if (process.env.ORANGE_THEME_NATIVE_RESPONSES)
  Object.assign(
    responses,
    JSON.parse(await readFile(process.env.ORANGE_THEME_NATIVE_RESPONSES, 'utf8')),
  )

const byPath = new Map()
for (const [key, value] of Object.entries(responses))
  if (key.startsWith('GET ') && !byPath.has(key.slice(4).split('?')[0]))
    byPath.set(key.slice(4).split('?')[0], value)
const contractSource = await readFile(
  new URL('../data_use_contract/data-use-contract-submitted.spec.mjs', import.meta.url),
  'utf8',
)
const contract = vm.runInNewContext(
  contractSource.slice(
    contractSource.indexOf('const user ='),
    contractSource.indexOf('async function setup'),
  ) + ';contract()',
)
const taskSource = await readFile(new URL('../tasks/my-tasks.spec.mjs', import.meta.url), 'utf8')
const taskData = vm.runInNewContext(
  taskSource.slice(taskSource.indexOf('const user ='), taskSource.indexOf('async function setup')) +
    ';({tasks:tasks(3)})',
)
export async function orangeCatalogue(page) {
  // Keep unknown requests isolated and recorded through the existing UX regression transport.
  const state = await uxCatalogue(page, { preset: 'orange' })
  await page.route('**/api/**', async (route) => {
    const req = route.request(),
      url = new URL(req.url()),
      name = url.pathname
    if (req.method() !== 'GET') return route.fallback()
    if (name === '/api/authorization/capabilities/domains')
      return route.fulfill({
        json: {
          resource_type: url.searchParams.get('resource_type'),
          items: url.searchParams.getAll('domain_ids').map((id) => ({
            resource_id: Number(id),
            capabilities: { create: true, edit: true, manage_ownership: true, certify: true },
          })),
        },
      })
    if (
      name === '/api/data-products/discovery' ||
      name.includes('/authorization/') ||
      name.includes('/favorites/') ||
      name === '/api/glossaries/32/graph'
    )
      return route.fallback()
    let response = responses[`GET ${name}${url.search}`] ?? byPath.get(name)
    const project = (body) => {
      response = { status: 200, body }
    }
    if (name === '/api/data-use-contracts/42') project(contract)
    if (name === '/api/data-use-contracts' && !response)
      project({ items: [contract], total: 1, page: 1, page_size: 10, total_pages: 1 })
    if (name === '/api/data-use-contracts/summary')
      project({
        total: 1,
        proposed: 0,
        approved: 0,
        rejected: 1,
        implemented: 0,
        newly_requested: 0,
        rejected_last_30_days: 1,
      })
    if (name === '/api/data-use-contracts/pending-reviews/me')
      project({ items: taskData.tasks, total: 3, page: 1, page_size: 5, total_pages: 1 })
    if (name === '/api/data-use-contracts/reviews/me/summary')
      project({ pending: 3, approved: 1, rejected: 1, completed_by_me: 2 })
    if (name === '/api/data-products/ownership-tasks/me/summary') project({ open: 1, completed: 0 })
    if (name === '/api/data-products/ownership-tasks/me')
      project({ items: [{ id: 18, name: 'Customer Master', domain_name: 'Customer' }], total: 1 })
    if (name === '/api/tags')
      project({ items: [responses['GET /api/tags/5'].body], total: 1, offset: 0, limit: 8 })
    if (name === '/api/marketplace-activities/recent' || name === '/api/agent/conversations')
      project([])
    if (name === '/api/marketplace-activities/feed')
      project({
        items: [],
        total: 0,
        summary: { views: 0, opens: 0, favorites: 0, search_clicks: 0 },
      })
    if (name === '/api/data-assets/425/edit') {
      const asset = responses['GET /api/assets/425?include_relationships=false'].body
      project({
        id: 425,
        name: asset.name,
        display_name: asset.display_name,
        external_qualified_name: asset.external_qualified_name,
        asset_type: asset.asset_type,
        source_system: asset.source_system,
        status: asset.status,
        description: asset.description,
        owner: null,
        updated_at: asset.updated_at,
      })
    }
    if (name === '/api/data-products/1/available-assets')
      project({ items: [], total: 0, offset: 0, limit: 25 })
    if (/\/api\/users\/61\/owned-entities/.test(name))
      project({
        collection: url.searchParams.get('collection'),
        items: [],
        total: 0,
        offset: 0,
        limit: 25,
      })
    if (name === '/api/assets/425/lineage/write-access') project(true)
    if (name === '/api/lineage/assets')
      project({
        items: [responses['GET /api/assets/425?include_relationships=false'].body],
        total: 1,
      })
    if (response) return route.fulfill({ status: response.status, json: response.body })
    return route.fallback()
  })
  return state
}

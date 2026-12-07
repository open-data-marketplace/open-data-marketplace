import { readFile } from 'node:fs/promises'
import brandingDefaults from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

// Extend the existing reviewed catalogue projections; no requests in these CI scenarios reach a backend.
const recorded = JSON.parse(
  await readFile(new URL('./page-header-responses.json', import.meta.url), 'utf8'),
)
const products =
  recorded['GET /api/data-products/discovery?search=&sort=name-asc&offset=0&limit=20'].body
const product = recorded['GET /api/data-products/1'].body
export async function uxCatalogue(page, { preset = brandingDefaults.preset } = {}) {
  const state = {
    failProducts: false,
    emptyProducts: false,
    holdProducts: false,
    failFavorite: false,
    failDelete: false,
    deleted: new Set(),
    favorites: new Set(),
    pending: [],
    unexpected: [],
  }
  const capabilities = {
    create: true,
    edit: true,
    delete: true,
    manage: true,
    manage_ownership: true,
    manage_assets: true,
    scan: true,
  }
  await page.clock.install({ time: new Date('2026-10-24T12:00:00Z') })
  await page.emulateMedia({ reducedMotion: 'reduce', colorScheme: 'light' })
  await page.route('**/api/**', async (route) => {
    const request = route.request(),
      url = new URL(request.url()),
      name = url.pathname.replace('/api', ''),
      method = request.method()
    // Mutations below are explicit in-memory fixtures. Unknown requests fail instead of touching live data.
    if (name === '/branding/public')
      return route.fulfill({ json: { ...brandingDefaults, preset, revision: 1 } })
    // The sample Asset has no linked Business Terms.
    if (method === 'GET' && name === '/assets/425/business-terms')
      return route.fulfill({ json: [] })
    // Recorded Product pages read a review summary without starting an AI review.
    if (name === '/data-products/1/reviews' && method === 'GET')
      return route.fulfill({ json: { items: [], latest_completed: null, active: null } })
    if (name === '/me/favorites/data-products') return route.fulfill({ json: [...state.favorites] })
    if (name.startsWith('/me/favorites/data-products/')) {
      if (state.failFavorite)
        return route.fulfill({ status: 503, json: { detail: 'Controlled favorite failure' } })
      const id = Number(name.split('/').at(-1))
      if (method === 'PUT') state.favorites.add(id)
      else if (method === 'DELETE') state.favorites.delete(id)
      return route.fulfill({ status: 204 })
    }
    if (name === '/data-products/1' && method === 'DELETE') {
      if (state.failDelete)
        return route.fulfill({ status: 409, json: { detail: 'This product is still referenced.' } })
      state.deleted.add(1)
      return route.fulfill({ status: 204 })
    }
    if (name === '/data-products/discovery') {
      if (state.holdProducts) await new Promise((resolve) => state.pending.push(resolve))
      if (state.failProducts)
        return route.fulfill({ status: 503, json: { detail: 'Controlled catalogue failure' } })
      const q = (url.searchParams.get('search') ?? '').toLowerCase()
      const items = state.emptyProducts
        ? []
        : products.items
            .filter(
              (item) =>
                !state.deleted.has(item.id) &&
                (!q || `${item.name} ${item.definition}`.toLowerCase().includes(q)),
            )
            .map((item) => ({
              ...item,
              // Catalogue row actions use server-projected capabilities, matching this administrator fixture.
              can_edit: true,
              can_delete: true,
              can_create_major: true,
              data_quality: item.data_quality ?? {
                score: null,
                rag_status: 'unknown',
                total_assets: 0,
                assessed_assets: 0,
                unassessed_assets: 0,
                asset_coverage: '0.00',
                coverage: '0.00',
                total_checks: 0,
                passed_checks: 0,
                warned_checks: 0,
                failed_checks: 0,
                error_checks: 0,
                last_assessed_at: null,
              },
            }))
      return route.fulfill({
        json: {
          ...products,
          items: items.slice(
            Number(url.searchParams.get('offset') ?? 0),
            Number(url.searchParams.get('offset') ?? 0) +
              Number(url.searchParams.get('limit') ?? 20),
          ),
          total: items.length,
          catalogue_total: state.emptyProducts ? 0 : products.items.length - state.deleted.size,
          quality_counts: products.quality_counts ?? {
            green: 0,
            amber: 0,
            red: 0,
            unknown: products.items.length,
          },
        },
      })
    }
    if (name.startsWith('/authorization/capabilities')) {
      const value = { ...capabilities, resource_type: url.searchParams.get('resource_type') }
      const ids = name.endsWith('/domains') ? 'domain_ids' : 'resource_ids'
      return route.fulfill({
        json:
          name.endsWith('/batch') || name.endsWith('/domains')
            ? {
                resource_type: value.resource_type,
                items: url.searchParams
                  .getAll(ids)
                  .map((id) => ({ resource_id: Number(id), capabilities: value })),
              }
            : value,
      })
    }
    if (name === '/classifications/effective/batch') {
      const data = JSON.parse(request.postData())
      const samples = Object.entries(recorded)
        .filter(([key]) => key.startsWith('POST /api/classifications/effective/batch'))
        .flatMap(([, value]) => value.body ?? [])
      return route.fulfill({
        json: data.targets
          .map((target) =>
            samples.find(
              (item) =>
                item.target_type === target.target_type && item.target_id === target.target_id,
            ),
          )
          .filter(Boolean),
      })
    }
    // The portfolio and detail pages now load strategic context through dedicated API contracts.
    if (name === '/use-cases/strategic-drivers') return route.fulfill({ json: [] })
    if (name === '/use-cases/overview')
      return route.fulfill({
        json: {
          items: [],
          total: 0,
          offset: 0,
          limit: 20,
          summary: {
            total_use_cases: 0,
            critical_use_cases: 0,
            critical_with_dq_risks: 0,
            expected_annual_value: {
              amount: null,
              currency: null,
              complete: false,
              eligible_benefits: 0,
              excluded_benefits: 0,
              use_cases_without_eligible_value: 0,
              reason: 'No annual value has been registered.',
            },
          },
        },
      })
    if (name === '/critical-data-elements')
      return route.fulfill({ json: { items: [], total: 0, offset: 0, limit: 10 } })
    if (name === '/critical-data-elements/statistics')
      return route.fulfill({ json: { total: 0, enterprise: 0, domain: 0, due_for_review: 0 } })
    if (name === '/critical-data-elements/options')
      return route.fulfill({ json: { enterprise: true, domains: [{ id: 11, name: 'Customer' }] } })
    if (name === '/users/search') return route.fulfill({ json: { items: [], total: 0 } })
    if (name === '/glossaries/32/graph') {
      const nodes = Array.from({ length: 6 }, (_, i) => ({
        id: 800 + i,
        name: ['Employee', 'Team', 'Position', 'Employment Contract', 'Work Location', 'Absence'][
          i
        ],
        definition_preview: 'Deterministic reviewed graph fixture.',
        glossary_id: 32,
        glossary_name: 'Workforce',
        published_revision_id: 900 + i,
        distance_from_root: 0,
        is_root: false,
        more_neighbors: 0,
      }))
      const edges = nodes.slice(1).map((node, i) => ({
        id: 900 + i,
        source_term_id: 800,
        target_term_id: node.id,
        relationship_type_id: 7,
        type_key: 'related_to',
        type_label: 'is related to',
        type_inverse_label: 'is related to',
        owning_glossary_id: 32,
        direction: 'outgoing',
      }))
      return route.fulfill({
        json: {
          mode: 'glossary_model',
          glossary_id: 32,
          nodes,
          edges,
          total_nodes: 6,
          total_edges: 5,
          page_size: 200,
          truncation: { truncated: false, reasons: [], next_cursor: null },
        },
      })
    }
    // Domain discovery counts published terms from every recorded Glossary.
    if (method === 'GET' && /^\/glossaries\/\d+\/terms$/.test(name)) {
      const glossaryId = Number(name.split('/')[2])
      const items = Object.entries(recorded)
        .filter(
          ([key, response]) =>
            /^GET \/api\/business-terms\/\d+$/.test(key) &&
            response.body.glossary_id === glossaryId,
        )
        .map(([, response]) => response.body)
      return route.fulfill({ json: { items, total: items.length, offset: 0, limit: 25 } })
    }
    if (name === '/data-products/1/available-business-terms') return route.fulfill({ json: [] })
    if (name === '/search') {
      const response = recorded['GET /api/search?q=customer'].body
      return route.fulfill({
        json: {
          ...response,
          query: url.searchParams.get('q'),
          results: [
            {
              id: 1,
              title: product.name,
              description: product.definition,
              entity_type: 'data_product',
              domain_id: 11,
              domain_name: 'Customer',
              status: 'published',
              owner_id: 122,
              owner_name: 'Emma van Dijk',
              entity_subtype: 'subject-oriented',
              updated_at: '2026-10-24T12:00:00Z',
            },
          ],
          total: 1,
          counts: { ...response.counts, data_products: 1 },
        },
      })
    }
    const key = `${method} ${url.pathname}${url.search}${method === 'POST' ? ' ' + request.postData() : ''}`
    const exact = recorded[key]
    const queryVariant =
      method === 'GET'
        ? Object.entries(recorded).find(
            ([key]) =>
              key.split(' ')[0] === 'GET' && key.split(' ')[1].split('?')[0] === url.pathname,
          )?.[1]
        : null
    const response = exact ?? queryVariant
    if (response) return route.fulfill({ status: response.status, json: response.body })
    state.unexpected.push(`${method} ${url.pathname}`)
    return route.fulfill({ status: 501, json: { detail: 'Missing UX regression fixture' } })
  })
  return state
}

import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { aggregateFixture } from '../../src/components/data_quality/qualityFixtures.ts'
import brandingDefaults from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

const directory = process.env.E2E_ARTIFACT_DIR ?? '/tmp/marketplace-asset-explorer'

function explorerFixture() {
  // The replacement Explorer follows explicit meaning, implementation, membership and consumption.
  const nodes = [
    {
      id: 'business:1',
      object_id: 1,
      kind: 'business_attribute',
      lane: 'business',
      name: 'Absence category',
      route: 'business-terms/1',
    },
    {
      id: 'logical:2',
      object_id: 2,
      kind: 'logical_attribute',
      lane: 'logical',
      name: 'Category code',
      context: 'Workforce model',
      route: 'logical-data-models/1/attributes',
    },
    {
      id: 'asset:5',
      object_id: 5,
      kind: 'column',
      lane: 'physical',
      name: 'absence_category',
      parent: 'absence_summary',
      qualified_name: 'hr.absence_summary.absence_category',
      source_system: 'Workforce platform',
      data_type: 'STRING',
      route: 'assets/5',
    },
    {
      id: 'asset:4',
      object_id: 4,
      kind: 'table',
      lane: 'physical',
      name: 'absence_summary',
      route: 'assets/4',
    },
    {
      id: 'product:71',
      object_id: 71,
      kind: 'data_product',
      lane: 'product',
      name: 'Workforce insights',
      version: '1.0.0',
      status: 'published',
      route: 'products/71',
    },
    {
      id: 'use-case:81',
      object_id: 81,
      kind: 'use_case',
      lane: 'use_case',
      name: 'Workforce planning',
      status: 'active',
      domain: 'Human Resources',
      route: 'use-cases/81',
    },
  ]
  return {
    root_id: 'asset:5',
    root_kind: 'asset',
    root_object_id: 5,
    nodes,
    edges: [
      {
        id: 'meaning',
        source: 'business:1',
        target: 'logical:2',
        relationship: 'represented_by',
        evidence: 'Published attribute mapping',
      },
      {
        id: 'implementation',
        source: 'logical:2',
        target: 'asset:5',
        relationship: 'implemented_by',
        evidence: 'Explicit Column mapping',
      },
      {
        id: 'parent',
        source: 'asset:5',
        target: 'asset:4',
        relationship: 'column_of',
        evidence: 'Parent Table context',
      },
      {
        id: 'membership',
        source: 'asset:4',
        target: 'product:71',
        relationship: 'included_in',
        evidence: 'Product includes the parent table',
      },
      {
        id: 'consumption',
        source: 'product:71',
        target: 'use-case:81',
        relationship: 'consumed_by',
        evidence: 'Registered Product consumption',
      },
    ],
    counts: { business: 1, logical: 1, physical: 2, product: 1, use_case: 1 },
    counts_by_kind: {
      business_attribute: 1,
      logical_attribute: 1,
      column: 1,
      table: 1,
      data_product: 1,
      use_case: 1,
    },
    complete: true,
    warnings: [],
  }
}

async function catalogue(page, { anonymous = false } = {}) {
  // All requests are intercepted so browser checks cannot change a running catalogue.
  const state = { fail: false, partial: false, unlinked: false, requests: [] }
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname.replace('/api/public/', '/api/')
    if (path === '/api/branding/public')
      return route.fulfill({ json: { ...brandingDefaults, preset: 'orange', revision: 1 } })
    if (path === '/api/config/public')
      return route.fulfill({
        json: { access_mode: 'public', authentication_enabled: true, registration_enabled: true },
      })
    if (path === '/api/auth/session')
      return route.fulfill({
        json: anonymous
          ? null
          : {
              id: 1,
              username: 'reader',
              firstname: 'Catalogue',
              lastname: 'Reader',
              email: 'reader@example.test',
              role: 'guest',
              is_disabled: false,
              roles_and_responsibilities: [],
            },
      })
    if (path === '/api/assets/5')
      return route.fulfill({
        json: {
          id: 5,
          asset_type_id: 5,
          name: 'absence_category',
          display_name: null,
          description: 'Recorded absence classification used in workforce reporting.',
          status: 'active',
          origin: 'discovered',
          source_system_id: null,
          external_id: null,
          external_qualified_name: 'hr.absence_summary.absence_category',
          external_url: null,
          metadata_json: null,
          created_at: '2026-11-01T12:00:00Z',
          updated_at: '2026-11-01T12:00:00Z',
          asset_type: { id: 5, code: 'column', name: 'Column', icon: null },
          attributes: { items: [], missing_required_codes: [] },
          data_products: [],
          ownership: { effective: null, conflicts: [] },
        },
      })
    if (path === '/api/assets/5/explorer') {
      state.requests.push(url.pathname)
      if (state.fail)
        return route.fulfill({ status: 503, json: { detail: 'Explorer unavailable' } })
      const graph = explorerFixture()
      if (state.partial) {
        graph.complete = false
        graph.warnings = ['Result is bounded.']
      }
      if (state.unlinked) {
        graph.nodes = graph.nodes.filter((node) => node.id === graph.root_id)
        graph.edges = []
        graph.counts = { business: 0, logical: 0, physical: 1, product: 0, use_case: 0 }
      }
      return route.fulfill({ json: graph })
    }
    if (path === '/api/assets/5/data-quality/aggregate')
      return route.fulfill({ json: aggregateFixture() })
    if (path === '/api/data-quality/assets/5/soda-evidence')
      return route.fulfill({
        json: {
          asset_id: 5,
          asset_qualified_name: 'hr.absence_summary.absence_category',
          datasets: [],
        },
      })
    if (path === '/api/assets/5/data-quality')
      return route.fulfill({
        json: {
          asset: {
            id: 5,
            name: 'absence_category',
            asset_type_id: 5,
            asset_type_name: 'Column',
            source_system_id: null,
          },
          assessment: null,
          latest_execution_at: null,
          checks: [],
          check_count: 0,
        },
      })
    if (path === '/api/data-quality/trend') return route.fulfill({ json: { points: [] } })
    if (
      path === '/api/assets/5/relationships' ||
      path === '/api/data-quality/checks' ||
      path === '/api/data-quality/executions' ||
      path === '/api/data-quality/assets/5/history'
    )
      return route.fulfill({ json: { items: [], total: 0 } })
    if (path === '/api/authorization/capabilities')
      return route.fulfill({ json: { resource_type: 'data_asset', edit: false } })
    return route.fulfill({ json: [] })
  })
  return state
}

for (const [width, height] of [
  [1440, 900],
  [1920, 1080],
  [768, 1024],
  [390, 844],
]) {
  for (const theme of ['light', 'dark']) {
    test(`Asset Explorer opens from its canonical URL: ${width} ${theme}`, async ({ page }) => {
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      await page.setViewportSize({ width, height })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      const state = await catalogue(page)
      await page.goto('/#assets/5?tab=explorer')
      await expect(page.getByRole('tab', { name: 'Data Explorer', exact: true })).toHaveAttribute(
        'aria-selected',
        'true',
      )
      await expect(page.locator('.vue-flow__node .explorer-card')).toHaveCount(6)
      await expect(page.locator('.data-explorer__workspace')).toHaveAttribute('aria-busy', 'false')
      await expect(page.locator('.explorer-band')).toHaveCount(4)
      const product = page.locator('[data-id="product:71"] .explorer-card')
      await product.focus()
      await page.keyboard.press('Enter')
      await expect(page.locator('.explorer-inspector h3')).toHaveText('Workforce insights')
      await expect(page.getByRole('link', { name: 'Open product', exact: true })).toHaveAttribute(
        'href',
        '#products/71',
      )
      expect(state.requests).toEqual(['/api/assets/5/explorer'])
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
      ).toBeLessThanOrEqual(1)
      expect(errors).toEqual([])
      await mkdir(directory, { recursive: true })
      await page.screenshot({
        path: `${directory}/asset-explorer-${width}-${theme}.png`,
        fullPage: true,
      })
    })
  }
}

test('Asset Explorer loads on demand, retries failures and preserves quality navigation', async ({
  page,
}) => {
  // The active reader can recover a failed graph without losing the surrounding Asset page.
  const state = await catalogue(page)
  await page.goto('/#assets/5')
  await expect(page.getByRole('tab', { name: 'Overview', exact: true })).toBeVisible()
  expect(state.requests).toHaveLength(0)
  state.fail = true
  await page.getByRole('tab', { name: 'Data Explorer', exact: true }).click()
  await expect(page.locator('.data-explorer [role="alert"]')).toContainText('Explorer unavailable')
  state.fail = false
  state.partial = true
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(page.locator('.vue-flow__node .explorer-card')).toHaveCount(6)
  await expect(page.getByText('Incomplete result. Result is bounded.')).toBeVisible()
  await page.getByRole('tab', { name: 'Data quality', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Quality checks', exact: true })).toBeVisible()
  state.unlinked = true
  state.partial = false
  await page.getByRole('tab', { name: 'Data Explorer', exact: true }).click()
  await expect(page.locator('.vue-flow__node .explorer-card')).toHaveCount(1)
  await expect(page.locator('.explorer-inspector')).toContainText(
    'Exploration starts from this column.',
  )
})

test('A retired Linkage tab falls back to the Asset overview', async ({ page }) => {
  const state = await catalogue(page)
  await page.goto('/#assets/5?tab=linkage')
  await expect(page.getByRole('tab', { name: 'Overview', exact: true })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  expect(state.requests).toEqual([])
})

test('Anonymous Asset Explorer links retain public metadata access', async ({ page }) => {
  // Public browsing includes cross-layer metadata without granting contribution or source-data access.
  const state = await catalogue(page, { anonymous: true })
  await page.goto('/#assets/5?tab=explorer')
  await expect(page.getByRole('tab', { name: 'Data Explorer', exact: true })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  await expect(page.locator('.vue-flow__node .explorer-card')).toHaveCount(6)
  expect(state.requests).toEqual(['/api/public/assets/5/explorer'])
  await page.getByRole('tab', { name: 'Overview', exact: true }).click()
  await page.getByRole('tab', { name: 'Data Explorer', exact: true }).click()
  await expect(page.locator('.vue-flow__node .explorer-card')).toHaveCount(6)
  await expect(page.getByRole('dialog', { name: 'Sign in to contribute' })).toHaveCount(0)
  expect(state.requests.every((path) => path === '/api/public/assets/5/explorer')).toBe(true)
})

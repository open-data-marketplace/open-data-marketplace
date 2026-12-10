import { readFile } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

// Replay existing demo reads without accounts, seeds, view receipts or a live database.
const responses = JSON.parse(
  await readFile(new URL('../fixtures/page-header-responses.json', import.meta.url), 'utf8'),
)
// Current portfolio samples retain the recorded identities without inventing benefits or product links.
const portfolioItems = responses[
  'GET /api/use-cases?search=&sort=name-asc&offset=0&limit=12'
].body.items.map((item) => ({
  ...item,
  domain_name: '',
  owner_name: '',
  strategic_importance: null,
  strategic_drivers: [],
  business_value_summary: { type: 'unregistered', additional_benefits: 0 },
  linked_data_product_count: 0,
  data_quality_products: [],
  data_quality_exposure: {
    status: 'no_data_products',
    label: 'No Data Products',
    total_data_products: 0,
    red_products: 0,
    amber_products: 0,
    green_products: 0,
    unmonitored_products: 0,
    monitoring_gap_products: 0,
  },
}))
const cases = [
  ['standard-overview', 'application-domains'],
  ['wide-overview', 'products'],
  ['use-case-overview', 'use-cases'],
  ['domain-detail', 'domains/11'],
  ['product-detail', 'products/1'],
  ['contextual-create', 'use-cases/2'],
  ['branded-glossary', 'glossary/32'],
  ['main-column-term', 'business-terms/242'],
  ['technical-asset', 'assets/425'],
  ['search-workspace', 'search?q=customer'],
]
const viewports = [
  { width: 1440, height: 900, theme: 'light' },
  { width: 1920, height: 1080, theme: 'light' },
  { width: 2560, height: 1440, theme: 'light' },
  { width: 1440, height: 900, theme: 'dark' },
  { width: 390, height: 844, theme: 'light' },
]
for (const [name, route] of cases) {
  test(`upper-page geometry and appearance: ${name}`, async ({ page }) => {
    const state = await uxCatalogue(page, { preset: 'orange' })
    const unexpected = state.unexpected,
      errors = []
    // Unknown reads and all writes fail locally rather than reaching a real API.
    await page.route('**/api/**', async (request) => {
      const url = new URL(request.request().url())
      const resource = url.searchParams.get('resource_type')
      const id = url.searchParams.get('resource_id')
      if (
        request.request().method() === 'GET' &&
        url.pathname === '/api/authorization/capabilities' &&
        ((resource === 'data_product' && id === '1') || (resource === 'data_asset' && id === '425'))
      )
        return request.fulfill({
          json: { resource_type: resource, manage_classification: true },
        })
      if (url.pathname === '/api/use-cases/overview')
        return request.fulfill({
          json: {
            items: portfolioItems,
            total: portfolioItems.length,
            offset: 0,
            limit: 12,
            summary: {
              total_use_cases: portfolioItems.length,
              critical_use_cases: 0,
              critical_with_dq_risks: 0,
              expected_annual_value: {
                amount: null,
                currency: null,
                complete: false,
                eligible_benefits: 0,
                excluded_benefits: 0,
                use_cases_without_eligible_value: portfolioItems.length,
                reason: 'No annual value has been registered.',
              },
            },
          },
        })
      const body = request.request().method() === 'POST' ? ` ${request.request().postData()}` : ''
      const key = `${request.request().method()} ${url.pathname}${url.search}${body}`
      const response =
        responses[key] ??
        (request.request().method() === 'GET' ? responses[`GET ${url.pathname}`] : undefined)
      if (!response) return request.fallback()
      return request.fulfill({ status: response.status, json: response.body })
    })
    page.on('pageerror', (error) => errors.push(error.message))
    page.on('console', (message) => {
      if (message.type() === 'error') errors.push(message.text())
    })
    await page.clock.setFixedTime(new Date('2026-10-24T12:00:00Z'))
    for (const viewport of viewports) {
      await page.setViewportSize({ width: viewport.width, height: viewport.height })
      await page.emulateMedia({ colorScheme: viewport.theme })
      await page.goto(`/?visual=${name}-${viewport.width}-${viewport.theme}#${route}`)
      await page.waitForLoadState('networkidle')
      await expect(page.locator('#main-content h1').first()).toBeVisible()
      // Product visual baselines require a populated, successful collection rather than an error shell.
      if (route === 'products') {
        await expect(page.locator('.data-products-table tbody tr').first()).toBeVisible()
        await expect(page.getByRole('alert')).toHaveCount(0)
      }
      await page.waitForFunction(() => !document.querySelector('#main-content [aria-busy=true]'))
      if (name === 'product-detail' || name === 'technical-asset')
        await expect(page.getByRole('button', { name: 'Manage classification' })).toBeVisible()
      if (name === 'technical-asset')
        await expect(page.getByRole('button', { name: 'Manage tags' })).toBeVisible()
      await page.evaluate(() => document.fonts.ready)
      // Geometry protects structural contracts without asserting font rasterization details.
      const geometry = await page.evaluate(() => {
        const box = (e) => {
          const r = e.getBoundingClientRect()
          return { x: r.x, y: r.y, width: r.width, right: r.right, bottom: r.bottom }
        }
        return {
          overflow: document.documentElement.scrollWidth - innerWidth,
          headers: [...document.querySelectorAll('.marketplace-page-header')].map((e) => ({
            ...box(e),
            owner: (() => {
              const p = e.parentElement,
                r = box(p),
                css = getComputedStyle(p)
              const left = parseFloat(css.paddingLeft) + parseFloat(css.borderLeftWidth)
              const right = parseFloat(css.paddingRight) + parseFloat(css.borderRightWidth)
              return { ...r, x: r.x + left, width: r.width - left - right }
            })(),
          })),
          grids: [...document.querySelectorAll('.marketplace-detail-layout')].map((e) => ({
            ...box(e),
            left: e.classList.contains('marketplace-detail-layout--left'),
            gap: parseFloat(getComputedStyle(e).columnGap),
            tracks: getComputedStyle(e).gridTemplateColumns.split(' ').map(parseFloat),
          })),
          navigation: [...document.querySelectorAll('.marketplace-page-navigation')].map((e) => {
            const owner = e.closest('.glossary-editor-main,.search-results-content')
            return { ...box(e), scope: e.dataset.navigationScope, owner: owner && box(owner) }
          }),
          breadcrumbs: [...document.querySelectorAll('.app-breadcrumb')].map(box),
        }
      })
      expect(geometry.overflow).toBeLessThanOrEqual(0)
      for (const h of geometry.headers) {
        expect(h.x).toBeGreaterThanOrEqual(0)
        expect(h.right).toBeLessThanOrEqual(viewport.width)
        if (viewport.width >= 1440) {
          expect(h.bottom - h.y).toBeLessThan(400)
          expect(Math.abs(h.x - h.owner.x)).toBeLessThan(1)
          expect(Math.abs(h.width - h.owner.width)).toBeLessThan(1)
        }
      }
      for (const n of geometry.navigation) {
        if (n.scope === 'main' && n.owner) expect(Math.abs(n.x - n.owner.x)).toBeLessThan(1)
      }
      for (const grid of geometry.grids) {
        if (viewport.width >= 1440 && grid.tracks.length === 2) {
          expect(grid.tracks[grid.left ? 1 : 0]).toBeGreaterThan(400)
          expect([260, 320, 420]).toContain(Math.round(grid.tracks[grid.left ? 0 : 1]))
          expect(grid.gap).toBe(24)
        }
      }
      for (const crumb of geometry.breadcrumbs)
        expect(crumb.right).toBeLessThanOrEqual(viewport.width)
      if (name === 'contextual-create') {
        // Consumer requests use the shared Use Case Actions menu.
        const action = page.getByRole('button', { name: 'Actions', exact: true })
        await expect(action).toBeVisible()
        if (viewport.width >= 1440) expect((await action.boundingBox()).y).toBeLessThan(350)
        await action.press('ArrowDown')
        await expect(action).toHaveAttribute('aria-expanded', 'true')
        await expect(
          page.getByRole('menuitem', { name: 'Create Data Use Contract', exact: true }),
        ).toBeVisible()
        await page.keyboard.press('Escape')
      }
      // Current catalogue filters still leave results in the upper two thirds of the desktop view.
      if (viewport.width === 1440 && ['wide-overview', 'use-case-overview'].includes(name)) {
        const result = page.locator(name === 'wide-overview' ? 'table' : '.use-case-card').first()
        expect((await result.boundingBox()).y).toBeLessThan((viewport.height * 2) / 3)
      }
      // Populated governance fixtures must not silently degrade to an unavailable placeholder.
      if (name === 'wide-overview') {
        await expect(page.locator('tbody').getByText('Unavailable', { exact: true })).toHaveCount(0)
      }
      // Only stable light desktop states get rasters; dark/mobile retain geometry coverage.
      if (viewport.theme === 'light' && viewport.width <= 1920 && viewport.width >= 1440) {
        await expect(page).toHaveScreenshot(
          `orange-${name}-${viewport.width}-${
            ['standard-overview', 'wide-overview', 'use-case-overview'].includes(name)
              ? 'calm-artwork-v9'
              : name === 'search-workspace'
                ? 'catalogue-search-families-v8'
                : 'shared-frame-v7'
          }.png`,
          {
            animations: 'disabled',
            maxDiffPixelRatio: 0.002,
          },
        )
      }
      expect(unexpected).toEqual([])
      expect(errors).toEqual([])
    }
  })
}

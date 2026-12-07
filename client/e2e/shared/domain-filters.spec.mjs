import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

const domains = [
  { id: 1, name: 'Commercial', parent_domain_id: null, description: '', functional_owner_id: 1 },
  { id: 2, name: 'Insurance', parent_domain_id: 1, description: '', functional_owner_id: 1 },
  { id: 3, name: 'Accounting', parent_domain_id: 2, description: '', functional_owner_id: 1 },
]
const empty = { items: [], total: 0, offset: 0, limit: 25 }
async function catalogue(page) {
  // Reuse the signed-in catalogue shell; these reads never reach or change development records.
  await uxCatalogue(page)
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname.replace(/^\/api(?:\/public)?/, '')
    let body
    if (path === '/domains') body = domains
    else if (path === '/asset-types')
      body = { items: [{ id: 1, code: 'table', name: 'Table', asset_count: 0 }], total: 1 }
    else if (path === '/source-systems' || path === '/application-domain-explorer/sources')
      body = { items: [], total: 0 }
    else if (path === '/glossaries')
      body = domains.map((domain) => ({
        id: domain.id,
        name: `${domain.name} glossary`,
        domain_id: domain.id,
        description: '',
        status: 'public',
        glossary_owner_id: 1,
        kind: 'glossary',
      }))
    else if (path === '/business-terms') body = []
    else if (path === '/business-rules/management-domains') body = []
    else if (path === '/business-rules')
      body = { ...empty, summary: { rule_count: 0, domain_count: 0, linked_check_rule_count: 0 } }
    else if (path === '/logical-data-models/import/options')
      body = { can_import: false, domains: [], application_domains: [], models: [] }
    else if (path === '/logical-data-models')
      body = {
        summary: { model_count: 0, entity_count: 0, attribute_count: 0 },
        ...empty,
        filters: {
          domains: domains.map((domain) => ({
            value: String(domain.id),
            label: domain.name,
            count: 0,
          })),
        },
      }
    else if (path === '/data-quality/overview')
      body = {
        ...empty,
        summary: {
          total_assets: 0,
          monitored_assets: 0,
          assessed_assets: 0,
          unassessed_assets: 0,
          total_active_checks: 0,
          green_assets: 0,
          amber_assets: 0,
          red_assets: 0,
          unknown_assets: 0,
          average_score: null,
          average_coverage: null,
        },
      }
    else if (path === '/data-quality/trend') body = { points: [] }
    else if (path === '/data-quality/checks')
      body = {
        ...empty,
        check_types: [],
        summary: {
          active_checks: 0,
          passed_checks: 0,
          warned_checks: 0,
          failed_checks: 0,
          error_checks: 0,
          missing_checks: 0,
        },
      }
    else if (path === '/data-quality/datasets')
      body = {
        ...empty,
        summary: {
          datasets_with_checks: 0,
          healthy: 0,
          needs_attention: 0,
          critical: 0,
          not_assessed: 0,
        },
      }
    else if (path === '/data-quality/datasets/owners') body = empty
    else if (path === '/data-use-contracts')
      body = { items: [], total: 0, page: 1, page_size: 25, total_pages: 1 }
    else if (path === '/data-use-contracts/summary')
      body = {
        total: 0,
        proposed: 0,
        approved: 0,
        rejected: 0,
        implemented: 0,
        my_reviews: 0,
        my_requests: 0,
      }
    else if (path === '/data-issues/filter-options') body = { domains, owners: [] }
    else if (path === '/data-issues/summary')
      body = {
        total: 0,
        by_status: {},
        by_closure_outcome: {},
        blocked: 0,
        overdue: 0,
        unassigned: 0,
        awaiting_verification: 0,
      }
    else if (path === '/data-issues') body = empty
    else if (path === '/search')
      body = {
        query: url.searchParams.get('q'),
        ...empty,
        counts: {},
        results: [],
        facets: {
          domains: domains.map((domain) => ({ id: domain.id, label: domain.name, count: 1 })),
          source_systems: [],
          owners: [],
          statuses: [],
        },
      }
    if (body !== undefined) return route.fulfill({ json: body })
    return route.fallback()
  })
}

test('filter headers and recovery remain visible while responsive choices are collapsed', async ({
  page,
}, testInfo) => {
  // A narrow viewport must not hide the only way to clear refinements or duplicate the filter heading.
  await catalogue(page)
  for (const route of ['assets', 'data-quality', 'business-layer']) {
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto('/#' + route)
    const panel = page.locator('.marketplace-filter-panel').first()
    const clear = panel.getByRole('button', { name: 'Clear all', exact: true })
    const disclosure = panel.locator('.marketplace-filter-panel__trigger')
    for (const theme of ['light', 'dark']) {
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
      await expect(panel.locator('.marketplace-filter-panel__heading')).toBeVisible()
      await expect(clear).toBeVisible()
      await expect(panel.getByRole('heading', { name: /^Filters/ })).toHaveCount(1)
      await expect(disclosure).toHaveAttribute('aria-expanded', 'false')
      await expect(panel.locator('.marketplace-filter-panel__body')).toBeHidden()
      await disclosure.click()
      await expect(panel.locator('.marketplace-filter-panel__body')).toBeVisible()
      await expect(clear).toBeVisible()
      await page.screenshot({ path: testInfo.outputPath(route + '-' + theme + '-expanded.png') })
      await disclosure.press('Escape')
      await expect(disclosure).toBeFocused()
      await expect(panel.locator('.marketplace-filter-panel__body')).toBeHidden()
      await expect(clear).toBeVisible()
      await page.screenshot({ path: testInfo.outputPath(route + '-' + theme + '-collapsed.png') })
    }
    await page.setViewportSize({ width: 1440, height: 900 })
    await expect(disclosure).toHaveCount(0)
    await expect(clear).toBeVisible()
    await expect(panel.locator('.marketplace-filter-panel__body')).toBeVisible()
  }
})

for (const entry of [
  { route: 'products', id: 'data-products-domain', apply: true },
  { route: 'use-cases', id: 'use-cases-domain', apply: true },
  { route: 'data-quality', id: 'quality-domain-filter' },
  { route: 'data-quality/checks', id: 'checks-domain' },
  { route: 'data-quality/datasets', id: 'datasets-domain' },
  { route: 'business-terms', id: 'business-terms-domain-filter' },
  { route: 'glossary', id: 'glossary-domains' },
  { route: 'business-rules', id: 'business-rules-domain-filter' },
  { route: 'logical-data-models', id: 'logical-models-domain-filter' },
  { route: 'critical-data-elements', id: 'filter-domain' },
  { route: 'data-issues', id: 'issues-domains' },
  { route: 'data-use-contracts', id: 'duc-domain' },
  { route: 'search?q=customer', id: 'search-domain' },
]) {
  test(`catalogue Domain checkboxes preserve scope and dismissal in ${entry.route}`, async ({
    page,
  }, testInfo) => {
    await catalogue(page)
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.goto(`/#${entry.route}`)
    const trigger = page.locator(`#${entry.id}-trigger`)
    await expect(trigger).toBeVisible()
    for (const [width, height] of [
      [1440, 900],
      [1920, 1080],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      // Allow the shared responsive disclosure to finish its viewport update before opening it.
      await page.waitForTimeout(100)
      if (!(await trigger.isVisible()))
        await page
          .getByRole('button', { name: /^(Filters|Filter issues)/ })
          .first()
          .click()
      for (const theme of ['light', 'dark']) {
        await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
        await page.waitForTimeout(200)
        const surface = page.locator('.marketplace-filter-panel').first()
        const tableSearch = page.getByRole('searchbox').first()
        let retainedSearch = null
        if (await surface.count()) {
          // Sidebar recovery leaves the visible table query intact across catalogue variants.
          if (await tableSearch.isVisible()) {
            if (!(await tableSearch.inputValue())) await tableSearch.fill('Commercial')
            retainedSearch = await tableSearch.inputValue()
            await page.waitForTimeout(350)
          }
          // Every catalogue rail uses one recoverable heading and the shared field sizing.
          await expect(surface.locator('.marketplace-filter-panel__heading h2')).toHaveText(
            /\bFilters\b/,
          )
          await expect(surface.locator('.marketplace-filter-panel__clear')).toHaveText('Clear all')
          await expect(trigger).toHaveCSS('min-height', '46px')
          const field = surface.locator('.domain-filter').first()
          expect(
            Math.abs((await field.boundingBox()).width - (await trigger.boundingBox()).width),
          ).toBeLessThanOrEqual(1)
          await expect(field.locator(':scope > label')).toHaveCSS('font-weight', '600')
          const footer = surface.locator('.marketplace-filter-panel__footer')
          await expect(footer).toBeVisible()
          await expect(footer).toHaveCSS('font-size', '14px')
          await expect(footer).toHaveCSS('font-weight', '400')
        }
        const appliedText = await trigger.innerText()
        await trigger.click()
        const picker = page.locator(`#${entry.id}-panel`)
        await expect(picker).toHaveClass(/filter-dropdown__panel--tree/)
        await expect(picker.getByRole('radio')).toHaveCount(0)
        await picker.getByRole('button', { name: 'All domains', exact: true }).click()
        await page.locator(`#${entry.id}-search`).fill('Accounting')
        await expect(
          picker.getByRole('checkbox', { name: 'Commercial', exact: true }),
        ).toBeVisible()
        await picker.getByRole('checkbox', { name: 'Accounting', exact: true }).check()
        await picker.getByRole('checkbox', { name: 'Commercial', exact: true }).check()
        const branch = entry.apply || entry.route === 'data-issues'
        await expect(picker.getByRole('checkbox', { name: 'Insurance', exact: true })).toBeChecked({
          checked: branch,
        })
        if (entry.apply) {
          // Filter bars retain provisional draft selection until their existing Apply action.
          await expect(trigger).toHaveText(appliedText)
          await picker.getByRole('button', { name: 'Apply', exact: true }).click()
          await trigger.click()
        } else
          await expect(picker.getByRole('button', { name: 'Apply', exact: true })).toHaveCount(0)
        // Compact and full-size trees must keep every action within the viewport.
        const bounds = await picker.boundingBox()
        expect(bounds.width).toBeLessThanOrEqual(width - 24)
        expect(bounds.x).toBeGreaterThanOrEqual(0)
        expect(bounds.y).toBeGreaterThanOrEqual(0)
        expect(bounds.x + bounds.width).toBeLessThanOrEqual(width)
        expect(bounds.y + bounds.height).toBeLessThanOrEqual(height)
        await page.screenshot({ path: testInfo.outputPath(`domains-${width}-${theme}.png`) })
        await page.keyboard.press('Escape')
        await expect(trigger).toBeFocused()
        await expect(picker).toHaveCount(0)
        if (await surface.count()) {
          await surface.locator('.marketplace-filter-panel__clear').click()
          await expect(trigger).toHaveText('All domains')
          if (retainedSearch !== null) await expect(tableSearch).toHaveValue(retainedSearch)
        }
      }
    }
    expect(errors).toEqual([])
  })
}

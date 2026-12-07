import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'
import { buttonContrasts } from '../fixtures/button-contrast.mjs'

for (const width of [390, 768, 1440, 1920]) {
  for (const theme of ['light', 'dark']) {
    test(`logical model table and filters match catalogue controls at ${width}px in ${theme}`, async ({
      page,
    }, testInfo) => {
      // Isolated catalogue responses exercise filters without changing development records.
      await uxCatalogue(page)
      await page.setViewportSize({ width, height: 1000 })
      const queries = []
      let state = 'ready'
      await page.route('**/api/logical-data-models?**', (route) => {
        const query = new URL(route.request().url()).searchParams
        queries.push(Object.fromEntries(query))
        if (state === 'error')
          return route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
        const items =
          state === 'empty'
            ? []
            : [
                {
                  id: 7,
                  name: 'Customer & Party Logical Data Model',
                  code: 'CUSTOMER_PARTY',
                  description:
                    'Defines the identities, legal forms, contact details and relationships used to represent parties and their customer relationships.',
                  status: 'published',
                  data_domain: null,
                  entity_count: 10,
                  attribute_count: 72,
                },
              ]
        return route.fulfill({
          json: {
            items,
            total: items.length,
            offset: 0,
            limit: 25,
            summary: { model_count: items.length, entity_count: 10, attribute_count: 72 },
            filters: {
              domains: [{ value: 'unassigned', label: 'Unassigned', count: items.length }],
              statuses: ['published'],
            },
          },
        })
      })
      await page.goto('/#logical-data-models')
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      const modelLink = page.getByRole('link', {
        name: 'Customer & Party Logical Data Model',
        exact: true,
      })
      await expect(modelLink).toBeVisible()

      // Paging limits remain legible even when there is no previous or next results page.
      await expect(page.getByRole('button', { name: 'Previous page', exact: true })).toBeDisabled()
      await expect(page.getByRole('button', { name: 'Next page', exact: true })).toBeDisabled()
      const paging = await buttonContrasts(page, '.logical-models__pagination button')
      expect(paging).toHaveLength(2)
      expect(paging.filter((button) => button.ratio < button.minimum)).toEqual([])

      // Long model names retain readable space while metadata matches other catalogue rows.
      const table = page.getByRole('region', { name: 'Logical Data Model results' })
      const cells = table.locator('tbody tr').first().locator('td')
      for (const name of ['Data Domain', 'Entities', 'Attributes', 'Status']) {
        await expect(table.getByRole('columnheader', { name, exact: true })).toHaveCSS(
          'white-space',
          'nowrap',
        )
      }
      const nameWidth = (await cells.nth(0).boundingBox()).width
      expect(nameWidth).toBeGreaterThan((await cells.nth(1).boundingBox()).width * 2)
      expect(nameWidth).toBeGreaterThan((await cells.nth(2).boundingBox()).width * 3)
      for (const index of [1, 2, 3]) {
        await expect(cells.nth(index)).toHaveCSS('font-size', '13px')
        await expect(cells.nth(index)).toHaveCSS('font-weight', '400')
      }
      await expect(modelLink).toHaveCSS('font-size', '14px')
      expect(
        await modelLink.evaluate((element) => element.getClientRects().length),
      ).toBeLessThanOrEqual(2)
      await expect(modelLink).toHaveAttribute('href', '#logical-data-models/7/entities')
      if (width < 900) {
        // Narrow screens scroll the table locally instead of squeezing names or overflowing the page.
        expect(await table.evaluate((element) => element.scrollWidth > element.clientWidth)).toBe(
          true,
        )
      }

      // Search and selectors use the same rounded, themed surfaces as other catalogue filters.
      const panel = page.getByRole('complementary', { name: 'Filter models' })
      const filterToggle = panel.getByRole('button', { name: 'Filters', exact: true })
      if (await filterToggle.isVisible()) await filterToggle.click()
      // The hierarchy card shares the content gutters, not the full viewport width.
      const hierarchy = page.getByRole('region', { name: 'Logical model hierarchy' })
      const hierarchyBounds = await hierarchy.boundingBox()
      const filterBounds = await panel.boundingBox()
      const resultsBounds = await page.locator('.logical-models__results').boundingBox()
      expect(hierarchyBounds.x).toBeCloseTo(filterBounds.x, 0)
      expect(hierarchyBounds.x + hierarchyBounds.width).toBeCloseTo(
        resultsBounds.x + resultsBounds.width,
        0,
      )
      const search = panel.getByRole('searchbox', { name: 'Search models' })
      const searchSurface = panel.locator('.domain-search')
      const domain = panel.locator('#logical-models-domain-filter-trigger')
      const status = panel.getByRole('combobox', { name: 'Status' })
      const reset = panel.getByRole('button', { name: 'Clear all' })
      await expect(reset).toBeDisabled()
      for (const control of [searchSurface, domain, status]) {
        await expect(control).toHaveCSS('border-radius', '8px')
        await expect(control).toHaveCSS('border-top-width', '1px')
        expect((await control.boundingBox()).height).toBe(46)
      }
      // Shared panel typography separates field labels from regular selected values.
      await expect(panel.locator('.domain-filter > label')).toHaveCSS('font-size', '14px')
      await expect(panel.locator('.domain-filter > label')).toHaveCSS('font-weight', '600')
      for (const control of [search, domain, status]) {
        await expect(control).toHaveCSS('font-size', '15px')
        await expect(control).toHaveCSS('font-weight', '400')
      }
      await expect(panel).toHaveCSS('padding', '16px')
      await expect(panel.locator('.marketplace-filter-panel__body')).toHaveCSS('row-gap', '16px')
      await page.screenshot({ path: testInfo.outputPath('filters.png'), fullPage: true })

      // Keyboard focus remains visible and does not change control geometry.
      for (const [control, surface] of [
        [search, searchSurface],
        [domain, domain],
        [status, status],
      ]) {
        await page.keyboard.press('Tab')
        await control.focus()
        await expect(control).toBeFocused()
        await expect(surface).toHaveCSS('outline-style', 'solid')
        await expect(surface).toHaveCSS('outline-width', surface === domain ? '3px' : '1px')
      }
      await domain.hover()
      await expect(domain).toHaveCSS('border-radius', '8px')
      await page.screenshot({ path: testInfo.outputPath('focused-filters.png') })

      // Styling must not change server-side filtering or the reset action.
      await search.fill('party')
      await page.clock.runFor(250)
      await expect.poll(() => queries.at(-1)?.search).toBe('party')
      await domain.click()
      await page.getByRole('checkbox', { name: 'Unassigned', exact: true }).click()
      await status.selectOption('published')
      await expect
        .poll(() => queries.at(-1))
        .toMatchObject({
          search: 'party',
          domain: 'unassigned',
          status: 'published',
        })
      await reset.click()
      // Clearing sidebar choices retains the current search, matching the catalogue's unit contract.
      await expect(search).toHaveValue('party')
      await expect(domain).toHaveText('All domains')
      await expect(status).toHaveValue('')
      await expect(reset).toBeEnabled()
      await expect.poll(() => queries.at(-1)?.search).toBe('party')
      expect(queries.at(-1)).not.toHaveProperty('domain')
      expect(queries.at(-1)).not.toHaveProperty('status')
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )

      if (width === 1440 && theme === 'light') {
        // Empty and failed results keep the same usable filter panel and recovery actions.
        state = 'empty'
        await search.fill('missing')
        await page.clock.runFor(250)
        await expect(page.getByRole('status')).toContainText('No Logical Data Models found')
        await expect(searchSurface).toHaveCSS('border-radius', '8px')
        state = 'error'
        await domain.click()
        await page.getByRole('checkbox', { name: 'Unassigned', exact: true }).click()
        await expect(
          page.getByRole('alert').filter({ hasText: 'Logical Data Models could not be loaded.' }),
        ).toBeVisible()
        state = 'ready'
        await page.getByRole('button', { name: 'Retry' }).click()
        await expect(modelLink).toBeVisible()
      }
    })
  }
}

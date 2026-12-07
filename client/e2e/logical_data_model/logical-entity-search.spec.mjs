import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

for (const width of [390, 768, 1440]) {
  for (const theme of ['light', 'dark']) {
    test(`logical entity search matches catalogue fields at ${width}px in ${theme}`, async ({
      page,
    }, testInfo) => {
      // Read-only fixtures keep the search scenarios independent of development records.
      await uxCatalogue(page)
      await page.setViewportSize({ width, height: 1000 })
      const queries = []
      let fail = false
      await page.route('**/api/logical-data-models/3/entities?**', (route) => {
        const query = new URL(route.request().url()).searchParams
        queries.push(Object.fromEntries(query))
        if (fail) return route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
        const items =
          query.get('search') === 'missing'
            ? []
            : [
                {
                  id: 11,
                  logical_data_model_id: 3,
                  name: 'Customer',
                  code: 'CUSTOMER',
                  definition: 'A person or organisation receiving a product.',
                  status: 'published',
                  ordinal: 0,
                  attribute_count: 12,
                },
              ]
        return route.fulfill({
          json: {
            model: { id: 3, name: 'Customer & Party', code: 'CUSTOMER_PARTY' },
            items,
            total: items.length,
            offset: 0,
            limit: 25,
          },
        })
      })
      await page.goto('/#logical-data-models/3/entities')
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await expect(
        page.getByRole('heading', { name: 'Customer & Party', exact: true }),
      ).toBeVisible()

      // Geometry, typography and keyboard focus come from the shared catalogue search component.
      const panel = page.getByRole('region', { name: 'Logical Entities', exact: true })
      const search = panel.getByRole('searchbox', { name: 'Search entities' })
      const surface = panel.getByRole('search')
      const reset = panel.getByRole('button', { name: 'Clear search', exact: true })
      // Entity actions inherit the workspace palette instead of overriding it with brand colors.
      const actions = panel.locator('.logical-entities__action')
      await expect(actions).toHaveCount(2)
      const palette = await actions.first().evaluate((element) => {
        const probe = document.createElement('span')
        element.parentElement.append(probe)
        probe.style.color = 'var(--link-color)'
        const normal = getComputedStyle(probe).color
        probe.style.color = 'var(--link-hover)'
        const hover = getComputedStyle(probe).color
        probe.remove()
        return { normal, hover }
      })
      for (const action of await actions.all()) {
        await expect(action).toHaveCSS('color', palette.normal)
        await action.hover()
        await expect(action).toHaveCSS('color', palette.hover)
        await page.mouse.move(0, 0)
      }
      await expect(surface).toHaveCSS('border-radius', '8px')
      await expect(surface).toHaveCSS('min-height', '32px')
      await expect(search).toHaveCSS('font-size', '13px')
      await expect(reset).toHaveCount(0)
      await page.screenshot({ path: testInfo.outputPath('entity-search.png'), fullPage: true })
      const before = await surface.boundingBox()
      await page.keyboard.press('Tab')
      await search.focus()
      await expect(search).toBeFocused()
      await expect(surface).toHaveCSS('outline-style', 'solid')
      await expect(surface).toHaveCSS('outline-width', '1px')
      expect((await surface.boundingBox()).height).toBe(before.height)
      await surface.screenshot({ path: testInfo.outputPath('entity-search-focus.png') })

      // Searching and resetting preserve the existing debounced server query contract.
      await search.fill('customer')
      await page.clock.runFor(250)
      await expect.poll(() => queries.at(-1)?.search).toBe('customer')
      await search.press('Enter')
      await expect(page).toHaveURL(/#logical-data-models\/3\/entities/)
      await reset.click()
      await expect(search).toHaveValue('')
      await expect(reset).toHaveCount(0)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )

      if (width === 1440 && theme === 'light') {
        // Empty and failed results retain the rounded search field and normal recovery actions.
        await search.fill('missing')
        await page.clock.runFor(250)
        await expect(page.getByRole('status')).toContainText('No matching entities')
        await expect(surface).toHaveCSS('border-radius', '8px')
        fail = true
        await search.fill('customer')
        await page.clock.runFor(250)
        await expect(page.getByRole('alert')).toContainText('could not be loaded')
        fail = false
        await page.getByRole('button', { name: 'Retry' }).click()
        await expect(page.getByRole('cell', { name: 'Customer CUSTOMER' })).toBeVisible()
      }
    })
  }
}

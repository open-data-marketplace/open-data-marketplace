import { test, expect } from '../fixtures/browser.mjs'
import { orangeCatalogue } from '../fixtures/orange-theme.mjs'

for (const width of [390, 768, 1440, 1920]) {
  for (const theme of ['light', 'dark']) {
    test(`Collection domain dropdown at ${width}px in ${theme}`, async ({ page }, testInfo) => {
      // Exercise the real catalogue UI with read-only fixtures, without changing application data.
      await orangeCatalogue(page)
      await page.route('**/api/glossaries?*', (route) =>
        route.fulfill({
          json: [
            { id: 101, name: 'Finance collection', domain_id: 10, glossary_owner_id: 1 },
            { id: 102, name: 'Risk collection', domain_id: 11, glossary_owner_id: 2 },
          ],
        }),
      )
      await page.route('**/api/users/identities?*', (route) =>
        route.fulfill({
          json: [
            { id: 1, username: 'alice', firstname: 'Alice', lastname: 'Example' },
            { id: 2, username: 'bob', firstname: 'Bob', lastname: 'Example' },
          ],
        }),
      )
      await page.route('**/api/domains?*', (route) =>
        route.fulfill({
          json: [
            { id: 10, name: 'Finance', icon: null },
            { id: 11, name: 'Risk', icon: null },
          ],
        }),
      )
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      await page.setViewportSize({ width, height: width === 1920 ? 1080 : 900 })
      await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' })
      await page.goto('/#business-layer')
      await page.clock.runFor(1400)
      await expect(page.locator('.glossary-results tbody tr')).toHaveCount(2)
      const disclosure = page.locator('#glossary-filters .marketplace-filter-panel__trigger')
      if (await disclosure.isVisible()) await disclosure.click()
      const trigger = page.locator('#glossary-domains-trigger')
      await expect(trigger).toHaveText('All domains')
      await trigger.focus()
      await page.keyboard.press('ArrowDown')
      const panel = page.locator('#glossary-domains-panel')
      const search = page.locator('#glossary-domains-search')
      await expect(search).toBeFocused()
      await search.fill('fin')
      await panel.getByRole('checkbox', { name: 'Finance', exact: true }).check()
      await expect(page.locator('.glossary-results tbody tr')).toHaveCount(1)
      await expect(trigger).toHaveText('Selected domains · 1')
      await search.fill('')
      await panel.getByRole('checkbox', { name: 'Risk', exact: true }).check()
      await expect(page.locator('.glossary-results tbody tr')).toHaveCount(2)
      await expect(trigger).toHaveText('Selected domains · 2')
      await trigger.hover()
      await page.screenshot({ path: testInfo.outputPath('domain-dropdown.png'), fullPage: true })
      // The floating panel stays inside the viewport, including the narrow filter drawer.
      const bounds = await panel.boundingBox()
      expect(bounds.x).toBeGreaterThanOrEqual(0)
      expect(bounds.x + bounds.width).toBeLessThanOrEqual(width)
      expect(bounds.y).toBeGreaterThanOrEqual(0)
      expect(bounds.y + bounds.height).toBeLessThanOrEqual(width === 1920 ? 1080 : 900)
      await panel.getByRole('button', { name: 'All domains', exact: true }).click()
      await expect(trigger).toHaveText('All domains')
      await search.fill('no matching domain')
      await expect(panel.getByRole('status')).toHaveText('No domains found')
      await page.keyboard.press('Escape')
      await expect(panel).not.toBeVisible()
      await expect(trigger).toBeFocused()
      // Owner search uses the same searchable picker as issue ownership without altering the collection query.
      const owner = page.locator('#filter-by-glossary-owner')
      await owner.focus()
      await page.keyboard.press('ArrowDown')
      const ownerSearch = page.locator('#filter-by-glossary-owner-search')
      const ownerPanel = page.locator('.app-select__menu')
      await expect(ownerSearch).toBeFocused()
      await ownerSearch.fill('BOB')
      await expect(page.getByRole('option')).toHaveCount(1)
      await page.getByRole('option', { name: 'Bob Example', exact: true }).click()
      await expect(owner).toHaveText('Bob Example')
      await expect(page.locator('.glossary-results tbody tr')).toHaveCount(1)
      await expect(page.locator('.glossary-results tbody')).toContainText('Risk collection')
      await owner.click()
      await expect(ownerSearch).toHaveValue('')
      await ownerSearch.fill('Example')
      await expect(page.getByRole('option')).toHaveCount(2)
      await owner.hover()
      await page.screenshot({ path: testInfo.outputPath('owner-search.png'), fullPage: true })
      const ownerBounds = await ownerPanel.boundingBox()
      expect(ownerBounds.x).toBeGreaterThanOrEqual(0)
      expect(ownerBounds.x + ownerBounds.width).toBeLessThanOrEqual(width)
      expect(ownerBounds.y).toBeGreaterThanOrEqual(0)
      expect(ownerBounds.y + ownerBounds.height).toBeLessThanOrEqual(width === 1920 ? 1080 : 900)
      await ownerSearch.fill('no matching owner')
      await expect(ownerPanel.getByRole('status')).toHaveText('No options found')
      await page.keyboard.press('Escape')
      await expect(ownerSearch).not.toBeVisible()
      await expect(owner).toBeFocused()
      await expect(owner).toHaveText('Bob Example')
      await expect(page.locator('.glossary-results tbody tr')).toHaveCount(1)
      await owner.click()
      await page.getByRole('option', { name: 'All owners', exact: true }).click()
      await expect(page.locator('.glossary-results tbody tr')).toHaveCount(2)
      if (width <= 720) await page.keyboard.press('Escape')
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      expect(errors).toEqual([])
    })
  }
}

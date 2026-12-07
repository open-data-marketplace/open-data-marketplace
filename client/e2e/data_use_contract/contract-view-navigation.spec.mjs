import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

// Contract queue navigation is tested against isolated reads; no live access decisions are changed.
for (const width of [1440, 768, 390])
  for (const theme of ['light', 'dark']) {
    test(`shared contract tabs preserve queue scope ${width} ${theme}`, async ({ page }) => {
      await uxCatalogue(page)
      await page.route('**/api/**', async (route) => {
        const path = new URL(route.request().url()).pathname
        if (path === '/api/data-use-contracts')
          return route.fulfill({
            json: {
              items: [],
              total: 0,
              page: 1,
              page_size: 10,
              total_pages: 1,
            },
          })
        if (path === '/api/data-use-contracts/summary')
          return route.fulfill({
            json: {
              total: 0,
              my_reviews: 0,
              my_requests: 0,
              approved: 0,
            },
          })
        return route.fallback()
      })
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      await page.setViewportSize({ width, height: 900 })
      await page.goto('/#data-use-contracts?search=Customer&domain_id=2')
      await page.clock.runFor(1000)
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
      const tabs = page.getByRole('tablist', { name: 'Contract views' })
      const all = tabs.getByRole('tab', { name: /^All contracts/ })
      const reviews = tabs.getByRole('tab', { name: /^My reviews/ })
      await all.focus()
      const before = page.url()
      await all.press('Alt+ArrowRight')
      expect(page.url()).toBe(before)
      await expect(all).toHaveAttribute('aria-selected', 'true')
      await all.press('ArrowRight')
      await expect(reviews).toHaveAttribute('aria-selected', 'true')
      await expect(reviews).toBeFocused()
      expect(page.url()).toContain('search=Customer')
      expect(page.url()).toContain('domain_id=2')
      expect(page.url()).toContain('view=reviews')
      await expect(page.locator('#duc-results')).toHaveAttribute(
        'aria-labelledby',
        'duc-tab-reviews',
      )
      await reviews.press('End')
      await expect(tabs.getByRole('tab', { name: /^Approved/ })).toBeFocused()
      await page.locator('#duc-tab-approved').press('Home')
      await expect(all).toBeFocused()
      const selectedLabelColor = await all.evaluate((tab) => getComputedStyle(tab).color)
      await expect(all).toHaveCSS('border-bottom-color', selectedLabelColor)
      await expect(reviews).toHaveCSS('border-bottom-color', 'rgba(0, 0, 0, 0)')
      expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(
        false,
      )
      expect(errors).toEqual([])
      await page.screenshot({ path: test.info().outputPath('contract-tabs.png'), fullPage: true })
    })
  }

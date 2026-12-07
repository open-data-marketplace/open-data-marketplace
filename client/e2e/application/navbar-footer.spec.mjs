import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

test('section directory hover stays padded and separate from its divider', async ({ page }) => {
  await uxCatalogue(page)
  for (const width of [1440, 768, 390]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height: 900 })
      await page.goto('/?navbar-footer-review#discover')
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
      if (width < 1100)
        await page.getByRole('button', { name: 'Toggle navigation', exact: true }).click()
      await page.locator('.more-trigger').click()
      const link = page.getByRole('link', { name: 'View all sections', exact: true })
      await link.hover()
      // The directory action shares the menu's inset rounded surface, not its separator.
      const geometry = await link.evaluate((element) => {
        const style = getComputedStyle(element)
        const footer = element.parentElement.getBoundingClientRect()
        return {
          radius: parseFloat(style.borderTopLeftRadius),
          left: parseFloat(style.paddingLeft),
          right: parseFloat(style.paddingRight),
          topBorder: parseFloat(style.borderTopWidth),
          dividerGap: element.getBoundingClientRect().top - footer.top,
          height: element.getBoundingClientRect().height,
        }
      })
      expect(geometry.radius).toBeGreaterThan(0)
      expect(geometry.left).toBeGreaterThan(0)
      expect(geometry.right).toBe(geometry.left)
      expect(geometry.topBorder).toBe(0)
      expect(geometry.dividerGap).toBeGreaterThan(0)
      expect(geometry.height).toBeGreaterThanOrEqual(40)
      expect(await link.evaluate((element) => element.matches(':hover'))).toBe(true)
      await expect(link).not.toHaveCSS('background-color', 'rgba(0, 0, 0, 0)')
      await link.screenshot({
        path: test.info().outputPath(`footer-${width}-${theme}-hover.png`),
      })
      await link.press('Shift+Tab')
      await page.keyboard.press('Tab')
      await expect(link).toBeFocused()
      await expect(link).toHaveCSS('outline-style', 'solid')
      await link.press('Enter')
      await expect(page).toHaveURL(/#sections$/)
      await expect(page.locator('.more-panel')).toBeHidden()
    }
  }
})

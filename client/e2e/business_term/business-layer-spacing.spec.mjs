import { test, expect } from '../fixtures/browser.mjs'
import { orangeCatalogue } from '../fixtures/orange-theme.mjs'

for (const width of [320, 390, 768, 1024, 1440, 1920]) {
  for (const theme of ['light', 'dark']) {
    test(`Business layer tabs share their content gap at ${width}px in ${theme}`, async ({
      page,
    }, testInfo) => {
      // Compare both tab bodies directly so Collections cannot accumulate another layer of spacing.
      await orangeCatalogue(page)
      await page.setViewportSize({ width, height: 1000 })
      await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' })
      await page.goto('/#business-layer')
      await page.clock.runFor(1400)
      const collections = page.locator('.glossary-layout')
      await expect(collections).toBeVisible()
      const navigation = page.getByRole('tablist', { name: 'Business layer views' })
      const content = collections
      const gap =
        (await content.boundingBox()).y -
        ((await navigation.boundingBox()).y + (await navigation.boundingBox()).height)
      await page.screenshot({ path: testInfo.outputPath('collections.png') })
      await page.getByRole('tab', { name: 'Objects & attributes', exact: true }).click()
      const items = page.locator('.business-terms-overview__layout')
      await expect(items).toBeVisible()
      const referenceGap =
        (await items.boundingBox()).y -
        ((await navigation.boundingBox()).y + (await navigation.boundingBox()).height)
      expect(Math.abs(gap - referenceGap)).toBeLessThanOrEqual(1)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({ path: testInfo.outputPath('objects-and-attributes.png') })
      // Returning to Collections retains its actions and the shared narrow-screen disclosure.
      await page.getByRole('tab', { name: 'Collections', exact: true }).click()
      await expect(
        page.getByRole('button', { name: 'Create collection', exact: true }),
      ).toBeVisible()
      if (width <= 900) {
        await page.getByRole('button', { name: 'Filters', exact: true }).click()
        await expect(
          page.locator('#glossary-filters .marketplace-filter-panel__body'),
        ).toBeVisible()
        await page.keyboard.press('Escape')
        await expect(
          page.locator('#glossary-filters .marketplace-filter-panel__body'),
        ).not.toBeVisible()
      }
    })
  }
}

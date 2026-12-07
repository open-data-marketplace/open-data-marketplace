import { test, expect } from '../fixtures/browser.mjs'
import { buttonContrasts } from '../fixtures/button-contrast.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

test('dropdown rows stay separated and icon tiles remain distinct in every interaction state', async ({
  page,
}, testInfo) => {
  await uxCatalogue(page)
  for (const width of [1440, 768, 390]) {
    await page.setViewportSize({ width, height: 1024 })
    for (const theme of ['light', 'dark']) {
      await page.goto(`/?navbar-spacing=${width}-${theme}#classifications`)
      await page.waitForLoadState('networkidle')
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
      if (width < 1100)
        await page.getByRole('button', { name: 'Toggle navigation', exact: true }).click()
      const trigger = page.getByRole('button', { name: 'More', exact: true })
      await trigger.click()
      const panel = page.locator('.more-panel')
      const gaps = await panel.locator('section').evaluateAll((sections) =>
        sections.flatMap((section) => {
          const rows = [...section.querySelectorAll(':scope > a, :scope > button')]
          return rows
            .slice(1)
            .map(
              (row, index) =>
                row.getBoundingClientRect().top - rows[index].getBoundingClientRect().bottom,
            )
        }),
      )
      // The adaptive menu may contain additional permitted destinations.
      expect(gaps.length).toBeGreaterThan(0)
      for (const gap of gaps) expect(gap).toBeCloseTo(8, 1)
      const insets = await panel.locator('section > :is(a, button)').evaluateAll((rows) =>
        rows.map((row) => {
          const bounds = row.getBoundingClientRect()
          const icon = row.querySelector('.more-panel__icon').getBoundingClientRect()
          return {
            left: icon.left - bounds.left,
            right: Number.parseFloat(getComputedStyle(row).paddingRight),
          }
        }),
      )
      for (const inset of insets) {
        expect(inset.left).toBeCloseTo(8, 1)
        expect(inset.right).toBeCloseTo(8, 1)
      }
      const entry = panel.locator('a[href="#critical-data-elements"]')
      const selected = panel.locator('a[aria-current="page"]')
      const expectDistinctTile = async (row) => {
        const colors = await row.evaluate((element) => ({
          row: getComputedStyle(element).backgroundColor,
          tile: getComputedStyle(element.querySelector('.more-panel__icon')).backgroundColor,
        }))
        expect(colors.tile).not.toBe(colors.row)
      }
      await expectDistinctTile(entry)
      await expectDistinctTile(selected)
      await entry.hover()
      await expectDistinctTile(entry)
      const contrast = await buttonContrasts(page, '.more-panel :is(a, button)')
      expect(contrast.filter((control) => control.ratio < control.minimum)).toEqual([])
      await panel.screenshot({
        path: testInfo.outputPath(`navbar-${width}-${theme}-hover.png`),
      })
      await trigger.focus()
      // Follow the current adaptive menu order rather than assuming two preceding links.
      for (const destination of await panel.locator('section a').all()) {
        await page.keyboard.press('Tab')
        if ((await destination.getAttribute('href')) === '#critical-data-elements') break
      }
      await expect(entry).toBeFocused()
      await expect(entry).toHaveCSS('outline-style', 'solid')
      await expectDistinctTile(entry)
      const focusedContrast = await buttonContrasts(page, '.more-panel :is(a, button)')
      expect(focusedContrast.filter((control) => control.ratio < control.minimum)).toEqual([])
      const box = await panel.boundingBox()
      expect(box.x).toBeGreaterThanOrEqual(0)
      expect(box.x + box.width).toBeLessThanOrEqual(width)
      await page.keyboard.press('Escape')
      await expect(panel).toBeHidden()
    }
  }
})

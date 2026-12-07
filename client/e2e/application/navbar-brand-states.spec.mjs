import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'
import { buttonContrasts } from '../fixtures/button-contrast.mjs'

// Global brand navigation must behave identically before and after entering a catalogue workspace.
for (const width of [1440, 768, 390])
  for (const theme of ['light', 'dark']) {
    test(`navbar orange states are consistent at ${width}px in ${theme}`, async ({
      page,
    }, testInfo) => {
      await uxCatalogue(page, { preset: 'orange' })
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      await page.setViewportSize({ width, height: 900 })
      let hoverPalette
      for (const [route, selected] of [
        ['discover', '.primary-navigation > a[href="#discover"]'],
        ['products', '.primary-navigation > a[href="#products"]'],
        ['business-layer', '.more-trigger.is-active'],
      ]) {
        await page.goto('/#' + route)
        await page.clock.runFor(1000)
        await page.waitForLoadState('networkidle')
        await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
        const toggle = page.getByRole('button', { name: 'Toggle navigation', exact: true })
        if (await toggle.isVisible()) await toggle.click()
        const more = page.getByRole('button', { name: 'More', exact: true })
        const panel = page.locator('#marketplace-more-panel')
        const compact = width < 1100
        if (compact) await more.click()
        const active = compact ? more : page.locator(selected)
        await expect(active).toBeVisible()
        expect(await active.evaluate((el) => getComputedStyle(el, '::after').backgroundColor)).toBe(
          'rgb(255, 102, 0)',
        )
        const target = compact
          ? panel.locator('section a').first()
          : page.locator('.primary-navigation > a[href="#use-cases"]')
        await target.hover()
        const palette = await target.evaluate((el) => ({
          color: getComputedStyle(el).color,
          background: getComputedStyle(el).backgroundColor,
        }))
        expect(palette.color).toBe(theme === 'light' ? 'rgb(173, 69, 0)' : 'rgb(255, 173, 112)')
        if (hoverPalette) expect(palette).toEqual(hoverPalette)
        hoverPalette = palette
        await page.screenshot({ path: testInfo.outputPath(route + '-hover.png') })
        if (route === 'business-layer') {
          // Page-level tabs retain their separate navy/theme-aware selection role.
          await expect(page.getByRole('tab', { name: 'Collections', exact: true })).toHaveCSS(
            'border-bottom-color',
            theme === 'light' ? 'rgb(16, 38, 74)' : 'rgb(183, 200, 232)',
          )
        }
        await more.hover()
        await expect(more).toHaveCSS('background-color', palette.background)
        if (!compact) await more.click()
        await expect(panel).toBeVisible()
        const entry = panel.locator('section a').first()
        await entry.hover()
        await expect(entry).toHaveCSS('color', palette.color)
        await expect(entry).toHaveCSS('background-color', palette.background)
        const contrast = await buttonContrasts(
          page,
          '.primary-navigation > a, .more-trigger, .more-panel :is(a,button)',
        )
        expect(contrast.filter((control) => control.ratio < control.minimum)).toEqual([])
        await entry.focus()
        await expect(entry).toBeFocused()
        await page.keyboard.press('Escape')
        await expect(panel).toBeHidden()
        expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(
          false,
        )
      }
      expect(errors).toEqual([])
    })
  }

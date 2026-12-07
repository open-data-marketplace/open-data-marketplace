import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { buttonContrasts } from '../fixtures/button-contrast.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

test('navbar agent icon opens chat across viewports and themes', async ({ page }) => {
  const state = await uxCatalogue(page)
  await page.route('**/api/agent/readiness', (route) =>
    route.fulfill({ json: { ready: true, reason: 'ready' } }),
  )
  await page.route('**/api/agent/conversations', (route) => route.fulfill({ json: [] }))
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  const screenshots = 'test-results/navbar-agent'
  await mkdir(screenshots, { recursive: true })
  // The shortcut stays outside the closed account menu, including on small screens.
  for (const [width, height] of [
    [1440, 900],
    [1920, 1080],
    [768, 1024],
    [390, 844],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height })
      await page.goto('/#discover')
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
      const launcher = page.getByRole('link', { name: 'Ask the Agent', exact: true })
      await expect(launcher).toBeVisible()
      await expect(page.locator('.profile-menu')).not.toHaveAttribute('open', '')
      await launcher.hover()
      const contrast = await buttonContrasts(page, '.agent-launcher')
      expect(contrast.filter((control) => control.ratio < control.minimum)).toEqual([])
      await launcher.focus()
      await page.keyboard.press('Tab')
      await page.keyboard.press('Shift+Tab')
      await expect(launcher).toBeFocused()
      await expect(launcher).toHaveCSS('outline-style', 'solid')
      await page.locator('.global-header').screenshot({
        path: `${screenshots}/${width}-${theme}-header.png`,
      })
      await launcher.press('Enter')
      await expect(page).toHaveURL(/#ask-the-agent$/)
      await expect(launcher).toHaveAttribute('aria-current', 'page')
      await expect(
        page.getByPlaceholder('Ask about data products, definitions or use cases...'),
      ).toBeVisible()
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
      ).toBeLessThanOrEqual(0)
      await page.screenshot({ path: `${screenshots}/${width}-${theme}-chat.png` })
    }
  }
  expect(errors).toEqual([])
  expect(state.unexpected).toEqual([])
})

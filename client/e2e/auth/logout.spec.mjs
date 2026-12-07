import { privateAccessMode } from '../fixtures/browser.mjs'
import { mkdir } from 'node:fs/promises'
import { test, expect } from '@playwright/test'

// Failed logout must offer a visible retry without replacing the signed-in page.
for (const failure of ['network', 'server']) {
  test(`preserves the session after ${failure} logout failure and retries`, async ({ page }) => {
    const user = {
      id: 7,
      username: 'alex',
      firstname: 'Alex',
      lastname: 'Example',
      email: 'alex@example.test',
      role: 'guest',
      roles_and_responsibilities: [],
    }
    let attempts = 0
    await page.route('**/api/**', async (route) => {
      // Keep session behavior independent of catalogue data and external services.
      const path = new URL(route.request().url()).pathname
      if (path === '/api/auth/session') return route.fulfill({ json: user })
      if (path === '/api/auth/logout') {
        attempts += 1
        if (attempts === 1) {
          if (failure === 'network') return route.abort('failed')
          return route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
        }
        return route.fulfill({ status: 204 })
      }
      return route.fulfill({ json: [] })
    })
    await privateAccessMode(page)
    await page.goto('/#discover')
    await page.getByLabel("alex's profile", { exact: true }).click()
    await page.getByRole('button', { name: 'Log out', exact: true }).click()
    await expect(page.getByRole('alert')).toContainText('Logout could not be confirmed')
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Discover trusted data')

    // Check the warning and retry control across the supported layout and theme modes.
    const directory = process.env.E2E_ARTIFACT_DIR
    if (directory) await mkdir(directory, { recursive: true })
    for (const theme of ['light', 'dark']) {
      await page.emulateMedia({ colorScheme: theme })
      for (const width of [1536, 1024, 390]) {
        await page.setViewportSize({ width, height: 1024 })
        await expect(page.getByRole('alert')).toBeVisible()
        await expect(page.getByRole('button', { name: 'Retry logout' })).toBeEnabled()
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
          true,
        )
        if (directory)
          await page.screenshot({ path: `${directory}/logout-${failure}-${theme}-${width}.png` })
      }
    }
    await page.getByRole('button', { name: 'Retry logout' }).click()
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(
      'Welcome to Open Data Marketplace',
    )
    expect(attempts).toBe(2)
  })
}

import { test as base } from '@playwright/test'
export { expect } from '@playwright/test'

// Reuse an installed browser over CDP when the Linux validation host has no bundled Chromium.
export const test = process.env.MARKETPLACE_BROWSER_CDP
  ? base.extend({
      browser: [
        async ({ playwright }, use) => {
          const browser = await playwright.chromium.connectOverCDP(
            process.env.MARKETPLACE_BROWSER_CDP,
          )
          await use(browser)
          await browser.close()
        },
        { scope: 'worker' },
      ],
    })
  : base

export async function privateAccessMode(page) {
  // Existing isolated signed-in UI fixtures explicitly retain their original private entry contract.
  await page.route('**/api/config/public', (route) =>
    route.fulfill({
      json: { access_mode: 'private', authentication_enabled: true, registration_enabled: true },
    }),
  )
}

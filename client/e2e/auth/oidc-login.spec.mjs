import { privateAccessMode } from '../fixtures/browser.mjs'
import { expect, test } from '@playwright/test'
import brandingDefaults from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

const layouts = [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-dark', 1536, 1024, 'dark'],
  ['tablet-light', 834, 1112, 'light'],
  ['tablet-dark', 1112, 834, 'dark'],
  ['mobile-light', 390, 844, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]

async function methods(page, local, microsoft, google = false) {
  // Installation bootstrap stays local so provider rendering cannot wait on an unavailable API.
  await page.route('**/api/branding/public', (route) =>
    route.fulfill({ json: { ...brandingDefaults, revision: 1 } }),
  )
  // The provider is mocked; these UI tests never claim a live Microsoft login.
  await page.route('**/api/auth/session', (route) => route.fulfill({ json: null }))
  await page.route('**/api/auth/providers', (route) =>
    route.fulfill({ json: { local, microsoft, google } }),
  )
}

for (const [name, width, height, colorScheme] of layouts) {
  test(`Google sign-in layout: ${name}`, async ({ page }, testInfo) => {
    // Google shares the established login layout and keyboard interaction with Microsoft.
    await page.setViewportSize({ width, height })
    await page.emulateMedia({ colorScheme })
    await methods(page, true, false, true)
    await privateAccessMode(page)
    await page.goto('/')
    const google = page.getByRole('button', { name: 'Sign in with Google' })
    await expect(google).toBeVisible()
    await expect(page.getByRole('button', { name: 'Sign in with Microsoft' })).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeDisabled()
    await google.focus()
    await expect(google).toBeFocused()
    await google.hover()
    expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false)
    await page.screenshot({ path: testInfo.outputPath(`google-${name}.png`), fullPage: true })
  })
  test(`hybrid sign-in layout: ${name}`, async ({ page }, testInfo) => {
    // Preserve the established login layout across supported viewports and themes.
    await page.setViewportSize({ width, height })
    await page.emulateMedia({ colorScheme })
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await methods(page, true, true)
    await privateAccessMode(page)
    await page.goto('/')
    await expect(page.getByRole('button', { name: 'Sign in with Microsoft' })).toBeVisible()
    await expect(page.locator('.sso-login .sso-logo')).toBeVisible()
    await expect(page.locator('#username')).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false)
    expect(errors).toEqual([])
    await page.screenshot({ path: testInfo.outputPath(`${name}.png`), fullPage: true })
  })
}

test('OIDC-only mode handles a callback error and starts backend sign-in', async ({ page }) => {
  // Only safe fixed copy is shown even if an untrusted error parameter is supplied.
  await methods(page, false, true)
  await page.route('**/api/auth/oidc/login', (route) =>
    route.fulfill({ contentType: 'text/html', body: '<h1>Backend sign-in invoked</h1>' }),
  )
  await privateAccessMode(page)
  await page.goto('/?auth_error=untrusted-provider-error')
  await expect(page.getByRole('alert')).toContainText('Single sign-on could not be completed')
  await expect(page.locator('#username')).toHaveCount(0)
  await expect(page.locator('.sso-login .sso-logo')).toBeVisible()
  await expect(page).not.toHaveURL(/auth_error/)
  await page.getByRole('button', { name: 'Sign in with Microsoft' }).click()
  await expect(page.getByRole('heading', { name: 'Backend sign-in invoked' })).toBeVisible()
})

test('local mode does not display enterprise sign-in', async ({ page }) => {
  // Password-only deployments retain their existing local form.
  await methods(page, true, false)
  await privateAccessMode(page)
  await page.goto('/')
  await expect(page.locator('#username')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Sign in with Microsoft' })).toHaveCount(0)
})

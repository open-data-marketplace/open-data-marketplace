import { privateAccessMode } from '../fixtures/browser.mjs'
import { mkdir } from 'node:fs/promises'
import { expect, test } from '@playwright/test'
import branding from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

const user = {
  id: 1,
  username: 'alice',
  firstname: 'Alice',
  lastname: 'Example',
  email: 'alice@example.test',
  role: 'admin',
  roles_and_responsibilities: [],
}

// Inspect session recovery across the marketplace's supported layouts and themes.
async function inspectRecovery(page, state) {
  const directory = process.env.E2E_ARTIFACT_DIR
  if (directory) await mkdir(directory, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.evaluate((mode) => {
      document.documentElement.dataset.theme = mode
    }, theme)
    for (const width of [1536, 900, 390]) {
      await page.setViewportSize({ width, height: 1024 })
      await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      if (directory)
        await page.screenshot({
          path: `${directory}/session-${state}-${theme}-${width}.png`,
          fullPage: true,
        })
    }
  }
}

for (const failure of ['network', 'server']) {
  test(`retries an unavailable ${failure} session check without losing the destination`, async ({
    page,
  }) => {
    let attempts = 0
    await page.route('**/api/**', async (route) => {
      // An unavailable identity service must never be presented as a signed-out session.
      if (new URL(route.request().url()).pathname === '/api/auth/providers')
        return route.fulfill({ json: { local: true, microsoft: false, google: false } })
      if (new URL(route.request().url()).pathname === '/api/auth/session') {
        if (++attempts === 1)
          return failure === 'network'
            ? route.abort('failed')
            : route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
        return route.fulfill({ json: null })
      }
      return route.fulfill({ json: [] })
    })
    await privateAccessMode(page)
    await page.goto('/#products/30/edit')
    await expect(page.getByRole('heading', { name: 'Marketplace unavailable' })).toBeVisible()
    await expect(page.getByLabel('Username', { exact: true })).toHaveCount(0)
    await inspectRecovery(page, failure)
    const retry = page.getByRole('button', { name: 'Retry session check' })
    // The recovery action must keep its white label against the darker hover fill.
    for (const theme of ['light', 'dark']) {
      await page.evaluate((mode) => {
        document.documentElement.dataset.theme = mode
      }, theme)
      await retry.hover()
      expect(await retry.evaluate((button) => getComputedStyle(button).color)).toBe(
        'rgb(255, 255, 255)',
      )
    }
    await retry.click()
    await expect(page.getByLabel('Username', { exact: true })).toBeVisible()
    await expect(page).toHaveURL(/#products\/30\/edit$/)
    expect(attempts).toBe(2)
  })
}

test('resumes an unsaved product after signing in again', async ({ page }) => {
  const product = {
    id: 30,
    name: 'Customer 360',
    definition: 'Trusted customer data.',
    type: 'subject-oriented',
    status: 'published',
    update_frequency: 'daily',
    data_product_owner_id: 1,
    domain_id: 10,
    certification_status: true,
    icon: 'database',
    last_updated: '2026-10-13T10:00:00Z',
  }
  let writes = 0
  await page.route('**/api/**', async (route) => {
    // Reject the first save to simulate expiry without replaying a write after login.
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname.replace('/api', '')
    if (path === '/data-products/30/ui-updates' && request.method() === 'PUT') {
      writes++
      return route.fulfill({ status: 401, json: { detail: 'Session expired' } })
    }
    let body = []
    if (path === '/auth/session' || path === '/auth/login') body = user
    else if (path === '/auth/providers') body = { local: true, microsoft: false, google: false }
    else if (path === '/branding/public') body = { ...branding, preset: 'blue', revision: 1 }
    else if (path === '/data-products/30') body = product
    else if (path === '/domains')
      body = [
        {
          id: 10,
          name: 'Customer',
          description: 'Customer data',
          functional_owner_id: 1,
          icon: 'users',
        },
      ]
    else if (path === '/users' || path === '/users/identities') body = [user]
    else if (path === '/authorization/capabilities')
      body = {
        resource_type: url.searchParams.get('resource_type'),
        edit: true,
        create: true,
        manage_assets: true,
        certify: true,
      }
    else if (path.startsWith('/authorization/capabilities/'))
      // Keep the product's existing domain selectable while exercising only session expiry.
      body = {
        resource_type: url.searchParams.get('resource_type'),
        items: [{ resource_id: 10, capabilities: { create: true, edit: true } }],
      }
    else if (
      path === '/asset-types' ||
      path === '/source-systems' ||
      path.startsWith('/data-products/30/assets') ||
      path === '/data-products/30/available-assets'
    )
      body = { items: [], total: 0 }
    return route.fulfill({ json: body })
  })
  await privateAccessMode(page)
  await page.goto('/#products/30/edit')
  await page.locator('#data-product-name').fill('Unsaved customer product')
  await page.locator('.data-product-editor__save').click()
  await expect(page.getByRole('heading', { name: 'Sign in again' })).toBeVisible()
  await expect(page.locator('.session-notice__icon')).toHaveCSS(
    'background-color',
    'rgb(29, 78, 216)',
  )
  await expect(page.getByLabel('Username', { exact: true })).toBeFocused()
  await inspectRecovery(page, 'expired')
  await page.keyboard.press('Escape')
  await expect(page.getByRole('heading', { name: 'Sign in again' })).toBeVisible()
  await page.getByLabel('Username', { exact: true }).fill('alice')
  await page.getByLabel('Password', { exact: true }).fill('example-password')
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.locator('#data-product-name')).toHaveValue('Unsaved customer product')
  await expect(page.locator('#data-product-name')).toBeVisible()
  await expect(page).toHaveURL(/#products\/30\/edit$/)
  expect(writes).toBe(1)
})

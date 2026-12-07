import { test, expect } from '@playwright/test'
import { readFileSync, mkdirSync } from 'node:fs'
import { resolve } from 'node:path'

// Real sessions and catalogue records come from a guarded, disposable MySQL fixture.
const fixturePath = process.env.MARKETPLACE_BUSINESS_LAYER_FIXTURE
const fixture = fixturePath ? JSON.parse(readFileSync(fixturePath, 'utf8')) : null
const output = resolve(process.env.BUSINESS_LAYER_EVIDENCE ?? '../work/business-layer-validation')
mkdirSync(output, { recursive: true })
test.setTimeout(120000)
test.use({ actionTimeout: 20000 })
test.skip(!fixture, 'Prepare the isolated Business layer browser fixture first')

test.beforeEach(async ({ context }) => {
  // The same signed cookie exercises server authorization for every page and mutation.
  await context.addCookies([
    {
      name: 'marketplace_session',
      value: fixture.session,
      url: process.env.E2E_BASE_URL ?? 'http://127.0.0.1:8080',
    },
  ])
})

test('matches the approved landing composition across viewports and themes', async ({ page }) => {
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  for (const theme of ['light', 'dark']) {
    for (const [width, height] of [
      [1024, 1000],
      [1440, 900],
      [1920, 1080],
      [768, 1024],
      [390, 844],
      [320, 800],
    ]) {
      await page.setViewportSize({ width, height })
      await page.goto('/#business-layer')
      await page.evaluate((value) => localStorage.setItem('marketplace-appearance', value), theme)
      await page.reload()
      await expect(
        page.getByRole('heading', { level: 1, name: 'Business layer', exact: true }),
      ).toBeVisible({ timeout: 20000 })
      await expect(page.getByRole('tab', { name: 'Collections', exact: true })).toHaveAttribute(
        'aria-selected',
        'true',
      )
      await page.screenshot({
        path: resolve(output, `collections-${width}-${theme}.png`),
        fullPage: true,
      })
      await page.getByRole('tab', { name: 'Objects & attributes', exact: true }).click()
      await expect(page.locator('.business-terms-card tbody tr')).toHaveCount(6)
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      await expect(page.getByRole('link', { name: 'CDE · Enterprise', exact: true })).toBeVisible()
      const geometry = await page.evaluate(() => ({
        width: innerWidth,
        document: document.documentElement.scrollWidth,
      }))
      expect(geometry.document).toBeLessThanOrEqual(geometry.width)
      await page.screenshot({
        path: resolve(output, `landing-${width}-${theme}.png`),
        fullPage: true,
      })
    }
  }
  expect(errors).toEqual([])
})

test('filters Objects, Attributes, Collections, search and CDE designations', async ({ page }) => {
  // Filter semantics mirror the term list while keeping the Business layer scope.
  await page.goto('/#business-layer')
  await page.getByRole('tab', { name: 'Objects & attributes', exact: true }).click()
  await expect(page.locator('.business-terms-card tbody tr')).toHaveCount(6)
  await page.locator('#business-layer-kind-filter').click()
  await page.getByRole('option', { name: 'Business Attributes', exact: true }).click()
  await expect(page.locator('.business-terms-card tbody tr')).toHaveCount(3)
  await page.locator('#business-layer-cde-filter').click()
  await page.getByRole('option', { name: 'Has CDE designation', exact: true }).click()
  await expect(page.locator('.business-terms-card tbody tr')).toHaveCount(1)
  await page.getByRole('button', { name: 'Reset', exact: true }).click()
  await page
    .getByRole('searchbox', { name: 'Search objects and attributes' })
    .fill('does-not-exist')
  await expect(
    page.getByRole('heading', { name: 'No matching objects or attributes found' }),
  ).toBeVisible()
  await page.screenshot({ path: resolve(output, 'empty-search.png'), fullPage: true })
  await page.getByRole('button', { name: 'Clear filters', exact: true }).click()
  await page.getByRole('link', { name: 'Customer', exact: true }).click()
  await expect(page.getByRole('heading', { level: 1, name: 'Customer', exact: true })).toBeVisible()
  await expect(page.getByText('Business Object', { exact: true }).first()).toBeVisible()
  await page.screenshot({ path: resolve(output, 'object-detail.png'), fullPage: true })
})

test('manages empty Collections and reuses the create and promotion forms', async ({ page }) => {
  // Empty Collections stay manageable, and creation selectors include general Glossaries as well.
  await page.goto('/#business-layer')
  await page.getByRole('tab', { name: 'Collections', exact: true }).click()
  await expect(page.getByRole('link', { name: 'Policy foundations', exact: true })).toBeVisible()
  await expect(page.locator('.glossary-term-count').filter({ hasText: 'Loading...' })).toHaveCount(
    0,
  )
  await expect(page.getByText('Empty Collection', { exact: true })).toBeVisible()
  await page.screenshot({ path: resolve(output, 'collections.png'), fullPage: true })
  await page.getByRole('button', { name: 'Create Collection', exact: true }).click()
  await expect(
    page.getByRole('heading', { level: 1, name: 'Create a new Collection' }),
  ).toBeVisible()
  const collectionName = `Browser Collection ${Date.now()}`
  await page.getByLabel('Collection name').fill(collectionName)
  await page.getByRole('combobox', { name: 'Domain', exact: true }).click()
  await page.getByRole('option', { name: /^Customer/ }).click()
  await page.screenshot({ path: resolve(output, 'create-collection.png'), fullPage: true })
  await page.getByRole('button', { name: 'Create Collection', exact: true }).click()
  await expect(page.getByRole('link', { name: collectionName, exact: true })).toBeVisible()
  const createdCollections = await (
    await page.request.get('/api/glossaries?scope=collection_management')
  ).json()
  const createdCollection = createdCollections.find((row) => row.name === collectionName)
  expect(createdCollection.is_collection).toBe(true)
  await page.goto('/#business-layer/create')
  await expect(
    page.getByRole('heading', { level: 1, name: 'Create business object' }),
  ).toBeVisible()
  await page.locator('#business-term-glossary').click()
  await expect(page.getByRole('option', { name: /Enterprise terminology/ })).toBeVisible()
  await expect(page.getByRole('option', { name: /Policy foundations/ })).toBeVisible()
  await page.getByRole('option', { name: /Customer foundations/ }).click()
  await page.screenshot({ path: resolve(output, 'create-object.png'), fullPage: true })
  await page.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(page.getByRole('dialog', { name: 'Discard unsaved changes?' })).toBeVisible()
  await page.getByRole('button', { name: 'Discard changes', exact: true }).click()
  await page.goto(`/#business-terms/${fixture.terms['Customer retention']}/edit`)
  await page.locator('#business-term-kind').click()
  await page.getByRole('option', { name: 'Business Attribute', exact: true }).click()
  await expect(
    page.getByRole('heading', { level: 1, name: 'Edit business attribute' }),
  ).toBeVisible()
  await page.screenshot({ path: resolve(output, 'promote-term.png'), fullPage: true })
  await page.locator('#business-term-status').click()
  await page.getByRole('option', { name: 'Published', exact: true }).click()
  await page.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect(
    page.getByRole('heading', { level: 1, name: 'Customer retention', exact: true }),
  ).toBeVisible()
  const promoted = await (
    await page.request.get(`/api/business-terms/${fixture.terms['Customer retention']}`)
  ).json()
  expect(promoted.kind).toBe('business_attribute')
  // Restore the shared fixture through the same editor workflow after checking promotion.
  await page.goto(`/#business-terms/${promoted.id}/edit`)
  await page.locator('#business-term-kind').click()
  await page.getByRole('option', { name: 'Business Term', exact: true }).click()
  await page.locator('#business-term-status').click()
  await page.getByRole('option', { name: 'Published', exact: true }).click()
  await page.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect(
    page.getByRole('heading', { level: 1, name: 'Customer retention', exact: true }),
  ).toBeVisible()
  const restored = await (await page.request.get(`/api/business-terms/${promoted.id}`)).json()
  expect(restored.kind).toBe('business_term')
  await page.request.delete(`/api/glossaries/${createdCollection.id}`, {
    headers: { 'X-Marketplace-CSRF': '1' },
  })
})

test('renders loading, recoverable errors and keyboard focus', async ({ page }) => {
  let release
  const pending = new Promise((resolve) => {
    release = resolve
  })
  await page.route('**/api/business-terms?**', async (route) => {
    await pending
    await route.continue()
  })
  await page.goto('/#business-layer')
  await page.getByRole('tab', { name: 'Objects & attributes', exact: true }).click()
  await expect(page.getByText('Loading objects and attributes...', { exact: true })).toBeVisible()
  await page.screenshot({ path: resolve(output, 'loading.png'), fullPage: true })
  release()
  await expect(page.locator('.business-terms-card tbody tr')).toHaveCount(6)
  await page.unroute('**/api/business-terms?**')
  await page.route('**/api/business-terms?**', (route) =>
    route.fulfill({
      status: 503,
      contentType: 'application/json',
      body: JSON.stringify({ detail: 'Temporary catalogue outage' }),
    }),
  )
  await page.reload()
  await page.getByRole('tab', { name: 'Objects & attributes', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('Objects and attributes could not be loaded')
  await page.screenshot({ path: resolve(output, 'error.png'), fullPage: true })
  await page.unroute('**/api/business-terms?**')
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(page.locator('.business-terms-card tbody tr')).toHaveCount(6)
  await page.getByRole('tab', { name: 'Objects & attributes', exact: true }).focus()
  await page.keyboard.press('ArrowRight')
  await expect(page.getByRole('tab', { name: 'Collections', exact: true })).toBeFocused()
  await page.keyboard.press('ArrowLeft')
  await page.locator('#business-layer-kind-filter').focus()
  await page.getByRole('tab', { name: 'Objects & attributes', exact: true }).hover()
  await page.screenshot({ path: resolve(output, 'focus-hover.png'), fullPage: true })
})

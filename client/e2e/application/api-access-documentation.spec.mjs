import { mkdir } from 'node:fs/promises'
import { test, expect } from '@playwright/test'
import { privateAccessMode } from '../fixtures/browser.mjs'

const directory =
  process.env.E2E_ARTIFACT_DIR ?? '../test-results/api-access-documentation/screenshots'

async function referencePage(page) {
  // Use the real deployed contract while isolating session and catalogue reads from application data.
  const response = await page.request.get('/api/openapi.json')
  expect(response.ok()).toBe(true)
  const schema = await response.json()
  expect(schema['x-access-metadata-version']).toBe(1)
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/openapi.json') return route.fulfill({ json: schema })
    if (path === '/api/auth/session')
      return route.fulfill({
        json: {
          id: 7,
          username: 'alex',
          firstname: 'Alex',
          lastname: 'Example',
          email: 'alex@example.test',
          role: 'admin',
          roles_and_responsibilities: [],
        },
      })
    return route.fulfill({ json: [] })
  })
  await privateAccessMode(page)
  return schema
}

test('documents actual callers, application grants, approval and every discovered operation', async ({
  page,
}) => {
  await mkdir(directory, { recursive: true })
  const schema = await referencePage(page)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.goto('/#developer-portal?section=reference&operation=stage-product')
  const article = page.getByRole('article', { name: 'Stage a Data Product', exact: true })
  await expect(article).toContainText('data_product_create_publication_draft')
  await expect(article).toContainText('human Data Product Owner must acknowledge')
  await expect(article).toContainText("application's exact accountable Data Domain")
  for (const [width, height] of [
    [1600, 1000],
    [1280, 900],
    [768, 1024],
    [390, 844],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height })
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      ).toBe(true)
      await article
        .getByRole('heading', { name: 'External application', exact: true })
        .scrollIntoViewIfNeeded()
      await page.screenshot({ path: `${directory}/access-${width}-${theme}.png`, fullPage: true })
    }
  }
  // Every backend-admitted operation appears in the index, including shared and non-/application routes.
  const expected = Object.values(schema.paths).flatMap((methods) =>
    Object.values(methods).filter((entry) =>
      entry['x-access']?.alternatives.some((access) => access.caller === 'external_application'),
    ),
  )
  const navigation = page.getByRole('navigation', { name: 'API endpoints', exact: true })
  expect(await navigation.locator('li a').count()).toBe(expected.length)
  const search = navigation.getByRole('searchbox')
  await search.fill('/manual-sources/')
  await expect(navigation.getByRole('link')).toHaveCount(6)
  await navigation.getByRole('link').first().click()
  await expect(page.getByRole('article')).toContainText(
    'manual_asset_maintenance:{source_system_id}',
  )
  await expect(page.getByRole('article')).toContainText('Human browser session')
  await expect(page.getByRole('article')).not.toContainText('External agent')
  await page.screenshot({ path: `${directory}/manual-source-access.png`, fullPage: true })
  const downloadEvent = page.waitForEvent('download')
  await navigation.getByRole('button', { name: 'Download OpenAPI', exact: true }).click()
  const download = await downloadEvent
  await download.saveAs(`${directory}/application-openapi.json`)
  expect(errors).toEqual([])
})

test('full Swagger renders the same access metadata and operation security', async ({ page }) => {
  test.setTimeout(90000)
  // Swagger reads the full backend document directly; no custom frontend endpoint selector participates.
  await page.goto(
    'http://127.0.0.1:8000/docs#/Application%20Asset%20discovery/list_assets_application_assets_get',
  )
  const heading = page.getByRole('heading', { name: 'Access requirements', exact: true })
  await expect(heading).toBeVisible({ timeout: 60000 })
  await expect(page.getByText('asset_read', { exact: true }).first()).toBeVisible()
  await expect(page.getByText('External application', { exact: true }).first()).toBeVisible()
  await heading.scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${directory}/swagger-access.png`, fullPage: false })
})

import { mkdir, readFile } from 'node:fs/promises'
import { test, expect } from '@playwright/test'
import { privateAccessMode } from '../fixtures/browser.mjs'

const directory = process.env.E2E_ARTIFACT_DIR ?? '../test-results/human-api-authorization/browser'

test('shared reference documents human custody and exports application access only', async ({
  page,
}) => {
  // Use the live contract while isolating session and catalogue reads from personal data.
  await mkdir(directory, { recursive: true })
  const response = await page.request.get('/api/openapi.json')
  expect(response.ok()).toBe(true)
  const schema = await response.json()
  expect(schema['x-human-authorization-version']).toBe(1)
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
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.goto('/#developer-portal?section=reference')
  const navigation = page.getByRole('navigation', { name: 'API endpoints', exact: true })
  await navigation.getByRole('searchbox').fill('/manual-sources/')
  await navigation.getByRole('link').filter({ hasText: 'Create Asset' }).click()
  const article = page.getByRole('article')
  await expect(article).toContainText('Human browser session')
  await expect(article).toContainText('Role-grant alternatives:')
  await expect(article).toContainText('data_custodian')
  await expect(article).toContainText('data_engineer')
  for (const [width, height] of [
    [1600, 1000],
    [390, 844],
  ]) {
    for (const theme of ['light', 'dark']) {
      // Reuse the portal's existing responsive caller panels in both supported themes.
      await page.setViewportSize({ width, height })
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await article
        .getByRole('heading', { name: 'Human browser session', exact: true })
        .scrollIntoViewIfNeeded()
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      ).toBe(true)
      await page.screenshot({ path: `${directory}/human-${width}-${theme}.png`, fullPage: true })
    }
  }
  const pending = page.waitForEvent('download')
  await navigation.getByRole('button', { name: 'Download OpenAPI', exact: true }).click()
  const download = await pending
  const filename = `${directory}/application-openapi.json`
  await download.saveAs(filename)
  const exported = JSON.parse(await readFile(filename, 'utf8'))
  for (const methods of Object.values(exported.paths)) {
    for (const operation of Object.values(methods)) {
      expect(operation).not.toHaveProperty('x-human-authorization')
      expect(operation.description).not.toContain('**Human browser session**')
      expect(
        operation['x-access'].alternatives.every((item) => item.caller === 'external_application'),
      ).toBe(true)
    }
  }
  expect(errors).toEqual([])
})

test('Swagger renders exact publication roles and the named-owner exception', async ({ page }) => {
  test.setTimeout(120000)
  // Swagger consumes the full backend document rather than a frontend-maintained operation list.
  await mkdir(directory, { recursive: true })
  const response = await page.request.get('http://127.0.0.1:8000/openapi.json')
  const schema = await response.json()
  for (const [path, method, text, label] of [
    ['/business-terms/{term_id}/working/publish', 'post', 'lead_data_steward', 'term-publication'],
    [
      '/data-products/{product_id}/acknowledge-ownership',
      'post',
      'admin alone is insufficient',
      'owner-acknowledgement',
    ],
    [
      '/business-terms/{term_id}/working',
      'put',
      'even when it names the current owner',
      'term-fields',
    ],
    [
      '/data-use-contracts/{contract_id}/revisions/validate',
      'post',
      'no administrator bypass',
      'contract-scope',
    ],
  ]) {
    const operation = schema.paths[path][method]
    const tag = encodeURIComponent(operation.tags?.[0] ?? 'default')
    await page.goto('about:blank')
    await page.goto(`http://127.0.0.1:8000/docs#/${tag}/${operation.operationId}`)
    const heading = page.getByRole('heading', { name: 'Access requirements', exact: true })
    await expect(heading).toBeVisible({ timeout: 60000 })
    await expect(page.getByText(text, { exact: false }).first()).toBeVisible()
    await heading.scrollIntoViewIfNeeded()
    await page.screenshot({ path: `${directory}/swagger-${label}.png` })
  }
})

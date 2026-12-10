import { mkdir } from 'node:fs/promises'
import { test, expect } from '@playwright/test'
import { privateAccessMode } from '../fixtures/browser.mjs'

const directory = '../test-results/application-issue-api/browser'

test('configures independent Issue grants and explains progress versus human decisions', async ({
  page,
}) => {
  // Deployed permission and reference metadata drive the UI; example requests are never submitted.
  await mkdir(directory, { recursive: true })
  const schema = await (await page.request.get('/api/openapi.json')).json()
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/openapi.json') return route.fulfill({ json: schema })
    if (path === '/api/admin/external-applications/permissions')
      return route.fulfill({ json: schema['x-application-permission-groups'] })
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
    if (path === '/api/authorization/capabilities') return route.fulfill({ json: {} })
    if (path === '/api/domains') return route.fulfill({ json: [{ id: 12, name: 'Finance' }] })
    return route.fulfill({ json: [] })
  })
  await privateAccessMode(page)
  await page.goto('/#discover')
  await page.locator('summary[aria-label="alex\'s profile"]').click()
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  await page
    .getByRole('complementary', { name: 'Settings navigation' })
    .getByRole('button', { name: 'External apps', exact: true })
    .click()
  const panel = page.locator('section[aria-labelledby="external-applications-title"]')
  const evidence = panel.getByRole('checkbox', { name: /Add Issue evidence/ })
  await expect(evidence).not.toBeChecked()
  await evidence.check()
  await expect(panel.getByRole('checkbox', { name: /Read Issues/ })).toBeChecked()
  await expect(panel.getByRole('checkbox', { name: /Create Issues/ })).not.toBeChecked()
  await expect(panel.getByRole('checkbox', { name: /Update Issue progress/ })).not.toBeChecked()
  for (const width of [1600, 390]) {
    await page.setViewportSize({ width, height: width === 1600 ? 1000 : 844 })
    for (const theme of ['light', 'dark']) {
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await evidence.scrollIntoViewIfNeeded()
      await expect(evidence).toBeVisible()
      if (width === 390) {
        // The text label remains an accessible touch target within the horizontally scrolling matrix.
        await panel.getByText('Add Issue evidence', { exact: true }).click()
        await expect(evidence).not.toBeChecked()
        await panel.getByText('Add Issue evidence', { exact: true }).click()
        await expect(evidence).toBeChecked()
      }
      await page.screenshot({
        path: `${directory}/permissions-${width}-${theme}.png`,
        fullPage: true,
      })
    }
  }
  await page.getByRole('button', { name: 'Close settings', exact: true }).click()
  await page
    .getByRole('dialog', { name: 'Discard unsaved changes?', exact: true })
    .getByRole('button', { name: 'Discard changes', exact: true })
    .click()
  for (const width of [1600, 390]) {
    await page.setViewportSize({ width, height: width === 1600 ? 1000 : 844 })
    for (const theme of ['light', 'dark']) {
      await page.goto('/#developer-portal')
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await page.getByRole('button', { name: 'View Issues API', exact: true }).click()
      const endpoints = page.getByRole('navigation', { name: 'API endpoints', exact: true })
      await endpoints.getByRole('link', { name: 'Create an Issue', exact: true }).click()
      const request = page.locator('[data-reference-request]')
      await expect(request).toContainText('Idempotency-Key: $IDEMPOTENCY_KEY')
      await expect(request).toContainText('"title":')
      await expect(request).not.toContainText('"data_domain_id":')
      await page.screenshot({ path: `${directory}/intake-${width}-${theme}.png`, fullPage: true })
      await endpoints.getByRole('link', { name: 'Update Issue progress', exact: true }).click()
      await expect(request).toContainText('"expected_version": 1')
      const article = page.getByRole('article', { name: 'Update Issue progress', exact: true })
      await expect(article).toContainText('issue_workflow_write')
      await expect(article).toContainText('human-only')
      await expect(article).toContainText('before pagination')
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({ path: `${directory}/progress-${width}-${theme}.png`, fullPage: true })
    }
  }
  expect(errors).toEqual([])
})

import { mkdir } from 'node:fs/promises'
import { test, expect } from '@playwright/test'
import { privateAccessMode } from '../fixtures/browser.mjs'

const directory = '../test-results/application-term-publication/browser'

test('configures independent Term grants and documents exact content publication', async ({
  page,
}) => {
  // Use the deployed permission catalogue and OpenAPI while keeping registration and example requests isolated.
  await mkdir(directory, { recursive: true })
  const schema = await (await page.request.get('/api/openapi.json')).json()
  const publication = schema.paths['/application/business-terms/{term_id}/working/publish'].post
  expect(publication['x-access'].alternatives[0].human_approval).toEqual([])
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
  const publish = panel.getByRole('checkbox', { name: /Publish Business Term content/ })
  await expect(publish).not.toBeChecked()
  await publish.check()
  await expect(panel.getByRole('checkbox', { name: /Read Business Term drafts/ })).toBeChecked()
  await expect(panel.getByRole('checkbox', { name: /Edit Business Term drafts/ })).not.toBeChecked()
  for (const width of [1600, 390]) {
    await page.setViewportSize({ width, height: width === 1600 ? 1000 : 844 })
    for (const theme of ['light', 'dark']) {
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await publish.scrollIntoViewIfNeeded()
      await expect(publish).toBeVisible()
      if (width === 390) {
        // The narrow matrix scrolls horizontally; its native text label remains an operable touch target.
        const label = panel.getByText('Publish Business Term content', { exact: true })
        await label.click()
        await expect(publish).not.toBeChecked()
        await label.click()
        await expect(publish).toBeChecked()
      }
      await page.screenshot({
        path: `${directory}/permissions-${width}-${theme}.png`,
        fullPage: true,
      })
    }
  }
  // Settings is a global modal; close it before navigating within the underlying portal.
  await page.getByRole('button', { name: 'Close settings', exact: true }).click()
  await page
    .getByRole('dialog', { name: 'Discard unsaved changes?', exact: true })
    .getByRole('button', { name: 'Discard changes', exact: true })
    .click()
  for (const width of [1600, 390]) {
    await page.setViewportSize({ width, height: width === 1600 ? 1000 : 844 })
    for (const theme of ['light', 'dark']) {
      await page.goto('/#developer-portal?section=reference&operation=publish-term')
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      const article = page.getByRole('article', { name: 'Publish Term content', exact: true })
      await expect(article).toContainText('without a separate human approval')
      await expect(article).toContainText('glossary_publish')
      await expect(article).toContainText('business_term_read_draft')
      await expect(page.locator('[data-reference-request]')).toContainText('If-Match: $ETAG')
      await expect(page.locator('[data-reference-request]')).toContainText('"revision_id": 123')
      await expect(page.locator('pre').last()).toContainText('"status": "published"')
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({
        path: `${directory}/publication-${width}-${theme}.png`,
        fullPage: true,
      })
    }
  }
  expect(errors).toEqual([])
})

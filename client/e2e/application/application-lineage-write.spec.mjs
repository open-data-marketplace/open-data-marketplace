import { mkdir } from 'node:fs/promises'
import { test, expect } from '@playwright/test'
import { privateAccessMode } from '../fixtures/browser.mjs'

test('documents flexible application lineage writes from the deployed contract', async ({
  page,
}) => {
  // Reading/copying the portal examples must never submit the illustrated lineage mutation.
  const output = '../test-results/application-lineage-writes/browser-reference'
  await mkdir(output, { recursive: true })
  const schema = await (await page.request.get('/api/openapi.json')).json()
  const group = schema['x-application-permission-groups'].find((item) => item.code === 'lineage')
  expect(group.permissions.find((item) => item.code === 'lineage_write').available).toBe(true)
  const requests = []
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.startsWith('/api/application/')) requests.push(path)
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
  await page.goto('/#developer-portal?section=reference&operation=write-lineage')
  const article = page.getByRole('article', { name: 'Connect application lineage', exact: true })
  await expect(article).toContainText('lineage_write')
  await expect(article).toContainText('Qualified Name')
  await expect(article).toContainText('Explicit foreign assignments cannot be overridden')
  await expect(page.getByRole('code').filter({ hasText: 'curl -X PUT' })).toContainText(
    'source_system_id',
  )
  await page.screenshot({ path: `${output}/write-lineage-desktop.png`, fullPage: true })
  expect(requests).toEqual([])
  await page.goto('/#developer-portal')
  await expect(
    page.getByText(
      'Read persisted lineage and maintain application-owned data flows with separate grants.',
      { exact: true },
    ),
  ).toBeVisible()
})

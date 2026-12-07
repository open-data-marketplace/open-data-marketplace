import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

const output = '../docs/screenshots/my-tasks-issues'

test('My Tasks keeps open data issues assigned to the signed-in person', async ({ page }) => {
  // Real API requests verify that the embedded list never loses its owner or open scope.
  test.skip(!process.env.ISSUE_DETAIL_TEST_USERNAME, 'Development issue credentials required')
  const signedIn = await page.request.post('/api/auth/login', {
    data: {
      username: process.env.ISSUE_DETAIL_TEST_USERNAME,
      password: process.env.ISSUE_DETAIL_TEST_PASSWORD,
    },
  })
  expect(signedIn.ok()).toBe(true)
  const me = await page.request.get('/api/auth/me')
  expect(me.ok()).toBe(true)
  const ownerId = String((await me.json()).id)
  await mkdir(output, { recursive: true })
  await page.setViewportSize({ width: 1536, height: 1024 })
  await page.goto('/#my-tasks')
  const issuesCard = page.getByRole('button', { name: /^Open data issues:/ })
  await expect(issuesCard).toBeVisible()
  const requests = []
  page.on('request', (request) => {
    const url = new URL(request.url())
    if (url.pathname === '/api/data-issues' || url.pathname === '/api/data-issues/summary')
      requests.push(url)
  })
  await issuesCard.click()
  const workspace = page.getByRole('region', { name: 'Open data issues' })
  await expect(workspace.locator('.issues-content')).toBeVisible()
  await expect(workspace.locator('.issues-filters')).toBeVisible()
  await expect(workspace.locator('#issues-domains')).toHaveCount(0)
  await expect(workspace.locator('#issues-owner')).toHaveCount(0)
  await expect(workspace.locator('.issues-views')).toHaveCount(0)
  await expect(workspace.getByRole('button', { name: 'Unassigned', exact: false })).toHaveCount(0)
  await expect(workspace.getByRole('heading', { name: /^Open issues \(\d+\)$/ })).toBeVisible()
  await expect.poll(() => requests.length).toBeGreaterThan(1)
  expect(
    requests.every(
      (url) =>
        url.searchParams.get('owner_id') === ownerId && url.searchParams.get('scope') === 'open',
    ),
  ).toBe(true)
  await page.screenshot({ path: `${output}/1536-light.png`, fullPage: true })
  await page.setViewportSize({ width: 1920, height: 1080 })
  await page.screenshot({ path: `${output}/1920-light.png`, fullPage: true })
  await page.setViewportSize({ width: 1536, height: 1024 })
  await workspace.getByRole('button', { name: 'Overdue', exact: false }).click()
  await expect.poll(() => requests.length).toBeGreaterThan(7)
  expect(
    requests.every(
      (url) =>
        url.searchParams.get('owner_id') === ownerId && url.searchParams.get('scope') === 'open',
    ),
  ).toBe(true)
  await workspace.getByRole('button', { name: 'Reset' }).click()
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'dark'
  })
  await page.waitForTimeout(250)
  await page.screenshot({ path: `${output}/1536-dark.png`, fullPage: true })
  await page.setViewportSize({ width: 768, height: 1024 })
  await page.screenshot({ path: `${output}/768-dark.png`, fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  await workspace.getByRole('button', { name: /Filter issues/ }).click()
  await expect(workspace.locator('.issues-filters')).toBeVisible()
  await page.screenshot({ path: `${output}/390-dark.png`, fullPage: true })
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'light'
  })
  await page.waitForTimeout(250)
  await page.screenshot({ path: `${output}/390-light.png`, fullPage: true })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})

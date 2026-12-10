import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

const output = '../docs/screenshots/my-issues'

test('profile My issues shows only concerns submitted by the signed-in person', async ({
  page,
}) => {
  // The personal route and every issue request retain the server's reported-by-me predicate.
  test.skip(!process.env.ISSUE_DETAIL_TEST_USERNAME, 'Development issue credentials required')
  const signedIn = await page.request.post('/api/auth/login', {
    data: {
      username: process.env.ISSUE_DETAIL_TEST_USERNAME,
      password: process.env.ISSUE_DETAIL_TEST_PASSWORD,
    },
  })
  expect(signedIn.ok()).toBe(true)
  await mkdir(output, { recursive: true })
  await page.setViewportSize({ width: 1536, height: 1024 })
  await page.goto('/#discover')
  await page.locator('.profile-menu summary').click()
  await page.getByRole('link', { name: 'My issues' }).click()
  await expect(page).toHaveURL(/#my-issues$/)
  await expect(page.getByRole('heading', { name: 'My issues', exact: true }).first()).toBeVisible()
  await expect(page.locator('#issues-domains')).toHaveCount(0)
  await expect(page.locator('#issues-owner')).toHaveCount(0)
  await expect(page.locator('.issues-views')).toHaveCount(0)
  const requests = []
  page.on('request', (request) => {
    const url = new URL(request.url())
    if (url.pathname === '/api/data-issues' || url.pathname === '/api/data-issues/summary')
      requests.push(url)
  })
  const pageResponse = page.waitForResponse(
    (result) => new URL(result.url()).pathname === '/api/data-issues',
  )
  await page.reload()
  const response = await pageResponse
  expect(response.ok()).toBe(true)
  await expect(page.getByRole('heading', { name: /^My issues \(\d+\)$/ })).toBeVisible()
  expect(requests.length).toBeGreaterThan(1)
  expect(requests.every((url) => url.searchParams.get('reported_by_me') === 'true')).toBe(true)
  await page.screenshot({ path: `${output}/1536-light.png`, fullPage: true })
  await page.setViewportSize({ width: 1920, height: 1080 })
  await page.screenshot({ path: `${output}/1920-light.png`, fullPage: true })
  await page.setViewportSize({ width: 1536, height: 1024 })
  await page.locator('#issues-statuses-trigger').click()
  const statuses = page.getByRole('dialog', { name: 'Filter by status' })
  await expect(statuses.getByRole('checkbox', { name: 'Closed' })).toBeVisible()
  const closedResponse = page.waitForResponse((result) => {
    const url = new URL(result.url())
    return (
      url.pathname === '/api/data-issues' && url.searchParams.getAll('statuses').includes('CLOSED')
    )
  })
  await statuses.getByRole('checkbox', { name: 'Closed' }).check()
  expect((await closedResponse).ok()).toBe(true)
  await page.keyboard.press('Escape')
  await page.locator('.issues-filters').getByRole('button', { name: 'Clear all' }).click()
  await page.getByRole('button', { name: 'Overdue', exact: false }).click()
  await expect.poll(() => requests.length).toBeGreaterThan(6)
  expect(requests.every((url) => url.searchParams.get('reported_by_me') === 'true')).toBe(true)
  await page.locator('.issues-filters').getByRole('button', { name: 'Clear all' }).click()
  await expect(page.locator('.issues-updating')).toHaveCount(0)
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'dark'
  })
  await page.waitForTimeout(250)
  await page.screenshot({ path: `${output}/1536-dark.png`, fullPage: true })
  await page.setViewportSize({ width: 768, height: 1024 })
  await page.screenshot({ path: `${output}/768-dark.png`, fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('button', { name: /Filter issues/ }).click()
  await expect(page.locator('.issues-filters')).toBeVisible()
  await page.screenshot({ path: `${output}/390-dark.png`, fullPage: true })
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'light'
  })
  await page.waitForTimeout(250)
  await page.screenshot({ path: `${output}/390-light.png`, fullPage: true })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  const search = page.getByRole('searchbox', { name: 'Search issues' })
  await search.fill('no-match-for-personal-issues')
  await expect(
    page.getByRole('heading', { name: 'No data issues match your filters' }),
  ).toBeVisible()
  await page.route('**/api/data-issues?*', (route) =>
    route.fulfill({ status: 503, json: { detail: 'Issue list temporarily unavailable' } }),
  )
  await search.fill('simulate-issue-list-error')
  await expect(page.locator('.issues-card [role="alert"]')).toBeVisible()
})

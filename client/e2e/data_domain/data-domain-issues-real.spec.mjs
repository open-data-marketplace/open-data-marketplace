import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

const output = '../docs/screenshots/domain-issues'

test('domain detail keeps issue browsing scoped to the selected Data Domain', async ({ page }) => {
  // The real API proves that all list and count requests retain the selected domain.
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
  await page.goto('/#domains/17')
  await expect(page.getByRole('tab', { name: 'Data issues' })).toBeVisible()
  const issueRequests = []
  page.on('request', (request) => {
    const url = new URL(request.url())
    if (url.pathname === '/api/data-issues' || url.pathname === '/api/data-issues/summary')
      issueRequests.push(url)
  })
  const pageResponse = page.waitForResponse((response) => {
    const url = new URL(response.url())
    return url.pathname === '/api/data-issues' && url.searchParams.has('data_domain_ids')
  })
  await page.getByRole('tab', { name: 'Data issues' }).click()
  const response = await pageResponse
  expect(response.ok()).toBe(true)
  expect(new URL(response.url()).searchParams.getAll('data_domain_ids')).toEqual(['17'])
  const result = await response.json()
  expect(result.items.every((issue) => issue.data_domain.id === 17)).toBe(true)
  const panel = page.getByRole('tabpanel', { name: 'Data issues' })
  await expect(panel.getByRole('heading', { name: /Open issues/ })).toBeVisible()
  await expect(panel.locator('#issues-domains')).toHaveCount(0)
  await expect(panel.locator('.issues-filters')).toBeVisible()
  await page.screenshot({ path: `${output}/domain-17-1536-light.png`, fullPage: true })
  await page.setViewportSize({ width: 1920, height: 1080 })
  await page.screenshot({ path: `${output}/domain-17-1920-light.png`, fullPage: true })
  await page.setViewportSize({ width: 1536, height: 1024 })
  await panel.getByRole('button', { name: 'Overdue', exact: false }).click()
  await expect.poll(() => issueRequests.length).toBeGreaterThan(6)
  expect(
    issueRequests.every((url) => url.searchParams.getAll('data_domain_ids').join() === '17'),
  ).toBe(true)
  await panel.getByRole('button', { name: 'Reset' }).click()
  expect(
    issueRequests.every((url) => url.searchParams.getAll('data_domain_ids').join() === '17'),
  ).toBe(true)
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'dark'
  })
  await page.waitForTimeout(250)
  await page.screenshot({ path: `${output}/domain-17-1536-dark.png`, fullPage: true })
  await page.setViewportSize({ width: 768, height: 1024 })
  await page.screenshot({ path: `${output}/domain-17-768-dark.png`, fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  await expect
    .poll(() =>
      page.evaluate(() => {
        const tab = document.getElementById('domain-tab-data-issues').getBoundingClientRect()
        const list = document.querySelector('.domain-detail-tabs').getBoundingClientRect()
        return tab.left >= list.left - 1 && tab.right <= list.right + 1
      }),
    )
    .toBe(true)
  await panel.getByRole('button', { name: /Filter issues/ }).click()
  await expect(panel.locator('.issues-filters')).toBeVisible()
  await page.screenshot({ path: `${output}/domain-17-390-dark.png`, fullPage: true })
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'light'
  })
  await page.waitForTimeout(250)
  await page.screenshot({ path: `${output}/domain-17-390-light.png`, fullPage: true })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})

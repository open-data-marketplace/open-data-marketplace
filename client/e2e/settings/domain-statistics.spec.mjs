import { privateAccessMode } from '../fixtures/browser.mjs'
import { mkdir } from 'node:fs/promises'
import { test, expect } from '@playwright/test'

// Validate domain inventory through the existing profile menu and settings dialog.
test('domain statistics preserve the settings design and handle refresh, errors and empty inventory', async ({
  page,
}) => {
  const directory = process.env.E2E_ARTIFACT_DIR ?? '/tmp/domain-statistics-screenshots'
  await mkdir(directory, { recursive: true })
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  let fail = false
  let empty = false
  const domains = [
    {
      id: 1,
      name: 'Finance',
      parent_domain_id: null,
      users: 12,
      data_products: 24,
      use_cases: 8,
      glossaries: 3,
      business_terms: 146,
      data_use_contracts: 18,
    },
    {
      id: 2,
      name: 'HR',
      parent_domain_id: null,
      users: 8,
      data_products: 12,
      use_cases: 5,
      glossaries: 2,
      business_terms: 64,
      data_use_contracts: 9,
    },
    {
      id: 3,
      name: 'International',
      parent_domain_id: null,
      users: 15,
      data_products: 32,
      use_cases: 11,
      glossaries: 4,
      business_terms: 208,
      data_use_contracts: 23,
    },
    {
      id: 4,
      name: 'Non-life',
      parent_domain_id: null,
      users: 9,
      data_products: 16,
      use_cases: 6,
      glossaries: 2,
      business_terms: 85,
      data_use_contracts: 12,
    },
    {
      id: 5,
      name: 'Risk',
      parent_domain_id: null,
      users: 11,
      data_products: 18,
      use_cases: 9,
      glossaries: 3,
      business_terms: 112,
      data_use_contracts: 16,
    },
    {
      id: 6,
      name: 'Risk analytics',
      parent_domain_id: 5,
      users: 3,
      data_products: 0,
      use_cases: 0,
      glossaries: 0,
      business_terms: 0,
      data_use_contracts: 0,
    },
  ]
  const totals = {
    users: 42,
    data_products: 102,
    use_cases: 39,
    glossaries: 14,
    business_terms: 615,
    data_use_contracts: 78,
  }
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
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
    if (path === '/api/admin/domain-statistics') {
      if (fail)
        return route.fulfill({
          status: 503,
          json: { detail: 'Inventory temporarily unavailable.' },
        })
      return route.fulfill({
        json: {
          checked_at: '2026-10-21T12:00:00Z',
          domains: empty ? [] : domains,
          totals: empty ? Object.fromEntries(Object.keys(totals).map((key) => [key, 0])) : totals,
        },
      })
    }
    if (path === '/api/authorization/capabilities') return route.fulfill({ json: {} })
    return route.fulfill({ json: [] })
  })
  await privateAccessMode(page)
  await page.goto('/#discover')
  await page.locator('summary[aria-label="alex\'s profile"]').click()
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Settings', exact: true })
  const nav = page.getByRole('complementary', { name: 'Settings navigation' })
  const tab = nav.getByRole('button', { name: 'Domain statistics', exact: true })
  await tab.click()
  await expect(tab).toHaveAttribute('aria-current', 'page')
  const panel = page.getByRole('region', { name: 'Domain statistics', exact: true })
  await expect(panel.locator('.statistics-totals strong')).toHaveText([
    '42',
    '102',
    '39',
    '14',
    '615',
    '78',
  ])
  await expect(panel.locator('tbody tr')).toHaveCount(6)
  await expect(panel.getByRole('rowheader', { name: 'Risk analytics In Risk' })).toBeVisible()
  // Check readable cards, table reflow and keyboard focus throughout the supported layout range.
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1536, 1024, 768, 390]) {
      await page.setViewportSize({ width, height: 1024 })
      await panel.evaluate((element) => {
        element.scrollTop = 0
      })
      await panel.getByRole('button', { name: 'Refresh statistics' }).hover()
      await tab.focus()
      expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
        true,
      )
      expect(await panel.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
        true,
      )
      await expect(
        panel.getByRole('heading', { name: 'Domain statistics', exact: true }),
      ).toBeVisible()
      await page.screenshot({ path: `${directory}/domain-statistics-${theme}-${width}.png` })
    }
  }
  fail = true
  await panel.getByRole('button', { name: 'Refresh statistics' }).click()
  await expect(panel.getByRole('alert')).toContainText('may be out of date')
  await expect(panel.locator('.statistics-totals strong')).toHaveText([
    '42',
    '102',
    '39',
    '14',
    '615',
    '78',
  ])
  fail = false
  empty = true
  await panel.getByRole('button', { name: 'Retry statistics' }).click()
  await expect(panel.getByRole('alert')).toHaveCount(0)
  await expect(panel).toContainText('No domains yet')
  await expect(panel.getByRole('table')).toHaveCount(0)
  empty = false
  await nav.getByRole('button', { name: 'External agents', exact: true }).click()
  await tab.click()
  await expect(panel.locator('tbody tr')).toHaveCount(6)
  await page.keyboard.press('Escape')
  await expect(dialog).not.toBeVisible()
  expect(errors).toEqual([])
})

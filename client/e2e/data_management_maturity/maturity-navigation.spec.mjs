import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

test('administrators can open maturity from More in a public deployment', async ({ page }) => {
  // Isolate navigation from live account and catalogue data; no records are modified.
  let role = 'admin'
  let unavailable = false
  const capabilityRequests = []
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    let json = []
    // Governance-only fixtures model unavailable coverage explicitly, never as an invalid array.
    if (url.pathname === '/api/data-management-maturity/coverage/overview')
      return route.fulfill({ status: 503, json: { detail: 'Coverage is outside this fixture' } })
    if (url.pathname === '/api/config/public')
      json = { access_mode: 'public', authentication_enabled: true, registration_enabled: false }
    else if (url.pathname === '/api/auth/session')
      json = {
        id: 7,
        username: 'test-admin',
        firstname: 'Test',
        lastname: 'Administrator',
        email: 'admin@example.test',
        role,
        is_disabled: false,
        roles_and_responsibilities: [],
      }
    else if (url.pathname === '/api/authorization/capabilities') {
      capabilityRequests.push(url.searchParams.get('resource_type'))
      json = { resource_type: url.searchParams.get('resource_type'), read: true, edit: false }
    } else if (url.pathname === '/api/data-management-maturity/overview') {
      if (unavailable)
        return route.fulfill({ status: 503, json: { detail: 'Evaluation unavailable' } })
      json = {
        definitions: [],
        summary: [],
        rows: [],
        filters: {
          requested_domain_ids: [],
          resolved_domain_ids: [],
          domain_scope: 'direct',
          include_enterprise_shared: true,
          include_unassigned: true,
          kpi_keys: [],
        },
        evaluation: {
          evaluation_completed_at: '2026-10-27T14:00:00Z',
          effective_contract_date: '2026-10-27',
          effective_contract_timezone: 'UTC',
        },
      }
    }
    return route.fulfill({ json })
  })
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  const output = process.env.E2E_ARTIFACT_DIR ?? '../test-results/maturity-navigation'
  await mkdir(output, { recursive: true })
  for (const [width, height] of [
    [1440, 900],
    [768, 1024],
    [390, 844],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height })
      await page.goto('/#sections')
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
      const mobile = page.getByRole('button', { name: 'Toggle navigation' })
      if (await mobile.isVisible()) await mobile.click()
      await page.locator('.more-navigation > button').click()
      const link = page.locator('.more-navigation a[href="#data-management-maturity"]')
      await expect(link).toBeVisible()
      await link.scrollIntoViewIfNeeded()
      await link.focus()
      await page.screenshot({ path: `${output}/${width}-${theme}-menu.png` })
      await link.press('Enter')
      await expect(
        page.getByRole('heading', { name: 'Data management maturity', exact: true }),
      ).toBeVisible()
      await expect(page.getByRole('heading', { name: 'Access denied', exact: true })).toHaveCount(0)
      expect(capabilityRequests).toContain('data_management_maturity')
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      // Report tabs use one tab stop and the application's arrow/Home activation contract.
      const overviewTab = page.getByRole('tab', { name: 'Domain overview', exact: true })
      const definitionsTab = page.getByRole('tab', { name: 'KPI definitions', exact: true })
      await overviewTab.focus()
      await overviewTab.press('ArrowRight')
      await expect(definitionsTab).toHaveAttribute('aria-selected', 'true')
      await expect(definitionsTab).toHaveAttribute('tabindex', '0')
      await expect(overviewTab).toHaveAttribute('tabindex', '-1')
      await expect(definitionsTab).toBeFocused()
      await definitionsTab.press('Home')
      await expect(overviewTab).toHaveAttribute('aria-selected', 'true')
      await expect(overviewTab).toBeFocused()
      // Governance identity and evaluation freshness share one compact row on wide screens.
      const groupBar = page.locator('.maturity-group-bar')
      await expect(groupBar.getByRole('heading', { name: 'Governance foundations' })).toBeVisible()
      await expect(groupBar.locator('.maturity-page__evaluation')).toBeVisible()
      if (width === 1440) {
        const heading = await groupBar.locator('h2').boundingBox()
        const evaluation = await groupBar.locator('.maturity-page__evaluation').boundingBox()
        expect(evaluation.x).toBeGreaterThan(heading.x + heading.width)
        expect(evaluation.y).toBeLessThan(heading.y + heading.height)
      }
      await page.screenshot({ path: `${output}/${width}-${theme}-page.png` })
    }
  }
  unavailable = true
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Overview unavailable' })).toBeVisible()
  unavailable = false
  await page.getByRole('button', { name: 'Retry overview' }).click()
  await expect(page.getByRole('heading', { name: 'Overview unavailable' })).toHaveCount(0)
  role = 'guest'
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Access denied', exact: true })).toBeVisible()
  await expect(page.locator('a[href="#data-management-maturity"]')).toHaveCount(0)
  expect(errors).toEqual([])
})

import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

const keys = [
  'use_cases_without_meaningful_business_value',
  'data_products_without_consuming_use_cases',
  'data_assets_without_description',
  'data_assets_without_effective_data_owner',
  'data_products_without_business_terms',
  'approved_cdes',
]
const coverageKeys = [
  'approved_cdes_with_data_quality_coverage_gaps',
  'data_products_with_data_quality_coverage_gaps',
  'source_systems_with_data_quality_coverage_gaps',
  'data_assets_without_active_checks',
]
const attribution = { kind: 'domain', domain_id: 10, domain_name: 'Customer' }
const evaluation = {
  evaluation_started_at: '2026-10-28T12:00:00Z',
  evaluation_completed_at: '2026-10-28T12:00:01Z',
  effective_contract_date: '2026-10-28',
}
const filters = {
  requested_domain_ids: [],
  resolved_domain_ids: [10],
  domain_scope: 'direct',
  include_enterprise_shared: true,
  include_unassigned: true,
  kpi_keys: keys,
}
const governanceSummary = keys.map((kpi_key, index) => ({
  kpi_key,
  definition_version: '1.0.0',
  numerator: index === 5 ? 8 : index + 1,
  denominator: 10,
  percentage: index === 5 ? 80 : (index + 1) * 10,
  percentage_status: 'available',
}))
const governance = {
  definitions: keys.map((key, index) => ({
    key,
    definition_version: '1.0.0',
    label: key,
    description: 'Governance measurement',
    entity_type: 'data_asset',
    classification: index === 5 ? 'progress' : 'gap',
    desired_direction: index === 5 ? 'higher_is_better' : 'lower_is_better',
    numerator_explanation: 'Records',
    denominator_explanation: 'Eligible records',
    domain_attribution: 'Direct',
    caveats: [],
  })),
  summary: governanceSummary,
  rows: [{ attribution, metrics: governanceSummary }],
  filters,
  evaluation,
}
const coverageSummary = coverageKeys.map((key, index) => ({
  key,
  numerator: index === 3 ? 4 : 2,
  denominator: index === 3 ? 10 : 5,
  percentage: 40,
  percentage_status: 'available',
  fully_covered: index === 3 ? 6 : 3,
  partially_covered: index === 3 ? 0 : 1,
  uncovered: index === 3 ? 4 : 1,
  unmapped: index === 0 ? 2 : 0,
}))
const coverage = {
  definitions: [],
  summary: coverageSummary,
  rows: [{ attribution, metrics: coverageSummary }],
  filters,
  evaluation,
  coverage_policy: 'direct_active_check_v1',
}

async function prepare(page, coverageResponse = coverage) {
  await page.route('**/api/**', (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname
    if (path === '/api/config/public')
      return route.fulfill({
        json: { access_mode: 'private', authentication_enabled: true, registration_enabled: false },
      })
    if (path === '/api/auth/session')
      return route.fulfill({
        json: {
          id: 7,
          username: 'fixture-admin',
          firstname: 'Fixture',
          lastname: 'Admin',
          email: 'admin@example.test',
          role: 'admin',
          is_disabled: false,
          roles_and_responsibilities: [],
        },
      })
    if (path === '/api/authorization/capabilities')
      return route.fulfill({
        json: { resource_type: url.searchParams.get('resource_type'), read: true },
      })
    if (path === '/api/domains') return route.fulfill({ json: [{ id: 10, name: 'Customer' }] })
    if (path === '/api/data-management-maturity/overview')
      return route.fulfill({ json: governance })
    if (path === '/api/data-management-maturity/coverage/overview')
      return coverageResponse === null
        ? route.fulfill({ status: 503, json: { detail: 'Coverage unavailable' } })
        : route.fulfill({ json: coverageResponse })
    if (path.includes('/coverage/') && path.endsWith('/records'))
      return route.fulfill({
        json: {
          key: coverageKeys[0],
          classification: null,
          total: 1,
          page: 1,
          page_size: 25,
          evaluation,
          records: [
            {
              id: 42,
              display_name: 'Fixture designation',
              classification: 'partially_covered',
              linked_assets: 2,
              covered_assets: 1,
              uncovered_assets: 1,
              attribution,
            },
          ],
        },
      })
    if (path.includes('/coverage/') && path.endsWith('/assets'))
      return route.fulfill({
        json: {
          key: coverageKeys[0],
          parent_id: 42,
          total: 2,
          page: 1,
          page_size: 25,
          evaluation,
          records: [
            { id: 1, display_name: 'Covered Asset', covered: true, attribution },
            { id: 2, display_name: 'Uncovered Asset', covered: false, attribution },
          ],
        },
      })
    return route.fulfill({ json: [] })
  })
}

test('coverage layout, column groups and evidence', async ({ page }, testInfo) => {
  await prepare(page)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await mkdir(testInfo.outputPath('coverage-evidence'), { recursive: true })
  for (const [width, height, theme] of [
    [1440, 1050, 'light'],
    [768, 1024, 'dark'],
    [320, 900, 'light'],
  ]) {
    await page.setViewportSize({ width, height })
    await page.goto('/#data-management-maturity')
    await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
    await expect(page.locator('.maturity-metric')).toHaveCount(6)
    await expect(page.locator('.maturity-coverage-card')).toHaveCount(3)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({
      path: testInfo.outputPath('coverage-evidence', `dashboard-${width}-${theme}.png`),
      fullPage: true,
    })
  }
  // A 720 CSS-pixel viewport exercises the layout available at 200% zoom on 1440px.
  await page.setViewportSize({ width: 720, height: 525 })
  await page.goto('/#data-management-maturity')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.setViewportSize({ width: 1440, height: 1050 })
  await page.goto('/#data-management-maturity')
  await page.getByRole('button', { name: 'Data Quality', exact: true }).click()
  await expect(
    page.getByRole('columnheader', { name: 'Assets without active checks' }),
  ).toBeVisible()
  await page.screenshot({
    path: testInfo.outputPath('coverage-evidence', 'table-quality.png'),
    fullPage: true,
  })
  await page.getByRole('button', { name: 'Governance', exact: true }).click()
  await page.screenshot({
    path: testInfo.outputPath('coverage-evidence', 'table-governance.png'),
    fullPage: true,
  })
  await page.getByRole('button', { name: /Approved CDEs with coverage gaps: 2 of 5/ }).click()
  await expect(page.getByRole('dialog', { name: 'Coverage records' })).toBeVisible()
  await page.getByRole('button', { name: 'Fixture designation' }).click()
  await expect(page.getByRole('link', { name: 'Uncovered Asset' })).toHaveAttribute(
    'href',
    '#assets/2?tab=data-quality',
  )
  await page.screenshot({
    path: testInfo.outputPath('coverage-evidence', 'drilldown.png'),
    fullPage: true,
  })
  expect(errors).toEqual([])
})

test('coverage unavailable, empty and fully covered states stay explicit', async ({ page }) => {
  await prepare(page, null)
  await page.goto('/#data-management-maturity')
  await expect(
    page.getByRole('alert').filter({ hasText: 'Data Quality coverage is unavailable' }),
  ).toBeVisible()
  await expect(page.locator('.maturity-metric')).toHaveCount(6)
  await page.unroute('**/api/**')
  const empty = {
    ...coverage,
    summary: coverageSummary.map((metric) => ({
      ...metric,
      numerator: 0,
      denominator: 0,
      percentage: null,
      percentage_status: 'not_applicable',
      fully_covered: 0,
      partially_covered: 0,
      uncovered: 0,
      unmapped: 0,
    })),
    rows: [],
  }
  await prepare(page, empty)
  await page.reload()
  await expect(page.locator('.maturity-coverage-card')).toHaveCount(3)
  await expect(page.locator('.maturity-coverage-card').first()).toContainText('Not applicable')
  await page.unroute('**/api/**')
  const full = {
    ...coverage,
    summary: coverageSummary.map((metric) => ({
      ...metric,
      numerator: 0,
      denominator: 5,
      percentage: 0,
      fully_covered: 5,
      partially_covered: 0,
      uncovered: 0,
      unmapped: 0,
    })),
  }
  await prepare(page, full)
  await page.reload()
  await expect(page.locator('.maturity-coverage-card').first()).toContainText('Good')
})

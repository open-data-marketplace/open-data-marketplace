import { test, expect } from '../fixtures/browser.mjs'
const keys = [
  'use_cases_without_meaningful_business_value',
  'data_products_without_consuming_use_cases',
  'data_assets_without_description',
  'data_assets_without_effective_data_owner',
  'data_products_without_business_terms',
  'approved_cdes',
]
const labels = [
  'Use Cases without meaningful value',
  'Products without contracted Use Cases',
  'Assets without description',
  'Assets without effective owner',
  'Products without Business Terms',
  'Approved CDEs',
]
const definitions = keys.map((key, index) => ({
  key,
  definition_version: '1.0.0',
  label: labels[index],
  description: 'Current governance measurement.',
  entity_type: [
    'use_case',
    'data_product',
    'data_asset',
    'data_asset',
    'data_product',
    'critical_data_element',
  ][index],
  classification: index === 5 ? 'progress' : 'gap',
  desired_direction: index === 5 ? 'higher_is_better' : 'lower_is_better',
  numerator_explanation: 'Records meeting the numerator predicate.',
  denominator_explanation: 'Eligible catalogue records.',
  domain_attribution: 'Direct attribution.',
  caveats: ['Current state only.'],
  drilldown_supported: true,
}))
const evaluation = {
  evaluation_started_at: '2026-10-27T14:00:00Z',
  evaluation_completed_at: '2026-10-27T14:00:01Z',
  effective_contract_date: '2026-10-27',
}
const metrics = (values) =>
  values.map((value, index) => ({
    kpi_key: keys[index],
    definition_version: '1.0.0',
    numerator: value ?? 0,
    denominator: value === null ? 0 : 100,
    percentage: value,
    percentage_status: value === null ? 'not_applicable' : 'available',
  }))
const summary = metrics([0, 5, 20, 21, 12, 90])
const rows = [
  { attribution: { kind: 'domain', domain_id: 10, domain_name: 'Customer' }, metrics: summary },
  {
    attribution: { kind: 'domain', domain_id: 20, domain_name: 'Finance' },
    metrics: metrics([1, 21, null, 0, 4, 70]),
  },
  { attribution: { kind: 'enterprise_shared' }, metrics: metrics([0, 15, 25, 0, null, 60]) },
  { attribution: { kind: 'unassigned' }, metrics: metrics([null, 0, 5, 10, 25, null]) },
]
async function prepare(page) {
  const requests = []
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    let json = []
    // Governance-only fixtures model unavailable coverage explicitly, never as an invalid array.
    if (url.pathname === '/api/data-management-maturity/coverage/overview')
      return route.fulfill({ status: 503, json: { detail: 'Coverage is outside this fixture' } })
    if (url.pathname === '/api/config/public')
      json = { access_mode: 'private', authentication_enabled: true, registration_enabled: false }
    if (url.pathname === '/api/auth/session')
      json = {
        id: 7,
        username: 'fixture-admin',
        firstname: 'Fixture',
        lastname: 'Admin',
        email: 'admin@example.test',
        role: 'admin',
        is_disabled: false,
        roles_and_responsibilities: [],
      }
    if (url.pathname === '/api/authorization/capabilities')
      json = { resource_type: url.searchParams.get('resource_type'), read: true }
    if (url.pathname === '/api/domains')
      json = [
        { id: 10, name: 'Customer' },
        { id: 20, name: 'Finance' },
      ]
    if (url.pathname === '/api/data-management-maturity/overview')
      json = {
        definitions,
        summary,
        rows,
        evaluation,
        filters: {
          requested_domain_ids: [],
          resolved_domain_ids: [],
          domain_scope: 'direct',
          include_enterprise_shared: true,
          include_unassigned: true,
          kpi_keys: keys,
        },
      }
    if (url.pathname.endsWith('/records')) {
      requests.push(url.searchParams.toString())
      json = {
        definition: definitions[1],
        population: 'numerator',
        applied_scope: {
          kind: 'domain',
          domain_id: 10,
          domain_name: 'Customer',
          resolved_domain_ids: [],
          domain_scope: 'direct',
          include_enterprise_shared: true,
          include_unassigned: true,
        },
        metric: summary[1],
        total: 1,
        page: 1,
        page_size: 25,
        evaluation,
        records: [
          {
            id: 101,
            display_name: 'Fixture Product',
            status: 'published',
            attribution: rows[0].attribution,
            matches_numerator: true,
            reason: 'No current contracted Use Cases.',
          },
        ],
      }
    }
    return route.fulfill({ json })
  })
  return requests
}

test('statuses match cards, domain and summary cells across modes with preserved drilldown', async ({
  page,
}) => {
  const requests = await prepare(page)
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto('/#data-management-maturity')
  const cards = page.locator('.maturity-metric')
  await expect(cards).toHaveCount(6)
  const expected = ['good', 'good', 'watch', 'attention', 'watch', 'good']
  for (let index = 0; index < expected.length; index++) {
    await expect(cards.nth(index)).toHaveAttribute('data-status', expected[index])
    await expect(
      page.locator('tbody tr').first().locator('[data-status]').nth(index),
    ).toHaveAttribute('data-status', expected[index])
    await expect(page.locator('tfoot [data-status]').nth(index)).toHaveAttribute(
      'data-status',
      expected[index],
    )
  }
  await expect(page.locator('tbody tr').last().locator('[role="progressbar"]')).toHaveCount(0)
  await expect(page.locator('.maturity-metric').first()).toContainText('Good')
  await expect(
    page.getByText(
      'Status is based on the percentage of eligible records, including in Counts view.',
    ),
  ).toBeVisible()
  await page.getByRole('button', { name: 'Percentages', exact: true }).click()
  for (let index = 0; index < expected.length; index++)
    await expect(page.locator('tfoot [data-status]').nth(index)).toHaveAttribute(
      'data-status',
      expected[index],
    )
  const drill = page.locator('tbody tr').first().locator('td button').nth(1)
  await drill.focus()
  await expect(drill).toBeFocused()
  await drill.press('Enter')
  await expect(page.getByRole('dialog')).toBeVisible()
  expect(requests[0]).toContain('domain_id=10')
  await expect(page.getByRole('link', { name: 'Fixture Product' })).toHaveAttribute(
    'href',
    '#products/101',
  )
  await page.getByRole('button', { name: 'Close KPI records' }).click()
  await page.getByRole('tab', { name: 'KPI definitions', exact: true }).click()
  await expect(
    page.getByText('Good: ≤ 5%. Watch: > 5% and ≤ 20%. Needs attention: > 20%.').first(),
  ).toBeVisible()
})

test('restrained status palette, layout, hover and keyboard focus in both themes and narrow widths', async ({
  page,
}, testInfo) => {
  await prepare(page)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  for (const [width, height] of [
    [1440, 1050],
    [768, 1024],
    [320, 900],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height })
      await page.goto('/#data-management-maturity')
      await expect(page.locator('.maturity-metric')).toHaveCount(6)
      await page.evaluate((theme) => {
        document.documentElement.dataset.theme = theme
      }, theme)
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
        .toBeLessThanOrEqual(width)
      const card = page.locator('.maturity-metric').nth(3)
      await card.hover()
      await card.focus()
      await expect(card).toBeFocused()
      const contrast = await page.evaluate(() => {
        const context = document.createElement('canvas').getContext('2d')
        function luminance(color) {
          context.fillStyle = color
          context.fillRect(0, 0, 1, 1)
          const channels = [...context.getImageData(0, 0, 1, 1).data].slice(0, 3).map((value) => {
            const channel = value / 255
            return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4
          })
          return channels[0] * 0.2126 + channels[1] * 0.7152 + channels[2] * 0.0722
        }
        return [
          ...document.querySelectorAll(
            '.maturity-cell-action, .maturity-metric__value, .maturity-status-legend .maturity-status-indicator',
          ),
        ].map((element) => {
          const style = getComputedStyle(element)
          const background = element.classList.contains('maturity-metric__value')
            ? getComputedStyle(element.closest('.maturity-metric')).backgroundColor
            : style.backgroundColor
          const first = luminance(style.color)
          const second = luminance(background)
          return {
            text: element.textContent,
            foreground: style.color,
            background,
            ratio: (Math.max(first, second) + 0.05) / (Math.min(first, second) + 0.05),
          }
        })
      })
      expect(contrast.filter(({ ratio }) => ratio < 4.5)).toEqual([])
      const clipping = await page
        .locator('.maturity-metric')
        .evaluateAll((cards) => cards.some((card) => card.scrollWidth > card.clientWidth))
      expect(clipping).toBe(false)
      await page.evaluate(() => window.scrollTo(0, 0))
      await page.screenshot({
        path: testInfo.outputPath(`maturity-status-${width}-${theme}.png`),
        fullPage: true,
      })
      await page.locator('tbody tr').first().locator('td button').nth(1).scrollIntoViewIfNeeded()
      await page.locator('tbody tr').first().locator('td button').nth(1).hover()
      await page.locator('tbody tr').first().locator('td button').nth(1).focus()
      await expect(page.locator('tbody tr').first().locator('td button').nth(1)).toBeFocused()
    }
  }
  expect(errors).toEqual([])
})

test('hero domain filters remain visible and keyboard accessible in both themes and viewport sizes', async ({
  page,
}, testInfo) => {
  await prepare(page)
  for (const width of [320, 1440]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height: 1000 })
      await page.goto('/#data-management-maturity')
      await expect(page.locator('.maturity-metric')).toHaveCount(6)
      await page.evaluate((theme) => {
        document.documentElement.dataset.theme = theme
      }, theme)
      const trigger = page.getByRole('button', { name: 'All domains', exact: true })
      await trigger.focus()
      await trigger.press('Enter')
      const panel = page.locator('#maturity-filter-panel')
      await expect(panel).toBeVisible()
      await trigger.press('Tab')
      await expect(panel.getByRole('checkbox', { name: 'Customer', exact: true })).toBeFocused()
      const panelRect = await panel.boundingBox()
      expect(panelRect.x).toBeGreaterThanOrEqual(0)
      expect(panelRect.x + panelRect.width).toBeLessThanOrEqual(width)
      const apply = panel.getByRole('button', { name: 'Apply', exact: true })
      await apply.scrollIntoViewIfNeeded()
      const rect = await apply.boundingBox()
      expect(rect).not.toBeNull()
      expect(rect.x).toBeGreaterThanOrEqual(0)
      expect(rect.x + rect.width).toBeLessThanOrEqual(width)
      expect(
        await apply.evaluate((button) => {
          const rect = button.getBoundingClientRect()
          return button.contains(
            document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2),
          )
        }),
      ).toBe(true)
      expect(
        await panel.evaluate((panel) => {
          const rect = panel.getBoundingClientRect()
          for (let y = rect.top + 8; y < rect.bottom - 8; y += 16) {
            for (let x = rect.left + 8; x < rect.right - 8; x += 16) {
              if (!panel.contains(document.elementFromPoint(x, y))) return false
            }
          }
          return true
        }),
      ).toBe(true)
      await page.screenshot({
        path: testInfo.outputPath(`maturity-filter-${width}-${theme}.png`),
        fullPage: true,
      })
      await panel.getByRole('checkbox', { name: 'Customer', exact: true }).check()
      await apply.click()
      await expect(panel).toHaveCount(0)
      await expect(page).toHaveURL(/domains=10/)
      await expect(page.getByRole('button', { name: '1 domain', exact: true })).toBeFocused()
      await page.getByRole('button', { name: '1 domain', exact: true }).click()
      await panel.getByRole('checkbox', { name: 'Customer', exact: true }).press('Escape')
      await expect(panel).toHaveCount(0)
      await expect(page.getByRole('button', { name: '1 domain', exact: true })).toBeFocused()
      await page.getByRole('button', { name: 'Refresh maturity metrics', exact: true }).click()
      await expect(page.locator('.maturity-metric')).toHaveCount(6)
    }
  }
})

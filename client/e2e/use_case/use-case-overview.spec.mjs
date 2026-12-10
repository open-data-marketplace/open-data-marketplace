import { readFile, mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

// These scenarios exercise the running FastAPI/MySQL catalogue, never a replacement response calculator.
const fixturePath = process.env.USE_CASE_OVERVIEW_FIXTURE
const evidence = process.env.USE_CASE_OVERVIEW_EVIDENCE ?? '../test-results/use-case-overview'
test.skip(!fixturePath, 'Requires the isolated real-API Use Case portfolio fixture')
async function login(page) {
  const fixture = JSON.parse(await readFile(fixturePath, 'utf8'))
  const response = await page.request.post('/api/auth/login', {
    data: { username: fixture.username, password: fixture.password },
  })
  expect(response.ok()).toBe(true)
  return fixture
}
async function ready(page) {
  // API scope and rendered result totals must agree before interacting or capturing evidence.
  await expect(page.getByRole('heading', { name: '40 use cases', exact: true })).toBeVisible()
  await expect(page.locator('.use-case-grid article')).toHaveCount(6)
  await expect(page.locator('#use-cases-domain-trigger')).toBeEnabled()
}
async function applyFilter(page, key, values) {
  const trigger = page.locator(`#use-cases-${key}-trigger`)
  if (!(await trigger.isVisible()))
    await page.locator('.marketplace-filter-bar__additional > summary').click()
  await trigger.click()
  const panel = page.locator(`#use-cases-${key}-panel`)
  for (const value of values) await panel.locator(`input[value="${value}"]`).check()
  await panel.getByRole('button', { name: 'Apply', exact: true }).click()
  await expect(page.locator('section[aria-labelledby="use-case-results-title"]')).toHaveAttribute(
    'aria-busy',
    'false',
  )
}

for (const size of [
  { name: 'desktop-1600', width: 1600, height: 1000 },
  { name: 'desktop-1440', width: 1440, height: 900 },
  { name: 'tablet', width: 1024, height: 768 },
  { name: 'mobile', width: 390, height: 844 },
]) {
  for (const theme of ['light', 'dark']) {
    test(`portfolio visual ${size.name} ${theme}`, async ({ page }) => {
      await page.setViewportSize(size)
      await page.addInitScript(
        (selected) => localStorage.setItem('marketplace-appearance', selected),
        theme,
      )
      const failures = []
      page.on('pageerror', (error) => failures.push(error.message))
      await page.goto('/#use-cases')
      await ready(page)
      await expect(page.locator('.portfolio-kpis')).toContainText('€2.45M')
      await expect(page.locator('.portfolio-kpis')).toContainText('Partial')
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      const columns = await page
        .locator('.use-case-grid')
        .evaluate((element) => getComputedStyle(element).gridTemplateColumns.split(' ').length)
      expect(columns).toBe(size.width > 1100 ? 3 : size.width > 720 ? 2 : 1)
      await mkdir(evidence, { recursive: true })
      await page.screenshot({ path: `${evidence}/${size.name}-${theme}.png`, fullPage: true })
      const geometry = await page.evaluate(() =>
        Object.fromEntries(
          [
            '.app-header',
            '.use-cases-hero',
            '.portfolio-kpis',
            '.marketplace-filter-bar',
            '.portfolio-toolbar',
            '.use-case-grid',
            '.use-case-card',
            '.metadata-pagination',
          ].map((selector) => {
            const element = document.querySelector(selector)
            const rect = element?.getBoundingClientRect()
            return [
              selector,
              rect ? { x: rect.x, y: rect.y, width: rect.width, height: rect.height } : null,
            ]
          }),
        ),
      )
      await import('node:fs/promises').then((fs) =>
        fs.writeFile(
          `${evidence}/${size.name}-${theme}-geometry.json`,
          JSON.stringify(geometry, null, 2),
        ),
      )
      expect(failures).toEqual([])
    })
  }
}

test('real portfolio filters, full-scope KPIs, sorting and Cards/List pagination', async ({
  page,
}) => {
  await login(page)
  await page.goto('/#use-cases')
  await ready(page)
  await applyFilter(page, 'importance', ['critical'])
  await expect(page.getByRole('heading', { name: '2 use cases', exact: true })).toBeVisible()
  await expect(page.locator('.portfolio-kpis .portfolio-kpi').first()).toContainText('2')
  await page.getByRole('button', { name: 'Clear all', exact: true }).click()
  await ready(page)
  await applyFilter(page, 'driver', ['regulatory_compliance'])
  await expect(page.getByRole('heading', { name: '2 use cases', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Clear all', exact: true }).click()
  await applyFilter(page, 'quality', ['at_risk'])
  await expect(page.getByRole('heading', { name: '1 use case', exact: true })).toBeVisible()
  await expect(page.locator('.use-case-card h3')).toHaveText('Country Regulatory Reporting')
  await page.getByRole('button', { name: 'Clear all', exact: true }).click()
  await applyFilter(page, 'value', ['quantitative'])
  await expect(page.getByRole('heading', { name: '3 use cases', exact: true })).toBeVisible()
  await page.locator('#use-case-sort').click()
  await page.getByRole('option', { name: 'Annual value (EUR)', exact: true }).click()
  await expect(page.locator('.use-case-card h3').first()).toHaveText(
    'Claims Settlement Optimisation',
  )
  await page.getByRole('button', { name: 'List', exact: true }).click()
  await expect(page.locator('.portfolio-table-shell tbody tr')).toHaveCount(3)
  await expect(page.locator('.portfolio-table-shell')).toContainText('€1.2M/year')
  await page.getByRole('button', { name: 'Clear all', exact: true }).click()
  await expect(page.locator('.portfolio-table-shell tbody tr')).toHaveCount(40)
  await expect(page.locator('.metadata-pagination')).toContainText('Showing 1–40 of 40')
  await expect(page.getByRole('button', { name: 'Next', exact: true })).toBeDisabled()
  await page.getByRole('button', { name: 'Cards', exact: true }).click()
  await expect(page.locator('.use-case-grid article')).toHaveCount(6)
  await expect(page.locator('.metadata-pagination')).toContainText('Showing 1–6 of 40')
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  await expect(page.locator('.metadata-pagination')).toContainText('Showing 7–12 of 40')
})

test('real Domain and status filters combine; search and empty-state clear work', async ({
  page,
}) => {
  await login(page)
  await page.goto('/#use-cases')
  await ready(page)
  const response = await page.request.get(
    '/api/use-cases/overview?search=Country%20Regulatory%20Reporting',
  )
  const row = (await response.json()).items[0]
  await applyFilter(page, 'domain', [String(row.domain_id)])
  await applyFilter(page, 'status', [row.status])
  await page
    .getByRole('searchbox', { name: 'Search use cases', exact: true })
    .fill('Country Regulatory Reporting')
  await expect(page.getByRole('heading', { name: '1 use case', exact: true })).toBeVisible()
  await page
    .getByRole('searchbox', { name: 'Search use cases', exact: true })
    .fill('no matching portfolio scenario')
  await expect(
    page.getByRole('heading', { name: 'No use cases match your filters', exact: true }),
  ).toBeVisible()
  await page.getByRole('button', { name: 'Clear filters', exact: true }).click()
  await ready(page)
})

test('dependency popover shows authorized contributors and preserves potential-impact wording', async ({
  page,
}) => {
  await login(page)
  await page.goto('/#use-cases')
  await ready(page)
  await page
    .getByRole('searchbox', { name: 'Search use cases', exact: true })
    .fill('Country Regulatory Reporting')
  await expect(page.locator('.use-case-grid article')).toHaveCount(1)
  await page.locator('.exposure > summary').click()
  await expect(page.locator('.exposure__details')).toContainText('does not confirm business impact')
  await expect(page.locator('.exposure__details')).toContainText('Portfolio Regulatory reporting')
  await expect(page.locator('.exposure__details')).toContainText('monitoring gap')
  await expect(page.locator('.exposure__details a')).toHaveCount(2)
})

test('real detail navigation and browser back restore list state', async ({ page }) => {
  await login(page)
  await page.goto('/#use-cases')
  await ready(page)
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  await expect(page.locator('.metadata-pagination')).toContainText('7–12')
  const name = await page.locator('.use-case-card h3').first().innerText()
  await page.locator('.use-case-card h3 a').first().click()
  await expect(page.getByRole('heading', { name, exact: true }).first()).toBeVisible()
  await page.goBack()
  await expect(page.locator('.metadata-pagination')).toContainText('7–12')
})

test('retryable network failure retains filters and real responses recover', async ({ page }) => {
  await login(page)
  await page.goto('/#use-cases')
  await ready(page)
  await page.route('**/api/use-cases/overview?**', (route) =>
    route.fulfill({ status: 503, json: { detail: 'Portfolio temporarily unavailable' } }),
  )
  await applyFilter(page, 'importance', ['critical'])
  await expect(page.getByRole('alert')).toContainText('Portfolio temporarily unavailable')
  await page.unroute('**/api/use-cases/overview?**')
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(page.getByRole('heading', { name: '2 use cases', exact: true })).toBeVisible()
})

test('visible dependency counts include unpublished Products only for authorized catalogue readers', async ({
  page,
}) => {
  // Public Product visibility remains authoritative even when the requesting browser has a signed-in cookie.
  await login(page)
  const signed = await page.request.get(
    '/api/use-cases/overview?search=Customer%20Consent%20Monitoring',
  )
  const publicResponse = await page.request.get(
    '/api/public/use-cases/overview?search=Customer%20Consent%20Monitoring',
  )
  const signedRow = (await signed.json()).items[0]
  const publicRow = (await publicResponse.json()).items[0]
  expect(signedRow.linked_data_product_count).toBe(2)
  expect(publicRow.linked_data_product_count).toBe(1)
  expect(signedRow.data_quality_exposure.monitoring_gap_products).toBe(1)
  expect(
    publicRow.data_quality_products.some((product) => product.name.includes('Unpublished')),
  ).toBe(false)
})

test('reference comparison shows six assessed real scenarios with declared sort and filter scope', async ({
  page,
}) => {
  // The mockup's illustrative order/counts are not hardcoded: these six real scenarios use explicit importance filters.
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/#use-cases?importance=critical&importance=high&importance=medium')
  await expect(page.getByRole('heading', { name: '6 use cases', exact: true })).toBeVisible()
  await expect(page.locator('.use-case-grid article')).toHaveCount(6)
  await expect(page.locator('.use-case-grid')).toContainText('Country Regulatory Reporting')
  await expect(page.locator('.use-case-grid')).toContainText('Compliance assurance')
  await mkdir(evidence, { recursive: true })
  await page.screenshot({ path: `${evidence}/reference-scenarios-1440.png`, fullPage: true })
})

test('every sort option is wired to full-dataset backend order and Type filtering works', async ({
  page,
}) => {
  // The browser must request each server sort rather than rearranging only its currently displayed six rows.
  await login(page)
  await page.goto('/#use-cases')
  await ready(page)
  const options = [
    ['name-asc', 'Name (A-Z)'],
    ['name-desc', 'Name (Z-A)'],
    ['recent', 'Recently updated'],
    ['importance', 'Strategic importance'],
    ['annual-value', 'Annual value (EUR)'],
    ['quality', 'Data Quality exposure'],
  ]
  for (const [value, label] of options) {
    await page.locator('#use-case-sort').click()
    await page.getByRole('option', { name: label, exact: true }).click()
    const response = await page.request.get(`/api/use-cases/overview?sort=${value}`)
    const expected = (await response.json()).items[0].name
    await expect(page.locator('.use-case-card h3').first()).toHaveText(expected)
  }
  await applyFilter(page, 'type', ['defensive'])
  await expect(page.getByRole('heading', { name: '17 use cases', exact: true })).toBeVisible()
  await expect(page.locator('.portfolio-active-filters')).toContainText('Type: Defensive')
})

test('URL state restores List, strategy selection and descending sort after detail navigation', async ({
  page,
}) => {
  // Returning from a detail preserves the same portfolio, including presentation and selected governance scope.
  await login(page)
  await page.goto('/#use-cases?view=list&importance=high&sort=name-desc')
  await expect(page.locator('.portfolio-table-shell tbody tr')).toHaveCount(3)
  await expect(page.locator('#use-case-sort')).toContainText('Name (Z-A)')
  const name = await page.locator('.portfolio-table-shell tbody tr td a').first().innerText()
  await page.locator('.portfolio-table-shell tbody tr td a').first().click()
  await expect(page.getByRole('heading', { name, exact: true }).first()).toBeVisible()
  await page.goBack()
  await expect(page.locator('.portfolio-table-shell tbody tr')).toHaveCount(3)
  await expect(page.locator('#use-case-sort')).toContainText('Name (Z-A)')
  await expect(page.locator('#use-cases-importance-trigger')).toContainText(
    'Strategic importance · 1',
  )
})

test('authorized Create navigation remains available without saving a fixture record', async ({
  page,
}) => {
  // The redesigned hero keeps the existing permission-controlled creation workflow.
  await login(page)
  await page.goto('/#use-cases')
  await ready(page)
  await page.getByRole('button', { name: 'Create new use case', exact: true }).click()
  await expect(page.locator('#use-case-name')).toHaveValue('')
  await expect(
    page.getByRole('heading', { name: 'Strategic importance', exact: true }),
  ).toBeVisible()
})

test('mobile keyboard filters and List preserve contained horizontal scrolling', async ({
  page,
}) => {
  // Native and shared keyboard controls remain usable when the wide table scrolls inside a narrow page.
  await page.setViewportSize({ width: 390, height: 844 })
  await login(page)
  await page.goto('/#use-cases')
  await ready(page)
  await page.locator('#use-cases-domain-trigger').focus()
  await page.keyboard.press('Enter')
  await expect(page.locator('#use-cases-domain-panel')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.locator('#use-cases-domain-trigger')).toBeFocused()
  await page.locator('.marketplace-filter-bar__additional > summary').focus()
  await page.keyboard.press('Enter')
  await page.locator('#use-cases-quality-trigger').focus()
  await page.keyboard.press('Enter')
  const panel = page.locator('#use-cases-quality-panel')
  await panel.locator('input[value="healthy"]').focus()
  await page.keyboard.press('Space')
  await panel.getByRole('button', { name: 'Apply', exact: true }).focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: '3 use cases', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'List', exact: true }).focus()
  await page.keyboard.press('Enter')
  await expect(page.locator('.portfolio-table-shell tbody tr')).toHaveCount(3)
  expect(
    await page
      .locator('.portfolio-table-shell')
      .evaluate((element) => element.scrollWidth > element.clientWidth),
  ).toBe(true)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await mkdir(evidence, { recursive: true })
  await page.screenshot({ path: `${evidence}/mobile-list-keyboard.png`, fullPage: true })
})

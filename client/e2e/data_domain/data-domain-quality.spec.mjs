import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

// Collect each run separately from the reference design captures.
const evidence = process.env.E2E_ARTIFACT_DIR ?? 'test-results/data-domain-quality'

const domainNames = [
  'Banking',
  'Customer',
  'Finance',
  'Human Resources',
  'Information Technology',
  'International',
  'Life & Pensions',
  'Non-Life',
  'Reinsurance',
  'Risk',
]
const domains = domainNames.map((name, index) => ({
  id: index + 1,
  name,
  description: `${name} domain data and business information for the organization. It supports shared reporting, business processes and informed decisions across the marketplace.`,
  functional_owner_id: 1,
  icon: 'network',
}))
const scoreData = [
  ['83.00', 'amber'],
  ['92.00', 'amber'],
  ['97.00', 'green'],
  [null, 'unknown'],
  ['99.00', 'green'],
  ['95.00', 'green'],
  ['93.00', 'amber'],
  ['71.00', 'red'],
  ['98.00', 'green'],
  [null, 'unknown'],
]

function qualityPage(url) {
  const params = new URL(url).searchParams
  const search = params.get('search')?.toLocaleLowerCase() ?? ''
  const scope = domains
    .map((domain, index) => {
      const [score, ragStatus] = scoreData[index]
      const totalAssets = 6 + (index % 10)
      const assessedAssets = score === null ? 0 : Math.max(1, totalAssets - (index % 4))
      return {
        domain_id: domain.id,
        domain_name: domain.name,
        description: domain.description,
        icon: domain.icon,
        score,
        rag_status: ragStatus,
        coverage: score === null ? '0.00' : '100.00',
        asset_coverage: totalAssets ? ((assessedAssets * 100) / totalAssets).toFixed(2) : '0.00',
        total_assets: totalAssets,
        assessed_assets: assessedAssets,
        unassessed_assets: totalAssets - assessedAssets,
        unknown_assessments: 0,
        total_active_checks: assessedAssets ? 4 : 0,
        passed_checks: assessedAssets ? 3 : 0,
        warned_checks: 0,
        failed_checks: 0,
        error_checks: 0,
        missing_checks: assessedAssets ? 1 : 0,
        assessed_at: score === null ? null : '2026-10-27T12:00:00',
      }
    })
    .filter((item) =>
      `${item.domain_name} ${item.description}`.toLocaleLowerCase().includes(search),
    )
  const items = scope.filter(
    (item) => !params.has('rag_status') || item.rag_status === params.get('rag_status'),
  )
  const descending = params.get('sort_direction') === 'desc'
  if (params.get('sort_by') === 'score') {
    items.sort((first, second) => {
      if (first.score === null) return second.score === null ? 0 : 1
      if (second.score === null) return -1
      return (Number(first.score) - Number(second.score)) * (descending ? -1 : 1)
    })
  } else {
    items.sort(
      (first, second) =>
        first.domain_name.localeCompare(second.domain_name) * (descending ? -1 : 1),
    )
  }
  return {
    items,
    total: items.length,
    offset: 0,
    limit: 1000,
    summary: {
      total_domains: scope.length,
      green_domains: scope.filter((item) => item.rag_status === 'green').length,
      amber_domains: scope.filter((item) => item.rag_status === 'amber').length,
      red_domains: scope.filter((item) => item.rag_status === 'red').length,
      unknown_domains: scope.filter((item) => item.rag_status === 'unknown').length,
    },
  }
}

async function setup(page) {
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname
    if (path === '/api/config/public')
      return route.fulfill({
        json: { access_mode: 'private', authentication_enabled: true, registration_enabled: true },
      })
    if (path === '/api/auth/session')
      return route.fulfill({
        json: {
          id: 1,
          username: 'quality-reviewer',
          firstname: 'Quality',
          lastname: 'Reviewer',
          email: 'quality-reviewer@example.test',
          role: 'admin',
          is_disabled: false,
          roles_and_responsibilities: [],
        },
      })
    if (path === '/api/data-quality/domains/overview')
      return route.fulfill({ json: qualityPage(route.request().url()) })
    if (path === '/api/domains') return route.fulfill({ json: domains })
    if (path === '/api/data-products/discovery')
      return route.fulfill({
        json: {
          items: [],
          total: 0,
          catalogue_total: 0,
          facets: {
            domains: domains.map((domain) => ({
              id: domain.id,
              name: domain.name,
              count: domain.id % 3,
            })),
            statuses: {},
            types: {},
            certifications: {},
          },
        },
      })
    if (path === '/api/use-cases')
      return route.fulfill({
        json: {
          items: domains.flatMap((domain) =>
            Array.from({ length: domain.id % 5 }, (_, index) => ({
              id: domain.id * 100 + index,
              domain_id: domain.id,
            })),
          ),
          total: domains.reduce((sum, domain) => sum + (domain.id % 5), 0),
        },
      })
    if (path === '/api/glossaries')
      return route.fulfill({
        json: domains.map((domain) => ({
          id: domain.id * 10,
          domain_id: domain.id,
        })),
      })
    if (/^\/api\/glossaries\/\d+\/terms$/.test(path))
      return route.fulfill({ json: { items: [], total: Number(path.split('/')[3]) % 25 } })
    return route.fulfill({ status: 404, json: { detail: 'Not found' } })
  })
}

async function expectAlignedCards(page) {
  const cards = await page.locator('.domain-discovery-card').evaluateAll((elements) =>
    elements.map((card) => {
      const row = card.querySelector('.domain-quality-row')
      const parts = [...row.children].map((part) => part.getBoundingClientRect())
      const bar = row.querySelector('progress, .domain-quality-row__track').getBoundingClientRect()
      const status = row.querySelector('.domain-quality-row__status').getBoundingClientRect()
      const coverage = row.querySelector('.domain-quality-row__coverage').getBoundingClientRect()
      const metrics = card.querySelector('.domain-discovery-card__metrics')
      const metricRects = [...metrics.querySelectorAll('.domain-metric')].map((metric) => ({
        value: metric.querySelector('div').getBoundingClientRect().toJSON(),
        label: metric.querySelector(':scope > span').getBoundingClientRect().toJSON(),
      }))
      return {
        card: card.getBoundingClientRect().toJSON(),
        qualityTop: row.getBoundingClientRect().top,
        metricsTop: metrics.getBoundingClientRect().top,
        barWidth: bar.width,
        barHeight: bar.height,
        statusGap: coverage.top < status.bottom ? coverage.left - status.right : null,
        contained: parts.every(
          (part) =>
            part.left >= row.getBoundingClientRect().left - 1 &&
            part.right <= row.getBoundingClientRect().right + 1,
        ),
        separated: parts.every((part, index) =>
          parts
            .slice(index + 1)
            .every(
              (other) =>
                part.right <= other.left ||
                other.right <= part.left ||
                part.bottom <= other.top ||
                other.bottom <= part.top,
            ),
        ),
        metrics: metricRects,
        clamped: getComputedStyle(card.querySelector('.domain-discovery-card__identity p'))
          .webkitLineClamp,
      }
    }),
  )
  for (const card of cards) {
    expect(card.barWidth).toBeGreaterThanOrEqual(48)
    expect(card.barHeight).toBe(6)
    expect(card.contained, JSON.stringify(card)).toBe(true)
    expect(card.separated).toBe(true)
    if (card.statusGap !== null) expect(card.statusGap).toBeGreaterThanOrEqual(6)
    expect(card.clamped).toBe('3')
    for (const metric of card.metrics) {
      expect(metric.label.left).toBe(metric.value.left)
      expect(metric.label.top).toBeGreaterThan(metric.value.bottom)
      expect(metric.value.top).toBe(card.metrics[0].value.top)
    }
    for (const peer of cards.filter((other) => other.card.top === card.card.top)) {
      expect(peer.card.height).toBe(card.card.height)
      expect(peer.qualityTop).toBe(card.qualityTop)
      expect(peer.metricsTop).toBe(card.metricsTop)
    }
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
}

test('Domain card quality and metrics remain aligned across widths and themes', async ({
  page,
}) => {
  await setup(page)
  await page.goto('/#domains')
  await expect(page.locator('.domain-discovery-card')).toHaveCount(10)
  await page.evaluate(() => document.fonts.ready)
  await mkdir(evidence, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    for (const width of [320, 390, 650, 768, 900, 901, 1063, 1440]) {
      await page.setViewportSize({ width, height: width === 1063 ? 768 : 900 })
      await expectAlignedCards(page)
      // Quality controls, result count and sorting form one compact bar on wide screens.
      const toolbar = page.locator('.domain-results__header')
      await expect(toolbar.locator('.domain-quality-summary')).toBeVisible()
      await expect(toolbar.locator('.domain-results__sort')).toBeVisible()
      if (width >= 1063) {
        const centers = await toolbar.evaluate((element) =>
          [...element.children].map((child) => {
            const box = child.getBoundingClientRect()
            return box.top + box.height / 2
          }),
        )
        expect(Math.max(...centers) - Math.min(...centers)).toBeLessThanOrEqual(1)
      }
      await page.screenshot({
        path: `${evidence}/domain-cards-${width}-${theme}.png`,
        fullPage: true,
        animations: 'disabled',
      })
    }
  }
  await page.setViewportSize({ width: 1063, height: 768 })
  const firstCard = page.locator('.domain-discovery-card').first()
  await firstCard.focus()
  await expect(firstCard).toBeFocused()
  expect(await firstCard.evaluate((element) => getComputedStyle(element).outlineStyle)).not.toBe(
    'none',
  )
  await firstCard.hover()
  await expect(firstCard.locator('.domain-quality-row__coverage')).toBeVisible()
  await firstCard.press('Enter')
  await expect(page).toHaveURL(/#domains\/1$/)
})

test('Data Domain tiles filter and sort backend quality values', async ({ page }) => {
  await setup(page)
  await page.setViewportSize({ width: 1063, height: 768 })
  await page.goto('/#domains')
  await expect(page.locator('.domain-discovery-card')).toHaveCount(10)
  await expect(page.getByText('4 Healthy')).toBeVisible()
  await expect(page.locator('.domain-quality-row').first()).toContainText('83%')
  const unassessed = page.locator('.domain-discovery-card').filter({ hasText: 'Human Resources' })
  await expect(unassessed.locator('.domain-quality-row__score')).toHaveCount(0)
  await expect(unassessed.locator('.domain-quality-row__track')).toBeVisible()
  await expect(
    page.locator('.domain-quality-row .marketplace-status-badge__indicator'),
  ).toHaveCount(0)
  await page.evaluate(() => document.fonts.ready)
  await mkdir(evidence, { recursive: true })
  await page.screenshot({
    path: `${evidence}/data-domains-quality-after.png`,
    fullPage: true,
  })

  const grid = page.locator('.domain-discovery-grid')
  const qualityRows = await page.locator('.domain-quality-row').evaluateAll((rows) =>
    rows.map((row) => {
      const label = row.querySelector('.domain-quality-row__label')
      const coverage = row.querySelector('.domain-quality-row__coverage')
      return {
        labelTop: label?.getBoundingClientRect().top,
        coverageTop: coverage?.getBoundingClientRect().top,
      }
    }),
  )
  expect(
    qualityRows.every(
      (row) =>
        row.labelTop !== undefined &&
        row.coverageTop !== undefined &&
        Math.abs(row.labelTop - row.coverageTop) < 3,
    ),
  ).toBe(true)
  expect(
    await grid.evaluate(
      (element) => getComputedStyle(element).gridTemplateColumns.split(' ').length,
    ),
  ).toBe(3)
  await page.getByRole('combobox', { name: 'Filter by Data Quality status' }).click()
  await page.getByRole('option', { name: 'Not assessed (2)' }).click()
  await expect(page.locator('.domain-discovery-card h2')).toHaveText(['Human Resources', 'Risk'])
  await expect(page.locator('.domain-quality-summary__badges')).toContainText('4 Healthy')

  await page.getByRole('combobox', { name: 'Filter by Data Quality status' }).click()
  await page.getByRole('option', { name: 'All statuses' }).click()
  await expect(page.locator('.domain-discovery-card')).toHaveCount(10)
  await page.getByRole('combobox', { name: 'Sort by' }).click()
  await page.getByRole('option', { name: 'Quality (low to high)' }).click()
  await expect(page.locator('.domain-discovery-card h2').first()).toHaveText('Non-Life')

  await page.getByRole('searchbox', { name: 'Search domains' }).fill('Banking')
  await expect(page.locator('.domain-discovery-card h2')).toHaveText(['Banking'])
  await page.getByRole('searchbox', { name: 'Search domains' }).fill('no matching domain')
  await expect(
    page.getByRole('heading', { name: 'No data domains match your filters' }),
  ).toBeVisible()
  await page.getByRole('button', { name: 'Clear filters', exact: true }).click()
  await expect(page.locator('.domain-discovery-card')).toHaveCount(10)

  await page.setViewportSize({ width: 768, height: 900 })
  expect(
    await grid.evaluate(
      (element) => getComputedStyle(element).gridTemplateColumns.split(' ').length,
    ),
  ).toBe(2)
  await page.setViewportSize({ width: 390, height: 844 })
  expect(
    await grid.evaluate(
      (element) => getComputedStyle(element).gridTemplateColumns.split(' ').length,
    ),
  ).toBe(1)
  await page.emulateMedia({ colorScheme: 'dark' })
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'dark'
  })
  await page.screenshot({
    path: `${evidence}/data-domains-quality-after-dark.png`,
    fullPage: true,
    animations: 'disabled',
  })
  expect(
    await page
      .locator('.domain-discovery-card')
      .first()
      .evaluate((element) => getComputedStyle(element).backgroundColor),
  ).not.toBe('rgb(255, 255, 255)')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.locator('.domain-discovery-card').filter({ hasText: 'Customer' }).click()
  await expect(page).toHaveURL(/#domains\/2$/)
})

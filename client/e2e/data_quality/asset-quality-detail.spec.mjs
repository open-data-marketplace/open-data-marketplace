import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import brandingDefaults from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

const evidence = process.env.E2E_ARTIFACT_DIR ?? '../test-results/asset-quality-detail/browser'
const at = '2026-11-21T12:00:00Z'
const tableId = 2768
const columnId = 2769
test.beforeAll(async () => {
  await mkdir(evidence, { recursive: true })
})
const quality = {
  score: '75',
  coverage: '100',
  rag_status: 'red',
  total_checks: 2,
  passed_checks: 1,
  warned_checks: 1,
  failed_checks: 0,
  error_checks: 0,
  missing_checks: 0,
  latest_execution_at: at,
  critical_failure: false,
}
const result = (id, checkId, outcome = 'pass', executionStatus = 'completed') => ({
  id,
  check_id: checkId,
  execution_id: 201,
  outcome,
  record_status: 'current',
  measured_value: '96',
  measured_unit: 'percent',
  measured_value_json: null,
  threshold_json: { minimum: 99, unit: 'percent' },
  message: null,
  executed_at: at,
  created_at: at,
  execution_status: executionStatus,
  execution_reference: 'provider-evaluation-201',
})
const check = (id, assetId, name) => ({
  id,
  asset_id: assetId,
  name,
  description: 'Identifiers must be present.',
  check_type: 'completeness',
  provider: 'soda',
  external_instance: null,
  external_check_id: `check-${id}`,
  external_url: 'https://quality.example/check',
  definition: 'missing_count(id) = 0',
  severity: 'high',
  weight: '1',
  status: 'active',
  freshness_interval_hours: 24,
  created_at: at,
  updated_at: at,
  current_outcome: assetId === tableId ? 'warn' : 'pass',
  latest_result: result(id, id, assetId === tableId ? 'warn' : 'pass'),
  asset: {
    id: assetId,
    name: assetId === tableId ? 'account_reconciliation' : 'account_reconciliation_id',
    asset_type_id: assetId === tableId ? 5 : 7,
    asset_type_name: assetId === tableId ? 'Table' : 'Column',
    asset_type_code: assetId === tableId ? 'table' : 'column',
    source_system_id: null,
  },
})

async function fixture(page, { column = false, empty = false, fail = false } = {}) {
  await page.route('**/api/config/public', (route) =>
    route.fulfill({
      json: { access_mode: 'public', authentication_enabled: true, registration_enabled: true },
    }),
  )
  await page.route('**/api/auth/session', (route) => route.fulfill({ json: null }))
  await page.route('**/api/branding/public', (route) =>
    route.fulfill({ json: { ...brandingDefaults, revision: 1 } }),
  )
  const id = column ? columnId : tableId
  const asset = check(101, id, 'Reference').asset
  await page.route(new RegExp(`/api/(?:public/)?assets/${id}(?:\\?|$)`), (route) =>
    route.fulfill({
      json: {
        ...asset,
        display_name: null,
        description: 'Canonical Finance dataset with matched quality evidence.',
        status: 'active',
        origin: 'discovered',
        external_id: `fixture-${id}`,
        external_qualified_name: `finance.reporting.${asset.name}`,
        external_url: null,
        metadata_json: null,
        data_owner_id: null,
        data_owner_since: null,
        ownership: { effective: null, conflicts: [] },
        created_at: at,
        updated_at: at,
        first_discovered_at: at,
        last_seen_at: at,
        metadata_updated_at: at,
        asset_type: {
          id: asset.asset_type_id,
          code: asset.asset_type_code,
          name: asset.asset_type_name,
          icon: null,
        },
        source_system: null,
        attributes: { items: [], missing_required_codes: [] },
        relationships: null,
        data_product: null,
      },
    }),
  )
  await page.route(new RegExp(`/api/(?:public/)?assets/${id}/relationships\\?`), (route) =>
    route.fulfill({ json: { items: [], total: 0, offset: 0, limit: 10 } }),
  )
  const checks = empty
    ? []
    : column
      ? [check(102, id, 'Column identifier completeness')]
      : [
          check(101, id, 'Table identifier completeness'),
          check(102, columnId, 'Column identifier completeness'),
        ]
  const value = empty
    ? {
        ...quality,
        score: null,
        coverage: '0',
        rag_status: 'unknown',
        total_checks: 0,
        passed_checks: 0,
        warned_checks: 0,
        latest_execution_at: null,
      }
    : column
      ? { ...quality, score: '100', rag_status: 'green', total_checks: 1, warned_checks: 0 }
      : quality
  const direct =
    column || empty ? value : { ...value, score: '50', total_checks: 1, passed_checks: 0 }
  const assessment = {
    ...direct,
    id: 1,
    asset_id: id,
    record_status: 'current',
    policy_version: 'v1',
    assessed_at: at,
    created_at: at,
  }
  const calls = []
  let failed = fail
  await page.route(/\/assets\/\d+\/data-quality\/aggregate\?/, (route) =>
    route.fulfill({
      json: {
        ...value,
        asset_id: id,
        aggregation_type: column ? 'direct' : 'aggregated',
        direct,
        descendant_assets: column ? 0 : 8,
        contributing_assets: checks.length,
        contributing_descendant_assets: column || empty ? 0 : 1,
        assets: checks.map((item) => ({
          asset_id: item.asset_id,
          name: item.asset.name,
          asset_type_name: item.asset.asset_type_name,
          quality: item.asset_id === id ? direct : { ...direct, score: '100' },
        })),
        offset: 0,
        limit: 10,
      },
    }),
  )
  await page.route(/\/assets\/\d+\/data-quality\?/, (route) =>
    route.fulfill({
      json: {
        asset: {
          ...check(101, id, 'Reference').asset,
          data_domain_name: 'Finance',
          source_system_name: 'Unity Catalog',
        },
        assessment: empty ? null : assessment,
        latest_execution_at: value.latest_execution_at,
        checks,
        check_count: checks.length,
      },
    }),
  )
  await page.route(/\/data-quality\/checks\?/, async (route) => {
    const params = Object.fromEntries(new URL(route.request().url()).searchParams)
    calls.push(params)
    if (failed) {
      failed = false
      await route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
      return
    }
    const items = checks.filter(
      (item) =>
        (!params.search || item.name.toLowerCase().includes(params.search.toLowerCase())) &&
        (!params.latest_outcome || item.current_outcome === params.latest_outcome) &&
        (!params.check_level ||
          (params.check_level === 'direct' ? item.asset_id === id : item.asset_id !== id)) &&
        (!params.severity || item.severity === params.severity) &&
        (!params.check_type || item.check_type === params.check_type),
    )
    await route.fulfill({
      json: { items, total: items.length, offset: 0, limit: 10, check_types: ['completeness'] },
    })
  })
  await page.route(/\/data-quality\/checks\/trends\?/, (route) => {
    const ids = new URL(route.request().url()).searchParams.getAll('check_ids').map(Number)
    return route.fulfill({
      json: {
        days: 90,
        items: ids.map((checkId) => ({
          check_id: checkId,
          points: [
            result(checkId * 10, checkId, 'pass', 'failed'),
            result(checkId * 10 + 1, checkId),
          ],
        })),
      },
    })
  })
  await page.route(/\/data-quality\/trend\?/, (route) =>
    route.fulfill({
      json: {
        points: [
          {
            date: '2026-11-20',
            average_score: empty ? null : direct.score,
            coverage: direct.coverage,
            assessed_assets: empty ? 0 : 1,
            total_assets: 1,
            rag_status: direct.rag_status,
            assessed_at: empty ? null : at,
          },
        ],
        outcomes: Array.from({ length: 30 }, (_, index) => ({
          date: new Date(Date.UTC(2026, 10, index - 8)).toISOString().slice(0, 10),
          passed_checks: !empty && index === 29 ? 1 : 0,
          warned_checks: !empty && !column && index === 29 ? 1 : 0,
          failed_checks: 0,
          error_checks: !empty && index === 28 ? 1 : 0,
          missing_checks: 0,
        })),
      },
    }),
  )
  await page.route(/\/data-quality\/executions\?/, (route) => {
    const offset = Number(new URL(route.request().url()).searchParams.get('offset') ?? 0)
    return route.fulfill({
      json: {
        items: empty
          ? []
          : [
              {
                id: 201 + offset,
                provider: 'soda',
                execution_kind: 'observation',
                external_instance: null,
                external_execution_id: 'long-provider-evaluation-reference',
                execution_status: 'completed',
                started_at: at,
                completed_at: at,
                error_message: null,
                created_at: at,
                total_checks: checks.length,
                passed_checks: 1,
                warned_checks: column ? 0 : 1,
                failed_checks: 0,
                error_checks: 0,
                results: [result(1, 101)],
              },
            ],
        total: empty ? 0 : 6,
        offset,
        limit: 5,
      },
    })
  })
  await page.route(/\/data-quality\/assets\/\d+\/history\?/, (route) =>
    route.fulfill({
      json: {
        items: empty ? [] : [assessment],
        total: empty ? 0 : 1,
        offset: 0,
        limit: 10,
      },
    }),
  )
  await page.route(/\/data-quality\/checks\/\d+\/results\?/, (route) =>
    route.fulfill({
      json: {
        items: [result(1, 101)],
        total: 1,
        offset: 0,
        limit: 10,
      },
    }),
  )
  return calls
}
async function ready(page, id = tableId) {
  await page.goto(`/#assets/${id}?tab=data-quality`)
  await expect(page.locator('.asset-quality-detail')).toBeVisible()
  await expect(page.getByText('Loading current quality…')).toHaveCount(0)
  await expect(page.getByText('Loading quality checks…')).toHaveCount(0)
}
async function screenshots(page, name) {
  await expect(page.getByText('Loading contained columns…', { exact: true })).toHaveCount(0)
  await mkdir(evidence, { recursive: true })
  for (const width of [1440, 1152, 390]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 })
    for (const theme of ['light', 'dark']) {
      await page.evaluate((theme) => {
        document.documentElement.dataset.theme = theme
      }, theme)
      await page.evaluate(() => scrollTo(0, 0))
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      if (width > 900) {
        for (const region of await page
          .locator('.asset-quality-detail .asset-quality__table-wrap:visible')
          .all())
          expect(await region.evaluate((node) => node.scrollWidth <= node.clientWidth + 1)).toBe(
            true,
          )
      }
      await page.screenshot({ path: `${evidence}/${name}-${width}-${theme}.png`, fullPage: true })
    }
  }
  const trigger = page.getByRole('button', { name: /^Filters(?:\s*\(\d+\))?$/ })
  await trigger.click()
  await expect(page.getByRole('combobox', { name: 'Check status', exact: true })).toBeVisible()
  const search = page.getByRole('searchbox', { name: 'Search checks or columns', exact: true })
  await search.focus()
  expect(await search.evaluate((node) => getComputedStyle(node).outlineStyle)).toBe('none')
  expect(await search.evaluate((node) => getComputedStyle(node.parentElement).outlineStyle)).toBe(
    'solid',
  )
  await page.screenshot({ path: `${evidence}/${name}-mobile-filter-focus.png`, fullPage: true })
  await search.press('Escape')
  await expect(trigger).toHaveAttribute('aria-expanded', 'false')
  await expect(trigger).toBeFocused()
}

test('Table quality consolidates scope, real history, filters and functional details', async ({
  page,
}) => {
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  const calls = await fixture(page)
  await ready(page)
  await expect(page.locator('.asset-quality__score')).toHaveCount(1)
  await expect(page.locator('.asset-quality__comparison')).toContainText('Effective quality: 75%')
  await expect(page.locator('.quality-check-table__tile')).toHaveCount(4)
  await expect(page.locator('.quality-check-table__tile--error')).toHaveCount(2)
  const column = page
    .locator('details.asset-quality-detail__group')
    .filter({ hasText: 'account_reconciliation_id' })
    .first()
  await expect(column).not.toHaveAttribute('open', '')
  await column.locator('summary').click()
  await expect(column.getByText('Column identifier completeness', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Table identifier completeness', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('96%')
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  const filters = page.getByRole('button', { name: /^Filters(?:\s*\(\d+\))?$/ })
  await filters.click()
  await page.getByRole('combobox', { name: 'Check level', exact: true }).click()
  await page.getByRole('option', { name: 'Column checks', exact: true }).click()
  await expect.poll(() => calls.at(-1).check_level).toBe('column')
  await expect(page.locator('.asset-quality__score')).toContainText('75%')
  await page.getByRole('button', { name: 'Clear all', exact: true }).click()
  await page
    .getByRole('searchbox', { name: 'Search checks or columns', exact: true })
    .fill('Table identifier')
  await expect.poll(() => calls.at(-1).search).toBe('Table identifier')
  await expect(page.locator('.quality-check-table tbody tr')).toHaveCount(1)
  await page.getByRole('button', { name: 'Clear all', exact: true }).click()
  await expect(
    page.getByRole('searchbox', { name: 'Search checks or columns', exact: true }),
  ).toHaveValue('Table identifier')
  await expect.poll(() => calls.at(-1).search).toBe('Table identifier')
  await filters.click()
  await page.getByRole('tab', { name: 'Recent executions', exact: true }).click()
  await page.getByRole('button', { name: 'Older executions', exact: true }).click()
  await expect(page.getByText('Observation #206', { exact: false })).toBeVisible()
  await page.getByRole('tab', { name: 'Quality history', exact: true }).click()
  await page.getByRole('button', { name: 'View history →', exact: true }).click()
  await expect(page.getByRole('table', { name: 'Persisted assessment history' })).toBeVisible()
  await page.locator('details.asset-quality__card > summary').click()
  await screenshots(page, 'table-mixed')
  expect(calls.every((call) => call.include_descendants === 'true')).toBe(true)
  expect(errors).toEqual([])
})

test('Column quality is isolated and has no Table-only controls or nested overview', async ({
  page,
}) => {
  const calls = await fixture(page, { column: true })
  await ready(page, columnId)
  await expect(page.locator('#asset-quality-level')).toHaveCount(0)
  await expect(page.getByText('Only columns with checks')).toHaveCount(0)
  await expect(page.getByText('Dataset checks', { exact: false })).toHaveCount(0)
  await expect(page.getByText('Contributing asset evidence', { exact: true })).toHaveCount(0)
  await expect(page.locator('.quality-check-table tbody tr')).toHaveCount(1)
  await expect(page.locator('.asset-quality__score')).toContainText('100%')
  expect(
    calls.every((call) => call.asset_id === String(columnId) && !call.include_descendants),
  ).toBe(true)
  await screenshots(page, 'column')
})

test('Empty quality and retryable errors do not become passing evidence', async ({ page }) => {
  await fixture(page, { empty: true, fail: true })
  await ready(page)
  await expect(
    page.getByRole('button', { name: 'Retry quality checks', exact: true }),
  ).toBeVisible()
  await expect(page.locator('.asset-quality__score')).toContainText('Not assessed')
  await expect(page.getByRole('progressbar')).toHaveCount(0)
  await page.getByRole('button', { name: 'Retry quality checks', exact: true }).click()
  await expect(page.locator('.asset-quality-detail').getByRole('alert')).toHaveCount(0)
  await expect(page.getByText('No quality results observed in this period.')).toBeVisible()
  await expect(
    page.getByText('No active quality checks are configured in this scope.'),
  ).toBeVisible()
  await page.screenshot({ path: `${evidence}/table-empty.png`, fullPage: true })
})

test('Live canonical Table, empty Column and monitored Column retain native tabs and current API evidence', async ({
  page,
  request,
}) => {
  // This check reads representative Assets and Checks from a seeded development catalogue.
  test.skip(process.env.ASSET_QUALITY_LIVE !== '1', 'Requires local seeded development catalogue')
  const response = await request.get(
    '/api/public/data-quality/checks?asset_type_id=7&status=active&limit=1',
  )
  expect(response.ok()).toBeTruthy()
  const monitored = (await response.json()).items[0]?.asset_id
  expect(monitored, 'A canonical Column with active persisted Checks is available').toBeTruthy()
  for (const id of [tableId, columnId, monitored]) {
    await ready(page, id)
    await expect(page.locator('.asset-quality-detail').getByRole('alert')).toHaveCount(0)
    await expect(page.getByRole('tab', { name: 'Data quality', exact: true })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    await page.screenshot({ path: `${evidence}/live-${id}.png`, fullPage: true })
    await page.getByRole('tab', { name: 'Overview', exact: true }).click()
    await expect(page.getByRole('tab', { name: 'Overview', exact: true })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    await page.getByRole('tab', { name: 'Data quality', exact: true }).click()
    await expect(page.locator('.asset-quality-detail')).toBeVisible()
    if (id === monitored) {
      await expect(page.locator('.quality-check-table tbody tr').first()).toBeVisible()
      await expect(page.locator('#asset-quality-level')).toHaveCount(0)
      const cell = page.locator('.quality-check-table tbody tr').first().locator('td').nth(3)
      expect(
        await cell.evaluate((node) => {
          const badge = node.querySelector('.marketplace-status-badge')
          return badge.getBoundingClientRect().right <= node.getBoundingClientRect().right
        }),
      ).toBe(true)
    }
  }
})

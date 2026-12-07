import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { sourceScanHistoryFixture } from '../fixtures/sourceScanHistory.mjs'
const evidence = new URL('../../../test-results/scan-history-ui', import.meta.url).pathname
// Safe fixture receipts reproduce the approved mockups without contacting Unity Catalog.
const operation = (id, overrides = {}) => ({
  id,
  source_system_id: 42,
  run_id: id,
  operation: 'metadata_scan',
  origin: 'api',
  requested_by_id: 1,
  requester_label: 'DataHub',
  correlation_id: `history-${id}`,
  connector_type: 'databricks_unity_catalog',
  configuration_revision: 'c7d4a2b398af',
  application_revision: 'demo',
  context: { policy_version: 12 },
  status: 'succeeded',
  requested_at: '2026-11-28T09:41:48Z',
  started_at: '2026-11-28T09:42:00Z',
  completed_at: '2026-11-28T09:46:18Z',
  queue_seconds: 12,
  execution_seconds: 258,
  inventory_complete: true,
  counts: {
    catalogs_discovered: 32,
    schemas_discovered: 61,
    tables_discovered: 236,
    columns_discovered: 1934,
  },
  effective_scope: { all_catalogs: true },
  no_op_reason: null,
  error_code: null,
  message: null,
  action: null,
  errors: 0,
  warnings: 0,
  diagnostics: [],
  ...overrides,
})
const rows = [
  operation(108, {
    status: 'partially_succeeded',
    inventory_complete: false,
    warnings: 14,
    message: 'Some metadata could not be read.',
    action: 'Review grouped diagnostics and check source permissions before retrying.',
    diagnostics: [
      {
        stage: 'read_metadata',
        severity: 'warning',
        code: 'permission_denied',
        occurrences: 12,
        message: 'The source denied metadata access.',
        action: 'Ask the source administrator to grant metadata read permissions.',
      },
      {
        stage: 'read_metadata',
        severity: 'warning',
        code: 'request_timeout',
        occurrences: 2,
        message: 'Source requests timed out.',
        action: 'Check network connectivity and review the scan scope.',
      },
    ],
  }),
  operation(107, {
    operation: 'catalog_listing',
    run_id: null,
    status: 'failed',
    origin: 'manual',
    requester_label: 'Alex Morgan',
    execution_seconds: 12,
    inventory_complete: false,
    counts: {},
    errors: 1,
    error_code: 'authentication_failed',
    message: 'The source rejected the saved credentials.',
    action:
      'Verify the token, update saved credentials and test the connection before listing catalogs again.',
    diagnostics: [
      {
        stage: 'list_catalogs',
        severity: 'error',
        code: 'authentication_failed',
        occurrences: 1,
        message: 'The source rejected the saved credentials.',
        action: 'Update the credentials in source settings and test the connection.',
      },
    ],
  }),
  operation(106, {
    origin: 'scheduled',
    requester_label: 'Daily inventory',
    requested_at: '2026-11-27T09:42:00Z',
    execution_seconds: 222,
    counts: {
      catalogs_discovered: 32,
      schemas_discovered: 62,
      tables_discovered: 238,
      columns_discovered: 1948,
    },
  }),
  operation(105, {
    operation: 'catalog_listing',
    run_id: null,
    counts: { catalogs_discovered: 32 },
    execution_seconds: 2,
  }),
  operation(51, {
    run_id: 46,
    status: 'failed',
    requested_by_id: 110,
    requester_label: 'Alex Morgan',
    requested_at: '2026-11-28T11:17:10Z',
    started_at: '2026-11-28T11:17:11Z',
    completed_at: '2026-11-28T11:17:11Z',
    queue_seconds: 1,
    execution_seconds: 0.001,
    inventory_complete: false,
    counts: Object.fromEntries(
      [
        'assets_discovered',
        'assets_created',
        'assets_updated',
        'assets_unchanged',
        'assets_marked_missing',
        'relationships_created',
        'attributes_updated',
        'databases_discovered',
        'schemas_discovered',
        'tables_discovered',
        'views_discovered',
        'columns_discovered',
        'collections_discovered',
        'fields_discovered',
        'containers_excluded',
        'catalogs_discovered',
      ].map((key) => [key, 0]),
    ),
    error_code: 'invalid_configuration',
    message: 'The connector settings are invalid.',
    action: 'Review the connection configuration before retrying.',
    effective_scope: { databases: ['unsupported'] },
    context: { requested_scope: { databases: ['unsupported'] } },
    errors: 1,
    warnings: 0,
    diagnostics: [
      {
        stage: 'execution',
        severity: 'error',
        code: 'invalid_configuration',
        occurrences: 1,
        message: 'The connector settings are invalid.',
        action: 'Review source settings.',
      },
    ],
  }),
]
async function fixture(page) {
  const state = await sourceScanHistoryFixture(page)
  state.source.name = 'Enterprise Unity Catalog demo'
  await page.route('**/api/source-systems/42/scan-history**', async (route) => {
    const url = new URL(route.request().url()),
      path = url.pathname
    if (path.endsWith('/scopes'))
      return route.fulfill({ json: { items: [], total: 0, available: false, status_options: [] } })
    if (path.endsWith('/export'))
      return route.fulfill({
        body: 'id,status\n108,partially_succeeded\n',
        headers: { 'Content-Type': 'text/csv', 'X-Total-Count': '1' },
      })
    const match = path.match(/scan-history\/(\d+)$/)
    if (match) return route.fulfill({ json: rows.find((row) => row.id === Number(match[1])) })
    const items = rows.filter(
      (row) =>
        (!url.searchParams.get('operation') ||
          row.operation === url.searchParams.get('operation')) &&
        (!url.searchParams.get('status') || row.status === url.searchParams.get('status')) &&
        (!url.searchParams.get('search') ||
          String(row.id).includes(url.searchParams.get('search'))),
    )
    return route.fulfill({ json: { items, total: items.length } })
  })
}
async function retainedScopeFixture(page) {
  await fixture(page)
  const state = { fail: false, legacy: false }
  const scope = (name, overrides = {}) => ({
    scope_id: name,
    parent_scope_id: null,
    name,
    kind: 'catalog',
    status: 'completed',
    started_at: '2026-12-01T10:00:00Z',
    completed_at: '2026-12-01T10:00:10Z',
    duration_seconds: 10,
    children_count: 0,
    counts: { observed: 6, created: 1, updated: 0, unchanged: 5, marked_missing: 0 },
    direct_counts: { observed: 6, created: 1, updated: 0, unchanged: 5, marked_missing: 0 },
    partial: false,
    missing_partial: false,
    missing_detection: 'performed',
    information: 'Reconciled',
    explanation: null,
    received_by_type: {},
    milestones: [
      { key: 'first_recorded', at: '2026-12-01T10:00:00Z', label: 'First scope evidence recorded' },
      { key: 'last_saved', at: '2026-12-01T10:00:08Z', label: 'Committed metadata saved' },
      { key: 'finished', at: '2026-12-01T10:00:10Z', label: 'Scope receipt finalized' },
    ],
    origin: 'retained',
    ...overrides,
  })
  const bank = scope('bank_development', {
    children_count: 2,
    counts: { observed: 21, created: 3, updated: 3, unchanged: 15, marked_missing: 1 },
    direct_counts: { observed: 1, created: 1, updated: 0, unchanged: 0, marked_missing: null },
    missing_partial: true,
    missing_detection: 'withheld',
    information: 'Partial assessment',
  })
  const publicScope = scope('public', {
    scope_id: 'bank_development/public',
    parent_scope_id: bank.scope_id,
    kind: 'schema',
    counts: { observed: 12, created: 2, updated: 3, unchanged: 7, marked_missing: null },
    direct_counts: { observed: 12, created: 2, updated: 3, unchanged: 7, marked_missing: null },
    missing_partial: true,
    missing_detection: 'withheld',
    information: 'Full coverage not verified',
    explanation:
      'The observed count is valid, but the scan could not verify that it saw everything in this scope. Previously known assets were kept where the scan could not confirm they were gone.',
  })
  const finance = scope('finance_reporting_with_a_long_retained_name', {
    scope_id: 'bank_development/finance',
    parent_scope_id: bank.scope_id,
    kind: 'schema',
    counts: { observed: 8, created: 0, updated: 0, unchanged: 8, marked_missing: 1 },
    direct_counts: { observed: 8, created: 0, updated: 0, unchanged: 8, marked_missing: 1 },
  })
  const roots = [bank, scope('loans_production')]
  await page.route('**/api/source-systems/42/scan-history/106', (route) =>
    route.fulfill({
      json: operation(106, {
        inventory_complete: false,
        counts: state.legacy
          ? { assets_discovered: 9 }
          : {
              assets_discovered: 27,
              assets_created: 4,
              assets_updated: 3,
              assets_unchanged: 20,
              assets_marked_missing: 1,
            },
      }),
    }),
  )
  await page.route('**/api/source-systems/42/scan-history/106/scopes**', (route) => {
    if (state.fail)
      return route.fulfill({
        status: 503,
        json: { detail: 'Scope results are temporarily unavailable.' },
      })
    const url = new URL(route.request().url()),
      query = url.searchParams
    const search = (query.get('search') || '').toLowerCase()
    const matches = (item) =>
      (!search ||
        item.name.toLowerCase().includes(search) ||
        item.parent_scope_id?.includes(search)) &&
      (!query.get('status') || item.status === query.get('status')) &&
      (query.get('changes_only') !== 'true' ||
        item.direct_counts.created +
          item.direct_counts.updated +
          (item.direct_counts.marked_missing || 0) >
          0)
    if (url.pathname.endsWith('/export'))
      return route.fulfill({
        body: `scope_id,name,observed\n${[...roots, publicScope, finance]
          .filter(matches)
          .map((item) => `${item.scope_id},${item.name},${item.direct_counts.observed}`)
          .join('\n')}\n`,
        headers: { 'Content-Type': 'text/csv' },
      })
    const items = state.legacy
      ? [
          scope('historical_catalog', {
            origin: 'legacy',
            started_at: null,
            completed_at: null,
            duration_seconds: null,
            counts: { observed: 9 },
            direct_counts: { observed: 9 },
            missing_detection: 'not_assessed',
            information: 'Not recorded',
            milestones: [],
            explanation:
              'Historical missing-detection evidence and phase milestones were not recorded.',
          }),
        ]
      : query.has('parent_scope_id')
        ? [publicScope, finance].filter(matches)
        : roots.filter(
            (item) => matches(item) || (item === bank && [publicScope, finance].some(matches)),
          )
    return route.fulfill({
      json: {
        items,
        total: items.length,
        available: true,
        status_options: ['completed'],
        missing_assessed: false,
      },
    })
  })
  return state
}
for (const [width, height, theme] of [
  [1440, 1100, 'light'],
  [1440, 900, 'dark'],
  [768, 1024, 'light'],
  [390, 844, 'light'],
  [390, 844, 'dark'],
])
  test(`retained scope report ${width} ${theme}`, async ({ page }) => {
    const state = await retainedScopeFixture(page)
    await page.setViewportSize({ width, height })
    await page.emulateMedia({ colorScheme: theme })
    await page.goto('/#admin/technical-metadata/source-systems/42/history')
    const opener = page.getByRole('button', { name: 'View operation 106' })
    await opener.click()
    const dialog = page.getByRole('dialog'),
      report = dialog.locator('.scope-report')
    await expect(dialog.getByRole('heading', { name: 'Metadata scan completed' })).toBeVisible()
    const bank = report.getByRole('button', { name: 'Expand children of bank_development' })
    await expect(bank).toBeVisible()
    const directory = '../test-results/scan-scope-report'
    await page.screenshot({ path: `${directory}/summary-${width}-${theme}.png` })
    await bank.click()
    await report.getByRole('button', { name: 'Show timeline for public', exact: true }).click()
    await expect(
      report.getByText('Processing timeline · bank_development / public', { exact: true }),
    ).toBeVisible()
    await expect(report.getByText('First scope evidence recorded', { exact: true })).toBeVisible()
    await expect(report.getByText('Full coverage not verified', { exact: true })).toBeVisible()
    await expect(report.locator('.scope-explanation')).toContainText('Missing-asset check')
    await expect(report.locator('.scope-explanation')).toContainText('The observed count is valid')
    await expect(report.getByText('Not assessed', { exact: true })).toBeVisible()
    await report.locator('.scope-timeline').scrollIntoViewIfNeeded()
    await page.screenshot({ path: `${directory}/expanded-${width}-${theme}.png` })
    expect(await dialog.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true)
    expect(
      await dialog.locator('.sod-body').evaluate((node) => node.scrollWidth <= node.clientWidth),
    ).toBe(true)
    await expect(dialog.getByRole('button', { name: 'Close', exact: true })).toBeInViewport()
    if (width < 768)
      expect(
        await report
          .locator('.scope-report-scroll')
          .evaluate((node) => node.scrollWidth > node.clientWidth),
      ).toBe(true)
    if (width === 1440 && theme === 'light') {
      const filtered = page.waitForResponse(
        (response) =>
          new URL(response.url()).pathname.endsWith('/scopes') &&
          new URL(response.url()).searchParams.get('search') === 'public',
      )
      await report.getByRole('searchbox').fill('public')
      await filtered
      await expect(report.locator('.scope-parent-row')).toHaveCount(1)
      const request = page.waitForRequest(
        (req) => req.url().includes('/scopes/export?') && req.url().includes('search=public'),
      )
      const download = page.waitForEvent('download')
      await report.getByRole('button', { name: 'Export filtered CSV', exact: true }).click()
      await request
      await (await download).saveAs(`${directory}/filtered-scopes.csv`)
      await report.getByRole('searchbox').fill('no-match')
      await expect(report.getByText('No scopes match these filters.')).toBeVisible()
      state.fail = true
      await report.getByRole('searchbox').fill('retry')
      await expect(report.getByRole('alert')).toBeVisible()
      state.fail = false
      await report.getByRole('button', { name: 'Retry scope results' }).click()
      await expect(report.getByText('No scopes match these filters.')).toBeVisible()
    }
    await page.keyboard.press('Escape')
    await expect(dialog).toHaveCount(0)
    await expect(opener).toBeFocused()
  })
test('retained scope report legacy unknowns', async ({ page }) => {
  const state = await retainedScopeFixture(page)
  state.legacy = true
  await page.goto('/#admin/technical-metadata/source-systems/42/history')
  await page.getByRole('button', { name: 'View operation 106' }).click()
  const report = page.getByRole('dialog').locator('.scope-report')
  await report.getByRole('button', { name: 'Show timeline for historical_catalog' }).click()
  await expect(
    report.getByText('Not recorded. Phase milestones were not retained for this scope.'),
  ).toBeVisible()
  await expect(report.getByText('Not assessed', { exact: true })).toBeVisible()
  await page.screenshot({ path: '../test-results/scan-scope-report/legacy-unknowns.png' })
})
test('history overview, diagnostics, failed listing and export', async ({ page }) => {
  await mkdir(evidence, { recursive: true })
  await fixture(page)
  await page.setViewportSize({ width: 1568, height: 1003 })
  await page.goto('/#admin/technical-metadata/source-systems/42/history')
  await expect(page.getByRole('button', { name: 'View operation 108' })).toBeVisible()
  await page.screenshot({ path: `${evidence}/01-history-overview.png`, fullPage: true })
  await page.getByRole('button', { name: 'View operation 108' }).click()
  await expect(page.getByRole('dialog')).toContainText('Metadata access denied')
  await page.screenshot({ path: `${evidence}/02-scan-diagnostics.png`, fullPage: false })
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'View operation 108' })).toBeFocused()
  await page.getByRole('button', { name: 'View operation 107' }).click()
  await expect(page.getByText('No inventory was published.', { exact: false })).toBeVisible()
  await page.screenshot({ path: `${evidence}/03-catalog-listing-failure.png`, fullPage: true })
  await page.getByRole('button', { name: 'Close', exact: true }).click()
  await expect(page.getByRole('button', { name: /^Compare/ })).toHaveCount(0)
  await expect(page.getByRole('checkbox', { name: /^Select operation/ })).toHaveCount(0)
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Export CSV' }).click()
  expect((await download).suggestedFilename()).toBe('source-42-scan-history.csv')
  await page
    .getByRole('combobox', { name: 'Operation', exact: true })
    .selectOption('catalog_listing')
  await expect(page.getByRole('button', { name: 'View operation 108' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'View operation 107' })).toBeVisible()
})
for (const width of [390, 768, 1920])
  test(`responsive history ${width}`, async ({ page }) => {
    await mkdir(evidence, { recursive: true })
    await fixture(page)
    await page.setViewportSize({ width, height: 1024 })
    await page.goto('/#admin/technical-metadata/source-systems/42/history')
    await expect(page.getByRole('button', { name: 'View operation 108' })).toBeVisible()
    for (const theme of ['light', 'dark']) {
      await page.emulateMedia({ colorScheme: theme })
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      await page.screenshot({ path: `${evidence}/history-${width}-${theme}.png`, fullPage: true })
      await page.getByRole('button', { name: 'View operation 108' }).click()
      await expect(page.getByRole('dialog')).toBeVisible()
      await page.screenshot({
        path: `${evidence}/diagnostics-${width}-${theme}.png`,
        fullPage: false,
      })
      await page
        .getByRole('dialog')
        .locator('summary')
        .filter({ hasText: 'Grouped diagnostics' })
        .click()
      await page
        .getByRole('dialog')
        .getByText('Metadata access denied', { exact: true })
        .scrollIntoViewIfNeeded()
      await expect(
        page.getByRole('dialog').getByText('Metadata access denied', { exact: true }),
      ).toBeVisible()
      await page.screenshot({
        path: `${evidence}/diagnostics-scrolled-${width}-${theme}.png`,
        fullPage: false,
      })
      await page.keyboard.press('Escape')
      await page.getByRole('button', { name: 'View operation 107' }).click()
      await expect(page.getByRole('heading', { name: 'Catalog listing #107' })).toBeVisible()
      await page.screenshot({ path: `${evidence}/listing-${width}-${theme}.png`, fullPage: true })
      await page.getByRole('button', { name: 'Close', exact: true }).click()
      await expect(page.getByRole('button', { name: /^Compare/ })).toHaveCount(0)
      await expect(page.getByRole('checkbox', { name: /^Select operation/ })).toHaveCount(0)
      const size = await page.evaluate(() => ({
        width: document.documentElement.clientWidth,
        scroll: document.documentElement.scrollWidth,
      }))
      expect(size.scroll).toBeLessThanOrEqual(size.width)
    }
  })
test('operation history loading, empty, authorization failure and recovery', async ({ page }) => {
  await fixture(page)
  let release
  const gate = new Promise((resolve) => {
    release = resolve
  })
  await page.route('**/api/source-systems/42/scan-history?**', async (route) => {
    await gate
    await route.fulfill({ json: { items: [], total: 0 } })
  })
  await page.goto('/#admin/technical-metadata/source-systems/42/history')
  await expect(page.getByRole('status').filter({ hasText: 'Loading history' })).toBeVisible()
  release()
  await expect(page.getByText('No operations match these filters.')).toBeVisible()
  await page.route('**/api/source-systems/42/scan-history?**', (route) =>
    route.fulfill({ status: 403, json: { detail: 'Forbidden' } }),
  )
  await page.getByRole('button', { name: 'Refresh', exact: true }).click()
  await expect(page.getByRole('alert').filter({ hasText: 'Check your access' })).toBeVisible()
  await page.route('**/api/source-systems/42/scan-history?**', (route) =>
    route.fulfill({ json: { items: rows, total: rows.length } }),
  )
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(page.getByRole('button', { name: 'View operation 108' })).toBeVisible()
})

// Compare the approved failed-run mockup at its app viewport and prove containment after disclosure expansion.
for (const [width, height] of [
  [1568, 933],
  [768, 1024],
  [390, 844],
  [1568, 600],
])
  for (const theme of ['light', 'dark'])
    test(`redesigned scan drawer ${width}x${height} ${theme}`, async ({ page }) => {
      await mkdir(evidence, { recursive: true })
      await fixture(page)
      await page.setViewportSize({ width, height })
      await page.emulateMedia({ colorScheme: theme })
      await page.goto('/#admin/technical-metadata/source-systems/42/history')
      await page.getByRole('button', { name: 'View operation 51' }).click()
      const dialog = page.getByRole('dialog')
      await expect(dialog.getByRole('heading', { name: 'Metadata scan #46' })).toBeVisible()
      await expect(dialog.getByText('No metadata imported', { exact: true })).toBeVisible()
      await expect(dialog.getByRole('button', { name: 'Compare run', exact: true })).toHaveCount(0)
      await page.evaluate(() => window.scrollTo(0, 0))
      const geometry = await dialog.evaluate((node) => {
        const body = node.querySelector('.sod-body'),
          header = node.querySelector('.sod-header'),
          footer = node.querySelector('.sod-footer')
        return {
          left: node.getBoundingClientRect().left,
          right: node.getBoundingClientRect().right,
          width: node.clientWidth,
          scroll: node.scrollWidth,
          header: header.getBoundingClientRect().top,
          footer: footer.getBoundingClientRect().bottom,
          bodyScroll: body.scrollWidth,
          bodyWidth: body.clientWidth,
        }
      })
      expect(geometry.left).toBeGreaterThanOrEqual(0)
      expect(geometry.right).toBeLessThanOrEqual(width)
      expect(geometry.scroll).toBeLessThanOrEqual(geometry.width)
      expect(geometry.bodyScroll).toBeLessThanOrEqual(geometry.bodyWidth)
      expect(geometry.footer).toBeLessThanOrEqual(height)
      await expect(dialog.locator('.sod-header')).toBeInViewport()
      await page.screenshot({
        path: new URL(
          `../../../test-results/scan-details-implementation/drawer-${width}x${height}-${theme}.png`,
          import.meta.url,
        ).pathname,
        fullPage: false,
      })
      await dialog.getByText('Scope & configuration', { exact: true }).click()
      await dialog.locator('.sod-body').evaluate((node) => {
        node.scrollTop = node.scrollHeight
      })
      await expect(dialog.getByRole('button', { name: 'View source settings' })).toBeInViewport()
      await expect(
        dialog.getByRole('button', { name: 'Close details', exact: true }),
      ).toBeInViewport()
      expect(
        await dialog.locator('.sod-header').evaluate((node) => node.getBoundingClientRect().top),
      ).toBe(geometry.header)
      expect(
        await dialog.locator('.sod-footer').evaluate((node) => node.getBoundingClientRect().bottom),
      ).toBe(geometry.footer)
      await page.keyboard.press('Escape')
      await expect(dialog).toHaveCount(0)
      await expect(page.getByRole('button', { name: 'View operation 51' })).toBeFocused()
    })

for (const width of [1440, 1920, 768, 390])
  for (const theme of ['light', 'dark'])
    test(`history filter controls align ${width} ${theme}`, async ({ page }) => {
      // Equal control boxes keep the search text and native selectors aligned without preventing narrow-screen wrapping.
      await fixture(page)
      await page.setViewportSize({ width, height: 1000 })
      await page.emulateMedia({ colorScheme: theme })
      await page.goto('/#admin/technical-metadata/source-systems/42/history')
      const toolbar = page.locator('.oph-filters')
      await expect(toolbar.getByRole('searchbox')).toBeVisible()
      const controls = await toolbar
        .locator(':scope > label > input, :scope > label > select')
        .evaluateAll((elements) =>
          elements.map((element) => {
            const bounds = element.getBoundingClientRect()
            return {
              height: bounds.height,
              top: bounds.top,
              bottom: bounds.bottom,
              font: getComputedStyle(element).fontSize,
            }
          }),
        )
      expect(controls).toHaveLength(4)
      for (const control of controls) {
        expect(control.height).toBe(controls[0].height)
        expect(control.font).toBe(controls[0].font)
        if (width >= 1440) {
          expect(control.top).toBeCloseTo(controls[0].top, 1)
          expect(control.bottom).toBeCloseTo(controls[0].bottom, 1)
        }
      }
      const disclosure = await toolbar.locator('summary').boundingBox()
      expect(disclosure.height).toBe(controls[0].height)
      if (width >= 1440) expect(disclosure.y + disclosure.height).toBeCloseTo(controls[0].bottom, 1)
      await mkdir('../test-results/history-filter-alignment', { recursive: true })
      await toolbar.screenshot({
        path: `../test-results/history-filter-alignment/toolbar-${width}-${theme}.png`,
      })
      await toolbar.locator('summary').click()
      await expect(toolbar.getByLabel('Requester ID')).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
    })

// Compare the approved successful catalog-listing popup with its recorded results.
for (const [width, height, theme] of [
  [1514, 1039, 'light'],
  [1440, 900, 'light'],
  [1920, 1080, 'light'],
  [768, 1024, 'dark'],
  [390, 844, 'dark'],
])
  test(`catalog listing popup mockup ${width} ${theme}`, async ({ page }) => {
    await fixture(page)
    await page.setViewportSize({ width, height })
    await page.emulateMedia({ colorScheme: theme })
    await page.route('**/api/source-systems/42/scan-history/105', (route) =>
      route.fulfill({
        json: operation(71, {
          operation: 'catalog_listing',
          run_id: null,
          origin: 'manual',
          requester_label: 'Alex Morgan',
          counts: { catalogs_discovered: 3935 },
          queue_seconds: 0.1,
          execution_seconds: 0.2,
          requested_at: '2026-11-28T19:56:42Z',
          started_at: '2026-11-28T19:56:42Z',
          completed_at: '2026-11-28T19:56:42Z',
        }),
      }),
    )
    await page.goto('/#admin/technical-metadata/source-systems/42/history')
    const opener = page.getByRole('button', { name: 'View operation 105' })
    await opener.click()
    const dialog = page.getByRole('dialog')
    await expect(dialog.getByRole('heading', { name: 'Catalog listing #71' })).toBeVisible()
    await expect(
      dialog.getByText('3,935 catalogs returned. No metadata was imported.'),
    ).toBeVisible()
    await dialog.locator('summary').filter({ hasText: 'Grouped diagnostics' }).click()
    await expect(dialog.getByText('No errors or warnings recorded.')).toBeVisible()
    if (width >= 768) {
      const cards = await dialog
        .locator('.sod-metrics > div')
        .evaluateAll((nodes) => nodes.map((node) => node.getBoundingClientRect().top))
      expect(cards).toHaveLength(3)
      expect(new Set(cards).size).toBe(1)
    }
    if (width === 1514) await expect(dialog.locator('.sod-note')).toBeInViewport()

    await expect(page.getByRole('heading', { name: 'Scan history', exact: true })).toBeAttached()
    const box = await dialog.boundingBox()
    expect(Math.abs(box.x + box.width / 2 - width / 2)).toBeLessThan(2)
    expect(Math.abs(box.y + box.height / 2 - height / 2)).toBeLessThan(2)
    expect(await dialog.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true)
    await page.screenshot({
      path: `../test-results/scan-results-popup-implementation/popup-${width}-${theme}.png`,
    })
    await dialog.getByText('Scope & configuration', { exact: true }).click()
    await dialog.locator('.sod-body').evaluate((node) => (node.scrollTop = node.scrollHeight))
    await expect(dialog.getByRole('button', { name: 'Close', exact: true })).toBeInViewport()
    await dialog.getByRole('button', { name: 'Close', exact: true }).click()
    await expect(opener).toBeFocused()
  })

for (const [width, theme] of [
  [1440, 'light'],
  [390, 'dark'],
])
  test(`independent runtime lineage outcome ${width} ${theme}`, async ({ page }) => {
    // A SQL-only failure must remain visible while the metadata operation keeps its own success state.
    await fixture(page)
    await page.setViewportSize({ width, height: 1000 })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    const item = operation(109, {
      runtime_lineage_result: {
        status: 'error',
        provider: 'databricks_runtime_table_lineage',
        label: 'Databricks runtime table lineage',
        complete: false,
        observations_fetched: 0,
        observations_deduplicated: 0,
        relationships_created: 0,
        relationships_refreshed: 0,
        unresolved_endpoints: 0,
        excluded_endpoints: 0,
        external_endpoints: 0,
        unsupported_capability: 0,
        errors: 1,
        diagnostics: ['Runtime lineage access was denied.', 'Check CAN USE on the SQL warehouse.'],
      },
    })
    await page.route('**/api/source-systems/42/scan-history**', (route) =>
      route.fulfill({
        json: new URL(route.request().url()).pathname.endsWith('/109')
          ? item
          : { items: [item], total: 1 },
      }),
    )
    await page.goto('/#admin/technical-metadata/source-systems/42/history')
    await page.getByRole('button', { name: 'View operation 109' }).click()
    const result = page.getByRole('region', { name: 'Runtime lineage', exact: true })
    await expect(result).toContainText('Runtime lineage access was denied.')
    await expect(result).toContainText('Check CAN USE on the SQL warehouse.')
    await result.scrollIntoViewIfNeeded()
    await mkdir('../test-results/runtime-lineage', { recursive: true })
    await page
      .getByRole('dialog')
      .screenshot({ path: `../test-results/runtime-lineage/runtime-history-${width}-${theme}.png` })
  })

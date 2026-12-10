import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

const viewer = {
  id: 7,
  username: 'viewer',
  firstname: 'View',
  lastname: 'Example',
  email: 'viewer@example.test',
  role: 'admin',
  is_disabled: false,
  roles_and_responsibilities: [],
}
const records = Array.from({ length: 28 }, (_, index) => ({
  id: index + 1,
  reference: `DI-${index + 1}`,
  title:
    index < 26
      ? `User 40 concern ${index + 1}`
      : index === 26
        ? 'User 41 concern'
        : 'Viewer concern',
  reporter_id: index < 26 ? 40 : index === 26 ? 41 : 7,
  category: 'QUALITY',
  severity: 'high',
  priority: 'high',
  status: index === 25 ? 'CLOSED' : 'NEW',
  closure_outcome: index === 25 ? 'REMEDIATED' : null,
  owner: null,
  data_domain: { id: 2, name: 'Customer' },
  primary_subject: null,
  target_at: null,
  created_at: '2026-10-31T00:00:00Z',
  updated_at: '2026-10-31T00:00:00Z',
  blocked: false,
  overdue: false,
  version: 1,
  allowed_actions: [],
}))

async function setup(page) {
  const catalogue = await uxCatalogue(page)
  await privateAccessMode(page)
  const state = {
    calls: [],
    errors: [],
    failures: [],
    pending: [],
    hold: false,
    fail: false,
    catalogue,
  }
  page.on('pageerror', (error) => state.errors.push(error.message))
  page.on('console', (message) => {
    if (message.type() === 'error' && !message.text().includes('503'))
      state.errors.push(message.text())
  })
  page.on('response', (response) => {
    if (response.status() >= 400) state.failures.push(response.status())
  })
  await page.route('**/api/auth/session', (route) => route.fulfill({ json: viewer }))
  await page.route('**/api/data-products/ownership-tasks/me/summary', (route) =>
    route.fulfill({ json: { total: 0 } }),
  )
  await page.route('**/api/data-use-contracts/reviews/me/summary', (route) =>
    route.fulfill({ json: { total: 0 } }),
  )
  await page.route('**/api/users/identities?*', (route) => route.fulfill({ json: [] }))
  await page.route(/\/api\/users\/(?:40|41|42)$/, (route) => {
    const id = Number(new URL(route.request().url()).pathname.split('/').pop())
    const empty = { items: [], total: 0 }
    return route.fulfill({
      json: {
        user: {
          ...viewer,
          id,
          username: `person-${id}`,
          display_name: `Person ${id}`,
          email: `person-${id}@example.test`,
          updated_at: '2026-10-31T00:00:00Z',
        },
        roles_and_responsibilities: empty,
        data_products: { ...empty, total: 1 },
        use_cases: { ...empty, total: 1 },
        data_assets: { ...empty, total: 1 },
        glossaries: empty,
        business_terms: empty,
        source_systems: empty,
      },
    })
  })
  await page.route('**/api/data-issues**', async (route) => {
    const url = new URL(route.request().url())
    const params = url.searchParams
    if (url.pathname.endsWith('/filter-options'))
      return route.fulfill({ json: { domains: [{ id: 2, name: 'Customer' }], owners: [] } })
    state.calls.push(url)
    let items = records.filter(
      (item) =>
        (!params.has('reporter_id') || item.reporter_id === Number(params.get('reporter_id'))) &&
        (!params.has('reported_by_me') || item.reporter_id === viewer.id) &&
        (!params.has('search') || item.title.includes(params.get('search'))) &&
        (!params.has('severities') || params.getAll('severities').includes(item.severity)) &&
        (!params.has('categories') || params.getAll('categories').includes(item.category)) &&
        (!params.has('statuses') || params.getAll('statuses').includes(item.status)),
    )
    if (url.pathname.endsWith('/summary'))
      return route.fulfill({
        json: {
          total: items.length,
          by_status: {},
          by_closure_outcome: {},
          blocked: 0,
          overdue: 0,
          unassigned: items.length,
          awaiting_verification: 0,
        },
      })
    if (url.pathname.endsWith('/export'))
      return route.fulfill({
        contentType: 'text/csv',
        body: items.map((item) => item.title).join('\n'),
      })
    if (state.hold) await new Promise((resolve) => state.pending.push(resolve))
    if (state.fail)
      return route.fulfill({ status: 503, json: { detail: 'Controlled issue list failure' } })
    const offset = Number(params.get('offset') || 0),
      limit = Number(params.get('limit') || 25)
    return route.fulfill({
      json: { items: items.slice(offset, offset + limit), total: items.length, offset, limit },
    })
  })
  return state
}

test('user issues reuse My Issues and keep the route reporter locked through navigation and filters', async ({
  page,
}, testInfo) => {
  const state = await setup(page)
  await page.goto('/#users/40')
  await expect(page.getByRole('heading', { name: 'Person 40', exact: true })).toBeVisible()
  await page.getByRole('tab', { name: 'Data issues', exact: true }).click()
  await expect(page).toHaveURL(/#users\/40\/data-issues$/)
  await expect(
    page.getByRole('heading', { name: /^Data issues · Reported by Person 40.*\(26\)$/ }),
  ).toBeVisible()
  await expect(page.locator('.user-hero')).toBeVisible()
  await expect(page.locator('.issues-content')).toBeVisible()
  await expect(page.locator('.issues-hero')).toHaveCount(0)
  await expect(page.locator('.issues-table tbody tr')).toHaveCount(25)
  await expect(page.getByText('Person 40 (locked)', { exact: true })).toBeVisible()
  await expect(page.locator('#issues-owner')).toHaveCount(0)
  await expect(page.locator('.issues-table')).not.toContainText('User 41 concern')
  await expect(page.locator('.issues-table')).not.toContainText('Viewer concern')
  await expect(page.getByRole('link', { name: 'User 40 concern 1', exact: true })).toHaveAttribute(
    'href',
    '#data-issues/1',
  )

  await page.getByRole('button', { name: 'Next page', exact: true }).click()
  await expect(page.locator('.issues-table tbody tr')).toHaveCount(1)
  await expect(page).toHaveURL(/page=2/)
  await page.locator('.issues-filters').getByRole('checkbox', { name: 'High', exact: true }).check()
  await expect(page).toHaveURL(/severity=high/)
  await page.locator('#issues-categories-trigger').click()
  await page
    .getByRole('dialog', { name: 'Filter by issue type' })
    .getByRole('checkbox', { name: 'Quality', exact: true })
    .check()
  await page.keyboard.press('Escape')
  await page.locator('#issues-statuses-trigger').click()
  await page
    .getByRole('dialog', { name: 'Filter by status' })
    .getByRole('checkbox', { name: 'Closed', exact: true })
    .check()
  await page.keyboard.press('Escape')
  await expect(
    page.getByRole('heading', { name: /^Data issues · Reported by Person 40.*\(1\)$/ }),
  ).toBeVisible()
  await page.reload()
  await expect(page.getByRole('tab', { name: 'Data issues' })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  await expect(
    page.getByRole('heading', { name: /^Data issues · Reported by Person 40.*\(1\)$/ }),
  ).toBeVisible()
  await expect(
    page.locator('.issues-filters').getByRole('checkbox', { name: 'High', exact: true }),
  ).toBeChecked()
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Export', exact: true }).click()
  await download
  expect(state.calls.every((url) => url.searchParams.get('reporter_id') === '40')).toBe(true)
  expect(state.calls.every((url) => !url.searchParams.has('reported_by_me'))).toBe(true)
  await page
    .locator('.issues-filters')
    .getByRole('button', { name: 'Clear all', exact: true })
    .click()
  await expect(page).toHaveURL(/#users\/40\/data-issues$/)
  await expect(
    page.getByRole('heading', { name: /^Data issues · Reported by Person 40.*\(26\)$/ }),
  ).toBeVisible()

  const filterLabels = await page
    .locator('.issues-filters strong, .issues-filters legend, .issues-filters .app-select-label')
    .allTextContents()
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1536, 390]) {
      await page.setViewportSize({ width, height: 1000 })
      await expect
        .poll(async () => {
          const tab = await page
            .getByRole('tab', { name: 'Data issues', exact: true })
            .boundingBox()
          const nav = await page.locator('.user-section-nav').boundingBox()
          return !!tab && !!nav && tab.x >= nav.x && tab.x + tab.width <= nav.x + nav.width + 1
        })
        .toBe(true)
      if (width === 390) await page.getByRole('button', { name: 'Filters', exact: true }).click()
      await expect(page.locator('.issues-filters .marketplace-filter-panel__body')).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({
        path: testInfo.outputPath(`user-issues-${theme}-${width}.png`),
        fullPage: true,
      })
      if (width === 390) await page.getByRole('button', { name: 'Filters', exact: true }).click()
    }
  }
  await page.setViewportSize({ width: 1536, height: 1000 })
  await page.goto('/#my-issues')
  await expect(page.getByRole('heading', { name: 'My issues (1)', exact: true })).toBeVisible()
  const personalLabels = await page
    .locator('.issues-filters strong, .issues-filters legend, .issues-filters .app-select-label')
    .allTextContents()
  expect(filterLabels.filter((label) => label !== 'Reported by')).toEqual(personalLabels)
  await page.screenshot({ path: testInfo.outputPath('my-issues-comparison.png'), fullPage: true })
  expect(
    state.calls
      .filter((url) => url.searchParams.has('reported_by_me'))
      .every((url) => !url.searchParams.has('reporter_id')),
  ).toBe(true)

  await page.goto('/#users/41/data-issues')
  await expect(page.getByRole('heading', { name: 'Person 41', exact: true })).toBeVisible()
  await expect(page.locator('.issues-table')).toContainText('User 41 concern')
  await expect(page.locator('.issues-table')).not.toContainText('User 40 concern')
  await page.getByRole('tab', { name: 'Overview', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'About', exact: true })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('heading', { name: 'About', exact: true })).toBeVisible()
  expect(state.catalogue.unexpected).toEqual([])
  expect(state.errors).toEqual([])
  expect(state.failures).toEqual([])
})

test('shows user-scoped loading, empty and error states without stale rows', async ({ page }) => {
  const state = await setup(page)
  state.hold = true
  await page.goto('/#users/40/data-issues')
  await expect(page.getByRole('status', { name: 'Loading issues', exact: true })).toBeVisible()
  await expect(page.locator('.user-hero')).toBeVisible()
  state.hold = false
  state.pending.forEach((resolve) => resolve())
  await expect(page.locator('.issues-table tbody tr')).toHaveCount(25)
  await page.goto('/#users/42/data-issues')
  await expect(
    page.getByRole('heading', { name: 'No data issues reported by this user yet', exact: true }),
  ).toBeVisible()
  await expect(page.locator('.issues-table')).toHaveCount(0)
  const search = page.getByRole('searchbox', { name: 'Search issues' })
  await search.fill('nothing-matches')
  await expect(page).toHaveURL(/q=nothing-matches/)
  await expect(
    page.locator('.issues-card').getByRole('button', { name: 'Clear all', exact: true }),
  ).toBeVisible()
  state.fail = true
  await search.fill('controlled-failure')
  await expect(page.locator('.issues-card [role="alert"]')).toContainText(
    'Controlled issue list failure',
  )
  state.fail = false
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: 'No data issues match your filters', exact: true }),
  ).toBeVisible()
  expect(
    state.calls
      .filter((url) => url.searchParams.has('search'))
      .every((url) => url.searchParams.get('reporter_id') === '42'),
  ).toBe(true)
  expect(state.catalogue.unexpected).toEqual([])
  expect(state.errors).toEqual([])
  expect(state.failures).toEqual([503])
})

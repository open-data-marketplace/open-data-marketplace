import { privateAccessMode } from '../fixtures/browser.mjs'
import { mkdir } from 'node:fs/promises'
import { test, expect } from '@playwright/test'

const user = {
  id: 7,
  username: 'alex',
  firstname: 'Alex',
  lastname: 'Example',
  email: 'alex@example.test',
  domain_id: null,
  role: 'admin',
  roles_and_responsibilities: [],
}
const domains = [
  { id: 1, name: 'Customer' },
  { id: 2, name: 'Insurance' },
]
const cases = [
  { id: 42, name: 'Customer Churn Prediction', description: 'Predict customers at risk of churn' },
  { id: 43, name: 'Fraud Detection', description: 'Detect potentially fraudulent claims' },
  {
    id: 44,
    name: 'Customer Lifetime Value',
    description: 'Calculate customer value and retention opportunities',
  },
  { id: 45, name: 'Policy Renewal Insights', description: 'Identify customers likely to renew' },
  {
    id: 46,
    name: 'Customer Segmentation',
    description: 'Segment customers for targeted communications',
  },
]
const products = [
  { id: 4, name: 'Customer Master', domain: domains[0] },
  { id: 18, name: 'Policy Data', domain: domains[1] },
  { id: 19, name: 'Claims Data', domain: domains[1] },
].map((product) => ({
  // Contract list rows include the required preview projection even when no Assets are linked.
  ...product,
  description: '',
  asset_overview: [],
}))
function contracts(count) {
  return Array.from({ length: count }, (_, i) => ({
    // Deterministic summaries cover requested, amended, approved and legacy evidence without per-row requests.
    requires_my_review: i === 0 || i === 4,
    review_data_product_id: i === 0 || i === 4 ? 4 : null,
    last_activity_at: `2026-10-${String(16 - (i % 15)).padStart(2, '0')}T08:52:00Z`,
    odcs:
      i === 9
        ? undefined
        : {
            current: {
              revision_number: i === 0 ? 8 : i + 2,
              validation_status: i === 8 ? 'unknown' : 'valid',
              table_count: 12 - (i % 5),
              projected_column_count: 68 - i,
            },
            effective:
              i === 0
                ? {
                    revision_number: 6,
                    validation_status: 'valid',
                    table_count: 8,
                    projected_column_count: 42,
                  }
                : i % 4 === 1 || i % 4 === 3
                  ? {
                      revision_number: i + 2,
                      validation_status: 'valid',
                      table_count: 12 - (i % 5),
                      projected_column_count: 68 - i,
                    }
                  : null,
            workflow_state:
              i === 0
                ? 'under_amendment'
                : ['requested', 'approved', 'rejected', 'implemented'][i % 4],
            addendum_count: (i % 3) + 1,
          },
    approvals: products.map((product, index) => ({
      data_product_id: product.id,
      data_product_name: product.name,
      owner: { id: index + 21, display_name: ['Jamie Doe', 'Alex King', 'Laura de Vries'][index] },
      status:
        i % 4 === 0
          ? index === 0
            ? 'approved'
            : 'pending'
          : i % 4 === 2 && index === 2
            ? 'rejected'
            : 'approved',
      decided_at: index === 0 ? '2026-10-15T10:00:00Z' : null,
      reapproval_required: i === 0 && index > 0,
    })),
    id: count - i,
    reference: `DUC-${String(count - i).padStart(4, '0')}`,
    status: ['proposed', 'approved', 'rejected', 'implemented'][i % 4],
    use_case: cases[i % cases.length],
    use_case_activity: {
      id: 51,
      name: 'Validate source data',
      description: 'Check published inputs',
    },
    data_products: i % 3 === 0 ? products : products.slice(i % 2, (i % 2) + 2),
    submitted_by:
      i % 3 === 0
        ? { id: 7, display_name: 'Alex Example' }
        : { id: 8, display_name: 'Laura de Vries' },
    submitted_at: `2026-10-${String(16 - (i % 15)).padStart(2, '0')}T08:52:00Z`,
    start_date: '2026-11-01',
    end_date: i % 3 === 2 ? '2027-11-01' : null,
    approval_summary: {
      total: 3,
      pending: i % 4 === 0 ? 2 : 0,
      approved: i % 4 === 0 ? 1 : i % 4 === 2 ? 2 : 3,
      rejected: i % 4 === 2 ? 1 : 0,
    },
    pending_reviews:
      i % 4 === 0
        ? [
            {
              data_product_id: 4,
              data_product_name: 'Customer Master',
              data_product_owner: { id: 21, display_name: 'Jamie Doe' },
            },
            {
              data_product_id: 18,
              data_product_name: 'Policy Data',
              data_product_owner: { id: 22, display_name: 'Alex King' },
            },
          ]
        : [],
  }))
}
async function setup(page, options = {}) {
  const calls = []
  const rows = contracts(options.count ?? 12)
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname.replace('/api', '')
    calls.push(url)
    let body
    if (path === '/auth/session') body = { ...user, role: options.guest ? 'guest' : 'admin' }
    else if (path === '/domains') body = domains
    else if (path === '/use-cases') body = { items: cases, total: cases.length }
    // Request creation reads the paginated discovery contract, including an empty catalogue.
    else if (path === '/data-products/discovery') body = { items: [], total: 0 }
    else if (path === '/data-products') body = []
    else if (path.startsWith('/data-use-contracts')) {
      if (route.request().method() === 'DELETE') {
        if (options.deleteError)
          return route.fulfill({
            status: 409,
            json: { detail: 'Referenced contract cannot be deleted.' },
          })
        const index = rows.findIndex((row) => row.id === Number(path.split('/').at(-1)))
        if (index < 0) return route.fulfill({ status: 404 })
        rows.splice(index, 1)
        return route.fulfill({ status: 204 })
      }
      const params = url.searchParams
      let items =
        params.get('requested_by_me') === 'true'
          ? rows.filter((row) => row.submitted_by.id === user.id)
          : rows
      if (options.empty) items = []
      if (path.endsWith('/summary')) {
        if (options.summaryError)
          return route.fulfill({ status: 503, json: { detail: 'Summary unavailable.' } })
        body = {
          total: items.length,
          my_reviews: items.filter((row) => row.requires_my_review).length,
          my_requests: items.filter((row) => row.submitted_by.id === user.id).length,
          ...Object.fromEntries(
            ['proposed', 'approved', 'rejected', 'implemented'].map((status) => [
              status,
              items.filter((row) => row.status === status).length,
            ]),
          ),
        }
      } else {
        if (options.error)
          return route.fulfill({ status: 503, json: { detail: 'Contracts unavailable.' } })
        const search = (params.get('search') ?? '').toLowerCase()
        items = items.filter(
          (item) =>
            (!search ||
              `${item.reference} ${item.use_case.name} ${item.data_products.map((product) => product.name).join(' ')}`
                .toLowerCase()
                .includes(search)) &&
            (params.get('pending_my_approval') !== 'true' || item.requires_my_review) &&
            (!params.has('odcs_state') || item.odcs?.workflow_state === params.get('odcs_state')) &&
            (!params.has('status') || item.status === params.get('status')) &&
            (!params.has('use_case_id') ||
              item.use_case.id === Number(params.get('use_case_id'))) &&
            (!params.has('domain_id') ||
              item.data_products.some(
                (product) => product.domain.id === Number(params.get('domain_id')),
              )),
        )
        const field =
          params.get('sort_by') === 'submitted_at'
            ? 'submitted_at'
            : (params.get('sort_by') ?? 'submitted_at')
        const sign = params.get('sort_direction') === 'asc' ? 1 : -1
        items = [...items].sort(
          (a, b) =>
            String(a[field] ?? '').localeCompare(String(b[field] ?? '')) * sign || b.id - a.id,
        )
        const currentPage = Number(params.get('page') ?? 1)
        const pageSize = Number(params.get('page_size') ?? 25)
        body = {
          items: items.slice((currentPage - 1) * pageSize, currentPage * pageSize),
          total: items.length,
          page: currentPage,
          page_size: pageSize,
          total_pages: Math.ceil(items.length / pageSize),
        }
      }
    } else body = []
    await route.fulfill({ json: body })
  })
  return { calls, rows }
}

test('administrator confirms deletion; dialog is responsive, themed and keyboard accessible', async ({
  page,
}) => {
  const { rows } = await setup(page)
  await privateAccessMode(page)
  await page.goto('/#data-use-contracts')
  const trigger = page.getByRole('button', { name: 'Delete DUC-0012', exact: true })
  await trigger.click()
  const dialog = page.getByRole('dialog', { name: 'Delete data use contract', exact: true })
  await expect(dialog).toContainText('Customer Churn Prediction')
  await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeFocused()
  // Both Tab boundaries wrap inside the native dialog until dismissal.
  const close = dialog.getByRole('button', { name: 'Close Delete data use contract' })
  const confirm = dialog.getByRole('button', { name: 'Delete contract', exact: true })
  await page.keyboard.press('Shift+Tab')
  await expect(close).toBeFocused()
  await page.keyboard.press('Shift+Tab')
  await expect(confirm).toBeFocused()
  await page.keyboard.press('Tab')
  await expect(close).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(trigger).toBeFocused()
  // Backdrop dismissal must also restore focus without deleting anything.
  await trigger.click()
  await expect(dialog).toBeVisible()
  await page.mouse.click(2, 2)
  await expect(dialog).toHaveCount(0)
  await expect(trigger).toBeFocused()
  expect(rows).toHaveLength(12)
  const artifactDir = process.env.E2E_ARTIFACT_DIR
  if (artifactDir) await mkdir(artifactDir, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1440, 768, 390]) {
      await page.setViewportSize({ width, height: 1000 })
      await trigger.click()
      await expect(dialog).toBeVisible()
      const bounds = await dialog.boundingBox()
      expect(bounds.x).toBeGreaterThanOrEqual(0)
      expect(bounds.x + bounds.width).toBeLessThanOrEqual(width)
      if (artifactDir)
        await page.screenshot({
          path: `${artifactDir}/duc-delete-${theme}-${width}.png`,
          fullPage: true,
        })
      await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
    }
  }
  await trigger.click()
  await dialog.getByRole('button', { name: 'Delete contract', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  await expect(page.getByRole('link', { name: 'DUC-0012', exact: true })).toHaveCount(0)
  // The deletion receipt remains distinct from the independently announced summary refresh.
  await expect(page.getByRole('status').filter({ hasText: 'DUC-0012 was deleted.' })).toHaveText(
    'DUC-0012 was deleted.',
  )
  await expect(
    page.locator('.duc-stats').getByRole('button', { name: /Total contracts/ }),
  ).toContainText('11')
})

test('failed deletion retains the contract and exposes the API error', async ({ page }) => {
  await setup(page, { deleteError: true })
  await privateAccessMode(page)
  await page.goto('/#data-use-contracts')
  await page.getByRole('button', { name: 'Delete DUC-0012', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Delete data use contract', exact: true })
  await dialog.getByRole('button', { name: 'Delete contract', exact: true }).click()
  await expect(dialog.getByRole('alert')).toHaveText('Referenced contract cannot be deleted.')
  await expect(page.getByRole('link', { name: 'DUC-0012', exact: true })).toHaveCount(1)
})

test('ordinary catalogue readers cannot see contract deletion controls', async ({ page }) => {
  await setup(page, { guest: true })
  await privateAccessMode(page)
  await page.goto('/#data-use-contracts')
  await expect(page.getByRole('table')).toBeVisible()
  await expect(page.getByRole('button', { name: /^Delete DUC-/ })).toHaveCount(0)
})

test('admin navigation, API content, status mapping and responsive visual comparison', async ({
  page,
}) => {
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  page.on('console', (message) => {
    if (message.type() === 'warning' && message.text().includes('[Vue warn]'))
      errors.push(message.text())
  })
  await setup(page)
  await privateAccessMode(page)
  await page.goto('/#requests')
  await page
    .getByRole('group')
    .filter({ has: page.locator('summary') })
    .locator('summary')
    .click()
  await page.getByRole('link', { name: 'Data Use Contracts', exact: true }).click()
  await expect(page).toHaveURL(/#data-use-contracts$/)
  await expect(page.getByRole('heading', { name: 'Data use contracts', exact: true })).toBeVisible()
  await expect(page.getByRole('table')).toBeVisible()
  await expect(page.getByText('Showing 1–10 of 12 contracts')).toBeVisible()
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  await expect(page.getByText('Showing 11–12 of 12 contracts')).toBeVisible()
  await expect(page.locator('tbody tr')).toHaveCount(2)
  await expect(page.getByRole('button', { name: 'Next', exact: true })).toBeDisabled()
  await page.getByRole('button', { name: 'Previous', exact: true }).click()
  await expect(page.getByText('Showing 1–10 of 12 contracts')).toBeVisible()
  await expect(page.locator('.duc-stats')).toContainText('Total contracts')
  for (const status of ['Pending', 'Approved', 'Rejected', 'Implemented']) {
    await expect(page.getByRole('cell', { name: status, exact: true }).first()).toBeVisible()
  }
  await expect(page.getByRole('link', { name: 'DUC-0012', exact: true })).toBeVisible()
  await expect(page.getByRole('columnheader', { name: 'ODCS / approved scope' })).toBeVisible()
  const customerContract = page.getByRole('row').filter({ hasText: 'DUC-0012' })
  await expect(customerContract.locator('.duc-case-description')).toHaveText('Validate source data')
  await expect(customerContract).toContainText('Current R8')
  await expect(customerContract).toContainText('Approved output')
  await customerContract.locator('summary').click()
  await expect(customerContract).toContainText('Jamie Doe')
  await customerContract.locator('summary').click()
  await expect(page.locator('.duc-chips').first()).toContainText('Claims Data')
  await expect(page.locator('tbody time').first()).toHaveAttribute('datetime', /2026-10-/)
  await expect(page.getByRole('link', { name: 'Review', exact: true })).toHaveCount(2)
  const artifactDir = process.env.E2E_ARTIFACT_DIR
  if (artifactDir) await mkdir(artifactDir, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    // Match the mockup viewport alongside the existing responsive captures.
    for (const width of [1639, 1440, 1280, 1024, 768, 390]) {
      await page.setViewportSize({ width, height: width === 1639 ? 960 : 1000 })
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      ).toBeTruthy()
      if (width < 1200) {
        const table = page
          .locator('#duc-results')
          .getByRole('region', { name: 'Data use contracts', exact: true })
        expect(await table.evaluate((el) => el.scrollWidth > el.clientWidth)).toBeTruthy()
      }
      await page.getByRole('heading', { name: 'Data use contracts', exact: true }).click()
      if (artifactDir)
        await page.screenshot({
          path: `${artifactDir}/duc-overview-admin-${theme}-${width}.png`,
          fullPage: true,
          animations: 'disabled',
        })
    }
  }
  const table = page
    .locator('#duc-results')
    .getByRole('region', { name: 'Data use contracts', exact: true })
  await table.focus()
  await page.keyboard.press('ArrowRight')
  await expect.poll(() => table.evaluate((el) => el.scrollLeft)).toBeGreaterThan(0)
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.getByRole('button', { name: 'Request data access', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: 'Request data use contract', exact: true }),
  ).toBeVisible()
  // Request sections keep their actual glyphs and readable layout across desktop and mobile themes.
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: 1000 })
      await expect(
        page.locator('.duc-section-heading:has(#duc-use-case-title) > svg'),
      ).toBeVisible()
      await expect(
        page.locator('.duc-section-heading [data-entity-type="data_product"] svg'),
      ).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      if (artifactDir)
        await page.screenshot({
          path: `${artifactDir}/request-glyphs-${theme}-${width}.png`,
          fullPage: true,
          animations: 'disabled',
        })
    }
  }
  expect(errors).toEqual([])
})

test('server-side search, filters, sorting, pagination and browser history', async ({ page }) => {
  const { calls } = await setup(page, { count: 120 })
  await privateAccessMode(page)
  await page.goto('/#admin/data-use-contracts')
  await expect(page.locator('tbody tr')).toHaveCount(10)
  await page.getByRole('button', { name: 'Next', exact: true }).press('Space')
  await expect(page).toHaveURL(/page=2/)
  await expect
    .poll(() =>
      calls.some(
        (url) =>
          url.pathname.endsWith('/data-use-contracts') && url.searchParams.get('page') === '2',
      ),
    )
    .toBe(true)
  await expect(page.getByRole('button', { name: 'Page 2', exact: true })).toHaveAttribute(
    'aria-current',
    'page',
  )
  await page.getByRole('combobox', { name: 'Status', exact: true }).click()
  await page.getByRole('option', { name: 'Pending', exact: true }).click()
  await expect(page).toHaveURL(/status=proposed$/)
  await expect(page.locator('tbody tr')).toHaveCount(10)
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  await expect(page).toHaveURL(/status=proposed&page=2/)
  await expect(page.getByText('Showing 11–20 of 30 contracts')).toBeVisible()
  await expect(page.locator('tbody tr')).toHaveCount(10)
  await page.getByRole('button', { name: 'Previous', exact: true }).click()
  await expect(page).toHaveURL(/status=proposed$/)
  await page.getByRole('searchbox', { name: 'Search contracts' }).fill('DUC-0120')
  await expect(page.locator('tbody tr')).toHaveCount(1)
  await expect(page.getByRole('link', { name: 'DUC-0120', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Clear filters', exact: true }).click()
  await expect(page).toHaveURL(/#admin\/data-use-contracts$/)
  await page.getByRole('searchbox', { name: 'Search contracts' }).fill('Fraud Detection')
  await expect(page.locator('tbody tr')).toHaveCount(10)
  await page.locator('#duc-domain-trigger').click()
  await page
    .locator('#duc-domain-panel')
    .getByRole('checkbox', { name: 'Insurance', exact: true })
    .click()
  await expect(page).toHaveURL(/domain_id=2/)
  await page.getByRole('button', { name: /Last activity/ }).click()
  await expect(page.getByRole('columnheader', { name: /Last activity/ })).toHaveAttribute(
    'aria-sort',
    'ascending',
  )
  await page.getByRole('button', { name: /Last activity/ }).click()
  await expect(page.getByRole('columnheader', { name: /Last activity/ })).toHaveAttribute(
    'aria-sort',
    'descending',
  )
  await page.goBack()
  await expect(page.getByRole('columnheader', { name: /Last activity/ })).toHaveAttribute(
    'aria-sort',
    'ascending',
  )
  const latest = calls.filter((url) => url.pathname === '/api/data-use-contracts').at(-1)
  expect(latest.searchParams.get('page_size')).toBe('10')
  expect(latest.searchParams.get('domain_id')).toBe('2')
  expect(latest.searchParams.get('search')).toBe('Fraud Detection')
  expect(latest.searchParams.get('sort_by')).toBe('last_activity_at')
  expect(
    await page
      .locator('tbody tr')
      .evaluateAll(
        (rows) => new Set(rows.map((row) => row.cells[0].textContent)).size === rows.length,
      ),
  ).toBeTruthy()
})

test('My requests scopes rows and summary at API boundary and ignores impersonation query', async ({
  page,
}) => {
  const { calls } = await setup(page)
  await privateAccessMode(page)
  await page.goto('/#admin/data-use-contracts')
  // Account requests are reached through the shared profile disclosure.
  await page.locator('.profile-menu summary').click()
  await page.getByRole('link', { name: 'My requests', exact: true }).first().click()
  await expect(page.getByRole('heading', { name: 'My requests', exact: true })).toBeVisible()
  await expect(page.locator('tbody tr')).toHaveCount(4)
  await expect(page.getByRole('columnheader', { name: 'Submitted by' })).toHaveCount(0)
  await expect(page.locator('.duc-stat').first()).toContainText('4')
  const myCalls = calls
    .filter((url) => url.pathname.startsWith('/api/data-use-contracts'))
    .slice(-2)
  expect(myCalls).toHaveLength(2)
  expect(myCalls.every((url) => url.searchParams.get('requested_by_me') === 'true')).toBeTruthy()
  await privateAccessMode(page)
  await page.goto('/#requests?submitted_by_user_id=8&requested_by_me=false')
  await expect(page.locator('tbody tr')).toHaveCount(4)
  const latest = calls.filter((url) => url.pathname === '/api/data-use-contracts').at(-1)
  expect(latest.searchParams.get('requested_by_me')).toBe('true')
  expect(latest.searchParams.has('submitted_by_user_id')).toBeFalsy()
  const artifactDir = process.env.E2E_ARTIFACT_DIR
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    for (const width of [1440, 1280, 1024, 768, 390]) {
      await page.setViewportSize({ width, height: 1000 })
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      ).toBeTruthy()
      if (artifactDir)
        await page.screenshot({
          path: `${artifactDir}/duc-overview-my-requests-${theme}-${width}.png`,
          fullPage: true,
          animations: 'disabled',
        })
    }
  }
  await page.getByRole('button', { name: 'Request data access', exact: true }).click()
  await expect(page).toHaveURL(/#data-use-contracts\/request$/)
})

test('data product chips remain distinct and readable when a contract row is hovered', async ({
  page,
}) => {
  await setup(page)
  await privateAccessMode(page)
  // Both contract listings share product chips, including the additional-products indicator.
  for (const route of ['requests', 'data-use-contracts']) {
    await page.goto(`/#${route}`)
    const row = page.locator('tbody tr').filter({ hasText: 'DUC-0012' })
    const chips = row.locator('.duc-chips .duc-chip')
    await expect(chips).toHaveCount(3)
    await expect(chips.last()).toHaveText('Claims Data')
    for (const theme of ['light', 'dark']) {
      await page.emulateMedia({ colorScheme: theme })
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      for (const width of [1440, 1280, 1024, 768, 390]) {
        await page.setViewportSize({ width, height: 900 })
        // Assigned owner names must remain readable instead of collapsing into letter-by-letter rows.
        await expect
          .poll(() =>
            row
              .locator('.duc-reviewers .user-link > span:last-child')
              .evaluateAll((names) =>
                names.every(
                  (name) =>
                    name.getBoundingClientRect().height <=
                    parseFloat(getComputedStyle(name).lineHeight) * 2,
                ),
              ),
          )
          .toBe(true)
        await page.mouse.move(0, 0)
        const restingBackground = await chips
          .first()
          .evaluate((el) => getComputedStyle(el).backgroundColor)
        await chips.first().hover()
        await expect(chips.first()).not.toHaveCSS('background-color', restingBackground)
        // Check the rendered colors rather than just the presence of a hover selector.
        for (const [chipIndex, chip] of (await chips.all()).entries()) {
          // Each chip has its own hover state, independent of its neighbours.
          await chip.hover()
          await expect(chip).not.toHaveCSS('background-color', restingBackground)
          const colors = await chip.evaluate((el) => {
            const style = getComputedStyle(el)
            const rowStyle = getComputedStyle(el.closest('tr'))
            const luminance = (color) => {
              const rgb = color
                .match(/[\d.]+/g)
                .slice(0, 3)
                .map(Number)
              const linear = rgb.map((value) => {
                const channel = value / 255
                return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4
              })
              return linear[0] * 0.2126 + linear[1] * 0.7152 + linear[2] * 0.0722
            }
            const background = luminance(style.backgroundColor)
            const foreground = luminance(style.color)
            return {
              background: style.backgroundColor,
              rowBackground: rowStyle.backgroundColor,
              contrast:
                (Math.max(background, foreground) + 0.05) /
                (Math.min(background, foreground) + 0.05),
              luminance: background,
              rowLuminance: luminance(rowStyle.backgroundColor),
            }
          })
          expect(colors.background).not.toBe(restingBackground)
          expect(colors.background).not.toBe(colors.rowBackground)
          if (theme === 'light') expect(colors.luminance).toBeLessThan(colors.rowLuminance)
          expect(colors.contrast).toBeGreaterThanOrEqual(4.5)
          // Retain actual hover evidence for the shared product preview chip.
          if (chipIndex === 0 && process.env.E2E_ARTIFACT_DIR)
            await page.screenshot({
              path: `${process.env.E2E_ARTIFACT_DIR}/duc-chip-${route.replaceAll('/', '-')}-${theme}-${width}.png`,
            })
        }
        await page.mouse.move(0, 0)
        await expect(chips.first()).toHaveCSS('background-color', restingBackground)
      }
    }
  }
})

test('empty state, shared catalogue visibility and retryable errors', async ({ page }) => {
  const options = { empty: true, guest: true }
  const { calls } = await setup(page, options)
  await privateAccessMode(page)
  await page.goto('/#requests')
  await expect(
    page.getByRole('heading', { name: 'You have not requested any data use contracts yet' }),
  ).toBeVisible()
  await expect(page.getByRole('table')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Request data access', exact: true })).toHaveCount(
    2,
  )
  await privateAccessMode(page)
  await page.goto('/#admin/data-use-contracts')
  // Signed-in guests can browse the shared catalogue while My requests remains personal.
  await expect(page.getByRole('heading', { name: 'Data use contracts', exact: true })).toBeVisible()
  const catalogueCalls = calls.filter((url) => url.pathname === '/api/data-use-contracts')
  expect(catalogueCalls).toHaveLength(2)
  expect(catalogueCalls.at(-1).searchParams.get('requested_by_me')).not.toBe('true')
  options.empty = false
  options.error = true
  options.summaryError = true
  await privateAccessMode(page)
  await page.goto('/#requests')
  await expect(page.getByRole('alert').filter({ hasText: 'Contracts unavailable.' })).toBeVisible()
  await expect(page.getByRole('alert').filter({ hasText: 'Summary unavailable.' })).toBeVisible()
  options.error = false
  options.summaryError = false
  await page.getByRole('button', { name: 'Retry contracts' }).click()
  await page.getByRole('button', { name: 'Retry summary' }).click()
  await expect(page.locator('tbody tr')).toHaveCount(4)
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('task views, ODCS scope, review links, filters and evidence', async ({ page }) => {
  // Personal queues use server-provided capabilities and retain their URL state through history.
  const { calls } = await setup(page)
  await privateAccessMode(page)
  await page.goto('/#data-use-contracts')
  await expect(page.locator('tbody tr')).toHaveCount(10)
  const artifacts = process.env.E2E_ARTIFACT_DIR
  const capture = async (name) => {
    if (artifacts)
      await page.screenshot({
        path: `${artifacts}/${name}.png`,
        fullPage: true,
        animations: 'disabled',
      })
  }
  const first = page.locator('tbody tr').filter({ hasText: 'DUC-0012' })
  await expect(first).toContainText('R6')
  await expect(first).toContainText('Current R8')
  await expect(first.locator('a', { hasText: 'Review' })).toHaveAttribute(
    'href',
    /section=data-contract&review_product_id=4/,
  )
  await capture('default-overview')
  await first.screenshot({ path: `${artifacts ?? '/tmp'}/review-required-row.png` })
  await page
    .locator('tbody tr')
    .filter({ hasText: 'DUC-0011' })
    .screenshot({ path: `${artifacts ?? '/tmp'}/approved-row.png` })
  await page
    .locator('tbody tr')
    .filter({ hasText: 'DUC-0009' })
    .screenshot({ path: `${artifacts ?? '/tmp'}/implemented-row.png` })
  await page.getByRole('button', { name: 'View my reviews', exact: true }).click()
  await expect(page.getByRole('tab', { name: /My reviews/ })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  await expect(page.locator('tbody tr')).toHaveCount(2)
  expect(
    calls
      .filter((url) => url.pathname === '/api/data-use-contracts')
      .at(-1)
      .searchParams.get('pending_my_approval'),
  ).toBe('true')
  await capture('my-reviews')
  await page.getByRole('tab', { name: /My requests/ }).click()
  await expect(page.locator('tbody tr')).toHaveCount(4)
  await capture('my-requests')
  await page.getByRole('tab', { name: /^Approved/ }).click()
  await expect(page.locator('tbody tr')).toHaveCount(3)
  await expect(page.locator('tbody')).not.toContainText('Implemented')
  await capture('approved')
  await page.getByRole('tab', { name: /All contracts/ }).click()
  await page.getByRole('combobox', { name: 'ODCS state' }).click()
  await page.getByRole('option', { name: 'Under amendment', exact: true }).click()
  await expect(page.locator('tbody tr')).toHaveCount(1)
  await capture('filtered')
  await page.getByRole('searchbox', { name: 'Search contracts' }).fill('no-such-contract')
  await expect(
    page.getByRole('heading', { name: 'No data use contracts match your filters' }),
  ).toBeVisible()
  await capture('empty')
  await page.getByRole('button', { name: 'Clear filters', exact: true }).first().click()
  await expect(page.locator('tbody tr')).toHaveCount(10)
  await page.getByRole('tab', { name: /My reviews/ }).focus()
  await page.keyboard.press('ArrowRight')
  await expect(page.getByRole('tab', { name: /My requests/ })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  await page.goBack()
  await expect(page.getByRole('tab', { name: /All contracts/ })).toHaveAttribute(
    'aria-selected',
    'true',
  )
})

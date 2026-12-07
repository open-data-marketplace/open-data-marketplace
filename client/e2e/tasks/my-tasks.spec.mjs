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
  roles_and_responsibilities: [],
  role: 'guest',
}
const domains = [
  { id: 2, name: 'Customer' },
  { id: 3, name: 'Insurance' },
]
const cases = [
  { id: 42, name: 'Customer Churn Prediction', description: 'Predict customers at risk of churn' },
  { id: 43, name: 'Fraud Detection', description: 'Detect potentially fraudulent claims' },
  { id: 44, name: 'Customer Lifetime Value', description: 'Calculate customer lifetime value' },
  { id: 45, name: 'Regulatory Reporting', description: 'Generate regulatory reports' },
  { id: 46, name: 'Risk Model Validation', description: 'Validate and monitor risk models' },
]
function tasks(count) {
  return Array.from({ length: count }, (_, i) => {
    const days = [2, 4, 6, 8, 12][i % 5]
    const submitted = new Date('2026-10-31T12:00:00Z')
    submitted.setUTCDate(submitted.getUTCDate() - days)
    return {
      approval_id: 90 + i,
      task_type: 'data-use-contract-approval',
      contract_id: i < 2 ? 12 : 12 + i,
      reference: `DUC-${String(i < 2 ? 12 : 12 + i).padStart(4, '0')}`,
      use_case: cases[i % 5],
      data_product: {
        id: 18 + i,
        name: [
          'Customer Master',
          'Claims Data',
          'Policy Data',
          'Policy Data',
          'Customer Interactions',
        ][i % 5],
        icon: ['database', 'files', 'analytics'][i % 3],
        domain: domains[i % 2],
      },
      submitted_by: {
        id: 8 + i,
        display_name: [
          'John de Wit',
          'Laura de Vries',
          'Mark van den Berg',
          'Emma Jansen',
          'Robert de Jong',
        ][i % 5],
      },
      submitted_at: submitted.toISOString(),
      start_date: `2026-11-${String(1 + (i % 20)).padStart(2, '0')}`,
      days_pending: days,
      purpose: 'Improve customer insight and business decisions.',
      justification: 'Use governed data to support this Use Case.',
      approval_status: 'pending',
      ownerId: 7,
    }
  })
}
async function setup(page, options = {}) {
  const calls = []
  const decisions = []
  const rows = options.empty ? [] : tasks(options.count ?? 5)
  rows.push({ ...tasks(1)[0], approval_id: 999, ownerId: 88 })
  rows.push({ ...tasks(1)[0], approval_id: 1000, approval_status: 'approved' })
  rows.push({ ...tasks(1)[0], approval_id: 1001, approval_status: 'rejected' })
  let ownershipPending = options.ownership ?? false
  let approved = 12
  let rejected = 3
  let fail = options.listError ?? false
  await page.route('**/api/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname.replace('/api', '')
    calls.push(url)
    let body
    // Queue selection relies on the account's independent ownership action counts.
    if (path === '/data-issues/summary') {
      body = {
        total: 0,
        by_status: {},
        by_closure_outcome: {},
        blocked: 0,
        overdue: 0,
        unassigned: 0,
        awaiting_verification: 0,
      }
    } else if (path === '/data-products/ownership-tasks/me/summary') {
      body = {
        open: ownershipPending ? 1 : 0,
        completed: options.ownership && !ownershipPending ? 1 : 0,
      }
    } else if (path === '/data-products/ownership-tasks/me') {
      body = {
        items: ownershipPending
          ? [{ id: 18, name: 'Customer Master', domain_name: 'Customer' }]
          : [],
        total: ownershipPending ? 1 : 0,
      }
    } else if (path === '/data-products/18/acknowledge-ownership') {
      if (options.actionDelay)
        await new Promise((resolve) => setTimeout(resolve, options.actionDelay))
      if (options.ownershipStatus) {
        ownershipPending = false
        return route.fulfill({
          status: options.ownershipStatus,
          json: { detail: 'Only the assigned owner can acknowledge ownership' },
        })
      }
      ownershipPending = false
      // Echo the stored motivation so tests can prove it crossed the API boundary.
      const { motivation } = request.postDataJSON()
      body = {
        id: 18,
        ownership_acknowledged: true,
        ownership_acknowledgement_motivation: motivation,
      }
    } else if (
      path === '/authorization/capabilities/batch' &&
      url.searchParams.get('resource_type') === 'data_product'
    ) {
      body = {
        resource_type: 'data_product',
        items: url.searchParams
          .getAll('resource_ids')
          .map(Number)
          .map((id) => ({
            resource_id: id,
            capabilities: { resource_type: 'data_product', contribute: id === 18 },
          })),
      }
    } else if (
      path === '/authorization/capabilities' &&
      url.searchParams.get('resource_type') === 'data_product'
    ) {
      body = {
        resource_type: 'data_product',
        contribute: url.searchParams.get('resource_id') === '18',
      }
    } else if (path === '/auth/session') body = user
    else if (path === '/domains') body = domains
    else if (path === '/use-cases') body = { items: cases, total: cases.length }
    else if (path === '/data-use-contracts') {
      // Personal navigation renders the paginated contract view before opening the task queue.
      body = {
        items: [],
        total: 0,
        page: Number(url.searchParams.get('page') ?? 1),
        page_size: Number(url.searchParams.get('page_size') ?? 5),
        total_pages: 0,
      }
    } else if (path === '/data-use-contracts/summary') {
      body = { total: 0, proposed: 0, approved: 0, rejected: 0, implemented: 0 }
    } else if (path === '/data-use-contracts/reviews/me/summary') {
      if (options.summaryError)
        return route.fulfill({ status: 503, json: { detail: 'Summary unavailable.' } })
      body = {
        pending: rows.filter((row) => row.ownerId === 7 && row.approval_status === 'pending')
          .length,
        approved,
        rejected,
        completed_by_me: approved + rejected,
      }
    } else if (path === '/data-use-contracts/pending-reviews/me') {
      if (options.listDelay) await new Promise((resolve) => setTimeout(resolve, options.listDelay))
      if (fail) return route.fulfill({ status: 503, json: { detail: 'Queue unavailable.' } })
      const params = url.searchParams
      let visible = rows.filter((row) => row.ownerId === 7 && row.approval_status === 'pending')
      const search = params.get('search')?.toLowerCase()
      if (search)
        visible = visible.filter((row) =>
          `${row.reference} ${row.use_case.name} ${row.data_product.name} ${row.submitted_by.display_name}`
            .toLowerCase()
            .includes(search),
        )
      if (params.has('domain_id'))
        visible = visible.filter(
          (row) => row.data_product.domain.id === Number(params.get('domain_id')),
        )
      const field = params.get('sort_by') === 'start_date' ? 'start_date' : 'submitted_at'
      const direction = params.get('sort_direction') === 'desc' ? -1 : 1
      visible.sort(
        (a, b) => a[field].localeCompare(b[field]) * direction || a.approval_id - b.approval_id,
      )
      const current = Number(params.get('page') ?? 1)
      const size = Number(params.get('page_size') ?? 5)
      body = {
        items: visible.slice((current - 1) * size, current * size),
        total: visible.length,
        page: current,
        page_size: size,
        total_pages: Math.ceil(visible.length / size),
      }
    } else if (/\/data-use-contracts\/\d+\/data-products\/\d+\/(approve|reject)$/.test(path)) {
      decisions.push({ path, body: request.postDataJSON() })
      const [, contract, product, action] = path.match(
        /\/data-use-contracts\/(\d+)\/data-products\/(\d+)\/(approve|reject)$/,
      )
      const target = rows.find(
        (row) => row.contract_id === Number(contract) && row.data_product.id === Number(product),
      )
      if (options.actionDelay)
        await new Promise((resolve) => setTimeout(resolve, options.actionDelay))
      if (options.actionStatus === 409) {
        target.approval_status = 'approved'
        return route.fulfill({
          status: 409,
          json: { detail: 'This approval has already been decided.' },
        })
      }
      if (options.actionStatus)
        return route.fulfill({
          status: options.actionStatus,
          json: { detail: 'Only the responsible data product owner can decide' },
        })
      target.approval_status = action === 'approve' ? 'approved' : 'rejected'
      if (action === 'approve') approved++
      else rejected++
      body = { id: Number(contract), status: action === 'approve' ? 'proposed' : 'rejected' }
    } else body = []
    await route.fulfill({ json: body })
  })
  return {
    calls,
    decisions,
    rows,
    recover: () => {
      fail = false
    },
  }
}
const queueCalls = (calls) => calls.filter((url) => url.pathname.endsWith('/pending-reviews/me'))
async function openDecision(page, action = 'Approve') {
  const row = page.locator('tbody tr').filter({ hasText: 'Customer Master' }).first()
  await row.getByRole('button', { name: new RegExp(`^${action} `) }).click()
  return page.getByRole('dialog')
}

test('attention counts have no badge decoration in either selected task type', async ({ page }) => {
  await setup(page, { ownership: true })
  await privateAccessMode(page)
  await page.goto('/#my-tasks')
  // Attention keeps its semantic text color without bringing back a circle or filled badge.
  for (const id of ['task-tab-ownership', 'task-tab-duc']) {
    await page.locator(`#${id}`).click()
    await expect(page.locator(`#${id}`)).toHaveAttribute('aria-selected', 'true')
    const counts = page.locator('.marketplace-page-navigation__count--attention')
    await expect(counts).toHaveCount(2)
    for (const count of await counts.all()) {
      await expect(count).toHaveCSS('border-top-width', '0px')
      await expect(count).toHaveCSS('border-radius', '0px')
      await expect(count).toHaveCSS('background-color', 'rgba(0, 0, 0, 0)')
    }
  }
})

test('navbar replaces My products, preserves My requests and opens My tasks', async ({ page }) => {
  // Both destinations must render successfully, rather than merely updating the URL.
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  page.on('console', (message) => {
    if (message.type() === 'warning' && message.text().includes('[Vue warn]'))
      errors.push(message.text())
  })
  await setup(page)
  await privateAccessMode(page)
  await page.goto('/#requests')
  await expect(
    page.getByRole('heading', { name: 'You have not requested any data use contracts yet.' }),
  ).toBeVisible()
  const nav = page.getByRole('navigation', { name: 'Personal navigation' })
  await expect(nav.locator(':scope > a[title="My products"]')).toHaveCount(0)
  // Account destinations live in the profile disclosure on every viewport.
  await page.locator('.profile-menu summary').click()
  await expect(nav.getByRole('link', { name: 'My requests', exact: true }).first()).toBeVisible()
  await nav.getByRole('link', { name: /^My tasks/ }).click()
  await expect(page).toHaveURL(/#my-tasks$/)
  await expect(page.getByRole('heading', { name: 'My tasks', exact: true })).toBeVisible()
  await expect(page.locator('.profile-panel a[href="#products?mine=true"]')).toHaveText(
    'My data products',
  )
  await page.setViewportSize({ width: 390, height: 1000 })
  await page.locator('.profile-menu summary').click()
  await page.locator('.profile-panel a[href="#requests"]').click()
  await expect(page).toHaveURL(/#requests$/)
  await expect(
    page.getByRole('heading', { name: 'You have not requested any data use contracts yet.' }),
  ).toBeVisible()
  await page.locator('.profile-menu summary').click()
  await page.locator('.profile-panel a[href="#my-tasks"]').click()
  await expect(page).toHaveURL(/#my-tasks$/)
  expect(errors).toEqual([])
})

test('owner-scoped independent tasks, all columns and no user ID at the API boundary', async ({
  page,
}) => {
  const { calls } = await setup(page)
  await privateAccessMode(page)
  await page.goto('/#my-tasks?owner_id=88')
  await page.getByRole('tab', { name: /^Data Use Contract approvals/ }).click()
  await expect(page.locator('tbody tr')).toHaveCount(5)
  for (const column of ['Use case', 'Data product', 'Requested on', 'Needed by', 'Actions'])
    await expect(page.getByRole('columnheader', { name: column, exact: true })).toBeVisible()
  await expect(page.getByRole('link', { name: 'DUC-0012', exact: true })).toHaveCount(2)
  await expect(
    page.getByRole('cell', { name: 'Customer Master Customer', exact: true }),
  ).toBeVisible()
  // Contract identity remains alongside each Use Case after the compact task-table redesign.
  await expect(page.locator('.task-subtitle').first()).toBeVisible()
  expect(queueCalls(calls)).toHaveLength(1)
  expect(queueCalls(calls)[0].searchParams.has('owner_id')).toBe(false)
  expect(queueCalls(calls)[0].searchParams.has('user_id')).toBe(false)
  await expect(page.getByRole('button', { name: /^Approve / })).toHaveCount(5)
  await expect(page.locator('tbody time')).toHaveCount(10)
})

test('approve exact product, optional comment, summary refresh, no reload and duplicate prevention', async ({
  page,
}) => {
  const { decisions } = await setup(page, { actionDelay: 300 })
  await privateAccessMode(page)
  await page.goto('/#my-tasks')
  await page.getByRole('tab', { name: /^Data Use Contract approvals/ }).click()
  const dialog = await openDecision(page)
  await expect(dialog).toContainText('Customer Churn Prediction')
  await expect(dialog).toContainText('Customer Master')
  await expect(dialog).toContainText('Improve customer insight')
  await dialog.getByRole('textbox', { name: 'Comment (optional)' }).fill('Reviewed purpose')
  await dialog.getByRole('button', { name: 'Approve usage', exact: true }).click()
  await expect(dialog.getByRole('button', { name: 'Saving decision...' })).toBeDisabled()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.locator('tbody tr')).toHaveCount(4)
  await expect(page.locator('.task-status-summary strong')).toHaveText(['4', '16', '0'])
  await expect(page.locator('.task-notice')).toContainText('approved')
  expect(decisions).toEqual([
    {
      path: '/data-use-contracts/12/data-products/18/approve',
      body: { approval_comment: 'Reviewed purpose' },
    },
  ])
  await expect(page.getByRole('link', { name: 'DUC-0012', exact: true })).toHaveCount(1)
  await expect(page.getByRole('heading', { name: 'My tasks', exact: true })).toBeFocused()
})

test('reject requires a meaningful reason and refreshes queue and summary', async ({ page }) => {
  const { decisions } = await setup(page)
  await privateAccessMode(page)
  await page.goto('/#my-tasks')
  await page.getByRole('tab', { name: /^Data Use Contract approvals/ }).click()
  const dialog = await openDecision(page, 'Reject')
  const submit = dialog.getByRole('button', { name: 'Reject request', exact: true })
  await expect(submit).toBeDisabled()
  await dialog.getByRole('textbox', { name: 'Rejection reason (required)' }).fill('   ')
  await expect(submit).toBeDisabled()
  await dialog
    .getByRole('textbox', { name: 'Rejection reason (required)' })
    .fill('Purpose is not suitable')
  await submit.click()
  await expect(page.locator('tbody tr')).toHaveCount(4)
  await expect(page.locator('.task-status-summary strong')).toHaveText(['4', '16', '0'])
  await expect(page.locator('.task-notice')).toContainText('rejected')
  expect(decisions).toEqual([
    {
      path: '/data-use-contracts/12/data-products/18/reject',
      body: { approval_comment: 'Purpose is not suitable' },
    },
  ])
})

test('authorization error stays explicit and does not remove the task', async ({ page }) => {
  await setup(page, { actionStatus: 403 })
  await privateAccessMode(page)
  await page.goto('/#my-tasks')
  await page.getByRole('tab', { name: /^Data Use Contract approvals/ }).click()
  const dialog = await openDecision(page)
  await dialog.getByRole('button', { name: 'Approve usage', exact: true }).click()
  await expect(dialog.getByRole('alert')).toContainText('Only the responsible data product owner')
  await expect(dialog.getByRole('alert')).toBeFocused()
  await expect(page.locator('tbody tr')).toHaveCount(5)
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(
    page.getByRole('button', { name: 'Approve Customer Master for DUC-0012', exact: true }),
  ).toBeFocused()
})

test('stale task conflict refreshes without overwriting or presenting success', async ({
  page,
}) => {
  const { calls, decisions } = await setup(page, { actionStatus: 409 })
  await privateAccessMode(page)
  await page.goto('/#my-tasks')
  await page.getByRole('tab', { name: /^Data Use Contract approvals/ }).click()
  const dialog = await openDecision(page)
  await dialog.getByRole('button', { name: 'Approve usage', exact: true }).click()
  await expect(page.locator('.task-notice[role="alert"]')).toContainText(
    'Your decision was not saved',
  )
  await expect(page.locator('tbody tr')).toHaveCount(4)
  expect(queueCalls(calls)).toHaveLength(2)
  expect(decisions).toHaveLength(1)
})

test('server search, domain, sort, pagination and Clear filters reset pagination', async ({
  page,
}) => {
  const { calls } = await setup(page, { count: 12 })
  await privateAccessMode(page)
  await page.goto('/#my-tasks')
  await page.getByRole('tab', { name: /^Data Use Contract approvals/ }).click()
  await expect(page.locator('tbody tr')).toHaveCount(5)
  // The compact table retains the stored request date rather than a derived age column.
  await expect(
    page.locator('.task-table tbody tr').first().locator('time').first(),
  ).toHaveAttribute('datetime', tasks(5).at(-1).submitted_at)
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  await expect(page).toHaveURL(/page=2/)
  await page.getByRole('searchbox', { name: 'Search tasks' }).fill('Policy')
  await expect(page).toHaveURL(/search=Policy/)
  expect(queueCalls(calls).at(-1).searchParams.get('page')).toBe('1')
  await page.getByRole('combobox', { name: 'Domain', exact: true }).click()
  await page.getByRole('radio', { name: 'Insurance', exact: true }).click()
  await expect.poll(() => queueCalls(calls).at(-1).searchParams.get('domain_id')).toBe('3')
  await page.getByRole('combobox', { name: 'Sort tasks' }).click()
  await page.getByRole('option', { name: 'Newest first', exact: true }).click()
  await expect.poll(() => queueCalls(calls).at(-1).searchParams.get('sort_direction')).toBe('desc')
  await page.getByRole('combobox', { name: 'Sort tasks' }).click()
  await page.getByRole('option', { name: 'Needed by', exact: true }).click()
  await expect.poll(() => queueCalls(calls).at(-1).searchParams.get('sort_by')).toBe('start_date')
  await page.getByRole('button', { name: 'Clear filters', exact: true }).click()
  await expect(page).toHaveURL(/#my-tasks$/)
  await expect(page.getByRole('searchbox')).toHaveValue('')
  await expect(page.getByRole('combobox', { name: 'Sort tasks' })).toContainText('Oldest first')
})

test('empty queue is positive, has no synthetic rows and retains history metrics', async ({
  page,
}) => {
  await setup(page, { empty: true })
  await privateAccessMode(page)
  await page.goto('/#my-tasks')
  await page.getByRole('tab', { name: /^Data Use Contract approvals/ }).click()
  await expect(page.getByRole('heading', { name: "You're all caught up" })).toBeVisible()
  await expect(page.locator('tbody tr')).toHaveCount(0)
  await expect(page.locator('.task-status-summary strong')).toHaveText(['0', '15', '0'])
  await expect(page.getByRole('button', { name: /^Approve / })).toHaveCount(0)
})

test('independent API failures are not presented as empty and retry recovers', async ({ page }) => {
  const fixture = await setup(page, { listError: true, summaryError: true })
  await privateAccessMode(page)
  await page.goto('/#my-tasks')
  await page.getByRole('tab', { name: /^Data Use Contract approvals/ }).click()
  await expect(page.getByRole('alert').filter({ hasText: 'Queue unavailable.' })).toBeVisible()
  await expect(page.getByRole('alert').filter({ hasText: 'Summary unavailable.' })).toBeVisible()
  await expect(page.getByRole('heading', { name: "You're all caught up" })).toHaveCount(0)
  fixture.recover()
  await page.getByRole('button', { name: 'Retry tasks', exact: true }).click()
  await expect(page.locator('tbody tr')).toHaveCount(5)
})

test('responsive light/dark visual comparison and keyboard modal/scroll behavior', async ({
  page,
}) => {
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await setup(page)
  await privateAccessMode(page)
  await page.goto('/#my-tasks')
  await page.getByRole('tab', { name: /^Data Use Contract approvals/ }).click()
  await expect(page.locator('tbody tr')).toHaveCount(5)
  const artifactDir = process.env.E2E_ARTIFACT_DIR
  if (artifactDir) await mkdir(artifactDir, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    for (const width of [1536, 1440, 1024, 390]) {
      await page.setViewportSize({ width, height: width === 1536 ? 1024 : 1000 })
      // Responsive navigation measures its new width before the page settles.
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
        .toBe(true)
      await page.getByRole('heading', { name: 'My tasks', exact: true }).click()
      if (artifactDir)
        await page.screenshot({
          path: `${artifactDir}/my-tasks-${theme}-${width}.png`,
          fullPage: true,
          animations: 'disabled',
        })
    }
  }
  const table = page.getByRole('region', { name: 'Pending approval tasks', exact: true })
  await table.focus()
  await page.keyboard.press('ArrowRight')
  await expect.poll(() => table.evaluate((el) => el.scrollLeft)).toBeGreaterThan(0)
  await page.setViewportSize({ width: 1440, height: 1000 })
  const dialog = await openDecision(page)
  await expect(dialog.getByRole('heading', { name: 'Approve data usage?' })).toBeFocused()
  await dialog.getByRole('button', { name: 'Cancel' }).focus()
  await page.keyboard.press('Shift+Tab')
  await expect(dialog.getByRole('textbox')).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(
    page.getByRole('button', { name: 'Approve Customer Master for DUC-0012', exact: true }),
  ).toBeFocused()
  expect(errors).toEqual([])
})

test('task hero remains aligned through loading, empty and error states', async ({ page }) => {
  test.setTimeout(120000)
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [390, 1440]) {
      await page.setViewportSize({ width, height: 900 })
      for (const state of ['loading', 'empty', 'error']) {
        await setup(page, {
          listDelay: state === 'loading' ? 2000 : 0,
          empty: state === 'empty',
          listError: state === 'error',
        })
        await privateAccessMode(page)
        await page.goto(`/?task-state=${theme}-${width}-${state}#my-tasks`)
        await page.getByRole('tab', { name: /^Data Use Contract approvals/ }).click()
        const content =
          state === 'loading'
            ? page.getByText('Loading your tasks...', { exact: true })
            : state === 'empty'
              ? page.getByRole('heading', { name: "You're all caught up" })
              : page.getByRole('alert').filter({ hasText: 'Queue unavailable.' })
        await expect(content).toBeVisible()
        await expect(page.locator('.app-breadcrumb--overlay')).toHaveCount(1)
        await expect(page.locator('.entity-hero-icon')).toHaveAttribute(
          'data-entity-icon',
          'scroll-text',
        )
        await expect(page.locator('#my-tasks-title')).toBeVisible()
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
          true,
        )
        if (process.env.E2E_ARTIFACT_DIR)
          await page.screenshot({
            path: `${process.env.E2E_ARTIFACT_DIR}/tasks-${state}-${theme}-${width}.png`,
            fullPage: true,
          })
        if (state === 'loading') await expect(page.locator('tbody tr')).toHaveCount(5)
      }
    }
  }
})

test('ownership acknowledgment overview and acceptance across themes and viewports', async ({
  page,
}) => {
  // Representative API data makes the required approval step visible in the running Vue application.
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await setup(page, { ownership: true, actionDelay: 400 })
  await privateAccessMode(page)
  await page.goto('/#discover')
  await page.locator('.profile-menu summary').click()
  await page
    .getByRole('navigation', { name: 'Personal navigation' })
    .getByRole('link', { name: /^My tasks/ })
    .click()
  const section = page.getByRole('region', {
    name: 'Ownership acknowledgements',
    exact: true,
  })
  const acknowledge = page.getByRole('button', { name: 'Acknowledge ownership of Customer Master' })
  await expect(section).toContainText('Acknowledge ownership to confirm your responsibility')
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1536, 1024, 768, 390]) {
      await page.setViewportSize({ width, height: 1024 })
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      // Responsive navigation measures its new width before the page settles.
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
        .toBe(true)
      await acknowledge.hover()
      await acknowledge.focus()
      await expect(acknowledge).toBeFocused()
      await page.getByRole('heading', { name: 'My tasks', exact: true }).click()
      await section.evaluate((element) => {
        element.scrollLeft = 0
      })
      await page.screenshot({
        path: test.info().outputPath(`ownership-${theme}-${width}.png`),
        fullPage: true,
        animations: 'disabled',
      })
      if (theme === 'light' && width === 1536)
        // Test runs retain their own evidence rather than overwriting the published design reference.
        await page.screenshot({
          path: test.info().outputPath('my-tasks-ownership.png'),
          fullPage: true,
          animations: 'disabled',
        })
    }
  }
  // Narrow tables scroll within their own region and remain keyboard accessible.
  await section.focus()
  await page.keyboard.press('ArrowRight')
  await acknowledge.click()
  // Acknowledging asks for the owner's motivation before anything is saved.
  const dialog = page.getByRole('dialog', { name: 'Acknowledge ownership?' })
  await dialog.getByLabel('Motivation').fill('I maintain the customer pipelines.')
  await dialog.getByRole('button', { name: 'Acknowledge', exact: true }).click()
  await expect(acknowledge).toBeDisabled()
  await expect(
    page.getByRole('status').filter({ hasText: 'Ownership acknowledged.' }),
  ).toBeVisible()
  await expect(acknowledge).toHaveCount(0)
  await expect(
    page.getByText('There are no ownership acknowledgements waiting for your action.'),
  ).toBeVisible()
  expect(errors).toEqual([])
})

test('ownership reassignment refreshes a stale request with clear feedback', async ({ page }) => {
  // An old queue cannot accept responsibility on behalf of a newly assigned person.
  await setup(page, { ownership: true, ownershipStatus: 403 })
  await privateAccessMode(page)
  await page.goto('/#my-tasks')
  await page.getByRole('button', { name: 'Acknowledge ownership of Customer Master' }).click()
  const dialog = page.getByRole('dialog', { name: 'Acknowledge ownership?' })
  await dialog.getByLabel('Motivation').fill('I own this data.')
  await dialog.getByRole('button', { name: 'Acknowledge', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  await expect(page.getByRole('alert')).toContainText('Only the assigned owner')
  await expect(
    page.getByRole('button', { name: 'Acknowledge ownership of Customer Master' }),
  ).toHaveCount(0)
})

test('ownership motivation dialog requires a motivation across themes and viewports', async ({
  page,
}) => {
  // The owner explains their acceptance in a small modal; cancelling leaves the request pending.
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await setup(page, { ownership: true, actionDelay: 400 })
  await privateAccessMode(page)
  await page.goto('/#my-tasks')
  const acknowledge = page.getByRole('button', { name: 'Acknowledge ownership of Customer Master' })
  const dialog = page.getByRole('dialog', { name: 'Acknowledge ownership?' })
  await acknowledge.click()
  await expect(dialog).toBeVisible()
  await expect(dialog.getByLabel('Motivation')).toBeFocused()
  const submit = dialog.getByRole('button', { name: 'Acknowledge', exact: true })
  await expect(submit).toBeDisabled()
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(acknowledge).toBeFocused()
  await acknowledge.click()
  await dialog.getByLabel('Motivation').fill('   ')
  await expect(submit).toBeDisabled()
  await dialog.getByLabel('Motivation').fill('I maintain the customer pipelines.')
  await expect(submit).toBeEnabled()
  await mkdir('test-results', { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1536, 768, 390]) {
      await page.setViewportSize({ width, height: 900 })
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      const box = await dialog.boundingBox()
      expect(box && box.x >= 0 && box.x + box.width <= width).toBeTruthy()
      await page.screenshot({
        path: test.info().outputPath(`ownership-motivation-${theme}-${width}.png`),
        animations: 'disabled',
      })
    }
  }
  const saved = page.waitForRequest('**/api/data-products/18/acknowledge-ownership')
  await submit.click()
  await expect(dialog.getByRole('button', { name: 'Acknowledging...' })).toBeDisabled()
  expect((await saved).postDataJSON()).toEqual({ motivation: 'I maintain the customer pipelines.' })
  await expect(dialog).toHaveCount(0)
  await expect(
    page.getByRole('status').filter({ hasText: 'Ownership acknowledged.' }),
  ).toBeVisible()
  expect(errors).toEqual([])
})

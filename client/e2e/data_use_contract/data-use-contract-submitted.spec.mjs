import { requestScopeFixture } from '../fixtures/duc-request-scope.mjs'
import { privateAccessMode } from '../fixtures/browser.mjs'
import { dataProductPage } from '../fixtures/data-products.mjs'
import { mkdir } from 'node:fs/promises'
import { test, expect } from '@playwright/test'

const user = {
  id: 1,
  username: 'viewer',
  firstname: 'Alex',
  lastname: 'Viewer',
  email: 'viewer@example.test',
  role: 'guest',
  domain_id: null,
  roles_and_responsibilities: [],
}
const requester = {
  ...user,
  id: 7,
  username: 'requester',
  firstname: 'Robin',
  lastname: 'Requester',
}
const owner = { ...user, id: 2, firstname: 'Morgan', lastname: 'Owner' }
const domain = {
  id: 1,
  name: 'Customer',
  description: 'Customer data',
  functional_owner_id: 1,
  icon: 'users',
  parent_domain_id: null,
}
const useCase = {
  id: 12,
  name: 'Customer Churn Prediction',
  description: 'Predict customers at risk of churn to enable proactive retention actions.',
  business_objective: 'Improve retention',
  domain_id: 1,
  use_case_owner_id: 7,
  type: 'offensive',
  status: 'active',
  created_at: '2026-01-01T00:00:00',
  updated_at: '2026-01-01T00:00:00',
}
const products = ['Customer Master', 'Policy Data', 'Claims Data'].map((name, index) => ({
  id: index + 4,
  name,
  definition: [
    'Master data for customer information and customer relationships.',
    'Policy and contract details for retention analysis.',
    'Claims information and history.',
  ][index],
  domain_id: 1,
  data_product_owner_id: 99,
  type: 'subject-oriented',
  update_frequency: 'daily',
  certification_status: false,
  status: 'published',
  icon: 'database',
  last_updated: '2026-01-01T00:00:00',
}))

function contract(states = ['approved', 'pending', 'rejected'], status = 'rejected') {
  return {
    id: 42,
    status,
    use_case_id: useCase.id,
    use_case: useCase,
    use_case_activity: {
      id: 51,
      name: 'Validate source data',
      description: 'Check published inputs',
    },
    purpose:
      'Use customer, policy and claims data to predict churn and support proactive retention actions.',
    justification:
      'These Data Products provide a consistent customer view and the policy and claims context needed to identify retention opportunities. '.repeat(
        5,
      ),
    start_date: '2026-10-20',
    end_date: null,
    requested_by: requester,
    requested_by_user_id: requester.id,
    created_at: '2026-10-16T09:12:00',
    updated_at: '2026-10-17T10:30:00',
    approval_summary: {
      total: states.length,
      approved: states.filter((s) => s === 'approved').length,
      pending: states.filter((s) => s === 'pending').length,
      rejected: states.filter((s) => s === 'rejected').length,
    },
    data_products: states.map((state, index) => ({
      id: index + 1,
      data_use_contract_id: 42,
      data_product_id: products[index].id,
      data_product: products[index],
      domain,
      data_product_owner_id: index < 2 ? 2 : 3,
      data_product_owner: index < 2 ? owner : { ...owner, id: 3, firstname: 'Taylor' },
      approval_status: state,
      approval_comment:
        state === 'approved'
          ? 'Approved for the stated retention purpose.'
          : state === 'rejected'
            ? 'The proposed purpose does not meet the permitted claims usage.'
            : null,
      approved_or_rejected_at: state === 'pending' ? null : '2026-10-17T10:30:00',
      created_at: '2026-10-16T09:12:00',
      updated_at: '2026-10-17T10:30:00',
    })),
  }
}

async function setup(page, options = {}) {
  const requests = { posts: [], details: 0, deploymentViews: 0 }
  let saved = options.saved ?? contract()
  await page.route('**/api/**', async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname.replace('/api', '')
    let body
    if (path === '/auth/session') body = options.currentUser ?? user
    else if (path === '/domains') body = [domain]
    else if (path === '/domains/1') body = domain
    else if (path === '/users') body = [user, requester, owner]
    else if (path === '/data-products/discovery')
      body = dataProductPage(products, new URL(route.request().url()))
    else if (/^\/data-products\/\d+$/.test(path))
      body = products.find((item) => item.id === Number(path.split('/').at(-1)))
    else if (/\/assets$/.test(path)) body = { items: [], total: 0 }
    else if (path === '/use-cases') body = { items: [useCase], total: 1 }
    else if (path === '/use-cases/12')
      body = { ...useCase, owner: requester, domain, business_terms: [] }
    else if (path === '/use-cases/12/activities') body = [saved.use_case_activity]
    else if (path === '/use-cases/12/contract-data-products') body = { items: [], total: 0 }
    else if (path === '/data-use-contracts/request-scope')
      body = requestScopeFixture(request.postDataJSON().data_product_ids)
    else if (path === '/data-use-contracts' && request.method() === 'POST') {
      requests.posts.push(request.postDataJSON())
      saved = contract(['pending', 'pending', 'pending'], 'proposed')
      // Deliberately differ from the form/auth state to verify canonical rendering.
      saved.purpose = 'Canonical persisted purpose for retention analysis.'
      await new Promise((resolve) => setTimeout(resolve, 150))
      body = { id: 42 }
    } else if (path === '/data-use-contracts/42/deployment/retry' && request.method() === 'POST') {
      saved = { ...saved, deployment_state: 'queued', deployment_error: null }
      return route.fulfill({ status: 204 })
    } else if (path === '/data-use-contracts/42/deployment/views') {
      requests.deploymentViews++
      if (options.failFirstInventory && requests.deploymentViews === 1)
        return route.fulfill({ status: 503, json: { detail: 'Inventory unavailable.' } })
      body = options.deployedViews ?? null
    } else if (path === '/data-use-contracts/42') {
      requests.details++
      if (options.inaccessible)
        return route.fulfill({ status: 404, json: { detail: 'Data use contract not found.' } })
      if (options.failFirstDetail && requests.details === 1)
        return route.fulfill({
          status: 503,
          json: { detail: 'Detail service temporarily unavailable.' },
        })
      body = saved
    } else if (path === '/data-use-contracts')
      body = { items: [], total: 0, page: 1, page_size: 10, total_pages: 0 }
    else if (path === '/data-use-contracts/summary')
      body = {
        total: 0,
        proposed: 0,
        approved: 0,
        rejected: 0,
        implemented: 0,
        newly_requested: 0,
        rejected_last_30_days: 0,
      }
    else body = []
    await route.fulfill({ json: body })
  })
  return requests
}

// Contract section URLs share the application dispatcher without leaving the saved resource.
for (const viewport of [
  { width: 1440, height: 900 },
  { width: 1920, height: 1080 },
  { width: 2560, height: 1440 },
]) {
  test(`Contract section navigation preserves identity, history and direct loading at ${viewport.width}`, async ({
    page,
  }) => {
    await page.setViewportSize(viewport)
    const requests = await setup(page, { currentUser: { ...user, role: 'admin' } })
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    page.on('console', (message) => {
      if (message.type() === 'error' || message.text().includes('[Vue warn]'))
        errors.push(message.text())
    })
    await privateAccessMode(page)
    await page.goto('/#data-use-contracts/42')
    const nav = page.getByRole('navigation', { name: 'Data use contract sections' })
    const overview = nav.getByRole('link', { name: 'Overview', exact: true })
    // Approvals remain reachable from Overview without a duplicate product tab.
    await expect(nav.getByRole('link')).toHaveText(['Overview', 'Revisions'])
    const products = page.getByRole('button', { name: 'Manage approvals', exact: true }).first()
    await expect(overview).toHaveAttribute('href', '#data-use-contracts/42?section=overview')
    await products.focus()
    await products.press('Enter')
    await expect(page).toHaveURL(/#data-use-contracts\/42\?section=data-products$/)
    await expect(overview).toHaveAttribute('aria-current', 'location')
    await expect(page.locator('#detail-products-title')).toBeFocused()
    await overview.click()
    await expect(page).toHaveURL(/#data-use-contracts\/42\?section=overview$/)
    await expect(page.locator('#overview')).toBeFocused()
    await page.goBack()
    await expect(overview).toHaveAttribute('aria-current', 'location')
    await expect(page.locator('#detail-products-title')).toBeFocused()
    await page.goForward()
    await expect(overview).toHaveAttribute('aria-current', 'location')
    await expect(page.locator('#overview')).toBeFocused()
    expect(requests.details).toBe(1)
    await products.click()
    await page.reload()
    await expect(overview).toHaveAttribute('aria-current', 'location')
    await expect(page.locator('body')).toBeFocused()
    await expect(page.locator('#main-content h1')).toHaveText('DUC-0042')
    expect(requests.posts).toEqual([])
    expect(errors).toEqual([])
  })
}

async function submit(page) {
  await privateAccessMode(page)
  await page.goto('/#data-use-contracts/request?useCaseId=12')
  await page.getByRole('combobox', { name: 'Use Case Activity' }).click()
  await page.getByRole('option', { name: /Validate source data/ }).click()
  for (const product of products)
    await page.getByLabel(`Select ${product.name}`, { exact: true }).check()
  await page.getByRole('textbox', { name: 'Purpose', exact: true }).fill('Unsaved form purpose')
  await page
    .getByRole('textbox', { name: 'Justification', exact: true })
    .fill('Use these products to understand customer retention.')
  await page.getByLabel('Planned start date').fill('2026-10-20')
  await page.getByRole('button', { name: 'Continue request', exact: true }).click()
  await page.getByRole('button', { name: 'Submit request for approval', exact: true }).click()
}

for (const restored of [false, true]) {
  test(`submitted contract tabs open canonical details ${restored ? 'after refresh' : 'immediately'}`, async ({
    page,
  }) => {
    const requests = await setup(page)
    await submit(page)
    await expect(page.getByRole('heading', { level: 1, name: 'DUC-0042' })).toBeVisible()
    if (restored) await page.reload()
    const nav = page.getByRole('navigation', { name: 'Data use contract sections' })
    for (const [label, section] of [
      ['Revisions', 'revisions'],
      ['Overview', 'overview'],
    ]) {
      await nav.getByRole('link', { name: label, exact: true }).click()
      await expect(page).toHaveURL(new RegExp(`#data-use-contracts/42\\?section=${section}$`))
      await expect(nav.getByRole('link', { name: label, exact: true })).toHaveAttribute(
        'aria-current',
        'location',
      )
      await expect(page.getByRole('heading', { level: 1, name: 'DUC-0042' })).toBeVisible()
    }
    await page.goBack()
    await expect(nav.getByRole('link', { name: 'Revisions', exact: true })).toHaveAttribute(
      'aria-current',
      'location',
    )
    await page.reload()
    await expect(nav.getByRole('link', { name: 'Revisions', exact: true })).toHaveAttribute(
      'aria-current',
      'location',
    )
    expect(requests.posts).toHaveLength(1)
  })
}

test('creates once, reads canonical persisted data and safely restores details on refresh', async ({
  page,
}) => {
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  const requests = await setup(page)
  await submit(page)
  await expect(page.getByRole('heading', { level: 1, name: 'DUC-0042' })).toBeVisible()
  await expect(
    page.getByRole('status').filter({ hasText: 'Request submitted successfully' }),
  ).toBeVisible()
  await expect(page).toHaveURL(/request\?contractId=42$/)
  await expect(page.locator('.detail-summary')).toContainText('Validate source data')
  await expect(page.locator('.detail-summary')).toContainText('Robin Requester')
  await expect(page.locator('.marketplace-page-frame__hero')).not.toContainText('Alex Viewer')
  await expect(page.locator('#detail-purpose')).toHaveText(
    'Canonical persisted purpose for retention analysis.',
  )
  await expect(
    page.getByRole('progressbar', { name: 'Data Product approval progress' }),
  ).toHaveAttribute('value', '0')
  await expect(
    page.getByRole('progressbar', { name: 'Data Product approval progress' }),
  ).toHaveAttribute('max', '3')
  await expect(page.locator('.detail-product-row')).toHaveCount(3)
  await expect(page.locator('.detail-product-row').first()).toContainText('Morgan Owner')
  await expect(page.getByRole('button', { name: /Approve|Reject|Submit request/i })).toHaveCount(0)
  await page.reload()
  await expect(page.getByRole('heading', { level: 1, name: 'DUC-0042' })).toBeVisible()
  expect(requests.posts).toHaveLength(1)
  expect(requests.details).toBe(2)
  expect(requests.posts[0].data_product_ids).toEqual([4, 5, 6])
  expect(errors).toEqual([])
})

test('retains successful submission on GET failure, retry and reload without another POST', async ({
  page,
}) => {
  const requests = await setup(page, { failFirstDetail: true })
  await submit(page)
  await expect(page.locator('.detail-recovery h1')).toContainText('DUC-0042')
  await expect(page.getByRole('alert')).toContainText('Detail service temporarily unavailable')
  await expect(
    page.getByRole('status').filter({ hasText: 'DUC-0042 has been saved' }),
  ).toBeVisible()
  await expect(page.getByRole('link', { name: 'Back to contracts' })).toHaveAttribute(
    'href',
    '#data-use-contracts',
  )
  await page.getByRole('button', { name: 'Retry details' }).click()
  await expect(page.getByRole('heading', { level: 1, name: 'DUC-0042' })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('heading', { level: 1, name: 'DUC-0042' })).toBeVisible()
  expect(requests.posts).toHaveLength(1)
  expect(requests.details).toBe(3)
})

test('shows all decisions and snapshot owners, expands long text by keyboard and follows real navigation', async ({
  page,
}) => {
  await setup(page)
  await privateAccessMode(page)
  await page.goto('/#data-use-contracts/request?contractId=42')
  await expect(
    page.getByRole('progressbar', { name: 'Data Product approval progress' }),
  ).toHaveAttribute('value', '1')
  await expect(
    page.getByRole('progressbar', { name: 'Data Product approval progress' }),
  ).toHaveAttribute('max', '3')
  // Decision details are available on demand, including for readers without review permission.
  const decisions = page.getByRole('button', { name: /^Approval details for/ })
  for (const [index, text] of [
    [0, 'Approved for the stated retention purpose.'],
    [1, 'Awaiting review'],
    [2, 'The proposed purpose does not meet the permitted claims usage.'],
  ]) {
    const trigger = decisions.nth(index)
    await trigger.focus()
    await trigger.press('Enter')
    await expect(trigger).toHaveAttribute('aria-expanded', 'true')
    const panel = page.locator('#' + (await trigger.getAttribute('aria-controls')))
    await expect(panel).toBeVisible()
    await expect(panel).toContainText(text)
    await trigger.press('Enter')
    await expect(panel).toBeHidden()
  }
  await expect(page.locator('.detail-product-row').nth(2)).toContainText('Taylor Owner')
  await expect(page.locator('tbody time')).toHaveCount(2)
  await expect(page.locator('.detail-summary')).toContainText('From')
  const expand = page.getByRole('button', { name: 'Show more justification' })
  await expand.focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('button', { name: 'Show less justification' })).toHaveAttribute(
    'aria-expanded',
    'true',
  )
  await page.keyboard.press('Space')
  await expect(expand).toHaveAttribute('aria-expanded', 'false')
  await page.getByRole('link', { name: useCase.name, exact: true }).click()
  await expect(page).toHaveURL(/#use-cases\/12$/)
  await page.goBack()
  await page.getByRole('link', { name: 'Customer Master', exact: true }).click()
  await expect(page).toHaveURL(/#products\/4$/)
  await page.goBack()
  // Contract detail returns to the shared catalogue for every signed-in reader.
  await page.getByRole('link', { name: 'Back to all data use contracts', exact: true }).click()
  await expect(page).toHaveURL(/#data-use-contracts$/)
  await page.goBack()
  await page
    .getByRole('navigation', { name: 'Breadcrumb', exact: true })
    .getByRole('link', { name: 'Home', exact: true })
    .click()
  await expect(page).toHaveURL(/#discover$/)
})

for (const [status, states, approved] of [
  ['proposed', ['approved', 'pending', 'approved'], 2],
  ['approved', ['approved', 'approved', 'approved'], 3],
  ['implemented', ['approved', 'approved', 'approved'], 3],
]) {
  test(`displays canonical ${status} status, real counts and a complete date range`, async ({
    page,
  }) => {
    const saved = { ...contract(states, status), end_date: '2027-10-20' }
    await setup(page, { saved })
    await privateAccessMode(page)
    await page.goto('/#data-use-contracts/request?contractId=42')
    await expect(page.locator('.marketplace-page-frame__hero')).toContainText(
      status[0].toUpperCase() + status.slice(1),
    )
    await expect(
      page.getByRole('progressbar', { name: 'Data Product approval progress' }),
    ).toHaveAttribute('value', String(approved))
    await expect(
      page.getByRole('progressbar', { name: 'Data Product approval progress' }),
    ).toHaveAttribute('max', '3')
    await expect(page.locator('.detail-summary')).toContainText('2027')
    await expect(page.locator('.detail-summary')).not.toContainText('From')
    await expect(page.getByRole('button', { name: /Approve|Reject/i })).toHaveCount(0)
  })
}

test('restored inaccessible ID is a read failure, never a false success or create form', async ({
  page,
}) => {
  const requests = await setup(page, { inaccessible: true })
  await privateAccessMode(page)
  await page.goto('/#data-use-contracts/request?contractId=42')
  await expect(
    page.getByRole('heading', { name: 'Data use contract DUC-0042', exact: true }),
  ).toBeVisible()
  await expect(page.getByRole('alert')).toContainText('not found')
  await expect(page.getByText('Request submitted successfully', { exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Submit request' })).toHaveCount(0)
  expect(requests.posts).toHaveLength(0)
})

test('contract notices leave a small gap before the following content across themes and viewports', async ({
  page,
}) => {
  await setup(page, {
    currentUser: { ...user, role: 'admin' },
    saved: contract(['pending', 'pending', 'pending'], 'proposed'),
  })
  await privateAccessMode(page)
  await page.goto('/#data-use-contracts/request?contractId=42')
  await page
    .getByRole('button', {
      name: 'Pending approval for Policy Data; approve as administrator',
      exact: true,
    })
    .click()
  await page.locator('#detail-approval-reason').fill('Governance review completed')
  await page.getByRole('button', { name: 'Approve usage', exact: true }).click()
  const notice = page.locator('.detail-notice[role="status"]')
  await expect(notice).toBeVisible()
  const artifactDir = process.env.E2E_ARTIFACT_DIR
  if (artifactDir) await mkdir(artifactDir, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1440, 768, 390]) {
      await page.setViewportSize({ width, height: 900 })
      await expect(notice).toHaveCSS('margin-bottom', '8px')
      const gap = await notice.evaluate((element) => {
        const next = [...element.parentElement.children].find(
          (sibling) =>
            sibling.compareDocumentPosition(element) & Node.DOCUMENT_POSITION_PRECEDING &&
            sibling.getBoundingClientRect().height > 0,
        )
        return next.getBoundingClientRect().top - element.getBoundingClientRect().bottom
      })
      expect(gap).toBeGreaterThanOrEqual(8)
      await notice.scrollIntoViewIfNeeded()
      if (artifactDir)
        await page.screenshot({
          path: `${artifactDir}/contract-notice-${theme}-${width}.png`,
          animations: 'disabled',
        })
    }
  }
})

test('administrator approval has a Settings-style header close action across themes and viewports', async ({
  page,
}) => {
  const requests = await setup(page, { currentUser: { ...user, role: 'admin' } })
  await privateAccessMode(page)
  await page.goto('/#data-use-contracts/42')
  const pending = page.getByRole('button', {
    name: 'Pending approval for Policy Data; approve as administrator',
    exact: true,
  })
  const dialog = page.getByRole('dialog', { name: 'Approve data product usage?' })
  const close = dialog.getByRole('button', { name: 'Close approval dialog', exact: true })
  const artifactDir = process.env.E2E_ARTIFACT_DIR
  if (artifactDir) await mkdir(artifactDir, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1440, 768, 390]) {
      await page.setViewportSize({ width, height: 900 })
      await pending.click()
      await expect(dialog).toBeVisible()
      await expect(close).toBeInViewport()
      const header = await dialog.locator('header').boundingBox()
      const button = await close.boundingBox()
      expect(button.width).toBe(44)
      expect(button.height).toBe(44)
      expect(button.x + button.width).toBeCloseTo(header.x + header.width, 0)
      expect(button.y).toBeCloseTo(header.y, 0)
      await close.hover()
      await close.focus()
      await expect(close).toBeFocused()
      if (artifactDir)
        await page.screenshot({
          path: `${artifactDir}/approval-close-${theme}-${width}.png`,
          animations: 'disabled',
        })
      await page.keyboard.press('Enter')
      await expect(dialog).toHaveCount(0)
      await pending.click()
      await page.keyboard.press('Escape')
      await expect(dialog).toHaveCount(0)
    }
  }
  expect(requests.posts).toHaveLength(0)
})

test('scrolling approval content stays inside all four rounded dialog corners', async ({
  page,
}) => {
  await setup(page, { currentUser: { ...user, role: 'admin' } })
  await privateAccessMode(page)
  await page.goto('/#data-use-contracts/42')
  // Show classic scrollbar tracks even when the validation browser defaults to overlay scrollbars.
  await page.addStyleTag({
    content:
      '.detail-approval-dialog ::-webkit-scrollbar, .detail-approval-dialog::-webkit-scrollbar { width: 14px; }',
  })
  const pending = page.getByRole('button', {
    name: 'Pending approval for Policy Data; approve as administrator',
    exact: true,
  })
  const dialog = page.getByRole('dialog', { name: 'Approve data product usage?' })
  const form = dialog.locator('form')
  const artifactDir = process.env.E2E_ARTIFACT_DIR
  if (artifactDir) await mkdir(artifactDir, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const viewport of [
      { width: 1440, height: 520 },
      { width: 390, height: 900 },
    ]) {
      await page.setViewportSize(viewport)
      await pending.click()
      await expect(dialog).toHaveCSS('overflow', 'hidden')
      await expect(form).toHaveCSS('overflow-y', 'auto')
      expect(await form.evaluate((element) => element.scrollHeight > element.clientHeight)).toBe(
        true,
      )
      expect(
        await dialog.evaluate((element) => {
          const style = getComputedStyle(element)
          return [
            style.borderTopLeftRadius,
            style.borderTopRightRadius,
            style.borderBottomLeftRadius,
            style.borderBottomRightRadius,
          ].every((radius) => Number.parseFloat(radius) > 0)
        }),
      ).toBe(true)
      if (artifactDir)
        await page.screenshot({
          path: `${artifactDir}/approval-rounded-${theme}-${viewport.width}-top.png`,
        })
      await form.evaluate((element) => {
        element.scrollTop = element.scrollHeight
      })
      await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeInViewport()
      if (artifactDir)
        await page.screenshot({
          path: `${artifactDir}/approval-rounded-${theme}-${viewport.width}-bottom.png`,
        })
      await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
      await expect(dialog).toHaveCount(0)
    }
  }
})

test('responsive light and dark confirmation keeps decisions readable and table overflow contained', async ({
  page,
}, testInfo) => {
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await setup(page)
  await privateAccessMode(page)
  await page.goto('/#data-use-contracts/request?contractId=42')
  const hero = page.locator('.marketplace-page-frame__hero')
  const breadcrumb = hero.getByRole('navigation', { name: 'Breadcrumb' })
  const title = hero.getByRole('heading', { level: 1, name: 'DUC-0042' })
  const description = hero.getByText('Access to data products for Validate source data.')
  const icon = hero.locator('.entity-hero-icon')
  const summary = page.getByRole('region', { name: 'Contract summary' })
  const requesterLink = summary.getByRole('link', { name: "View Robin Requester's profile" })
  const requesterName = requesterLink.getByText('Robin Requester')
  const submittedDate = summary.locator('time').first()
  await expect(requesterLink).toHaveAttribute('href', '#users/7')
  await expect(requesterName).toHaveCSS(
    'font-size',
    await submittedDate.evaluate((element) => getComputedStyle(element).fontSize),
  )
  await expect(requesterName).toHaveCSS(
    'font-weight',
    await submittedDate.evaluate((element) => getComputedStyle(element).fontWeight),
  )
  await expect(title).toBeVisible()
  await expect(breadcrumb.locator('[aria-current="page"]')).toHaveText('DUC-0042')
  const artifactDir = process.env.E2E_ARTIFACT_DIR
  if (artifactDir) await mkdir(artifactDir, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    for (const width of [1440, 1024, 390]) {
      await page.setViewportSize({ width, height: 1000 })
      const crumbBox = await breadcrumb.boundingBox()
      const iconBox = await icon.boundingBox()
      const titleBox = await title.boundingBox()
      const descriptionBox = await description.boundingBox()
      expect(crumbBox && iconBox && titleBox && descriptionBox).toBeTruthy()
      expect(crumbBox.x).toBeCloseTo(iconBox.x, 0)
      expect(titleBox.x).toBeCloseTo(descriptionBox.x, 0)
      expect(titleBox.x).toBeGreaterThan(iconBox.x + iconBox.width)
      expect(iconBox.y).toBeGreaterThan(crumbBox.y + crumbBox.height)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await expect(page.getByRole('heading', { name: 'Approval progress' })).toBeVisible()
      await page.locator('.detail-metadata').screenshot({
        path: testInfo.outputPath(`requester-${theme}-${width}.png`),
      })
      if (artifactDir)
        await page.screenshot({
          path: `${artifactDir}/duc-submitted-${theme}-${width}.png`,
          fullPage: true,
          animations: 'disabled',
        })
    }
  }
  const table = page.getByRole('region', { name: 'Data products and approvals in this contract' })
  await table.focus()
  await page.keyboard.press('ArrowRight')
  await expect.poll(() => table.evaluate((element) => element.scrollLeft)).toBeGreaterThan(0)
  await expect(page.getByRole('button', { name: /Approve|Reject/i })).toHaveCount(0)
  expect(errors).toEqual([])
})

test('deployed contract shows its catalog and views without changing the product layout', async ({
  page,
}) => {
  // The compact detail mockup uses an implemented contract with two approved products.
  await setup(page, {
    currentUser: { ...user, role: 'admin' },
    failFirstInventory: true,
    deployedViews: {
      catalog: 'it_marketplacesharing_dev',
      schema_name: 'duc__application_portfolio_optimisation__validate_application_records',
      views: ['vw_complex_relation_42', 'vw_domain_42'],
    },
    saved: {
      ...contract(['approved', 'approved'], 'implemented'),
      justification:
        'Both products provide the context needed to identify retention opportunities.',
      deployment_state: 'deployed',
    },
  })
  await privateAccessMode(page)
  await page.goto('/#data-use-contracts/42')
  await expect(page.getByRole('heading', { name: 'Contract summary' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Related links' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Manage approvals', exact: true })).toHaveCount(1)
  await expect(page.getByText('Views deployed', { exact: true })).toHaveCount(1)
  await expect(page.locator('.detail-product-row')).toHaveCount(2)

  const summary = page.getByRole('region', { name: 'Contract summary' })
  const approvals = page.getByRole('region', { name: 'Approval progress' })
  const deployment = page.getByRole('region', { name: 'View deployment' })
  const trigger = deployment.getByRole('button', { name: 'Views deployed' })
  const inventory = deployment.getByRole('region', { name: 'Deployment details' })
  await expect(inventory).toBeHidden()
  await trigger.focus()
  await expect(inventory).toBeVisible()
  await expect(inventory.getByRole('status')).toHaveText(
    'Unable to verify deployed views in Unity Catalog.',
  )
  await page.keyboard.press('Escape')
  await expect(inventory).toBeHidden()
  await expect(trigger).toBeFocused()
  const productSection = page.getByRole('region', { name: 'Data products in this contract (2)' })
  // Match the catalogue glyph while letting the heading provide the accessible name.
  await expect(productSection.locator('header [data-entity-type="data_product"]')).toHaveAttribute(
    'data-entity-icon',
    'package',
  )
  const output = process.env.E2E_ARTIFACT_DIR
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    for (const width of [1637, 1024, 390]) {
      await page.setViewportSize({ width, height: 961 })
      const [copy, rail, status, table] = await Promise.all(
        [summary, approvals, deployment, productSection].map((section) => section.boundingBox()),
      )
      expect(Math.abs(table.x - copy.x)).toBeLessThan(2)
      expect(table.y).toBeGreaterThanOrEqual(
        Math.max(copy.y + copy.height, status.y + status.height),
      )
      if (width === 1637) {
        expect(rail.x).toBeGreaterThan(copy.x + copy.width)
        expect(Math.abs(table.x + table.width - (rail.x + rail.width))).toBeLessThan(2)
      }
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await trigger.hover()
      await expect(inventory).toContainText('it_marketplacesharing_dev')
      await expect(inventory).toContainText(
        'duc__application_portfolio_optimisation__validate_application_records',
      )
      await expect(inventory.getByRole('listitem')).toHaveText([
        'vw_complex_relation_42',
        'vw_domain_42',
      ])
      const popup = await inventory.boundingBox()
      expect(popup.x).toBeGreaterThanOrEqual(0)
      expect(popup.x + popup.width).toBeLessThanOrEqual(width)
      if (output) {
        // Let Chrome repaint after resizing before capturing the full scroll height.
        await page.evaluate(
          () =>
            new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
        )
        await page.screenshot({
          path: `${output}/duc-compact-detail-${theme}-${width}.png`,
          fullPage: true,
          animations: 'disabled',
        })
      }
      await page.mouse.move(0, 0)
      await page.keyboard.press('Escape')
      await expect(inventory).toBeHidden()
    }
  }
  await trigger.click()
  await expect(inventory).toBeVisible()
  await summary.click()
  await expect(inventory).toBeHidden()
})

for (const role of ['admin', 'guest']) {
  test(`displays durable deployment state and limits retry to administrators (${role})`, async ({
    page,
  }) => {
    // A provider outage is visible while approval remains intact.
    await setup(page, {
      currentUser: { ...user, role },
      saved: {
        ...contract(['approved', 'approved', 'approved'], 'approved'),
        deployment_state: role === 'admin' ? 'blocked' : 'retry_scheduled',
        deployment_error: role === 'admin' ? 'name_collision' : 'catalog_unreachable',
        deployment_next_attempt_at: '2026-11-21T09:00:00',
      },
    })
    await privateAccessMode(page)
    await page.goto('/#data-use-contracts/42')
    const deployment = page.getByRole('region', { name: 'View deployment' })
    const output = process.env.E2E_ARTIFACT_DIR
    if (role === 'admin') {
      await expect(deployment).toContainText('Deployment blocked')
      const notice = deployment.getByText('A generated schema or view name conflicts', {
        exact: false,
      })
      if (output) await mkdir(output, { recursive: true })
      for (const [width, colorScheme] of [
        [1440, 'light'],
        [390, 'dark'],
      ]) {
        await page.setViewportSize({ width, height: 1000 })
        await page.emulateMedia({ colorScheme })
        await expect(notice).toBeVisible()
        if (output) {
          await deployment.screenshot({ path: `${output}/collision-${width}-${colorScheme}.png` })
        }
      }
      await deployment.getByRole('button', { name: 'Retry deployment' }).click()
      await expect(deployment).toContainText('Deployment queued')
    } else {
      await expect(deployment).toContainText('Deployment retry scheduled')
      await expect(deployment).toContainText('Next attempt')
      await expect(deployment.getByRole('button', { name: 'Retry deployment' })).toHaveCount(0)
    }
    if (output) {
      await mkdir(output, { recursive: true })
      const desktop = role === 'admin'
      await page.setViewportSize({ width: desktop ? 1440 : 390, height: 1000 })
      await page.emulateMedia({ colorScheme: desktop ? 'light' : 'dark' })
      await deployment.scrollIntoViewIfNeeded()
      await page.screenshot({ path: `${output}/deployment-${role}.png`, animations: 'disabled' })
    }
  })
}

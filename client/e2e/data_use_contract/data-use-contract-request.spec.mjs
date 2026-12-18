import { requestScopeFixture } from '../fixtures/duc-request-scope.mjs'
import { privateAccessMode } from '../fixtures/browser.mjs'
import { dataProductPage, legacyProductPublicationDetail } from '../fixtures/data-products.mjs'
import { mkdir } from 'node:fs/promises'
import { test, expect } from '@playwright/test'

const user = {
  id: 1,
  username: 'requester',
  firstname: 'Alex',
  lastname: 'Example',
  email: 'alex@example.test',
  role: 'guest',
  domain_id: null,
  roles_and_responsibilities: [],
}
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
  use_case_owner_id: 1,
  type: 'offensive',
  status: 'active',
  created_at: '2026-01-01T00:00:00',
  updated_at: '2026-01-01T00:00:00',
}
const activity = { id: 51, name: 'Validate churn signals', description: 'Review source data' }
const products = ['Customer Master', 'Policy Data', 'Claims Data', 'Customer Interactions'].map(
  (name, i) => ({
    id: i + 4,
    name,
    definition: [
      'Master data for customer information',
      'Policy and contract details',
      'Claims information and history',
      'Interaction and service history',
    ][i],
    domain_id: 1,
    data_product_owner_id: 2,
    type: i === 3 ? 'use case-specific' : 'subject-oriented',
    update_frequency: i === 3 ? 'weekly' : 'daily',
    certification_status: false,
    status: i < 2 ? 'published' : 'build',
    icon: 'database',
    last_updated: '2026-01-01T00:00:00',
  }),
)

async function setup(page, options = {}) {
  const posted = []
  let saved
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname.replace('/api', '')
    let body
    if (path === '/auth/session') body = user
    else if (path === '/domains') body = [domain]
    else if (path === '/domains/1') body = domain
    else if (path === '/users') body = [user]
    else if (path === '/data-products/discovery')
      body = dataProductPage(products, new URL(route.request().url()))
    else if (/^\/data-products\/\d+$/.test(path))
      body = products.find((item) => item.id === Number(path.split('/').at(-1)))
    else if (/^\/data-products\/\d+\/publication-detail$/.test(path))
      body = legacyProductPublicationDetail(Number(path.split('/')[2]))
    else if (/\/assets$/.test(path)) body = { items: [], total: 0 }
    else if (path === '/use-cases') {
      const search = (url.searchParams.get('search') ?? '').toLowerCase()
      const items = (options.useCases ?? [useCase]).filter((item) =>
        `${item.name} ${item.description}`.toLowerCase().includes(search),
      )
      body = { items, total: items.length }
    } else if (path === '/use-cases/12')
      body = { ...useCase, owner: user, domain, business_terms: [] }
    else if (path === '/authorization/capabilities') body = { edit: options.canEdit === true }
    else if (path === '/use-cases/12/activities') {
      if (route.request().method() === 'POST') {
        return route.fulfill({
          status: 201,
          json: { ...activity, ...route.request().postDataJSON() },
        })
      }
      body = options.emptyActivities ? [] : [activity]
    } else if (path === '/use-cases/12/contract-data-products') body = { items: [], total: 0 }
    else if (path === '/data-use-contracts/request-scope')
      body = (options.preview ?? requestScopeFixture)(
        route.request().postDataJSON().data_product_ids,
      )
    else if (path === '/data-use-contracts' && route.request().method() === 'GET')
      body = { items: [], total: 0, page: 1, page_size: 5, total_pages: 0 }
    else if (path === '/data-use-contracts' && route.request().method() === 'POST') {
      const data = route.request().postDataJSON()
      posted.push(data)
      await options.beforeSave?.()
      if (options.fail)
        return route.fulfill({
          status: 422,
          json: { detail: 'Selected data product is no longer available.' },
        })
      await new Promise((resolve) => setTimeout(resolve, 150))
      body = {
        ...data,
        id: 42,
        status: 'proposed',
        data_products: data.data_product_ids.map((id) => ({
          id,
          data_product_id: id,
          data_product: products.find((product) => product.id === id),
        })),
      }
      saved = {
        ...body,
        use_case: useCase,
        use_case_id: useCase.id,
        use_case_activity: activity,
        requested_by: user,
        created_at: '2026-10-16T09:00:00',
        updated_at: '2026-10-16T09:00:00',
        approval_summary: {
          total: data.data_product_ids.length,
          pending: data.data_product_ids.length,
          approved: 0,
          rejected: 0,
        },
        data_products: body.data_products.map((approval) => ({
          ...approval,
          domain,
          data_product_owner: { ...user, id: 2, firstname: 'Morgan', lastname: 'Owner' },
          approval_status: 'pending',
          approval_comment: null,
          approved_or_rejected_at: null,
        })),
      }
    } else if (path === '/data-use-contracts/42') {
      body = saved
    } else body = []
    await route.fulfill({ json: body })
  })
  return posted
}

async function chooseActivity(page) {
  await page.getByRole('combobox', { name: 'Use Case Activity', exact: true }).click()
  await page.getByRole('option', { name: /Validate churn signals/ }).click()
}

test('slow multi-product submission stays visibly busy until the server confirms the save', async ({
  page,
}) => {
  let finishSubmission
  const pendingSubmission = new Promise((resolve) => {
    finishSubmission = resolve
  })
  const posted = await setup(page, { beforeSave: () => pendingSubmission })
  await privateAccessMode(page)
  await page.goto('/#data-use-contracts/request?useCaseId=12')
  await chooseActivity(page)
  await page.getByLabel('Select Customer Master', { exact: true }).check()
  await page.getByLabel('Select Policy Data', { exact: true }).check()
  await page.getByRole('textbox', { name: 'Purpose', exact: true }).fill('Predict churn')
  await page.getByRole('textbox', { name: 'Justification', exact: true }).fill('Improve retention')
  await page.getByLabel('Planned start date').fill('2026-10-20')
  await page.getByRole('button', { name: 'Continue request', exact: true }).click()
  await page.getByRole('button', { name: 'Submit request for approval', exact: true }).click()
  const notice = page.getByRole('status', { name: 'Submitting your request' })
  await expect(notice).toBeVisible()
  await expect(notice).toBeFocused()
  await expect(notice).toContainText('2 Data Products')
  await expect(page.getByRole('button', { name: 'Submitting…' })).toBeDisabled()
  await expect(page.getByRole('button', { name: 'Back to selection', exact: true })).toBeDisabled()
  await expect(page.getByText('Request submitted successfully', { exact: false })).toHaveCount(0)
  await expect(notice).toContainText('Still waiting for the server to finish.', { timeout: 15000 })
  const artifactDir = process.env.E2E_ARTIFACT_DIR
  if (artifactDir) await mkdir(artifactDir, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: 1000 })
      await notice.scrollIntoViewIfNeeded()
      await expect(notice).toBeVisible()
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      ).toBeTruthy()
      if (artifactDir)
        await page.screenshot({
          path: `${artifactDir}/duc-submitting-${theme}-${width}.png`,
          fullPage: true,
        })
    }
  }
  expect(posted).toHaveLength(1)
  finishSubmission()
  await expect(page.getByRole('heading', { level: 1, name: 'DUC-0042' })).toBeVisible()
  await expect(page.getByText(/Request submitted successfully/)).toBeVisible()
  await expect(notice).toHaveCount(0)
})

test('use-case search displays selectable matches below the input in both themes and viewport sizes', async ({
  page,
}) => {
  const applicationCase = { ...useCase, id: 21, name: 'Application Portfolio Optimisation' }
  await setup(page, { useCases: [useCase, applicationCase] })
  await privateAccessMode(page)
  await page.goto('/#data-use-contracts/request')
  const search = page.getByLabel('Search use cases', { exact: true })
  const result = page.getByRole('button', { name: /Application Portfolio Optimisation/ })
  const artifactDir = process.env.E2E_ARTIFACT_DIR
  if (artifactDir) await mkdir(artifactDir, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: 1000 })
      await search.fill('appl')
      await expect(result).toBeVisible()
      await expect(page.getByRole('combobox', { name: 'Use case', exact: true })).toHaveCount(0)
      const inputBox = await search.boundingBox()
      const resultBox = await result.boundingBox()
      expect(resultBox.y).toBeGreaterThanOrEqual(inputBox.y + inputBox.height)
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      ).toBeTruthy()
      await search.press('Tab')
      await expect(result).toBeFocused()
      if (artifactDir)
        await page.screenshot({
          path: `${artifactDir}/duc-search-${theme}-${width}.png`,
          fullPage: true,
        })
      await result.press('Enter')
      await expect(page.locator('.duc-selected-case')).toContainText(applicationCase.name)
      await expect(page.getByRole('complementary', { name: 'Request summary' })).toContainText(
        applicationCase.name,
      )
      await page.getByRole('button', { name: 'Change use case' }).click()
    }
  }
  await search.fill('no matching use case')
  await expect(page.getByText('No use cases match your search.')).toBeVisible()
  await search.fill('')
  await page.getByRole('combobox', { name: 'Use case', exact: true }).click()
  await expect(page.getByRole('option', { name: /Customer Churn Prediction/ })).toBeVisible()
})

test('direct page, validation, selections, dates, submission and responsive visuals', async ({
  page,
}) => {
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  const posted = await setup(page)
  await privateAccessMode(page)
  await page.goto('/#data-use-contracts/request')
  await expect(
    page.getByRole('heading', { name: 'Request data use contract', exact: true }),
  ).toBeVisible()
  // The request shares the Use Case hero treatment and page gutters, including on product entry.
  const hero = page.locator('.duc-request > .entity-hero--bleed')
  await expect(hero).toHaveAttribute('data-hero-family', 'use-case')
  await expect(hero.getByRole('navigation', { name: 'Breadcrumb' })).toContainText(
    'Request new contract',
  )
  await expect(hero.getByRole('heading', { name: 'Request data use contract' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Continue request', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Continue request', exact: true }).click()
  await expect(page.getByText('Select at least one data product.', { exact: true })).toBeVisible()
  await expect(page.getByText('Select one use case.', { exact: true })).toBeVisible()
  await page.getByRole('combobox', { name: 'Use case', exact: true }).click()
  await page.getByRole('option', { name: /Customer Churn Prediction/ }).click()
  await chooseActivity(page)
  await page.getByLabel('Select Customer Master', { exact: true }).check()
  await page.getByLabel('Select Policy Data', { exact: true }).check()
  const searchRequest = page.waitForRequest((request) => {
    const url = new URL(request.url())
    return (
      url.pathname.endsWith('/data-products/discovery') &&
      url.searchParams.get('search') === 'history'
    )
  })
  await page.getByLabel('Search data products', { exact: true }).fill('history')
  expect(new URL((await searchRequest).url()).searchParams.get('name_definition_only')).toBe('true')
  await expect(page.getByLabel('Select Claims Data', { exact: true })).toBeVisible()
  await expect(page.getByLabel('Select Customer Master', { exact: true })).not.toBeVisible()
  await expect(page.getByRole('complementary', { name: 'Request summary' })).toContainText(
    'Selected data products (2)',
  )
  await page.getByLabel('Search data products', { exact: true }).fill('')
  await expect(page.getByLabel('Select Customer Master', { exact: true })).toBeChecked()
  await page
    .getByRole('textbox', { name: 'Purpose', exact: true })
    .fill('Use customer and policy data to predict churn.')
  await page
    .getByRole('textbox', { name: 'Justification', exact: true })
    .fill('Improve customer retention through earlier support.')
  await page.getByLabel('Planned start date').fill('2026-10-20')
  await page.getByLabel('Planned end date').fill('2026-10-19')
  await page.getByRole('button', { name: 'Continue request', exact: true }).click()
  await expect(page.getByText('End date must not be before start date.')).toBeVisible()
  await page.getByLabel('Planned end date').fill('2027-10-20')
  await expect(page.getByText('End date must not be before start date.')).not.toBeVisible()
  await page.getByRole('heading', { name: 'Request data use contract', exact: true }).click()
  const headingGutter = await hero.getByRole('navigation', { name: 'Breadcrumb' }).boundingBox()
  const formGutter = await page.locator('.duc-form').boundingBox()
  expect(headingGutter.x).toBeCloseTo(formGutter.x, 0)
  const artifactDir = process.env.E2E_ARTIFACT_DIR
  if (artifactDir) await mkdir(artifactDir, { recursive: true })
  for (const width of [1440, 1024, 390]) {
    await page.setViewportSize({ width, height: 1000 })
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
    ).toBeTruthy()
    if (artifactDir)
      await page.screenshot({
        path: `${artifactDir}/duc-request-${width}.png`,
        fullPage: true,
        animations: 'disabled',
      })
  }
  await page.emulateMedia({ colorScheme: 'dark' })
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  for (const width of [1440, 1024, 390]) {
    await page.setViewportSize({ width, height: 1000 })
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
    ).toBeTruthy()
    if (artifactDir)
      await page.screenshot({
        path: `${artifactDir}/duc-request-dark-${width}.png`,
        fullPage: true,
        animations: 'disabled',
      })
  }
  await page.emulateMedia({ colorScheme: 'light' })
  await expect(page.locator('.duc-request')).not.toContainText(
    /Expected data volume|Processing environment|Additional information|Step 1/,
  )
  await page.getByRole('button', { name: 'Continue request', exact: true }).click()
  await page.getByRole('button', { name: 'Submit request for approval', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Submitting…' })).toBeDisabled()
  await expect(page.getByRole('heading', { level: 1, name: 'DUC-0042' })).toBeVisible()
  await expect(
    page.getByRole('status').filter({ hasText: 'Request submitted successfully' }),
  ).toBeVisible()
  expect(posted).toEqual([
    {
      use_case_activity_id: activity.id,
      data_product_ids: [4, 5],
      purpose: 'Use customer and policy data to predict churn.',
      justification: 'Improve customer retention through earlier support.',
      start_date: '2026-10-20',
      end_date: '2027-10-20',
      reviewed_scope: {
        fingerprint: 'a'.repeat(64),
        policies: requestScopeFixture([4, 5]).policies,
      },
    },
  ])
  expect(errors).toEqual([])
})

test('product entry preselects an editable product, then use-case entry preselects the case', async ({
  page,
}) => {
  await setup(page)
  await privateAccessMode(page)
  await page.goto('/#products/4')
  await page.getByRole('button', { name: 'Actions' }).click()
  await page.getByRole('menuitem', { name: 'Request access' }).click()
  await expect(page).toHaveURL(/data-use-contracts\/request\?dataProductId=4$/)
  await expect(page.getByLabel('Select Customer Master', { exact: true })).toBeChecked()
  await expect(page.getByRole('complementary', { name: 'Request summary' })).toContainText(
    'Customer Master',
  )
  await expect(page.getByRole('combobox', { name: 'Use case', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Remove Customer Master' }).click()
  await expect(page.getByLabel('Select Customer Master', { exact: true })).not.toBeChecked()
  await privateAccessMode(page)
  await page.goto('/#use-cases/12')
  await page.locator('.use-case-detail__hero').getByRole('button', { name: 'Actions' }).click()
  await page
    .locator('.use-case-detail__hero')
    .getByRole('menuitem', { name: 'Create Data Use Contract', exact: true })
    .click()
  await expect(page).toHaveURL(/request\?useCaseId=12$/)
  await expect(page.getByRole('complementary', { name: 'Request summary' })).toContainText(
    'Customer Churn Prediction',
  )
  await page.getByLabel('Select Policy Data', { exact: true }).check()
  await page.getByRole('button', { name: 'Change use case' }).click()
  await expect(page.getByRole('combobox', { name: 'Use case', exact: true })).toBeVisible()
})

test('server errors preserve the request for retry', async ({ page }) => {
  await setup(page, { fail: true })
  await privateAccessMode(page)
  await page.goto('/#data-use-contracts/request?useCaseId=12&dataProductId=4')
  await chooseActivity(page)
  await page.getByRole('textbox', { name: 'Purpose', exact: true }).fill('Analyze risk')
  await page.getByRole('textbox', { name: 'Justification', exact: true }).fill('Support decisions')
  await page.getByLabel('Planned start date').fill('2026-10-20')
  await page.getByRole('button', { name: 'Continue request', exact: true }).click()
  await page.getByRole('button', { name: 'Submit request for approval', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText(
    'Selected data product is no longer available.',
  )
  await expect(
    page.getByRole('button', { name: 'Submit request for approval', exact: true }),
  ).toBeEnabled()
  await page.getByRole('button', { name: 'Back to selection' }).click()
  await expect(page.getByRole('textbox', { name: 'Purpose', exact: true })).toHaveValue(
    'Analyze risk',
  )
})

async function reviewTwoProducts(page) {
  // Draft saves and final submission start with the same reviewed scope.
  const posted = await setup(page)
  await privateAccessMode(page)
  await page.goto('/#data-use-contracts/request?useCaseId=12')
  await chooseActivity(page)
  await page.getByLabel('Select Customer Master', { exact: true }).check()
  await page.getByLabel('Select Policy Data', { exact: true }).check()
  await page.getByRole('textbox', { name: 'Purpose', exact: true }).fill('Predict churn')
  await page.getByRole('textbox', { name: 'Justification', exact: true }).fill('Improve retention')
  await page.getByLabel('Planned start date').fill('2026-10-20')
  const advance = page.getByRole('button', { name: 'Continue request', exact: true })
  await advance.click()
  await expect(page.getByRole('heading', { name: 'Review requested data' })).toBeFocused()
  await expect(page.getByRole('heading', { name: 'Request only the data you need' })).toBeVisible()
  await expect(page.getByRole('combobox', { name: /^Table access for/ })).toHaveCount(4)
  expect(posted).toHaveLength(0)

  return { posted, advance }
}

test('saving a draft preserves history metadata and the active review', async ({ page }) => {
  await reviewTwoProducts(page)
  await page.route('**/api/data-use-contract-access-requests', (r) =>
    r.fulfill({ json: { id: 99, review_url: '#data-use-contracts/request?draftId=99' } }),
  )
  const before = await page.evaluate(() => [history.length, history.state])
  await page.getByLabel('Table access for review_table_42').selectOption('exclude')
  await page.getByRole('button', { name: 'Save draft' }).click()
  await expect(page).toHaveURL(/draftId=99/)
  expect(await page.evaluate(() => [history.length, history.state])).toEqual(before)
  await expect(page.getByLabel('Table access for review_table_42')).toHaveValue('exclude')
})

test('requester minimizes all four tables across two products before submission', async ({
  page,
}) => {
  const { posted, advance } = await reviewTwoProducts(page)
  await page.getByLabel('Table access for review_table_42').selectOption('exclude')
  await page.getByRole('button', { name: 'Expand review_table_41', exact: true }).click()
  await page
    .getByRole('combobox', { name: 'date_of_birth access', exact: true })
    .selectOption('exclude')
  await page.getByRole('combobox', { name: 'segment access', exact: true }).selectOption('mask')
  await page
    .getByRole('button', { name: /row filter/i })
    .first()
    .click()
  await page.getByRole('textbox', { name: 'Value', exact: true }).fill('north')

  await page.getByRole('button', { name: 'Back to selection' }).click()
  await expect(page.getByRole('textbox', { name: 'Purpose', exact: true })).toHaveValue(
    'Predict churn',
  )
  await advance.click()
  await expect(page.getByLabel('Table access for review_table_42')).toHaveValue('exclude')
  await page.getByRole('button', { name: 'Expand review_table_41', exact: true }).click()
  await expect(
    page.getByRole('combobox', { name: 'date_of_birth access', exact: true }),
  ).toHaveValue('exclude')
  await expect(page.getByRole('combobox', { name: 'segment access', exact: true })).toHaveValue(
    'mask',
  )
  await expect(page.getByRole('textbox', { name: 'Value', exact: true })).toHaveValue('north')

  const artifactDir = process.env.E2E_ARTIFACT_DIR
  if (artifactDir) await mkdir(artifactDir, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: 1000 })
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      // Measure the rendered gap between tables within each Product, as in saved contract scope.
      const tableGaps = await page
        .locator('.schema-table + .schema-table')
        .evaluateAll((tables) =>
          tables.map(
            (table) =>
              table.getBoundingClientRect().top -
              table.previousElementSibling.getBoundingClientRect().bottom,
          ),
        )
      expect(tableGaps).toHaveLength(2)
      for (const gap of tableGaps) expect(gap).toBeCloseTo(12, 0)
      if (artifactDir)
        await page.screenshot({
          path: `${artifactDir}/request-review-${theme}-${width}.png`,
          animations: 'disabled',
        })
    }
  }
  await page.getByRole('button', { name: 'Submit request for approval' }).click()
  await expect(page.getByRole('heading', { name: 'DUC-0042' })).toBeVisible()
  expect(posted).toHaveLength(1)
  expect(posted[0].reviewed_scope.policies).toMatchObject({
    tables: [{ data_product_id: 4, table_asset_id: 42, action: 'exclude' }],
    columns: expect.arrayContaining([
      expect.objectContaining({
        column_asset_id: 411,
        action: 'mask',
        masking_policy_id: 'redact',
      }),
      expect.objectContaining({ column_asset_id: 412, action: 'exclude' }),
    ]),
    row_filters: [expect.objectContaining({ table_asset_id: 41, parameters: expect.any(Object) })],
  })
})

test('adds the first Activity in the request and preserves the entered purpose', async ({
  page,
}) => {
  // A Use Case editor can complete the missing prerequisite without leaving the request.
  await setup(page, { emptyActivities: true, canEdit: true })
  await privateAccessMode(page)
  await page.goto('/#data-use-contracts/request?useCaseId=12&dataProductId=4')
  await page.getByRole('textbox', { name: 'Purpose', exact: true }).fill('Analyze retention')
  const add = page.getByRole('button', { name: 'Add activity', exact: true })
  await add.click()
  const dialog = page.getByRole('dialog', { name: 'Add activity' })
  await expect(dialog.getByRole('textbox', { name: /^Name/ })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await add.click()
  const output = process.env.E2E_ARTIFACT_DIR
  for (const [width, colorScheme] of [
    [1440, 'light'],
    [390, 'dark'],
  ]) {
    await page.setViewportSize({ width, height: 900 })
    await page.emulateMedia({ colorScheme })
    await expect(dialog.getByRole('button', { name: 'Add activity', exact: true })).toBeDisabled()
    if (output) {
      await mkdir(output, { recursive: true })
      await expect(page.locator('html')).toHaveAttribute('data-theme', colorScheme)
      await page.screenshot({
        path: `${output}/add-activity-${width}-${colorScheme}.png`,
        animations: 'disabled',
      })
    }
  }
  await dialog.getByRole('textbox', { name: /^Name/ }).fill('Review input records')
  await dialog.getByRole('textbox', { name: /^Description/ }).fill('Validate the source data.')
  await dialog.getByRole('button', { name: 'Add activity', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  const picker = page.getByRole('combobox', { name: 'Use Case Activity', exact: true })
  await expect(picker).toContainText('Review input records')
  await expect(picker).toBeFocused()
  await expect(page.getByRole('textbox', { name: 'Purpose', exact: true })).toHaveValue(
    'Analyze retention',
  )
})

test('keeps the Activities link for a requester without edit permission', async ({ page }) => {
  // Viewers retain a path to the Use Case while its editor adds an Activity.
  await setup(page, { emptyActivities: true })
  await privateAccessMode(page)
  await page.goto('/#data-use-contracts/request?useCaseId=12')
  await expect(page.getByRole('link', { name: 'View its Activities tab' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Add activity', exact: true })).toHaveCount(0)
})

test('updates request risk as the effective projection changes', async ({ page }) => {
  // Leave one classified value, one confidential value, and one unknown value to cover the three levels.
  await setup(page, {
    preview(productIds) {
      const preview = requestScopeFixture(productIds)
      preview.bindings[0].classification_code = 'UNCLASSIFIED'
      preview.bindings[0].columns[1].classification_code = 'UNCLASSIFIED'
      return preview
    },
  })
  await privateAccessMode(page)
  await page.goto('/#data-use-contracts/request?useCaseId=12&dataProductId=4')
  await chooseActivity(page)
  await page.getByRole('textbox', { name: 'Purpose', exact: true }).fill('Analyze retention')
  await page.getByRole('textbox', { name: 'Justification', exact: true }).fill('Assess retention')
  await page.getByLabel('Planned start date').fill('2026-11-20')
  await page.getByRole('button', { name: 'Continue request', exact: true }).click()
  const risk = page.getByRole('region', { name: 'Request risk' })
  await expect(risk).toHaveAttribute('data-level', 'High')
  await page.getByLabel('Table access for review_table_42').selectOption('exclude')
  await expect(risk).toContainText('1 confidential column remains unmasked.')
  await page.getByRole('button', { name: 'Expand review_table_41', exact: true }).click()
  await page
    .getByRole('combobox', { name: 'date_of_birth access', exact: true })
    .selectOption('mask')
  await expect(risk).toHaveAttribute('data-level', 'Medium')
  await page.getByRole('combobox', { name: 'segment access', exact: true }).selectOption('exclude')
  await expect(risk).toHaveAttribute('data-level', 'Low')
  await expect(risk).toContainText('No sensitive data remains unmasked.')
  const output = process.env.E2E_ARTIFACT_DIR
  if (output) {
    await mkdir(output, { recursive: true })
    for (const [width, colorScheme] of [
      [1440, 'light'],
      [390, 'dark'],
    ]) {
      await page.setViewportSize({ width, height: 1000 })
      await page.emulateMedia({ colorScheme })
      await expect(page.locator('html')).toHaveAttribute('data-theme', colorScheme)
      await page.screenshot({
        path: `${output}/request-risk-${width}-${colorScheme}.png`,
        animations: 'disabled',
        fullPage: true,
      })
    }
  }
  await page
    .getByRole('combobox', { name: 'date_of_birth access', exact: true })
    .selectOption('include')
  await expect(risk).toHaveAttribute('data-level', 'High')
})

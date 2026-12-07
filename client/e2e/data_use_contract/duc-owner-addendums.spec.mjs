import { odcsYaml } from '../../src/services/odcsPresentation.ts'
import { expect, test } from '@playwright/test'
import { mkdir } from 'node:fs/promises'
import { privateAccessMode } from '../fixtures/browser.mjs'

// Keep owner-review screenshots with the project's validation evidence in local and CI runs.
const evidence = process.env.E2E_ARTIFACT_DIR ?? '../test-results/duc-owner-addendums'

// Browser fixtures exercise owner controls; separate real-MySQL tests validate all committed documents.
async function setup(page, options = {}) {
  const user = {
    id: 1,
    username: 'owner',
    firstname: 'Morgan',
    lastname: 'Owner',
    email: 'owner@example.test',
    role: 'guest',
    is_disabled: false,
    roles_and_responsibilities: [],
  }
  const domain = { id: 1, name: 'Customer', description: 'Customer data', functional_owner_id: 3 }
  const useCase = {
    id: 12,
    name: 'Regional risk analysis',
    description: 'Risk analysis for Dutch customers',
    domain_id: 1,
    use_case_owner_id: 3,
    type: 'offensive',
    status: 'active',
  }
  const columns = [
    { id: 30, name: 'date_of_birth', type: 'date' },
    { id: 31, name: 'email_address', type: 'string' },
    { id: 32, name: 'country_code', type: 'string' },
  ]
  let policies = {
    target: 'source_system',
    columns: columns.map((column) => ({
      data_product_id: 10,
      table_asset_id: 20,
      column_asset_id: column.id,
      action: 'include',
      reason: 'Consumer request',
    })),
    row_filters: [],
    product_conditions: [{ data_product_id: 10, conditions: [] }],
    shared_conditions: [],
  }
  let revision = 1
  let approved = false
  const posted = []
  const contract = () => ({
    id: 42,
    current_revision_id: revision,
    effective_revision_id: null,
    implemented_revision_id: null,
    status: 'proposed',
    use_case_id: 12,
    use_case: useCase,
    use_case_activity: {
      id: 51,
      name: 'Validate source data',
      description: 'Check published inputs',
    },
    purpose: 'Assess regional customer risk',
    justification: 'Approved consumer business case',
    start_date: '2026-11-01',
    end_date: null,
    created_at: '2026-10-31T09:00:00',
    updated_at: '2026-10-31T09:00:00',
    requested_by: { ...user, id: 3, firstname: 'Alex', lastname: 'Consumer' },
    approval_summary: {
      total: 2,
      pending: approved ? 1 : 2,
      approved: approved ? 1 : 0,
      rejected: 0,
    },
    data_products: [10, 11].map((id, index) => ({
      id,
      can_edit_scope: !index && !approved,
      can_review: !index && !approved,
      can_admin_approve: false,
      data_use_contract_id: 42,
      data_product_id: id,
      data_product_owner_id: index ? 2 : 1,
      data_product_owner: { ...user, id: index ? 2 : 1, firstname: index ? 'Jordan' : 'Morgan' },
      data_product: {
        id,
        name: index ? 'Product B' : 'Customer Profile',
        definition: 'Governed customer data for regional analysis',
        domain_id: 1,
        data_product_owner_id: 99,
        type: 'subject-oriented',
        icon: 'database',
        update_frequency: 'daily',
        certification_status: false,
      },
      domain,
      approval_status: approved && !index ? 'approved' : 'pending',
      approval_comment: null,
      approved_or_rejected_at: approved && !index ? '2026-10-31T10:00:00' : null,
      decision_actor_user_id: approved && !index ? 1 : null,
      decision_actor: approved && !index ? user : null,
      is_admin_override: false,
    })),
  })
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname.replace('/api', '')
    let body = []
    if (path === '/auth/session') body = user
    else if (path === '/domains') body = [domain]
    else if (path === '/data-products/ownership-tasks/me/summary') body = { open: 0, completed: 0 }
    else if (path === '/data-products/ownership-tasks/me') body = { items: [], total: 0 }
    else if (path === '/data-issues/summary') body = { total: 0, open: 0, assigned_to_me: 0 }
    else if (path === '/data-use-contracts/reviews/me/summary')
      body = {
        pending: approved ? 0 : 1,
        approved: approved ? 1 : 0,
        rejected: 0,
        completed_by_me: approved ? 1 : 0,
      }
    else if (path === '/data-use-contracts/pending-reviews/me')
      body = {
        items: approved
          ? []
          : [
              {
                approval_id: 10,
                current_revision_id: revision,
                contract_id: 42,
                reference: 'DUC-0042',
                task_type: 'data-use-contract-approval',
                use_case: useCase,
                use_case_activity: {
                  id: 51,
                  name: 'Validate source data',
                  description: 'Check published inputs',
                },
                data_product: { id: 10, name: 'Customer Profile', icon: 'database', domain },
                submitted_by: { id: 3, display_name: 'Alex Consumer' },
                submitted_at: '2026-10-31T09:00:00Z',
                start_date: '2026-11-01',
                purpose: 'Regional risk analysis',
                justification: 'Consumer request',
                days_pending: 1,
                approval_status: 'pending',
              },
            ],
        total: approved ? 0 : 1,
        page: 1,
        page_size: 5,
        total_pages: approved ? 0 : 1,
      }
    else if (path === '/data-use-contracts/42') body = contract()
    else if (path.endsWith('/revisions/current'))
      body = {
        id: revision,
        revision_number: revision,
        revision_status: 'committed',
        is_effective: false,
        policies,
        bindings: [
          {
            data_product_id: 10,
            table_asset_id: 20,
            odcs_object_id: 'table-20',
            canonical_location: 'unity_catalog://production/prod/customer/customer_profile',
            columns: columns.map((column) => ({
              column_asset_id: column.id,
              classification_code: 'CONFIDENTIAL',
              odcs_property_id: `column-${column.id}`,
            })),
          },
        ],
        odcs_document: {
          schema: [
            {
              id: 'table-20',
              properties: columns.map((column) => ({
                id: `column-${column.id}`,
                name: column.name,
                logicalType: column.type,
              })),
            },
          ],
        },
      }
    else if (path.endsWith('/approval-scope'))
      body = { revision_id: revision, data_product_id: 10, scope_hash: 'a'.repeat(64) }
    else if (path.endsWith('/masking-catalog'))
      body = [{ policy_id: 'redact', version: '1', output_type: 'string', parameter_schema: {} }]
    else if (path.endsWith('/access-policies/validate'))
      body = {
        valid: true,
        official_status: 'not_run',
        marketplace_status: 'valid',
        previews: [
          {
            filter_id:
              route.request().postDataJSON().policies.row_filters[0]?.filter_id ??
              '91f41d1f-9395-44ba-ad18-a662e414da42',
            data_product_id: 10,
            table_asset_id: 20,
            where_preview: 'WHERE (`country_code` = :p0)',
            parameters: { p0: 'NL' },
          },
        ],
      }
    else if (path.endsWith('/addendums')) {
      if (options.conflict)
        return route.fulfill({ status: 409, json: { detail: 'Stale current revision' } })
      const data = route.request().postDataJSON()
      posted.push({ operation: 'addendum', ...data })
      policies = data.policies
      revision = 2
      body = { id: 2 }
    } else if (path.endsWith('/approve')) {
      // Hold the response when checking the approval modal's pending confirmation.
      await options.beforeApprove?.()
      if (options.conflict)
        return route.fulfill({ status: 409, json: { detail: 'Stale current revision' } })
      const data = route.request().postDataJSON()
      posted.push({ operation: 'approval', ...data })
      policies = data.policies ?? policies
      revision = 2
      approved = true
      body = contract()
    }
    if (body.odcs_document) body.odcs_yaml = odcsYaml(body.odcs_document)
    await route.fulfill({ json: body })
  })
  await privateAccessMode(page)
  return posted
}

test('detail approval shows a subtle in-modal progress state until saving finishes', async ({
  page,
}) => {
  // Keep one real browser request pending while inspecting every supported layout and theme.
  let finishApproval
  const pending = new Promise((resolve) => {
    finishApproval = resolve
  })
  const posted = await setup(page, { beforeApprove: () => pending })
  await page.goto('/#data-use-contracts/42?section=data-products')
  await page
    .getByRole('button', {
      name: 'Pending approval for Customer Profile; approve usage',
      exact: true,
    })
    .click()
  const dialog = page.getByRole('dialog', { name: 'Approve data product usage?', exact: true })
  await expect(dialog.getByRole('button', { name: 'Approve usage', exact: true })).toBeEnabled()
  await dialog.getByRole('button', { name: 'Approve usage', exact: true }).click()
  const status = dialog.getByRole('status', { name: 'Saving your approval' })
  await expect(status).toBeVisible()
  await expect(status).toBeFocused()
  await expect(status.getByRole('progressbar')).not.toHaveAttribute('value')
  await expect(dialog.getByRole('button', { name: 'Approving…', exact: true })).toBeDisabled()
  await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeDisabled()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeVisible()
  const artifactDir = process.env.E2E_ARTIFACT_DIR
  if (artifactDir) await mkdir(artifactDir, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1920, 1440, 768, 390]) {
      await page.setViewportSize({ width, height: width === 1920 ? 1080 : 900 })
      await status.scrollIntoViewIfNeeded()
      await expect(status).toBeInViewport()
      await expect(status).toHaveCSS('border-top-width', '1px')
      expect(
        await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth),
      ).toBeTruthy()
      if (artifactDir)
        await dialog.screenshot({ path: `${artifactDir}/approval-saving-${theme}-${width}.png` })
    }
  }
  finishApproval()
  await expect(dialog).not.toBeVisible()
  await expect(
    page.getByRole('status').filter({ hasText: 'Customer Profile usage approved.' }),
  ).toBeVisible()
  expect(posted.filter((item) => item.operation === 'approval')).toHaveLength(1)
})

for (const scenario of [
  { width: 1440, height: 900, theme: 'light' },
  { width: 1920, height: 1080, theme: 'light' },
  { width: 390, height: 844, theme: 'light' },
  { width: 768, height: 1024, theme: 'dark' },
  { width: 768, height: 1024, theme: 'light' },
  { width: 390, height: 844, theme: 'dark' },
  { width: 1920, height: 1080, theme: 'dark' },
  { width: 1440, height: 900, theme: 'dark' },
]) {
  test(`owner addendum ${scenario.width} ${scenario.theme}`, async ({ page }) => {
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    const posted = await setup(page)
    await page.setViewportSize({ width: scenario.width, height: scenario.height })
    await page.addInitScript((theme) => {
      localStorage.setItem('marketplace-appearance', theme)
      document.addEventListener('DOMContentLoaded', () => {
        document.documentElement.dataset.theme = theme
      })
    }, scenario.theme)
    await page.goto('/#my-tasks')
    await page.getByRole('tab', { name: /Data Use Contract approvals:/ }).click()
    await page
      .getByRole('button', { name: 'Approve Customer Profile for DUC-0042', exact: true })
      .click()
    await page
      .getByRole('dialog', { name: 'Approve data usage?', exact: true })
      .locator('.table-toggle')
      .first()
      .click()
    const review = page.getByRole('dialog', { name: 'Approve data usage?', exact: true })
    await expect(review.getByLabel('date_of_birth access')).toBeVisible()
    await review.getByLabel('date_of_birth access').selectOption('exclude')
    await review.getByLabel('email_address access').selectOption('mask')
    await expect(review.getByLabel('Approved masking policy')).toHaveValue('redact')
    await review.getByRole('button', { name: 'Add table row filter' }).click()
    await review.getByLabel('Column', { exact: true }).selectOption('32')
    await review.getByLabel('Value', { exact: true }).fill('NL')
    await review
      .getByLabel('Reason for changes or rejection')
      .fill('Minimize personal data and restrict usage to Dutch customers')
    await expect(review.getByRole('button', { name: 'Approve usage', exact: true })).toBeEnabled()
    await expect(review.getByLabel('Administrator approval reason (required)')).toHaveCount(0)
    await review.getByRole('button', { name: 'Validate policies' }).click()
    await expect(review.getByText('WHERE (`country_code` = :p0)', { exact: true })).toBeVisible()
    await mkdir(evidence, { recursive: true })
    await page.evaluate(() => window.scrollTo(0, 0))
    await page.screenshot({
      path: `${evidence}/owner-${scenario.width}-${scenario.theme}.png`,
      fullPage: true,
    })
    const dimensions = await page.evaluate(() => ({
      viewport: window.innerWidth,
      width: document.documentElement.scrollWidth,
    }))
    expect(dimensions.width).toBeLessThanOrEqual(dimensions.viewport + 1)
    await expect(review.getByRole('button', { name: 'Save addendum' })).toHaveCount(0)
    expect(posted).toEqual([])
    await review.getByRole('button', { name: 'Approve usage', exact: true }).click()
    await expect.poll(() => posted.length).toBe(1)
    expect(posted[0].policies.columns.map((column) => column.action)).toEqual([
      'exclude',
      'mask',
      'include',
    ])
    expect(posted[0].policies.row_filters[0].referenced_column_asset_ids).toEqual([32])
    expect(posted[0]).toMatchObject({
      expected_revision_id: 1,
      addendum_reason: 'Minimize personal data and restrict usage to Dutch customers',
      approved_scope_hash: 'a'.repeat(64),
    })
    await expect(review).toHaveCount(0)
    expect(errors).toEqual([])
  })
}

for (const { width, theme } of [
  { width: 1440, theme: 'light' },
  { width: 1280, theme: 'light' },
  { width: 768, theme: 'light' },
  { width: 390, theme: 'light' },
  { width: 1440, theme: 'dark' },
  { width: 1280, theme: 'dark' },
  { width: 768, theme: 'dark' },
  { width: 390, theme: 'dark' },
]) {
  test(`revision confirmation in My tasks dialog ${width} ${theme}`, async ({ page }) => {
    // The existing decision dialog must display the reviewed immutable scope before its approval is enabled.
    await setup(page)
    await page.setViewportSize({ width, height: 900 })
    await page.addInitScript(
      (theme) => localStorage.setItem('marketplace-appearance', theme),
      theme,
    )
    await page.goto('/#my-tasks')
    await page.getByRole('tab', { name: /Data Use Contract approvals:/ }).click()
    await page
      .getByRole('button', { name: 'Approve Customer Profile for DUC-0042', exact: true })
      .click()
    await page
      .getByRole('dialog', { name: 'Approve data usage?', exact: true })
      .locator('.table-toggle')
      .first()
      .click()
    const dialog = page.getByRole('dialog')
    await expect(dialog.getByRole('region', { name: 'Owner ODCS scope review' })).toBeVisible()
    // Usage reviews must override the small global confirmation-dialog cap without overflowing phones.
    expect((await dialog.boundingBox()).width).toBeGreaterThanOrEqual(Math.min(width - 32, 1000))
    await expect(dialog.getByRole('button', { name: 'Approve usage', exact: true })).toBeEnabled()
    await dialog.getByLabel('date_of_birth access').selectOption('exclude')
    await expect(dialog.getByRole('button', { name: 'Approve usage', exact: true })).toBeDisabled()
    await dialog.getByRole('button', { name: 'Refresh scope' }).click()
    await page
      .getByRole('dialog', { name: 'Discard unsaved changes?' })
      .getByRole('button', { name: 'Discard changes' })
      .click()
    await expect(dialog.getByRole('button', { name: 'Approve usage', exact: true })).toBeEnabled()
    await dialog.evaluate((element) => {
      element.scrollTop = 0
    })
    await dialog.screenshot({
      path: `${evidence}/task-dialog-${width}-${theme}-top.png`,
    })
    await dialog
      .getByRole('button', { name: 'Approve usage', exact: true })
      .scrollIntoViewIfNeeded()
    await dialog.screenshot({
      path: `${evidence}/task-dialog-${width}-${theme}-controls.png`,
    })
    await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
    await expect(dialog).toHaveCount(0)
  })
}

test('stale approval does not submit a separate addendum and refreshes the task queue', async ({
  page,
}) => {
  // A stale combined write cannot leave a successfully saved addendum or approval behind.
  const posted = await setup(page, { conflict: true })
  await page.goto('/#my-tasks')
  await page.getByRole('tab', { name: /Data Use Contract approvals:/ }).click()
  await page
    .getByRole('button', { name: 'Approve Customer Profile for DUC-0042', exact: true })
    .click()
  await page
    .getByRole('dialog', { name: 'Approve data usage?', exact: true })
    .locator('.table-toggle')
    .first()
    .click()
  const review = page.getByRole('dialog', { name: 'Approve data usage?', exact: true })
  await review.getByLabel('date_of_birth access').selectOption('exclude')
  await review.getByLabel('Reason for changes or rejection').fill('Minimize sensitive data')
  await review.getByRole('button', { name: 'Approve usage', exact: true }).click()
  await expect(review).toHaveCount(0)
  await expect(page.getByText(/Your decision was not saved/)).toBeVisible()
  expect(posted).toEqual([])
})

test('closing My tasks protects unsaved owner-scope edits', async ({ page }) => {
  // The same scope guard protects the retained decision dialog, not only the new Contract workspace.
  await setup(page)
  await page.goto('/#my-tasks')
  await page.getByRole('tab', { name: /Data Use Contract approvals:/ }).click()
  await page
    .getByRole('button', { name: 'Approve Customer Profile for DUC-0042', exact: true })
    .click()
  await page
    .getByRole('dialog', { name: 'Approve data usage?', exact: true })
    .locator('.table-toggle')
    .first()
    .click()
  const reviewDialog = page.getByRole('dialog', { name: 'Approve data usage?', exact: true })
  await reviewDialog.getByLabel('date_of_birth access').selectOption('exclude')
  await reviewDialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  const discard = page.getByRole('dialog', { name: 'Discard unsaved changes?' })
  await expect(discard).toBeVisible()
  await discard.getByRole('button', { name: 'Continue editing' }).click()
  await expect(reviewDialog.getByLabel('date_of_birth access')).toHaveValue('exclude')
  await reviewDialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  await discard.getByRole('button', { name: 'Discard changes' }).click()
  await expect(reviewDialog).toHaveCount(0)
})

for (const width of [390, 768, 1440, 1920]) {
  for (const theme of ['light', 'dark']) {
    test(`table access header ${width} ${theme}`, async ({ page }) => {
      // Header decisions remain independent of expansion and the unchanged column review.
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      const posted = await setup(page)
      await page.setViewportSize({ width, height: 900 })
      await page.addInitScript(
        (theme) => localStorage.setItem('marketplace-appearance', theme),
        theme,
      )
      await page.goto('/#my-tasks')
      await page.getByRole('tab', { name: /Data Use Contract approvals:/ }).click()
      await page
        .getByRole('button', { name: 'Approve Customer Profile for DUC-0042', exact: true })
        .click()
      await page
        .getByRole('dialog', { name: 'Approve data usage?', exact: true })
        .locator('.table-toggle')
        .first()
        .click()
      const review = page.getByRole('dialog', { name: 'Approve data usage?', exact: true })
      const table = review.locator('.schema-table').first()
      const access = table.locator('.table-access select')
      const toggle = table.locator('.table-toggle')
      await expect(access).toHaveValue('include')
      await table.getByLabel('email_address access').selectOption('mask')
      const contentBefore = (await table.locator('.table-content').innerHTML()).replaceAll(
        ' style=""',
        '',
      )
      await mkdir(evidence, { recursive: true })
      await table.screenshot({
        path: `${evidence}/header-${width}-${theme}-included.png`,
      })
      await access.focus()
      expect(await access.evaluate((element) => element.matches(':focus-visible'))).toBeTruthy()
      // Native select popups handle key sequences differently across operating systems.
      await access.selectOption('exclude')
      await expect(access).toHaveValue('exclude')
      await expect(toggle).toHaveAttribute('aria-expanded', 'true')
      await expect(table.getByText('Table excluded', { exact: true })).toBeVisible()
      expect((await table.locator('.table-content').innerHTML()).replaceAll(' style=""', '')).toBe(
        contentBefore,
      )
      await expect(
        review.getByRole('button', { name: 'Approve usage', exact: true }),
      ).toBeDisabled()
      await table.screenshot({
        path: `${evidence}/header-${width}-${theme}-excluded.png`,
      })
      await toggle.click()
      await expect(toggle).toHaveAttribute('aria-expanded', 'false')
      await access.selectOption('include')
      await expect(toggle).toHaveAttribute('aria-expanded', 'false')
      await access.selectOption('exclude')
      await table.screenshot({
        path: `${evidence}/header-${width}-${theme}-collapsed.png`,
      })
      await toggle.click()
      await review
        .getByLabel('Reason for changes or rejection')
        .fill('Exclude unnecessary table; retain column choices')
      // Re-inclusion and exclusion remain local; neither choice writes before approval.
      expect(posted).toEqual([])
      await access.selectOption('include')
      await expect(table.getByLabel('email_address access')).toHaveValue('mask')
      await access.selectOption('exclude')
      await expect(review.getByRole('button', { name: 'Approve usage', exact: true })).toBeEnabled()
      await review.getByRole('button', { name: 'Approve usage', exact: true }).click()
      await expect.poll(() => posted.length).toBe(1)
      expect(posted[0].policies.tables).toMatchObject([
        { data_product_id: 10, table_asset_id: 20, action: 'exclude' },
      ])
      expect(posted[0].policies.columns.map((column) => column.action)).toEqual([
        'include',
        'mask',
        'include',
      ])
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1),
      ).toBeTruthy()
      expect(errors).toEqual([])
    })
  }
}

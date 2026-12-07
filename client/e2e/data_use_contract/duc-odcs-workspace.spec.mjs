import { expect, test } from '@playwright/test'
import { mkdir, readFile } from 'node:fs/promises'
import { setupOdcs } from '../fixtures/duc-odcs.mjs'
import { odcsYaml } from '../../src/services/odcsPresentation.ts'

// Regression captures must never replace the reviewed ODCS reference images.
const evidence = `${process.env.E2E_ARTIFACT_DIR ?? 'test-results'}/duc-odcs`
async function capture(page, name) {
  // Every state is captured only after its semantic assertion; no arbitrary delay masks a race.
  await mkdir(evidence, { recursive: true })
  await page.screenshot({
    path: `${evidence}/${name}.png`,
    fullPage: !name.includes('yaml') && !name.includes('confirmation'),
  })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
    await page.evaluate(() => innerWidth),
  )
}
// Saved decisions include a mask, an excluded column and table, and a validated row filter.
function savedScope(state) {
  const revision = structuredClone(state.snapshots[0])
  Object.assign(revision, {
    id: 2,
    revision_number: 2,
    parent_revision_id: 1,
    revision_type: 'addendum',
    change_summary: 'Saved data minimization decisions',
  })
  state.snapshots[0].is_current = false
  state.snapshots.push(revision)
  Object.assign(revision.policies.columns[5], {
    action: 'mask',
    masking_policy_id: 'redact',
    masking_policy_version: '1',
    expected_output_type: 'string',
    parameters: { replacement: '[REDACTED]' },
    reason: 'Protect contact information',
  })
  revision.policies.columns[3].action = 'exclude'
  revision.policies.tables = [
    { data_product_id: 11, table_asset_id: 24, action: 'exclude', reason: 'Minimum access' },
  ]
  revision.policies.row_filters = [
    {
      filter_id: 'country',
      data_product_id: 10,
      table_asset_id: 20,
      expression: { op: 'eq', column_asset_id: 106, parameter: 'p0' },
      parameters: { p0: 'NL' },
    },
  ]
  revision.odcs_document.customProperties[0].value.filter_previews = [
    {
      filter_id: 'country',
      data_product_id: 10,
      table_asset_id: 20,
      where_preview: 'WHERE (`country_code` = :p0)',
      parameters: { p0: 'NL' },
    },
  ]
  revision.odcs_document.customProperties[0].value.policies = structuredClone(revision.policies)
  revision.odcs_yaml = odcsYaml(revision.odcs_document)
}
for (const actor of [1, 99]) {
  for (const theme of ['light', 'dark']) {
    for (const width of [1440, 1920, 768, 390]) {
      test(`read-only contract scope actor ${actor} ${theme} ${width}`, async ({ page }) => {
        // Owners and administrators inspect the same immutable scope with every table initially collapsed.
        const state = await setupOdcs(page, { actor })
        savedScope(state)
        const errors = []
        page.on('pageerror', (error) => errors.push(error.message))
        await page.setViewportSize({
          width,
          height: width === 1920 ? 1080 : width <= 768 ? 1024 : 900,
        })
        await page.emulateMedia({ colorScheme: theme })
        await page.goto('/#data-use-contracts/42')
        const nav = page.getByRole('navigation', { name: 'Data use contract sections' })
        await expect(nav.getByRole('link')).toHaveText(['Overview', 'Revisions'])
        // Opening a Contract leaves keyboard focus at the document until the reader acts.
        await expect(page.locator('body')).toBeFocused()
        const scope = page.getByRole('link', { name: 'View contract scope', exact: true })
        await expect(scope).toHaveAttribute('href', '#data-use-contracts/42?section=data-contract')
        if (width === 390 || width === 1440)
          await capture(page, `scope-entry-${actor}-${theme}-${width}`)
        await scope.focus()
        await scope.press('Enter')
        await expect(page).toHaveURL(/#data-use-contracts\/42\?section=data-contract$/)
        await expect(
          page.getByRole('heading', { name: 'Contract scope', exact: true }),
        ).toBeFocused()
        const workspace = page.getByRole('region', { name: 'Data Contract workspace' })
        await expect(workspace.locator('.schema-table')).toHaveCount(5)
        await expect(workspace.locator('.table-toggle[aria-expanded="false"]')).toHaveCount(5)
        await expect(workspace.locator('.table-content:visible')).toHaveCount(0)
        await expect(workspace.getByText('Table excluded', { exact: true })).toHaveCount(1)
        await expect(workspace.getByText('Row filter active', { exact: true })).toHaveCount(1)
        await expect(workspace.getByRole('combobox', { name: / access$/ })).toHaveCount(0)
        await expect(
          workspace.getByRole('button', {
            name: /Save addendum|Approve my scope|Review and approve as administrator|Validate policies/,
          }),
        ).toHaveCount(0)
        await expect(workspace.locator('textarea')).toHaveCount(0)
        // A visible gutter keeps each table inside its owning Data Product on every viewport.
        const insets = await workspace.locator('.product-schema-card').evaluateAll((products) =>
          products.flatMap((product) => {
            const parent = product.getBoundingClientRect()
            return Array.from(product.querySelectorAll('.schema-table'), (table) => {
              const card = table.getBoundingClientRect()
              return [
                card.left - parent.left,
                parent.right - card.right,
                parent.bottom - card.bottom,
              ]
            })
          }),
        )
        expect(insets).toHaveLength(5)
        for (const [left, right, bottom] of insets) {
          expect(left).toBeGreaterThanOrEqual(width <= 720 ? 8 : 24)
          expect(right).toBeCloseTo(left, 0)
          expect(bottom).toBeGreaterThanOrEqual(width <= 720 ? 8 : 12)
        }
        // Measure the gaps inside each Product separately from the gaps between Products.
        const tableGaps = await workspace
          .locator('.schema-table + .schema-table')
          .evaluateAll((tables) =>
            tables.map(
              (table) =>
                table.getBoundingClientRect().top -
                table.previousElementSibling.getBoundingClientRect().bottom,
            ),
          )
        expect(tableGaps).toHaveLength(3)
        for (const gap of tableGaps) expect(gap).toBeCloseTo(12, 0)
        await expect(workspace.locator('.schema-table-heading').first()).toHaveCSS(
          'padding-block-start',
          '8px',
        )
        await capture(page, `readonly-${actor}-${theme}-${width}-collapsed`)
        const first = workspace.locator('.schema-table').first()
        const toggle = first.getByRole('button').first()
        await toggle.focus()
        await page.keyboard.press('Enter')
        await expect(toggle).toHaveAttribute('aria-expanded', 'true')
        await expect(first.getByText('email_address', { exact: true })).toBeVisible()
        await expect(first.locator('.column-row--mask')).toContainText('[REDACTED]')
        await expect(first.locator('.column-row--exclude')).toContainText('date_of_birth')
        await expect(first.getByText('WHERE (`country_code` = :p0)', { exact: true })).toBeVisible()
        await expect(first.locator('select, input, textarea')).toHaveCount(0)
        await capture(page, `readonly-${actor}-${theme}-${width}-expanded`)
        const product = page.getByRole('article', { name: 'Customer Profile Data Product schema' })
        // Measure both cards together so scrolling cannot skew their relative positions.
        const gap = await workspace
          .locator('.product-schema-card')
          .evaluateAll(
            ([first, next]) =>
              next.getBoundingClientRect().top - first.getBoundingClientRect().bottom,
          )
        expect(gap).toBeCloseTo(40, 0)
        await product.getByLabel('Filter column decisions').selectOption('mask')
        await expect(product.locator('.column-row')).toHaveCount(1)
        await product.getByLabel('Search tables and columns').fill('missing')
        await expect(product.getByText('No tables or columns match these filters.')).toBeVisible()
        // Revision history opens directly without the schema snapshot selector above it.
        await page.getByRole('link', { name: 'Revisions', exact: true }).click()
        await expect(workspace.locator('.revision-context')).toHaveCount(0)
        await expect(
          workspace.getByRole('heading', { name: 'Immutable revision history' }),
        ).toBeVisible()
        await capture(page, `revisions-${actor}-${theme}-${width}`)
        await page.getByRole('link', { name: 'Overview', exact: true }).click()
        await expect(page.getByRole('heading', { name: 'Contract summary' })).toBeVisible()
        expect(state.posted).toEqual([])
        expect(errors).toEqual([])
      })
    }
  }
}

test('requested and approved revisions retain their own read-only table decisions', async ({
  page,
}) => {
  // The original request remains inspectable independently of the approved restrictions.
  const state = await setupOdcs(page, { actor: 99 })
  savedScope(state)
  state.approveAll()
  Object.assign(state.snapshots[1], { is_effective: true, revision_status: 'approved' })
  await page.goto('/#data-use-contracts/42?section=data-contract')
  await expect(page.getByLabel('Selected ODCS revision')).toHaveValue('2')
  await expect(page.getByText('33 approved output columns', { exact: true })).toBeVisible()
  await page.getByLabel('Selected ODCS revision').selectOption('1')
  await expect(page.locator('.projection-summary')).toContainText('0 masked')
  await expect(page.locator('.table-toggle[aria-expanded="false"]')).toHaveCount(5)
  await page.locator('.table-toggle').first().click()
  const table = page.locator('.schema-table').first()
  await expect(table.locator('.column-row--exclude, .column-row--mask')).toHaveCount(0)
  await page.getByLabel('Selected ODCS revision').selectOption('2')
  await expect(table.locator('.column-row--mask')).toContainText('[REDACTED]')
  await expect(table.locator('.column-row--exclude')).toContainText('date_of_birth')
  await expect(table.locator('input, select, textarea')).toHaveCount(0)
  expect(state.posted).toEqual([])
})

test('immutable YAML supports search, download and keyboard dismissal', async ({
  page,
  context,
}) => {
  // Reading and exporting the captured document never changes its saved contract revision.
  await setupOdcs(page)
  await page.goto('/#data-use-contracts/42?section=data-contract')
  await page.getByRole('button', { name: 'View as ODCS' }).click()
  const modal = page.getByRole('dialog', { name: 'Open Data Contract · YAML' })
  await expect(modal.locator('.odcs-editor')).toContainText('apiVersion: "v3.2.0"')
  await modal.getByLabel('Search within YAML').fill('email_address')
  await modal.getByRole('button', { name: 'Next match' }).click()
  const download = page.waitForEvent('download')
  await modal.getByRole('button', { name: 'Download .yaml' }).click()
  const file = await download
  const yaml = await readFile(await file.path(), 'utf8')
  expect(yaml).toContain('apiVersion: "v3.2.0"')
  expect(file.suggestedFilename()).toBe('DUC-0042-R1.yaml')
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  await modal.getByRole('button', { name: 'Copy YAML' }).click()
  await expect(modal.getByRole('status')).toContainText('YAML copied')
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(yaml)
  await page.keyboard.press('Escape')
  await expect(modal).not.toBeVisible()
  await expect(page.getByRole('button', { name: 'View as ODCS' })).toBeFocused()
})

test('contract loading failure provides recovery', async ({ page }) => {
  await setupOdcs(page, { error: true })
  await page.goto('/#data-use-contracts/42?section=data-contract')
  await expect(page.getByRole('alert')).toContainText('could not be loaded')
  await expect(page.getByRole('button', { name: 'Retry details' })).toBeVisible()
})

test('historical contracts without ODCS remain readable', async ({ page }) => {
  await setupOdcs(page, { historical: true })
  await page.goto('/#data-use-contracts/42?section=data-contract')
  await expect(page.getByRole('heading', { name: 'No ODCS revisions captured' })).toBeVisible()
  await page.getByRole('link', { name: 'Overview', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Contract summary' })).toBeVisible()
})

test('YAML loading and failures disable exports; native modal traps keyboard focus', async ({
  page,
}) => {
  await setupOdcs(page)
  let release
  const gate = new Promise((resolve) => {
    release = resolve
  })
  await page.route('**/api/data-use-contracts/42/revisions/1?*', async (route) => {
    await gate
    await route.fulfill({ status: 503, json: { detail: 'Snapshot temporarily unavailable' } })
  })
  await page.goto('/#data-use-contracts/42?section=data-contract')
  await page.getByRole('button', { name: 'View as ODCS' }).click()
  const dialog = page.getByRole('dialog', { name: 'Open Data Contract · YAML' })
  await expect(dialog.getByRole('status').first()).toContainText('Loading immutable revision')
  await expect(dialog.getByRole('button', { name: 'Copy YAML' })).toBeDisabled()
  release()
  await expect(dialog.getByRole('alert')).toContainText('Snapshot temporarily unavailable')
  await expect(dialog.getByRole('button', { name: 'Download .yaml' })).toBeDisabled()
  for (let index = 0; index < 14; index++) {
    await page.keyboard.press('Tab')
    expect(await dialog.evaluate((element) => element.contains(document.activeElement))).toBe(true)
  }
  await page.keyboard.press('Shift+Tab')
  expect(await dialog.evaluate((element) => element.contains(document.activeElement))).toBe(true)
  await page.keyboard.press('Escape')
  await expect(dialog).not.toBeVisible()
})

test('long histories retain original request and approved comparison beyond the first page', async ({
  page,
}) => {
  // The oldest requested revision remains selectable without loading every intermediate snapshot.
  const state = await setupOdcs(page)
  for (let id = 2; id <= 31; id++)
    state.snapshots.push({
      ...structuredClone(state.snapshots[0]),
      id,
      revision_number: id,
      parent_revision_id: id - 1,
      revision_type: 'approval',
      revision_status: id === 31 ? 'approved' : 'committed',
      is_current: id === 31,
      is_effective: id === 31,
    })
  state.approveAll()
  await page.goto('/#data-use-contracts/42?section=data-contract')
  await expect(page.getByLabel('Selected ODCS revision')).toHaveValue('31')
  await expect(
    page.getByLabel('Selected ODCS revision').getByRole('option', { name: /^R1 · requested/ }),
  ).toHaveCount(1)
  await page.getByRole('button', { name: 'View as ODCS' }).click()
  const viewer = page.getByRole('dialog', { name: 'Open Data Contract · YAML' })
  await viewer.getByRole('button', { name: 'Changes', exact: true }).click()
  await expect(viewer.getByLabel('Base revision')).toHaveValue('30')
  await expect(viewer.getByLabel('Target revision')).toHaveValue('31')
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Load older revisions' }).click()
  await expect(page.getByRole('button', { name: 'View revision 1', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Load older revisions' })).toHaveCount(0)
})

test('contract references open product, domain, table and column pages without leaving the scope', async ({
  page,
}) => {
  // Native links preserve the contract tab and separate disclosure from opening live catalogue details.
  await setupOdcs(page, { actor: 99 })
  await page.goto('/#data-use-contracts/42?section=data-contract')
  const product = page.getByRole('article', { name: 'Customer Profile Data Product schema' })
  await expect(product.locator('.schema-table')).toHaveCount(2)
  const links = [
    [
      product.getByRole('link', {
        name: 'View Customer Profile Data Product data product details (opens in a new tab)',
        exact: true,
      }),
      /#products\/10$/,
    ],
    [
      product.getByRole('link', {
        name: 'View Customer domain details (opens in a new tab)',
        exact: true,
      }),
      /#domains\/1$/,
    ],
    [
      product.getByRole('link', {
        name: 'View customer_profile table details (opens in a new tab)',
        exact: true,
      }),
      /#assets\/20$/,
    ],
  ]
  for (const [link, destination] of links) {
    await link.hover()
    await link.focus()
    await expect(link).toBeFocused()
    const opened = page.waitForEvent('popup')
    await link.press('Enter')
    const details = await opened
    await expect(details).toHaveURL(destination)
    await details.close()
    await expect(page).toHaveURL(/#data-use-contracts\/42\?section=data-contract$/)
    await expect(product.locator('.table-toggle[aria-expanded="false"]')).toHaveCount(2)
  }
  await product.getByRole('button', { name: 'Expand customer_profile', exact: true }).click()
  const opened = page.waitForEvent('popup')
  await product
    .getByRole('link', {
      name: 'View email_address column details (opens in a new tab)',
      exact: true,
    })
    .click()
  const details = await opened
  await expect(details).toHaveURL(/#assets\/105$/)
  await details.close()
  await expect(
    product.getByRole('button', { name: 'Collapse customer_profile', exact: true }),
  ).toHaveAttribute('aria-expanded', 'true')
})

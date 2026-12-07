import { expect, test } from '@playwright/test'
import { mkdir } from 'node:fs/promises'
import { setupOdcs } from '../fixtures/duc-odcs.mjs'

const evidence = process.env.E2E_ARTIFACT_DIR ?? '/tmp/marketplace-approval-ui/screenshots'

test('assigned owner approves from the submitted Contract page without an administrator reason', async ({
  page,
}) => {
  // The original submitted-request route exposes the same combined approval flow to its copied owner.
  const state = await setupOdcs(page)
  await page.goto('/#data-use-contracts/request?contractId=42')
  await page
    .getByRole('button', {
      name: 'Pending approval for Customer Profile Data Product; approve usage',
      exact: true,
    })
    .click()
  const dialog = page.getByRole('dialog', { name: 'Approve data product usage?', exact: true })
  await expect(dialog.getByLabel('Administrator approval reason (required)')).toHaveCount(0)
  await expect(dialog.getByRole('button', { name: 'Save addendum', exact: true })).toHaveCount(0)
  await dialog.locator('.table-access select').first().selectOption('exclude')
  await expect(dialog.getByRole('button', { name: 'Approve usage', exact: true })).toBeDisabled()
  await dialog.getByLabel('Reason for changes or rejection').fill('This table is unnecessary')
  await expect(dialog.getByRole('button', { name: 'Approve usage', exact: true })).toBeEnabled()
  expect(state.posted).toEqual([])
  await dialog.getByRole('button', { name: 'Approve usage', exact: true }).click()
  await expect(dialog).toBeHidden()
  expect(state.posted).toHaveLength(1)
  expect(state.posted[0]).toMatchObject({
    expected_revision_id: 1,
    addendum_reason: 'This table is unnecessary',
    policies: { tables: [{ table_asset_id: 20, action: 'exclude' }] },
  })
  expect(state.contract().data_products[0].is_admin_override).toBe(false)
})

for (const width of [1440, 1280, 768, 390]) {
  for (const theme of ['light', 'dark']) {
    test(`administrator addendum approval ${width} ${theme}`, async ({ page }) => {
      // One approval persists the staged addendum and administrator accountability together.
      const state = await setupOdcs(page, { actor: 99 })
      await page.setViewportSize({ width, height: width <= 768 ? 1024 : 900 })
      await page.emulateMedia({ colorScheme: theme })
      await page.goto('/#data-use-contracts/42?section=data-products')
      await page
        .getByRole('button', {
          name: 'Pending approval for Customer Profile Data Product; approve as administrator',
          exact: true,
        })
        .click()
      const dialog = page.getByRole('dialog', { name: 'Approve data product usage?', exact: true })
      // Approval dialogs begin with every table closed, including the first one.
      await expect(dialog.locator('.table-toggle[aria-expanded="true"]')).toHaveCount(0)
      await dialog.locator('.table-toggle').first().click()
      await expect(dialog.getByLabel('email_address access')).toBeVisible()
      await expect(
        dialog.getByRole('heading', { name: 'Approve data product usage?' }),
      ).toBeInViewport()
      await mkdir(evidence, { recursive: true })
      await page.screenshot({ path: `${evidence}/admin-review-top-${width}-${theme}.png` })
      expect((await dialog.boundingBox()).width).toBeGreaterThanOrEqual(Math.min(width - 32, 1000))
      await dialog.getByLabel('date_of_birth access').selectOption('exclude')
      await dialog.getByLabel('email_address access').selectOption('mask')
      await expect(dialog.getByLabel('Approved masking policy')).toHaveValue('redact')
      await dialog.getByRole('button', { name: 'Add table row filter' }).first().click()
      await dialog.getByLabel('Column', { exact: true }).selectOption('106')
      await dialog.getByLabel('Value', { exact: true }).fill('NL')
      await dialog
        .getByLabel('Administrator approval reason (required)')
        .fill('Governance reviewed this precise scope')
      await expect(
        dialog.getByRole('button', { name: 'Approve usage', exact: true }),
      ).toBeDisabled()
      await dialog
        .getByRole('textbox', { name: 'Reason for changes or rejection' })
        .fill('Minimize sensitive output')
      await mkdir(evidence, { recursive: true })
      await page.screenshot({ path: `${evidence}/admin-review-${width}-${theme}.png` })
      await expect(dialog.getByRole('button', { name: 'Save addendum', exact: true })).toHaveCount(
        0,
      )
      expect(state.posted).toEqual([])
      await dialog.getByRole('button', { name: 'Validate policies', exact: true }).click()
      expect(state.posted).toEqual([])
      await expect(dialog.getByRole('button', { name: 'Approve usage', exact: true })).toBeEnabled()
      await dialog.getByRole('button', { name: 'Approve usage', exact: true }).click()
      await expect(dialog).toBeHidden()
      expect(state.posted).toHaveLength(1)
      expect(state.posted[0].policies.columns.find((c) => c.column_asset_id === 103).action).toBe(
        'exclude',
      )
      expect(state.posted[0].policies.row_filters[0].parameters).toBeTruthy()
      expect(state.posted[0]).toMatchObject({
        expected_revision_id: 1,
        addendum_reason: 'Minimize sensitive output',
        approval_comment: 'Governance reviewed this precise scope',
      })
      expect(state.contract().data_products[0].data_product_owner_id).toBe(1)
      expect(state.contract().data_products[0].is_admin_override).toBe(true)
      expect(state.contract().data_products[1].approval_status).toBe('pending')
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
        width,
      )
    })
  }
}

test('administrator cancellation protects unsaved policy edits', async ({ page }) => {
  // Closing the native modal must preserve the staged addendum unless discard is explicitly confirmed.
  await setupOdcs(page, { actor: 99 })
  await page.goto('/#data-use-contracts/42?section=data-products')
  await page
    .getByRole('button', {
      name: 'Pending approval for Customer Profile Data Product; approve as administrator',
      exact: true,
    })
    .click()
  const dialog = page.getByRole('dialog', { name: 'Approve data product usage?', exact: true })
  // Approval dialogs begin with every table closed, including the first one.
  await expect(dialog.locator('.table-toggle[aria-expanded="true"]')).toHaveCount(0)
  await dialog.locator('.table-toggle').first().click()
  await dialog.getByLabel('date_of_birth access').selectOption('exclude')
  await page.keyboard.press('Escape')
  const discard = page.getByRole('dialog', { name: 'Discard unsaved changes?' })
  await discard.getByRole('button', { name: 'Continue editing' }).click()
  await expect(dialog.getByLabel('date_of_birth access')).toHaveValue('exclude')
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  await discard.getByRole('button', { name: 'Discard changes' }).click()
  await expect(dialog).toBeHidden()
})

test('administrator contract scope stays read-only and approvals open from Overview', async ({
  page,
}) => {
  // Reading contract evidence never exposes an administrative editor or decision action.
  await setupOdcs(page, { actor: 99 })
  await page.goto('/#data-use-contracts/42?section=data-contract')
  await expect(page.locator('.schema-table')).toHaveCount(5)
  await expect(page.getByText('Administrator · Editable', { exact: true })).toHaveCount(0)
  await expect(
    page.getByRole('button', { name: 'Review and approve as administrator', exact: true }),
  ).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Approve my scope', exact: true })).toHaveCount(0)
  await page.getByRole('link', { name: 'Overview', exact: true }).click()
  await page
    .getByRole('button', {
      name: 'Pending approval for Customer Profile Data Product; approve as administrator',
      exact: true,
    })
    .click()
  const dialog = page.getByRole('dialog', { name: 'Approve data product usage?', exact: true })
  // Approval dialogs begin with every table closed, including the first one.
  await expect(dialog.locator('.table-toggle[aria-expanded="true"]')).toHaveCount(0)
  await dialog.locator('.table-toggle').first().click()
  await expect(dialog.getByLabel('date_of_birth access')).toBeEnabled()
})

test('asset detail links preserve an unsaved approval draft', async ({ page }) => {
  // Reviewing source metadata in another tab must leave staged approval changes in the open dialog.
  const state = await setupOdcs(page, { actor: 99 })
  await page.goto('/#data-use-contracts/42?section=overview')
  await page
    .getByRole('button', {
      name: 'Pending approval for Customer Profile Data Product; approve as administrator',
      exact: true,
    })
    .click()
  const dialog = page.getByRole('dialog', { name: 'Approve data product usage?', exact: true })
  await dialog.getByRole('button', { name: 'Expand customer_profile', exact: true }).click()
  await dialog.getByLabel('date_of_birth access').selectOption('exclude')
  const opened = page.waitForEvent('popup')
  await dialog
    .getByRole('link', {
      name: 'View email_address column details (opens in a new tab)',
      exact: true,
    })
    .click()
  const details = await opened
  await expect(details).toHaveURL(/#assets\/105$/)
  await details.close()
  await expect(dialog).toBeVisible()
  await expect(dialog.getByLabel('date_of_birth access')).toHaveValue('exclude')
  expect(state.posted).toEqual([])
})

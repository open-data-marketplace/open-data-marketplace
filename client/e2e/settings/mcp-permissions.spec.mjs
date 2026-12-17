import { expect, test } from '../fixtures/browser.mjs'
import { prepareAgents, registration } from '../fixtures/mcp-foundation.mjs'

test('matrix keeps individual grants and confirms publication separately', async ({ page }) => {
  // A read preset can supplement a partial area without granting any publication authority.
  await prepareAgents(page)
  await page.getByRole('button', { name: 'View tools for Data Assets' }).click()
  await page.locator('#registered-agent-data_asset_search').check()
  await page.getByRole('button', { name: 'Back to matrix' }).click()
  const reads = page.getByLabel('Select all read permissions for Data Assets')
  await expect(reads).toHaveJSProperty('indeterminate', true)
  await page.getByRole('button', { name: 'Quality reader' }).click()
  await expect(reads).toHaveJSProperty('indeterminate', true)
  await expect(page.getByLabel('Select all read permissions for Data Quality')).toBeChecked()
  const publish = page.getByLabel('Select all publish permissions for Data Quality')
  await expect(publish).not.toBeChecked()
  await publish.click()
  const confirm = page.getByRole('dialog', { name: 'Review category permissions' })
  await confirm.getByRole('button', { name: 'Cancel' }).click()
  await expect(publish).not.toBeChecked()
  await publish.click()
  await confirm.getByRole('button', { name: 'Enable reviewed permissions' }).click()
  await expect(publish).toBeChecked()
  await expect(page.getByLabel('Select all write permissions for Data Quality')).not.toBeChecked()
})

for (const [label, width, height, theme] of [
  ['1536-light', 1536, 1024, 'light'],
  ['1440-light', 1440, 900, 'light'],
  ['1280-light', 1280, 800, 'light'],
  ['1024-light', 1024, 768, 'light'],
  ['1920-light', 1920, 1080, 'light'],
  ['1536-dark', 1536, 1024, 'dark'],
  ['390-dark', 390, 844, 'dark'],
])
  test(`preserves grants and explains access: ${label}`, async ({ page }) => {
    // Existing draft-only grants stay unchanged despite visible missing publish prerequisites.
    await page.setViewportSize({ width, height })
    const state = await prepareAgents(page, [registration()])
    await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
    await page.getByRole('button', { name: 'Configure access', exact: true }).click()
    await expect(page.locator('#agent-form-title')).toBeFocused()
    await expect(page.locator('#registered-agent-data_product_publish')).not.toBeChecked()
    await page
      .getByRole('searchbox', { name: 'Search MCP tools' })
      .fill('data_product_create_publication_draft')
    await expect(page.locator('.mcp-tool-row')).toContainText('WRITE')
    await expect(page.locator('.mcp-tool-row')).toContainText('Requires permissions')
    await page
      .getByRole('button', { name: 'View Create programmatic Product draft details', exact: true })
      .click()
    await expect(page.locator('.mcp-tool-details')).toContainText('Lead Data Steward')
    await expect(page.locator('.mcp-tool-details')).toContainText('acknowledge')
    await expect(page.locator('.mcp-tool-details a')).toHaveAttribute('href', /section=mcp/)
    await expect(page.locator('.mcp-tool-details a')).toHaveAttribute('target', '_blank')
    await page.screenshot({
      path: test.info().outputPath(`details-${label}.png`),
      animations: 'disabled',
    })
    await page.locator('.mcp-tool-details').press('Escape')
    await expect(
      page.getByRole('button', {
        name: 'View Create programmatic Product draft details',
        exact: true,
      }),
    ).toBeFocused()
    await page.getByRole('searchbox', { name: 'Search MCP tools' }).fill('')
    await page.locator('.settings-content').evaluate((element) => (element.scrollTop = 0))
    await page.screenshot({
      path: test.info().outputPath(`selector-${label}.png`),
      animations: 'disabled',
    })
    await page.getByRole('searchbox', { name: 'Search MCP tools' }).fill('data_quality.ingest')
    await expect(page.locator('.mcp-tool-row')).toContainText('PUBLISH')
    await page.getByRole('button', { name: 'Review permissions', exact: true }).click()
    await expect(page.getByRole('region', { name: 'Selected MCP permissions' })).toContainText(
      'data_product_create_publication_draft',
    )
    await page.getByRole('button', { name: 'Back to tools', exact: true }).click()
    await page.getByRole('button', { name: 'Save changes', exact: true }).click()
    await expect(page.getByRole('status')).toContainText('registration saved')
    expect(state.saves[0].permissions.sort()).toEqual(registration().permissions.sort())
    expect(state.errors).toEqual([])
  })

test('failed save and discard leave persisted authority unchanged', async ({ page }) => {
  const state = await prepareAgents(page, [registration()])
  await page.getByRole('button', { name: 'Configure access', exact: true }).click()
  await page.getByRole('button', { name: 'View tools for Data Assets' }).click()
  await page.locator('#registered-agent-data_asset_search').check()
  state.fail = true
  await page.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('Configuration unavailable')
  await page.getByRole('button', { name: 'Retry inventory', exact: true }).click()
  await expect(page.locator('#registered-agent-data_asset_search')).toBeChecked()
  await page.getByRole('button', { name: 'Close settings' }).click()
  await expect(page.getByRole('dialog', { name: 'Discard unsaved changes?' })).toBeVisible()
  await page
    .getByRole('dialog', { name: 'Discard unsaved changes?' })
    .getByRole('button', { name: 'Continue editing', exact: true })
    .click()
  await expect(page.locator('#registered-agent-data_asset_search')).toBeChecked()
  expect(state.records[0].permissions).toEqual(registration().permissions)
})

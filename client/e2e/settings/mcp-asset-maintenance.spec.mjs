import { expect, test } from '../fixtures/browser.mjs'
import { prepareAgents, registration } from '../fixtures/mcp-foundation.mjs'

for (const [label, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-dark', 1536, 1024, 'dark'],
  ['mobile-light', 390, 844, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`maintenance grants are explicit and explained: ${label}`, async ({ page }) => {
    // The full backend catalogue drives the actual editor; existing identities never acquire the new writes.
    await page.setViewportSize({ width, height })
    const state = await prepareAgents(page, [{ ...registration(), permissions: [] }])
    await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
    await page.getByRole('button', { name: 'Configure access', exact: true }).click()
    await page
      .getByRole('searchbox', { name: 'Search MCP tools' })
      .fill('data_asset_update_description')
    const grant = page.locator('#registered-agent-data_asset_update_description')
    await expect(grant).not.toBeChecked()
    await expect(page.locator('.mcp-tool-row')).toContainText('WRITE')
    await grant.check()
    await expect(page.locator('.mcp-tool-row')).toContainText(
      'Requires permissions: data_asset_get',
    )
    await page
      .getByRole('button', { name: 'View Update Asset description details', exact: true })
      .click()
    await expect(page.locator('.mcp-tool-details')).toContainText('API write policy')
    await expect(page.locator('.mcp-tool-details')).toContainText('scan eligibility')
    await page.screenshot({
      path: test.info().outputPath(`maintenance-${label}.png`),
      animations: 'disabled',
    })
    await page.locator('.mcp-tool-details').press('Escape')
    await page.getByRole('searchbox', { name: 'Search MCP tools' }).fill('')
    await expect(page.locator('#registered-agent-data_asset_get')).not.toBeChecked()
    await expect(page.locator('#registered-agent-data_asset_update_ownership')).not.toBeChecked()
    await expect(
      page.locator('#registered-agent-data_domain_list_responsibilities'),
    ).not.toBeChecked()
    await page.getByRole('button', { name: 'Save changes', exact: true }).click()
    await expect(page.getByRole('status')).toContainText('registration saved')
    expect(state.saves[0].permissions).toEqual(['data_asset_update_description'])
    expect(state.errors).toEqual([])
  })
}

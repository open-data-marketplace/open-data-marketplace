import { expect, test } from '../fixtures/browser.mjs'
import { prepareAgents, registration } from '../fixtures/mcp-foundation.mjs'

for (const [label, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`lineage writes remain separate from existing grants: ${label}`, async ({ page }) => {
    // Existing graph access survives saving an explicit update grant without enabling retraction.
    await page.setViewportSize({ width, height })
    const previous = [...registration().permissions, 'data_asset_get_lineage']
    const state = await prepareAgents(page, [{ ...registration(), permissions: previous }])
    await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
    await page.getByRole('button', { name: 'Configure access', exact: true }).click()
    const search = page.getByRole('searchbox', { name: 'Search MCP tools' })
    await search.fill('lineage')
    const grant = (name) => page.locator(`#registered-agent-data_asset_${name}_lineage`)
    await expect(grant('get')).toBeChecked()
    await expect(grant('update')).not.toBeChecked()
    await expect(grant('delete')).not.toBeChecked()
    await expect(page.locator('.mcp-tool-row').filter({ has: grant('update') })).toContainText(
      'WRITE',
    )
    await grant('update').check()
    await page
      .getByRole('button', { name: 'View Create or update Asset lineage details', exact: true })
      .click()
    const details = page.locator('.mcp-tool-details')
    await expect(details).toContainText('effective Data Owner for unassigned Assets')
    await expect(details).toContainText('confirmed=true')
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({
      path: test.info().outputPath(`lineage-${label}.png`),
      animations: 'disabled',
    })
    await details.press('Escape')
    await page.getByRole('button', { name: 'Save changes', exact: true }).click()
    await expect(page.getByRole('status')).toContainText('registration saved')
    expect(state.saves[0].permissions.sort()).toEqual(
      [...previous, 'data_asset_update_lineage'].sort(),
    )
    expect(state.errors).toEqual([])
  })
}

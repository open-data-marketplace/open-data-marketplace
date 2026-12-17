import { expect, test } from '../fixtures/browser.mjs'
import { prepareAgents, registration } from '../fixtures/mcp-foundation.mjs'

for (const [label, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`Data Quality Check creation is an independent grant: ${label}`, async ({ page }) => {
    // Enable creation while preserving history and leaving HTTP ingestion disabled.
    await page.setViewportSize({ width, height })
    const previous = [...registration().permissions, 'data_quality_get_check_history']
    const state = await prepareAgents(page, [{ ...registration(), permissions: previous }])
    await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
    await page.getByRole('button', { name: 'Configure access', exact: true }).click()
    await page
      .getByRole('searchbox', { name: 'Search MCP tools' })
      .fill('data_quality_create_check')
    const grant = page.locator('#registered-agent-data_quality_create_check')
    await expect(grant).not.toBeChecked()
    await expect(page.locator('.mcp-tool-row').filter({ has: grant })).toContainText('WRITE')
    await grant.check()
    await page
      .getByRole('button', { name: 'View Create Data Quality Check details', exact: true })
      .click()
    const details = page.locator('.mcp-tool-details')
    await expect(details).toContainText('exact effective Data Domain')
    await expect(details).toContainText('History requires its own grant')
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({
      path: test.info().outputPath(`check-creation-${label}.png`),
      animations: 'disabled',
    })
    await details.press('Escape')
    await page.getByRole('button', { name: 'Save changes', exact: true }).click()
    await expect(page.getByRole('status')).toContainText('registration saved')
    expect(state.saves[0].permissions.sort()).toEqual(
      [...previous, 'data_quality_create_check'].sort(),
    )
    expect(state.errors).toEqual([])
  })
}

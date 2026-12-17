import { expect, test } from '../fixtures/browser.mjs'
import { prepareAgents, registration } from '../fixtures/mcp-foundation.mjs'

for (const [label, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-dark', 1536, 1024, 'dark'],
  ['mobile-light', 390, 844, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`Term publication stays separately granted: ${label}`, async ({ page }) => {
    // Generated access metadata classifies publication explicitly without granting reads or content editing.
    await page.setViewportSize({ width, height })
    const state = await prepareAgents(page, [{ ...registration(), permissions: [] }])
    await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
    await page.getByRole('button', { name: 'Configure access', exact: true }).click()
    const search = page.getByRole('searchbox', { name: 'Search MCP tools' })
    await search.fill('business_term_publish')
    const grant = page.locator('#registered-agent-business_term_publish')
    const row = page.locator('.mcp-tool-row').filter({ has: grant })
    await expect(grant).not.toBeChecked()
    await expect(row).toContainText('PUBLISH')
    await grant.check()
    await expect(row).toContainText(
      'Requires permissions: glossary_get_context, business_term_get_workspace',
    )
    await page
      .getByRole('button', { name: 'View Publish Term content details', exact: true })
      .click()
    await expect(page.locator('.mcp-tool-details')).toContainText('current row_version')
    await expect(page.locator('.mcp-tool-details')).toContainText('sufficient approval')
    await expect(page.locator('.mcp-tool-details')).toContainText('human workflow')
    await page.screenshot({
      path: test.info().outputPath(`publication-${label}.png`),
      animations: 'disabled',
    })
    await page.locator('.mcp-tool-details').press('Escape')
    await search.fill('')
    await expect(page.locator('#registered-agent-glossary_get_context')).not.toBeChecked()
    await expect(page.locator('#registered-agent-business_term_get_workspace')).not.toBeChecked()
    await expect(page.locator('#registered-agent-business_term_update')).not.toBeChecked()
    await page.getByRole('button', { name: 'Save changes', exact: true }).click()
    await expect(page.getByRole('status')).toContainText('registration saved')
    expect(state.saves[0].permissions).toEqual(['business_term_publish'])
    expect(state.errors).toEqual([])
  })
}

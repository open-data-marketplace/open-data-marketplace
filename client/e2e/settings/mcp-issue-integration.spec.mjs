import { expect, test } from '../fixtures/browser.mjs'
import { prepareAgents, registration } from '../fixtures/mcp-foundation.mjs'

for (const [label, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-dark', 1536, 1024, 'dark'],
  ['mobile-light', 390, 844, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`Issue integration grants preserve legacy access: ${label}`, async ({ page }) => {
    // Saving a new progress grant retains the old explicit selection without filling new read/evidence grants.
    await page.setViewportSize({ width, height })
    const state = await prepareAgents(page, [
      { ...registration(), domain_role: 'steward', permissions: ['data_issue_create'] },
    ])
    await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
    await page.getByRole('button', { name: 'Configure access', exact: true }).click()
    const search = page.getByRole('searchbox', { name: 'Search MCP tools' })
    await search.fill('data_issue_update_progress')
    const grant = page.locator('#registered-agent-data_issue_update_progress')
    const row = page.locator('.mcp-tool-row').filter({ has: grant })
    await expect(grant).not.toBeChecked()
    await expect(row).toContainText('WRITE')
    await grant.check()
    await expect(row).toContainText('Requires permissions: data_issue_get_workspace')
    await page
      .getByRole('button', { name: 'View Update Issue progress details', exact: true })
      .click()
    await expect(page.locator('.mcp-tool-details')).toContainText('human planning prerequisites')
    await expect(page.locator('.mcp-tool-details')).toContainText('risk acceptance')
    await page.screenshot({
      path: test.info().outputPath(`issues-${label}.png`),
      animations: 'disabled',
    })
    await page.locator('.mcp-tool-details').press('Escape')
    await search.fill('')
    await expect(page.locator('#registered-agent-data_issue_create')).toBeChecked()
    for (const name of [
      'data_issue_get_workspace',
      'data_issue_list',
      'data_issue_report',
      'data_issue_add_evidence',
      'data_issue_list_evidence',
    ])
      await expect(page.locator(`#registered-agent-${name}`)).not.toBeChecked()
    await page.getByRole('button', { name: 'Save changes', exact: true }).click()
    await expect(page.getByRole('status')).toContainText('registration saved')
    expect(state.saves[0].permissions).toHaveLength(2)
    expect(state.saves[0].permissions).toEqual(
      expect.arrayContaining(['data_issue_create', 'data_issue_update_progress']),
    )
    expect(state.errors).toEqual([])
  })
}

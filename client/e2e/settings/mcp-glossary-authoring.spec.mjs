import { expect, test } from '../fixtures/browser.mjs'
import { prepareAgents, registration } from '../fixtures/mcp-foundation.mjs'

for (const [label, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-dark', 1536, 1024, 'dark'],
  ['mobile-light', 390, 844, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`Glossary authoring grants stay explicit: ${label}`, async ({ page }) => {
    // The real editor uses generated backend metadata and preserves the exact selected allow-list.
    await page.setViewportSize({ width, height })
    const state = await prepareAgents(page, [{ ...registration(), permissions: [] }])
    await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
    await page.getByRole('button', { name: 'Configure access', exact: true }).click()
    const search = page.getByRole('searchbox', { name: 'Search MCP tools' })
    await search.fill('business_term_create_draft')
    const grant = page.locator('#registered-agent-business_term_create_draft')
    const row = page.locator('.mcp-tool-row').filter({ has: grant })
    await expect(grant).not.toBeChecked()
    await expect(row).toContainText('WRITE')
    await grant.check()
    await expect(row).toContainText('Requires permissions: glossary_get_context')
    await page
      .getByRole('button', { name: 'View Create draft Business Term details', exact: true })
      .click()
    await expect(page.locator('.mcp-tool-details')).toContainText('ordinary public Glossaries')
    await expect(page.locator('.mcp-tool-details')).toContainText('first drafts only')
    await page.screenshot({
      path: test.info().outputPath(`authoring-${label}.png`),
      animations: 'disabled',
    })
    await page.locator('.mcp-tool-details').press('Escape')
    await search.fill('')
    await expect(page.locator('#registered-agent-glossary_get_context')).not.toBeChecked()
    await expect(page.locator('#registered-agent-glossary_create')).not.toBeChecked()
    await expect(page.locator('#registered-agent-glossary_update')).not.toBeChecked()
    await page.getByRole('button', { name: 'Save changes', exact: true }).click()
    await expect(page.getByRole('status')).toContainText('registration saved')
    expect(state.saves[0].permissions).toEqual(['business_term_create_draft'])
    expect(state.errors).toEqual([])
  })
}

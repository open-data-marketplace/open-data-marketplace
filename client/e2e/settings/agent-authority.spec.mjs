import { expect, test } from '../fixtures/browser.mjs'
import { prepareAgents, tools } from '../fixtures/mcp-foundation.mjs'

for (const [label, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-dark', 1536, 1024, 'dark'],
  ['tablet-light', 1024, 768, 'light'],
  ['mobile-light', 390, 844, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`registers identity before credentials: ${label}`, async ({ page }) => {
    // Rendering, exact grants and one-time secrets are validated without touching a live agent.
    await page.setViewportSize({ width, height })
    const state = await prepareAgents(page)
    await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
    await expect(page.getByText('No external agents yet.')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Generate token', exact: true })).toHaveCount(0)
    await page.getByLabel('Agent name', { exact: true }).fill('Finance assistant')
    await page.getByLabel('Description', { exact: true }).fill('Metadata integration')
    await page.locator('#registered-agent-domain').click()
    await page.getByRole('option', { name: 'Finance', exact: true }).click()
    await page.locator('#registered-agent-role').click()
    await page.getByRole('option', { name: 'Lead Data Steward', exact: true }).click()
    await expect(page.getByRole('region', { name: 'MCP permission matrix' })).toBeVisible()
    await page.screenshot({
      path: test.info().outputPath(`matrix-${label}.png`),
      animations: 'disabled',
    })
    await page.getByRole('button', { name: 'Browse all tools' }).click()
    await expect(page.locator('.mcp-tool-row input:checked')).toHaveCount(0)
    // More than the previous 30-entry limit can be deliberately selected and retained.
    const reads = tools.filter((tool) => tool.available && tool.action === 'read')
    for (const permission of reads)
      await page.locator(`[id="registered-agent-${permission.name}"]`).check()
    await page.locator('.settings-content').evaluate((element) => (element.scrollTop = 0))
    await page.screenshot({
      path: test.info().outputPath(`registration-${label}.png`),
      animations: 'disabled',
    })
    expect(
      await page
        .getByRole('dialog', { name: 'Settings', exact: true })
        .evaluate((element) => element.scrollWidth <= element.clientWidth),
    ).toBe(true)
    await page.getByRole('button', { name: 'Register agent', exact: true }).click()
    await expect(page.getByRole('status')).toContainText('registration saved')
    expect(state.saves[0].permissions.sort()).toEqual(reads.map((tool) => tool.name).sort())
    expect(state.saves[0]).not.toHaveProperty('expires_at')
    expect(state.issued).toBe(0)
    await page.getByRole('button', { name: 'Generate credential', exact: true }).click()
    await expect(page.getByLabel('Token lifetime')).toBeFocused()
    await page.getByLabel('Token lifetime').selectOption('permanent')
    await page.getByRole('button', { name: 'Generate token', exact: true }).click()
    await expect(page.getByLabel('New agent credential')).toContainText(
      'mkt_synthetic_one_time_secret',
    )
    expect(state.issued).toBe(1)
    await page.getByRole('button', { name: 'Dismiss token' }).click()
    await page.getByRole('button', { name: 'Rotate token' }).click()
    await page.getByRole('button', { name: 'Confirm rotation' }).click()
    await expect(page.getByLabel('New agent credential')).toContainText(
      'mkt_synthetic_rotated_secret',
    )
    expect(state.records[0].permissions.sort()).toEqual(reads.map((tool) => tool.name).sort())
    expect(state.errors).toEqual([])
  })
}

test('inventory failure shows retry without claiming an empty registry', async ({ page }) => {
  // A failed refresh remains distinguishable from a successful empty inventory.
  const state = await prepareAgents(page)
  state.inventoryError = true
  await page.getByRole('button', { name: 'Overview', exact: true }).click()
  await page
    .getByRole('complementary', { name: 'Settings navigation' })
    .getByRole('button', { name: 'External agents', exact: true })
    .click()
  await expect(page.getByRole('alert')).toContainText('Inventory unavailable')
  await expect(page.getByText('No external agents yet.')).toHaveCount(0)
  state.inventoryError = false
  await page.getByRole('button', { name: 'Retry inventory' }).click()
  await expect(page.getByText('No external agents yet.')).toBeVisible()
})

import { readFileSync } from 'node:fs'
import { expect, test, privateAccessMode } from '../fixtures/browser.mjs'

for (const [label, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-dark', 1536, 1024, 'dark'],
  ['mobile-light', 390, 844, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`documents actual registered MCP access: ${label}`, async ({ page }) => {
    // CI can read the running backend; isolated browser runs use its exported, unmodified reference.
    const reference = process.env.MCP_REFERENCE_PATH
      ? JSON.parse(readFileSync(process.env.MCP_REFERENCE_PATH, 'utf8'))
      : await (await page.request.get('/api/developer/mcp-reference')).json()
    let fail = true
    const writes = []
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.route('**/api/**', (route) => {
      const path = new URL(route.request().url()).pathname
      if (route.request().method() !== 'GET') writes.push(path)
      if (path === '/api/developer/mcp-reference')
        return route.fulfill(
          fail ? { status: 503, json: { detail: 'Temporarily unavailable' } } : { json: reference },
        )
      if (path === '/api/auth/session')
        return route.fulfill({
          json: {
            id: 7,
            username: 'alex',
            role: 'admin',
            firstname: 'Alex',
            lastname: 'Example',
            email: 'alex@example.test',
            roles_and_responsibilities: [],
          },
        })
      return route.fulfill({ json: [] })
    })
    await page.context().grantPermissions(['clipboard-read', 'clipboard-write'])
    await privateAccessMode(page)
    await page.setViewportSize({ width, height })
    await page.goto('/#developer-portal?section=mcp&tool=data_product_create_publication_draft')
    await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
    await expect(page.getByRole('alert')).toContainText('could not be loaded')
    fail = false
    await page.getByRole('button', { name: 'Retry reference' }).click()
    await expect(
      page.getByRole('heading', { name: 'data_product_create_publication_draft', exact: true }),
    ).toBeVisible()
    await expect(page.locator('.mcp-reference article')).toContainText('Lead Data Steward')
    await expect(page.locator('.mcp-reference article')).toContainText(
      'data_product_publish.nominate_owner',
    )
    await page
      .locator('.mcp-reference article')
      .evaluate((element) => element.scrollIntoView({ block: 'start', behavior: 'instant' }))
    await page.screenshot({
      path: test.info().outputPath(`reference-${label}.png`),
      animations: 'disabled',
    })
    await page.getByText('Python connection example', { exact: true }).click()
    await expect(page.getByText('from fastmcp import Client', { exact: false })).toBeVisible()
    await page.getByText('Workflow examples', { exact: true }).click()
    await page.getByRole('button', { name: 'Register a Data Quality Check', exact: true }).click()
    const checkHeading = page.getByRole('heading', {
      name: 'data_quality_create_check',
      exact: true,
    })
    await expect(checkHeading).toBeFocused()
    await page.getByText('Response example', { exact: true }).click()
    const response = page
      .locator('.mcp-reference article details')
      .filter({ has: page.getByText('Response example', { exact: true }) })
    await expect(response.locator('pre code')).toContainText('"check_id": 456')
    await response.scrollIntoViewIfNeeded()
    await page.screenshot({
      path: test.info().outputPath(`response-${label}.png`),
      animations: 'disabled',
    })
    await page.getByText('Read the next page', { exact: true }).click()
    await expect(
      page.getByText('pagination.offset + pagination.returned', { exact: true }),
    ).toBeVisible()
    await page.getByLabel('Search MCP tools', { exact: true }).fill('data_asset_get')
    await page
      .getByRole('navigation', { name: 'MCP tool reference' })
      .getByRole('button', { name: 'data_asset_get', exact: true })
      .click()
    await expect(page.locator('.mcp-reference article')).toContainText(
      'Explicit global metadata read',
    )
    await page.getByText('Input schema', { exact: true }).click()
    await expect(page.locator('.mcp-reference article')).toContainText('asset_id')
    await page.getByRole('button', { name: 'Copy MCP request', exact: true }).click()
    await expect(page.getByRole('button', { name: 'Copied', exact: true })).toBeVisible()
    const download = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Export MCP reference', exact: true }).click()
    expect((await download).suggestedFilename()).toBe('marketplace-mcp-reference.json')
    // Copy the backend's mixed-selector example rather than synthesizing a self-edge.
    await page.getByLabel('Search MCP tools', { exact: true }).fill('data_asset_update_lineage')
    await page
      .getByRole('navigation', { name: 'MCP tool reference' })
      .getByRole('button', { name: 'data_asset_update_lineage', exact: true })
      .click()
    await expect(page.locator('.mcp-reference article')).toContainText('data_asset_get_lineage')
    await page.getByRole('button', { name: 'Copy MCP request', exact: true }).click()
    await expect(page.getByRole('button', { name: 'Copied', exact: true })).toBeVisible()
    const request = JSON.parse(await page.evaluate(() => navigator.clipboard.readText()))
    expect(request.params.arguments.input).toMatchObject({
      source: { asset_id: 123 },
      target: { qualified_name: 'finance.reporting.accounts', source_system_id: 7 },
      confirmed: true,
    })
    await page.getByLabel('Search MCP tools', { exact: true }).fill('data_issue_get')
    await expect(
      page
        .getByRole('navigation', { name: 'MCP tool reference' })
        .getByRole('button', { name: 'data_issue_get', exact: true }),
    ).toBeVisible()
    await page.getByLabel('Available to independent agents').check()
    await expect(
      page
        .getByRole('navigation', { name: 'MCP tool reference' })
        .getByRole('button', { name: 'data_issue_get', exact: true }),
    ).toHaveCount(0)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    expect(writes).toEqual([])
    expect(errors).toEqual([])
  })
}

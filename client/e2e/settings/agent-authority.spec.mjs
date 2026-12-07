import { privateAccessMode } from '../fixtures/browser.mjs'
import { expect, test } from '@playwright/test'

import { readFileSync } from 'node:fs'

// Use actual server metadata; browser transport remains isolated from live agent configuration.
const tools = JSON.parse(
  readFileSync(new URL('../fixtures/mcp-permission-catalog.json', import.meta.url), 'utf8'),
)

async function selectCategory(page, label) {
  // Compact layouts use the same catalog through the existing accessible select control.
  const nav = page.getByRole('navigation', { name: 'MCP tool categories' }).first()
  if (await nav.isVisible())
    await nav.getByRole('button', { name: new RegExp('^' + label) }).click()
  else {
    await page.locator('#agent-category').click()
    await page.getByRole('option', { name: new RegExp('^' + label) }).click()
  }
}

for (const [name, width, height, theme] of [
  ['desktop-light', 1536, 1100, 'light'],
  ['desktop-dark', 1536, 1100, 'dark'],
  ['tablet-light', 900, 1100, 'light'],
  ['mobile-light', 390, 844, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`configures independent agent authority: ${name}`, async ({ page }) => {
    // The real settings form receives deterministic API transport; backend tests enforce actual policy.
    await page.setViewportSize({ width, height })
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    // Settings must render its registered controls and icons without Vue resolution warnings.
    page.on('console', (message) => {
      if (message.type() === 'warning' && message.text().includes('[Vue warn]'))
        errors.push(message.text())
    })
    let records = []
    const saved = []
    const now = '2026-10-21T12:00:00'
    await page.route('**/api/**', async (route) => {
      const path = new URL(route.request().url()).pathname
      const method = route.request().method()
      if (path === '/api/auth/session')
        return route.fulfill({
          json: {
            id: 7,
            username: 'alex',
            firstname: 'Alex',
            lastname: 'Example',
            email: 'alex@example.test',
            role: 'admin',
            roles_and_responsibilities: [],
          },
        })
      if (path === '/api/domains')
        return route.fulfill({
          json: [
            { id: 2, name: 'Customer', description: 'Customer data', functional_owner_id: 7 },
            { id: 3, name: 'Finance', description: 'Finance data', functional_owner_id: 7 },
          ],
        })
      if (path.endsWith('/external-agent-tokens/tools')) return route.fulfill({ json: tools })
      if (path.endsWith('/external-agent-tokens/audit')) return route.fulfill({ json: [] })
      if (path === '/api/admin/external-agent-tokens') {
        if (method === 'POST') {
          const data = route.request().postDataJSON()
          saved.push(data)
          const item = {
            ...data,
            id: 1,
            agent_id: 11,
            token_prefix: 'mkt_example',
            created_by_id: 7,
            revoked_at: null,
            created_at: now,
            updated_at: now,
          }
          records = [item]
          return route.fulfill({
            status: 201,
            json: { ...item, token: 'mkt_ui_fixture_not_a_real_credential' },
          })
        }
        return route.fulfill({ json: records })
      }
      if (path.endsWith('/1/configuration')) {
        records = [{ ...records[0], ...route.request().postDataJSON() }]
        return route.fulfill({ json: records[0] })
      }
      if (path.endsWith('/1/rotate')) {
        records = [
          { ...records[0], revoked_at: now },
          { ...records[0], id: 2, revoked_at: null },
        ]
        return route.fulfill({ json: { ...records[1], token: 'mkt_rotated_ui_fixture' } })
      }
      if (path === '/api/authorization/capabilities') return route.fulfill({ json: {} })
      return route.fulfill({ json: [] })
    })
    await privateAccessMode(page)
    await page.goto('/#discover')
    await page.evaluate((mode) => {
      document.documentElement.dataset.theme = mode
    }, theme)
    await page.locator('summary[aria-label="alex\'s profile"]').click()
    await page.getByRole('link', { name: 'Settings', exact: true }).click()
    await page
      .getByRole('complementary', { name: 'Settings navigation' })
      .getByRole('button', { name: 'External agents', exact: true })
      .click()
    const dialog = page.getByRole('dialog', { name: 'Settings', exact: true })
    await expect(dialog.getByText('No external agents yet.', { exact: false })).toBeVisible()
    await expect(dialog.locator('.settings-empty svg')).toBeVisible()
    await dialog
      .locator('.settings-empty')
      .screenshot({ path: test.info().outputPath(`empty-agents-${name}.png`) })
    await page.getByLabel('Agent name', { exact: true }).fill('Customer governance assistant')
    await page
      .getByLabel('Description', { exact: true })
      .fill('Discover customer metadata and inspect recorded lineage within the Customer domain.')
    await page.locator('#agent-domain').click()
    await page.getByRole('option', { name: 'Customer', exact: true }).click()
    await page.locator('#agent-role').click()
    await page.getByRole('option', { name: 'Steward', exact: true }).click()
    await page.getByLabel('Token lifetime').selectOption('permanent')
    await expect(page.locator('#agent-data_asset_search')).not.toBeChecked()
    await expect(page.locator('#agent-use_case_create')).not.toBeChecked()
    await expect(page.locator('#agent-data_management_search')).not.toBeChecked()
    await expect(page.locator('#agent-data_management_list_governance_gaps')).not.toBeChecked()
    await expect(page.locator('#agent-data_product_list_access_requests')).not.toBeChecked()
    await selectCategory(page, 'Discovery')
    const discoveryBulk = page.getByRole('checkbox', {
      name: 'Select all in Discovery',
      exact: true,
    })
    await discoveryBulk.check()
    await expect(page.locator('#agent-data_management_search')).toBeChecked()
    await discoveryBulk.uncheck()
    await expect(page.locator('#agent-data_management_search')).not.toBeChecked()
    await selectCategory(page, 'All tools')
    await expect(
      page.locator('[id="agent-data_product_execute_access_request.prepare"]'),
    ).not.toBeChecked()
    await expect(
      page.locator('[id="agent-data_product_execute_access_request.submit"]'),
    ).not.toBeChecked()
    // Individual explicit selections remain unchanged after replacing global enable-all controls.
    for (const permission of [
      'business_term_get',
      'business_term_search',
      'data_asset_get',
      'data_asset_get_lineage',
      'data_asset_search',
      'data_management_list_governance_gaps',
      'data_management_search',
      'data_product_list_access_requests',
      'data_product_search',
      'source_system_get',
      'source_system_search',
      'use_case_create',
      'use_case_get',
    ])
      await page.locator(`[id="agent-${permission}"]`).check()
    await page.locator('#agent-role').focus()
    await expect(page.locator('#agent-role')).toBeFocused()
    await page.locator('#agent-role').hover()
    await dialog.locator('.settings-content').evaluate((element) => {
      element.scrollTop = 0
    })
    expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
      true,
    )
    await page.screenshot({ path: `test-results/agent-authority-${name}.png`, fullPage: false })
    await page
      .locator('.mcp-tools-workspace')
      .evaluate((element) => element.scrollIntoView({ block: 'start' }))
    await page.screenshot({
      path: `test-results/agent-authority-tools-${name}.png`,
      fullPage: false,
    })
    await page.getByRole('button', { name: 'Generate token', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Your token is ready' })).toBeVisible()
    expect(saved[0]).toMatchObject({
      domain_id: 2,
      domain_role: 'steward',
      enabled: true,
      permissions: [
        'business_term_get',
        'business_term_search',
        'data_asset_get',
        'data_asset_get_lineage',
        'data_asset_search',
        'data_management_list_governance_gaps',
        'data_management_search',
        'data_product_list_access_requests',
        'data_product_search',
        'source_system_get',
        'source_system_search',
        'use_case_create',
        'use_case_get',
      ],
    })
    await page.getByRole('button', { name: 'Dismiss token' }).click()
    await page.getByRole('button', { name: 'Configure access' }).click()
    await expect(page.locator('#edit-1-use_case_create')).toBeChecked()
    await page.locator('#edit-1-use_case_create').uncheck()
    await page.locator('#edit-1-role').click()
    await page.getByRole('option', { name: 'Lead Data Steward', exact: true }).click()
    await page.locator('#edit-1-enabled').uncheck()
    await page.getByRole('button', { name: 'Save changes' }).click()
    await expect(page.locator('.settings-agent')).toContainText('Disabled')
    await page.getByRole('button', { name: 'Configure access' }).click()
    await expect(page.locator('#edit-1-use_case_create')).not.toBeChecked()
    await page.locator('#edit-1-enabled').check()
    await page.getByRole('button', { name: 'Save changes' }).click()
    await page.getByRole('button', { name: 'Rotate token' }).click()
    await page.getByRole('button', { name: 'Confirm rotation' }).click()
    await expect(page.locator('.settings-secret')).toContainText('mkt_rotated_ui_fixture')
    await page.getByRole('button', { name: 'Dismiss token' }).click()
    await page.reload()
    await page.locator('summary[aria-label="alex\'s profile"]').click()
    await page.getByRole('link', { name: 'Settings', exact: true }).click()
    await page
      .getByRole('complementary', { name: 'Settings navigation' })
      .getByRole('button', { name: 'External agents', exact: true })
      .click()
    await expect(page.locator('.settings-inventory')).toContainText('lead data steward')
    expect(errors).toEqual([])
  })
}

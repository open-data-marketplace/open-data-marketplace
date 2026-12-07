import { readFileSync } from 'node:fs'
import { expect, test, privateAccessMode } from '../fixtures/browser.mjs'

const tools = JSON.parse(
  readFileSync(new URL('../fixtures/mcp-permission-catalog.json', import.meta.url), 'utf8'),
)

async function prepare(page) {
  // Synthetic transport persists only in this test; no live configuration or credential is changed.
  let record = {
    id: 71,
    agent_id: 71,
    name: 'Customer insights assistant',
    description: 'Authorized metadata investigation',
    domain_id: 11,
    domain_role: 'reader',
    enabled: true,
    permissions: [
      'data_management_search',
      'business_term_get',
      'use_case_get',
      'data_product_get',
    ],
    token_prefix: 'mkt_synthetic',
    created_by_id: 7,
    expires_at: null,
    revoked_at: null,
    created_at: '2026-10-31T12:00:00',
    updated_at: '2026-10-31T12:00:00',
  }
  const saves = []
  let fail = false
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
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
          { id: 11, name: 'Customer', description: 'Customer metadata', functional_owner_id: 7 },
        ],
      })
    if (path.endsWith('/external-agent-tokens/tools')) return route.fulfill({ json: tools })
    if (path.endsWith('/external-agent-tokens/audit')) return route.fulfill({ json: [] })
    if (path === '/api/admin/external-agent-tokens') return route.fulfill({ json: [record] })
    if (path.endsWith('/71/configuration')) {
      saves.push(route.request().postDataJSON())
      if (fail)
        return route.fulfill({
          status: 503,
          json: { detail: 'Configuration unavailable; retry later.' },
        })
      record = { ...record, ...saves.at(-1) }
      return route.fulfill({ json: record })
    }
    return route.fulfill({ json: [] })
  })
  await privateAccessMode(page)
  await page.goto('/#discover')
  await page.locator('summary[aria-label="alex\'s profile"]').click()
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  await page
    .getByRole('complementary', { name: 'Settings navigation' })
    .getByRole('button', { name: 'External agents', exact: true })
    .click()
  await page.getByRole('button', { name: 'Configure access', exact: true }).click()
  return {
    saves,
    errors,
    record: () => record,
    fail: () => {
      fail = true
    },
  }
}

async function category(page, name) {
  const nav = page.getByRole('navigation', { name: 'MCP tool categories' })
  if (await nav.isVisible()) await nav.getByRole('button', { name: new RegExp('^' + name) }).click()
  else {
    await page.locator('#edit-71-category').click()
    await page.getByRole('option', { name: new RegExp('^' + name) }).click()
  }
}

for (const [label, width, height, theme] of [
  ['1536-light', 1536, 1024, 'light'],
  ['1440-light', 1440, 900, 'light'],
  ['1280-light', 1280, 800, 'light'],
  ['1024-light', 1024, 768, 'light'],
  ['1920-light', 1920, 1080, 'light'],
  ['1536-dark', 1536, 1024, 'dark'],
  ['390-dark', 390, 844, 'dark'],
]) {
  test(`compact MCP selector saves the exact draft: ${label}`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    const state = await prepare(page)
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
      document.documentElement.style.colorScheme = value
    }, theme)
    const editor = page.locator('.settings-configuration')
    await expect(editor.getByRole('heading', { name: 'Allowed MCP tools' })).toBeVisible()
    await page.screenshot({
      path: `test-results/mcp-permissions-editor-${label}.png`,
      fullPage: false,
      animations: 'disabled',
    })
    await category(page, 'Discovery')
    await expect(editor.locator('#edit-71-data_management_search')).toBeChecked()
    await page.screenshot({
      path: `test-results/mcp-permissions-discovery-${label}.png`,
      fullPage: false,
      animations: 'disabled',
    })
    const partial = editor.getByRole('checkbox', { name: 'Select all in Discovery', exact: true })
    await expect(partial).toHaveJSProperty('indeterminate', true)
    await page.screenshot({
      path: `test-results/mcp-permissions-partial-${label}.png`,
      fullPage: false,
      animations: 'disabled',
    })
    if (width >= 1280) {
      const height = await editor
        .locator('.mcp-tool-row')
        .first()
        .evaluate((row) => row.getBoundingClientRect().height)
      expect(height).toBeGreaterThanOrEqual(44)
      expect(height).toBeLessThanOrEqual(50)
    }
    await editor.getByRole('searchbox', { name: 'Search MCP tools' }).fill('business_term_search')
    await editor.locator('#edit-71-business_term_search').check()
    await expect(editor.getByRole('searchbox', { name: 'Search MCP tools' })).toHaveValue(
      'business_term_search',
    )
    await page.screenshot({
      path: `test-results/mcp-permissions-search-${label}.png`,
      fullPage: false,
      animations: 'disabled',
    })
    await category(page, 'Data quality')
    await expect(editor.getByText('No MCP tools match your search.')).toBeVisible()
    await editor.getByRole('button', { name: 'Clear filters', exact: true }).click()
    await category(page, 'Data quality')
    await page.screenshot({
      path: `test-results/mcp-permissions-quality-${label}.png`,
      fullPage: false,
      animations: 'disabled',
    })
    await category(page, 'Discovery')
    await editor.locator('#edit-71-use_case_get').uncheck()
    await editor.getByRole('button', { name: /^Enabled \d/ }).click()
    await expect(editor.locator('#edit-71-business_term_search')).toBeChecked()
    await page.screenshot({
      path: `test-results/mcp-permissions-enabled-${label}.png`,
      fullPage: false,
      animations: 'disabled',
    })
    await editor
      .getByRole('button', { name: 'View Search business terms details', exact: true })
      .click()
    await expect(
      editor.getByRole('region', { name: 'Search business terms', exact: true }),
    ).toBeVisible()
    await page.screenshot({
      path: `test-results/mcp-permissions-details-${label}.png`,
      fullPage: false,
      animations: 'disabled',
    })
    await editor.locator('.mcp-tool-details').press('Escape')
    await expect(
      editor.getByRole('button', { name: 'View Search business terms details', exact: true }),
    ).toBeFocused()
    await editor.getByRole('button', { name: 'Review permissions', exact: true }).click()
    await expect(editor.getByRole('region', { name: 'Selected MCP permissions' })).toContainText(
      'business_term_search',
    )
    await page.screenshot({
      path: `test-results/mcp-permissions-review-${label}.png`,
      fullPage: false,
      animations: 'disabled',
    })
    await editor.getByRole('button', { name: 'Back to tools', exact: true }).click()
    expect(
      await page
        .getByRole('dialog', { name: 'Settings', exact: true })
        .evaluate((element) => element.scrollWidth <= element.clientWidth),
    ).toBe(true)
    await page.getByRole('button', { name: 'Save changes', exact: true }).click()
    await expect(page.getByRole('status')).toContainText('Agent configuration saved')
    expect(state.saves).toHaveLength(1)
    expect(state.saves[0].permissions).toEqual([
      'business_term_get',
      'business_term_search',
      'data_management_search',
      'data_product_get',
    ])
    await page.getByRole('button', { name: 'Configure access', exact: true }).click()
    await expect(editor.locator('#edit-71-business_term_search')).toBeChecked()
    await expect(editor.locator('#edit-71-use_case_get')).not.toBeChecked()
    await page.reload()
    await page.locator('summary[aria-label="alex\'s profile"]').click()
    await page.getByRole('link', { name: 'Settings', exact: true }).click()
    await page
      .getByRole('complementary', { name: 'Settings navigation' })
      .getByRole('button', { name: 'External agents', exact: true })
      .click()
    await page.getByRole('button', { name: 'Configure access', exact: true }).click()
    await expect(editor.locator('#edit-71-business_term_search')).toBeChecked()
    expect(state.errors).toEqual([])
  })
}

test('cancel, discard protection, and failed-save recovery preserve security selections', async ({
  page,
}) => {
  const state = await prepare(page)
  const editor = page.locator('.settings-configuration')
  await editor.locator('#edit-71-business_term_search').check()
  await page.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(page.getByRole('dialog', { name: 'Discard unsaved changes?' })).toBeVisible()
  await page.getByRole('button', { name: 'Discard changes', exact: true }).click()
  expect(state.saves).toHaveLength(0)
  await page.getByRole('button', { name: 'Configure access', exact: true }).click()
  await expect(editor.locator('#edit-71-business_term_search')).not.toBeChecked()
  await editor.locator('#edit-71-business_term_search').check()
  state.fail()
  await page.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('Configuration unavailable')
  await expect(editor.locator('#edit-71-business_term_search')).toBeChecked()
  expect(state.saves).toHaveLength(1)
  expect(state.record().permissions).not.toContain('business_term_search')
  await page.getByRole('button', { name: 'Close settings' }).click()
  await expect(page.getByRole('dialog', { name: 'Discard unsaved changes?' })).toBeVisible()
})

test('Data Issue creation is an explicit, independently saved action grant', async ({ page }) => {
  // A new mutation appears from server metadata and never enters an existing agent allowlist automatically.
  await page.setViewportSize({ width: 1536, height: 1024 })
  const state = await prepare(page)
  await category(page, 'Issues & workflows')
  await page.getByRole('searchbox', { name: 'Search MCP tools' }).fill('data_issue_create')
  const checkbox = page.getByRole('checkbox', { name: 'Create data issue', exact: true })
  await expect(checkbox).not.toBeChecked()
  const row = page.locator('.mcp-tool-row').filter({ has: checkbox })
  await expect(row).toContainText('ACTION')
  await expect(row).toContainText('Assigned domain')
  await row.getByRole('button', { name: 'View Create data issue details' }).click()
  await expect(page.locator('.mcp-tool-details')).toContainText('Steward')
  await expect(page.locator('.mcp-tool-details')).toContainText('request_key')
  await page.screenshot({
    path: 'test-results/data-issue-create-permission-details.png',
    animations: 'disabled',
  })
  await page.keyboard.press('Escape')
  await checkbox.check()
  await page.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect.poll(() => state.saves.length).toBe(1)
  expect(state.saves[0].permissions).toEqual(expect.arrayContaining(['data_issue_create']))
  expect(state.saves[0].permissions).toHaveLength(5)
  await page.getByRole('button', { name: 'Configure access', exact: true }).click()
  await category(page, 'Issues & workflows')
  await page.getByRole('searchbox', { name: 'Search MCP tools' }).fill('data_issue_create')
  await expect(checkbox).toBeChecked()
  expect(state.errors).toEqual([])
})

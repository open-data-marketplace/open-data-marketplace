import { readFile, mkdir } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'
const fixturePath = process.env.MARKETPLACE_CDE_FIXTURE
const output = path.resolve('../docs/design/implemented/mcp-cde')
let fixture
test.skip(!fixturePath, 'requires isolated prepare_cde_ui fixture')
test.beforeAll(async () => {
  // Real users, public Terms and domain/enterprise CDEs come from the existing guarded test helper.
  if (fixturePath) fixture = JSON.parse(await readFile(fixturePath, 'utf8'))
  await mkdir(output, { recursive: true })
})
async function session(browser, viewport = { width: 1536, height: 1100 }, dark = false) {
  // Only a signed-in administrator may configure independent agent credentials.
  const context = await browser.newContext({ viewport, colorScheme: dark ? 'dark' : 'light' })
  await context.addCookies([
    {
      name: 'marketplace_session',
      value: fixture.sessions.admin,
      domain: '127.0.0.1',
      path: '/',
      httpOnly: true,
      sameSite: 'Lax',
    },
  ])
  const page = await context.newPage()
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  await page.addInitScript(
    (theme) => localStorage.setItem('marketplace-appearance', theme),
    dark ? 'dark' : 'light',
  )
  await page.goto('/#discover')
  await page.locator('details.profile-menu > summary').click()
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  await page
    .getByRole('complementary', { name: 'Settings navigation' })
    .getByRole('button', { name: 'External agents', exact: true })
    .click()
  await expect(page.locator('#agent-search_critical_data_elements')).toBeVisible()
  return { context, page, errors }
}
async function shot(page, name, selector = '#agent-search_critical_data_elements') {
  // Capture the settings tool catalogue only when no reusable credential is visible.
  await expect(page.locator('.settings-secret')).toHaveCount(0)
  await page.locator(selector).scrollIntoViewIfNeeded()
  await page.screenshot({ path: path.join(output, name) })
}
async function message(page, headers, body) {
  // Streamable HTTP may return either JSON or an SSE frame; use the actual mounted MCP endpoint.
  const response = await page.request.post('/api/mcp/', { headers, data: body })
  expect(response.status()).toBe(200)
  const text = await response.text()
  const result = response.headers()['content-type']?.startsWith('application/json')
    ? JSON.parse(text)
    : JSON.parse(
        text
          .split('\n')
          .find((line) => line.startsWith('data: '))
          .slice(6),
      )
  return { response, result }
}
test('Settings grants a new CDE tool only after explicit selection and real MCP calls honor it', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser)
  try {
    await expect(page.locator('#agent-search_critical_data_elements')).not.toBeChecked()
    await shot(page, 'external-agents-cde-default-denied.png')
    await page.locator('#agent-name').fill(`CDE MCP walkthrough ${Date.now()}`)
    await page.locator('#agent-description').fill('Read-only CDE discovery in the test domain.')
    await page.locator('#agent-domain').click()
    await page.getByRole('option', { name: 'Customer Analytics', exact: false }).first().click()
    await page.locator('#agent-lifetime').selectOption('permanent')
    const createdResponse = page.waitForResponse(
      (r) =>
        r.url().endsWith('/api/admin/external-agent-tokens') && r.request().method() === 'POST',
    )
    await page.getByRole('button', { name: 'Generate token', exact: true }).click()
    const created = await (await createdResponse).json()
    const secret = created.token
    await page.getByRole('button', { name: 'Dismiss token', exact: true }).click()
    const headers = {
      Accept: 'application/json, text/event-stream',
      Authorization: `Bearer ${secret}`,
      'X-Marketplace-CSRF': '1',
    }
    const initialized = await message(page, headers, {
      jsonrpc: '2.0',
      id: 1,
      method: 'initialize',
      params: {
        protocolVersion: '2024-11-05',
        capabilities: {},
        clientInfo: { name: 'cde-test', version: '1' },
      },
    })
    headers['Mcp-Session-Id'] = initialized.response.headers()['mcp-session-id']
    await page.request.post('/api/mcp/', {
      headers,
      data: { jsonrpc: '2.0', method: 'notifications/initialized' },
    })
    const input = { query: 'reporting', limit: 20 }
    const call = async () =>
      (
        await message(page, headers, {
          jsonrpc: '2.0',
          id: 2,
          method: 'tools/call',
          params: { name: 'search_critical_data_elements', arguments: { input } },
        })
      ).result.result
    expect((await call()).isError).toBe(true)
    await page
      .locator('.settings-agent')
      .filter({ hasText: created.name })
      .getByRole('button', { name: 'Configure access', exact: true })
      .click()
    const grant = `#edit-${created.id}-search_critical_data_elements`
    await page.locator(grant).check()
    await shot(page, 'external-agents-cde-grant-selected.png', grant)
    await page.getByRole('button', { name: 'Save configuration', exact: true }).click()
    await expect(page.locator('.settings-configuration')).toHaveCount(0)
    const found = await call()
    expect(found.isError).not.toBe(true)
    expect(found.structuredContent.pagination.total).toBe(11)
    expect(
      found.structuredContent.items.every(
        (item) => item.scope === 'DOMAIN' && item.domain_id === created.domain_id,
      ),
    ).toBe(true)
    expect(
      found.structuredContent.items.every((item) => item.url.includes('#critical-data-elements/')),
    ).toBe(true)
    const listed = (
      await message(page, headers, { jsonrpc: '2.0', id: 3, method: 'tools/list', params: {} })
    ).result.result.tools
    expect(listed.some((tool) => tool.name === 'search_critical_data_elements')).toBe(true)
    expect(errors).toEqual([])
    // Revoke the test credential without writing its one-time value to screenshots, logs or artifacts.
    const removed = await page.request.delete(`/api/admin/external-agent-tokens/${created.id}`, {
      headers: { 'X-Marketplace-CSRF': '1' },
    })
    expect(removed.ok()).toBe(true)
  } finally {
    await context.close()
  }
})
test('external-agent CDE catalogue supports mobile and dark settings', async ({ browser }) => {
  for (const [name, viewport, dark] of [
    ['tablet', { width: 820, height: 1180 }, false],
    ['mobile', { width: 390, height: 844 }, false],
    ['dark', { width: 1536, height: 1100 }, true],
  ]) {
    const { context, page, errors } = await session(browser, viewport, dark)
    try {
      await expect(page.locator('#agent-search_critical_data_elements')).not.toBeChecked()
      await shot(page, `external-agents-cde-${name}.png`)
      expect(
        await page.locator('.settings-content').evaluate((el) => el.scrollWidth <= el.clientWidth),
      ).toBe(true)
      expect(errors).toEqual([])
    } finally {
      await context.close()
    }
  }
})

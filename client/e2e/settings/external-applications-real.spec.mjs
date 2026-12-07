import { expect, test } from '@playwright/test'
import { readFileSync } from 'node:fs'

const path = process.env.DATA_PRODUCT_PUBLICATION_FIXTURES
const fixture = path ? JSON.parse(readFileSync(path, 'utf8')) : null
const headers = { 'X-Marketplace-CSRF': '1' }
test.skip(!fixture, 'Requires an isolated seeded MySQL development application.')

async function openSettings(page, section) {
  // Both identity types remain under the existing human-administrator Settings workflow.
  await page.goto('/#discover')
  await page.locator('summary[aria-label$="profile"]').click()
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  await page
    .getByRole('complementary', { name: 'Settings navigation' })
    .getByRole('button', { name: section, exact: true })
    .click()
}
async function capture(page, name) {
  // Screenshot evidence preserves the one-time reveal layout while masking every plaintext credential.
  await page.screenshot({
    path: `test-results/external-applications/${name}.png`,
    animations: 'disabled',
    mask: [page.locator('.settings-secret code')],
  })
}
async function createToken(page, card, application, permanent = false) {
  // Use an explicit expiring lifetime through the same local-time controls as agent credentials.
  await card.getByRole('button', { name: 'Generate token', exact: true }).click()
  if (permanent) {
    await page.locator('#application-token-lifetime').selectOption('permanent')
    await expect(page.locator('#application-token-expiry')).toHaveCount(0)
  } else await page.locator('#application-token-expiry').fill('2099-01-02T12:00')
  const response = page.waitForResponse(
    (value) =>
      value.url().endsWith(`/api/admin/external-applications/${application}/tokens`) &&
      value.request().method() === 'POST',
  )
  await card
    .locator('.settings-expiry-editor')
    .getByRole('button', { name: 'Generate token', exact: true })
    .click()
  const result = await response
  expect(result.status()).toBe(201)
  await expect(page.locator('.settings-secret')).toBeVisible()
  return await result.json()
}
async function tokenRead(page, token) {
  // Stored-release retrieval proves current credential validity without giving unrelated catalogue access.
  return page.request.get(`/api/data-products/${fixture.products.steward_v1}/releases/1.1.0`, {
    headers: { Authorization: `Bearer ${token}` },
  })
}

for (const [label, width, height, theme] of [
  ['desktop-light', 1440, 900, 'light'],
  ['wide-light', 1920, 1080, 'light'],
  ['desktop-dark', 1440, 900, 'dark'],
  ['tablet-light', 900, 1100, 'light'],
  ['mobile-light', 390, 844, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`real application registry and secure credentials: ${label}`, async ({ page, context }) => {
    test.setTimeout(120000)
    await page.setViewportSize({ width, height })
    await context.grantPermissions(['clipboard-read', 'clipboard-write'])
    const consoleErrors = [],
      failedRequests = []
    page.on('pageerror', (error) => consoleErrors.push(error.message))
    const consoleDiagnostics = []
    page.on('console', (entry) => {
      if (entry.type() === 'error') consoleDiagnostics.push(entry.text())
    })
    page.on('requestfailed', (request) => failedRequests.push(request.url()))
    expect(
      (
        await page.request.post('/api/auth/login', { headers, data: fixture.users.publisher })
      ).status(),
    ).toBe(200)
    const domain = await (await page.request.get(`/api/domains/${fixture.domain_id}`)).json()
    await openSettings(page, 'External apps')
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    const panel = page.locator('section[aria-labelledby="external-applications-title"]')
    await expect(panel.getByText('No external applications yet.', { exact: false })).toBeVisible()
    await expect(panel.locator('.mcp-permissions')).toHaveCount(0)
    await capture(page, `empty-${label}`)
    // Native required controls prevent registration before name, purpose and domain exist.
    await panel.getByRole('button', { name: 'Create application', exact: true }).click()
    expect(
      await page
        .locator('#external-application-name')
        .evaluate((element) => element.validity.valueMissing),
    ).toBe(true)
    const name = `Pipeline ${label} ${Date.now()}`
    await page.locator('#external-application-name').fill(name)
    await page
      .locator('#external-application-description')
      .fill('Validated publication pipeline for this accountable Data Domain.')
    await page.locator('#external-application-domain').click()
    await page.getByRole('option', { name: domain.name, exact: true }).click()
    // A recoverable validation error keeps every entered field; the retry uses the real API.
    await page.route('**/api/admin/external-applications', async (route) => {
      if (route.request().method() === 'POST')
        return route.fulfill({
          status: 422,
          json: { detail: 'Registration failed. Review the accountable Data Domain and retry.' },
        })
      return route.continue()
    })
    await panel.getByRole('button', { name: 'Create application', exact: true }).click()
    await expect(panel.getByRole('alert')).toContainText('Registration failed')
    await expect(page.locator('#external-application-name')).toHaveValue(name)
    await capture(page, `validation-${label}`)
    await page.unroute('**/api/admin/external-applications')
    let release
    await page.route('**/api/admin/external-applications', async (route) => {
      if (route.request().method() !== 'POST') return route.continue()
      const response = await route.fetch()
      release = () => route.fulfill({ response })
    })
    const creation = page.waitForResponse(
      (response) =>
        response.url().endsWith('/api/admin/external-applications') &&
        response.request().method() === 'POST',
    )
    await panel.getByRole('button', { name: 'Create application', exact: true }).click()
    await expect(panel.getByRole('button', { name: 'Saving…', exact: true })).toBeDisabled()
    await expect.poll(() => !!release).toBe(true)
    await release()
    const created = await creation
    expect(created.status()).toBe(201)
    const application = await created.json()
    expect(application.tokens).toEqual([])
    await page.unroute('**/api/admin/external-applications')
    let card = panel.getByRole('article', { name, exact: true })
    await expect(card).toContainText('Data Product publication API')
    await capture(page, `registered-${label}`)
    const token = await createToken(page, card, application.id)
    await page.getByRole('button', { name: 'Copy token', exact: true }).click()
    await expect(page.getByRole('button', { name: 'Copied', exact: true })).toBeVisible()
    expect(
      await page.evaluate(
        async (secret) => (await navigator.clipboard.readText()) === secret,
        token.token,
      ),
    ).toBe(true)
    expect(
      await page.evaluate(
        (secret) => JSON.stringify([localStorage, sessionStorage]).includes(secret),
        token.token,
      ),
    ).toBe(false)
    await capture(page, `token-${label}`)
    await page.getByRole('button', { name: 'Dismiss token', exact: true }).click()
    await expect(page.locator('.settings-secret')).toHaveCount(0)
    expect((await tokenRead(page, token.token)).status()).toBe(200)
    expect(
      (
        await page.request.get('/api/domains', {
          headers: { Authorization: `Bearer ${token.token}` },
        })
      ).status(),
    ).toBe(401)
    const tokenCard = card.locator('.application-token').filter({ hasText: token.token_prefix })
    await tokenCard.getByRole('button', { name: 'Change expiry', exact: true }).click()
    await page.locator('#application-token-expiry').fill('2099-02-03T12:00')
    await card.getByRole('button', { name: 'Save expiry', exact: true }).click()
    await expect(card).toContainText('2099')
    await tokenCard.getByRole('button', { name: 'Rotate token', exact: true }).click()
    const rotation = page.waitForResponse(
      (value) =>
        value.url().endsWith(`/tokens/${token.id}/rotate`) && value.request().method() === 'POST',
    )
    await card.getByRole('button', { name: 'Confirm rotate', exact: true }).click()
    const rotatedResponse = await rotation
    expect(rotatedResponse.status()).toBe(201)
    const rotated = await rotatedResponse.json()
    await expect(page.locator('.settings-secret')).toBeVisible()
    expect((await tokenRead(page, token.token)).status()).toBe(401)
    expect((await tokenRead(page, rotated.token)).status()).toBe(200)
    await capture(page, `rotated-${label}`)
    await page.getByRole('button', { name: 'Dismiss token', exact: true }).click()
    const replacementCard = card
      .locator('.application-token')
      .filter({ hasText: rotated.token_prefix })
    await replacementCard.getByRole('button', { name: 'Revoke token', exact: true }).click()
    await card.getByRole('button', { name: 'Confirm revoke', exact: true }).click()
    await expect(replacementCard).toContainText('Revoked')
    expect((await tokenRead(page, rotated.token)).status()).toBe(401)
    const expiring = await createToken(page, card, application.id, label === 'desktop-light')
    await page.getByRole('button', { name: 'Dismiss token', exact: true }).click()
    const expiringCard = card
      .locator('.application-token')
      .filter({ hasText: expiring.token_prefix })
    await expiringCard.getByRole('button', { name: 'Expire now', exact: true }).click()
    await card.getByRole('button', { name: 'Confirm expire', exact: true }).click()
    await expect(expiringCard).toContainText('Expired')
    expect((await tokenRead(page, expiring.token)).status()).toBe(401)
    await capture(page, `expired-${label}`)
    await expiringCard.getByRole('button', { name: 'Delete token entry', exact: true }).click()
    await card.getByRole('button', { name: 'Confirm delete token', exact: true }).click()
    await expect(expiringCard).toHaveCount(0)
    const active = await createToken(page, card, application.id)
    await page.getByRole('button', { name: 'Dismiss token', exact: true }).click()
    // Disabling and re-enabling the stable registration affects all still-active credentials immediately.
    await card.getByRole('button', { name: 'Edit application', exact: true }).click()
    await page.locator('#external-application-name').fill(`${name} updated`)
    await page.locator('#external-application-enabled').uncheck()
    await panel.getByRole('button', { name: 'Save application', exact: true }).click()
    card = panel.getByRole('article', { name: `${name} updated`, exact: true })
    await expect(card.getByText('Disabled', { exact: true }).first()).toBeVisible()
    expect((await tokenRead(page, active.token)).status()).toBe(401)
    await capture(page, `disabled-${label}`)
    await card.getByRole('button', { name: 'Edit application', exact: true }).click()
    await page.locator('#external-application-enabled').check()
    await panel.getByRole('button', { name: 'Save application', exact: true }).click()
    await expect(card.getByText('Enabled', { exact: true })).toBeVisible()
    expect((await tokenRead(page, active.token)).status()).toBe(200)
    await card.getByRole('button', { name: 'Delete application', exact: true }).click()
    await capture(page, `delete-${label}`)
    await card.getByRole('button', { name: 'Confirm delete', exact: true }).click()
    await expect(card).toHaveCount(0)
    expect((await tokenRead(page, active.token)).status()).toBe(401)
    await expect(panel.getByText('No external applications yet.', { exact: false })).toBeVisible()
    // The existing External Agents UI and MCP selector remain available with the same controls.
    await page
      .getByRole('complementary', { name: 'Settings navigation' })
      .getByRole('button', { name: 'External agents', exact: true })
      .click()
    await expect(page.locator('.mcp-permissions')).toBeVisible()
    await capture(page, `agents-${label}`)
    expect(
      await page
        .getByRole('dialog', { name: 'Settings', exact: true })
        .evaluate((element) => element.scrollWidth <= element.clientWidth),
    ).toBe(true)
    expect(consoleErrors).toEqual([])
    expect(
      consoleDiagnostics.filter(
        (entry) => !entry.includes('the server responded with a status of 422'),
      ),
    ).toEqual([])
    expect(failedRequests).toEqual([])
    await page.getByRole('button', { name: 'Close settings', exact: true }).click()
  })
}

async function listMcpTools(page, token) {
  // Exercise the mounted MCP protocol and actual token resolver, including initialized session state.
  const auth = {
    ...headers,
    Authorization: `Bearer ${token}`,
    Accept: 'application/json, text/event-stream',
  }
  const initialized = await page.request.post('/api/mcp/', {
    headers: auth,
    data: {
      jsonrpc: '2.0',
      id: 1,
      method: 'initialize',
      params: {
        protocolVersion: '2024-11-05',
        capabilities: {},
        clientInfo: { name: 'application-boundary-test', version: '1' },
      },
    },
  })
  expect(initialized.status()).toBe(200)
  const mcpHeaders = { ...auth, 'Mcp-Session-Id': initialized.headers()['mcp-session-id'] }
  await page.request.post('/api/mcp/', {
    headers: mcpHeaders,
    data: { jsonrpc: '2.0', method: 'notifications/initialized' },
  })
  const response = await page.request.post('/api/mcp/', {
    headers: mcpHeaders,
    data: { jsonrpc: '2.0', id: 2, method: 'tools/list', params: {} },
  })
  const text = await response.text()
  const json =
    text
      .split('\n')
      .find((line) => line.startsWith('data:'))
      ?.slice(5)
      .trim() ?? text
  return JSON.parse(json)
}

test('real MCP type boundary and existing agent permission management', async ({ page }) => {
  // A live application token discovers no MCP tools while an independently granted agent remains compatible.
  test.setTimeout(120000)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  expect(
    (
      await page.request.post('/api/auth/login', { headers, data: fixture.users.publisher })
    ).status(),
  ).toBe(200)
  const registration = await page.request.post('/api/admin/external-applications', {
    headers,
    data: {
      name: `MCP boundary ${Date.now()}`,
      description: 'Publication only',
      domain_id: fixture.domain_id,
      enabled: true,
    },
  })
  expect(registration.status()).toBe(201)
  const application = await registration.json()
  const generated = await page.request.post(
    `/api/admin/external-applications/${application.id}/tokens`,
    { headers, data: { expires_at: '2099-01-01T00:00:00Z' } },
  )
  expect(generated.status()).toBe(201)
  const applicationToken = await generated.json()
  const denied = await listMcpTools(page, applicationToken.token)
  expect(denied.error?.message).toContain('Authentication is required')
  expect(denied.result).toBeUndefined()
  const agentResponse = await page.request.post('/api/admin/external-agent-tokens', {
    headers,
    data: {
      name: `Compatible agent ${Date.now()}`,
      description: 'Preserve exact MCP grants',
      domain_id: fixture.domain_id,
      domain_role: 'reader',
      enabled: true,
      permissions: ['data_management_search'],
      expires_at: '2099-01-01T00:00:00Z',
    },
  })
  expect(agentResponse.status()).toBe(201)
  const agent = await agentResponse.json()
  const tools = await listMcpTools(page, agent.token)
  expect(tools.result.tools.map((tool) => tool.name)).toEqual(['data_management_search'])
  expect((await tokenRead(page, agent.token)).status()).toBe(403)
  await openSettings(page, 'External agents')
  // The original inventory uses a named action container; select its persisted credential row directly.
  const row = page.locator('.settings-agent').filter({ hasText: agent.name })
  await row.getByRole('button', { name: 'Configure access', exact: true }).click()
  const checkbox = page.getByRole('checkbox', { name: 'Get business term', exact: true })
  await expect(checkbox).not.toBeChecked()
  await checkbox.check()
  await capture(page, 'agent-permission-edit')
  await page.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect(page.getByText('Agent configuration saved.', { exact: false })).toBeVisible()
  const saved = await (await page.request.get('/api/admin/external-agent-tokens')).json()
  expect(saved.find((item) => item.id === agent.id).permissions).toEqual([
    'business_term_get',
    'data_management_search',
  ])
  await capture(page, 'agent-permission-saved')
  expect(errors).toEqual([])
  await page.request.delete(`/api/admin/external-agent-tokens/${agent.id}/entry`, { headers })
  await page.request.delete(`/api/admin/external-applications/${application.id}`, { headers })
})

test('application publication appears as an application in Audit log and the YAML viewer', async ({
  page,
}) => {
  // A disposable Product exercises application attribution without revising any shared publication fixture.
  test.setTimeout(120000)
  expect(
    (
      await page.request.post('/api/auth/login', { headers, data: fixture.users.publisher })
    ).status(),
  ).toBe(200)
  const actor = await (await page.request.get('/api/auth/session')).json()
  const domain = await (await page.request.get(`/api/domains/${fixture.domain_id}`)).json()
  const source = await (
    await page.request.get(`/api/data-products/${fixture.products.steward_v1}/releases/1.1.0`)
  ).json()
  const title = `Application audit publication ${Date.now()}`
  const registration = await page.request.post('/api/admin/external-applications', {
    headers,
    data: {
      name: title,
      description: 'Explicit application audit verification',
      domain_id: fixture.domain_id,
      enabled: true,
    },
  })
  expect(registration.status()).toBe(201)
  const application = await registration.json()
  const tokenResponse = await page.request.post(
    `/api/admin/external-applications/${application.id}/tokens`,
    { headers, data: { expires_at: '2099-01-01T00:00:00Z' } },
  )
  expect(tokenResponse.status()).toBe(201)
  const token = await tokenResponse.json()
  const created = await page.request.post('/api/data-products/ui-creations', {
    headers,
    data: {
      name: title,
      definition: 'A human-acknowledged Product published by an application.',
      type: 'subject-oriented',
      update_frequency: 'daily',
      data_product_owner_id: actor.id,
      domain_id: fixture.domain_id,
      certification_status: false,
      status: 'build',
    },
  })
  expect(created.status()).toBe(201)
  const product = await created.json()
  const types = await (await page.request.get('/api/asset-types?limit=100')).json()
  const asset = await page.request.post('/api/assets', {
    headers,
    data: {
      name: title,
      asset_type_id: types.items.find((item) => item.code === 'table').id,
      source_system_id: fixture.source_system_id,
      external_qualified_name: `mysql://external-application-audit/${product.id}/table`,
      metadata_json: { primary_key: null, foreign_keys: [], indexes: [], constraints: [] },
    },
  })
  expect(asset.status()).toBe(201)
  const output = await asset.json()
  expect(
    (
      await page.request.post(`/api/data-products/${product.id}/assets`, {
        headers,
        data: { asset_id: output.id },
      })
    ).ok(),
  ).toBe(true)
  const declaration = structuredClone(source.declaration)
  declaration.id = product.family_public_id
  declaration.name = product.name
  declaration.version = '1.0.0'
  declaration.domain = domain.name
  declaration.type = product.type
  declaration.description = { purpose: product.definition }
  declaration.team = { members: [{ username: actor.username, role: 'owner' }] }
  declaration.outputPorts = [
    {
      name: 'output',
      customProperties: [
        {
          property: 'marketplace',
          vendor: 'marketplace',
          value: {
            profile: 'marketplace-publishing-v1',
            elements: [
              {
                logical_name: 'table',
                kind: 'table',
                qualified_name: output.external_qualified_name,
              },
            ],
          },
        },
      ],
    },
  ]
  const auth = { ...headers, Authorization: `Bearer ${token.token}` }
  const validation = await page.request.post('/api/data-product-publications/validate', {
    headers: auth,
    data: { declaration, data_product_id: product.id },
  })
  expect(validation.status()).toBe(200)
  const preview = await validation.json()
  expect(preview.ready_to_publish).toBe(true)
  const publication = await page.request.post('/api/data-product-publications', {
    headers: auth,
    data: {
      declaration,
      data_product_id: product.id,
      confirmed: true,
      expected_revision: preview.expected_revision,
    },
  })
  expect(publication.status()).toBe(201)
  const published = await publication.json()
  expect(published.actor_application_id).toBe(application.id)
  expect(published.actor_agent_id).toBeNull()
  expect(published.actor_user_id).toBeNull()
  await openSettings(page, 'Audit log')
  await page.getByRole('button', { name: 'Filters', exact: true }).click()
  await page.locator('#audit-actor-kind').click()
  await page.getByRole('option', { name: 'External applications', exact: true }).click()
  await page.locator('#audit-search').fill(title)
  await page.getByRole('button', { name: 'Apply filters', exact: true }).click()
  const log = page.getByRole('region', { name: 'Audit log', exact: true })
  await expect(log.locator('tbody tr').first()).toContainText('External application')
  await expect(log.locator('tbody tr').first()).toContainText(title)
  await expect(log.locator('tbody tr').first()).toContainText(`Application ID: ${application.id}`)
  await capture(page, 'application-audit-light')
  await page.setViewportSize({ width: 390, height: 844 })
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'dark'
  })
  await capture(page, 'application-audit-mobile-dark')
  await log.locator('tbody tr').first().scrollIntoViewIfNeeded()
  await capture(page, 'application-audit-actor-mobile-dark')
  await page.getByRole('button', { name: 'Close settings', exact: true }).click()
  await page.goto(`/#products/${product.id}`)
  await page.getByRole('button', { name: 'View contract', exact: true }).click()
  const viewer = page.getByRole('dialog', { name: 'Data product contract', exact: true })
  await expect(viewer).toContainText(title)
  await expect(viewer.getByLabel('Complete read-only ODPS YAML')).toContainText('version: 1.0.0')
  await capture(page, 'application-release-viewer-mobile-dark')
  await page.keyboard.press('Escape')
  expect(
    (
      await page.request.delete(`/api/admin/external-applications/${application.id}`, { headers })
    ).status(),
  ).toBe(204)
  const history = await (
    await page.request.get(`/api/data-products/${product.id}/releases/1.0.0/yaml`)
  ).json()
  expect(history.release.publisher.kind).toBe('external_application')
})

import { readFileSync } from 'node:fs'
import { privateAccessMode } from './browser.mjs'

// Browser writes are isolated; schemas and access facts are exported from the actual backend registry.
export const tools = JSON.parse(
  readFileSync(new URL('./mcp-permission-catalog.json', import.meta.url), 'utf8'),
)
export async function prepareAgents(page, initial = []) {
  const state = {
    records: structuredClone(initial),
    saves: [],
    issued: 0,
    fail: false,
    inventoryError: false,
    errors: [],
  }
  page.on('pageerror', (error) => state.errors.push(error.message))
  page.on('console', (message) => {
    if (message.type() === 'warning' && message.text().includes('[Vue warn]'))
      state.errors.push(message.text())
  })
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
          role: 'admin',
          email: 'alex@example.test',
          roles_and_responsibilities: [],
        },
      })
    if (path === '/api/domains')
      return route.fulfill({
        json: [
          {
            id: 11,
            name: 'Finance',
            description: 'Finance data',
            functional_owner_id: 7,
            icon: null,
          },
        ],
      })
    if (path.endsWith('/external-agent-tokens/tools')) return route.fulfill({ json: tools })
    if (path.endsWith('/external-agent-tokens/audit')) return route.fulfill({ json: [] })
    if (path === '/api/admin/external-agents' && method === 'GET')
      return route.fulfill(
        state.inventoryError
          ? { status: 503, json: { detail: 'Inventory unavailable' } }
          : { json: state.records },
      )
    if (
      path === '/api/admin/external-agents' ||
      /^\/api\/admin\/external-agents\/\d+$/.test(path)
    ) {
      if (state.fail)
        return route.fulfill({
          status: 503,
          json: { detail: 'Configuration unavailable; retry later.' },
        })
      if (method === 'DELETE') {
        state.records = []
        return route.fulfill({ status: 204 })
      }
      const payload = route.request().postDataJSON()
      state.saves.push(payload)
      const record = { ...registration(), ...state.records[0], ...payload }
      state.records = [record]
      return route.fulfill({ status: method === 'POST' ? 201 : 200, json: record })
    }
    if (path.endsWith('/71/tokens')) {
      state.issued++
      const credential = {
        id: 81,
        agent_id: 71,
        ...state.records[0],
        token_prefix: 'mkt_fixture',
        expires_at: route.request().postDataJSON().expires_at,
        revoked_at: null,
      }
      credential.id = 81
      state.records[0].tokens = [credential]
      return route.fulfill({
        status: 201,
        json: { ...credential, token: 'mkt_synthetic_one_time_secret' },
      })
    }
    if (path.endsWith('/81/rotate')) {
      const credential = { ...state.records[0].tokens[0], id: 82 }
      state.records[0].tokens[0].revoked_at = '2026-12-16T12:00:00'
      state.records[0].tokens.push(credential)
      return route.fulfill({ json: { ...credential, token: 'mkt_synthetic_rotated_secret' } })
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
  return state
}
export function registration() {
  // Partial legacy grants remain partial after loading or changing a role.
  return {
    id: 71,
    name: 'Finance assistant',
    description: 'Finance metadata',
    domain_id: 11,
    domain_role: 'reader',
    enabled: true,
    permissions: ['data_asset_get', 'data_product_create_publication_draft'],
    tokens: [],
    created_by_id: 7,
    created_at: '2026-12-16T12:00:00',
    updated_at: '2026-12-16T12:00:00',
  }
}

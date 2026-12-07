import { privateAccessMode } from '../fixtures/browser.mjs'
import { mkdir } from 'node:fs/promises'
import { test, expect } from '@playwright/test'

// Browse the audit trail through the actual administrator Settings entry point.
test('MCP history filters, pages and preserves the settings design across themes and viewports', async ({
  page,
}) => {
  const directory = process.env.E2E_ARTIFACT_DIR ?? '/tmp/mcp-log-screenshots'
  await mkdir(directory, { recursive: true })
  const stamp = Date.parse('2026-10-22T09:42:18Z')
  const identities = [
    {
      caller_kind: 'user',
      user_id: 7,
      username: 'alex',
      email: 'alex.morgan@example.test',
      agent_id: null,
      agent_name: null,
    },
    {
      caller_kind: 'agent',
      user_id: null,
      username: null,
      email: null,
      agent_id: 42,
      agent_name: 'Catalogue assistant',
    },
    {
      caller_kind: 'user',
      user_id: 12,
      username: 'sarah',
      email: 'sarah.devries@example.test',
      agent_id: null,
      agent_name: null,
    },
    {
      caller_kind: 'agent',
      user_id: null,
      username: null,
      email: null,
      agent_id: 18,
      agent_name: 'Metadata harvester',
    },
    {
      caller_kind: 'user',
      user_id: 19,
      username: null,
      email: null,
      agent_id: null,
      agent_name: null,
    },
  ]
  const records = Array.from({ length: 205 }, (_, index) => {
    const outcome = ['succeeded', 'denied', 'failed'][index % 3]
    const toolName = [
      'search_marketplace',
      'get_data_product',
      'get_business_term',
      'get_asset',
      'get_use_case',
    ][index % 5]
    return {
      id: 1000 - index,
      timestamp: new Date(stamp - index * 180000).toISOString(),
      ...identities[index % identities.length],
      outcome,
      tool_name: toolName,
      action: index === 0 ? 'read' : null,
      domain_id: (index % 4) + 1,
      correlation_id: `mcp-call-${1000 - index}`,
      status_code: [200, 403, 500][index % 3],
      duration_ms: 35 + index,
    }
  })
  const errors = []
  const queries = []
  let fail = false
  let hold
  page.on('pageerror', (error) => errors.push(error.message))
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    if (url.pathname === '/api/auth/session')
      return route.fulfill({
        json: {
          id: 7,
          username: 'alex',
          firstname: 'Alex',
          lastname: 'Morgan',
          email: 'alex.morgan@example.test',
          role: 'admin',
          roles_and_responsibilities: [],
          is_disabled: false,
        },
      })
    if (url.pathname === '/api/admin/mcp-log') {
      queries.push(url.searchParams)
      if (hold) await hold
      if (fail)
        return route.fulfill({
          status: 503,
          json: { detail: 'MCP history is temporarily unavailable.' },
        })
      const outcome = url.searchParams.get('outcome')
      const tool = (url.searchParams.get('tool_search') ?? '').toLowerCase()
      const kind = url.searchParams.get('caller_kind')
      const search = (url.searchParams.get('actor_search') ?? '').toLowerCase()
      const filtered = records.filter(
        (entry) =>
          (!outcome || entry.outcome === outcome) &&
          (!kind || entry.caller_kind === kind) &&
          (!tool || entry.tool_name.toLowerCase().includes(tool)) &&
          (!search ||
            [entry.username, entry.email, entry.agent_name].some((value) =>
              value?.toLowerCase().includes(search),
            ) ||
            String(entry.agent_id ?? entry.user_id) === search),
      )
      const offset = Number(url.searchParams.get('offset') ?? 0)
      const limit = Number(url.searchParams.get('limit') ?? 100)
      return route.fulfill({
        json: {
          items: filtered.slice(offset, offset + limit),
          total: filtered.length,
          offset,
          limit,
        },
      })
    }
    if (url.pathname === '/api/authorization/capabilities') return route.fulfill({ json: {} })
    return route.fulfill({ json: [] })
  })
  await privateAccessMode(page)
  await page.goto('/#discover')
  await page.locator('summary[aria-label="alex\'s profile"]').click()
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Settings', exact: true })
  const nav = page.getByRole('complementary', { name: 'Settings navigation' })
  const tab = nav.getByRole('button', { name: 'MCP log', exact: true })
  await tab.click()
  await expect(tab).toHaveAttribute('aria-current', 'page')
  const panel = page.getByRole('region', { name: 'MCP log', exact: true })
  await expect(panel.locator('tbody tr')).toHaveCount(100)
  await expect(panel).toContainText('Showing 1–100 of 205 MCP entries')
  expect(queries[0].get('limit')).toBe('100')
  expect(await panel.locator('tbody tr').first().locator('time').getAttribute('datetime')).toBe(
    records[0].timestamp,
  )
  await panel.getByRole('button', { name: 'Next', exact: true }).first().click()
  await expect(panel).toContainText('Showing 101–200 of 205 MCP entries')
  expect(queries.at(-1).get('offset')).toBe('100')
  await panel.getByRole('button', { name: 'Page 3', exact: true }).first().click()
  await expect(panel.locator('tbody tr')).toHaveCount(5)
  await panel.getByRole('button', { name: 'Filters', exact: true }).click()
  await panel.getByRole('combobox', { name: 'Outcome', exact: true }).click()
  await dialog.getByRole('option', { name: 'Succeeded', exact: true }).click()
  await panel.getByRole('combobox', { name: 'Caller type', exact: true }).click()
  await dialog.getByRole('option', { name: 'External agents', exact: true }).click()
  await panel.getByLabel('User or agent', { exact: true }).fill('Catalogue')
  await panel.getByLabel('Tool name', { exact: true }).fill('get_data_product')
  await panel.getByRole('button', { name: 'Apply filters', exact: true }).click()
  await expect(panel.locator('tbody tr')).toHaveCount(14)
  expect(queries.at(-1).get('offset')).toBe('0')
  expect(queries.at(-1).get('caller_kind')).toBe('agent')
  await expect(panel.locator('tbody')).not.toContainText('alex.morgan')
  await panel.getByLabel('User or agent', { exact: true }).fill('42')
  await panel.getByRole('button', { name: 'Apply filters', exact: true }).click()
  await expect(panel.locator('tbody tr')).toHaveCount(14)
  await panel.getByRole('button', { name: 'Reset', exact: true }).click()
  await expect(panel.locator('tbody tr')).toHaveCount(100)
  await panel.getByLabel('User or agent', { exact: true }).fill('alex.morgan@example.test')
  await panel.getByLabel('User or agent', { exact: true }).press('Enter')
  await expect(panel.locator('tbody tr')).toHaveCount(41)
  await panel.getByLabel('User or agent', { exact: true }).fill('no-such-actor')
  await panel.getByRole('button', { name: 'Apply filters', exact: true }).click()
  await expect(panel).toContainText('No MCP entries found')
  await panel.getByRole('button', { name: 'Reset', exact: true }).click()
  await expect(panel.locator('tbody tr')).toHaveCount(100)
  // Capture the existing settings shell with all columns visible and mobile cards reflowing naturally.
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1536, 1024, 768, 390]) {
      await page.setViewportSize({ width, height: 1024 })
      const filters = panel.getByRole('button', { name: 'Filters', exact: true })
      if ((await filters.getAttribute('aria-expanded')) !== String(width >= 1024))
        await filters.click()
      await panel.evaluate((element) => {
        element.scrollTop = 0
      })
      await filters.hover()
      await filters.press('Tab')
      await filters.focus()
      expect(await filters.evaluate((element) => getComputedStyle(element).outlineStyle)).not.toBe(
        'none',
      )
      expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
        true,
      )
      expect(await panel.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
        true,
      )
      await page.screenshot({ path: `${directory}/mcp-log-${theme}-${width}.png` })
    }
  }
  // Mobile filters remain usable when the shared select menu opens inside the settings dialog.
  await panel.getByRole('button', { name: 'Filters', exact: true }).click()
  await panel.getByRole('combobox', { name: 'Outcome', exact: true }).click()
  await expect(dialog.getByRole('option', { name: 'All outcomes', exact: true })).toBeVisible()
  await dialog.getByRole('option', { name: 'All outcomes', exact: true }).click()
  expect(await panel.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true)
  await page.screenshot({ path: `${directory}/mcp-log-filters-dark-390.png` })
  await panel.getByRole('button', { name: 'Filters', exact: true }).click()
  await panel.locator('summary').first().click()
  await expect(panel.locator('details').first()).toHaveAttribute('open', '')
  await expect(panel.locator('details').first()).toContainText('mcp-call-1000')
  fail = true
  await panel.getByRole('button', { name: 'Refresh log', exact: true }).click()
  await expect(panel.getByRole('alert')).toContainText('temporarily unavailable')
  await expect(panel.locator('tbody tr')).toHaveCount(0)
  fail = false
  await panel.getByRole('button', { name: 'Retry MCP log', exact: true }).click()
  await expect(panel.locator('tbody tr')).toHaveCount(100)
  // A held request exposes the loading state and disables overlapping refresh/page actions.
  let release
  hold = new Promise((resolve) => {
    release = resolve
  })
  await panel.getByRole('button', { name: 'Refresh log', exact: true }).click()
  await expect(panel.getByRole('status')).toContainText('Loading MCP history')
  await expect(panel.getByRole('button', { name: 'Refresh log', exact: true })).toBeDisabled()
  release()
  hold = undefined
  await expect(panel.locator('tbody tr')).toHaveCount(100)
  await nav.getByRole('button', { name: 'External agents', exact: true }).click()
  await expect(panel).toHaveCount(0)
  await page.keyboard.press('Escape')
  await expect(dialog).not.toBeVisible()
  expect(errors).toEqual([])
})

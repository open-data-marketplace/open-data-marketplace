import { privateAccessMode } from '../fixtures/browser.mjs'
import { mkdir } from 'node:fs/promises'
import { test, expect } from '@playwright/test'

// Exercise the real settings UI against deterministic credential API responses.
test('manages external agents across responsive themes and keyboard navigation', async ({
  page,
}) => {
  const directory = process.env.E2E_ARTIFACT_DIR ?? '/tmp/external-agent-screenshots'
  await mkdir(directory, { recursive: true })
  let failLoad = true
  let failCreate = true
  let agents = []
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
        json: [{ id: 2, name: 'Customer', description: '', functional_owner_id: 7 }],
      })
    if (path === '/api/admin/external-agent-tokens/tools')
      return route.fulfill({
        json: [
          {
            name: 'search_assets',
            label: 'Search assets',
            description: 'Read domain assets.',
            available: true,
          },
        ],
      })
    if (path === '/api/admin/external-agent-tokens/audit') return route.fulfill({ json: [] })
    if (path === '/api/admin/external-agent-tokens') {
      if (route.request().method() === 'POST') {
        if (failCreate) {
          failCreate = false
          return route.fulfill({ status: 422, json: { detail: 'Expiry must be in the future' } })
        }
        const data = route.request().postDataJSON()
        const record = {
          ...data,
          id: agents.length + 1,
          agent_id: agents.length + 1,
          token_prefix: 'mkt_example',
          created_by_id: 7,
          revoked_at: null,
          created_at: '2026-10-21T12:00:00',
          updated_at: '2026-10-21T12:00:00',
        }
        agents.unshift(record)
        return route.fulfill({
          status: 201,
          json: { ...record, token: 'mkt_screenshot_example_not_a_real_credential' },
        })
      }
      if (failLoad) {
        failLoad = false
        return route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
      }
      return route.fulfill({ json: agents })
    }
    if (path.startsWith('/api/admin/external-agent-tokens/')) {
      agents = agents.map((agent) => ({ ...agent, revoked_at: '2026-10-21T12:00:00' }))
      return route.fulfill({ status: 204 })
    }
    if (path === '/api/authorization/capabilities') return route.fulfill({ json: {} })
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
  const dialog = page.getByRole('dialog', { name: 'Settings', exact: true })
  await expect(dialog).toBeVisible()
  await expect(page.getByRole('alert')).toContainText('could not be loaded')
  await page.getByRole('button', { name: 'Retry loading agents' }).click()
  await expect(dialog).toContainText('No external agents yet')
  await page.getByLabel('Agent name', { exact: true }).fill('Catalogue assistant')
  await page
    .getByLabel('Description', { exact: true })
    .fill('Discover products and prepare governed access requests for our data team.')
  await page.locator('#agent-domain').click()
  await page.getByRole('option', { name: 'Customer', exact: true }).click()
  await page.getByRole('checkbox', { name: 'Search assets', exact: true }).check()
  await page.getByLabel('Token lifetime').selectOption('permanent')
  await page.getByRole('button', { name: 'Generate token' }).click()
  await expect(page.getByRole('alert')).toContainText('Expiry must be in the future')
  await page.getByRole('button', { name: 'Generate token' }).click()
  await expect(page.getByRole('heading', { name: 'Your token is ready' })).toBeVisible()
  await expect(page.locator('.settings-secret')).toBeFocused()
  await expect(page.getByRole('button', { name: 'Generate token' })).toBeDisabled()
  await page.getByRole('button', { name: 'Dismiss token' }).click()
  await expect(dialog).not.toContainText('mkt_screenshot_example_not_a_real_credential')
  // Inspect normal inventory and form at desktop, tablet and phone widths in each theme.
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1536, 1024, 768, 390]) {
      await page.setViewportSize({ width, height: 1024 })
      await dialog.evaluate((element) => (element.querySelector('.settings-content').scrollTop = 0))
      await expect(page.getByLabel('Agent name', { exact: true })).toBeVisible()
      expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
        true,
      )
      await page.screenshot({ path: `${directory}/server-settings-${theme}-${width}.png` })
    }
  }
  await page.getByRole('button', { name: 'Revoke', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Confirm revoke' })).toBeVisible()
  await page.getByRole('button', { name: 'Cancel', exact: true }).click()
  await page.getByRole('button', { name: 'Revoke', exact: true }).click()
  await page.getByRole('button', { name: 'Confirm revoke' }).click()
  await expect(dialog).toContainText('Revoked')
  // Tab and Shift+Tab cannot move focus outside a native modal dialog.
  await page.getByRole('button', { name: 'Close settings' }).focus()
  await page.keyboard.press('Shift+Tab')
  expect(await dialog.evaluate((element) => element.contains(document.activeElement))).toBe(true)
  await page.keyboard.press('Escape')
  await expect(dialog).not.toBeVisible()
  expect(errors).toEqual([])
})

// Keep the established shell while validating every inventory lifecycle control.
test('manages expiry, deletion and inactive cleanup without changing the settings design', async ({
  page,
}) => {
  const directory = process.env.E2E_ARTIFACT_DIR ?? '/tmp/external-agent-screenshots'
  await mkdir(directory, { recursive: true })
  const base = {
    agent_id: 11,
    domain_id: 2,
    domain_role: 'reader',
    enabled: true,
    permissions: ['search_assets'],
    token_prefix: 'mkt_example',
    created_by_id: 7,
    created_at: '2026-10-21T12:00:00',
    updated_at: '2026-10-21T12:00:00',
    expires_at: null,
    revoked_at: null,
  }
  let agents = [
    {
      ...base,
      id: 1,
      name: 'Catalogue assistant',
      description: 'Discover products and prepare governed access requests.',
    },
    {
      ...base,
      id: 2,
      name: 'Finance analyst',
      description: 'Explore certified finance products and business context.',
      expires_at: '2099-11-01T12:00:00',
    },
    {
      ...base,
      id: 3,
      name: 'Legacy metadata agent',
      description: 'Previous catalogue integration, retained for review.',
      expires_at: '2000-01-01T00:00:00',
    },
    {
      ...base,
      id: 4,
      name: 'Retired research assistant',
      description: 'Access stopped after the research project completed.',
      revoked_at: '2026-10-20T12:00:00',
    },
  ]
  let failDelete = true
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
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
    if (path === '/api/admin/external-agent-tokens') return route.fulfill({ json: agents })
    if (path === '/api/admin/external-agent-tokens/inactive') {
      agents = agents.filter(
        (agent) =>
          !agent.revoked_at && (!agent.expires_at || new Date(`${agent.expires_at}Z`) > new Date()),
      )
      return route.fulfill({ json: agents })
    }
    const match = path.match(/^\/api\/admin\/external-agent-tokens\/(\d+)(?:\/(expire|entry))?$/)
    if (match) {
      const id = Number(match[1])
      if (match[2] === 'entry') {
        if (failDelete) {
          failDelete = false
          return route.fulfill({
            status: 503,
            json: { detail: 'Deletion unavailable. Please retry.' },
          })
        }
        agents = agents.filter((agent) => agent.id !== id)
        return route.fulfill({ status: 204 })
      }
      agents = agents.map((agent) =>
        agent.id !== id
          ? agent
          : method === 'PATCH'
            ? {
                ...agent,
                expires_at: route.request().postDataJSON().expires_at?.replace(/Z$/, '') ?? null,
              }
            : match[2] === 'expire'
              ? { ...agent, expires_at: '2000-01-01T00:00:00' }
              : { ...agent, revoked_at: '2026-10-21T12:00:00' },
      )
      return route.fulfill(
        method === 'DELETE' ? { status: 204 } : { json: agents.find((agent) => agent.id === id) },
      )
    }
    if (path === '/api/authorization/capabilities') return route.fulfill({ json: {} })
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
  const dialog = page.getByRole('dialog', { name: 'Settings', exact: true })
  const inventory = page.locator('.settings-inventory')
  const catalogue = inventory
    .locator('article')
    .filter({ has: page.getByRole('heading', { name: 'Catalogue assistant Active' }) })
  await expect(inventory.locator('article')).toHaveCount(4)
  await catalogue.getByRole('button', { name: 'Change expiry' }).click()
  await catalogue.getByLabel('Token lifetime').selectOption('temporary')
  await catalogue.getByLabel('Expires at (local time)').fill('2099-11-01T12:00')
  await catalogue.getByRole('button', { name: 'Save expiry' }).click()
  await expect(dialog.getByRole('status').filter({ hasText: 'Token expiry updated.' })).toHaveText(
    'Token expiry updated.',
  )
  await catalogue.getByRole('button', { name: 'Change expiry' }).click()
  await catalogue.getByLabel('Token lifetime').selectOption('permanent')
  await catalogue.getByRole('button', { name: 'Save expiry' }).click()
  await expect(catalogue).toContainText('Permanent')
  // Capture the list itself so the new actions and all three lifecycle states are visible.
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1536, 1024, 768, 390]) {
      await page.setViewportSize({ width, height: 1024 })
      await inventory.evaluate((element) => {
        const content = element.closest('.settings-content')
        content.scrollTop +=
          element.getBoundingClientRect().top - content.getBoundingClientRect().top - 24
      })
      await catalogue.getByRole('button', { name: 'Delete entry' }).hover()
      await catalogue.getByRole('button', { name: 'Change expiry' }).focus()
      expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
        true,
      )
      expect(
        await inventory.evaluate((element) => element.scrollWidth <= element.clientWidth),
      ).toBe(true)
      await page.screenshot({ path: `${directory}/token-management-${theme}-${width}.png` })
    }
  }
  await catalogue.getByRole('button', { name: 'Expire now' }).click()
  await catalogue.getByRole('button', { name: 'Cancel' }).click()
  await expect(catalogue).toContainText('Active')
  await catalogue.getByRole('button', { name: 'Expire now' }).click()
  await catalogue.getByRole('button', { name: 'Confirm expire' }).click()
  await expect(inventory.locator('article').first()).toContainText('Expired')
  await expect(
    inventory.locator('article').first().getByRole('button', { name: 'Change expiry' }),
  ).toHaveCount(0)
  await inventory.getByRole('button', { name: 'Clean up inactive entries' }).click()
  await page
    .getByRole('group', { name: 'Confirm cleanup' })
    .getByRole('button', { name: 'Cancel' })
    .click()
  await expect(inventory.locator('article')).toHaveCount(4)
  await inventory.getByRole('button', { name: 'Clean up inactive entries' }).click()
  await inventory.getByRole('button', { name: 'Confirm cleanup' }).click()
  await expect(inventory.locator('article')).toHaveCount(1)
  await expect(inventory.locator('article')).toContainText('Finance analyst')
  await expect(inventory.getByRole('button', { name: 'Clean up inactive entries' })).toBeDisabled()
  await inventory.getByRole('button', { name: 'Delete entry' }).click()
  await inventory.getByRole('button', { name: 'Confirm delete' }).click()
  await expect(dialog.getByRole('alert')).toContainText('Deletion unavailable')
  await expect(inventory.locator('article')).toHaveCount(1)
  await inventory.getByRole('button', { name: 'Confirm delete' }).click()
  await expect(inventory.locator('article')).toHaveCount(0)
  await expect(inventory).toContainText('No external agents yet')
  expect(errors).toEqual([])
})

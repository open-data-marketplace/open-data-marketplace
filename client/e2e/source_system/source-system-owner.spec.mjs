import { mkdir } from 'node:fs/promises'
import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'
import { replaySourceSettings, confirmSourceConnection } from '../fixtures/source-settings.mjs'
import mysqlConnectorConfiguration from '../fixtures/mysql-connector-configuration.json' with { type: 'json' }

test('optional application owner is selectable, persisted by edits and clearable', async ({
  page,
}) => {
  const owner = {
    id: 7,
    username: 'alex.owner',
    firstname: 'Alex',
    lastname: 'Owner',
    email: 'alex@example.com',
    domain_id: null,
    roles_and_responsibilities: [],
    role: 'guest',
  }
  let system = {
    id: 42,
    code: 'owner_acceptance',
    name: 'Owner acceptance',
    source_type: 'mysql',
    connector_configuration: mysqlConnectorConfiguration,
    connection_configured: true,
    credentials_configured: true,
    environment: 'Development',
    description: 'Application ownership acceptance fixture',
    external_url: null,
    application_owner_id: 7,
    is_active: true,
    asset_count: 0,
    asset_counts: { database: 0, schema: 0, table: 0, view: 0, column: 0 },
    relationship_count: 0,
    latest_sync_run: null,
    created_at: '2026-10-19T12:00:00',
    updated_at: '2026-10-19T12:00:00',
  }
  const { unexpected } = await uxCatalogue(page)
  let failUsers = false
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname
    if (await replaySourceSettings(route)) return
    // Account shell reads remain local to this identity fixture.
    if (path === '/api/data-products/ownership-tasks/me/summary')
      return route.fulfill({ json: { open: 0, completed: 0 } })
    if (path === '/api/data-use-contracts/reviews/me/summary')
      return route.fulfill({ json: { pending: 0, approved: 0, rejected: 0, completed_by_me: 0 } })
    // Owner selection is independent of configured generation or a live browser session.
    if (path === '/api/agent/readiness')
      return route.fulfill({ json: { ready: false, reason: 'missing_credentials' } })
    if (path === '/api/authorization/capabilities')
      return route.fulfill({
        json: {
          resource_type: url.searchParams.get('resource_type'),
          edit: true,
          create: true,
          manage_ownership: true,
          scan: true,
        },
      })
    if (path === '/api/domains' || path === '/api/application-domains')
      return route.fulfill({ json: [] })
    if (path === '/api/auth/session')
      return route.fulfill({ json: { ...owner, id: 1, role: 'admin' } })
    if (path === '/api/source-systems/management-options')
      return route.fulfill({
        json: { can_create: true, allow_no_application_domain: true, application_domains: [] },
      })
    if (path === '/api/users/identities')
      return failUsers
        ? route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
        : route.fulfill({
            json: [owner].filter((person) =>
              url.searchParams.getAll('ids').includes(String(person.id)),
            ),
          })
    if (path === '/api/users/search')
      return failUsers
        ? route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
        : route.fulfill({
            json: {
              items: [owner]
                .filter((person) =>
                  `${person.firstname} ${person.lastname} ${person.username}`
                    .toLowerCase()
                    .includes((url.searchParams.get('search') ?? '').toLowerCase()),
                )
                .slice(0, 20)
                .map((person) => ({
                  id: person.id,
                  display_name: `${person.firstname} ${person.lastname}`,
                  email: person.email,
                })),
              total: [owner].length,
            },
          })
    if (path === '/api/source-systems/filter-options')
      return route.fulfill({
        json: {
          source_types: [{ code: 'mysql', name: 'MySQL' }],
          connector_configurations: [mysqlConnectorConfiguration],
          environments: [],
        },
      })
    if (path === '/api/source-systems/42' && route.request().method() === 'PATCH') {
      system = { ...system, ...route.request().postDataJSON() }
      return route.fulfill({ json: system })
    }
    if (path === '/api/source-systems/42') return route.fulfill({ json: system })
    if (path === '/api/source-systems/42/relationship-count')
      return route.fulfill({ json: { count: 0, status: 'available' } })
    if (path === '/api/source-systems/42/asset-containers') return route.fulfill({ json: [] })
    if (path === '/api/source-systems/42/setup' && route.request().method() === 'PUT') {
      system = { ...system, ...route.request().postDataJSON().source }
      return route.fulfill({ json: system })
    }
    if (path === '/api/source-systems')
      return route.fulfill({ json: { items: [system], total: 1 } })
    return route.fallback()
  })
  const artifactDir = process.env.E2E_ARTIFACT_DIR
  if (artifactDir) await mkdir(artifactDir, { recursive: true })
  async function inspectLayouts(mode) {
    for (const [width, theme] of [
      [1600, 'light'],
      [1024, 'light'],
      [390, 'light'],
      [1600, 'dark'],
      [390, 'dark'],
    ]) {
      await page.setViewportSize({ width, height: 1000 })
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
      await expect(page.locator('#source-system-application-owner')).toBeVisible()
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      ).toBeTruthy()
      if (artifactDir)
        await page.screenshot({
          path: `${artifactDir}/source-owner-${mode}-${width}-${theme}.png`,
          fullPage: true,
          animations: 'disabled',
        })
    }
    await page.setViewportSize({ width: 1600, height: 1000 })
    await page.evaluate(() => (document.documentElement.dataset.theme = 'light'))
  }
  await privateAccessMode(page)
  await page.goto('/#admin/technical-metadata/source-systems')
  await page.getByRole('button', { name: 'New source system' }).click()
  await expect(page.locator('details.source-additional')).toHaveAttribute('open')
  const select = page.getByRole('combobox', { name: 'Application owner (optional)' })
  await expect(select).toContainText('None')
  await expect(select).not.toHaveAttribute('aria-required', 'true')
  await select.focus()
  await page.keyboard.press('Enter')
  await page.getByPlaceholder('Search users...').fill('Alex')
  await expect(page.getByRole('option', { name: /Alex Owner/ })).toBeVisible()
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('Enter')
  await expect(select).toContainText('Alex Owner')
  await inspectLayouts('create')
  await page.getByRole('button', { name: 'Cancel', exact: true }).click()
  // Discard the staged owner selection explicitly before returning to the source list.
  await page
    .getByRole('dialog', { name: 'Discard unsaved changes?', exact: true })
    .getByRole('button', { name: 'Discard changes', exact: true })
    .click()
  await page.getByRole('button', { name: 'Edit Owner acceptance', exact: true }).click()
  await expect(page.locator('details.source-additional')).toHaveAttribute('open')
  await expect(select).toContainText('Alex Owner')
  await inspectLayouts('edit')
  await select.click()
  await page.getByRole('option', { name: 'None', exact: true }).click()
  await confirmSourceConnection(page)
  await page.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect(page).toHaveURL(/source-systems\/42\/settings$/)
  expect(system.application_owner_id).toBeNull()
  await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
  await expect(page.locator('details.source-additional')).toHaveAttribute('open')
  await expect(select).toContainText('None')
  await select.click()
  await page.getByRole('option', { name: /Alex Owner/ }).click()
  await confirmSourceConnection(page)
  await page.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect(page).toHaveURL(/source-systems\/42\/settings$/)
  expect(system.application_owner_id).toBe(7)
  failUsers = true
  await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
  await expect(page.locator('details.source-additional')).toHaveAttribute('open')
  await expect(
    page.getByRole('alert').filter({ hasText: 'Unable to load application owners' }),
  ).toBeVisible()
  await expect(select).toContainText('User 7')
  failUsers = false
  await page.getByRole('button', { name: 'Retry loading application owners' }).click()
  await expect(select).toContainText('Alex Owner')
  expect(errors).toEqual([])
  expect(unexpected).toEqual([])
})

import { mkdir } from 'node:fs/promises'
import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'

test('Data Owner inheritance, overrides, clearing and accessible ownership editing', async ({
  page,
}) => {
  const owner = {
    id: 7,
    username: 'alex.owner',
    firstname: 'Alex',
    lastname: 'Owner',
    email: 'alex@example.test',
    domain_id: null,
    role: 'guest',
  }
  const other = { ...owner, id: 8, username: 'jane.owner', firstname: 'Jane' }
  const inherited = {
    owner,
    owner_since: '2026-10-01T12:00:00',
    asset_id: 2,
    asset_name: 'Customer database',
  }
  let detail = {
    id: 5,
    asset_type_id: 4,
    name: 'customer',
    display_name: 'Customer table',
    description: 'Customer records used for trusted analytics.',
    status: 'active',
    origin: 'discovered',
    source_system_id: 3,
    external_id: 'table-5',
    external_qualified_name: 'warehouse.customer',
    external_url: null,
    metadata_json: null,
    created_at: '2026-10-01T00:00:00',
    updated_at: '2026-10-02T00:00:00',
    first_discovered_at: '2026-10-01T00:00:00',
    last_seen_at: '2026-10-02T00:00:00',
    metadata_updated_at: null,
    data_owner_id: null,
    data_owner_since: null,
    asset_type: { id: 4, code: 'table', name: 'Table', icon: null },
    source_system: {
      id: 3,
      code: 'warehouse',
      name: 'Customer warehouse',
      source_type: 'mysql',
      environment: 'Development',
      is_active: true,
    },
    attributes: { items: [], missing_required_codes: [] },
    relationships: null,
    data_product: null,
    ownership: { effective: inherited, conflicts: [] },
  }
  let failUsers = false
  let failSave = false
  const writes = []
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname
    if (path === '/api/authorization/capabilities')
      return route.fulfill({
        json: {
          resource_type: url.searchParams.get('resource_type'),
          edit: true,
          create: true,
          manage_ownership: true,
        },
      })
    if (path === '/api/auth/session')
      return route.fulfill({
        json: { ...owner, id: 1, role: 'admin', roles_and_responsibilities: [] },
      })
    if (path === '/api/users/identities')
      return failUsers
        ? route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
        : route.fulfill({
            json: [owner, other].filter((person) =>
              url.searchParams.getAll('ids').includes(String(person.id)),
            ),
          })
    if (path === '/api/users/search')
      return failUsers
        ? route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
        : route.fulfill({
            json: {
              items: [owner, other]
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
              total: [owner, other].length,
            },
          })
    if (path === '/api/assets/5/relationships')
      return route.fulfill({ json: { items: [], total: 0 } })
    if (path === '/api/assets/5') {
      if (route.request().method() === 'PATCH') {
        if (failSave)
          return route.fulfill({
            status: 422,
            json: { detail: 'Data owner must be an existing user' },
          })
        const payload = route.request().postDataJSON()
        writes.push(payload)
        const selected = payload.data_owner_id === 8 ? other : owner
        detail = {
          ...detail,
          ...payload,
          data_owner_since: payload.data_owner_id ? '2026-10-19T12:00:00' : null,
          ownership: {
            effective: payload.data_owner_id
              ? {
                  owner: selected,
                  owner_since: '2026-10-19T12:00:00',
                  asset_id: 5,
                  asset_name: detail.display_name,
                }
              : inherited,
            conflicts: [],
          },
        }
      }
      return route.fulfill({ json: detail })
    }
    return route.fulfill({ json: { items: [], total: 0 } })
  })
  const artifactDir = process.env.E2E_ARTIFACT_DIR
  if (artifactDir) await mkdir(artifactDir, { recursive: true })
  async function capture(name) {
    if (artifactDir)
      await page.screenshot({
        path: `${artifactDir}/asset-ownership-${name}.png`,
        fullPage: true,
        animations: 'disabled',
      })
  }
  await privateAccessMode(page)
  await page.goto('/#assets/5')
  await expect(page.getByRole('heading', { name: 'Customer table' })).toBeVisible()
  await expect(page.getByText('Alex Owner', { exact: true })).toBeVisible()
  await capture('overview')
  await page.getByRole('tab', { name: 'Ownership', exact: true }).click()
  const panel = page.getByRole('tabpanel', { name: 'Ownership' })
  await expect(panel.getByText('Alex Owner', { exact: true })).toBeVisible()
  await expect(panel.getByText('Owner since')).toBeVisible()
  await expect(panel.getByRole('link', { name: 'Customer database' })).toHaveAttribute(
    'href',
    '#assets/2',
  )
  const select = page.getByRole('combobox', { name: 'Data Owner (optional)' })
  for (const [width, theme] of [
    [1600, 'light'],
    [1024, 'light'],
    [768, 'dark'],
    [390, 'light'],
    [390, 'dark'],
    [1600, 'dark'],
  ]) {
    await page.setViewportSize({ width, height: 1000 })
    await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
    await expect(select).toBeVisible()
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
    ).toBeTruthy()
    await select.focus()
    await capture(`${width}-${theme}`)
  }
  await select.press('Enter')
  await page.getByRole('searchbox').fill('Jane')
  await expect(page.getByRole('option', { name: /Jane Owner/ })).toBeVisible()
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('Enter')
  await expect(select).toContainText('Jane Owner')
  await page.getByRole('button', { name: 'Save ownership' }).hover()
  await capture('selected-hover')
  await page.getByRole('button', { name: 'Save ownership' }).click()
  await expect(panel.getByText('Assigned directly to this data asset.')).toBeVisible()
  await expect(panel.getByText('Data ownership saved.')).toBeVisible()
  await select.click()
  await page.getByRole('option', { name: 'None — inherit from parent' }).click()
  await page.getByRole('button', { name: 'Save ownership' }).click()
  await expect(panel.getByText('Inherited from', { exact: false })).toBeVisible()
  expect(writes).toEqual([{ data_owner_id: 8 }, { data_owner_id: null }])
  failSave = true
  await page.getByRole('button', { name: 'Save ownership' }).click()
  await expect(panel.getByRole('alert')).toContainText('Data owner must be an existing user')
  await capture('save-error')
  // Loading an existing direct owner must expose a failed identity lookup and permit retry.
  detail.data_owner_id = owner.id
  detail.ownership = { effective: { ...inherited, asset_id: 5 }, conflicts: [] }
  failUsers = true
  await page.reload()
  await page.getByRole('tab', { name: 'Ownership', exact: true }).click()
  await expect(panel.getByRole('alert')).toContainText('Data owners could not be loaded')
  await expect(select).toBeDisabled()
  await capture('directory-error')
  failUsers = false
  await panel.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(select).toBeEnabled()
  detail.ownership = { effective: null, conflicts: [] }
  await page.reload()
  await page.getByRole('tab', { name: 'Ownership', exact: true }).click()
  await expect(panel).toContainText('No Data Owner is assigned to this asset or its ancestors.')
  await capture('empty')
  detail.ownership = {
    effective: null,
    conflicts: [
      inherited,
      { ...inherited, owner: other, asset_id: 3, asset_name: 'Other database' },
    ],
  }
  await page.reload()
  await page.getByRole('tab', { name: 'Ownership', exact: true }).click()
  await expect(panel.getByRole('alert')).toContainText('Ownership conflict')
  await capture('conflict')
  expect(errors).toEqual([])
})

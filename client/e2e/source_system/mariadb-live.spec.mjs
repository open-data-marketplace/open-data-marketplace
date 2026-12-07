import { mkdir, writeFile } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { continueSourceRegistration } from '../fixtures/source-settings.mjs'

// Opt-in tests use real MariaDB metadata, the Marketplace API and the actual supervised worker.
test.skip(process.env.MARIADB_E2E_LIVE !== '1', 'Requires the authorized local MariaDB demo')
const evidence = '/tmp/marketplace-mariadb'
const headers = { 'X-Marketplace-CSRF': '1' }

// Real setup credentials must not enter textual page dumps or trace action arguments on failures.
process.env.PLAYWRIGHT_NO_COPY_PROMPT = '1'
test.use({ trace: 'off', video: 'off' })

test('MariaDB setup, service configuration, retained credentials, real scans and browsing', async ({
  page,
}) => {
  test.setTimeout(240000)
  await mkdir(evidence, { recursive: true })
  const login = await page.request.post('/api/auth/login', {
    headers,
    data: {
      username: process.env.MARKETPLACE_E2E_USERNAME,
      password: process.env.MARKETPLACE_E2E_PASSWORD,
    },
  })
  expect(login.ok()).toBe(true)
  const get = async (path) => {
    const result = await page.request.get(`/api${path}`)
    expect(result.ok(), path).toBe(true)
    return result.json()
  }
  let sourceId = Number(process.env.MARIADB_E2E_SOURCE_ID)
  if (!sourceId) {
    // Create through the production form, verifying service-name addressing before saving normal Thin-mode authentication.
    await page.goto('/#admin/technical-metadata/source-systems')
    await page.getByRole('button', { name: 'New source system', exact: true }).click()
    await page.locator('#source-system-type').click()
    await page.getByRole('option', { name: 'MariaDB', exact: true }).click()
    await expect(page.locator('.scan-steps')).toHaveCount(0)
    await page.locator('#source-system-name').fill('Local MariaDB Demo')
    await page.locator('#source-system-code').fill('local_mariadb_demo')
    await expect(page.locator('details.source-additional')).toHaveAttribute('open')
    await page.locator('#source-system-data-domain').click()
    await page.getByRole('option', { name: 'Customer', exact: true }).click()
    await continueSourceRegistration(page)
    await expect(page.locator('#source-connection-port')).toHaveValue('3306')
    await page.locator('#source-connection-host').fill(process.env.MARIADB_E2E_HOST || '127.0.0.1')
    await page.locator('#source-connection-port').fill(process.env.MARIADB_E2E_PORT || '3307')
    await page.locator('#source-connection-database').fill('insurance_demo')
    await page.locator('#source-connection-username').fill(process.env.MARIADB_E2E_USER)
    await page.locator('#source-connection-password').fill(process.env.MARIADB_E2E_PASSWORD)
    await page.locator('#source-ssl-mode').click()
    await page.getByRole('option', { name: 'disabled', exact: true }).click()
    const testButton = page
      .locator('.source-test')
      .getByRole('button', { name: 'Test connection', exact: true })
    await page.locator('#source-connection-password').fill('synthetic-invalid-password')
    await testButton.click()
    await expect(
      page.getByText('Authentication failed. Check the username and password.', { exact: true }),
    ).toBeVisible()
    await page
      .locator('section[aria-labelledby="source-connection-title"]')
      .screenshot({ path: `${evidence}/authentication-failure.png` })
    await page.locator('#source-connection-password').fill(process.env.MARIADB_E2E_PASSWORD)
    await page.locator('#source-option-include_view_definitions').check()
    await page.getByRole('checkbox', { name: /Enable automatic scans/ }).uncheck()
    await testButton.click()
    await expect(page.getByText('Connection successful', { exact: true })).toBeVisible()
    await page
      .locator('section[aria-labelledby="source-connection-title"]')
      .screenshot({ path: `${evidence}/connection-verified.png` })
    const created = page.waitForResponse(
      (r) => r.url().endsWith('/source-systems') && r.request().method() === 'POST',
    )
    await page.getByRole('button', { name: 'Create source system', exact: true }).click()
    const saved = await (await created).json()
    sourceId = saved.id
    expect(sourceId).toBeGreaterThan(0)
    await writeFile(
      `${evidence}/created-source.json`,
      JSON.stringify({ source_id: sourceId, code: saved.code }, null, 2),
    )
    await expect(
      page.getByRole('button', { name: 'Create source system', exact: true }),
    ).toHaveCount(0)
    await expect(
      page.getByRole('heading', { name: 'Local MariaDB Demo', exact: true }),
    ).toBeVisible()
    await page.goto(`/#admin/technical-metadata/source-systems/${sourceId}/settings`)
    await expect(
      page.getByRole('button', { name: 'Edit source system', exact: true }),
    ).toBeVisible()
  }
  const base = `/source-systems/${sourceId}`
  const settings = await get(`${base}/connection`)
  expect(settings.database_name).toBe('insurance_demo')
  expect(settings.connector_type).toBe('mariadb')
  expect(Object.hasOwn(settings, 'password')).toBe(false)
  expect(JSON.stringify(settings).includes(process.env.MARIADB_E2E_PASSWORD)).toBe(false)
  const before = await get(`${base}/assets?limit=100`)
  // A saved source and successful connection test do not import Assets.
  if (!process.env.MARIADB_E2E_SOURCE_ID) expect(before.total).toBe(0)
  await page.goto(`/#admin/technical-metadata/source-systems/${sourceId}/settings`)
  await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
  await expect(page.locator('#source-connection-host')).toHaveValue('127.0.0.1')
  await expect(page.locator('#source-connection-username')).toHaveValue(
    process.env.MARIADB_E2E_USER,
  )
  expect((await page.locator('#source-connection-password').inputValue()).length).toBe(0)
  // A missing or inaccessible selected database must not be reported as a successful connection.
  await page.locator('#source-connection-database').fill('marketplace_missing_mariadb_e2e')
  await page
    .locator('.source-test')
    .getByRole('button', { name: 'Test connection', exact: true })
    .click()
  await expect(
    page.getByText('The configured database is missing or inaccessible to this account.', {
      exact: true,
    }),
  ).toBeVisible()
  await page
    .locator('section[aria-labelledby="source-connection-title"]')
    .screenshot({ path: `${evidence}/database-unavailable.png` })
  await page.locator('#source-connection-database').fill('insurance_demo')
  await page.locator('#source-option-read_timeout').fill('31')
  const retained = page.waitForResponse((r) => r.url().endsWith('/connection/test-draft'))
  await page
    .locator('.source-test')
    .getByRole('button', { name: 'Test connection', exact: true })
    .click()
  expect((await retained).ok()).toBe(true)
  await expect(page.getByText('Connection successful', { exact: true })).toBeVisible()
  await page.locator('#source-option-read_timeout').fill('30')
  await page
    .locator('.source-test')
    .getByRole('button', { name: 'Test connection', exact: true })
    .click()
  await expect(page.getByText('Connection successful', { exact: true })).toBeVisible()
  for (const [width, theme] of [
    [1440, 'light'],
    [768, 'light'],
    [390, 'dark'],
  ]) {
    await page.setViewportSize({ width, height: 1000 })
    await page.evaluate((t) => {
      document.documentElement.dataset.theme = t
    }, theme)
    await expect(page.locator('.scan-steps')).toHaveCount(0)
    await page
      .locator('.scan-workflow')
      .screenshot({ path: `${evidence}/configuration-${width}-${theme}.png` })
  }
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'light'
  })
  await page.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Edit source system', exact: true })).toBeVisible()
  expect((await get(`${base}/connection`)).credential_version).toBe(settings.credential_version)
  let ids = before.items.map((a) => a.id).sort((a, b) => a - b)
  const runs = []
  for (let index = 0; index < 2; index++) {
    const accepted = page.waitForResponse(
      (r) => r.url().endsWith(`${base}/sync`) && r.request().method() === 'POST',
    )
    await page.getByRole('button', { name: 'Scan metadata', exact: true }).click()
    const started = await (await accepted).json()
    await expect
      .poll(async () => (await get(`${base}/sync-runs/${started.id}`)).status, { timeout: 90000 })
      .toBe('succeeded')
    const run = await get(`${base}/sync-runs/${started.id}`)
    expect(run.assets_marked_missing).toBe(0)
    const inventory = await get(`${base}/assets?limit=100`)
    expect(inventory.total).toBe(32)
    const nextIds = inventory.items.map((a) => a.id).sort((a, b) => a - b)
    if (index === 1 || before.total) {
      expect(nextIds).toEqual(ids)
      expect(run.assets_created).toBe(0)
      expect(run.assets_updated).toBe(0)
    }
    ids = nextIds
    runs.push(run.id)
    await expect(page.getByRole('dialog')).toContainText('Completed successfully')
    await expect(page.getByRole('dialog')).toContainText('MariaDB reports JSON as LONGTEXT')
    await page.getByRole('dialog').screenshot({ path: `${evidence}/scan-${index + 1}.png` })
    await page.getByRole('dialog').getByRole('button', { name: 'Close', exact: true }).click()
  }
  const assets = await get(`${base}/assets?limit=100`)
  const table = assets.items.find((a) => a.asset_type_code === 'table' && a.name === 'customers')
  const view = assets.items.find((a) => a.asset_type_code === 'view')
  expect(table && view).toBeTruthy()
  for (const [label, asset] of [
    ['table', table],
    ['view', view],
  ]) {
    await page.goto(`/#assets/${asset.id}`)
    await expect(page.getByRole('heading', { name: asset.name, exact: true }).first()).toBeVisible()
    await expect(page.getByText('Loading classification…', { exact: true })).toHaveCount(0)
    await page.screenshot({ path: `${evidence}/${label}-detail.png`, fullPage: true })
  }
  await page.goto(`/#admin/technical-metadata/source-systems/${sourceId}/history`)
  await expect(page.getByRole('table')).toContainText('succeeded')
  await page
    .locator('.source-card')
    .first()
    .screenshot({ path: `${evidence}/scan-history.png` })
  await writeFile(
    `${evidence}/browser-ledger.json`,
    JSON.stringify(
      {
        source_id: sourceId,
        runs,
        table_id: table.id,
        view_id: view.id,
        asset_count: assets.total,
        credential_version: settings.credential_version,
        identities: ids,
      },
      null,
      2,
    ),
  )
  await page.request.post('/api/auth/logout', { headers })
})

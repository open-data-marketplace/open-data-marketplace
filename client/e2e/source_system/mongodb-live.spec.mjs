import { mkdir, writeFile } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { continueSourceRegistration } from '../fixtures/source-settings.mjs'

// Opt-in tests use real MongoDB metadata, the Marketplace API and the actual supervised worker.
test.skip(process.env.MONGO_E2E_LIVE !== '1', 'Requires the authorized local MongoDB demo')
const evidence = '/tmp/marketplace-mongodb'
const headers = { 'X-Marketplace-CSRF': '1' }

// Real setup credentials must not enter textual page dumps or trace action arguments on failures.
process.env.PLAYWRIGHT_NO_COPY_PROMPT = '1'
test.use({ trace: 'off', video: 'off' })

test('MongoDB setup, service configuration, retained credentials, real scans and browsing', async ({
  page,
}) => {
  test.setTimeout(240000)
  page.setDefaultTimeout(15000)
  await mkdir(evidence, { recursive: true })
  const login = await page.request.post('/api/auth/login', {
    headers,
    data: {
      username: process.env.MARKETPLACE_E2E_USERNAME,
      password: process.env.MARKETPLACE_E2E_PASSWORD,
    },
  })
  expect(login.ok()).toBe(true)
  console.log('Authenticated MongoDB browser session')
  const get = async (path) => {
    const result = await page.request.get(`/api${path}`)
    expect(result.ok(), path).toBe(true)
    return result.json()
  }
  let sourceId = Number(process.env.MONGO_E2E_SOURCE_ID)
  if (!sourceId) {
    // Create through the production form with document sampling explicitly disabled by default.
    await page.goto('/#admin/technical-metadata/source-systems')
    await page.getByRole('button', { name: 'New source system', exact: true }).click()
    await page.locator('#source-system-type').click()
    await page.getByRole('option', { name: 'MongoDB', exact: true }).click()
    await expect(page.locator('.scan-steps')).toHaveCount(0)
    await page.locator('#source-system-name').fill('Local MongoDB Demo')
    await page.locator('#source-system-code').fill('local_mongodb_demo')
    await expect(page.locator('details.source-additional')).toHaveAttribute('open')
    await page.locator('#source-system-data-domain').click()
    await page.getByRole('option', { name: 'Customer', exact: true }).click()
    console.log('Selected source type and Data Domain')
    await continueSourceRegistration(page)
    await expect(page.locator('#source-connection-port')).toHaveValue('27017')
    await page.locator('#source-connection-host').fill(process.env.MONGO_E2E_HOST || '127.0.0.1')
    await page.locator('#source-connection-port').fill(process.env.MONGO_E2E_PORT || '27018')
    await page.locator('#source-connection-database').fill('insurance_demo')
    await page.locator('#source-connection-username').fill(process.env.MONGO_E2E_USER)
    await page.locator('#source-connection-password').fill(process.env.MONGO_E2E_PASSWORD)
    await page.locator('#source-option-tls').uncheck()
    await page.locator('#source-option-auth_source').fill('insurance_demo')
    await expect(page.locator('#source-option-sampling')).not.toBeChecked()
    const testButton = page
      .locator('.source-test')
      .getByRole('button', { name: 'Test connection', exact: true })
    await page.locator('#source-connection-password').fill('synthetic-invalid-password')
    console.log('Testing source connection')
    await testButton.click()
    await expect(
      page.getByText('Authentication failed. Check the username and password.', { exact: true }),
    ).toBeVisible()
    await page
      .locator('section[aria-labelledby="source-connection-title"]')
      .screenshot({ path: `${evidence}/authentication-failure.png` })
    await page.locator('#source-connection-password').fill(process.env.MONGO_E2E_PASSWORD)
    await page.getByRole('checkbox', { name: /Enable automatic scans/ }).uncheck()
    console.log('Testing source connection')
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
      page.getByRole('heading', { name: 'Local MongoDB Demo', exact: true }),
    ).toBeVisible()
    await page.goto(`/#admin/technical-metadata/source-systems/${sourceId}/settings`)
    await expect(
      page.getByRole('button', { name: 'Edit source system', exact: true }),
    ).toBeVisible()
  }
  const base = `/source-systems/${sourceId}`
  const settings = await get(`${base}/connection`)
  expect(settings.database_name).toBe('insurance_demo')
  expect(settings.connector_type).toBe('mongodb')
  expect(Object.hasOwn(settings, 'password')).toBe(false)
  expect(JSON.stringify(settings).includes(process.env.MONGO_E2E_PASSWORD)).toBe(false)
  const before = await get(`${base}/assets?limit=100`)
  // A saved source and successful connection test do not import Assets.
  if (!process.env.MONGO_E2E_SOURCE_ID) expect(before.total).toBe(0)
  await page.goto(`/#admin/technical-metadata/source-systems/${sourceId}/settings`)
  await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
  await expect(page.locator('#source-connection-host')).toHaveValue('127.0.0.1')
  await expect(page.locator('#source-connection-username')).toHaveValue(process.env.MONGO_E2E_USER)
  expect((await page.locator('#source-connection-password').inputValue()).length).toBe(0)
  await page.locator('#source-option-socket_timeout_ms').fill('30001')
  const retained = page.waitForResponse((r) => r.url().endsWith('/connection/test-draft'))
  await page
    .locator('.source-test')
    .getByRole('button', { name: 'Test connection', exact: true })
    .click()
  expect((await retained).ok()).toBe(true)
  await expect(page.getByText('Connection successful', { exact: true })).toBeVisible()
  await page.locator('#source-option-socket_timeout_ms').fill('30000')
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
  const runIds = []
  async function scan() {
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
    runIds.push(run.id)
    await expect(page.getByRole('dialog')).toContainText('Completed successfully')
    await page.getByRole('dialog').screenshot({ path: `${evidence}/scan-${runIds.length}.png` })
    await page.getByRole('dialog').getByRole('button', { name: 'Close', exact: true }).click()
    return run
  }
  if (!process.env.MONGO_E2E_SAMPLED) {
    await scan()
    const declared = await get(`${base}/assets?limit=100`)
    expect(declared.total).toBe(15)
    expect(declared.items.filter((a) => a.asset_type_code === 'field')).toHaveLength(10)
    const customer = declared.items.find(
      (a) => a.asset_type_code === 'collection' && a.name === 'customers',
    )
    const details = await get(`/assets/${customer.id}/document-fields?limit=100`)
    expect(details.items.some((a) => a.name === 'created_at' || a.name === 'phone')).toBe(false)
    await page.goto(`/#assets/${customer.id}`)
    await expect(page.getByRole('heading', { name: 'Document fields', exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Expand address', exact: true }).click()
    await expect(page.getByRole('link', { name: 'address.city', exact: true })).toBeVisible()
    await page.screenshot({ path: `${evidence}/declared-fields.png`, fullPage: true })
    await page.goto(`/#admin/technical-metadata/source-systems/${sourceId}/settings`)
    await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
    await page.locator('#source-option-sampling').check()
    await page
      .locator('.source-test')
      .getByRole('button', { name: 'Test connection', exact: true })
      .click()
    await expect(page.getByText('Connection successful', { exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Save changes', exact: true }).click()
    await expect(
      page.getByRole('button', { name: 'Edit source system', exact: true }),
    ).toBeVisible()
  }
  await scan()
  const sampled = await get(`${base}/assets?limit=100`)
  expect(sampled.total).toBe(46)
  expect(sampled.items.filter((a) => a.asset_type_code === 'field')).toHaveLength(41)
  const identities = sampled.items.map((a) => a.id).sort((a, b) => a - b)
  await scan()
  const repeated = await get(`${base}/assets?limit=100`)
  expect(repeated.items.map((a) => a.id).sort((a, b) => a - b)).toEqual(identities)
  await page.reload()
  const assets = await get(`${base}/assets?limit=100`)
  const table = assets.items.find(
    (a) => a.asset_type_code === 'collection' && a.name === 'customers',
  )
  const view = assets.items.find((a) => a.asset_type_code === 'view')
  expect(table && view).toBeTruthy()
  for (const [label, asset] of [
    ['table', table],
    ['view', view],
  ]) {
    await page.goto(`/#assets/${asset.id}`)
    await expect(page.getByRole('heading', { name: asset.name, exact: true }).first()).toBeVisible()
    await expect(page.getByText('Loading classification…', { exact: true })).toHaveCount(0)
    if (label === 'table') {
      await page.getByRole('button', { name: 'Expand address', exact: true }).click()
      await expect(page.getByRole('link', { name: 'address.city', exact: true })).toBeVisible()
      await expect(page.getByRole('table').first()).toContainText('Declared and observed')
    }
    await page.screenshot({ path: `${evidence}/${label}-detail.png`, fullPage: true })
  }
  await page.goto(`/#admin/technical-metadata/source-systems/${sourceId}/history`)
  await expect(page.getByRole('table')).toContainText('succeeded')
  await expect(page.locator('.source-tabs')).toContainText(/Fields\s*41/)
  await page.screenshot({ path: `${evidence}/scan-history.png`, fullPage: true })
  await writeFile(
    `${evidence}/browser-ledger.json`,
    JSON.stringify(
      {
        source_id: sourceId,
        runs: runIds,
        table_id: table.id,
        view_id: view.id,
        asset_count: assets.total,
        credential_version: settings.credential_version,
        identities,
      },
      null,
      2,
    ),
  )
  await page.request.post('/api/auth/logout', { headers })
})

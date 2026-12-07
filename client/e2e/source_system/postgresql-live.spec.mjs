import { mkdir, writeFile } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

// Explicit opt-in uses the real Marketplace worker and PostgreSQL connection; no routes are intercepted.
test.skip(process.env.POSTGRES_E2E_LIVE !== '1', 'Requires an authorized live PostgreSQL source')
const sourceId = Number(process.env.POSTGRES_E2E_SOURCE_ID)
const evidence = '/tmp/marketplace-postgresql'
const headers = { 'X-Marketplace-CSRF': '1' }

test('PostgreSQL configuration, retained credentials, real scans and asset browsing', async ({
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
    const response = await page.request.get(`/api${path}`)
    expect(response.ok(), path).toBe(true)
    return response.json()
  }
  const base = `/source-systems/${sourceId}`
  const settings = await get(`${base}/connection`)
  const before = await get(`${base}/assets?limit=100`)
  const identities = before.items.map((asset) => asset.id).sort((a, b) => a - b)
  await page.goto(`/#admin/technical-metadata/source-systems/${sourceId}/settings`)
  await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
  await expect(page.locator('#source-connection-host')).toHaveValue('127.0.0.1')
  await expect(page.locator('#source-connection-port')).toHaveValue('5433')
  await expect(page.locator('#source-option-schemas')).toHaveValue('customer\ninsurance')
  await expect(page.locator('#source-connection-password')).toHaveValue('')
  await expect(page.locator('.scan-steps')).toHaveCount(0)
  await expect(page.getByText('Multiple data domains', { exact: false })).toHaveCount(0)
  // Changing a non-secret setting tests the actual retained-secret draft endpoint before restoring the setting.
  await page.locator('#source-option-statement_timeout').fill('30001')
  const retained = page.waitForResponse((response) =>
    response.url().endsWith('/connection/test-draft'),
  )
  await page
    .locator('.source-test')
    .getByRole('button', { name: 'Test connection', exact: true })
    .click()
  expect((await retained).ok()).toBe(true)
  await expect(page.getByText('Connection successful', { exact: true })).toBeVisible()
  await page.locator('#source-option-statement_timeout').fill('30000')
  await page
    .locator('.source-test')
    .getByRole('button', { name: 'Test connection', exact: true })
    .click()
  await expect(page.getByText('Connection successful', { exact: true })).toBeVisible()
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.locator('.scan-workflow').screenshot({ path: `${evidence}/configuration-desktop.png` })
  await page.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Edit source system', exact: true })).toBeVisible()
  expect((await get(`${base}/connection`)).credential_version).toBe(settings.credential_version)
  const runs = []
  for (let index = 0; index < 2; index++) {
    const accepted = page.waitForResponse(
      (response) =>
        response.url().endsWith(`${base}/sync`) && response.request().method() === 'POST',
    )
    await page.getByRole('button', { name: 'Scan metadata', exact: true }).click()
    const started = await (await accepted).json()
    await expect
      .poll(async () => (await get(`${base}/sync-runs/${started.id}`)).status, { timeout: 90000 })
      .toBe('succeeded')
    const run = await get(`${base}/sync-runs/${started.id}`)
    expect(run.assets_created).toBe(0)
    if (index === 1) expect(run.assets_updated).toBe(0)
    expect(run.assets_marked_missing).toBe(0)
    runs.push(run.id)
    await expect(page.getByRole('dialog')).toContainText('Completed successfully')
    await page.getByRole('dialog').screenshot({ path: `${evidence}/scan-${index + 1}.png` })
    await page.getByRole('dialog').getByRole('button', { name: 'Close', exact: true }).click()
  }
  const after = await get(`${base}/assets?limit=100`)
  expect(after.items.map((asset) => asset.id).sort((a, b) => a - b)).toEqual(identities)
  const table = after.items.find(
    (asset) => asset.asset_type_code === 'table' && asset.name === 'customers',
  )
  const view = after.items.find((asset) => asset.asset_type_code === 'view')
  expect(table && view).toBeTruthy()
  await page.goto(`/#admin/technical-metadata/source-systems/${sourceId}/history`)
  await expect(page.getByRole('table')).toContainText('succeeded')
  expect((await get(`${base}/sync-runs?limit=1`)).items[0].id).toBe(runs[1])
  await page
    .locator('.source-card')
    .first()
    .screenshot({ path: `${evidence}/scan-history.png` })
  await page.goto(`/#assets/${table.id}`)
  await expect(page.getByRole('heading', { name: 'customers', exact: true }).first()).toBeVisible()
  await page.screenshot({ path: `${evidence}/table-detail.png`, fullPage: true })
  await page.goto(`/#assets/${view.id}`)
  await expect(page.getByRole('heading', { name: view.name, exact: true }).first()).toBeVisible()
  await page.screenshot({ path: `${evidence}/view-detail.png`, fullPage: true })
  await writeFile(
    `${evidence}/browser-ledger.json`,
    JSON.stringify(
      {
        source_id: sourceId,
        runs,
        table_id: table.id,
        view_id: view.id,
        asset_count: after.total,
        credential_version: settings.credential_version,
        identities,
      },
      null,
      2,
    ),
  )
  await page.request.post('/api/auth/logout', { headers })
})

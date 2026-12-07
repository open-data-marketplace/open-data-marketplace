import { expect, test } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { readFile } from 'node:fs/promises'

const manifestPath = process.env.DATA_PRODUCT_PUBLICATION_FIXTURES
const fixtures = manifestPath ? JSON.parse(readFileSync(manifestPath, 'utf8')) : null
const headers = { 'X-Marketplace-CSRF': '1' }
test.skip(
  !manifestPath,
  'Requires the isolated real-API publication fixtures and migrated MySQL application.',
)

async function login(page, role) {
  // Reuse synthetic people with different copied approval responsibilities; credentials stay in the private manifest.
  expect(
    (await page.request.post('/api/auth/login', { headers, data: fixtures.users[role] })).status(),
  ).toBe(200)
  return (await page.request.get('/api/auth/session')).json()
}
async function openContract(page, id, theme) {
  // Exercise the real workspace and native viewer with the existing theme and navigation controls.
  await page.goto(`/#data-use-contracts/${id}`)
  // API login changes the cookie; reload the SPA to read the newly authenticated reviewer.
  await page.reload()
  await page.getByRole('link', { name: 'View contract scope', exact: true }).click()
  await page.evaluate((value) => {
    document.documentElement.dataset.theme = value
  }, theme)
  await expect(page.getByLabel('Selected ODCS revision')).toBeVisible()
}
async function publisherProduct(page, actor) {
  // Create an independent, self-owned published Product so the real review has two distinct accountable people.
  const source = await (
    await page.request.get(`/api/source-systems/${fixtures.source_system_id}`)
  ).json()
  const types = await (await page.request.get('/api/asset-types?limit=100')).json()
  const suffix = `review_${Date.now()}`
  const qualified =
    source.source_type === 'databricks_unity_catalog'
      ? `unity_catalog://${source.code}/publication/consumer/${suffix}`
      : `mysql://${source.code}/publication/${suffix}`
  const createAsset = async (code, name, uri, metadata) => {
    const response = await page.request.post('/api/assets', {
      headers,
      data: {
        name,
        asset_type_id: types.items.find((type) => type.code === code).id,
        source_system_id: source.id,
        external_qualified_name: uri,
        metadata_json: metadata,
      },
    })
    expect(response.status()).toBe(201)
    return response.json()
  }
  const table = await createAsset('table', suffix, qualified, {
    primary_key: null,
    foreign_keys: [],
    indexes: [],
    constraints: [],
  })
  const column = await createAsset('column', 'value', `${qualified}/value`, {
    native_type: 'VARCHAR(255)',
    nullable: true,
    constraints: [],
  })
  const relationships = await (
    await page.request.get('/api/asset-relationship-types?limit=100')
  ).json()
  expect(
    (
      await page.request.post('/api/asset-relationships', {
        headers,
        data: {
          source_asset_id: table.id,
          target_asset_id: column.id,
          relationship_type_id: relationships.items.find((type) => type.code === 'contains').id,
        },
      })
    ).status(),
  ).toBe(201)
  const created = await page.request.post('/api/data-products/ui-creations', {
    headers,
    data: {
      name: `Publisher review ${suffix}`,
      definition: 'Independent real owner projection',
      type: 'subject-oriented',
      update_frequency: 'daily',
      data_product_owner_id: actor.id,
      domain_id: fixtures.domain_id,
      certification_status: false,
      status: 'build',
    },
  })
  expect(created.status()).toBe(201)
  const product = await created.json()
  for (const asset of [table, column])
    expect(
      (
        await page.request.post(`/api/data-products/${product.id}/assets`, {
          headers,
          data: { asset_id: asset.id },
        })
      ).ok(),
    ).toBe(true)
  const latest = await (await page.request.get(`/api/data-products/${product.id}`)).json()
  const published = await page.request.put(`/api/data-products/${product.id}/ui-updates`, {
    headers: { ...headers, 'If-Match': `"${latest.last_updated}"` },
    data: { status: 'published' },
  })
  expect(published.status()).toBe(200)
  return published.json()
}

for (const [name, width, height, theme] of [
  ['desktop-light', 1440, 900, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`stored ODCS versions, family sharing and final approval: ${name}`, async ({ page }) => {
    // Every case creates a new contract; its published Products and their existing consumers remain unchanged.
    expect(fixtures.schema).toMatch(/_test$/)
    await page.setViewportSize({ width, height })
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    const publisher = await login(page, 'publisher')
    const shared = await (
      await page.request.get(`/api/data-products/${fixtures.products.steward_v2}`)
    ).json()
    const engineering = await publisherProduct(page, publisher)
    expect(engineering.data_product_owner_id).toBe(publisher.id)
    expect(shared.current_published_version).toBeTruthy()
    const submitted = await page.request.post('/api/data-use-contracts', {
      headers,
      data: {
        use_case_activity_id: fixtures.use_case_activity_id,
        data_product_ids: [shared.id, engineering.id],
        purpose: `Stored ODCS contract ${name} ${Date.now()}`,
        justification: 'Validate independent owner decisions and immutable YAML.',
        start_date: '2026-11-01',
      },
    })
    expect(submitted.status()).toBe(201)
    const contract = await submitted.json()
    const path = `/api/data-use-contracts/${contract.id}`
    const current = async () =>
      (await page.request.get(`${path}/revisions/current?include_document=true`)).json()
    const first = await current()
    expect(first.odcs_document.version).toBe('1')
    expect(first.odcs_document.status).toBe('proposed')
    expect(first.odcs_yaml).toBeTruthy()
    await openContract(page, contract.id, theme)
    const other = page.getByRole('article', { name: `${shared.name} schema`, exact: true })
    await expect(other.getByRole('combobox', { name: / access$/ })).toHaveCount(0)
    await page.getByRole('link', { name: 'Overview', exact: true }).click()
    await page
      .getByRole('button', {
        name: `Pending approval for ${engineering.name}; approve usage`,
        exact: true,
      })
      .click()
    const review = page.getByRole('dialog', { name: 'Approve data product usage?', exact: true })
    await review.locator('.table-toggle').first().click()
    await review
      .getByRole('combobox', { name: / access$/ })
      .first()
      .selectOption('exclude')
    await review
      .getByLabel('Reason for changes or rejection')
      .fill('Exclude an unnecessary field from my Product.')
    await review.getByRole('button', { name: 'Validate policies', exact: true }).click()
    await expect(review.getByRole('button', { name: 'Save addendum', exact: true })).toHaveCount(0)
    await review.getByRole('button', { name: 'Approve usage', exact: true }).click()
    await expect.poll(async () => (await current()).odcs_document.version).toBe('2')
    expect((await current()).odcs_document.status).toBe('proposed')

    await login(page, 'owner')
    await openContract(page, contract.id, theme)
    await page.getByRole('link', { name: 'Overview', exact: true }).click()
    await page
      .getByRole('button', {
        name: `Pending approval for ${shared.name}; approve usage`,
        exact: true,
      })
      .click()
    await review.getByRole('button', { name: 'Approve usage', exact: true }).click()
    await expect.poll(async () => (await current()).odcs_document.status).toBe('active')
    const final = await current()
    const approved = await (await page.request.get(path)).json()
    expect(final.odcs_document.version).toBe('3')
    expect(approved.status).toBe('approved')
    expect(approved.effective_revision_id).toBe(final.id)
    expect(approved.implemented_revision_id).toBeNull()
    expect(
      (await (await page.request.get(`${path}/revisions/${first.id}?include_document=true`)).json())
        .odcs_yaml,
    ).toBe(first.odcs_yaml)
    await page.getByRole('link', { name: 'View contract scope', exact: true }).click()
    await page.getByRole('button', { name: 'View as ODCS', exact: true }).click()
    const viewer = page.getByRole('dialog')
    await expect(viewer.getByLabel('Complete read-only ODCS YAML')).toContainText('active')
    const download = page.waitForEvent('download')
    await viewer.getByRole('button', { name: 'Download .yaml', exact: true }).click()
    expect(await readFile(await (await download).path(), 'utf8')).toBe(final.odcs_yaml)
    await page.screenshot({ path: `test-results/duc-fix-real-${name}.png` })
    await viewer.getByLabel('YAML revision').selectOption(String(first.id))
    await expect(viewer.getByLabel('Complete read-only ODCS YAML')).toContainText('proposed')
    await page.keyboard.press('Escape')
    await page.getByRole('button', { name: 'View as ODCS', exact: true }).click()
    await viewer.getByRole('button', { name: 'Changes', exact: true }).click()
    await viewer.getByLabel('Base revision').selectOption(String(first.id))
    await viewer.getByLabel('Target revision').selectOption(String(final.id))
    await expect(viewer.locator('.contract-diff-added').first()).toBeVisible()
    expect(errors).toEqual([])
  })
}

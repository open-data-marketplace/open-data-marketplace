import { expect, test } from '@playwright/test'
import { readFileSync } from 'node:fs'

const manifestPath = process.env.DATA_PRODUCT_PUBLICATION_FIXTURES
const fixtures = manifestPath ? JSON.parse(readFileSync(manifestPath, 'utf8')) : null
const headers = { 'X-Marketplace-CSRF': '1' }
const reason =
  'Assets cannot be removed after publication because data use contracts may depend on them.'
test.skip(!manifestPath, 'Requires an isolated seeded MySQL publication application.')

async function createOutput(page, name) {
  // Give each scenario a new unclaimed table without changing any seeded interface.
  name = `${name}_${Date.now()}`
  const types = await (await page.request.get('/api/asset-types?limit=100')).json()
  const response = await page.request.post('/api/assets', {
    headers,
    data: {
      asset_type_id: types.items.find((type) => type.code === 'table').id,
      name,
      external_qualified_name: `mysql://membership-browser/${Date.now()}/${name}`,
      metadata_json: { primary_key: null, foreign_keys: [], indexes: [], constraints: [] },
    },
  })
  expect(response.status()).toBe(201)
  return response.json()
}

for (const [name, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-dark', 1440, 900, 'dark'],
  ['tablet-light', 900, 1100, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`retained memberships, versioned addition and working removal: ${name}`, async ({
    page,
  }) => {
    // Exercise actual Vue controls and real API writes at narrow and wide sizes.
    expect(fixtures.schema).toMatch(/_test$/)
    await page.setViewportSize({ width, height })
    expect(
      (
        await page.request.post('/api/auth/login', { headers, data: fixtures.users.publisher })
      ).status(),
    ).toBe(200)
    const actor = await (await page.request.get('/api/auth/session')).json()
    const initial = await createOutput(page, `initial_${name}`)
    const creation = await page.request.post('/api/data-products', {
      headers,
      data: {
        name: `Retained interface ${name} ${Date.now()}`,
        definition: 'An independently published interface for membership validation.',
        type: 'subject-oriented',
        update_frequency: 'daily',
        data_product_owner_id: actor.id,
        domain_id: fixtures.domain_id,
        certification_status: false,
        exposed_asset_ids: [initial.id],
      },
    })
    expect(creation.status()).toBe(201)
    const before = await creation.json()
    const productId = before.id
    const path = `/api/data-products/${productId}`
    const oldYaml = await (
      await page.request.get(`${path}/releases/${before.current_published_version}/yaml`)
    ).json()
    const addition = await createOutput(page, `membership_${name}`)
    await page.goto(`/#products/${productId}/edit`)
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    await page.getByRole('tab', { name: 'Data assets', exact: true }).click()
    const manager = page.locator('.asset-manager')
    await expect(manager.getByText(reason, { exact: true })).toBeVisible()
    const remove = manager.locator('.asset-manager__remove').first()
    await expect(remove).toBeVisible()
    await expect(remove).toBeDisabled()
    await expect(
      page.locator(`[id="${await remove.getAttribute('aria-describedby')}"]`),
    ).toHaveText(reason)
    await expect(remove).toHaveCSS('cursor', 'not-allowed')
    await remove.hover({ force: true })
    await page.screenshot({ path: `test-results/membership-protected-${name}.png` })
    await manager.getByPlaceholder('Search data assets...').fill(addition.name)
    const row = manager.locator('li').filter({ hasText: addition.name })
    await expect(row.getByRole('button', { name: 'Link', exact: true })).toBeEnabled()
    await row.getByRole('button', { name: 'Link', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Publish a Data Product release', exact: true })
    await expect(dialog).toBeVisible()
    // Cancelling an addition must not quietly preselect it in a later manual proposal.
    await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
    await page.getByRole('tab', { name: 'Details', exact: true }).click()
    await page.getByRole('button', { name: 'Manage outputs in a publication', exact: true }).click()
    await dialog.getByPlaceholder('Search data assets...').fill(addition.name)
    await expect(
      dialog
        .locator('li')
        .filter({ hasText: addition.name })
        .getByRole('button', { name: 'Add asset to data product', exact: true }),
    ).toBeEnabled()
    await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
    await page.getByRole('tab', { name: 'Data assets', exact: true }).click()
    await manager.getByPlaceholder('Search data assets...').fill(addition.name)
    await row.getByRole('button', { name: 'Link', exact: true }).click()
    await expect(dialog.locator('.asset-manager__remove').first()).toBeDisabled()
    await expect(dialog.getByText(reason, { exact: true })).toBeVisible()
    const [major, minor] = before.current_published_version.split('.').map(Number)
    const version = `${major}.${minor + 1}.0`
    await dialog.getByLabel('Semantic version').fill(version)
    await dialog.getByRole('button', { name: 'Validate publication', exact: true }).click()
    await dialog.locator('input[type="checkbox"]').check()
    await dialog.getByRole('button', { name: 'Publish validated release', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    await expect(
      manager
        .locator('li')
        .filter({ hasText: addition.name })
        .getByRole('button', { name: 'Remove', exact: true }),
    ).toBeDisabled()
    expect((await (await page.request.get(path)).json()).current_published_version).toBe(version)
    expect(
      (
        await (
          await page.request.get(`${path}/releases/${before.current_published_version}/yaml`)
        ).json()
      ).yaml_text,
    ).toBe(oldYaml.yaml_text)
    const linked = await (await page.request.get(`${path}/assets?limit=100`)).json()
    expect(linked.items.some((link) => link.asset.id === addition.id)).toBe(true)
    expect(linked.removal_allowed).toBe(false)
    const denied = await page.request.delete(`${path}/assets/${addition.id}`, { headers })
    expect(denied.status()).toBe(409)
    expect((await denied.json()).detail.code).toBe('published_product_asset_removal_forbidden')

    // Working Products retain their existing authorized unlink confirmation and keep the Asset itself.
    const draftPath = `/api/data-products/${fixtures.products.unpublished}`
    const draftAsset = await createOutput(page, `working_${name}`)
    expect(
      (
        await page.request.post(`${draftPath}/assets`, {
          headers,
          data: { asset_id: draftAsset.id },
        })
      ).ok(),
    ).toBe(true)
    await page.goto(`/#products/${fixtures.products.unpublished}/edit`)
    await page.getByRole('tab', { name: 'Data assets', exact: true }).click()
    const draftRemove = page
      .locator('.asset-manager li')
      .filter({ hasText: draftAsset.name })
      .getByRole('button', { name: 'Remove', exact: true })
    await expect(draftRemove).toBeEnabled()
    await expect(page.getByText(reason, { exact: true })).toHaveCount(0)
    await draftRemove.click()
    await page.getByRole('dialog').getByRole('button', { name: 'Remove link', exact: true }).click()
    await expect(draftRemove).toHaveCount(0)
    expect((await page.request.get(`/api/assets/${draftAsset.id}`)).ok()).toBe(true)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  })
}

import { expect, test } from '@playwright/test'
import { readFileSync } from 'node:fs'

const manifestPath = process.env.DATA_PRODUCT_PUBLICATION_FIXTURES
const fixtures = manifestPath ? JSON.parse(readFileSync(manifestPath, 'utf8')) : null
const headers = { 'X-Marketplace-CSRF': '1' }
test.skip(!manifestPath, 'Requires a seeded isolated real-API MySQL application.')

async function choose(page, id, label) {
  // Exercise the shared accessible select through its displayed lifecycle choices.
  await page.locator(`#${id}`).click()
  await page.getByRole('option', { name: new RegExp(`^${label}`) }).click()
}

for (const [name, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-dark', 1440, 900, 'dark'],
  ['tablet-light', 900, 1100, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`real first publication, failure, revision and retirement: ${name}`, async ({ page }) => {
    // Every scenario owns a new Product and output; it never resets shared fixtures.
    expect(fixtures.schema).toMatch(/_test$/)
    await page.setViewportSize({ width, height })
    const login = await page.request.post('/api/auth/login', {
      data: fixtures.users.publisher,
      headers,
    })
    expect(login.status()).toBe(200)
    const actor = await (await page.request.get('/api/auth/session')).json()
    await page.goto('/#products/create')
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    await page.locator('#data-product-name').fill(`Publication lifecycle ${name} ${Date.now()}`)
    await page.locator('#data-product-definition').fill('Working purpose without a declaration.')
    await page.locator('#data-product-domain').click()
    await page
      .getByRole('option')

      .first()
      .click()
    await choose(page, 'data-product-type', 'Subject-oriented')
    await choose(page, 'data-product-status', 'Build')
    await choose(page, 'data-product-frequency', 'Daily')
    await page.locator('input[type="radio"][value="false"]').check()
    const creation = page.waitForResponse(
      (response) =>
        response.url().endsWith('/api/data-products/ui-creations') &&
        response.request().method() === 'POST',
    )
    await page.locator('form button[type="submit"]').click()
    const created = await creation
    expect(created.status()).toBe(201)
    const product = await created.json()
    expect(product.data_product_owner_id).toBe(actor.id)
    expect(product.status).toBe('build')
    expect(product.current_published_version).toBeNull()
    const path = `/api/data-products/${product.id}`
    expect((await (await page.request.get(`${path}/release-summaries`)).json()).total).toBe(0)
    await page.goto(`/#products/${product.id}`)
    const view = page.getByRole('button', { name: 'View contract', exact: true })
    await expect(view).toBeDisabled()
    await expect(view).toHaveAttribute('title', /No managed declaration/)

    await page.goto(`/#products/${product.id}/edit`)
    await expect(page.locator('#data-product-name')).toBeVisible()
    await choose(page, 'data-product-status', 'Published')
    await page.locator('#data-product-definition').fill('Retain this purpose after rejection.')
    await page.locator('.data-product-editor__save').click()
    await expect(page.getByRole('alert')).toContainText('Link at least one data asset')
    await expect(page.locator('#data-product-definition')).toHaveValue(
      'Retain this purpose after rejection.',
    )
    expect((await (await page.request.get(path)).json()).status).toBe('build')
    expect((await (await page.request.get(`${path}/release-summaries`)).json()).total).toBe(0)
    await page.screenshot({ path: `test-results/lifecycle-failure-${name}.png` })

    // Give the failed proposal a real explicit output and let the original submission succeed.
    const types = await (await page.request.get('/api/asset-types?limit=100')).json()
    const tableType = types.items.find((item) => item.code === 'table')
    const output = await page.request.post('/api/assets', {
      headers,
      data: {
        name: `Publication output ${name}`,
        asset_type_id: tableType.id,
        external_qualified_name: `mysql://publication-ui/${product.id}/output`,
        metadata_json: { primary_key: null, foreign_keys: [], indexes: [], constraints: [] },
      },
    })
    expect(output.status()).toBe(201)
    const asset = await output.json()
    expect(
      (await page.request.post(`${path}/assets`, { headers, data: { asset_id: asset.id } })).ok(),
    ).toBe(true)
    // A second steward can still hold Build while the first completes publication.
    const stale = await page.context().newPage()
    await stale.goto(`/#products/${product.id}/edit`)
    await stale.locator('#data-product-definition').fill('Retained stale input')
    let releaseSave
    await page.route(`**${path}/ui-updates`, async (route) => {
      if (route.request().method() !== 'PUT') return route.continue()
      // Hold the real response to inspect the existing pending state and duplicate-submit guard.
      const response = await route.fetch()
      releaseSave = () => route.fulfill({ response })
    })
    await page.locator('.data-product-editor__save').click()
    await expect(page.locator('.data-product-editor__save')).toBeDisabled()
    await expect(page.locator('.data-product-editor__hero-metadata')).toContainText('Build')
    await expect.poll(() => !!releaseSave).toBe(true)
    await releaseSave()
    await page.unroute(`**${path}/ui-updates`)
    await expect(page).toHaveURL(/#products$/)
    await page.goto(`/#products/${product.id}`)
    await expect(page.locator('.product-version-badge')).toHaveText('v1.0.0')
    await expect(view).toBeEnabled()
    const original = await (await page.request.get(`${path}/releases/1.0.0/yaml`)).json()
    // The stale UI reaches the revision precondition and preserves the draft for review.
    await stale.locator('.data-product-editor__save').click()
    await expect(stale.getByRole('alert')).toContainText('changed while you were editing')
    await expect(stale.locator('#data-product-definition')).toHaveValue('Retained stale input')
    await stale.close()
    expect(original.generated).toBe(true)
    expect(original.yaml_text).toContain('Retain this purpose after rejection.')
    await view.click()
    const viewer = page.getByRole('dialog', { name: 'Data product contract', exact: true })
    await expect(viewer).toContainText('Generated from the published release')
    await expect(viewer.getByLabel('Complete read-only ODPS YAML')).toContainText(
      'Retain this purpose',
    )
    await page.screenshot({ path: `test-results/lifecycle-viewer-${name}.png` })
    await page.keyboard.press('Escape')

    await page.goto(`/#products/${product.id}/edit`)
    await page.locator('#data-product-definition').fill('A clarified published purpose.')
    await page.locator('.data-product-editor__save').click()
    await expect(page).toHaveURL(/#products$/)
    await page.goto(`/#products/${product.id}`)
    await expect(page.locator('.product-version-badge')).toHaveText('v1.0.1')
    expect((await (await page.request.get(`${path}/releases/1.0.0/yaml`)).json()).yaml_text).toBe(
      original.yaml_text,
    )

    for (const lifecycle of ['Contained', 'Retired']) {
      await page.goto(`/#products/${product.id}/edit`)
      await page.locator('#data-product-status').click()
      for (const label of ['Ideation', 'Design', 'Build'])
        await expect(page.getByRole('option', { name: new RegExp(`^${label}`) })).toHaveCount(0)
      await page.getByRole('option', { name: new RegExp(`^${lifecycle}`) }).click()
      await page.locator('.data-product-editor__save').click()
      await expect(page).toHaveURL(/#products$/)
      await page.goto(`/#products/${product.id}`)
      await expect(view).toBeEnabled()
      const latest = await (await page.request.get(path)).json()
      const denied = await page.request.put(`${path}/ui-updates`, {
        headers: { ...headers, 'If-Match': `"${latest.last_updated}"` },
        data: { status: 'build' },
      })
      expect(denied.status()).toBe(409)
      expect((await denied.json()).detail.code).toBe('PRODUCT_STATUS_TRANSITION')
      await view.click()
      await expect(viewer.getByLabel('Complete read-only ODPS YAML')).toContainText(
        'A clarified published purpose.',
      )
      await page.keyboard.press('Escape')
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  })
}

for (const [name, width, height, theme] of [
  ['owner-desktop', 1440, 900, 'light'],
  ['owner-mobile', 390, 844, 'dark'],
]) {
  test(`accepted owner transfer publishes a minor release: ${name}`, async ({ page }) => {
    // Each transfer keeps its original declaration and owner authoritative until the new release commits.
    await page.setViewportSize({ width, height })
    const login = async (actor) => {
      const response = await page.request.post('/api/auth/login', {
        data: fixtures.users[actor],
        headers,
      })
      expect(response.status()).toBe(200)
    }
    await login('owner')
    const nominee = await (await page.request.get('/api/auth/session')).json()
    await login('publisher')
    const publisher = await (await page.request.get('/api/auth/session')).json()
    const title = `Owner transfer ${name} ${Date.now()}`
    const created = await page.request.post('/api/data-products/ui-creations', {
      headers,
      data: {
        name: title,
        definition: 'Published owner transfer validation.',
        type: 'subject-oriented',
        update_frequency: 'daily',
        data_product_owner_id: publisher.id,
        domain_id: fixtures.domain_id,
        certification_status: false,
        status: 'build',
      },
    })
    expect(created.status()).toBe(201)
    const product = await created.json()
    const path = `/api/data-products/${product.id}`
    const types = await (await page.request.get('/api/asset-types?limit=100')).json()
    const output = await page.request.post('/api/assets', {
      headers,
      data: {
        name: title,
        asset_type_id: types.items.find((item) => item.code === 'table').id,
        external_qualified_name: `mysql://owner-transfer/${product.id}/table`,
        metadata_json: { primary_key: null, foreign_keys: [], indexes: [], constraints: [] },
      },
    })
    expect(output.status()).toBe(201)
    expect(
      (
        await page.request.post(`${path}/assets`, {
          headers,
          data: { asset_id: (await output.json()).id },
        })
      ).ok(),
    ).toBe(true)
    const latest = await (await page.request.get(path)).json()
    expect(
      (
        await page.request.put(`${path}/ui-updates`, {
          headers: { ...headers, 'If-Match': `"${latest.last_updated}"` },
          data: { status: 'published' },
        })
      ).ok(),
    ).toBe(true)
    const original = await (await page.request.get(`${path}/releases/1.0.0/yaml`)).json()
    const transfer = await page.request.post(`${path}/ownership-proposals`, {
      headers,
      data: { data_product_owner_id: nominee.id },
    })
    expect(transfer.status()).toBe(200)
    expect((await transfer.json()).data_product_owner_id).toBe(publisher.id)
    await page.goto(`/#products/${product.id}/edit`)
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    await expect(
      page.getByRole('status').filter({ hasText: 'Ownership transfer requested' }),
    ).toBeVisible()
    await page.screenshot({ path: `test-results/transfer-pending-${name}.png`, fullPage: true })
    await login('owner')
    await page.goto('/#my-tasks')
    await page
      .getByRole('button', { name: `Acknowledge ownership of ${title}`, exact: true })
      .click()
    const dialog = page.getByRole('dialog', { name: 'Acknowledge ownership?' })
    await dialog
      .getByLabel('Motivation')
      .fill('I accept responsibility for this published Product.')
    await dialog.getByRole('button', { name: 'Acknowledge', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    expect((await (await page.request.get(path)).json()).data_product_owner_id).toBe(publisher.id)
    await login('publisher')
    // Retrying nomination after acceptance must not publish or discard the acceptance.
    const repeated = await page.request.post(`${path}/ownership-proposals`, {
      headers,
      data: { data_product_owner_id: nominee.id },
    })
    expect((await repeated.json()).current_published_version).toBe('1.0.0')
    await page.goto(`/#products/${product.id}/edit`)
    await expect(
      page
        .getByRole('status')
        .filter({ hasText: 'Save changes to publish the owner transfer as a minor release' }),
    ).toBeVisible()
    await page.screenshot({ path: `test-results/transfer-accepted-${name}.png`, fullPage: true })
    await page.locator('.data-product-editor__save').click()
    await expect(page).toHaveURL(/#products$/)
    const released = await (await page.request.get(path)).json()
    expect(released.data_product_owner_id).toBe(nominee.id)
    expect(released.current_published_version).toBe('1.1.0')
    expect(released.pending_data_product_owner_id).toBeNull()
    expect((await (await page.request.get(`${path}/releases/1.0.0/yaml`)).json()).yaml_text).toBe(
      original.yaml_text,
    )
    await page.goto(`/#products/${product.id}`)
    await expect(page.locator('.product-version-badge')).toHaveText('v1.1.0')
    await page.getByRole('button', { name: 'View contract', exact: true }).click()
    await expect(page.getByLabel('Complete read-only ODPS YAML')).toContainText(nominee.username)
  })
}

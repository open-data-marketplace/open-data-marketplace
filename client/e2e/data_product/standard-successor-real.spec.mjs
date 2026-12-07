import { expect, test } from '@playwright/test'
import { readFileSync } from 'node:fs'

const manifestPath = process.env.DATA_PRODUCT_PUBLICATION_FIXTURES
const fixtures = manifestPath ? JSON.parse(readFileSync(manifestPath, 'utf8')) : null
const headers = { 'X-Marketplace-CSRF': '1' }
test.skip(!fixtures, 'Requires an isolated seeded MySQL development application.')

async function predecessor(page, suffix) {
  // Each browser scenario owns a published predecessor, leaving shared fixture majors available.
  const actor = await (await page.request.get('/api/auth/session')).json()
  const created = await page.request.post('/api/data-products/ui-creations', {
    headers,
    data: {
      name: `Standard successor ${suffix} ${Date.now()}`,
      definition: 'Original purpose',
      type: 'subject-oriented',
      update_frequency: 'daily',
      domain_id: fixtures.domain_id,
      data_product_owner_id: actor.id,
      certification_status: false,
      status: 'build',
    },
  })
  expect(created.status()).toBe(201)
  const product = await created.json()
  const types = await (await page.request.get('/api/asset-types?limit=100')).json()
  const asset = await page.request.post('/api/assets', {
    headers,
    data: {
      name: `Successor output ${suffix}`,
      asset_type_id: types.items.find((item) => item.code === 'table').id,
      external_qualified_name: `mysql://standard-successor/${product.id}/table`,
      metadata_json: { primary_key: null, foreign_keys: [], indexes: [], constraints: [] },
    },
  })
  expect(asset.status()).toBe(201)
  const output = await asset.json()
  expect(
    (
      await page.request.post(`/api/data-products/${product.id}/assets`, {
        headers,
        data: { asset_id: output.id },
      })
    ).ok(),
  ).toBe(true)
  const published = await page.request.put(`/api/data-products/${product.id}`, {
    headers,
    data: { status: 'published' },
  })
  expect(published.status()).toBe(200)
  return await published.json()
}

async function selectPredecessor(page, product) {
  // Search and selection use the existing keyboard-accessible typeahead, including version context.
  await page.getByLabel('New major version of an existing data product', { exact: true }).check()
  await page.locator('#data-product-predecessor').click()
  const search = page.getByRole('searchbox', { name: 'Search by product name or domain...' })
  await search.fill(product.name)
  const option = page.getByRole('option', { name: new RegExp(product.name) })
  await expect(option).toContainText('v1.0.0')
  await expect(option).toContainText(`#${product.id}`)
  await search.press('ArrowDown')
  await search.press('Enter')
  await expect(page.locator('#data-product-proposed-version')).toHaveValue('2.0.0')
  await expect(page.locator('#data-product-proposed-version')).toHaveAttribute('readonly', '')
}

for (const [name, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-dark', 1440, 900, 'dark'],
  ['mobile-light', 390, 844, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`standard successor selection, conflict, creation and navigation: ${name}`, async ({
    page,
  }) => {
    // Test the rendered form and the actual backend transaction rather than mocked successful writes.
    await page.setViewportSize({ width, height })
    expect(
      (
        await page.request.post('/api/auth/login', { headers, data: fixtures.users.publisher })
      ).ok(),
    ).toBe(true)
    const original = await predecessor(page, name)
    const originalYaml = await (
      await page.request.get(`/api/data-products/${original.id}/releases/1.0.0/yaml`)
    ).json()
    await page.goto('/#products/create')
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    await expect(page.getByLabel('New independent data product', { exact: true })).toBeChecked()
    await expect(page.locator('#data-product-predecessor')).toHaveCount(0)
    await page.locator('#data-product-name').fill(`Authored successor ${name}`)
    await page
      .locator('#data-product-definition')
      .fill('Keep this authored purpose after a conflict.')
    await selectPredecessor(page, original)
    await expect(page.locator('#data-product-name')).toHaveValue(original.name)
    await expect(page.locator('#data-product-status')).toContainText('Build')
    await expect(page.locator('#data-product-domain')).toBeDisabled()
    await expect(
      page.getByText('Ownership must be acknowledged again before publication.', { exact: false }),
    ).toBeVisible()
    await page.getByLabel('New independent data product', { exact: true }).check()
    await expect(page.locator('#data-product-proposed-version')).toHaveCount(0)
    await selectPredecessor(page, original)
    await expect(page.locator('#data-product-name')).toHaveValue(original.name)
    await page.locator('#data-product-name').fill(`Authored successor ${name}`)
    await expect(page.locator('.asset-manager__remove')).toBeEnabled()
    await page.screenshot({ path: `test-results/standard-successor-${name}.png`, fullPage: true })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    // The first recoverable response retains fields and presents the authorized existing-proposal link.
    await page.route('**/api/data-products/ui-creations', async (route) =>
      route.fulfill({
        status: 409,
        contentType: 'application/json',
        body: JSON.stringify({
          detail: {
            code: 'SUCCESSOR_EXISTS',
            message: 'The immediate successor already exists.',
            existing_successor: { id: original.id, name: original.name },
          },
        }),
      }),
    )
    await page.locator('form button[type="submit"]').click()
    await expect(page.getByRole('alert')).toContainText('successor already exists')
    await expect(page.locator('#data-product-definition')).toHaveValue(
      'Keep this authored purpose after a conflict.',
    )
    await expect(
      page.getByRole('link', { name: `Open existing successor: ${original.name}` }),
    ).toBeVisible()
    await page.screenshot({
      path: `test-results/standard-successor-conflict-${name}.png`,
      fullPage: true,
    })
    await page.unroute('**/api/data-products/ui-creations')
    let releaseResponse
    await page.route('**/api/data-products/ui-creations', async (route) => {
      const response = await route.fetch()
      releaseResponse = () => route.fulfill({ response })
    })
    const creation = page.waitForResponse(
      (response) =>
        response.url().endsWith('/api/data-products/ui-creations') &&
        response.request().method() === 'POST',
    )
    await page.locator('form button[type="submit"]').click()
    await expect(page.locator('form button[type="submit"]')).toBeDisabled()
    await expect.poll(() => !!releaseResponse).toBe(true)
    await releaseResponse()
    const response = await creation
    expect(response.status()).toBe(201)
    const successor = await response.json()
    expect(successor.family_id).toBe(original.family_id)
    expect(successor.predecessor_id).toBe(original.id)
    expect(successor.proposed_version).toBe('2.0.0')
    expect(successor.current_published_version).toBeNull()
    expect(successor.publication_method).toBe('steward_ui')
    expect(successor.ownership_acknowledged).toBe(false)
    await expect(page).toHaveURL(new RegExp(`#products/${successor.id}$`))
    await expect(page.getByText('Proposed v2.0.0', { exact: true })).toBeVisible()
    await expect(page.locator('.data-product-publication-badges')).toContainText('Created via UI')
    await expect(page.locator('.data-product-publication-badges')).not.toContainText(
      'Steward-published',
    )
    await expect(page.getByRole('button', { name: 'View contract', exact: true })).toBeDisabled()
    await expect(page.locator(`a[href="#products/${original.id}"]`).first()).toBeVisible()
    expect(
      (
        await (
          await page.request.get(`/api/data-products/${successor.id}/release-summaries`)
        ).json()
      ).total,
    ).toBe(0)
    expect(
      (
        await (
          await page.request.get(`/api/data-products/${original.id}/releases/1.0.0/yaml`)
        ).json()
      ).yaml_text,
    ).toBe(originalYaml.yaml_text)
    // Both public entry points now share duplicate detection and never skip straight from v1 to v3.
    const duplicate = await page.request.post('/api/data-products', {
      headers,
      data: {
        name: original.name,
        definition: original.definition,
        type: original.type,
        update_frequency: original.update_frequency,
        domain_id: original.domain_id,
        data_product_owner_id: original.data_product_owner_id,
        certification_status: false,
        predecessor_id: original.id,
      },
    })
    expect(duplicate.status()).toBe(409)
    expect((await duplicate.json()).detail.existing_successor.id).toBe(successor.id)
    await page.screenshot({
      path: `test-results/standard-successor-created-${name}.png`,
      fullPage: true,
    })
  })
}

for (const [name, width, height, theme] of [
  ['desktop', 1536, 1024, 'light'],
  ['mobile', 390, 844, 'dark'],
]) {
  test(`predecessor result pagination preserves query and keyboard access: ${name}`, async ({
    page,
  }) => {
    // Isolate paginated read presentation; creation and authority use real API checks in the scenarios above.
    await page.setViewportSize({ width, height })
    expect(
      (
        await page.request.post('/api/auth/login', { headers, data: fixtures.users.publisher })
      ).ok(),
    ).toBe(true)
    const searches = []
    await page.route('**/api/data-products/predecessor-choices?*', async (route) => {
      const url = new URL(route.request().url())
      searches.push({
        query: url.searchParams.get('search'),
        offset: url.searchParams.get('offset'),
      })
      const offset = Number(url.searchParams.get('offset'))
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          items: [
            {
              id: 1000 + offset,
              name: offset ? 'Portfolio last result' : 'Portfolio first result',
              current_published_version: '1.3.2',
              proposed_version: '2.0.0',
              domain_id: fixtures.domain_id,
              domain_name: 'Finance',
              environment: 'catalog',
            },
          ],
          total: 21,
          offset,
          limit: 20,
        }),
      })
    })
    await page.goto('/#products/create')
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    await page.getByLabel('New major version of an existing data product', { exact: true }).check()
    await page.locator('#data-product-predecessor').click()
    const search = page.getByRole('searchbox', { name: 'Search by product name or domain...' })
    await search.fill('Portfolio')
    await expect(page.getByRole('option')).toContainText('Portfolio first result')
    await expect(page.getByRole('button', { name: 'Previous results', exact: true })).toBeDisabled()
    const next = page.getByRole('button', { name: 'Next results', exact: true })
    await next.focus()
    await next.press('Enter')
    await expect(page.getByRole('option')).toContainText('Portfolio last result')
    await expect(next).toBeDisabled()
    await expect(search).toHaveValue('Portfolio')
    await expect(search).toBeFocused()
    expect(searches).toContainEqual({ query: 'Portfolio', offset: '20' })
    await page.screenshot({ path: `test-results/standard-successor-pagination-${name}.png` })
    await page.getByRole('button', { name: 'Previous results', exact: true }).click()
    await expect(page.getByRole('option')).toContainText('Portfolio first result')
    await search.press('Escape')
    await expect(page.locator('#data-product-predecessor')).toBeFocused()
  })
}

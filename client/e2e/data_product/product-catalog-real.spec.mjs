import { expect, test } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { mkdir } from 'node:fs/promises'
import { buttonContrasts } from '../fixtures/button-contrast.mjs'
const path = process.env.DATA_PRODUCT_PUBLICATION_FIXTURES
const fixtures = path ? JSON.parse(readFileSync(path, 'utf8')) : null
const screenshots = 'test-results/product-catalog'
test.skip(!fixtures, 'Requires synthetic publication fixtures in a separate MySQL _test database.')
let normalized = false
test.beforeEach(async ({ page }) => {
  // Real service-created releases exercise overview metadata and the existing declaration reader together.
  expect(fixtures.schema).toMatch(/_test$/)
  expect(
    (
      await page.request.post('/api/auth/login', {
        data: fixtures.users.publisher,
        headers: { 'X-Marketplace-CSRF': '1' },
      })
    ).status(),
  ).toBe(200)
  // Keep repeated pagination runs behind the four publication examples in name order.
  if (!normalized) {
    const prior = await (
      await page.request.get(
        `/api/data-products/discovery?search=${fixtures.seed_provenance.execution}&limit=100`,
      )
    ).json()
    for (const product of prior.items.filter((item) => item.name.startsWith('Catalog family '))) {
      expect(
        (
          await page.request.put(`/api/data-products/${product.id}/ui-updates`, {
            headers: { 'X-Marketplace-CSRF': '1', 'If-Match': `"${product.last_updated}"` },
            data: { name: `Z ${product.name}` },
          })
        ).status(),
      ).toBe(200)
    }
    normalized = true
  }
})
for (const [name, width, height, theme] of [
  ['reference', 1280, 900, 'light'],
  ['desktop', 1440, 900, 'light'],
  ['wide', 1920, 1080, 'light'],
  ['tablet', 768, 1024, 'light'],
  ['mobile', 390, 844, 'light'],
  ['desktop-dark', 1440, 900, 'dark'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`catalogue visual and geometry: ${name}`, async ({ page }) => {
    const errors = []
    page.on('pageerror', (e) => errors.push(e.message))
    await page.setViewportSize({ width, height })
    await page.goto(`/#products?q=${encodeURIComponent(fixtures.seed_provenance.execution)}`)
    await expect(page.locator('[data-product-id]').first()).toBeVisible()
    await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
    await mkdir(screenshots, { recursive: true })
    await page.screenshot({
      path: `${screenshots}/${name}.png`,
      fullPage: false,
      animations: 'disabled',
    })
    for (const button of await buttonContrasts(page, '.data-products-hero button'))
      expect(button.ratio, button.label).toBeGreaterThanOrEqual(button.minimum)
    const geometry = await page.evaluate(() => ({
      overflow: document.documentElement.scrollWidth > innerWidth + 1,
      hero: document.querySelector('.data-products-hero').getBoundingClientRect().height,
      table: document.querySelector('.data-products-table').getBoundingClientRect().width,
    }))
    expect(geometry.overflow).toBe(false)
    if (width >= 1280) expect(geometry.hero).toBeLessThan(260)
    expect(geometry.table).toBeLessThan(width)
    expect(errors).toEqual([])
  })
}
test('filtered counts, URL restoration, family scope, columns and real stored declarations', async ({
  page,
}) => {
  const prefix = fixtures.seed_provenance.execution
  await page.goto(`/#products?q=${encodeURIComponent(prefix)}`)
  await expect(page.locator('[data-product-id]').first()).toBeVisible()
  const response = await (
    await page.request.get(`/api/data-products/discovery?search=${prefix}`)
  ).json()
  await expect(page.locator('.catalog-summary dd').first()).toHaveText(
    String(response.summary.entries),
  )
  await expect(page.locator('.catalog-toolbar')).toContainText(
    `${response.total} entries across ${response.family_count} product families`,
  )
  const v1 = page.locator(`[data-product-id="${fixtures.products.steward_v1}"]`)
  const v2 = page.locator(`[data-product-id="${fixtures.products.steward_v2}"]`)
  await expect(v1).toContainText(`v${fixtures.current_versions.steward_v1}`)
  await expect(v2).toContainText('Predecessor v1')
  await expect(v1).toContainText('Steward-published')
  await expect(page.locator(`[data-product-id="${fixtures.products.engineering}"]`)).toContainText(
    'Created via API / MCP',
  )
  const draft = page.locator(`[data-product-id="${fixtures.products.unpublished}"]`)
  await expect(draft.locator('.catalog-version')).toHaveCount(0)
  await expect(draft.locator('.catalog-contract')).toBeDisabled()
  await v1.locator('.catalog-contract').click()
  const dialog = page.getByRole('dialog', { name: 'Data product contract', exact: true })
  await expect(dialog.getByLabel('Complete read-only ODPS YAML')).toBeVisible()
  await expect(dialog).toContainText(`v${fixtures.current_versions.steward_v1}`)
  await dialog.getByRole('button', { name: 'Close', exact: true }).click()
  await page
    .locator(`[data-product-id="${fixtures.products.engineering}"] .catalog-contract`)
    .click()
  await expect(dialog.getByLabel('Complete read-only ODPS YAML')).toContainText(
    'Engineering Application Inventory',
  )
  expect(await dialog.locator('.product-yaml-line > span:last-child').allTextContents()).toEqual(
    fixtures.original_yaml.split(/\r\n|\n|\r/),
  )
  await dialog.getByRole('button', { name: 'Close', exact: true }).click()
  await page.getByRole('switch', { name: 'Group by family' }).click()
  await expect(page.locator('.catalog-family').first()).toBeVisible()
  await expect(page).toHaveURL(/grouped=true/)
  await expect(page.locator('.catalog-summary dd').first()).toHaveText(
    String(response.summary.entries),
  )
  await page.locator('#catalog-version-scope').click()
  await page.getByRole('option', { name: 'Latest published major only' }).click()
  await expect(v1).toHaveCount(0)
  await expect(v2).toBeVisible()
  await page.getByText('Columns', { exact: true }).click()
  await page.getByLabel('Update frequency', { exact: true }).check()
  await expect(page.getByRole('columnheader', { name: 'Update frequency' })).toBeVisible()
  await page.getByText('Columns', { exact: true }).click()
  const previous = page.url()
  await v2.locator('.catalog-product-title a').click()
  await expect(page.locator('.data-product-hero')).toBeVisible()
  await page.goBack()
  await expect(page).toHaveURL(previous)
  await expect(page.getByRole('switch', { name: 'Group by family' })).toHaveAttribute(
    'aria-checked',
    'true',
  )
  await page.getByRole('button', { name: 'Create data product', exact: true }).click()
  await expect(page).toHaveURL(/#products\/create$/)
  await expect(
    page.getByRole('heading', { name: 'Create a data product', exact: true }),
  ).toBeVisible()
})

test('initial loading, stable filter refresh, retry and empty states', async ({ page }) => {
  // Hold only the discovery read; the running application still supplies authentication and capabilities.
  let release
  let hold = new Promise((resolve) => {
    release = resolve
  })
  let failure = false
  let empty = ''
  await page.route('**/api/data-products/discovery?**', async (route) => {
    await hold
    if (failure) {
      failure = false
      return route.fulfill({ status: 503, json: { detail: 'Catalog temporarily unavailable' } })
    }
    if (empty) {
      const response = await route.fetch()
      const body = await response.json()
      return route.fulfill({
        json: {
          ...body,
          items: [],
          total: 0,
          catalogue_total: empty === 'catalog' ? 0 : body.catalogue_total,
          pagination_total: 0,
          family_count: 0,
          summary: { entries: 0, published: 0, steward_created: 0, programmatic_created: 0 },
        },
      })
    }
    return route.continue()
  })
  await page.goto(`/#products?q=${fixtures.seed_provenance.execution}`)
  await expect(page.locator('.marketplace-loading-rows')).toBeVisible()
  release()
  await expect(page.locator('[data-product-id]').first()).toBeVisible()
  const tableTop = await page
    .locator('.data-products-table')
    .evaluate((el) => el.getBoundingClientRect().top)
  hold = new Promise((resolve) => {
    release = resolve
  })
  await page.getByRole('switch', { name: 'Group by family' }).click()
  await expect(page.locator('[data-product-id]').first()).toBeVisible()
  await expect(page.locator('.marketplace-loading-rows')).toHaveCount(0)
  expect(
    await page.locator('.data-products-table').evaluate((el) => el.getBoundingClientRect().top),
  ).toBe(tableTop)
  failure = true
  release()
  await expect(page.locator('.retry-notice')).toBeVisible()
  await page.screenshot({ path: `${screenshots}/api-error.png` })
  await page.locator('.retry-notice button').click()
  await expect(page.locator('.catalog-family').first()).toBeVisible()
  empty = 'matches'
  await page.locator('#data-products-search').fill('No matching products')
  await expect(
    page.getByRole('heading', { name: 'No data products match your filters' }),
  ).toBeVisible()
  empty = 'catalog'
  await page.getByRole('button', { name: 'Clear filters', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'No data products yet' })).toBeVisible()
})

test('representative quality, assurance, long content and keyboard controls', async ({ page }) => {
  // Transport-only cases exercise presentation of authoritative decisions without changing stored publications.
  const real = await (
    await page.request.get(
      `/api/data-products/discovery?search=${fixtures.seed_provenance.execution}`,
    )
  ).json()
  const states = ['green', 'amber', 'red', 'unknown']
  const codes = ['PUBLIC', 'INTERNAL', 'CONFIDENTIAL', 'UNCLASSIFIED']
  const body = {
    ...real,
    items: real.items
      .filter((product) => Object.values(fixtures.products).includes(product.id))
      .map((product, index) => ({
        ...product,
        name:
          index === 0
            ? 'Application and platform portfolio supporting the entire enterprise operating model'
            : product.name,
        definition:
          index === 0
            ? 'Governed application, infrastructure, operational risk and platform inventory with a deliberately long business description that remains readable in a compact row.'
            : product.definition,
        certification_status: index === 0,
        classification_code: codes[index % 4],
        data_quality: {
          ...product.data_quality,
          score: index === 3 ? null : String([96.4, 78.6, 42.1][index]),
          rag_status: states[index % 4],
          total_assets: 8,
          assessed_assets: index === 3 ? 0 : 6,
        },
      })),
  }
  await page.route('**/api/data-products/discovery?**', (route) => route.fulfill({ json: body }))
  await page.goto('/#products')
  await expect(page.locator('.catalog-quality').first()).toHaveAccessibleName(/96.4%, Healthy/)
  await expect(page.locator('.catalog-cell-quality').nth(1)).toContainText('78.6%')
  await expect(page.locator('.catalog-cell-quality').nth(2)).toContainText('42.1%')
  await expect(page.locator('.catalog-cell-quality').nth(3)).toContainText('Not assessed')
  await expect(page.locator('[data-classification="UNCLASSIFIED"]').first()).toBeVisible()
  await page.setViewportSize({ width: 1280, height: 900 })
  await page.screenshot({ path: `${screenshots}/assurance-quality.png` })
  const group = page.getByRole('switch', { name: 'Group by family' })
  await group.focus()
  await group.press('Space')
  await expect(group).toHaveAttribute('aria-checked', 'true')
  const columns = page.locator('.catalog-columns summary')
  await columns.focus()
  await columns.press('Enter')
  await page.getByLabel('Product type', { exact: true }).focus()
  await page.keyboard.press('Space')
  await expect(page.getByLabel('Product type', { exact: true })).toBeChecked()
  await page.keyboard.press('Escape')
  await expect(columns).toBeFocused()
  await expect(page.locator('.catalog-columns')).not.toHaveAttribute('open', '')
  // Return to ungrouped rows before testing the compact top-layer action menu.
  await group.click()
  const actions = page.getByRole('button', { name: /Actions for/ }).first()
  await actions.focus()
  await actions.press('ArrowDown')
  await expect(page.getByRole('menuitem').first()).toBeFocused()
  await page.keyboard.press('End')
  await expect(page.getByRole('menuitem').last()).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(actions).toBeFocused()
})

test('server family pagination keeps matching majors together across pages', async ({
  page,
  baseURL,
}) => {
  // Extra working entries are created only in the explicitly seeded loopback test application.
  expect(new URL(baseURL).hostname).toBe('127.0.0.1')
  const prefix = fixtures.seed_provenance.execution
  const template = await (
    await page.request.get(`/api/data-products/${fixtures.products.steward_v1}`)
  ).json()
  const existing = await (
    await page.request.get(`/api/data-products/discovery?search=${prefix}&limit=100`)
  ).json()
  const names = new Set(existing.items.map((product) => product.name))
  for (let index = 0; index < 21; index++) {
    const name = `Z Catalog family ${String(index).padStart(2, '0')} ${prefix}`
    if (names.has(name)) continue
    const response = await page.request.post('/api/data-products/ui-creations', {
      headers: { 'X-Marketplace-CSRF': '1' },
      data: {
        name,
        definition: 'Synthetic working entry for whole-family pagination validation.',
        type: 'subject-oriented',
        status: 'design',
        update_frequency: 'daily',
        data_product_owner_id: template.data_product_owner_id,
        domain_id: template.domain_id,
        certification_status: false,
        icon: 'database',
      },
    })
    expect(response.status()).toBe(201)
  }
  await page.goto(`/#products?q=${prefix}&grouped=true`)
  await expect(page.locator('.catalog-family')).toHaveCount(20)
  const first = await (
    await page.request.get(`/api/data-products/discovery?search=${prefix}&grouped=true&limit=20`)
  ).json()
  const firstFamilies = new Set(
    first.groups.map((group) => `${group.family_id}:${group.environment}`),
  )
  await expect(page.locator('.catalog-toolbar')).toContainText(
    `${first.total} entries across ${first.family_count} product families`,
  )
  const v1 = page.locator(`[data-product-id="${fixtures.products.steward_v1}"]`)
  const v2 = page.locator(`[data-product-id="${fixtures.products.steward_v2}"]`)
  await expect(v1).toBeVisible()
  await expect(v2).toBeVisible()
  const ids = await page
    .locator('[data-product-id]')
    .evaluateAll((rows) => rows.map((row) => Number(row.dataset.productId)))
  expect(ids.indexOf(fixtures.products.steward_v2)).toBeLessThan(
    ids.indexOf(fixtures.products.steward_v1),
  )
  await page
    .getByRole('navigation', { name: 'Family pages' })
    .getByRole('button', { name: 'Next', exact: true })
    .click()
  const second = await (
    await page.request.get(
      `/api/data-products/discovery?search=${prefix}&grouped=true&offset=20&limit=20`,
    )
  ).json()
  await expect(page.locator('.catalog-family')).toHaveCount(second.groups.length)
  expect(
    second.groups.every((group) => !firstFamilies.has(`${group.family_id}:${group.environment}`)),
  ).toBe(true)
  await expect(v1).toHaveCount(0)
  await expect(v2).toHaveCount(0)
  await expect(page.locator('.catalog-summary dd').first()).toHaveText(String(first.total))
  await expect(page).toHaveURL(/page=2/)
})

test('a working successor shows its proposed version and an authorized predecessor link', async ({
  page,
}) => {
  // The standard UI creation operation stages an actual successor; no historical declaration is rewritten.
  const prefix = fixtures.seed_provenance.execution
  const predecessor = await (
    await page.request.get(`/api/data-products/${fixtures.products.steward_v2}`)
  ).json()
  const existing = await (
    await page.request.get(`/api/data-products/discovery?search=${prefix}&limit=100`)
  ).json()
  let successor = existing.items.find(
    (product) =>
      product.predecessor_id === predecessor.id && product.current_published_version === null,
  )
  if (!successor) {
    const response = await page.request.post('/api/data-products/ui-creations', {
      headers: { 'X-Marketplace-CSRF': '1' },
      data: {
        name: `Working successor ${prefix}`,
        definition: 'Synthetic unpublished next-major proposal.',
        type: predecessor.type,
        status: 'build',
        update_frequency: predecessor.update_frequency,
        data_product_owner_id: predecessor.data_product_owner_id,
        domain_id: predecessor.domain_id,
        certification_status: false,
        icon: 'database',
        predecessor_id: predecessor.id,
        exposed_asset_ids: [fixtures.assets.shared_table],
      },
    })
    expect(response.status()).toBe(201)
    successor = await response.json()
  }
  await page.goto(`/#products?q=${encodeURIComponent(successor.name)}`)
  const row = page.locator(`[data-product-id="${successor.id}"]`)
  await expect(row).toContainText('Proposed v3.0.0')
  await expect(row.locator('.catalog-version')).toHaveCount(0)
  await expect(row.locator('.catalog-contract')).toBeDisabled()
  await expect(row.getByRole('link', { name: /Predecessor major v2/ })).toHaveAttribute(
    'href',
    `#products/${predecessor.id}`,
  )
  await page.locator('#catalog-version-scope').click()
  await page.getByRole('option', { name: 'Latest published major only' }).click()
  await expect(
    page.getByRole('heading', { name: 'No data products match your filters' }),
  ).toBeVisible()
})

test('anonymous family scope hides unpublished members, counts and governance actions', async ({
  browser,
  baseURL,
}) => {
  // Public visibility is the real restricted UI scope; authenticated human catalogue reads are otherwise shared.
  const context = await browser.newContext({ baseURL })
  const page = await context.newPage()
  try {
    const response = await (
      await page.request.get(
        `/api/public/data-products/discovery?search=${fixtures.seed_provenance.execution}&version_scope=latest_published`,
      )
    ).json()
    expect(response.total).toBe(2)
    expect(response.family_count).toBe(2)
    expect(response.items.map((product) => product.id).sort()).toEqual(
      [fixtures.products.steward_v2, fixtures.products.engineering].sort(),
    )
    await page.goto(`/#products?q=${fixtures.seed_provenance.execution}&version=latest_published`)
    await expect(page.locator('[data-product-id]')).toHaveCount(2)
    await expect(page.locator('.catalog-summary dd').first()).toHaveText('2')
    await expect(page.getByRole('button', { name: /Actions for/ })).toHaveCount(0)
    await expect(
      page.getByRole('button', { name: 'Create data product', exact: true }),
    ).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Ask AI to find a data product' })).toHaveCount(0)
    await expect(page.locator('.catalog-contract').first()).toBeDisabled()
    await page.locator('.catalog-contract-explanation').first().focus()
    await expect(page.locator('.catalog-contract-explanation').first()).toBeFocused()
  } finally {
    await context.close()
  }
})

test('table scrolling opens the existing YAML viewer on tablet and mobile without prefetching', async ({
  page,
}) => {
  // Declarations are read only after selecting a row, even when its action is horizontally scrolled.
  const requests = []
  page.on('request', (request) => {
    if (/\/releases\/[^/]+\/yaml/.test(request.url())) requests.push(request.url())
  })
  for (const [name, width, height] of [
    ['tablet', 768, 1024],
    ['mobile', 390, 844],
  ]) {
    await page.setViewportSize({ width, height })
    await page.goto(`/#products?q=${fixtures.seed_provenance.execution}`)
    const action = page.locator(
      `[data-product-id="${fixtures.products.steward_v1}"] .catalog-contract`,
    )
    await expect(action).toBeAttached()
    const prior = requests.length
    expect(prior).toBe(name === 'tablet' ? 0 : 1)
    await action.click()
    const dialog = page.getByRole('dialog', { name: 'Data product contract', exact: true })
    await expect(dialog.getByLabel('Complete read-only ODPS YAML')).toContainText(
      'Application Platform Portfolio',
    )
    expect(requests).toHaveLength(prior + 1)
    expect(requests.at(-1)).toContain(`/releases/${fixtures.current_versions.steward_v1}/yaml`)
    const bounds = await dialog.boundingBox()
    expect(bounds.x).toBeGreaterThanOrEqual(0)
    expect(bounds.width).toBeLessThanOrEqual(width)
    await page.screenshot({ path: `${screenshots}/viewer-${name}.png`, animations: 'disabled' })
    await dialog.getByRole('button', { name: 'Close', exact: true }).click()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  }
})

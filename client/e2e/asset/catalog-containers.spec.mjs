import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'
import { aggregateFixture } from '../../src/components/data_quality/qualityFixtures.ts'

const route = '/#assets/2224'
const catalog = {
  id: 2224,
  asset_type_id: 1,
  name: 'customer_analytics',
  display_name: null,
  description: 'Governed customer analytics and reporting across our data platform.',
  status: 'active',
  origin: 'discovered',
  source_system_id: null,
  external_id: null,
  external_qualified_name: null,
  external_url: null,
  metadata_json: null,
  created_at: '2026-11-01T12:00:00Z',
  updated_at: '2026-11-01T12:00:00Z',
  asset_type: { id: 1, code: 'catalog', name: 'Catalog', icon: null },
  attributes: { items: [], missing_required_codes: [] },
  data_products: [],
  ownership: { effective: null, conflicts: [] },
}
const children = Array.from({ length: 11 }, (_, index) => ({
  ...catalog,
  id: 2225 + index,
  asset_type_id: index === 1 ? 3 : 2,
  asset_type: {
    id: index === 1 ? 3 : 2,
    code: index === 1 ? 'database' : 'schema',
    name: index === 1 ? 'Database' : 'Schema',
  },
  name: index === 0 ? 'customer_core' : `reporting_${index}`,
  description: index === 0 ? 'Curated customer profiles and shared customer identifiers.' : null,
  status: index === 2 ? 'missing' : 'active',
}))
const edges = children.map((child, index) => ({
  id: index + 1,
  source_asset_id: catalog.id,
  target_asset_id: child.id,
  relationship_type_id: 1,
  relationship_type: { id: 1, code: 'contains', name: 'Contains' },
  source_asset: catalog,
  target_asset: child,
  metadata_json: null,
}))
const tables = Array.from({ length: 11 }, (_, index) => ({
  ...catalog,
  id: 2300 + index,
  asset_type_id: 4,
  asset_type: { id: 4, code: 'table', name: 'Table' },
  name:
    index === 0
      ? 'customers'
      : index === 2
        ? 'customer_history_with_an_unusually_long_unbroken_source_identifier'
        : `customer_history_${index}`,
  description:
    'Raw customer records originating from the CRM source. This dataset supports customer identity and relationship status across service processes.',
}))

async function catalogue(page, anonymous = false) {
  const { unexpected } = await uxCatalogue(page)
  const state = { fail: false, empty: false, hold: null, requests: [], queries: [] }
  await page.route('**/api/**', async (request) => {
    const url = new URL(request.request().url())
    const path = url.pathname.replace('/api/public/', '/api/')
    const json = (body) => request.fulfill({ json: body })
    if (path === '/api/config/public')
      return json({
        access_mode: 'public',
        authentication_enabled: true,
        registration_enabled: false,
      })
    if (path === '/api/auth/session')
      return json(
        anonymous
          ? null
          : {
              id: 1,
              username: 'reader',
              role: 'guest',
              is_disabled: false,
              roles_and_responsibilities: [],
            },
      )
    if (path === '/api/authorization/capabilities')
      return json({ resource_type: url.searchParams.get('resource_type'), read: true, edit: false })
    const asset = [catalog, ...children, ...tables].find(
      (item) => path === `/api/assets/${item.id}`,
    )
    if (asset) return json(asset)
    // The sample catalogue and its descendants have no Business Term associations.
    if (/^\/api\/assets\/\d+\/business-terms$/.test(path)) return json([])
    if (/^\/api\/assets\/\d+\/relationships$/.test(path)) {
      const filtered = url.searchParams.get('relationship_type_code') === 'contains'
      if (filtered) {
        state.requests.push(url.pathname)
        state.queries.push(Object.fromEntries(url.searchParams))
        if (state.hold) await state.hold
        if (state.fail) return request.fulfill({ status: 503, json: { detail: 'Unavailable' } })
      }
      const parent = children.find((item) => path === `/api/assets/${item.id}/relationships`)
      const contained =
        path === '/api/assets/2224/relationships'
          ? edges
          : parent
            ? tables.map((table, index) => ({
                ...edges[0],
                id: 100 + index,
                source_asset_id: parent.id,
                source_asset: parent,
                target_asset_id: table.id,
                target_asset: table,
              }))
            : []
      const items =
        url.searchParams.get('direction') === 'incoming' || state.empty
          ? []
          : contained.filter(
              (edge) =>
                !filtered ||
                url.searchParams
                  .getAll('target_asset_type_codes')
                  .includes(edge.target_asset.asset_type.code),
            )
      const offset = Number(url.searchParams.get('offset') ?? 0)
      const limit = Number(url.searchParams.get('limit') ?? 10)
      return json({ items: items.slice(offset, offset + limit), total: items.length })
    }
    if (/^\/api\/assets\/\d+\/data-quality\/aggregate$/.test(path))
      return json(aggregateFixture({ asset_id: Number(path.split('/')[3]) }))
    if (/^\/api\/tags\/entities\/data_asset\/\d+\/permissions$/.test(path))
      return json({ can_assign: false, contexts: [] })
    if (/^\/api\/tags\/entities\/data_asset\/\d+$/.test(path)) return json({ items: [], total: 0 })
    if (/^\/api\/comments\/entities\/data_asset\/\d+$/.test(path))
      return json({
        items: [],
        total: 0,
        comment_count: 0,
        viewer_id: 1,
        viewer_name: 'Reader',
        can_post: false,
      })
    if (path === '/api/classifications/effective/batch')
      return json(
        request
          .request()
          .postDataJSON()
          .targets.map((target) => ({
            ...target,
            effective_classification: { code: 'UNCLASSIFIED', rank: null },
            direct_classification: null,
            inherited_from: [],
            is_inherited: false,
          })),
      )
    return request.fallback()
  })
  return { state, unexpected }
}

test('catalog inventory matches the Columns card across responsive layouts and themes', async ({
  page,
}, testInfo) => {
  const { unexpected } = await catalogue(page)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const [width, height] of [
      [1440, 900],
      [1920, 1080],
      [1024, 768],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      await page.goto(route)
      const inventory = page.getByRole('region', { name: 'Catalog databases and schemas' })
      await expect(inventory.locator('tbody tr')).toHaveCount(10)
      await expect(inventory).toContainText('Schema')
      await expect(inventory).toContainText('Database')
      await expect(inventory).toContainText('Missing from source')
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth > innerWidth))
        .toBe(false)
      const card = page.locator('[aria-labelledby="asset-contents-heading"]')
      const geometry = await card.evaluate((element) => {
        const card = element.getBoundingClientRect()
        const table = element.querySelector('.asset-detail-table-wrap').getBoundingClientRect()
        return { inside: table.left >= card.left && table.right <= card.right }
      })
      expect(geometry.inside).toBe(true)
      await page.screenshot({
        path: testInfo.outputPath(`catalog-${width}-${theme}.png`),
        fullPage: true,
      })
    }
  }
  await page.getByRole('button', { name: 'Next databases and schemas' }).click()
  await expect(
    page.getByRole('region', { name: 'Catalog databases and schemas' }).locator('tbody tr'),
  ).toHaveCount(1)
  await expect(page.getByRole('button', { name: 'Next databases and schemas' })).toBeDisabled()
  await page.getByRole('button', { name: 'Previous databases and schemas' }).click()
  const child = page
    .getByRole('region', { name: 'Catalog databases and schemas' })
    .getByRole('link', { name: 'customer_core' })
  await child.focus()
  await expect(child).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/#assets\/2225$/)
  await expect(page.getByRole('heading', { name: 'customer_core', exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Tables', exact: true })).toBeVisible()
  expect(errors).toEqual([])
  expect(unexpected).toEqual([])
})

for (const [id, kind] of [
  [2224, 'catalog'],
  [2225, 'schema'],
]) {
  test(`${kind} contents show loading, retry and empty states for public readers`, async ({
    page,
  }, testInfo) => {
    const { state, unexpected } = await catalogue(page, true)
    let release
    state.hold = new Promise((resolve) => (release = resolve))
    await page.goto(`/#assets/${id}`)
    const card = page.locator('[aria-labelledby="asset-contents-heading"]')
    await expect(card.getByRole('status')).toContainText(
      kind === 'catalog' ? 'Loading databases and schemas' : 'Loading tables',
    )
    await page.screenshot({ path: testInfo.outputPath('loading.png'), fullPage: true })
    state.fail = true
    release()
    await expect(card.getByRole('alert')).toContainText(
      kind === 'catalog'
        ? 'Databases and schemas could not be loaded'
        : 'Tables could not be loaded',
    )
    await page.screenshot({ path: testInfo.outputPath('error.png'), fullPage: true })
    state.fail = false
    state.empty = true
    await card.getByRole('button', { name: 'Retry' }).click()
    await expect(card).toContainText(
      kind === 'catalog'
        ? 'No databases or schemas are linked to this catalog.'
        : 'No tables are linked to this schema.',
    )
    await page.screenshot({ path: testInfo.outputPath('empty.png'), fullPage: true })
    expect(state.requests.every((path) => path.startsWith('/api/public/'))).toBe(true)
    expect(unexpected).toEqual([])
  })
}

for (const [id, kind] of [
  [2225, 'schema'],
  [2226, 'database'],
]) {
  test(`${kind} overview lists tables with paging and direct navigation`, async ({
    page,
  }, testInfo) => {
    const { state, unexpected } = await catalogue(page)
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    for (const theme of ['light', 'dark']) {
      await page.emulateMedia({ colorScheme: theme })
      for (const [width, height] of [
        [1440, 900],
        [1920, 1080],
        [1024, 768],
        [768, 1024],
        [390, 844],
      ]) {
        await page.setViewportSize({ width, height })
        await page.goto(`/#assets/${id}`)
        const inventory = page.getByRole('region', { name: 'Contained tables' })
        await expect(inventory.locator('tbody tr')).toHaveCount(10)
        await expect(
          inventory.getByRole('link', { name: 'customers', exact: true }),
        ).toHaveAttribute('href', '#assets/2300')
        // Descriptions must not squeeze ordinary Table names into broken words.
        const names = inventory.locator('tbody td:first-child')
        await expect(names.locator('[data-asset-kind="table"]')).toHaveCount(10)
        const geometry = await names.evaluateAll((cells) =>
          cells.map((cell) => {
            const label = cell.querySelector('a > span:last-child')
            const bounds = label.getBoundingClientRect()
            return {
              width: cell.getBoundingClientRect().width,
              minimum: 16 * parseFloat(getComputedStyle(document.documentElement).fontSize),
              height: bounds.height,
              lineHeight: parseFloat(getComputedStyle(label).lineHeight),
              contained: bounds.right <= cell.getBoundingClientRect().right,
            }
          }),
        )
        expect(geometry.every((cell) => cell.width >= cell.minimum && cell.contained)).toBe(true)
        expect(geometry[0].height).toBeLessThanOrEqual(geometry[0].lineHeight + 1)
        expect(geometry[1].height).toBeLessThanOrEqual(geometry[1].lineHeight + 1)
        await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
        await expect
          .poll(() => page.evaluate(() => document.documentElement.scrollWidth > innerWidth))
          .toBe(false)
        await page.screenshot({
          path: testInfo.outputPath(`${kind}-${width}-${theme}.png`),
          fullPage: true,
        })
      }
    }
    await page.getByRole('button', { name: 'Next tables', exact: true }).click()
    await expect(
      page.getByRole('region', { name: 'Contained tables' }).locator('tbody tr'),
    ).toHaveCount(1)
    await expect(page.getByRole('button', { name: 'Next tables', exact: true })).toBeDisabled()
    await page.getByRole('button', { name: 'Previous tables', exact: true }).click()
    const table = page
      .getByRole('region', { name: 'Contained tables' })
      .getByRole('link', { name: 'customers', exact: true })
    await table.focus()
    await expect(table).toBeFocused()
    await page.keyboard.press('Enter')
    await expect(page).toHaveURL(/#assets\/2300$/)
    await expect(page.getByRole('heading', { name: 'customers', exact: true })).toBeVisible()
    await expect(page.locator('[aria-labelledby="asset-contents-heading"]')).toHaveCount(0)
    // The Tables inventory and independent View count use separate, bounded containment reads.
    expect(new Set(state.queries.map((query) => query.target_asset_type_codes))).toEqual(
      new Set(['table', 'view']),
    )
    expect(
      state.queries
        .filter((query) => query.target_asset_type_codes === 'view')
        .every((query) => query.limit === '1'),
    ).toBe(true)
    expect(errors).toEqual([])
    expect(unexpected).toEqual([])
  })
}

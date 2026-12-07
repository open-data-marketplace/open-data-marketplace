import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

test.skip(process.env.ASSET_QUALITY_LIVE !== '1', 'Requires the local development catalogue')
const screenshots = '../docs/design/layout-audit'

async function json(request, path) {
  const response = await request.get(`/api/public${path}`)
  expect(response.ok(), path).toBeTruthy()
  return response.json()
}

function quality(overrides = {}) {
  return {
    score: '60.00',
    coverage: '100.00',
    rag_status: 'red',
    total_checks: 3,
    passed_checks: 1,
    warned_checks: 1,
    failed_checks: 1,
    error_checks: 0,
    missing_checks: 0,
    latest_execution_at: '2026-10-28T08:00:00',
    critical_failure: false,
    ...overrides,
  }
}

for (const scenario of [
  'database-live',
  'empty-live',
  'column-fixture',
  'table-descendants-fixture',
]) {
  test(`Asset sidebar: ${scenario}, positioning, themes, navigation and evidence`, async ({
    page,
    request,
  }) => {
    const types = (await json(request, '/asset-types')).items
    const columnType = types.find((type) => type.code === 'column')
    const databaseType = types.find((type) => type.code === 'database')
    const tableType = types.find((type) => type.code === 'table')
    // Stable demo hierarchy: marketplace database -> alembic_version -> version_num.
    const database = await json(request, '/assets/1')
    const table = await json(request, '/assets/2')
    expect(database.asset_type_id).toBe(databaseType.id)
    expect(table.asset_type_id).toBe(tableType.id)
    const relationships = await json(
      request,
      `/assets/${table.id}/relationships?direction=outgoing&limit=100`,
    )
    const column = relationships.items.find(
      (item) =>
        item.relationship_type.code === 'contains' &&
        item.target_asset.asset_type?.code === 'column',
    )?.target_asset
    expect(column).toBeTruthy()
    const id =
      scenario === 'database-live'
        ? database.id
        : scenario === 'table-descendants-fixture'
          ? table.id
          : column.id
    let expected
    if (scenario.endsWith('fixture')) {
      // The local seed currently has no column checks. These explicit API fixtures
      // cover column evidence without changing the development database or seed.
      const direct = quality({
        score: scenario === 'column-fixture' ? '66.67' : '50.00',
        total_checks: scenario === 'column-fixture' ? 2 : 1,
        passed_checks: scenario === 'column-fixture' ? 1 : 0,
        warned_checks: scenario === 'column-fixture' ? 0 : 1,
        failed_checks: scenario === 'column-fixture' ? 1 : 0,
      })
      expected = {
        ...quality(),
        asset_id: id,
        aggregation_type: scenario === 'column-fixture' ? 'direct' : 'aggregated',
        direct,
        descendant_assets: scenario === 'column-fixture' ? 0 : 1,
        contributing_assets: scenario === 'column-fixture' ? 1 : 2,
        contributing_descendant_assets: scenario === 'column-fixture' ? 0 : 1,
        assets:
          scenario === 'column-fixture'
            ? [{ asset_id: id, name: column.name, asset_type_name: 'Column', quality: direct }]
            : [
                { asset_id: id, name: table.name, asset_type_name: 'Table', quality: direct },
                {
                  asset_id: column.id,
                  name: column.name,
                  asset_type_name: 'Column',
                  quality: quality({
                    score: '66.67',
                    total_checks: 2,
                    passed_checks: 1,
                    warned_checks: 0,
                    failed_checks: 1,
                  }),
                },
              ],
        offset: 0,
        limit: 10,
      }
      if (scenario === 'column-fixture') Object.assign(expected, direct)
      await page.route(`**/assets/${id}/data-quality/aggregate?**`, (route) =>
        route.fulfill({ json: expected }),
      )
      const at = '2026-10-28T08:00:00'
      await page.route(`**/assets/${id}/data-quality?**`, (route) =>
        route.fulfill({
          json: {
            asset: {
              id,
              name: scenario === 'column-fixture' ? column.name : table.name,
              asset_type_id: scenario === 'column-fixture' ? columnType.id : tableType.id,
              asset_type_name: scenario === 'column-fixture' ? 'Column' : 'Table',
              source_system_id: null,
            },
            assessment: {
              ...direct,
              id: 1,
              asset_id: id,
              record_status: 'current',
              policy_version: '1',
              assessed_at: at,
              created_at: at,
            },
            latest_execution_at: at,
            checks: [],
            check_count: direct.total_checks,
          },
        }),
      )
    } else {
      expected = await json(request, `/assets/${id}/data-quality/aggregate`)
      if (scenario === 'database-live') {
        expect(expected.aggregation_type).toBe('aggregated')
        expect(expected.contributing_descendant_assets).toBeGreaterThan(10)
      } else expect(expected.total_checks).toBe(0)
    }
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.goto(`/#assets/${id}`)
    const sidebar = page.locator('.asset-detail-overview__sidebar')
    const card = sidebar.locator('.data-quality-card')
    await expect(card).toBeVisible()
    await expect(card.getByRole('status')).toHaveCount(0)
    await expect(card.getByRole('alert')).toHaveCount(0)
    await expect(sidebar.locator(':scope > :first-child')).toHaveClass('data-quality-card')
    await expect(sidebar.locator(':scope > :nth-child(2)')).toContainText('Ownership')
    await expect(card.getByRole('link')).toHaveAttribute('href', `#assets/${id}?tab=data-quality`)
    if (expected.score === null) await expect(card.getByRole('progressbar')).toHaveCount(0)
    else
      await expect(card.getByRole('progressbar')).toHaveAttribute(
        'aria-valuenow',
        String(Number(expected.score)),
      )
    await expect(card).toContainText(
      expected.aggregation_type === 'direct'
        ? 'Based on checks on this asset'
        : `Aggregated from ${expected.contributing_descendant_assets} descendant physical assets`,
    )
    await mkdir(screenshots, { recursive: true })
    for (const [width, height] of [
      [1440, 900],
      [1920, 1080],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      for (const theme of ['light', 'dark']) {
        await page.evaluate((theme) => {
          document.documentElement.dataset.theme = theme
        }, theme)
        const geometry = await sidebar.evaluate((element) => ({
          width: element.getBoundingClientRect().width,
          cardWidth: element.firstElementChild.getBoundingClientRect().width,
          ownershipWidth: element.children[1].getBoundingClientRect().width,
          cardTop: element.firstElementChild.getBoundingClientRect().top,
          cardRight: element.firstElementChild.getBoundingClientRect().right,
          cardBottom: element.firstElementChild.getBoundingClientRect().bottom,
          ownershipTop: element.children[1].getBoundingClientRect().top,
          overflow: document.documentElement.scrollWidth > innerWidth,
        }))
        // The pre-existing 440px Columns table overflows the page at 390px.
        // Still verify the new card fits, without claiming that unrelated table is responsive.
        expect(geometry.cardRight).toBeLessThanOrEqual(width)
        if (scenario !== 'table-descendants-fixture') expect(geometry.overflow).toBe(false)
        expect(Math.abs(geometry.ownershipWidth - geometry.cardWidth)).toBeLessThan(1)
        if (width === 768) expect(geometry.cardTop).toBe(geometry.ownershipTop)
        else expect(geometry.cardBottom).toBeLessThan(geometry.ownershipTop)
        if (width >= 1440) {
          expect(geometry.width / width).toBeLessThan(0.35)
          await page.screenshot({
            path: `${screenshots}/2026-10-28-hierarchy-${scenario}-${width}-${theme}.png`,
            fullPage: true,
          })
        } else {
          await card.scrollIntoViewIfNeeded()
          await page.screenshot({
            path: `${screenshots}/2026-10-28-hierarchy-${scenario}-${width}-${theme}.png`,
          })
        }
      }
    }
    await card.getByRole('link').click()
    await expect(page.getByRole('tab', { name: 'Data quality', exact: true })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    if (expected.descendant_assets) {
      const hierarchy = page.getByRole('region', { name: 'Effective hierarchical quality' })
      await expect(hierarchy).toBeVisible()
      await expect(hierarchy).toContainText('Direct contribution')
      await expect(hierarchy).toContainText('persisted trend below remain direct')
      await page.setViewportSize({ width: 1440, height: 900 })
      await page.evaluate(() => {
        document.documentElement.dataset.theme = 'light'
      })
      await hierarchy.screenshot({
        path: `${screenshots}/2026-10-28-hierarchy-${scenario}-evidence.png`,
      })
      if (expected.assets.length)
        await expect(hierarchy.getByRole('table').getByRole('link').first()).toHaveAttribute(
          'href',
          /tab=data-quality$/,
        )
      if (expected.contributing_assets > 10) {
        const nextPage = page.waitForResponse((response) =>
          response.url().includes('/data-quality/aggregate?offset=10'),
        )
        await hierarchy.getByRole('button', { name: 'Next Assets', exact: true }).click()
        await nextPage
        await expect(hierarchy.getByRole('navigation')).toContainText('11–')
      }
    }
    expect(errors).toEqual([])
  })
}

test('Sidebar loading, explicit error and retry recover without invented scores', async ({
  page,
}) => {
  let release
  const pending = new Promise((resolve) => {
    release = resolve
  })
  let attempts = 0
  await page.route('**/assets/1/data-quality/aggregate?**', async (route) => {
    attempts += 1
    if (attempts === 1) {
      await pending
      await route.fulfill({ status: 503, json: { detail: 'Quality temporarily unavailable' } })
    } else await route.continue()
  })
  await page.goto('/#assets/1')
  const card = page.locator('.asset-detail-overview__sidebar .data-quality-card')
  await expect(card.getByRole('status')).toContainText('Loading quality')
  await expect(card.getByRole('progressbar')).toHaveCount(0)
  release()
  await expect(card.getByRole('alert')).toBeVisible()
  await card.getByRole('button', { name: 'Retry' }).click()
  await expect(card.getByRole('progressbar')).toBeVisible()
  expect(attempts).toBe(2)
})

test('Product card retains shared presentation and its details dialog', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/#products/7')
  const card = page.locator('.data-quality-card')
  await expect(card.getByRole('progressbar')).toBeVisible()
  await page.screenshot({
    path: `${screenshots}/2026-10-28-hierarchy-product-after.png`,
    fullPage: true,
  })
  await card.getByRole('button', { name: 'View quality details', exact: false }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await expect(
    page.getByRole('dialog').getByRole('heading', { name: 'Data quality details', exact: true }),
  ).toBeVisible()
})

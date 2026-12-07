import { test, expect } from '../fixtures/browser.mjs'
import brandingDefaults from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

const rows = Array.from({ length: 13 }, (_, index) => ({
  id: 100 + index,
  name:
    [
      'sample_quality_table',
      'aadusers',
      'instrument',
      'customers',
      'transactions',
      'mortgages',
      'accounts',
    ][index % 7] + (index > 6 ? `_${index}` : ''),
  qualified_name: null,
  source_system_id: 12,
  source_system_name: 'Unity Catalog',
  data_domain_id: 7,
  data_domain_name: 'Customer',
  owner_id: index % 2 ? 4 : 5,
  owner_name: index % 2 ? 'Diego Lopes Da Silva' : 'Matthias De Strooper',
  total_checks: 18,
  passed_checks: index < 6 ? 18 : index < 8 ? 16 : 13,
  warned_checks: index >= 6 && index < 8 ? 2 : 0,
  failed_checks: index >= 8 ? 5 : 0,
  error_checks: 0,
  missing_checks: 0,
  quality_status: index < 6 ? 'healthy' : index < 8 ? 'needs_attention' : 'critical',
  last_scan_at: `2026-11-21T${String(14 - index).padStart(2, '0')}:57:00Z`,
  last_scan_status: 'completed',
}))

async function fixture(page, { failure = false, empty = false } = {}) {
  const calls = []
  let failed = failure
  await page.route('**/api/auth/session', (route) => route.fulfill({ json: null }))
  await page.route('**/api/branding/public', (route) =>
    route.fulfill({ json: { ...brandingDefaults, revision: 1 } }),
  )
  await page.route('**/api/config/public', (route) =>
    route.fulfill({
      json: { access_mode: 'public', authentication_enabled: true, registration_enabled: true },
    }),
  )
  await page.route(/\/api\/(?:public\/)?asset-types\?/, (route) =>
    route.fulfill({ json: { items: [{ id: 3, code: 'table', name: 'Table' }], total: 1 } }),
  )
  await page.route(/\/api\/(?:public\/)?domains\?/, (route) =>
    route.fulfill({ json: [{ id: 7, name: 'Customer' }] }),
  )
  await page.route(
    /\/api\/(?:public\/)?(?:application-domain-explorer\/sources|source-systems)\?/,
    (route) => route.fulfill({ json: { items: [{ id: 12, name: 'Unity Catalog' }], total: 1 } }),
  )
  await page.route(/\/api\/(?:public\/)?data-quality\/datasets\/owners\?/, (route) =>
    route.fulfill({
      json: {
        items: [
          { id: 4, name: 'Diego Lopes Da Silva' },
          { id: 5, name: 'Matthias De Strooper' },
        ],
        total: 2,
        offset: 0,
        limit: 25,
      },
    }),
  )
  await page.route(/\/api\/(?:public\/)?data-quality\/datasets\?/, async (route) => {
    const params = new URL(route.request().url()).searchParams
    calls.push(Object.fromEntries(params))
    if (failed) {
      failed = false
      await route.fulfill({
        status: 503,
        json: { detail: 'Quality overview temporarily unavailable' },
      })
      return
    }
    const scoped = (empty ? [] : rows).filter(
      (row) =>
        (!params.get('search') || row.name.includes(params.get('search'))) &&
        (!params.get('quality_status') || row.quality_status === params.get('quality_status')) &&
        (!params.get('data_domain_id') ||
          row.data_domain_id === Number(params.get('data_domain_id'))) &&
        (!params.get('source_system_id') ||
          row.source_system_id === Number(params.get('source_system_id'))) &&
        (!params.get('owner_id') || row.owner_id === Number(params.get('owner_id'))),
    )
    const column = params.get('sort_by') === 'name' ? 'name' : 'last_scan_at'
    scoped.sort(
      (left, right) =>
        left[column].localeCompare(right[column]) *
        (params.get('sort_direction') === 'asc' ? 1 : -1),
    )
    const offset = Number(params.get('offset') ?? 0)
    const limit = Number(params.get('limit') ?? 25)
    await route.fulfill({
      json: {
        items: scoped.slice(offset, offset + limit),
        total: scoped.length,
        offset,
        limit,
        summary: {
          datasets_with_checks: scoped.length,
          healthy: scoped.filter((row) => row.quality_status === 'healthy').length,
          needs_attention: scoped.filter((row) => row.quality_status === 'needs_attention').length,
          critical: scoped.filter((row) => row.quality_status === 'critical').length,
          not_assessed: 0,
        },
      },
    })
  })
  return calls
}
async function select(page, name, option) {
  // Domain filters use the shared checkbox tree; other inventory controls remain ordinary selectors.
  if (name === 'Data Domain') {
    await page.locator('#datasets-domain-trigger').click()
    await page.locator('#datasets-domain-search').fill(option)
    await page
      .locator('#datasets-domain-panel')
      .getByRole('checkbox', { name: option, exact: true })
      .check()
    await page.keyboard.press('Escape')
    return
  }
  await page.getByRole('combobox', { name, exact: true }).click()
  await page.getByRole('option', { name: new RegExp(option) }).click()
}
async function ready(page, route = '/#data-quality/datasets') {
  await page.goto(route)
  await page.getByRole('heading', { name: 'Datasets with quality checks', exact: true }).waitFor()
  await expect(page.locator('.quality-datasets__table tbody tr').first()).toBeVisible()
}

test('Datasets navigation, URL restoration, filters, sorting, pagination and actions', async ({
  page,
}) => {
  const calls = await fixture(page)
  await ready(page)
  const tab = page.getByRole('link', { name: 'Datasets', exact: true })
  await expect(tab).toHaveAttribute('aria-current', 'page')
  await page.reload()
  await expect(page.locator('.quality-datasets__table tbody tr')).toHaveCount(13)
  await page.getByRole('searchbox', { name: 'Search datasets' }).fill('customers')
  await expect(page.locator('.quality-datasets__table tbody tr')).toHaveCount(2)
  await expect.poll(() => calls.at(-1).search).toBe('customers')
  await page.getByRole('button', { name: 'Clear all', exact: true }).click()
  await expect(page.getByRole('searchbox', { name: 'Search datasets' })).toHaveValue('customers')
  await page.getByRole('searchbox', { name: 'Search datasets' }).fill('')
  await expect(page.locator('.quality-datasets__table tbody tr')).toHaveCount(13)
  await select(page, 'Quality status', 'Critical')
  await expect(page.locator('.quality-datasets__table tbody tr')).toHaveCount(5)
  await select(page, 'Data Domain', 'Customer')
  await select(page, 'Source System', 'Unity Catalog')
  await select(page, 'Owner', 'Diego Lopes')
  await expect.poll(() => calls.at(-1).owner_id).toBe('4')
  expect(calls.at(-1)).toMatchObject({
    quality_status: 'critical',
    data_domain_id: '7',
    source_system_id: '12',
    owner_id: '4',
    offset: '0',
  })
  await page.getByRole('button', { name: 'Clear all', exact: true }).click()
  await expect(page.locator('.quality-datasets__table tbody tr')).toHaveCount(13)
  await page.getByRole('button', { name: 'Last scan', exact: false }).click()
  await expect.poll(() => calls.at(-1).sort_direction).toBe('asc')
  const pageSize = page.getByRole('combobox', { name: 'Rows per page', exact: true })
  await pageSize.press('ArrowDown')
  await expect(page.getByRole('option', { name: '25', exact: true })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  await pageSize.press('Home')
  await pageSize.press('Enter')
  await expect(page.locator('.quality-datasets__table tbody tr')).toHaveCount(10)
  await page.getByRole('button', { name: 'Next datasets page' }).click()
  await expect(page.locator('.quality-datasets__table tbody tr')).toHaveCount(3)
  await expect(page.getByText('Page 2 of 2', { exact: true })).toBeVisible()
  await page.reload()
  await expect(page.getByText('Page 2 of 2', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Previous datasets page' }).click()
  await expect(page.locator('.quality-datasets__table tbody tr')).toHaveCount(10)
  const row = page.locator('.quality-datasets__table tbody tr').first()
  await row.getByRole('button', { name: /^Actions for/ }).click()
  await expect(
    page.getByRole('menuitem', { name: 'Open dataset details', exact: true }),
  ).toHaveAttribute('href', /^#assets\/\d+$/)
  await expect(
    page.getByRole('menuitem', { name: 'View quality details', exact: true }),
  ).toHaveAttribute('href', /^#assets\/\d+\?tab=data-quality$/)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('menu')).toHaveCount(0)
})

test('Datasets empty, filtered empty and failed overview retry states', async ({
  page,
}, testInfo) => {
  await fixture(page, { failure: true })
  await page.goto('/#data-quality/datasets')
  await page.getByRole('heading', { name: 'Datasets with quality checks', exact: true }).waitFor()
  await expect(
    page.getByRole('alert').filter({ hasText: 'Datasets with quality checks could not be loaded' }),
  ).toBeVisible()
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(page.locator('.quality-datasets__table tbody tr')).toHaveCount(13)
  await page.getByRole('searchbox', { name: 'Search datasets' }).fill('no-such-dataset')
  await expect(
    page.getByText('No datasets match the current filters', { exact: true }),
  ).toBeVisible()
  await page
    .locator('.marketplace-filter-panel__heading')
    .getByRole('button', { name: 'Clear all', exact: true })
    .click()
  await expect(page.getByRole('searchbox', { name: 'Search datasets' })).toHaveValue(
    'no-such-dataset',
  )
  await expect(
    page.getByText('No datasets match the current filters', { exact: true }),
  ).toBeVisible()
  await page.getByRole('searchbox', { name: 'Search datasets' }).fill('')
  await expect(page.locator('.quality-datasets__table tbody tr')).toHaveCount(13)
  await page.unroute(/\/api\/(?:public\/)?data-quality\/datasets\?/)
  await fixture(page, { empty: true })
  await page.reload()
  await expect(
    page.getByText('No datasets with configured checks were found.', { exact: true }),
  ).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('empty-datasets.png'), fullPage: true })
})

test('Datasets summary cards match Checks sizing across viewports and themes', async ({
  page,
}, testInfo) => {
  // Switching inventories should preserve the summary card rhythm while accommodating five Datasets cards.
  await fixture(page)
  await page.route(/\/api\/(?:public\/)?data-quality\/checks\?/, (route) =>
    route.fulfill({
      json: {
        items: [],
        total: 0,
        offset: 0,
        limit: 25,
        summary: {
          active_checks: 0,
          passed_checks: 0,
          warned_checks: 0,
          failed_checks: 0,
          error_checks: 0,
          missing_checks: 0,
        },
      },
    }),
  )
  const cardSizing = () =>
    page
      .locator('.data-quality__metric')
      .first()
      .evaluate((card) => {
        // Compare shared sizing independently of text wrapping on narrow screens.
        const style = getComputedStyle(card)
        const icon = card.querySelector('.data-quality__metric-icon').getBoundingClientRect()
        return {
          minHeight: style.minHeight,
          padding: style.padding,
          gap: style.gap,
          iconWidth: icon.width,
          iconHeight: icon.height,
          labelSize: getComputedStyle(card.querySelector('.data-quality__metric-label')).fontSize,
        }
      })
  for (const [width, height] of [
    [1440, 900],
    [1920, 1080],
    [768, 1024],
    [390, 844],
  ]) {
    await page.setViewportSize({ width, height })
    for (const theme of ['light', 'dark']) {
      await ready(page)
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      const datasetsSizing = await cardSizing()
      const datasetsHeight = (await page.locator('.data-quality__metric').first().boundingBox())
        .height
      await page.screenshot({ path: testInfo.outputPath(`datasets-metrics-${width}-${theme}.png`) })
      await page.getByRole('link', { name: 'Quality checks', exact: true }).click()
      await expect(page.locator('.data-quality__metrics')).toHaveAttribute('aria-busy', 'false')
      expect(await cardSizing()).toEqual(datasetsSizing)
      if (width >= 1440) {
        expect((await page.locator('.data-quality__metric').first().boundingBox()).height).toBe(
          datasetsHeight,
        )
      }
      await page.screenshot({ path: testInfo.outputPath(`checks-metrics-${width}-${theme}.png`) })
    }
  }
})

test('Datasets layout preserves shared gutters, readable pills and contained scrolling in both themes', async ({
  page,
}, testInfo) => {
  test.setTimeout(180000)
  await fixture(page)
  const dataset = rows[0]
  await page.route(/\/api\/(?:public\/)?data-quality\/overview\?/, (route) =>
    route.fulfill({
      json: {
        items: [
          {
            asset: {
              id: dataset.id,
              name: dataset.name,
              asset_type_id: 3,
              asset_type_name: 'Table',
              source_system_name: dataset.source_system_name,
              data_domain_id: dataset.data_domain_id,
              data_domain_name: dataset.data_domain_name,
            },
            asset_record: { external_qualified_name: null },
            score: '100',
            rag_status: 'green',
            coverage: '100',
            active_checks: dataset.total_checks,
            evaluated_checks: dataset.passed_checks,
            last_execution_at: dataset.last_scan_at,
          },
        ],
        total: 1,
        offset: 0,
        limit: 25,
        summary: {
          total_assets: 1,
          monitored_assets: 1,
          assessed_assets: 1,
          unassessed_assets: 0,
          green_assets: 1,
          amber_assets: 0,
          red_assets: 0,
          unknown_assets: 0,
          average_score: '100',
          average_coverage: '100',
        },
      },
    }),
  )
  await page.route(/\/api\/(?:public\/)?data-quality\/trend(?:\?|$)/, (route) =>
    route.fulfill({ json: { points: [] } }),
  )
  const inventoryTable = page.locator('.data-quality__inventory table')
  const tableRhythm = () =>
    inventoryTable.evaluate((table) => {
      const heading = getComputedStyle(table.querySelector('thead th'))
      const row = table.querySelector('tbody tr')
      const cell = getComputedStyle(row.querySelector('td'))
      const name = getComputedStyle(row.querySelector('.data-quality__asset-link strong'))
      const caption = getComputedStyle(row.querySelector('.data-quality__asset-link small'))
      return {
        header: [heading.font, heading.padding, heading.verticalAlign],
        cell: [cell.font, cell.padding, cell.textAlign, cell.verticalAlign],
        name: name.font,
        caption: caption.font,
        rowHeight: Math.round(row.getBoundingClientRect().height),
      }
    })
  for (const [width, height] of [
    [1440, 1000],
    [1152, 768],
    [390, 844],
  ]) {
    await page.setViewportSize({ width, height })
    for (const theme of ['light', 'dark']) {
      await ready(page, '/#data-quality/datasets?limit=10')
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      const datasetsRhythm = await tableRhythm()
      const overflow = await page.evaluate(() => ({
        viewport: innerWidth,
        scroll: document.documentElement.scrollWidth,
        containers: [
          '.quality-datasets',
          '.data-quality__inventory',
          '.quality-datasets__table-wrap',
          '.quality-datasets__pagination-controls',
        ].map((selector) => {
          const element = document.querySelector(selector)
          const style = getComputedStyle(element)
          return {
            selector,
            width: element.getBoundingClientRect().width,
            clientWidth: element.clientWidth,
            scrollWidth: element.scrollWidth,
            overflowX: style.overflowX,
            display: style.display,
          }
        }),
        elements: [...document.querySelectorAll('body *')]
          .filter((element) => element.getBoundingClientRect().right > innerWidth + 1)
          .map((element) => ({
            class: String(element.className),
            right: element.getBoundingClientRect().right,
          }))
          .slice(0, 12),
      }))
      expect(overflow.scroll, JSON.stringify(overflow)).toBeLessThanOrEqual(overflow.viewport)
      const layout = await page.locator('.quality-datasets').evaluate((root) => {
        const metrics = root.querySelector('.data-quality__metrics').getBoundingClientRect()
        const workspace = root.querySelector('.marketplace-detail-layout').getBoundingClientRect()
        const heading = root.querySelector('.data-quality__inventory-heading')
        const sidebar = root.querySelector('.data-quality__filters')
        return {
          metricsLeft: metrics.left,
          workspaceLeft: workspace.left,
          metricsRight: metrics.right,
          workspaceRight: workspace.right,
          headingPadding: getComputedStyle(heading).padding,
          sidebarPadding: getComputedStyle(sidebar).padding,
        }
      })
      expect(layout.metricsLeft).toBe(layout.workspaceLeft)
      expect(layout.metricsRight).toBe(layout.workspaceRight)
      expect(layout.headingPadding).toBe('24px')
      expect(layout.sidebarPadding).toBe('16px')
      if (width < 900) {
        await page.getByRole('button', { name: 'Filters', exact: true }).click()
        await expect(page.getByRole('combobox', { name: 'Owner', exact: true })).toBeVisible()
        await page.keyboard.press('Escape')
        await expect(page.getByRole('combobox', { name: 'Owner', exact: true })).not.toBeVisible()
      }
      await page.getByRole('searchbox', { name: 'Search datasets' }).focus()
      expect(
        await page
          .locator('.data-quality__search-control')
          .evaluate((element) => getComputedStyle(element).outlineStyle),
      ).toBe('solid')
      await page.getByRole('searchbox', { name: 'Search datasets' }).blur()
      await page.locator('.quality-datasets__table-wrap').evaluate((element) => {
        element.scrollLeft = 0
      })
      await page.evaluate(() => {
        scrollTo(0, 0)
      })
      await page.mouse.move(0, 0)
      await expect(
        page.getByRole('link', { name: 'Skip to content', exact: true }),
      ).not.toBeInViewport()
      if (width < 900) {
        await page.screenshot({
          path: testInfo.outputPath(`datasets-${width}-${theme}-viewport.png`),
        })
      }
      await page.screenshot({
        path: testInfo.outputPath(`datasets-${width}-${theme}.png`),
        fullPage: true,
      })
      const pageSize = page.getByRole('combobox', { name: 'Rows per page', exact: true })
      await pageSize.click()
      await expect(page.getByRole('option', { name: '100', exact: true })).toBeVisible()
      await page.screenshot({ path: testInfo.outputPath(`rows-per-page-${width}-${theme}.png`) })
      await pageSize.press('Escape')
      await expect(pageSize).toBeFocused()
      await page.locator('.quality-datasets__table-wrap').evaluate((element) => {
        element.scrollLeft = element.scrollWidth
      })
      const actions = page
        .locator('.quality-datasets__table tbody tr')
        .first()
        .getByRole('button', { name: /^Actions for/ })
      await actions.click()
      const menu = page.getByRole('menu', { name: /^Actions for/ })
      const details = menu.getByRole('menuitem', { name: 'Open dataset details', exact: true })
      const qualityDetails = menu.getByRole('menuitem', {
        name: 'View quality details',
        exact: true,
      })
      await expect(details).toBeFocused()
      const firstAction = await details.boundingBox()
      const secondAction = await qualityDetails.boundingBox()
      expect(secondAction.y).toBeGreaterThanOrEqual(firstAction.y + firstAction.height - 1)
      expect(secondAction.width).toBe(firstAction.width)
      await page.keyboard.press('ArrowDown')
      await expect(qualityDetails).toBeFocused()
      await qualityDetails.hover()
      await page.screenshot({ path: testInfo.outputPath(`dataset-actions-${width}-${theme}.png`) })
      await page.keyboard.press('Escape')
      await expect(menu).toHaveCount(0)
      await expect(actions).toBeFocused()
      await page.getByRole('link', { name: 'Assets overview', exact: true }).click()
      await expect(inventoryTable.locator('tbody tr')).toHaveCount(1)
      expect(await tableRhythm()).toEqual(datasetsRhythm)
      const assetName = inventoryTable.locator('.data-quality__asset-link strong')
      expect(await assetName.evaluate((node) => node.scrollWidth)).toBeLessThanOrEqual(
        await assetName.evaluate((node) => node.clientWidth),
      )
      await page.screenshot({
        path: testInfo.outputPath(`asset-inventory-${width}-${theme}.png`),
        fullPage: true,
      })
      if (width === 390) {
        const scrollRegion = page.getByRole('region', { name: 'Asset inventory table' })
        await scrollRegion.focus()
        await scrollRegion.press('ArrowRight')
        await expect.poll(() => scrollRegion.evaluate((node) => node.scrollLeft)).toBeGreaterThan(0)
      }
    }
  }
})

test('Live Datasets links open canonical table quality details', async ({
  page,
  request,
}, testInfo) => {
  test.skip(process.env.ASSET_QUALITY_LIVE !== '1', 'Requires existing development quality data')
  const response = await request.get(
    '/api/public/data-quality/datasets?limit=10&sort_by=last_scan_at&sort_direction=desc',
  )
  expect(response.ok()).toBeTruthy()
  const inventory = await response.json()
  expect(inventory.items.length).toBeGreaterThan(0)
  await ready(page, '/#data-quality/datasets?limit=10')
  const item = inventory.items[0]
  const link = page.locator(
    `.quality-datasets__table a[href="#assets/${item.id}?tab=data-quality"]`,
  )
  await expect(link).toHaveText(new RegExp(item.name))
  await link.click()
  await expect(page).toHaveURL(new RegExp(`#assets/${item.id}\\?tab=data-quality$`))
  await expect(page.getByRole('heading', { name: item.name, exact: true }).first()).toBeVisible()
  await page.goBack()
  await expect(page.locator('.quality-datasets__table tbody tr').first()).toBeVisible()
  await page
    .locator(`.quality-datasets__table a[href="#assets/${item.id}?tab=data-quality"]`)
    .locator('..')
    .locator('..')
    .getByRole('button', { name: /^Actions for/ })
    .click()
  await page.getByRole('menuitem', { name: 'View quality details', exact: true }).click()
  await expect(page).toHaveURL(new RegExp(`#assets/${item.id}\\?tab=data-quality$`))
  await expect(
    page.getByRole('heading', { name: 'Data quality', exact: true }).first(),
  ).toBeVisible()
  await page.goto('/#data-quality/datasets?limit=10')
  await expect(page.locator('.quality-datasets__table tbody tr').first()).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('live-datasets.png'), fullPage: true })
})

async function checkFixture(page, { failure = false, delay = 0 } = {}) {
  const calls = []
  let failed = failure
  await page.route(/\/api\/(?:public\/)?data-quality\/checks\?/, async (route) => {
    const params = new URL(route.request().url()).searchParams
    calls.push(Object.fromEntries(params))
    if (delay) await new Promise((resolve) => setTimeout(resolve, delay))
    if (failed) {
      failed = false
      await route.fulfill({ status: 503, json: { detail: 'Temporarily unavailable' } })
      return
    }
    const row = rows.find((item) => item.id === Number(params.get('asset_id')))
    const outcome = params.get('latest_outcome')
    const count =
      outcome === 'pass'
        ? row.passed_checks
        : outcome === 'warn'
          ? row.warned_checks
          : outcome === 'fail'
            ? row.failed_checks
            : 0
    await route.fulfill({
      json: {
        items: Array.from({ length: Math.min(count, 10) }, (_, index) => ({
          id: row.id * 100 + index,
          asset_id: row.id + 900,
          name: `Customer identifier check ${index + 1}`,
          description: 'Each customer requires a valid identifier.',
          check_type: 'completeness',
          provider: 'manual',
          external_instance: null,
          external_check_id: null,
          external_url: null,
          definition: null,
          severity: 'critical',
          weight: '1',
          status: 'active',
          freshness_interval_hours: 24,
          created_at: row.last_scan_at,
          updated_at: row.last_scan_at,
          latest_result: null,
          current_outcome: outcome,
          asset: {
            id: row.id + 900,
            name: 'customer_id',
            asset_type_id: 4,
            asset_type_code: 'column',
            asset_type_name: 'Column',
            source_system_id: 12,
          },
        })),
        total: count,
        offset: 0,
        limit: 10,
      },
    })
  })
  await page.route(/\/api\/(?:public\/)?data-quality\/checks\/\d+\/results\?/, (route) =>
    route.fulfill({
      json: { items: [], total: 0, offset: 0, limit: 10 },
    }),
  )
  await page.route(/\/api\/(?:public\/)?data-quality\/checks\/trends\?/, (route) =>
    route.fulfill({
      json: { items: [], days: 30 },
    }),
  )
  return calls
}

test('Status popover hover grace, lazy caching, internal scrolling and real Check dialog', async ({
  page,
}, testInfo) => {
  await fixture(page)
  const calls = await checkFixture(page)
  await ready(page)
  expect(calls).toHaveLength(0)
  const badge = page.locator('[data-check-status="pass"]').first()
  await badge.hover()
  const popover = page.locator('.dataset-check-popover')
  await expect(popover.getByRole('button', { name: /Customer identifier check/ })).toHaveCount(10)
  expect(calls).toHaveLength(1)
  expect(calls[0]).toMatchObject({
    asset_id: '100',
    include_descendants: 'true',
    latest_outcome: 'pass',
    limit: '10',
  })
  await popover.locator('header').hover()
  await page.waitForTimeout(300)
  await expect(popover).toBeVisible()
  const scroll = await popover.locator('.dataset-check-popover__list').evaluate((element) => ({
    client: element.clientHeight,
    scroll: element.scrollHeight,
    overflow: getComputedStyle(element).overflowY,
  }))
  expect(scroll.scroll).toBeGreaterThan(scroll.client)
  expect(scroll.overflow).toBe('auto')
  await page.screenshot({ path: testInfo.outputPath('status-popover-open.png') })
  await popover.getByRole('button', { name: /Customer identifier check 1 customer_id/ }).click()
  await expect(page.getByRole('dialog').filter({ hasText: 'Recent results' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(popover).toHaveCount(0)
  await badge.hover()
  await expect(popover).toBeVisible()
  expect(calls).toHaveLength(1)
  await page.getByRole('heading', { name: 'Datasets with quality checks', exact: true }).click()
  await expect(popover).toHaveCount(0)
})

test('Status popover keyboard entry, pinning, Escape restoration and single-open coordination', async ({
  page,
}) => {
  await fixture(page)
  await checkFixture(page)
  await ready(page)
  const badge = page.locator('[data-check-status="pass"]').first()
  const popover = page.locator('.dataset-check-popover')
  await badge.focus()
  await expect(popover).toBeVisible()
  await page.keyboard.press('Tab')
  await expect(popover.locator('.dataset-check-popover__row').first()).toBeFocused()
  await page.keyboard.press('Shift+Tab')
  await expect(badge).toBeFocused()
  await page.keyboard.press('Tab')
  await popover.getByRole('link', { name: 'View all 18 checks' }).focus()
  await page.keyboard.press('Tab')
  await expect(
    page.getByRole('button', { name: 'Actions for sample_quality_table', exact: true }),
  ).toBeFocused()
  await expect(popover).toHaveCount(0)
  await badge.focus()
  await page.keyboard.press('Escape')
  await expect(badge).toBeFocused()
  await expect(popover).toHaveCount(0)
  await page.keyboard.press('Enter')
  await expect(popover).toBeFocused()
  await page.mouse.move(0, 0)
  await page.waitForTimeout(300)
  await expect(popover).toBeVisible()
  await page.keyboard.press('Escape')
  await page.keyboard.press('Space')
  await expect(popover).toBeVisible()
  await page.locator('[data-check-status="pass"]').nth(1).click()
  await expect(popover).toHaveCount(1)
  await expect(popover).toHaveAttribute('aria-label', 'Passed checks for aadusers')
  await expect(popover.getByRole('link', { name: 'View all 18 checks' })).toHaveAttribute(
    'href',
    '#assets/101?tab=data-quality',
  )
  await page.keyboard.press('Escape')
  await expect(page.locator('[data-check-status="pass"]').nth(1)).toBeFocused()
  for (const [status, heading, count] of [
    ['warn', 'Warning checks', 2],
    ['fail', 'Failed checks', 5],
  ]) {
    await page.locator(`[data-check-status="${status}"]`).first().click()
    await expect(popover.getByRole('heading', { name: heading })).toBeVisible()
    await expect(popover.locator('.dataset-check-popover__row')).toHaveCount(count)
    await page.keyboard.press('Escape')
  }
  await page.getByRole('button', { name: '16 passed checks for accounts', exact: true }).click()
  await page.getByRole('button', { name: '2 warning checks for accounts', exact: true }).click()
  await expect(popover.getByRole('heading', { name: 'Warning checks' })).toBeVisible()
  await expect(popover.locator('.dataset-check-popover__row')).toHaveCount(2)
  await page.keyboard.press('Escape')
})

test('Status popover loading, explicit failure and retry', async ({ page }, testInfo) => {
  await fixture(page)
  await checkFixture(page, { failure: true, delay: 500 })
  await ready(page)
  await page.locator('[data-check-status="pass"]').first().click()
  const popover = page.locator('.dataset-check-popover')
  await expect(popover.getByText('Loading check details…')).toBeVisible()
  await expect(popover.getByRole('alert')).toContainText("Checks couldn't be loaded.")
  await page.screenshot({ path: testInfo.outputPath('status-popover-error.png') })
  await popover.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(popover.locator('.dataset-check-popover__row')).toHaveCount(10)
  await expect(popover.getByRole('alert')).toHaveCount(0)
})

test('Live Datasets status panels match the reference in both themes and narrow/zoomed viewports', async ({
  page,
}, testInfo) => {
  test.skip(process.env.ASSET_QUALITY_LIVE !== '1', 'Requires existing development quality data')
  test.setTimeout(180000)
  const pageErrors = []
  page.on('pageerror', (error) => pageErrors.push(error.message))
  for (const [width, height] of [
    [1600, 1200],
    [1152, 768],
    [390, 844],
  ]) {
    await page.setViewportSize({ width, height })
    for (const theme of ['light', 'dark']) {
      await ready(page, '/#data-quality/datasets?limit=10')
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await page.evaluate(() => {
        if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
      })
      await page.mouse.move(0, 0)
      await expect(page.locator('.quality-datasets .data-quality__metric')).toHaveCount(5)
      await page.screenshot({
        path: testInfo.outputPath(`live-default-${width}-${theme}.png`),
        fullPage: true,
      })
      const badge = page.locator('[data-check-status="pass"]').first()
      await badge.hover()
      const popover = page.locator('.dataset-check-popover')
      await expect(popover.locator('.dataset-check-popover__row').first()).toBeVisible()
      const bounds = await popover.evaluate((element) => {
        const box = element.getBoundingClientRect()
        return {
          left: box.left,
          right: box.right,
          top: box.top,
          bottom: box.bottom,
          width: innerWidth,
          height: innerHeight,
          overflow: document.documentElement.scrollWidth,
        }
      })
      expect(bounds.left).toBeGreaterThanOrEqual(0)
      expect(bounds.right).toBeLessThanOrEqual(bounds.width)
      expect(bounds.top).toBeGreaterThanOrEqual(0)
      expect(bounds.bottom).toBeLessThanOrEqual(bounds.height)
      expect(bounds.overflow).toBeLessThanOrEqual(bounds.width)
      await page.screenshot({ path: testInfo.outputPath(`live-open-${width}-${theme}.png`) })
      await page.keyboard.press('Escape')
      await expect(badge).toBeFocused()
      await page.locator('[data-check-status="not_assessed"]').first().click()
      await expect(popover).toHaveAttribute('aria-label', /^Not assessed checks for/)
      await expect(popover.locator('.dataset-check-popover__row').first()).toBeVisible()
      await page.keyboard.press('Escape')
    }
  }
  const browser = page.context().browser()
  const zoom = await browser.newPage({
    viewport: { width: 720, height: 500 },
    deviceScaleFactor: 2,
  })
  zoom.on('pageerror', (error) => pageErrors.push(error.message))
  try {
    await ready(zoom, '/#data-quality/datasets?limit=10')
    await zoom.locator('[data-check-status="pass"]').first().click()
    const bounds = await zoom.locator('.dataset-check-popover').evaluate((element) => ({
      right: element.getBoundingClientRect().right,
      bottom: element.getBoundingClientRect().bottom,
      width: innerWidth,
      height: innerHeight,
    }))
    expect(bounds.right).toBeLessThanOrEqual(bounds.width)
    expect(bounds.bottom).toBeLessThanOrEqual(bounds.height)
    await zoom.screenshot({ path: testInfo.outputPath('live-open-200-percent-equivalent.png') })
  } finally {
    await zoom.close()
  }
  const touch = await browser.newPage({
    viewport: { width: 390, height: 844 },
    hasTouch: true,
    isMobile: true,
  })
  touch.on('pageerror', (error) => pageErrors.push(error.message))
  try {
    await ready(touch, '/#data-quality/datasets?limit=10')
    await touch.locator('[data-check-status="pass"]').first().tap()
    await expect(touch.locator('.dataset-check-popover')).toBeVisible()
    await touch.locator('.dataset-check-popover header').tap()
    await expect(touch.locator('.dataset-check-popover')).toBeVisible()
    await touch.getByRole('heading', { name: 'Datasets with quality checks', exact: true }).tap()
    await expect(touch.locator('.dataset-check-popover')).toHaveCount(0)
  } finally {
    await touch.close()
  }
  expect(pageErrors).toEqual([])
})

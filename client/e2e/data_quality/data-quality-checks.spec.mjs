import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

test.skip(process.env.ASSET_QUALITY_LIVE !== '1', 'Requires seeded development quality records')
const screenshots = '../test-results/data-quality-checks-layout'
const listPath = '/api/public/data-quality/checks'

async function inventory(request, params = {}) {
  const response = await request.get(listPath, {
    params: {
      status: 'active',
      limit: 25,
      sort_by: 'last_execution_at',
      sort_direction: 'desc',
      ...params,
    },
  })
  expect(response.ok()).toBeTruthy()
  return response.json()
}
async function chooseDomain(page, value) {
  // Live checks use the same exact-ID checkbox picker as the other Quality inventories.
  const trigger = page.locator('#checks-domain-trigger')
  if (!(await trigger.isVisible())) await page.locator('.marketplace-filter-panel__trigger').click()
  await trigger.click()
  const picker = page.locator('#checks-domain-panel')
  await picker.getByRole('button', { name: 'All domains', exact: true }).click()
  if (value) {
    const domains = await (await page.request.get('/api/public/domains')).json()
    const domain = domains.find((item) => String(item.id) === String(value))
    await page.locator('#checks-domain-search').fill(domain.name)
    await picker.locator(`input[value="${value}"]`).check()
  }
  await page.keyboard.press('Escape')
}
async function ready(page, route = '/#data-quality/checks') {
  await page.goto(route)
  await expect(page.getByRole('heading', { name: 'Data quality checks', level: 1 })).toBeVisible()
  await expect(page.locator('.quality-checks__table tbody tr').first()).toBeVisible()
  await expect(page.getByText('Loading trend…').first()).toHaveCount(0)
}

test('Inventory header spacing matches Assets overview when switching to Checks', async ({
  page,
}, testInfo) => {
  const header = () => page.locator('.data-quality__inventory-heading')
  const spacing = () =>
    header().evaluate((element) => {
      const style = getComputedStyle(element)
      const title = element.querySelector('h2')
      const titleStyle = getComputedStyle(title)
      const box = element.getBoundingClientRect()
      const titleBox = title.getBoundingClientRect()
      return {
        padding: style.padding,
        headingMargin: titleStyle.margin,
        headingFont: titleStyle.fontSize,
        headingLineHeight: titleStyle.lineHeight,
        leftInset: titleBox.left - box.left,
        topInset: titleBox.top - box.top,
      }
    })
  for (const [width, height] of [
    [1440, 900],
    [390, 844],
  ]) {
    await page.setViewportSize({ width, height })
    for (const theme of ['light', 'dark']) {
      await page.goto('/#data-quality')
      await page.getByRole('heading', { name: 'Quality across your data', exact: true }).waitFor()
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      const expected = await spacing()
      await header().screenshot({
        path: testInfo.outputPath(`assets-header-${width}-${theme}.png`),
      })
      await page.getByRole('link', { name: 'Quality checks', exact: true }).click()
      await page
        .getByRole('heading', { name: 'Data quality checks', exact: true, level: 2 })
        .waitFor()
      expect(await spacing()).toEqual(expected)
      await header().screenshot({
        path: testInfo.outputPath(`checks-header-${width}-${theme}.png`),
      })
    }
  }
})

test('Checks revisits clear remembered filters while explicit links retain their scope', async ({
  page,
}, testInfo) => {
  const filtered = '/#data-quality/checks?q=Data+is+fresh&domain=7'
  await page.addInitScript(() => {
    sessionStorage.setItem(
      'marketplace.view-return:data-quality/checks',
      'q=Data+is+fresh&domain=7',
    )
  })
  for (const [width, height, theme] of [
    [1440, 900, 'light'],
    [390, 844, 'dark'],
  ]) {
    await page.setViewportSize({ width, height })
    await page.goto('/#data-quality')
    const checks = page.getByRole('link', { name: 'Quality checks', exact: true })
    await expect(checks).toHaveAttribute('href', '#data-quality/checks')
    await checks.click()
    await expect(page.getByLabel('Search checks', { exact: true })).toHaveValue('')
    await expect(page.locator('#checks-domain-trigger')).toHaveText('All domains')
    await expect(page).toHaveURL(/#data-quality\/checks$/)

    await page.goto(filtered)
    await expect(page.getByLabel('Search checks', { exact: true })).toHaveValue('Data is fresh')
    await expect(page.locator('#checks-domain-trigger')).toHaveText('Selected domains · 1')
    await page.getByRole('link', { name: 'Assets overview', exact: true }).click()
    await expect(page).toHaveURL(/#data-quality(?:\?|$)/)
    await page.getByRole('link', { name: 'Quality checks', exact: true }).click()
    await expect(page.getByLabel('Search checks', { exact: true })).toHaveValue('')
    await expect(page.locator('#checks-domain-trigger')).toHaveText('All domains')
    await expect(page).toHaveURL(/#data-quality\/checks$/)
    await page.goBack()
    await page.goBack()
    await expect(page.getByLabel('Search checks', { exact: true })).toHaveValue('Data is fresh')
    await expect(page.locator('#checks-domain-trigger')).toHaveText('Selected domains · 1')
    await page.goForward()
    await page.goForward()
    await expect(page.getByLabel('Search checks', { exact: true })).toHaveValue('')
    expect(
      await page.evaluate(() =>
        sessionStorage.getItem('marketplace.view-return:data-quality/checks'),
      ),
    ).toBeNull()
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    await page.locator('.data-quality__filters').screenshot({
      path: testInfo.outputPath(`fresh-checks-${width}-${theme}.png`),
    })
  }
})

test('Public check inventory reconciles real counts, batches trends and preserves shared hero across responsive themes', async ({
  page,
  request,
}, testInfo) => {
  const errors = []
  await mkdir(screenshots, { recursive: true })
  page.on('pageerror', (error) => errors.push(error.message))
  const reads = []
  page.on('request', (req) => {
    if (req.url().includes('/data-quality/checks')) reads.push(req.url())
  })
  const data = await inventory(request)
  await page.setViewportSize({ width: 1440, height: 900 })
  const tableStyles = () =>
    page.locator('.data-quality__inventory table').evaluate((table) => {
      const heading = table.querySelector('thead th')
      const cell = table.querySelector('tbody td')
      const headerStyle = getComputedStyle(heading)
      const cellStyle = getComputedStyle(cell)
      return {
        header: [headerStyle.font, headerStyle.padding, headerStyle.backgroundColor],
        cell: [cellStyle.font, cellStyle.padding, cellStyle.verticalAlign],
        headerHeight: Math.round(heading.getBoundingClientRect().height),
      }
    })
  await page.goto('/#data-quality')
  await expect(page.locator('.data-quality__table tbody tr').first()).toBeVisible()
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'light'
  })
  const overviewTableStyles = await tableStyles()
  await ready(page)
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'light'
  })
  expect(await tableStyles()).toEqual(overviewTableStyles)
  const summary = data.summary
  expect(summary.active_checks).toBe(
    summary.passed_checks +
      summary.warned_checks +
      summary.failed_checks +
      summary.error_checks +
      summary.missing_checks,
  )
  expect(await page.locator('.data-quality__metric strong').allTextContents()).toEqual(
    [
      summary.active_checks,
      summary.passed_checks,
      summary.warned_checks,
      summary.failed_checks,
    ].map(String),
  )
  expect(await page.locator('.quality-checks__check-link').allTextContents()).toEqual(
    data.items.map((check) => check.name),
  )
  expect(reads.filter((url) => url.includes('/trends'))).toHaveLength(1)
  expect(
    new URL(reads.find((url) => url.includes('/trends'))).searchParams.getAll('check_ids'),
  ).toHaveLength(data.items.length)
  await expect(page.getByRole('link', { name: 'Quality checks', exact: true })).toHaveAttribute(
    'aria-current',
    'page',
  )
  await expect(page.locator('.entity-hero[data-hero-family="data-quality"]').first()).toBeVisible()
  const heroBackground = await page
    .locator('.entity-hero[data-hero-family="data-quality"]')
    .first()
    .evaluate((el) => getComputedStyle(el).backgroundImage)
  expect(heroBackground).toContain('hero-data-quality')
  for (const [width, height] of [
    [1440, 900],
    [1920, 1080],
    [1152, 768],
    [1024, 768],
    [768, 1024],
    [390, 844],
  ]) {
    await page.setViewportSize({ width, height })
    for (const theme of ['light', 'dark']) {
      await page.evaluate((theme) => {
        document.documentElement.dataset.theme = theme
      }, theme)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      const card = await page.locator('.data-quality__inventory').boundingBox()
      expect(card.x + card.width).toBeLessThanOrEqual(width)
      const searchInput = page.getByLabel('Search checks', { exact: true })
      await searchInput.focus()
      const focusStyles = await searchInput.evaluate((input) => ({
        innerOutline: getComputedStyle(input).outlineStyle,
        outerOutline: getComputedStyle(input.parentElement).outlineStyle,
        focused: input.parentElement.matches(':focus-within'),
      }))
      expect(focusStyles).toEqual({ innerOutline: 'none', outerOutline: 'solid', focused: true })
      await page.screenshot({ path: testInfo.outputPath(`search-focus-${width}-${theme}.png`) })
      // Checks use the shared page gutters, and long evidence stays within a locally scrollable table.
      const geometry = await page.locator('.quality-checks').evaluate((el) => {
        const parent = el.parentElement
        const padding = getComputedStyle(parent)
        const wrap = el.querySelector('.quality-checks__table-wrap')
        const table = el.querySelector('table')
        const label = table.querySelector('thead th:first-child button')
        const icon = table.querySelector('tbody .quality-checks__name .entity-icon')
        const tableStart = table.getBoundingClientRect().left
        return {
          width: el.getBoundingClientRect().width,
          contentWidth:
            parent.clientWidth - parseFloat(padding.paddingLeft) - parseFloat(padding.paddingRight),
          tableWidth: table.getBoundingClientRect().width,
          scrollWidth: wrap.scrollWidth,
          clientWidth: wrap.clientWidth,
          labelInset: label.getBoundingClientRect().left - tableStart,
          iconInset: icon.getBoundingClientRect().left - tableStart,
          sharedInset: parseFloat(getComputedStyle(table).getPropertyValue('--space-3')),
        }
      })
      expect(geometry.width).toBeCloseTo(geometry.contentWidth, 0)
      expect(geometry.scrollWidth).toBeLessThanOrEqual(Math.ceil(geometry.tableWidth))
      expect(geometry.iconInset).toBeCloseTo(geometry.sharedInset, 0)
      expect(geometry.labelInset).toBe(geometry.iconInset)
      const scrollRegion = page.getByRole('region', {
        name: 'Data Quality Checks table',
        exact: true,
      })
      await scrollRegion.screenshot({
        path: testInfo.outputPath(`check-icon-inset-${width}-${theme}.png`),
      })
      await scrollRegion.focus()
      await expect(scrollRegion).toBeFocused()
      if (geometry.scrollWidth > geometry.clientWidth) {
        await scrollRegion.press('ArrowRight')
        await expect.poll(() => scrollRegion.evaluate((el) => el.scrollLeft)).toBeGreaterThan(0)
      }
      await scrollRegion.evaluate((el) => {
        el.scrollLeft = el.scrollWidth
      })
      const action = await page
        .getByRole('button', { name: /^View history for / })
        .first()
        .boundingBox()
      const region = await scrollRegion.boundingBox()
      expect(action.x).toBeGreaterThanOrEqual(region.x)
      expect(action.x + action.width).toBeLessThanOrEqual(region.x + region.width + 1)
      if (width === 390) {
        await page.locator('.quality-checks__table tbody tr').first().scrollIntoViewIfNeeded()
        await page.screenshot({ path: `${screenshots}/table-scrolled-${width}-${theme}.png` })
      }
      await scrollRegion.evaluate((el) => {
        el.scrollLeft = 0
        el.blur()
      })
      await page.evaluate(() => window.scrollTo(0, 0))
      await page.screenshot({
        path: `${screenshots}/quality-checks-${width}-${theme}.png`,
      })
    }
  }
  const trigger = page.getByRole('button', {
    name: `View history for ${data.items[0].name}`,
    exact: true,
  })
  await trigger.click()
  const dialog = page.getByRole('dialog', { name: data.items[0].name, exact: true })
  await expect(dialog).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(trigger).toBeFocused()
  expect(errors).toEqual([])
})

test('Check inventory contains empty and failed reads without losing retry controls', async ({
  page,
  request,
}) => {
  const data = await inventory(request)
  const checksRoute = (url) => /\/data-quality\/checks\/?$/.test(url.pathname)
  await mkdir(screenshots, { recursive: true })
  for (const [width, height, theme] of [
    [1440, 900, 'light'],
    [390, 844, 'dark'],
  ]) {
    await page.setViewportSize({ width, height })
    await page.route(checksRoute, (route) =>
      route.fulfill({ status: 503, json: { detail: 'Unavailable' } }),
    )
    await page.goto('/#data-quality/checks')
    await page.reload()
    await page.evaluate((theme) => {
      document.documentElement.dataset.theme = theme
    }, theme)
    await expect(page.getByRole('alert')).toContainText('Data Quality Checks could not be loaded.')
    await expect(page.getByRole('button', { name: 'Retry checks' })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({ path: `${screenshots}/error-${width}-${theme}.png` })
    await page.unroute(checksRoute)
    await page.getByRole('button', { name: 'Retry checks' }).click()
    await expect(page.locator('.quality-checks__table tbody tr').first()).toBeVisible()
    await page.route(checksRoute, (route) =>
      route.fulfill({ json: { ...data, items: [], total: 0 } }),
    )
    await page.reload()
    await expect(page.getByText('No quality checks match your filters.')).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({ path: `${screenshots}/empty-${width}-${theme}.png` })
    await page.unroute(checksRoute)
  }
})

test('Real failed/domain/type/severity filters, search, stable server sorts/paging, and view-return navigation', async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  await ready(page)
  await page.getByRole('combobox', { name: 'Result', exact: true }).selectOption('fail')
  await expect(page).toHaveURL(/outcome=fail/)
  const failed = await inventory(request, { latest_outcome: 'fail' })
  await expect(page.locator('.quality-checks__table tbody tr')).toHaveCount(failed.items.length)
  await expect(page.locator('.data-quality__inventory-heading')).toContainText(
    `${failed.total} checks`,
  )
  await expect(page.getByText('Loading trend…').first()).toHaveCount(0)
  await page.screenshot({ path: `${screenshots}/2026-10-28-quality-checks-failed.png` })
  await page
    .locator('.marketplace-filter-panel__heading')
    .getByRole('button', { name: 'Clear all', exact: true })
    .click()
  const data = await inventory(request)
  const all = await inventory(request, { limit: 100, sort_by: 'name' })
  const scoped = all.items[0]
  expect(scoped).toBeTruthy()
  const domains = await (await request.get('/api/public/domains')).json()
  const domainId = scoped.asset.data_domain_id || domains[0]?.id
  expect(domainId).toBeTruthy()
  await chooseDomain(page, domainId)
  const domain = await inventory(request, { data_domain_id: domainId })
  await expect(page.locator('.data-quality__inventory-heading')).toContainText(
    `${domain.total} checks`,
  )
  await expect(page.getByText('Loading trend…').first()).toHaveCount(0)
  await page.screenshot({ path: `${screenshots}/2026-10-28-quality-checks-domain.png` })
  await chooseDomain(page, null)
  await page.getByRole('combobox', { name: 'Severity', exact: true }).selectOption(scoped.severity)
  if (scoped.check_type)
    await page
      .getByRole('combobox', { name: 'Check type', exact: true })
      .selectOption(scoped.check_type)
  await page.getByLabel('Search checks', { exact: true }).fill(scoped.name)
  await expect(page).toHaveURL(/q=/)
  await expect(page.locator('.quality-checks__check-link').first()).toHaveText(scoped.name)
  const bookmark = page.url()
  await page.reload()
  await expect(page.getByRole('combobox', { name: 'Severity', exact: true })).toHaveValue(
    scoped.severity,
  )
  await expect(page.locator('.quality-checks__check-link').first()).toHaveText(scoped.name)
  await page.getByRole('link', { name: 'Assets overview', exact: true }).click()
  await expect(page.locator('.data-quality__table tbody tr').first()).toBeVisible()
  await page.getByRole('link', { name: 'Quality checks', exact: true }).click()
  await expect(page).toHaveURL(bookmark)
  await expect(page.locator('.quality-checks__check-link').first()).toHaveText(scoped.name)
  await page
    .locator('.marketplace-filter-panel__heading')
    .getByRole('button', { name: 'Clear all', exact: true })
    .click()
  await expect(page.getByLabel('Search checks', { exact: true })).toHaveValue(scoped.name)
  await page.getByLabel('Search checks', { exact: true }).fill('')
  await expect(page.locator('.quality-checks__check-link')).toHaveCount(data.items.length)
  for (const sort of ['name', 'outcome', 'severity', 'asset', 'domain']) {
    await page.getByRole('combobox', { name: 'Sort checks', exact: true }).selectOption(sort)
    const sorted = await inventory(request, { sort_by: sort })
    await expect(page.locator('.quality-checks__check-link').first()).toHaveText(
      sorted.items[0].name,
    )
  }
  await page.getByRole('combobox', { name: 'Sort checks', exact: true }).selectOption('name')
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  const second = await inventory(request, { sort_by: 'name', offset: 25 })
  await expect(page.locator('.quality-checks__check-link').first()).toHaveText(second.items[0].name)
  await expect(page).toHaveURL(/offset=25/)
})

test('Real persisted history, read-only periods and thresholds, native dismissal/focus and Asset navigation', async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  const data = await inventory(request)
  await ready(page)
  const check = data.items[0]
  const trigger = page.getByRole('button', { name: `View history for ${check.name}`, exact: true })
  await trigger.focus()
  await trigger.press('Enter')
  const dialog = page.getByRole('dialog', { name: check.name, exact: true })
  await expect(dialog.getByRole('heading', { name: 'Result history', exact: true })).toBeVisible()
  const historyResponse = await request.get(`${listPath}/${check.id}/results?limit=10`)
  const history = await historyResponse.json()
  await expect(dialog.locator('tbody tr')).toHaveCount(history.items.length)
  await expect(dialog).toContainText('Execution reference')
  await expect(dialog).toContainText('Threshold')
  await expect(dialog).toContainText('archived')
  await expect(dialog.getByText('Loading measurement history…')).toHaveCount(0)
  await dialog.getByRole('combobox', { name: 'Chart period', exact: true }).click()
  await dialog.getByRole('option', { name: 'Last 7 days', exact: true }).click()
  await expect(dialog.getByText('Loading measurement history…')).toHaveCount(0)
  await dialog.getByRole('combobox', { name: 'Chart period', exact: true }).click()
  await dialog.getByRole('option', { name: 'Last 90 days', exact: true }).click()
  await expect(dialog.getByText('Loading measurement history…')).toHaveCount(0)
  await dialog.getByRole('combobox', { name: 'Result period', exact: true }).click()
  await dialog.getByRole('option', { name: 'Last 30 days', exact: true }).click()
  await expect(dialog.getByText('Loading check history…')).toHaveCount(0)
  await page.screenshot({ path: `${screenshots}/2026-10-28-quality-checks-history.png` })
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 1000 })
    for (const theme of ['light', 'dark']) {
      await page.evaluate((theme) => {
        document.documentElement.dataset.theme = theme
      }, theme)
      await dialog
        .getByRole('heading', { name: 'Measurement history', exact: true })
        .scrollIntoViewIfNeeded()
      await dialog
        .getByRole('heading', { name: 'Result history', exact: true })
        .scrollIntoViewIfNeeded()
      const bounds = await dialog.boundingBox()
      expect(bounds.x).toBeGreaterThanOrEqual(0)
      expect(bounds.x + bounds.width).toBeLessThanOrEqual(width)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({
        path: `${screenshots}/2026-10-28-quality-checks-history-evidence-${width}-${theme}.png`,
      })
    }
  }
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(trigger).toBeFocused()
  await trigger.click()
  await expect(dialog).toBeVisible()
  await dialog.getByRole('link', { name: check.asset.name, exact: true }).click()
  await expect(page).toHaveURL(new RegExp(`#assets/${check.asset_id}\\?tab=data-quality`))
  await expect(page.getByRole('tab', { name: 'Data quality', exact: true })).toHaveAttribute(
    'aria-selected',
    'true',
  )
})

test('Missing persisted histories and trend/list outages remain explicit without hiding the usable inventory', async ({
  page,
  request,
}) => {
  const missing = await inventory(request, { latest_outcome: 'not_evaluated' })
  expect(missing.items.length).toBeGreaterThan(0)
  await ready(page, '/#data-quality/checks?outcome=not_evaluated')
  await expect(page.locator('.quality-checks__table tbody')).toContainText('Not evaluated')
  await expect(page.getByText('Loading trend…').first()).toHaveCount(0)
  await page.screenshot({ path: `${screenshots}/2026-10-28-quality-checks-no-history.png` })
  await page.route('**/data-quality/checks/trends?*', (route) =>
    route.fulfill({ status: 503, json: { detail: 'Unavailable' } }),
  )
  await page.reload()
  await expect(page.getByRole('alert')).toContainText('Measurement trends are unavailable')
  await expect(page.locator('.quality-checks__table tbody tr')).toHaveCount(missing.items.length)
  await page.unroute('**/data-quality/checks/trends?*')
  await page.getByRole('button', { name: 'Retry trends', exact: true }).click()
  await expect(page.getByRole('alert')).toHaveCount(0)
  await page.route('**/data-quality/checks?*', (route) =>
    route.fulfill({ status: 503, json: { detail: 'Unavailable' } }),
  )
  await page.reload()
  await expect(page.getByRole('alert')).toContainText('Data Quality Checks could not be loaded')
  await expect(page.locator('.quality-checks__table')).toHaveCount(0)
  await page.unroute('**/data-quality/checks?*')
  await page.getByRole('button', { name: 'Retry checks', exact: true }).click()
  await expect(page.locator('.quality-checks__table')).toBeVisible()
})

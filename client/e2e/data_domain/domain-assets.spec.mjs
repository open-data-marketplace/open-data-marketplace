import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

async function domainAssets(page) {
  // Replay membership at the API boundary; an unscoped request would expose the unrelated sentinel row.
  const { unexpected } = await uxCatalogue(page)
  const root = {
    id: 10,
    name: 'International',
    description: 'Shared international data',
    functional_owner_id: 1,
    parent_domain_id: null,
    icon: 'globe',
  }
  const domains = [
    { ...root, id: 12, name: 'Retail Belgium', parent_domain_id: 11 },
    root,
    { ...root, id: 11, name: 'Belgium', parent_domain_id: 10 },
    { ...root, id: 20, name: 'Unrelated' },
  ]
  const assets = Array.from({ length: 29 }, (_, index) => ({
    id: 1000 + index,
    asset_type_id: index % 2 ? 7 : 5,
    name: `${String(index).padStart(2, '0')}_${index === 28 ? 'unrelated_sentinel' : index === 0 ? 'parent_asset' : index === 1 ? 'child_asset' : 'grandchild_asset'}`,
    display_name: null,
    description: 'Retained physical data for the assigned Data Domain.',
    status: 'active',
    origin: 'discovered',
    effective_data_domain_id: index === 28 ? 20 : index === 0 ? 10 : index === 1 ? 11 : 12,
    source_system_id: null,
    external_id: null,
    external_qualified_name: null,
    external_url: null,
    metadata_json: null,
    created_at: '2026-11-01T12:00:00Z',
    updated_at: '2026-11-01T12:00:00Z',
  }))
  // This Asset deliberately has no effective Data Domain, unlike the unrelated assigned sentinel.
  assets.push({ ...assets[0], id: 2000, name: 'no_domain_asset', effective_data_domain_id: null })
  const state = { requests: [], fail: false, hierarchyFail: false, empty: false }
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url()),
      path = url.pathname.replace('/api/public/', '/api/')
    const json = (body) => route.fulfill({ json: body })
    if (path === '/api/domains')
      return state.hierarchyFail
        ? route.fulfill({ status: 503, json: { detail: 'Hierarchy unavailable' } })
        : json(domains)
    if (/^\/api\/domains\/\d+$/.test(path))
      return json(domains.find((domain) => domain.id === Number(path.split('/').pop())))
    if (/^\/api\/domains\/\d+\/stewards$/.test(path))
      return json({
        domain_owner: { id: 1, display_name: 'Domain Owner', email: 'owner@example.test' },
        assignments: [],
        permissions: { can_manage_stewards: false },
      })
    if (path === '/api/glossaries') return json([])
    if (path === '/api/assets/source-types')
      return json([{ code: 'unity_catalog', name: 'Unity Catalog (REST)' }])
    if (path === '/api/asset-types')
      return json({
        items: [
          { id: 5, code: 'table', name: 'Table', asset_count: 15 },
          { id: 7, code: 'column', name: 'Column', asset_count: 14 },
        ],
        total: 2,
      })
    if (path === '/api/classifications/effective/batch')
      return json(
        route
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
    if (path === '/api/data-quality/overview') {
      state.requests.push(url)
      if (state.fail)
        return route.fulfill({ status: 503, json: { detail: 'Inventory unavailable' } })
      const ids = url.searchParams.getAll('data_domain_ids').map(Number)
      const unassigned = url.searchParams.get('include_unassigned_domains') === 'true'
      const items = state.empty
        ? []
        : assets.filter(
            (asset) =>
              ((!ids.length && !unassigned) ||
                ids.includes(asset.effective_data_domain_id) ||
                (unassigned && asset.effective_data_domain_id === null)) &&
              (!url.searchParams.has('asset_type_id') ||
                asset.asset_type_id === Number(url.searchParams.get('asset_type_id'))) &&
              (!url.searchParams.get('search') ||
                asset.name.includes(url.searchParams.get('search'))),
          )
      const offset = Number(url.searchParams.get('offset') ?? 0)
      return json({
        items: items.slice(offset, offset + 25).map((asset) => ({
          asset_record: asset,
          asset: { id: asset.id, name: asset.name },
          score: null,
          rag_status: 'unknown',
          coverage: '0.00',
          total_checks: 0,
        })),
        total: items.length,
        offset,
        limit: 25,
        summary: {
          total_assets: items.length,
          green_assets: 0,
          amber_assets: 0,
          red_assets: 0,
          unknown_assets: items.length,
          average_score: null,
          average_coverage: null,
        },
      })
    }
    return route.fallback()
  })
  return { state, unexpected }
}

test('Data Assets tab reuses the catalogue within its Domain and all subdomains', async ({
  page,
}, testInfo) => {
  // Controls, pagination and reload retain fixed membership without rendering another page hero.
  const { state, unexpected } = await domainAssets(page)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.goto('/#domains/10?tab=stewards')
  await expect(page.getByRole('tab', { name: 'Data Assets', exact: true })).toBeVisible()
  expect(state.requests).toHaveLength(0)
  await page.getByRole('tab', { name: 'Data Assets', exact: true }).click()
  await expect(page).toHaveURL(/#domains\/10\?tab=data-assets$/)
  const panel = page.locator('#domain-panel-data-assets')
  await expect(panel.locator('tbody tr')).toHaveCount(25)
  await expect(panel).toContainText('00_parent_asset')
  await expect(panel).toContainText('01_child_asset')
  await expect(panel).toContainText('02_grandchild_asset')
  await expect(panel).not.toContainText('unrelated_sentinel')
  await expect(page.locator('.entity-hero--bleed')).toHaveCount(1)
  await expect(page.locator('h1')).toHaveText('International')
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
      const trigger = panel.locator('.marketplace-filter-panel__trigger')
      if (width <= 900 && (await trigger.getAttribute('aria-expanded')) !== 'true')
        await trigger.click()
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth > innerWidth))
        .toBe(false)
      const aligned = await panel.evaluate((element) => {
        const inventory = element
          .querySelector('.marketplace-detail-layout')
          .getBoundingClientRect()
        const host = element.getBoundingClientRect()
        return (
          Math.abs(inventory.left - host.left) < 1 && Math.abs(inventory.right - host.right) < 1
        )
      })
      expect(aligned).toBe(true)
      await page.screenshot({
        path: testInfo.outputPath(`domain-assets-${width}-${theme}.png`),
        fullPage: true,
      })
    }
  }
  await panel.getByRole('button', { name: 'Next', exact: true }).click()
  await expect(panel.locator('tbody tr')).toHaveCount(3)
  await panel.getByRole('button', { name: 'Previous', exact: true }).click()
  await expect(panel.locator('tbody tr')).toHaveCount(25)
  await panel.getByRole('radio', { name: 'Table', exact: true }).check()
  await expect(panel.locator('tbody tr')).toHaveCount(14)
  await panel.getByRole('button', { name: 'Clear all', exact: true }).click()
  await expect(panel.locator('tbody tr')).toHaveCount(25)
  await panel
    .getByRole('searchbox', { name: 'Search data assets', exact: true })
    .fill('parent_asset')
  await expect(panel.locator('tbody tr')).toHaveCount(1)
  await panel.getByRole('searchbox', { name: 'Search data assets', exact: true }).fill('')
  await expect(panel.locator('tbody tr')).toHaveCount(25)
  await page.reload()
  await expect(page.getByRole('tab', { name: 'Data Assets', exact: true })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  await expect(panel.locator('tbody tr')).toHaveCount(25)
  expect(
    state.requests.every(
      (url) =>
        url.searchParams
          .getAll('data_domain_ids')
          .map(Number)
          .sort((a, b) => a - b)
          .join() === '10,11,12',
    ),
  ).toBe(true)
  expect(errors).toEqual([])
  expect(unexpected).toEqual([])
})

test('Domain Asset failures retry without exposing an unscoped inventory', async ({ page }) => {
  // Hierarchy and inventory errors stay local and recover to the same fixed scope.
  const { state, unexpected } = await domainAssets(page)
  state.hierarchyFail = true
  await page.goto('/#domains/10?tab=data-assets')
  const panel = page.locator('#domain-panel-data-assets')
  await expect(panel.getByRole('alert')).toBeVisible()
  expect(state.requests).toHaveLength(0)
  state.hierarchyFail = false
  state.fail = true
  await panel.getByRole('button', { name: 'Retry domain hierarchy' }).click()
  await expect(panel.getByRole('alert')).toContainText(
    'Data assets for this domain could not be loaded',
  )
  state.fail = false
  state.empty = true
  await panel.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(panel).toContainText('No data assets match these filters.')
  state.empty = false
  await page.reload()
  await expect(panel.locator('tbody tr')).toHaveCount(25)
  expect(state.requests.every((url) => url.searchParams.has('data_domain_ids'))).toBe(true)
  expect(unexpected).toEqual([])
})

test('Asset browsing reuses Domain filtering including No data domain and mixed selection', async ({
  page,
}, testInfo) => {
  // The same tree design supports assigned Domains, unassigned Assets, URL restoration and recovery.
  const { state, unexpected } = await domainAssets(page)
  await page.goto('/#assets')
  await expect(page.locator('.assets-browse__table tbody tr')).toHaveCount(25)
  await page.locator('#assets-domain-filter-trigger').click()
  await page.locator('#assets-domain-filter-option-unassigned').check()
  await expect(page.locator('.assets-browse__table tbody tr')).toHaveCount(1)
  await expect(page.locator('.assets-browse__table')).toContainText('no_domain_asset')
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const [width, height] of [
      [1440, 900],
      [1920, 1080],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      const filters = page.locator('.marketplace-filter-panel__trigger')
      if (width <= 900 && (await filters.getAttribute('aria-expanded')) !== 'true')
        await filters.click()
      const picker = page.locator('#assets-domain-filter-trigger')
      if ((await picker.getAttribute('aria-expanded')) !== 'true') await picker.click()
      await expect(page.locator('#assets-domain-filter-option-unassigned')).toBeChecked()
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth > innerWidth))
        .toBe(false)
      await page.screenshot({
        path: testInfo.outputPath(`domain-picker-${width}-${theme}.png`),
        fullPage: true,
      })
    }
  }
  await page.locator('#assets-domain-filter-option-10').check()
  await expect(page.locator('.assets-browse__table tbody tr')).toHaveCount(2)
  const mixed = state.requests[state.requests.length - 1]
  expect(mixed.searchParams.getAll('data_domain_ids')).toEqual(['10'])
  expect(mixed.searchParams.get('include_unassigned_domains')).toBe('true')
  await page.keyboard.press('Escape')
  await expect(page.locator('#assets-domain-filter-trigger')).toBeFocused()
  await page.getByRole('button', { name: 'Clear all', exact: true }).click()
  await expect(page.locator('.assets-browse__table tbody tr')).toHaveCount(25)
  await page.locator('#assets-domain-filter-trigger').click()
  await page.locator('#assets-domain-filter-option-unassigned').check()
  await expect(page.locator('.assets-browse__table tbody tr')).toHaveCount(1)
  await page.keyboard.press('Escape')
  state.fail = true
  await page.locator('input[name="asset-status"][value="active"]').check()
  await expect(page.getByRole('alert')).toContainText('selected domains')
  state.fail = false
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(page.locator('.assets-browse__table tbody tr')).toHaveCount(1)
  await page.reload()
  await expect(page.locator('.assets-browse__table tbody tr')).toHaveCount(1)
  expect(
    state.requests[state.requests.length - 1].searchParams.get('include_unassigned_domains'),
  ).toBe('true')
  expect(unexpected).toEqual([])
})

test('Domain Asset pickers show only subdomains and disappear for leaf Domains', async ({
  page,
}, testInfo) => {
  // Selecting a subdomain narrows the owning branch; clearing restores it and leaf views omit the picker.
  const { state, unexpected } = await domainAssets(page)
  await page.goto('/#domains/10?tab=data-assets')
  const panel = page.locator('#domain-panel-data-assets')
  await expect(panel.locator('tbody tr')).toHaveCount(25)
  await page.locator('#assets-domain-filter-trigger').click()
  await expect(page.locator('#assets-domain-filter-option-10')).toHaveCount(0)
  await expect(page.locator('#assets-domain-filter-option-20')).toHaveCount(0)
  await expect(page.locator('#assets-domain-filter-option-unassigned')).toHaveCount(0)
  await expect(page.locator('.filter-tree__notice')).toHaveCount(0)
  await page.locator('#assets-domain-filter-option-11').check()
  await expect(panel.locator('tbody tr')).toHaveCount(1)
  await expect(panel.locator('tbody')).toContainText('01_child_asset')
  expect(state.requests[state.requests.length - 1].searchParams.getAll('data_domain_ids')).toEqual([
    '11',
  ])
  await page.screenshot({ path: testInfo.outputPath('subdomain-picker.png'), fullPage: true })
  await page.keyboard.press('Escape')
  await panel.getByRole('button', { name: 'Clear all', exact: true }).click()
  await expect(panel.locator('tbody tr')).toHaveCount(25)
  await page.goto('/#domains/12?tab=data-assets')
  await expect(panel.locator('tbody tr')).toHaveCount(25)
  await expect(page.locator('#assets-domain-filter-trigger')).toHaveCount(0)
  expect(state.requests[state.requests.length - 1].searchParams.getAll('data_domain_ids')).toEqual([
    '12',
  ])
  expect(state.requests.every((url) => !url.searchParams.has('include_unassigned_domains'))).toBe(
    true,
  )
  await page.screenshot({ path: testInfo.outputPath('leaf-domain-no-picker.png'), fullPage: true })
  expect(unexpected).toEqual([])
})

test('reviews Table governance and blocks incompatible links before submitting', async ({
  page,
}, testInfo) => {
  // Exercise the real scoped tab and dialog with controlled handover responses.
  const { state } = await domainAssets(page)
  const base = '**/api/domains/10/data-assets/1000/domain-move'
  let blocked = true
  const confirmations = []
  await page.route(`${base}/preview`, async (route) => {
    expect(route.request().postDataJSON()).toEqual({ destination_id: 11 })
    await route.fulfill({
      json: {
        current_path: 'International',
        destination_path: 'International / Belgium',
        column_count: 2,
        blockers: blocked
          ? [
              { kind: 'product', id: 1, name: 'Customer Product' },
              { kind: 'term', id: 2, name: 'Customer Identifier' },
            ]
          : [],
        token: blocked ? null : 'a'.repeat(64),
      },
    })
  })
  await page.route(`${base}/confirm`, async (route) => {
    confirmations.push(route.request().postDataJSON())
    await route.fulfill({ status: 204 })
  })
  await page.goto('/#domains/10?tab=data-assets')
  const actions = page.getByRole('button', { name: 'Actions for 00_parent_asset' })
  const dialog = page.getByRole('dialog', { name: 'Move to subdomain', exact: true })
  const confirm = dialog.getByRole('button', { name: 'Move to subdomain', exact: true })
  async function openReview() {
    await actions.scrollIntoViewIfNeeded()
    await actions.click()
    await page.getByRole('menuitem', { name: 'Move to subdomain' }).click()
    await expect(confirm).toBeDisabled()
    await dialog.getByRole('combobox', { name: 'Destination subdomain' }).click()
    await dialog.getByRole('radio', { name: 'Belgium', exact: true }).click()
    await expect(dialog.getByText('1 table and 2 columns')).toBeVisible()
  }
  await openReview()
  await expect(dialog.getByRole('link', { name: 'Customer Product' })).toBeVisible()
  await expect(dialog.getByRole('link', { name: 'Customer Identifier' })).toBeVisible()
  await expect(confirm).toBeDisabled()
  await page.screenshot({ path: testInfo.outputPath('handover-blocked-desktop.png') })
  await page.keyboard.press('Escape')
  await expect(actions).toBeFocused()
  blocked = false
  await page.setViewportSize({ width: 390, height: 844 })
  await page.emulateMedia({ colorScheme: 'dark', reducedMotion: 'reduce' })
  await openReview()
  await expect(dialog.getByText('International / Belgium will govern these assets.')).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('handover-ready-mobile-dark.png') })
  const requestsBeforeMove = state.requests.length
  await confirm.click()
  await expect(dialog).toHaveCount(0)
  await expect(page.getByText('Assets moved to International / Belgium.')).toBeVisible()
  await expect.poll(() => state.requests.length).toBeGreaterThan(requestsBeforeMove)
  expect(confirmations).toEqual([{ destination_id: 11, token: 'a'.repeat(64) }])
})

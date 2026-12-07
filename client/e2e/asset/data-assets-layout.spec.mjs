import { readFile } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import brandingDefaults from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

const responses = JSON.parse(
  await readFile(new URL('../fixtures/page-header-responses.json', import.meta.url), 'utf8'),
)
const statuses = ['missing', 'active', 'deprecated', 'archived']
const qualityStatuses = ['green', 'amber', 'red', 'unknown']
const qualityRequests = []

test('asset status badges stay inside their columns without overlapping dates', async ({
  page,
}, testInfo) => {
  // Replay signed-in catalogue reads without changing source records or requiring a database.
  const unexpected = []
  let navigatingToAsset = false
  await page.route('**/api/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    if (navigatingToAsset)
      return route.fulfill({ status: 404, json: { detail: 'Details are outside this fixture' } })
    // Branding is a normal bootstrap read and remains isolated from the live installation.
    if (url.pathname === '/api/branding/public')
      return route.fulfill({ json: { ...brandingDefaults, revision: 1 } })
    if (url.pathname === '/api/config/public')
      return route.fulfill({
        json: { access_mode: 'public', authentication_enabled: true, registration_enabled: true },
      })
    if (url.pathname === '/api/auth/session')
      return route.fulfill({
        json: {
          id: 1,
          username: 'quality-reviewer',
          firstname: 'Quality',
          lastname: 'Reviewer',
          email: 'quality-reviewer@example.test',
          role: 'admin',
          is_disabled: false,
          roles_and_responsibilities: [],
        },
      })
    if (url.pathname === '/api/data-products/ownership-tasks/me/summary')
      return route.fulfill({ json: { open: 0, completed: 0 } })
    if (url.pathname === '/api/data-use-contracts/reviews/me/summary')
      return route.fulfill({
        json: { pending: 0, approved: 0, rejected: 0, completed_by_me: 0 },
      })
    // The Source type filter is a separate catalogue read from Asset type choices.
    if (url.pathname === '/api/assets/source-types')
      return route.fulfill({
        json: [
          { code: 'mongodb', name: 'MongoDB' },
          { code: 'unity_catalog', name: 'Unity Catalog (REST)' },
        ],
      })
    if (url.pathname === '/api/asset-types')
      return route.fulfill({
        json: {
          items: [
            { id: 4, code: 'table', name: 'Table', asset_count: 4 },
            { id: 5, code: 'view', name: 'View', asset_count: 0 },
            { id: 6, code: 'column', name: 'Column', asset_count: 12 },
          ],
          total: 3,
        },
      })
    if (url.pathname === '/api/data-quality/overview') {
      qualityRequests.push(url)
      return route.fulfill({
        json: {
          items: statuses.map((status, index) => {
            const asset = {
              id: index + 1,
              asset_type_id: 4,
              name: `customer_${status}`,
              display_name: `Customer ${status}`,
              description: 'Customer records used for reporting and trusted analytics.',
              origin: 'discovered',
              source_system_id: 3,
              external_id: `table-${index + 1}`,
              external_qualified_name: `warehouse.customer_analytics.customer_${status}`,
              external_url: null,
              metadata_json: null,
              status,
              created_at: '2026-10-01T12:00:00Z',
              updated_at: '2026-10-26T12:00:00Z',
              first_discovered_at: null,
              last_seen_at: null,
              metadata_updated_at: null,
            }
            return {
              asset: {
                id: asset.id,
                name: asset.display_name,
                asset_type_id: 4,
                asset_type_name: 'Table',
                source_system_id: 3,
                source_system_name: 'Warehouse',
                data_domain_id: null,
                data_domain_name: null,
              },
              asset_record: asset,
              score: index === 3 ? null : `${96 - index * 10}.00`,
              rag_status: qualityStatuses[index],
              coverage: index === 3 ? null : '100.00',
              assessed_at: index === 3 ? null : '2026-10-26T12:00:00',
              total_checks: index === 3 ? 0 : 4,
              passed_checks: index === 3 ? 0 : 3,
              warned_checks: 0,
              failed_checks: index === 3 ? 0 : 1,
              error_checks: 0,
              last_execution_at: index === 3 ? null : '2026-10-26T12:00:00',
            }
          }),
          total: 4,
          offset: 0,
          limit: 25,
          summary: {
            total_assets: 4,
            green_assets: 1,
            amber_assets: 1,
            red_assets: 1,
            unknown_assets: 1,
            average_score: '80.67',
            average_coverage: '100.00',
          },
        },
      })
    }
    if (url.pathname === '/api/classifications/effective/batch')
      return route.fulfill({
        json: statuses.map((_, index) => ({
          target_type: 'DATA_ASSET',
          target_id: index + 1,
          effective_classification: { code: 'HIGHLY_CONFIDENTIAL', rank: 4 },
          is_inherited: false,
          inherited_from: [],
        })),
      })
    const body = request.method() === 'POST' ? ` ${request.postData()}` : ''
    const key = `${request.method()} ${url.pathname}${url.search}${body}`
    const response = responses[key]
    if (!response) {
      unexpected.push(key)
      return route.fulfill({ status: 501, json: { detail: 'Missing layout fixture' } })
    }
    return route.fulfill({ status: response.status, json: response.body })
  })

  for (const theme of ['light', 'dark']) {
    for (const width of [1920, 1440, 1280, 1024, 768, 390]) {
      await page.setViewportSize({ width, height: 900 })
      await page.emulateMedia({ colorScheme: theme })
      await page.goto(`/?asset-layout=${width}-${theme}#assets`)
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await expect(page.locator('.assets-browse__table tbody tr')).toHaveCount(4)
      await expect(page.locator('.assets-browse__table [data-classification]')).toHaveCount(4)
      await page.evaluate(() => document.fonts.ready)

      // The Source type list mirrors asset-backed API choices, never the full connector registry.
      const toggle = page.locator('.assets-browse__filters .marketplace-filter-panel__trigger')
      // Search stays beside the filters, including while the narrow-screen choices are collapsed.
      const panel = page.locator('.assets-browse__filters')
      const search = panel.getByRole('searchbox', { name: 'Search data assets' })
      await expect(page.locator('.assets-browse__hero input[type="search"]')).toHaveCount(0)
      await expect(search).toBeVisible()
      if (width <= 900) await expect(toggle).toHaveAttribute('aria-expanded', 'false')
      await search.fill('beneficiary')
      await expect
        .poll(() => qualityRequests.at(-1)?.searchParams.get('search'))
        .toBe('beneficiary')
      if (width <= 900) await toggle.click()
      // Empty types remain part of metadata configuration but do not clutter Asset discovery.
      await expect(page.locator('input[name="asset-type"] + span')).toHaveText(['Table', 'Column'])
      await expect(page.locator('input[name="asset-type"][value="5"]')).toHaveCount(0)
      await page.locator('input[name="asset-type"][value="6"]').check()
      await expect.poll(() => qualityRequests.at(-1)?.searchParams.get('asset_type_id')).toBe('6')
      await page.locator('.marketplace-filter-panel__clear').click()
      await expect.poll(() => qualityRequests.at(-1)?.searchParams.has('asset_type_id')).toBe(false)
      await expect(search).toHaveValue('beneficiary')
      await expect
        .poll(() => qualityRequests.at(-1)?.searchParams.get('search'))
        .toBe('beneficiary')
      await expect(page.locator('input[name="asset-source-type"] + span')).toHaveText([
        'All source system types',
        'MongoDB',
        'Unity Catalog (REST)',
      ])
      await expect(page.getByRole('radio', { name: 'Oracle', exact: true })).toHaveCount(0)
      const source = page.locator('input[name="asset-source-type"][value="mongodb"]')
      await source.check()
      await expect
        .poll(() => qualityRequests.at(-1)?.searchParams.getAll('source_types'))
        .toEqual(['mongodb'])
      await source.focus()
      await page.screenshot({
        path: testInfo.outputPath(`source-types-${width}-${theme}.png`),
        fullPage: true,
      })
      await page.locator('input[name="asset-source-type"][value=""]').check()
      await expect.poll(() => qualityRequests.at(-1)?.searchParams.has('source_types')).toBe(false)
      if (width <= 900) await toggle.click()

      // Check real badge bounds, not only table bounds: nowrap content used to escape its cell.
      const geometry = await page.locator('.assets-browse__table tbody tr').evaluateAll((rows) =>
        rows.map((row) => {
          const cells = row.querySelectorAll('td')
          const classification = cells[3].querySelector('[data-classification]')
          const quality = cells[4].querySelector('.assets-browse__quality-badge')
          const badge = cells[5].querySelector('.marketplace-status-badge')
          const date = cells[6]
          return {
            classificationRight: classification.getBoundingClientRect().right,
            classificationCellRight: cells[3].getBoundingClientRect().right,
            qualityRight: quality.getBoundingClientRect().right,
            qualityCellRight: cells[4].getBoundingClientRect().right,
            badgeLeft: badge.getBoundingClientRect().left,
            badgeRight: badge.getBoundingClientRect().right,
            statusCellLeft: cells[5].getBoundingClientRect().left,
            statusCellRight: cells[5].getBoundingClientRect().right,
            dateLeft: date.getBoundingClientRect().left,
          }
        }),
      )
      for (const row of geometry) {
        expect(row.classificationRight).toBeLessThanOrEqual(row.classificationCellRight)
        expect(row.qualityRight).toBeLessThanOrEqual(row.qualityCellRight)
        expect(row.badgeLeft).toBeGreaterThanOrEqual(row.statusCellLeft)
        expect(row.badgeRight).toBeLessThanOrEqual(row.statusCellRight)
        expect(row.badgeRight).toBeLessThan(row.dateLeft)
      }
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      // Small screens keep the complete status and date reachable inside the table's own scroller.
      await page.locator('.assets-browse__table-wrap').evaluate((element) => {
        element.scrollLeft = element.scrollWidth
      })
      const lastCellFitsScroller = await page
        .locator('.assets-browse__table-wrap')
        .evaluate((element) => {
          const lastCell = element.querySelector('tbody tr:first-child td:last-child')
          if (!lastCell) return false
          const cellBounds = lastCell.getBoundingClientRect()
          const scrollerBounds = element.getBoundingClientRect()
          return cellBounds.left >= scrollerBounds.left && cellBounds.right <= scrollerBounds.right
        })
      expect(lastCellFitsScroller).toBe(true)
      await page.locator('.assets-browse__table-wrap').evaluate((element) => {
        element.scrollLeft = 0
      })
      await page.evaluate(() => {
        if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
      })
      await page.locator('.skip-link').evaluate((element) => element.blur())
      if (process.env.E2E_ARTIFACT_DIR)
        await page.screenshot({
          path: `${process.env.E2E_ARTIFACT_DIR}/assets-${width}-${theme}.png`,
          fullPage: true,
        })
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.emulateMedia({ colorScheme: 'light' })
  await page.goto('/?asset-quality-interactions#assets')
  await expect(page.locator('.assets-browse__quality-badge.is-green')).toContainText('96%')
  await expect(page.locator('.assets-browse__quality-badge.is-unknown')).toContainText(
    'Not assessed',
  )
  await page.getByRole('button', { name: /^Quality/ }).click()
  await expect
    .poll(() =>
      qualityRequests.some(
        (url) =>
          url.searchParams.get('sort_by') === 'score' &&
          url.searchParams.get('sort_direction') === 'desc',
      ),
    )
    .toBe(true)
  await page.locator('input[name="asset-quality"][value="red"]').check()
  await expect
    .poll(() => qualityRequests.some((url) => url.searchParams.get('rag_status') === 'red'))
    .toBe(true)
  await expect(page.locator('.assets-browse__quality-summary')).toContainText('Healthy')
  navigatingToAsset = true
  await page.locator('a[href="#assets/3?tab=data-quality"].assets-browse__quality-badge').click()
  await expect(page).toHaveURL(/#assets\/3\?tab=data-quality$/)
  navigatingToAsset = false
  if (process.env.E2E_ARTIFACT_DIR) {
    await page.goto('/?asset-quality-screenshot#assets')
    await expect(page.locator('.assets-browse__quality-badge')).toHaveCount(4)
    await page.evaluate(() => document.fonts.ready)
    await page.evaluate(() => {
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
    })
    await page.locator('.skip-link').evaluate((element) => element.blur())
    await page.screenshot({
      path: `${process.env.E2E_ARTIFACT_DIR}/data-assets-quality-after.png`,
      fullPage: true,
    })
  }
  expect(unexpected).toEqual([])
})

import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import brandingDefaults from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

const assets = [
  {
    id: 21,
    name: 'Customer master',
    rag: 'green',
    score: '98.00',
    coverage: '100.00',
    checks: 3,
    evaluated: 3,
  },
  {
    id: 22,
    name: 'Customer contacts',
    rag: 'amber',
    score: '86.00',
    coverage: '50.00',
    checks: 4,
    evaluated: 2,
  },
  {
    id: 23,
    name: 'Customer preferences',
    rag: 'red',
    score: '64.00',
    coverage: '75.00',
    checks: 4,
    evaluated: 3,
  },
  {
    id: 24,
    name: 'Customer history',
    rag: 'unknown',
    score: null,
    coverage: null,
    checks: 0,
    evaluated: 0,
  },
]
for (const anonymous of [false, true]) {
  test(`Data Quality overview is available ${anonymous ? 'without signing in' : 'when signed in'}`, async ({
    page,
  }, testInfo) => {
    const qualityRequests = []
    const unexpected = []
    const readPaths = []
    await page.route('**/api/**', async (route) => {
      const request = route.request()
      const url = new URL(request.url())
      const path = url.pathname.replace(/^\/api\/public\//, '/api/')
      if (url.pathname === '/api/branding/public')
        return route.fulfill({ json: { ...brandingDefaults, revision: 1 } })
      if (url.pathname === '/api/config/public')
        return route.fulfill({
          json: { access_mode: 'public', authentication_enabled: true, registration_enabled: true },
        })
      if (request.method() === 'GET' && url.pathname === '/api/auth/providers')
        return route.fulfill({ json: { local: true, microsoft: false, google: false } })
      if (url.pathname === '/api/auth/session')
        return route.fulfill({
          json: anonymous
            ? null
            : {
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
      if (url.pathname.endsWith('/ownership-tasks/me/summary'))
        return route.fulfill({ json: { open: 0, completed: 0 } })
      if (url.pathname.endsWith('/reviews/me/summary'))
        return route.fulfill({ json: { pending: 0, approved: 0, rejected: 0, completed_by_me: 0 } })
      if (url.pathname === '/api/agent/readiness')
        return route.fulfill({ json: { ready: false, reason: 'not_configured' } })
      readPaths.push(url.pathname)
      if (path === '/api/asset-types')
        return route.fulfill({
          json: { items: [{ id: 3, code: 'table', name: 'Table', asset_count: 4 }], total: 1 },
        })
      if (path === '/api/domains')
        return route.fulfill({
          json: [
            { id: 8, name: 'Customer', description: '', parent_domain_id: 7 },
            { id: 7, name: 'Commercial', description: '', parent_domain_id: null },
            { id: 9, name: 'Retail', description: '', parent_domain_id: 8 },
          ],
        })
      if (path === '/api/source-systems' || path === '/api/application-domain-explorer/sources') {
        // A short final page must remain reachable through both catalogue projections.
        const offset = Number(url.searchParams.get('offset'))
        const items = Array.from({ length: Math.min(100, 101 - offset) }, (_, i) => ({
          id: offset + i + 1,
          name: offset + i === 3 ? 'Warehouse' : 'Source ' + (offset + i + 1),
        }))
        return route.fulfill({ json: { items, total: 101 } })
      }
      if (path === '/api/data-quality/overview') {
        qualityRequests.push(url)
        const filter = url.searchParams.get('rag_status')
        const monitoredOnly = url.searchParams.get('monitored_only') === 'true'
        const query = url.searchParams.get('search')?.toLowerCase()
        const filtered = assets.filter(
          (asset) =>
            (!filter || asset.rag === filter) &&
            (!monitoredOnly || asset.checks > 0) &&
            (!query ||
              `${asset.name} ${asset.name === 'Customer contacts' ? 'contact integrity check' : ''}`
                .toLowerCase()
                .includes(query)),
        )
        return route.fulfill({
          json: {
            items: filtered.map((entry) => {
              const asset = {
                id: entry.id,
                asset_type_id: 3,
                name: entry.name.toLowerCase().replaceAll(' ', '_'),
                display_name: entry.name,
                description: null,
                status: 'active',
                origin: 'discovered',
                source_system_id: 4,
                external_id: `asset-${entry.id}`,
                external_qualified_name: `warehouse.customer.${entry.name.toLowerCase().replaceAll(' ', '_')}`,
                external_url: null,
                metadata_json: null,
                created_at: '2026-10-01T12:00:00Z',
                updated_at: '2026-10-27T12:00:00Z',
                first_discovered_at: null,
                last_seen_at: null,
                metadata_updated_at: null,
              }
              return {
                asset: {
                  id: entry.id,
                  name: entry.name,
                  asset_type_id: 3,
                  asset_type_name: 'Table',
                  source_system_id: 4,
                  source_system_name: 'Warehouse',
                  data_domain_id: 8,
                  data_domain_name: 'Customer',
                },
                asset_record: asset,
                score: entry.score,
                rag_status: entry.rag,
                coverage: entry.coverage,
                assessed_at: entry.score === null ? null : '2026-10-27T12:00:00',
                total_checks: entry.checks,
                active_checks: entry.checks,
                evaluated_checks: entry.evaluated,
                passed_checks: entry.evaluated,
                warned_checks: 0,
                failed_checks: entry.rag === 'red' ? 1 : 0,
                error_checks: 0,
                last_execution_at: entry.score === null ? null : '2026-10-27T12:00:00',
              }
            }),
            total: filtered.length,
            offset: Number(url.searchParams.get('offset') ?? 0),
            limit: 25,
            summary: {
              total_assets: 4,
              monitored_assets: 3,
              assessed_assets: 3,
              unassessed_assets: 1,
              total_active_checks: 11,
              green_assets: 1,
              amber_assets: 1,
              red_assets: 1,
              unknown_assets: 1,
              average_score: '82.67',
              average_coverage: '75.00',
            },
          },
        })
      }
      if (path === '/api/data-quality/trend')
        return route.fulfill({
          json: {
            points: [
              {
                date: '2026-10-01',
                average_score: '80.00',
                assessed_assets: 2,
                total_assets: 4,
                coverage: '50.00',
              },
              {
                date: '2026-10-27',
                average_score: '82.67',
                assessed_assets: 3,
                total_assets: 4,
                coverage: '75.00',
              },
            ],
          },
        })
      unexpected.push(`${request.method()} ${url.pathname}${url.search}`)
      return route.fulfill({ status: 501, json: { detail: 'Missing Data Quality page fixture' } })
    })

    for (const [width, theme] of [
      [1440, 'light'],
      [1920, 'light'],
      [768, 'light'],
      [390, 'light'],
      [1440, 'dark'],
      [1920, 'dark'],
      [768, 'dark'],
      [390, 'dark'],
    ]) {
      await page.setViewportSize({ width, height: 900 })
      await page.emulateMedia({ colorScheme: theme })
      await page.goto('/#data-quality')
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await expect(
        page.getByRole('heading', { name: 'Data quality at your organization' }),
      ).toBeVisible()
      if (width === 1440) {
        // Keep the desktop filter controls spaced in the overview sidebar.
        const filters = page.locator('.data-quality__filters .marketplace-filter-panel__body')
        await expect(filters).toHaveCSS('display', 'grid')
      }
      await expect(page.getByText('Trusted data. Better decisions.')).toBeVisible()
      await expect(page.locator('.data-quality__table tbody tr')).toHaveCount(4)
      await expect(page.locator('.data-quality__metrics')).toContainText('Assets monitored')
      await expect(page.locator('.data-quality__metrics')).toContainText('1 not assessed')
      await expect(page.locator('.data-quality__sparkline')).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await expect(page.locator('.authentication-prompt')).toHaveCount(0)
      // Nested Domains remain grouped while each choice sends one exact scope to the API.
      const filterToggle = page.locator('.data-quality__filters .marketplace-filter-panel__trigger')
      if (width <= 900) await filterToggle.click()
      const domain = page.locator('#quality-domain-filter-trigger')
      await expect(domain).toHaveText('All domains')
      // Native and custom choices share one readable filter-control scale.
      for (const control of [domain, page.locator('#quality-status-filter')]) {
        await expect(control).toHaveCSS('font-size', '15px')
        await expect(control).toHaveCSS('font-weight', '400')
        expect((await control.boundingBox()).height).toBe(46)
      }
      await expect(page.locator('label[for="quality-domain-filter-trigger"]')).toHaveCSS(
        'color',
        await page
          .locator('label[for="quality-status-filter"]')
          .evaluate((node) => getComputedStyle(node).color),
      )
      await domain.focus()
      await page.keyboard.press('ArrowDown')
      const domainPanel = page.locator('#quality-domain-filter-panel')
      const domainSearch = page.locator('#quality-domain-filter-search')
      await expect(domainSearch).toBeFocused()
      await expect(
        domainPanel.getByRole('checkbox', { name: 'Customer', exact: true }),
      ).toHaveCount(0)
      await domainPanel.getByRole('button', { name: 'Expand Commercial', exact: true }).click()
      await expect(
        domainPanel.getByRole('checkbox', { name: 'Customer', exact: true }),
      ).toBeVisible()
      await domainSearch.fill('Retail')
      await expect(
        domainPanel.getByRole('checkbox', { name: 'Commercial', exact: true }),
      ).toBeVisible()
      await domainPanel.getByRole('checkbox', { name: 'Retail', exact: true }).click()
      await expect(domain).toHaveText('Selected domains · 1')
      await expect.poll(() => qualityRequests.at(-1)?.searchParams.get('data_domain_id')).toBe('9')
      await page.keyboard.press('Escape')
      await domain.click()
      await domainPanel.getByRole('button', { name: 'Expand Commercial', exact: true }).click()
      await domainPanel.getByRole('button', { name: 'Expand Customer', exact: true }).click()
      await domain.hover()
      await page.screenshot({
        path: testInfo.outputPath(`quality-domain-tree-${width}-${theme}.png`),
        fullPage: true,
      })
      const bounds = await domainPanel.boundingBox()
      expect(bounds.x).toBeGreaterThanOrEqual(0)
      expect(bounds.x + bounds.width).toBeLessThanOrEqual(width)
      expect(bounds.y).toBeGreaterThanOrEqual(0)
      expect(bounds.y + bounds.height).toBeLessThanOrEqual(900)
      await domainSearch.fill('no matching domain')
      await expect(domainPanel.getByRole('status')).toHaveText('No domains found')
      await page.keyboard.press('Escape')
      await expect(domainPanel).not.toBeVisible()
      await expect(domain).toBeFocused()
      await domain.click()
      await domainPanel.getByRole('button', { name: 'All domains', exact: true }).click()
      await page.keyboard.press('Escape')
      await expect(domain).toHaveText('All domains')
      // Native and custom choices share one readable filter-control scale.
      for (const control of [domain, page.locator('#quality-status-filter')]) {
        await expect(control).toHaveCSS('font-size', '15px')
        await expect(control).toHaveCSS('font-weight', '400')
        expect((await control.boundingBox()).height).toBe(46)
      }
      await expect(page.locator('label[for="quality-domain-filter-trigger"]')).toHaveCSS(
        'color',
        await page
          .locator('label[for="quality-status-filter"]')
          .evaluate((node) => getComputedStyle(node).color),
      )
      await expect
        .poll(() => qualityRequests.at(-1)?.searchParams.has('data_domain_id'))
        .toBe(false)
      if (width <= 900) await filterToggle.click()
      const searchInput = page.getByLabel('Search assets or checks', { exact: true })
      await searchInput.focus()
      const focusStyles = await searchInput.evaluate((input) => ({
        innerOutline: getComputedStyle(input).outlineStyle,
        outerOutline: getComputedStyle(input.parentElement).outlineStyle,
        focused: input.parentElement.matches(':focus-within'),
      }))
      expect(focusStyles).toEqual({ innerOutline: 'none', outerOutline: 'solid', focused: true })
      await page.screenshot({ path: testInfo.outputPath(`search-focus-${width}-${theme}.png`) })
      const critical = page.locator('.data-quality__metric--critical')
      await critical.click()
      await expect(page.locator('#quality-status-filter')).toHaveValue('red')
      await expect(critical).toHaveAttribute('aria-pressed', 'true')
      await expect(page.locator('.data-quality__table tbody tr')).toHaveCount(1)
      await critical.focus()
      await page.screenshot({
        path: testInfo.outputPath(`quality-${width}-${theme}.png`),
        fullPage: true,
      })
      await critical.press('Enter')
      await expect(page.locator('#quality-status-filter')).toHaveValue('')
      await expect(page.locator('.data-quality__table tbody tr')).toHaveCount(4)
      if (
        process.env.E2E_ARTIFACT_DIR &&
        ((width === 1440 && theme === 'light') ||
          (width === 390 && theme === 'light') ||
          (width === 1440 && theme === 'dark'))
      ) {
        await mkdir(process.env.E2E_ARTIFACT_DIR, { recursive: true })
        const suffix = width === 390 ? 'mobile' : theme === 'dark' ? 'dark' : 'after'
        await page.screenshot({
          path: `${process.env.E2E_ARTIFACT_DIR}/data-quality-overview-${suffix}.png`,
          fullPage: true,
        })
      }
    }

    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto('/#data-quality')
    const monitored = page.locator('.data-quality__metric').first()
    const monitoringFilter = page.getByRole('checkbox', { name: 'Assets with active checks' })
    await monitored.click()
    await expect(monitoringFilter).toBeChecked()
    await expect(page.locator('.data-quality__table tbody tr')).toHaveCount(3)
    await expect(page).toHaveURL(/monitored=true/)
    await monitored.press('Space')
    await expect(monitoringFilter).not.toBeChecked()
    await expect(page.locator('.data-quality__table tbody tr')).toHaveCount(4)
    await monitoringFilter.check()
    await expect(monitored).toHaveAttribute('aria-pressed', 'true')
    await page.getByRole('button', { name: 'Clear all', exact: true }).click()
    await expect(monitoringFilter).not.toBeChecked()
    await page.getByLabel('Quality status').selectOption('red')
    await expect(page.locator('.data-quality__metric--critical')).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    await expect(page.locator('.data-quality__table tbody tr')).toHaveCount(1)
    await expect(page.locator('.data-quality__table')).toContainText('Customer preferences')
    expect(qualityRequests.some((url) => url.searchParams.get('rag_status') === 'red')).toBe(true)
    // Choose ordering while the current filter still has a visible table header.
    const qualityColumn = page.locator('.data-quality__table th').nth(4)
    await qualityColumn.getByRole('button').click()
    await expect.poll(() => qualityRequests.at(-1)?.searchParams.get('sort_by')).toBe('score')
    const retainedDirection = qualityRequests.at(-1).searchParams.get('sort_direction')
    const retainedSort = await qualityColumn.getAttribute('aria-sort')
    await page.getByLabel('Search assets or checks').fill('contact integrity check')
    await expect
      .poll(() =>
        qualityRequests.some((url) => url.searchParams.get('search') === 'contact integrity check'),
      )
      .toBe(true)
    // Widening sidebar scope must not change the table's chosen sort column or direction.
    await page.getByRole('button', { name: 'Clear all' }).click()
    await expect(page.getByLabel('Search assets or checks')).toHaveValue('contact integrity check')
    await expect(page.locator('.data-quality__table tbody tr')).toHaveCount(1)
    await expect
      .poll(() => qualityRequests.at(-1)?.searchParams.get('search'))
      .toBe('contact integrity check')
    await expect.poll(() => qualityRequests.at(-1)?.searchParams.has('rag_status')).toBe(false)
    await expect(qualityColumn).toHaveAttribute('aria-sort', retainedSort)
    await expect.poll(() => qualityRequests.at(-1)?.searchParams.get('sort_by')).toBe('score')
    await expect
      .poll(() => qualityRequests.at(-1)?.searchParams.get('sort_direction'))
      .toBe(retainedDirection)
    await page.screenshot({ path: testInfo.outputPath('cleared-filters-retained-table.png') })
    // Select the last source without a pointer and check the actual inventory query.
    const source = page.getByRole('combobox', { name: 'Source System', exact: true })
    await source.press('End')
    await expect(source).toHaveValue('101')
    await expect
      .poll(() => qualityRequests.at(-1)?.searchParams.get('source_system_id'))
      .toBe('101')
    // Navigation may promote Data Quality into the configured primary destinations.
    const qualityEntry = page.locator('.navigation-link[href="#data-quality"]:visible')
    await expect(qualityEntry).toBeVisible()
    // Primary navigation uses text labels; entity glyphs belong to overflow entries.
    await expect(qualityEntry).toHaveText('Data quality')
    expect(unexpected).toEqual([])
    if (anonymous) {
      expect(readPaths).toContain('/api/public/data-quality/overview')
      expect(readPaths).toContain('/api/public/application-domain-explorer/sources')
      expect(readPaths).not.toContain('/api/data-quality/overview')
      expect(readPaths).not.toContain('/api/public/source-systems')
    }
  })
}

import { test, expect } from '../fixtures/browser.mjs'
import { sourceOverview } from '../fixtures/sourceOverview.mjs'

const listRoute = '/#admin/technical-metadata/source-systems'

// Each inventory tab reads a different part of the same stored Source System hierarchy.
const rows = {
  database: { id: 21, name: 'analytics', descendant_counts: { schema: 1, table: 1, column: 1 } },
  schema: { id: 22, name: 'reporting' },
  table: { id: 23, name: 'orders', database_name: 'analytics', schema_name: 'reporting' },
  column: { id: 24, name: 'order_id', table_name: 'orders', database_name: 'analytics' },
}

for (const [width, height] of [
  [1440, 960],
  [390, 844],
]) {
  for (const theme of ['light', 'dark']) {
    test(`Guest browses source metadata at ${width}px in ${theme} mode`, async ({ page }, info) => {
      const { state, unexpected } = await sourceOverview(page)
      state.admin = false
      const source = state.source
      const restrictedRequests = []
      page.on('request', (request) => {
        const path = new URL(request.url()).pathname
        if (
          /\/source-systems\/1\/(?:connection|schedule|scan-history|sync-runs|overview|relationship-count)(?:\/|$)/.test(
            path,
          )
        )
          restrictedRequests.push(path)
      })
      await page.setViewportSize({ width, height })
      await page.emulateMedia({ colorScheme: theme })
      await page.route('**/api/source-systems?**', (route) => {
        // A guest has no managed Application Domain scope.
        expect(new URL(route.request().url()).searchParams.get('managed')).toBe('false')
        return route.fulfill({ json: { items: [source], total: 1 } })
      })
      await page.route('**/api/source-systems/filter-options', (route) =>
        route.fulfill({ json: { environments: [], source_types: [] } }),
      )
      await page.route('**/api/source-systems/1/assets?**', (route) => {
        const query = new URL(route.request().url()).searchParams
        const kind = query.get('asset_type_codes')
        const row = rows[kind]
        const items = row
          ? [{ ...row, asset_type_code: kind, status: 'active', attributes: {} }]
          : []
        return route.fulfill({ json: { items, total: items.length } })
      })

      await page.goto(listRoute)
      await expect(page.getByRole('button', { name: 'New source system' })).toHaveCount(0)
      const sourceLink = page.getByRole('link', { name: source.name, exact: true })
      await expect(sourceLink).toBeVisible()
      await page.screenshot({ path: info.outputPath('list.png'), fullPage: true })
      await sourceLink.click()
      await expect(page.getByRole('heading', { name: 'Catalogue composition' })).toBeVisible()
      await expect(page.getByRole('heading', { name: 'About this source' })).toBeVisible()
      await expect(page.getByRole('button', { name: 'Scan metadata' })).toHaveCount(0)
      const sections = page.getByRole('navigation', { name: 'Source system sections' })
      await expect(sections.getByRole('link')).toHaveCount(4)
      await expect(sections.getByRole('link', { name: 'Overview' })).toBeVisible()
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      await page.screenshot({ path: info.outputPath('overview.png'), fullPage: true })

      await sections.getByRole('link', { name: /^Databases/ }).press('Enter')
      await expect(page.getByRole('heading', { name: 'analytics', exact: true })).toBeVisible()
      await page.getByRole('tab', { name: 'Schemas' }).click()
      await expect(page.getByRole('link', { name: 'reporting', exact: true })).toBeVisible()
      await page.screenshot({ path: info.outputPath('schemas.png'), fullPage: true })
      await sections.getByRole('link', { name: /^Tables & views/ }).click()
      await expect(page.getByText('orders', { exact: true })).toBeVisible()
      await page.screenshot({ path: info.outputPath('tables.png'), fullPage: true })
      await sections.getByRole('link', { name: /^Columns/ }).click()
      await expect(page.getByText('order_id', { exact: true })).toBeVisible()
      await page.screenshot({ path: info.outputPath('columns.png'), fullPage: true })

      // A bookmarked column list and browser Back must preserve the selected metadata section.
      await page.goBack()
      await expect(page.getByText('orders', { exact: true })).toBeVisible()
      await page.goto(listRoute + '/1/columns')
      await page.reload()
      await expect(page.getByText('order_id', { exact: true })).toBeVisible()

      for (const tab of ['settings', 'history']) {
        await page.goto(`${listRoute}/1/${tab}`)
        await expect(page.getByRole('heading', { name: 'Access denied' })).toBeVisible()
      }
      expect(restrictedRequests).toEqual([])
      expect(unexpected).toEqual([])
    })
  }
}

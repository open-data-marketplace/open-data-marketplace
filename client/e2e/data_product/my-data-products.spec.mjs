import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

test('personal product shortcut selects ownership across pages, themes and viewports', async ({
  page,
}) => {
  // Isolated catalogue responses exercise the real navigation and filters without changing live data.
  await uxCatalogue(page)
  let fail = false
  let empty = false
  let hold = false
  let release
  const requests = []
  await page.route('**/api/data-products/discovery?**', async (route) => {
    const params = new URL(route.request().url()).searchParams
    requests.push(params)
    if (hold) await new Promise((resolve) => (release = resolve))
    if (fail) return route.fulfill({ status: 503, json: { detail: 'Catalogue unavailable' } })
    const mine = params.get('mine') === 'true'
    const items = Array.from({ length: 26 }, (_, index) => ({
      id: index + 1,
      name:
        index === 25 ? 'Another owner product' : `My product ${String(index + 1).padStart(2, '0')}`,
      definition: 'Governed business data.',
      type: 'subject-oriented',
      status: 'published',
      update_frequency: 'daily',
      data_product_owner_id: index === 25 ? 122 : 61,
      domain_id: 14,
      certification_status: false,
      ownership_acknowledged: true,
      icon: 'database',
      last_updated: '2026-10-24T12:00:00',
      domain_name: 'Information Technology',
      owner_name: index === 25 ? 'Another Owner' : 'Alex Morgan',
      data_quality: {
        score: null,
        rag_status: 'unknown',
        total_assets: 0,
        assessed_assets: 0,
        unassessed_assets: 0,
        asset_coverage: '0.00',
        coverage: '0.00',
        total_checks: 0,
        passed_checks: 0,
        warned_checks: 0,
        failed_checks: 0,
        error_checks: 0,
        last_assessed_at: null,
      },
    })).filter((item) => (!mine || item.data_product_owner_id === 61) && !empty)
    const offset = Number(params.get('offset'))
    return route.fulfill({
      json: {
        items: items.slice(offset, offset + 20),
        total: items.length,
        catalogue_total: 26,
        facets: {
          domains: [{ id: 14, name: 'Information Technology', count: 26 }],
          statuses: { published: 26 },
          types: { 'subject-oriented': 26 },
          certifications: { false: 26 },
        },
        quality_counts: { green: 0, amber: 0, red: 0, unknown: items.length },
      },
    })
  })
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  const output = process.env.E2E_ARTIFACT_DIR ?? 'test-results/my-data-products'
  await mkdir(output, { recursive: true })
  for (const [width, height] of [
    [1440, 900],
    [1920, 1080],
    [768, 1024],
    [390, 844],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height })
      await page.goto('/#products?status=design&page=3')
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
      await page.locator('.profile-menu summary').click()
      const shortcut = page.getByRole('link', { name: 'My data products', exact: true })
      await expect(shortcut).toBeVisible()
      await shortcut.focus()
      await page.screenshot({ path: `${output}/${width}-${theme}-menu.png` })
      await shortcut.press('Enter')
      await expect(page).toHaveURL(/#products\?mine=true$/)
      await expect(page.getByRole('heading', { name: 'Data products', exact: true })).toBeVisible()
      const ownership = page.locator('#data-products-ownership-trigger')
      await expect(ownership).toHaveText('Ownership · 1')
      await expect(page.locator('tbody tr')).toHaveCount(20)
      await page.locator('.marketplace-filter-bar__additional summary').click()
      await expect(ownership).toBeVisible()
      if (width === 1440 && theme === 'light')
        await page.screenshot({ path: `${output}/products-overview-quality-after.png` })
      expect(requests.at(-1).get('mine')).toBe('true')
      expect(requests.at(-1).has('statuses')).toBe(false)
      await ownership.click()
      await expect(page.getByRole('checkbox', { name: 'My data products' })).toBeChecked()
      await page.screenshot({ path: `${output}/${width}-${theme}-selected.png` })
      await page.keyboard.press('Escape')
      await expect(ownership).toBeFocused()
      await page.locator('nav[aria-label="Data product pages"] button:last-child').click()
      await expect(page.locator('tbody tr')).toHaveCount(5)
      await expect(page.locator('tbody')).not.toContainText('Another owner product')
      expect(requests.at(-1).get('mine')).toBe('true')
      expect(requests.at(-1).get('offset')).toBe('20')
      await page.getByRole('button', { name: 'Clear all', exact: true }).click()
      await expect(ownership).toHaveText('Ownership')
      await expect(page.locator('tbody tr')).toHaveCount(20)
      expect(requests.at(-1).has('mine')).toBe(false)
      expect(requests.at(-1).get('offset')).toBe('0')
      await page.locator('.profile-menu summary').click()
      await page.getByRole('link', { name: 'My data products', exact: true }).click()
      await expect(ownership).toHaveText('Ownership · 1')
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
    }
  }
  empty = true
  await page.goto('/#products?mine=true')
  await page.reload()
  await expect(
    page.getByRole('heading', { name: 'No data products match your filters' }),
  ).toBeVisible()
  await page.screenshot({ path: `${output}/empty.png` })
  fail = true
  await page.reload()
  await expect(page.getByRole('alert')).toContainText('Data products could not be loaded')
  await page.screenshot({ path: `${output}/error.png` })
  fail = false
  empty = false
  hold = true
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(page.getByText('Loading data products...', { exact: true })).toBeVisible()
  await page.screenshot({ path: `${output}/loading.png` })
  hold = false
  release()
  await expect(page.locator('tbody tr')).toHaveCount(20)
  expect(errors).toEqual([])
})

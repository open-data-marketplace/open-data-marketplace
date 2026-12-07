import { test, expect } from '../fixtures/browser.mjs'
import { dataProductPage } from '../fixtures/data-products.mjs'

test('quality dropdown preserves multi-selection, keyboard access and responsive states', async ({
  page,
}, testInfo) => {
  const statuses = ['green', 'green', 'amber', 'amber', 'red', ...Array(10).fill('unknown')]
  const products = statuses.map((status, index) => ({
    id: index + 1,
    name: `Product ${index + 1}`,
    definition: 'Governed business data.',
    type: 'subject-oriented',
    status: 'published',
    update_frequency: 'daily',
    data_product_owner_id: 7,
    domain_id: 2,
    certification_status: false,
    icon: 'database',
    last_updated: '2026-10-27T12:00:00Z',
    data_quality: {
      score: status === 'unknown' ? null : status === 'red' ? '70' : '90',
      rag_status: status,
      total_assets: 1,
      assessed_assets: status === 'unknown' ? 0 : 1,
      asset_coverage: status === 'unknown' ? '0' : '100',
    },
  }))
  const requests = []
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    if (url.pathname === '/api/config/public')
      return route.fulfill({
        json: { access_mode: 'private', authentication_enabled: true, registration_enabled: false },
      })
    if (url.pathname === '/api/auth/session')
      return route.fulfill({
        json: { id: 7, username: 'reader', role: 'guest', roles_and_responsibilities: [] },
      })
    if (url.pathname === '/api/data-products/discovery') {
      const selected = url.searchParams.getAll('quality_statuses')
      requests.push(selected)
      const result = dataProductPage(products, url)
      result.items = result.items.filter(
        (product) => !selected.length || selected.includes(product.data_quality.rag_status),
      )
      result.total = result.items.length
      result.quality_counts = { green: 2, amber: 2, red: 1, unknown: 10 }
      return route.fulfill({ json: result })
    }
    if (url.pathname === '/api/authorization/capabilities')
      return route.fulfill({ json: { read: true, create: false } })
    if (url.pathname.includes('capabilities')) return route.fulfill({ json: { items: [] } })
    return route.fulfill({ json: [] })
  })

  await page.goto('/#products')
  await expect(page.locator('tbody tr')).toHaveCount(15)
  const trigger = page.locator('#data-products-quality-trigger')
  await trigger.click()
  const panel = page.locator('#data-products-quality-panel')
  await panel.getByRole('checkbox', { name: /Critical/ }).check()
  await panel.getByRole('button', { name: 'Apply', exact: true }).click()
  await expect(page.locator('tbody tr')).toHaveCount(1)
  await expect(page.locator('tbody')).toContainText('Product 5')
  await expect(page).toHaveURL(/quality=red/)
  for (const [width, height] of [
    [1440, 900],
    [768, 1024],
    [390, 844],
  ]) {
    await page.setViewportSize({ width, height })
    for (const theme of ['light', 'dark']) {
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
      await expect(trigger).toBeVisible()
      await trigger.focus()
      await page.screenshot({ path: testInfo.outputPath(`quality-filter-${width}-${theme}.png`) })
    }
  }
  await trigger.press('Enter')
  await panel.getByRole('checkbox', { name: /Needs attention/ }).check()
  await panel.getByRole('button', { name: 'Apply', exact: true }).click()
  await expect(page.locator('tbody tr')).toHaveCount(3)
  await trigger.click()
  await panel.getByRole('button', { name: 'Clear', exact: true }).click()
  await panel.getByRole('button', { name: 'Apply', exact: true }).click()
  await expect(page.locator('tbody tr')).toHaveCount(15)
  expect(requests).toContainEqual(['red'])
  expect(requests.at(-1)).toEqual([])
})

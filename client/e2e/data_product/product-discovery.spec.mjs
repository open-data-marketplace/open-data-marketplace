import { privateAccessMode } from '../fixtures/browser.mjs'
import { mkdir } from 'node:fs/promises'
import { test, expect } from '@playwright/test'
import { dataProductPage } from '../fixtures/data-products.mjs'

test('browses bounded product pages with server totals and responsive controls', async ({
  page,
}) => {
  // More rows than one page expose accidental local filtering and catalogue-wide capability requests.
  const products = Array.from({ length: 25 }, (_, index) => ({
    id: index + 1,
    name: `Product ${String(index + 1).padStart(2, '0')}`,
    definition: 'Governed data',
    domain_id: 1,
    data_product_owner_id: 7,
    type: 'subject-oriented',
    status: 'published',
    icon: 'database',
    certification_status: true,
    update_frequency: 'daily',
    last_updated: '2026-10-01T00:00:00Z',
    can_edit: true,
  }))
  const calls = []
  const pageErrors = []
  page.on('pageerror', (error) => pageErrors.push(error.message))
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    calls.push(url)
    const path = url.pathname
    if (path === '/api/auth/session')
      return route.fulfill({
        json: {
          id: 7,
          username: 'alex',
          firstname: 'Alex',
          lastname: 'Example',
          email: 'alex@example.test',
          role: 'admin',
          roles_and_responsibilities: [],
        },
      })
    if (path === '/api/data-products/discovery')
      return route.fulfill({ json: dataProductPage(products, url) })
    if (path === '/api/authorization/capabilities')
      return route.fulfill({ json: { resource_type: 'data_product', create: true } })
    if (path === '/api/authorization/capabilities/batch')
      return route.fulfill({
        json: {
          resource_type: 'data_product',
          items: url.searchParams.getAll('resource_ids').map((id) => ({
            resource_id: Number(id),
            capabilities: { resource_type: 'data_product', edit: true, delete: true },
          })),
        },
      })
    return route.fulfill({ json: [] })
  })
  await privateAccessMode(page)
  await page.goto('/#products')
  await expect(page.locator('tbody tr')).toHaveCount(20)
  await expect(page.locator('.catalog-toolbar')).toContainText('25 entries')
  await page
    .getByRole('navigation', { name: 'Data product pages' })
    .getByRole('button', { name: 'Next', exact: true })
    .press('Enter')
  await expect(page.locator('tbody tr')).toHaveCount(5)
  expect(
    calls.some(
      (url) => url.pathname.endsWith('/discovery') && url.searchParams.get('offset') === '20',
    ),
  ).toBe(true)
  await expect(page.locator('tbody')).toContainText('Product 25')
  const directory = process.env.E2E_ARTIFACT_DIR
  if (directory) await mkdir(directory, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
    for (const width of [1920, 1536, 1280, 1140, 1024, 768, 390]) {
      await page.setViewportSize({ width, height: 1024 })
      await expect(page.getByRole('navigation', { name: 'Data product pages' })).toBeVisible()
      // Short definitions must occupy their own line, just like expandable long definitions.
      const title = await page.locator('.data-product-detail-link').first().boundingBox()
      const description = await page.locator('.data-product-definition').first().boundingBox()
      expect(title).not.toBeNull()
      expect(description).not.toBeNull()
      expect(description.y).toBeGreaterThanOrEqual(title.y + title.height)
      // Row actions stay centered inside a padded column, not against the table edge.
      const actions = page.locator('.catalog-cell-actions').first()
      const cell = await actions.boundingBox()
      const trigger = await actions.locator('.actions-trigger--compact').boundingBox()
      const padding = await actions.evaluate((element) =>
        parseFloat(getComputedStyle(element).paddingRight),
      )
      expect(trigger.x - cell.x).toBeGreaterThanOrEqual(padding)
      expect(cell.x + cell.width - trigger.x - trigger.width).toBeGreaterThanOrEqual(padding)
      expect(Math.abs(trigger.x + trigger.width / 2 - cell.x - cell.width / 2)).toBeLessThan(1)
      // Contract controls use a compact, right-aligned column even inside the narrow scroller.
      const contract = page.locator('.catalog-cell-contract').first()
      const contractGeometry = await contract.evaluate((element) => {
        const bounds = element.getBoundingClientRect()
        const button = element.querySelector('button').getBoundingClientRect()
        return {
          width: bounds.width,
          buttonWidth: button.width,
          inset: bounds.right - button.right,
          padding: parseFloat(getComputedStyle(element).paddingRight),
        }
      })
      expect(contractGeometry.width).toBeLessThanOrEqual(160)
      expect(contractGeometry.buttonWidth + 2 * contractGeometry.padding).toBeLessThanOrEqual(
        contractGeometry.width,
      )
      expect(contractGeometry.inset).toBeCloseTo(contractGeometry.padding)
      await actions.locator('button').click()
      await expect(page.getByRole('menuitem', { name: 'Edit data product' })).toBeVisible()
      await page.keyboard.press('Escape')
      await expect(actions.locator('button')).toBeFocused()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      if (directory)
        await page.screenshot({
          path: `${directory}/product-discovery-${theme}-${width}.png`,
          fullPage: true,
        })
    }
  }
  await page.locator('#data-products-search').fill('Product 01')
  await expect(page.locator('tbody tr')).toHaveCount(1)
  await expect(page.locator('tbody')).toContainText('Product 01')
  expect(
    calls
      .filter((url) => url.pathname === '/api/data-products/discovery')
      .every((url) => url.searchParams.get('limit') === '20'),
  ).toBe(true)
  expect(
    calls
      .filter((url) => url.pathname === '/api/authorization/capabilities/batch')
      .every((url) => url.searchParams.getAll('resource_ids').length <= 20),
  ).toBe(true)
  expect(
    calls.some((url) => url.pathname === '/api/users' || url.pathname === '/api/data-products'),
  ).toBe(false)
  // The domain hierarchy is reference data and is fetched once across catalogue pages and filters.
  expect(calls.filter((url) => url.pathname === '/api/domains')).toHaveLength(1)
  expect(pageErrors).toEqual([])
})

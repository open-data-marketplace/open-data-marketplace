import { test, expect } from '@playwright/test'
import { mkdir, readFile, writeFile } from 'node:fs/promises'

const fixturePath = process.env.DATA_PRODUCT_COMPATIBILITY_FIXTURES
const fixture = fixturePath ? JSON.parse(await readFile(fixturePath, 'utf8')) : null
const evidence = process.env.COMPATIBILITY_UI_EVIDENCE ?? 'test-results/product-compatibility'
let session
test.skip(
  !fixture,
  'Requires a separately prepared MySQL test catalogue with persisted scan findings',
)

test.beforeEach(async ({ context, baseURL }) => {
  // Browser evidence must use the explicitly selected local test catalogue, never a replacement API.
  expect(fixture.schema).toMatch(/_test$/)
  expect(new URL(baseURL).hostname).toBe('127.0.0.1')
  if (!session) {
    const response = await context.request.post('/api/auth/login', {
      data: fixture.user,
      headers: { 'X-Marketplace-CSRF': '1' },
    })
    expect(response.status()).toBe(200)
    session = await context.storageState()
  } else await context.addCookies(session.cookies)
  await mkdir(evidence, { recursive: true })
})

async function openAssets(page) {
  // Actual persisted findings must color the expected Product and both affected table memberships.
  await page.goto(`/#products/${fixture.product_id}`)
  await page.getByRole('tab', { name: 'Data assets', exact: true }).click()
  await expect(page.getByText('2 assets break the published schema', { exact: true })).toBeVisible()
  await expect(page.locator('#product-panel-data-assets tbody tr')).toHaveCount(5)
  await page.waitForFunction(
    () => !document.querySelector('#product-panel-data-assets')?.textContent.includes('Loading'),
  )
}

async function capture(page, name) {
  // Match the user-approved mockup framing while preserving the real running page.
  await page.evaluate(() => document.fonts.ready)
  await page.screenshot({ path: `${evidence}/${name}.png`, animations: 'disabled' })
}

const cases = [
  ['desktop-light', 1600, 1100, 'light'],
  ['desktop-1440-light', 1440, 900, 'light'],
  ['wide-light', 1920, 1080, 'light'],
  ['tablet-light', 900, 1100, 'light'],
  ['mobile-light', 390, 844, 'light'],
  ['desktop-dark', 1600, 1100, 'dark'],
  ['wide-dark', 1920, 1080, 'dark'],
  ['tablet-dark', 900, 1100, 'dark'],
  ['mobile-dark', 390, 844, 'dark'],
]

for (const [name, width, height, theme] of cases) {
  test(`scan compatibility renders at ${name}`, async ({ page }) => {
    // Publication, quality and scan-health remain independent at every supported width and theme.
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.setViewportSize({ width, height })
    await page.emulateMedia({ colorScheme: theme })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    await page.goto('/#products')
    const row = page.locator(`[data-product-id="${fixture.product_id}"]`)
    await expect(row.locator('.product-compatibility-badge')).toHaveText('Broken compatibility')
    await expect(row.locator('.marketplace-status-badge--success')).toHaveText('Published')
    await expect(row).toHaveClass(/product-compatibility-row/)
    await expect(row).toContainText('95.06%')
    await page.waitForLoadState('networkidle')
    await capture(page, `overview-${name}`)
    await openAssets(page)
    await expect(page.locator('.product-compatibility-row')).toHaveCount(2)
    await expect(
      page.locator(
        `[data-asset-id="${fixture.asset_ids.customer_master}"] .data-assets-table__quality`,
      ),
    ).toHaveText('100%')
    await expect(
      page.locator(`[data-asset-id="${fixture.asset_ids.customer_segment}"]`),
    ).not.toHaveClass(/product-compatibility-row/)
    const trigger = page.getByRole('button', {
      name: 'Explain schema issues for customer_address',
      exact: true,
    })
    await trigger.click()
    const panel = page.getByRole('dialog', {
      name: 'Schema issues for customer_address',
      exact: true,
    })
    await expect(panel).toContainText('Column removed')
    await expect(panel).toContainText('customer_address.postcode')
    await expect(panel).toContainText('VARCHAR(10), nullable')
    await expect(panel).toContainText('Observed:')
    await expect(panel).toContainText('Column not found')
    const geometry = await panel.boundingBox()
    expect(geometry.x).toBeGreaterThanOrEqual(0)
    expect(geometry.x + geometry.width).toBeLessThanOrEqual(width + 1)
    expect(geometry.y).toBeGreaterThanOrEqual(0)
    expect(geometry.y + geometry.height).toBeLessThanOrEqual(height + 1)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(
      true,
    )
    await capture(page, `detail-${name}`)
    await page.keyboard.press('Escape')
    await expect(panel).toBeHidden()
    await expect(trigger).toBeFocused()
    await writeFile(
      `${evidence}/${name}.json`,
      JSON.stringify({ width, height, theme, affectedAssets: 2, panel: geometry, errors }, null, 2),
    )
    expect(errors).toEqual([])
  })
}

test('explanations support hover, focus, pinning and dismissal', async ({ page }) => {
  // Mouse, keyboard and touch-like clicks reveal the same reasons without requiring color perception.
  await page.setViewportSize({ width: 1600, height: 1100 })
  await openAssets(page)
  const trigger = page.getByRole('button', {
    name: 'Explain schema issues for customer_address',
    exact: true,
  })
  const panel = page.getByRole('dialog', {
    name: 'Schema issues for customer_address',
    exact: true,
  })
  await trigger.focus()
  await expect(panel).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(panel).toBeHidden()
  await expect(trigger).toBeFocused()
  await trigger.press('Enter')
  await expect(panel).toBeFocused()
  await page.keyboard.press('Tab')
  await expect(panel.locator('.product-compatibility-popover__body')).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(panel).toBeHidden()
  await expect(trigger).toBeFocused()
  await trigger.click()
  await expect(panel).toBeVisible()
  await panel.getByRole('button', { name: 'Close schema issues' }).click()
  await expect(panel).toBeHidden()
  await expect(trigger).toBeFocused()
  await page.getByRole('heading', { name: 'Customer 360 Profile', exact: true }).click()
  await trigger.hover()
  await expect(panel).toBeVisible()
  await panel.hover()
  await expect(panel).toBeVisible()
  await page.mouse.move(5, 5)
  await expect(panel).toBeHidden()
})

test('touch users can open and close an explanation without hovering', async ({ browser }) => {
  // Coarse-pointer controls retain a practical touch target and a bounded non-modal explanation.
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
    baseURL: process.env.E2E_BASE_URL,
  })
  await context.addCookies(session.cookies)
  const page = await context.newPage()
  try {
    await openAssets(page)
    const trigger = page.getByRole('button', {
      name: 'Explain schema issues for customer_address',
      exact: true,
    })
    await trigger.tap()
    const panel = page.getByRole('dialog', {
      name: 'Schema issues for customer_address',
      exact: true,
    })
    await expect(panel).toBeVisible()
    const target = await trigger.boundingBox()
    expect(target.width).toBeGreaterThanOrEqual(44)
    expect(target.height).toBeGreaterThanOrEqual(44)
    await capture(page, 'detail-touch')
    await panel.getByRole('button', { name: 'Close schema issues' }).tap()
    await expect(panel).toBeHidden()
  } finally {
    await context.close()
  }
})

test('failed finding reads remain broken and can be reloaded', async ({ page }) => {
  // A transport failure is explicitly visible and cannot resemble a successful compatibility check.
  const path = `**/api/data-products/${fixture.product_id}/compatibility`
  await page.route(path, (route) =>
    route.fulfill({ status: 503, json: { detail: 'Temporarily unavailable' } }),
  )
  await page.goto(`/#products/${fixture.product_id}`)
  await expect(page.locator('.product-compatibility-badge')).toBeVisible()
  await expect(page.locator('.product-compatibility-alert')).toContainText(
    'Compatibility details could not be loaded',
  )
  await expect(page.locator('.product-compatibility-row')).toHaveCount(0)
  await capture(page, 'detail-error')
  await page.unroute(path)
  await page.getByRole('button', { name: 'Reload product', exact: true }).click()
  await expect(page.getByText('2 assets break the published schema', { exact: true })).toBeVisible()
  await expect(page.locator('.product-compatibility-row')).toHaveCount(2)
})

test('pending findings show loading without inventing an affected count', async ({ page }) => {
  // The Product badge can be known before the exact baseline's findings have finished loading.
  let release
  await page.route(`**/api/data-products/${fixture.product_id}/compatibility`, async (route) => {
    await new Promise((resolve) => {
      release = resolve
    })
    await route.continue()
  })
  await page.goto(`/#products/${fixture.product_id}`)
  await expect(page.locator('.product-compatibility-alert')).toContainText(
    'Loading compatibility findings…',
  )
  await expect(page.locator('.product-compatibility-alert')).not.toContainText('0 assets')
  await capture(page, 'detail-loading')
  release()
  await expect(page.getByText('2 assets break the published schema', { exact: true })).toBeVisible()
})

import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'
import { buttonContrasts } from '../fixtures/button-contrast.mjs'

async function setup(page) {
  // Synthetic catalogue reads exercise recovery without changing live records or session permissions.
  await uxCatalogue(page)
  await privateAccessMode(page)
}

for (const destination of ['/#a-route-that-does-not-exist', '/a-route-that-does-not-exist']) {
  test(`unknown destination preserves its URL and Marketplace navigation: ${destination}`, async ({
    page,
  }) => {
    await setup(page)
    await page.goto(destination)
    const missing = page.getByRole('heading', { name: "We couldn't find this page" })
    await expect(missing).toBeVisible()
    await expect(page.getByRole('banner')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Try again' })).toHaveCount(0)
    await expect(page.getByRole('navigation', { name: 'Breadcrumb' })).not.toContainText(
      'a-route-that-does-not-exist',
    )
    await expect(page).toHaveURL(new RegExp(`${destination.replace(/[?#]/g, '\\$&')}$`))
    await page.reload()
    await expect(missing).toBeVisible()
    await page.getByRole('button', { name: 'Contact support' }).click()
    const support = page.getByRole('dialog', { name: 'Marketplace support' })
    await expect(support).toBeVisible()
    await support.getByRole('button', { name: 'Close help' }).click()
    await page.getByRole('button', { name: 'Back to catalogue' }).click()
    await expect(page.locator('.data-product-detail-link').first()).toBeVisible()
    await page.goBack()
    await expect(missing).toBeVisible()
    await page.goForward()
    await expect(page.locator('.data-product-detail-link').first()).toBeVisible()
  })
}

for (const [route, endpoint] of [
  ['products/999', '/data-products/999'],
  ['assets/999', '/assets/999'],
  ['use-cases/999', '/use-cases/999'],
  ['glossary/999', '/glossaries/999'],
  ['business-terms/999', '/business-terms/999'],
  ['business-layer/collections/999', '/glossaries/999'],
  ['data-issues/999', '/data-issues/999'],
  ['business-rules/999', '/business-rules/999'],
  ['logical-data-models/999/entities', '/logical-data-models/999/entities'],
]) {
  test(`missing entity shares the recovery card: ${route}`, async ({ page }) => {
    await setup(page)
    await page.route('**/api/**', (request) =>
      new URL(request.request().url()).pathname === `/api${endpoint}`
        ? request.fulfill({ status: 404, json: { detail: 'Private technical diagnostic' } })
        : request.fallback(),
    )
    await page.goto(`/#${route}`)
    await expect(page.getByRole('heading', { name: "We couldn't find this page" })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible()
    await expect(page.locator('main')).not.toContainText('Private technical diagnostic')
    await expect(page).toHaveURL(new RegExp(`#${route}$`))
  })
}

test('missing read stays loading until completion and retry can recover the entity', async ({
  page,
}) => {
  await setup(page)
  let attempts = 0
  let release
  await page.route('**/api/data-products/1', async (route) => {
    attempts++
    if (attempts === 1)
      await new Promise((resolve) => {
        release = resolve
      })
    if (attempts <= 2) return route.fulfill({ status: 404, json: { detail: 'Removed product' } })
    await route.fallback()
  })
  await page.goto('/#products/1')
  await expect.poll(() => typeof release).toBe('function')
  await expect(page.locator('.data-product-loading')).toBeVisible()
  await expect(page.locator('.not-found-card')).toHaveCount(0)
  release()
  await expect(page.locator('.not-found-card')).toBeVisible()
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect.poll(() => attempts).toBe(2)
  await expect(page.locator('.not-found-card')).toBeVisible()
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(
    page.getByRole('heading', { name: 'Customer Profile Data Product', exact: true }),
  ).toBeVisible()
  await expect(page.locator('.not-found-card')).toHaveCount(0)
  await expect(page).toHaveURL(/#products\/1$/)
})

for (const status of [401, 403, 500]) {
  test(`Asset response ${status} never becomes Not Found`, async ({ page }) => {
    await setup(page)
    await page.route('**/api/assets/1?**', (route) =>
      route.fulfill({ status, json: { detail: 'Controlled failure' } }),
    )
    await page.goto('/#assets/1')
    if (status === 401)
      await expect(page.getByRole('heading', { name: 'Sign in again' })).toBeVisible()
    else if (status === 403)
      await expect(page.getByRole('heading', { name: 'Access denied' })).toBeVisible()
    else
      await expect(
        page.getByRole('alert').filter({ hasText: 'details could not be loaded' }),
      ).toBeVisible()
    await expect(page.locator('.not-found-card')).toHaveCount(0)
  })
}

test('network failures and missing related data do not replace the entity with Not Found', async ({
  page,
}) => {
  await setup(page)
  await page.route('**/api/data-products/1', (route) => route.abort('failed'))
  await page.goto('/#products/1')
  await expect(page.getByRole('alert').first()).toBeVisible()
  await expect(page.locator('.not-found-card')).toHaveCount(0)
  await page.unroute('**/api/data-products/1')
  await page.route('**/api/data-products/1/assets?**', (route) =>
    route.fulfill({ status: 404, json: { detail: 'Related records unavailable' } }),
  )
  await page.reload()
  await expect(
    page.getByRole('heading', { name: 'Customer Profile Data Product', exact: true }),
  ).toBeVisible()
  await expect(page.locator('.not-found-card')).toHaveCount(0)
})

test('Not Found visual balance and controls across themes and viewports', async ({
  page,
}, testInfo) => {
  await setup(page)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  // The explicit missing fixture avoids treating arbitrary unrecorded API responses as evidence.
  await page.route('**/api/data-products/999', (route) =>
    route.fulfill({ status: 404, json: { detail: 'Missing product' } }),
  )
  await page.goto('/#products/999')
  const card = page.locator('.not-found-card')
  await expect(card).toBeVisible()
  for (const theme of ['light', 'dark']) {
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    for (const [width, height] of [
      [1440, 900],
      [1920, 1080],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      const bounds = await card.boundingBox()
      expect(bounds.width).toBeLessThanOrEqual(640)
      expect(Math.abs(bounds.x + bounds.width / 2 - width / 2)).toBeLessThan(1)
      // Wait for the responsive navigation to finish fitting the current viewport.
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
        .toBe(true)
      if (width >= 1440) expect(bounds.y + bounds.height).toBeLessThan(height)
      const primary = page.getByRole('button', { name: 'Back to catalogue' })
      for (const state of ['default', 'hover', 'focus']) {
        if (state === 'hover') await primary.hover()
        if (state === 'focus') await primary.focus()
        const contrasts = (await buttonContrasts(page)).filter((item) =>
          ['Back to catalogue', 'Try again', 'Contact support'].includes(item.label),
        )
        expect(contrasts).toHaveLength(3)
        expect(contrasts.filter((item) => item.ratio < 4.5)).toEqual([])
      }
      await expect(primary).toBeFocused()
      expect(await primary.evaluate((button) => getComputedStyle(button).outlineStyle)).not.toBe(
        'none',
      )
      await page.screenshot({
        path: testInfo.outputPath(`not-found-${theme}-${width}.png`),
        fullPage: true,
      })
    }
  }
  expect(errors).toEqual([])
})

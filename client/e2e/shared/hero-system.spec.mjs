import { readFile } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

const responses = {
  ...JSON.parse(
    await readFile(new URL('../fixtures/page-header-responses.json', import.meta.url), 'utf8'),
  ),
  ...JSON.parse(
    await readFile(new URL('../fixtures/hero-responses.json', import.meta.url), 'utf8'),
  ),
}
const cases = [
  ['domain-overview', 'domains', 'domain', 'graphical'],
  ['domain-detail', 'domains/11', 'domain', 'neutral'],
  ['application-overview', 'application-domains', 'application-domain', 'graphical'],
  ['application-detail', 'application-domains/1', 'application-domain', 'neutral'],
  ['product-overview', 'products', 'product', 'graphical'],
  ['product-detail', 'products/1', 'product', 'neutral'],
  ['use-case-overview', 'use-cases', 'use-case', 'graphical'],
  ['use-case-detail', 'use-cases/2', 'use-case', 'neutral'],
  ['glossary-overview', 'glossary', 'glossary', 'graphical'],
  ['glossary-detail', 'glossary/32', 'glossary', 'neutral'],
  ['business-term', 'business-terms/242', 'glossary', 'neutral'],
  ['asset-overview', 'assets', 'asset', 'graphical'],
  ['asset-detail', 'assets/425', 'asset', 'neutral'],
  ['cde-overview', 'critical-data-elements', 'critical-data-element', 'graphical'],
  ['cde-detail', 'critical-data-elements/13', 'critical-data-element', 'neutral'],
  ['source-overview', 'admin/technical-metadata/source-systems', 'source-system', 'graphical'],
  ['source-detail', 'admin/technical-metadata/source-systems/2', 'source-system', 'neutral'],
  ['users-overview', 'users', 'user', 'graphical'],
  ['user-detail', 'users/61', 'user', 'neutral'],
  ['tag', 'tags/5', 'tag', 'neutral'],
  ['classification-overview', 'classifications', 'classification', 'graphical'],
  ['classification-detail', 'classifications/PUBLIC', 'classification', 'neutral'],
]

async function replay(page) {
  // Replay authorized inspection bodies without creating view receipts or submitting operations.
  const state = await uxCatalogue(page)
  await page.route('**/api/**', async (route) => {
    const request = route.request(),
      url = new URL(request.url())
    const key = `${request.method()} ${url.pathname}${url.search}${request.method() === 'POST' ? ` ${request.postData()}` : ''}`
    const response =
      responses[key] ?? (request.method() === 'GET' ? responses[`GET ${url.pathname}`] : undefined)
    if (!response) return route.fallback()
    return route.fulfill({ status: response.status, json: response.body })
  })
  return state.unexpected
}

for (const [name, route, family, variant] of cases) {
  test(`shared hero geometry, assets and content: ${name}`, async ({ page }, testInfo) => {
    const unexpected = await replay(page),
      errors = []
    page.on('pageerror', (e) => errors.push(e.message))
    page.on('console', (e) => {
      if (
        e.type() === 'error' &&
        !/\/source-systems\/\d+\/(connection|schedule)$/.test(e.location().url)
      )
        errors.push(e.text())
    })
    for (const viewport of [
      { width: 1440, height: 900 },
      { width: 1920, height: 1080 },
      { width: 2560, height: 1440 },
      { width: 768, height: 1024 },
      { width: 390, height: 844 },
      { width: 1440, height: 900, theme: 'dark' },
      { width: 390, height: 844, theme: 'dark' },
    ]) {
      await page.emulateMedia({ colorScheme: viewport.theme ?? 'light' })
      await page.setViewportSize(viewport)
      await page.goto(`/?hero-test=${name}#${route}`)
      await page.waitForLoadState('networkidle')
      const hero = page.locator('[data-page-frame] > .entity-hero--bleed').first()
      await expect(hero).toBeVisible()
      // A correct hero cannot substitute for a successfully loaded Product results table.
      if (route === 'products') {
        await expect(page.locator('.data-products-table tbody tr').first()).toBeVisible()
        await expect(page.getByRole('alert')).toHaveCount(0)
      }
      await expect(hero).toHaveAttribute('data-hero-family', family)
      await expect(hero).toHaveAttribute('data-hero-variant', variant)
      if (name === 'use-case-overview') {
        // Only the leading identity becomes brighter orange; catalogue icons retain their palette.
        const icon = hero.locator('.marketplace-page-header__leading .entity-icon')
        await expect(icon).toHaveCSS('color', 'rgb(217, 119, 6)')
        await expect(icon.locator('svg')).toHaveCSS('color', 'rgb(217, 119, 6)')
        await expect(
          hero.getByRole('navigation', { name: 'Breadcrumb' }).locator('.entity-icon'),
        ).toHaveCSS('color', viewport.theme === 'dark' ? 'rgb(249, 195, 107)' : 'rgb(169, 91, 5)')
        await hero.screenshot({
          path: testInfo.outputPath(
            `use-case-hero-${viewport.width}-${viewport.theme ?? 'light'}.png`,
          ),
        })
      }
      if ((await hero.getAttribute('data-entity-emphasis')) === 'detail') {
        await expect(hero.locator('.marketplace-brand-statement')).toHaveCount(0)
        const detail = await hero.evaluate((element) => {
          const surface = element.classList.contains('entity-hero--embedded')
            ? element.closest('.entity-hero--bleed')
            : element
          const style = getComputedStyle(surface)
          return {
            image: style.backgroundImage,
            minHeight: style.minHeight,
            strength: style.getPropertyValue('--entity-accent-detail-strength').trim(),
          }
        })
        expect(detail.image).not.toContain('url(')
        expect(detail.image).toContain('linear-gradient(105deg,')
        expect(detail.minHeight).toBe('0px')
        expect(detail.strength).toBe('6%')
      }
      const geometry = await hero.evaluate(async (e) => {
        const r = e.getBoundingClientRect(),
          title = e.querySelector('h1'),
          t = title.getBoundingClientRect()
        const surface = e.classList.contains('entity-hero--embedded')
          ? e.closest('.entity-hero--bleed')
          : e
        const bg = getComputedStyle(surface).backgroundImage,
          urls = [...bg.matchAll(/url\("?([^")]+)"?\)/g)].map((m) => m[1])
        const images = await Promise.all(
          urls.map(async (src) => {
            const i = new Image()
            i.src = src
            await i.decode()
            return {
              url: new URL(src, location.href).pathname,
              width: i.naturalWidth,
              height: i.naturalHeight,
            }
          }),
        )
        // Token contrast complements visual inspection of the actual themed image overlay.
        const canvas = document.createElement('canvas'),
          ctx = canvas.getContext('2d')
        const luminance = (color) => {
          ctx.fillStyle = color
          ctx.fillRect(0, 0, 1, 1)
          const channels = [...ctx.getImageData(0, 0, 1, 1).data].slice(0, 3).map((v) => {
            const value = v / 255
            return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4
          })
          return channels[0] * 0.2126 + channels[1] * 0.7152 + channels[2] * 0.0722
        }
        const foreground = luminance(getComputedStyle(title).color),
          background = luminance(
            getComputedStyle(document.documentElement).getPropertyValue('--bg-surface').trim(),
          )
        return {
          contrast:
            (Math.max(foreground, background) + 0.05) / (Math.min(foreground, background) + 0.05),
          embedded: e.classList.contains('entity-hero--embedded'),
          ownBackground: getComputedStyle(e).backgroundImage,
          width: r.width,
          titleSize: getComputedStyle(title).fontSize,
          titleColor: getComputedStyle(title).color,
          titleBounds: { left: t.left, right: t.right },
          right: r.right,
          images,
          icons: [...e.querySelectorAll('.entity-hero-icon')].map(
            (i) => i.getBoundingClientRect().width,
          ),
        }
      })
      if (geometry.embedded) expect(geometry.ownBackground).toBe('none')
      expect(geometry.contrast).toBeGreaterThanOrEqual(4.5)
      // The responsive navigation recalculates how many links fit after a resize.
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth))
        .toBeLessThanOrEqual(0)
      expect(geometry.titleSize).toBe(
        name === 'business-term' || viewport.width <= 720 ? '24px' : '32px',
      )
      expect(geometry.titleBounds.left).toBeGreaterThanOrEqual(0)
      expect(geometry.titleBounds.right).toBeLessThanOrEqual(geometry.right + 1)
      if (name === 'business-term') expect(geometry.icons).toHaveLength(1)
      for (const icon of geometry.icons) expect(icon).toBe(64)
      expect(geometry.images.length).toBe(variant === 'neutral' ? 0 : 1)
      // SVGs scale without a raster resolution floor; verify their approved intrinsic dimensions instead.
      for (const image of geometry.images) {
        if (image.url.endsWith('.svg')) {
          expect(image.width).toBe(960)
          expect(image.height).toBe(360)
        } else expect(image.width).toBeGreaterThanOrEqual(1500)
      }
      if (name === 'domain-overview') {
        const search = page
          .locator('.domains-discovery-hero')
          .getByRole('searchbox', { name: 'Search domains', exact: true })
        // Filtering is live; its input retains a usable measure without a submit button.
        await expect(search).toBeVisible()
        expect((await search.boundingBox()).width).toBeGreaterThan(200)
      }
      // Main-column tabs keep their sidebar relationship; page tabs remain outside content grids.
      if (name === 'business-term')
        await expect(page.locator('[data-navigation-scope="main"]')).not.toHaveCount(0)
      const action = hero.locator('button:not([disabled]),a[href]').first()
      if (await action.count()) {
        await action.focus()
        await expect(action).toBeFocused()
      }
    }
    expect(unexpected).toEqual([])
    expect(errors).toEqual([])
  })
}

test('hero geometry remains stable while decorative imagery loads and on hover', async ({
  page,
}) => {
  await replay(page)
  let release
  let artworkRequested = false
  const held = new Promise((resolve) => {
    release = resolve
  })
  // Holding artwork proves identity geometry is independent from its download dimensions.
  await page.route('**/hero-data-product-calm.svg*', async (route) => {
    // Vite also serves an asset URL module here; only delay the painted image, never page loading.
    if (route.request().resourceType() !== 'image') return route.continue()
    artworkRequested = true
    await held
    await route.continue()
  })
  await page.goto('/?hero-loading#products', { waitUntil: 'domcontentloaded' })
  const hero = page.locator('[data-page-frame] > .entity-hero--bleed')
  await expect(hero).toBeVisible()
  const before = await hero.boundingBox()
  await expect.poll(() => artworkRequested).toBe(true)
  release()
  await page.waitForLoadState('networkidle')
  await hero.hover()
  const after = await hero.boundingBox()
  expect(after).toEqual(before)
  await expect(page.locator('.data-products-table tbody tr').first()).toBeVisible()
})

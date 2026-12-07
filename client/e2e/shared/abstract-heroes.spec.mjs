import { readFile } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

const responses = {
  ...JSON.parse(
    await readFile(new URL('../fixtures/page-header-responses.json', import.meta.url), 'utf8'),
  ),
  ...JSON.parse(
    await readFile(new URL('../fixtures/hero-responses.json', import.meta.url), 'utf8'),
  ),
}
const byPath = new Map(Object.entries(responses).map(([key, value]) => [key.split('?')[0], value]))
const cases = [
  ['domains', 'data-domain'],
  ['products', 'data-product'],
  ['tags', 'tag'],
  ['classifications', 'classification'],
  ['data-quality', 'data-quality'],
  ['application-domains', 'application-domain'],
  ['use-cases', 'use-case'],
  ['admin/technical-metadata/source-systems', 'source-system'],
  ['critical-data-elements', 'critical-data-element'],
  ['assets', 'data-asset'],
  ['glossary', 'glossary'],
  ['business-terms', 'business-term'],
  ['business-layer', 'business-layer'],
  ['data-issues', 'data-issue'],
  ['data-use-contracts', 'data-use-contract'],
  ['users', 'users'],
  ['data-management-maturity', 'data-management-maturity'],
  ['business-rules', 'business-rule'],
  ['my-tasks', 'my-tasks'],
]

for (const [route, subject] of cases) {
  test(`abstract subject artwork remains visible and readable: ${subject}`, async ({
    page,
  }, testInfo) => {
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    // Reuse catalogue fixtures to inspect decorative surfaces without accessing a live account.
    await page.route('**/api/**', async (request) => {
      const req = request.request()
      const url = new URL(req.url())
      if (url.pathname === '/api/authorization/capabilities')
        return request.fulfill({
          json: {
            resource_type: url.searchParams.get('resource_type'),
            read: true,
            edit: true,
            create: true,
            scan: true,
          },
        })
      const key = `${req.method()} ${url.pathname}${url.search}${req.method() === 'POST' ? ` ${req.postData()}` : ''}`
      const response = responses[key] ?? byPath.get(`${req.method()} ${url.pathname}`)
      return request.fulfill({
        status: response?.status ?? 404,
        json: response?.body ?? { detail: 'No read-only fixture' },
      })
    })

    for (const [width, height, theme] of [
      [1440, 900, 'light'],
      [1920, 1080, 'light'],
      [768, 1024, 'light'],
      [390, 844, 'light'],
      [1440, 900, 'dark'],
      [768, 1024, 'dark'],
      [390, 844, 'dark'],
    ]) {
      await page.setViewportSize({ width, height })
      // Load the real saved appearance preference while the OS remains light in both cases.
      await page.emulateMedia({ colorScheme: 'light' })
      if (page.url() !== 'about:blank')
        await page.evaluate((appearance) => {
          window.localStorage.setItem('marketplace-appearance', appearance)
        }, theme)
      await page.goto(`/?calm-hero=${theme}-${width}#${route}`)
      const hero = page.locator('[data-page-frame] > .entity-hero--bleed').first()
      await expect(hero.getByRole('heading', { level: 1 })).toBeVisible()
      await expect(hero).toHaveAttribute('data-hero-artwork', 'calm')
      await page.evaluate(() => document.fonts.ready)
      if (route === 'domains') {
        // Keep the results directly below the page frame's standard hero spacing.
        const gap = await page.locator('.domain-results__header').evaluate((header) => {
          const frame = header.closest('[data-page-frame]')
          const hero = frame.querySelector('.entity-hero--bleed')
          const content = frame.querySelector('.marketplace-page-frame__content')
          return {
            actual: header.getBoundingClientRect().top - hero.getBoundingClientRect().bottom,
            expected: Number.parseFloat(getComputedStyle(content).paddingTop),
          }
        })
        expect(gap.actual).toBeCloseTo(gap.expected)
      }
      // Inspect the painted surface, so a CSS override cannot silently hide the configured artwork.
      const geometry = await hero.evaluate(async (element) => {
        const style = getComputedStyle(element)
        const imageURL = [...style.backgroundImage.matchAll(/url\("?([^")]+)"?\)/g)][0]?.[1]
        const image = new Image()
        if (imageURL) {
          image.src = imageURL
          await image.decode()
        }
        const title = element.querySelector('h1').getBoundingClientRect()
        return {
          imageURL,
          imageWidth: image.naturalWidth,
          overflow: document.documentElement.scrollWidth - innerWidth,
          titleLeft: title.left,
          titleRight: title.right,
          heroRight: element.getBoundingClientRect().right,
        }
      })
      expect(geometry.imageURL).toContain(`hero-${subject}-calm.svg`)
      if (theme === 'dark') expect(geometry.imageURL).toContain('#dark')
      expect(geometry.imageWidth).toBeGreaterThanOrEqual(960)
      expect(geometry.overflow).toBeLessThanOrEqual(0)
      expect(geometry.titleLeft).toBeGreaterThanOrEqual(0)
      expect(geometry.titleRight).toBeLessThanOrEqual(geometry.heroRight + 1)
      if (route === 'data-use-contracts') {
        const alignment = await hero.evaluate((element) => {
          const box = (selector) => element.querySelector(selector).getBoundingClientRect()
          return {
            iconLeft: box('.marketplace-page-header__leading').left,
            iconTop: box('.marketplace-page-header__leading').top,
            breadcrumbLeft: box('.app-breadcrumb').left,
            titleTop: box('h1').top,
          }
        })
        expect(alignment.iconLeft).toBeCloseTo(alignment.breadcrumbLeft)
        expect(alignment.iconTop).toBeCloseTo(alignment.titleTop)
        const requestAccess = hero.getByRole('button', { name: 'Request data access' })
        await expect(requestAccess).toHaveCSS('background-color', 'rgb(255, 255, 255)')
        await requestAccess.focus()
        await expect(requestAccess).toBeFocused()
      }
      const ancestor = hero.locator('a[href]').first()
      await ancestor.focus()
      await expect(ancestor).toBeFocused()
      await ancestor.hover()
      await hero.screenshot({ path: testInfo.outputPath(`${width}-${theme}.png`) })
    }
    expect(errors).toEqual([])
  })
}

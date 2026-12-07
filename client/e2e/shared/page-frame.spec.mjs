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

// Reuse the existing authorised catalogue projections; these checks never reach a live account.
const routes = [
  'domains',
  'domains/11',
  'application-domains',
  'application-domains/1',
  'products',
  'products/1',
  'products/create',
  'products/1/edit',
  'use-cases',
  'use-cases/2',
  'use-cases/create',
  'use-cases/2/edit',
  'glossary',
  'glossary/32',
  'glossary/32/edit',
  'business-terms',
  'business-terms/242',
  'assets',
  'assets/425',
  'critical-data-elements',
  'critical-data-elements/13',
  'admin/technical-metadata/source-systems',
  'admin/technical-metadata/source-systems/2',
  'admin/domains',
  'users',
  'users/61',
  'tags/5',
  'classifications',
  'classifications/PUBLIC',
]
// Inline glossary creation shares the same frame contract without inventing a separate route.
const cases = [
  ...routes.map((route) => ({ route })),
  { route: 'glossary', name: 'glossary creation', action: 'Create Glossary' },
  { route: 'business-layer', name: 'collection creation', action: 'Create collection' },
  { route: 'users', name: 'unframed access-denied', restricted: true },
]
for (const { route, name, action, restricted } of cases) {
  test(`shared page frame: ${name ?? route}`, async ({ page }, testInfo) => {
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.route('**/api/**', async (request) => {
      const req = request.request()
      const url = new URL(req.url())
      const key = `${req.method()} ${url.pathname}${url.search}${req.method() === 'POST' ? ` ${req.postData()}` : ''}`
      if (restricted && ['/api/auth/me', '/api/auth/session'].includes(url.pathname))
        return request.fulfill({
          json: { ...responses['GET /api/auth/me'].body, role: 'guest' },
        })
      // The inline creation case needs an authorised creator rather than the recorded reader projection.
      const creationResource = action === 'Create collection' ? 'collection' : 'glossary'
      if (
        action &&
        url.pathname === '/api/authorization/capabilities' &&
        url.searchParams.get('resource_type') === creationResource &&
        !url.searchParams.has('resource_id')
      )
        return request.fulfill({ json: { resource_type: creationResource, create: true } })
      // The current portfolio endpoint postdates the recorded headers; render its deliberate empty state.
      if (url.pathname === '/api/use-cases/overview')
        return request.fulfill({
          json: {
            items: [],
            total: 0,
            offset: 0,
            limit: 24,
            summary: {
              total_use_cases: 0,
              critical_use_cases: 0,
              critical_with_dq_risks: 0,
              expected_annual_value: {
                amount: null,
                currency: 'EUR',
                complete: true,
                eligible_benefits: 0,
                excluded_benefits: 0,
                use_cases_without_eligible_value: 0,
                reason: 'No eligible annual values',
              },
            },
          },
        })
      const response =
        url.pathname === '/api/auth/session'
          ? responses['GET /api/auth/me']
          : (responses[key] ?? byPath.get(`${req.method()} ${url.pathname}`))
      return request.fulfill({
        status: response?.status ?? 404,
        json: response?.body ?? { detail: 'No read-only fixture' },
      })
    })
    for (const [width, height, theme] of [
      [1440, 900, 'light'],
      [1920, 1080, 'light'],
      [1440, 900, 'dark'],
      [768, 1024, 'light'],
      [768, 1024, 'dark'],
      [390, 844, 'light'],
      [390, 844, 'dark'],
    ]) {
      await page.setViewportSize({ width, height })
      await page.emulateMedia({ colorScheme: theme })
      await page.goto(`/#${route}`)
      await page.waitForLoadState('networkidle')
      // Every catalogue/editor frame shares one semantic boundary and a working skip destination.
      await expect(page.getByRole('main')).toHaveCount(1)
      await expect(page.locator('main')).toHaveCount(1)
      await expect(page.getByRole('main')).toHaveAttribute('id', 'main-content')
      const originalUrl = page.url()
      const skip = page.getByRole('link', { name: 'Skip to content', exact: true })
      await skip.focus()
      await skip.press('Enter')
      await expect(page.locator('#main-content')).toBeFocused()
      await expect(page).toHaveURL(originalUrl)
      if (action) {
        if (action === 'Create collection') {
          const search = page.locator('#glossary-search')
          await expect(search).toBeVisible()
          await search.fill('Customer')
        }
        await page.getByRole('button', { name: action, exact: true }).click()
        await page.waitForLoadState('networkidle')
      }
      if (restricted) {
        // Unframed permission screens retain their established reading space.
        await expect(
          page.getByRole('heading', { name: 'Access denied', exact: true }),
        ).toBeVisible()
        expect(
          await page
            .locator('.management-view')
            .evaluate((host) => getComputedStyle(host).paddingTop),
        ).toBe('32px')
        await page.screenshot({ path: testInfo.outputPath(`${width}-${theme}.png`) })
        continue
      }
      const frame = page.locator('[data-page-frame]').first()
      await expect(frame.locator('h1').first()).toBeVisible()
      await expect(frame.locator('[data-page-container]')).toHaveCount(2)
      const ancestor = frame.locator('.app-breadcrumb a').first()
      await ancestor.focus()
      await expect(ancestor).toBeFocused()
      await ancestor.hover()
      // Geometry protects the actual shared boundary, including narrow screens and extra-long content.
      const geometry = await frame.evaluate((root) => {
        const box = (element) => {
          const r = element.getBoundingClientRect()
          return { x: r.x, width: r.width, right: r.right }
        }
        const hero = root.querySelector(':scope > .entity-hero--bleed')
        const compact = root.querySelector(':scope > .marketplace-page-frame__compact-header')
        const top = hero ?? compact
        const inner = hero ? hero.querySelector('.marketplace-page-frame__hero') : compact
        const content = root.querySelector(':scope > .marketplace-page-frame__content')
        const crumb = top.querySelector('.app-breadcrumb')
        return {
          hero: hero ? box(hero) : null,
          headerTop: top.getBoundingClientRect().top,
          headerBottom: document.querySelector('.global-header').getBoundingClientRect().bottom,
          inner: box(inner),
          content: box(content),
          crumb: box(crumb),
          inset: parseFloat(getComputedStyle(inner).paddingLeft),
          contentInset: parseFloat(getComputedStyle(content).paddingLeft),
          rightInset: parseFloat(getComputedStyle(content).paddingRight),
          cap: getComputedStyle(content).maxWidth,
          overflow: document.documentElement.scrollWidth - innerWidth,
        }
      })
      // Host wrappers must not shift shared heroes below the global header.
      expect(geometry.headerTop).toBe(geometry.headerBottom)
      const compact = route === 'products/create'
      if (compact) {
        expect(geometry.hero).toBeNull()
      } else {
        expect(geometry.hero.x).toBe(0)
        expect(geometry.hero.width).toBe(width)
      }
      const cap = compact ? 1440 : 1680
      expect(geometry.inner.width).toBe(Math.min(width, cap))
      expect(geometry.content).toEqual(geometry.inner)
      expect(geometry.contentInset).toBe(geometry.inset)
      expect(geometry.rightInset).toBe(geometry.inset)
      expect(geometry.cap).toBe(`${cap}px`)
      expect(geometry.crumb.x).toBe(geometry.inner.x + geometry.inset)
      expect(geometry.overflow).toBeLessThanOrEqual(0)
      if (action === 'Create collection') {
        // The parent yields its frame to creation, leaving one full-width hero and content container.
        await expect(page.locator('[data-page-frame]')).toHaveCount(1)
        await expect(page.locator('h1')).toHaveCount(1)
        await expect(page.getByRole('navigation', { name: 'Breadcrumb', exact: true })).toHaveCount(
          1,
        )
        await expect(
          page.getByRole('tab', { name: 'Objects & attributes', exact: true }),
        ).toHaveCount(0)
      }
      if (route === 'critical-data-elements') {
        // Governance context stays available without stacking introductory blocks above CDE rows.
        await expect(frame.locator('.cde-results-card .cde-statistics dt')).toHaveCount(4)
        await expect(frame.locator('.cde-results-actions a[href="#classifications"]')).toBeVisible()
        await expect(
          frame.locator('fieldset[aria-describedby="cde-scope-help"] #cde-scope-help'),
        ).toBeAttached()
        if (width >= 1440) {
          const distance = await frame.evaluate(
            (root) =>
              root.querySelector('.cde-results-card tbody tr').getBoundingClientRect().top -
              root.querySelector(':scope > .entity-hero--bleed').getBoundingClientRect().bottom,
          )
          expect(distance).toBeLessThan(200)
        }
      }
      if (route === 'products/1') {
        // Product trust stays in the hero; the narrative has a card immediately below About.
        const definition = frame.locator(
          '.description-product-card .data-product-introduction__definition',
        )
        await expect(definition).toBeVisible()
        const text = await definition.textContent()
        expect(text.trim().length).toBeGreaterThan(0)
        await expect(frame.locator('.about-product-card')).not.toContainText(text.trim())
        await expect(
          frame.locator('.entity-hero--bleed .data-product-publication-badges'),
        ).toHaveCount(1)
        await expect(frame.locator('.about-product-card + .description-product-card')).toBeVisible()
        await expect(frame.locator('.product-release-strip')).toHaveCount(0)
      }
      // Catalogue wrappers must not add a second gap beneath the shared hero.
      const bodySelector = {
        glossary: '.glossary-page',
        'business-terms': '.business-terms-overview__container',
        products: '.data-products',
        'critical-data-elements': '.cde-page',
      }[route]
      if (bodySelector && !action) {
        const spacing = await frame.evaluate((root, selector) => {
          const content = root.querySelector(':scope > .marketplace-page-frame__content')
          const wrapper = content.querySelector(selector)
          return {
            gap: wrapper.getBoundingClientRect().top - content.getBoundingClientRect().top,
            sharedGap: parseFloat(getComputedStyle(content).paddingTop),
            wrapperPadding: parseFloat(getComputedStyle(wrapper).paddingTop),
          }
        }, bodySelector)
        expect(spacing.gap).toBe(spacing.sharedGap)
        expect(spacing.wrapperPadding).toBe(0)
      }
      await page.screenshot({ path: testInfo.outputPath(`${width}-${theme}.png`) })
      if (action) {
        if (action === 'Create collection') {
          // Cancelling a dirty draft requires a decision and preserves the catalogue's search.
          await page.locator('#glossary-name').fill('Unsaved Collection layout test')
          await frame.getByRole('button', { name: 'Cancel', exact: true }).click()
          await expect(page.getByText('Discard unsaved changes?', { exact: true })).toBeVisible()
          await page.getByRole('button', { name: 'Continue editing', exact: true }).click()
          await expect(page.locator('#glossary-name')).toHaveValue('Unsaved Collection layout test')
          await frame.getByRole('button', { name: 'Cancel', exact: true }).click()
          await page.getByRole('button', { name: 'Discard changes', exact: true }).click()
          await expect(page.locator('#glossary-search')).toHaveValue('Customer')
          await page.getByRole('button', { name: action, exact: true }).click()
          await expect(page.locator('#glossary-name')).toHaveValue('')
        }
        // Close the untouched inline form before checking the next viewport on the same route.
        await frame.getByRole('button', { name: 'Cancel', exact: true }).click()
        await expect(page.getByRole('button', { name: action, exact: true })).toBeVisible()
      }
    }
    expect(errors).toEqual([])
  })
}

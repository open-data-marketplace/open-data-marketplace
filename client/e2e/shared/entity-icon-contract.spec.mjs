import { readFile, mkdir, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

// Reuse reviewed catalogue fixtures and the existing browser runner; these reads never reach live data.
const responses = {
  ...JSON.parse(
    await readFile(new URL('../fixtures/page-header-responses.json', import.meta.url), 'utf8'),
  ),
  ...JSON.parse(
    await readFile(new URL('../fixtures/hero-responses.json', import.meta.url), 'utf8'),
  ),
}
const measurements = []
test.afterAll(async () => {
  await mkdir(output, { recursive: true })
  await writeFile(path.join(output, 'measurements.json'), JSON.stringify(measurements, null, 2))
})
const before = process.env.ENTITY_ICON_PHASE === 'before'
const output = process.env.E2E_ARTIFACT_DIR ?? '../docs/design/entity-icon-contract/screenshots'
const overview = [
  ['data_product', 'products'],
  ['use_case', 'use-cases'],
  ['data_asset', 'assets'],
  ['glossary', 'glossary'],
  ['critical_data_element', 'critical-data-elements'],
  ['data_domain', 'domains'],
  ['application_domain', 'application-domains'],
  ['tag', 'tags'],
  ['classification', 'classifications'],
]
async function fixtures(page) {
  const state = await uxCatalogue(page)
  await page.route('**/api/**', async (route) => {
    const req = route.request(),
      url = new URL(req.url())
    const key = `${req.method()} ${url.pathname}${url.search}${req.method() === 'POST' ? ' ' + req.postData() : ''}`
    if (url.pathname === '/api/tags' && req.method() === 'GET')
      return route.fulfill({ json: { items: [], total: 0, offset: 0, limit: 8 } })
    if (url.pathname === '/api/glossaries/32/graph') return route.fallback()
    if (url.pathname === '/api/data-products/1/business-terms') {
      const term = responses['GET /api/business-terms/242'].body
      return route.fulfill({
        json: [
          {
            id: 1,
            data_product_id: 1,
            business_term_id: 242,
            business_term_name: term.name,
            business_term_definition: term.definition,
            glossary_id: 32,
            state: 'published',
            pending_retirement: false,
            introduced_revision_id: null,
            retired_revision_id: null,
            created_by_user_id: 61,
            updated_by_user_id: 61,
            row_version: 1,
            created_at: '2026-10-24T12:00:00Z',
            updated_at: '2026-10-24T12:00:00Z',
          },
        ],
      })
    }
    const response = responses[key] ?? responses[`GET ${url.pathname}`]
    if (response) return route.fulfill({ status: response.status, json: response.body })
    return route.fallback()
  })
  return state
}
for (const [entity, route] of overview) {
  test(`entity overview identity: ${entity}`, async ({ page }) => {
    const state = await fixtures(page),
      errors = []
    page.on('pageerror', (e) => errors.push(e.message))
    page.on('console', (message) => {
      // A missing Vue component must fail this gate even when the rest of the page renders.
      if (
        message.type() === 'error' ||
        (message.type() === 'warning' && message.text().includes('[Vue warn]'))
      )
        errors.push(message.text())
    })
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto(`/#${route}`)
    await page.waitForLoadState('networkidle')
    if (entity === 'tag')
      await page.getByRole('button', { name: 'Manage tags', exact: true }).click()
    for (const width of before ? [1440] : [1440, 768, 390]) {
      await page.setViewportSize({
        width,
        height: width === 768 ? 1024 : width === 390 ? 844 : 900,
      })
      const heading =
        entity === 'tag'
          ? page
              .getByRole('dialog')
              .filter({ has: page.getByRole('heading', { name: 'Manage tags', exact: true }) })
          : page.locator('.marketplace-page-header').first()
      await expect(heading).toBeVisible()
      // Tablet actions must leave a readable title measure rather than splitting ordinary words.
      if (width === 768 && entity === 'application_domain')
        expect((await heading.locator('.domains-hero__copy').boundingBox()).width).toBeGreaterThan(
          280,
        )
      if (!before) {
        const mark = heading.locator(`[data-entity-type="${entity}"]`).first()
        await expect(mark).toBeVisible()
        await checkIcon(mark, entity)
        if (entity === 'data_product' && width === 1440)
          await expect(heading).toHaveScreenshot('entity-product-heading-calm-artwork-v8.png', {
            animations: 'disabled',
            maxDiffPixelRatio: 0.002,
          })
      }
      await mkdir(output, { recursive: true })
      await page.screenshot({
        path: path.join(output, `${before ? 'before' : 'after'}-${entity}-${width}.png`),
      })
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
      ).toBeLessThanOrEqual(1)
    }
    if (!before) {
      await page.setViewportSize({ width: 1440, height: 900 })
      // Let the theme controller resolve browser appearance, including light-dark() colors.
      await page.emulateMedia({ colorScheme: 'dark' })
      await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
      const heading =
        entity === 'tag'
          ? page
              .getByRole('dialog')
              .filter({ has: page.getByRole('heading', { name: 'Manage tags', exact: true }) })
          : page.locator('.marketplace-page-header').first()
      await checkIcon(heading.locator(`[data-entity-type="${entity}"]`).first(), entity)
      await page.screenshot({ path: path.join(output, `after-${entity}-dark.png`) })
      if (entity === 'data_product')
        await expect(heading).toHaveScreenshot('entity-product-heading-dark-calm-artwork-v8.png', {
          animations: 'disabled',
          maxDiffPixelRatio: 0.002,
        })
    }
    expect(state.unexpected).toEqual([])
    expect(errors).toEqual([])
  })
}

const expectedIcons = {
  data_product: 'package',
  use_case: 'lightbulb',
  data_asset: 'database',
  glossary: 'book-open',
  critical_data_element: 'shield-check',
  data_domain: 'network',
  application_domain: 'blocks',
  tag: 'tag',
  classification: 'shield',
  business_term: 'book-open',
  user: 'user-round',
}
async function checkIcon(icon, type, glyph = expectedIcons[type]) {
  // Inspect actual resolved theme colors and rendered glyph dimensions, not just registry strings.
  await expect(icon).toHaveAttribute('data-entity-icon', glyph)
  const measured = await icon.evaluate((element) => {
    const css = getComputedStyle(element),
      svg = element.querySelector('svg'),
      r = svg.getBoundingClientRect()
    const rgb = (value) =>
      value
        .match(/[\d.]+/g)
        .slice(0, 3)
        .map(Number)
    const luminance = (value) =>
      rgb(value)
        .map((v) => {
          v /= 255
          return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4
        })
        .reduce((n, v, i) => n + v * [0.2126, 0.7152, 0.0722][i], 0)
    const fg = luminance(css.color),
      bg = luminance(css.backgroundColor)
    return {
      color: css.color,
      background: css.backgroundColor,
      ratio: (Math.max(fg, bg) + 0.05) / (Math.min(fg, bg) + 0.05),
      width: r.width,
      height: r.height,
    }
  })
  expect(measured.width).toBeGreaterThanOrEqual(14)
  expect(measured.height).toBe(measured.width)
  if (measured.background !== 'rgba(0, 0, 0, 0)') expect(measured.ratio).toBeGreaterThanOrEqual(3)
  measurements.push({ type, ...measured })
  return measured
}

for (const [entity, route] of [
  ['data_product', 'products/1'],
  ['data_asset', 'assets/425'],
  ['use_case', 'use-cases/2'],
  ['data_domain', 'domains/11'],
  ['application_domain', 'application-domains/1'],
  ['glossary', 'glossary/32'],
  ['business_term', 'business-terms/242'],
  ['critical_data_element', 'critical-data-elements/13'],
]) {
  test(`entity detail identity: ${entity}`, async ({ page }) => {
    const state = await fixtures(page),
      errors = []
    page.on('pageerror', (e) => errors.push(e.message))
    page.on('console', (message) => {
      // A missing Vue component must fail this gate even when the rest of the page renders.
      if (
        message.type() === 'error' ||
        (message.type() === 'warning' && message.text().includes('[Vue warn]'))
      )
        errors.push(message.text())
    })
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto(`/#${route}`)
    await page.waitForLoadState('networkidle')
    const hero = page.locator('.marketplace-page-header').first()
    // Standard Business Terms inherit the Glossary identity in the detail hero.
    const heroEntity = entity === 'business_term' ? 'glossary' : entity
    const mark = hero.locator(`[data-entity-type="${heroEntity}"]`).first()
    await expect(mark).toBeVisible()
    // The recorded detail is a Column; overview identities use the generic Database glyph.
    await checkIcon(
      mark,
      heroEntity,
      entity === 'data_asset' ? 'column' : expectedIcons[heroEntity],
    )
    await page.screenshot({ path: path.join(output, `detail-${entity}-1440.png`), fullPage: true })
    if (entity === 'data_product') {
      await expect(
        page.locator('.data-assets-table [data-entity-type="data_asset"]').first(),
      ).toBeVisible()
      await page.getByRole('tab', { name: 'Business terms', exact: true }).click()
      await page.screenshot({
        path: path.join(output, 'related-product-business-terms.png'),
        fullPage: true,
      })
    }
    expect(state.unexpected).toEqual([])
    expect(errors).toEqual([])
  })
}

async function mixedResults(page) {
  // Search currently supports eight API entity families; do not fabricate unsupported application/classification results.
  const rows = [
    ['data_product', 1, 'Customer Profile'],
    ['use_case', 2, 'Customer Retention Insights'],
    ['data_asset', 425, 'Customer table'],
    ['domain', 11, 'Customer'],
    ['glossary', 32, 'Workforce'],
    ['critical_data_element', 13, 'Customer Identifier'],
    ['business_term', 242, 'Employee'],
    ['user', 61, 'Marketplace Curator'],
  ].map(([entity_type, id, title]) => ({
    entity_type,
    id,
    title,
    description: 'Deterministic mixed-entity identity fixture.',
    status: 'published',
  }))
  const original = responses['GET /api/search?q=customer'].body
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    if (url.pathname === '/api/search' || url.pathname === '/api/tags/5/results')
      return route.fulfill({
        json: {
          ...original,
          query: url.searchParams.get('q') ?? '',
          results: url.pathname.includes('/tags/')
            ? rows.filter((row) => !['domain', 'user'].includes(row.entity_type))
            : rows,
          total: url.pathname.includes('/tags/') ? 6 : rows.length,
          counts: Object.fromEntries(
            Object.keys(original.counts).map((key) => [
              key,
              url.pathname.includes('/tags/') && ['domains', 'users'].includes(key) ? 0 : 1,
            ]),
          ),
        },
      })
    return route.fallback()
  })
}
test('workspace search-result links use the neutral theme tokens', async ({ page }) => {
  const state = await fixtures(page)
  await mixedResults(page)
  await page.addInitScript(() => localStorage.setItem('marketplace-appearance', 'light'))
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/#search?q=identity')

  const palette = () =>
    page.evaluate(() => {
      const app = document.querySelector('.marketplace-app')
      const resolve = (property) => {
        const probe = document.createElement('span')
        probe.style.color = `var(${property})`
        app.append(probe)
        const color = getComputedStyle(probe).color
        probe.remove()
        return color
      }
      return {
        workspace: app.classList.contains('marketplace-app--workspace'),
        heading: resolve('--fg-heading'),
        link: resolve('--link-color'),
        focus: resolve('--focus-ring'),
      }
    })

  for (const [index, theme] of ['light', 'dark'].entries()) {
    if (index > 0) {
      await page.evaluate((value) => localStorage.setItem('marketplace-appearance', value), theme)
      await page.reload()
    }
    await expect(page.locator('.universal-result-title').first()).toBeVisible()
    const colors = await palette()
    expect(colors.workspace).toBe(true)
    await expect(page.locator('.universal-result-title').first()).toHaveCSS('color', colors.heading)
    await expect(page.locator('.view-all-link').first()).toHaveCSS('color', colors.link)
    const resultTitle = page.locator('.universal-result-title').first()
    await resultTitle.hover()
    await expect(resultTitle).toHaveCSS('color', colors.link)
    await resultTitle.focus()
    await page.keyboard.press('Tab')
    await page.keyboard.press('Shift+Tab')
    await expect(resultTitle).toBeFocused()
    expect(await resultTitle.evaluate((link) => link.matches(':focus-visible'))).toBe(true)
    await expect(resultTitle).toHaveCSS('outline-color', colors.focus)
  }
  expect(state.unexpected).toEqual([])
})
test('mixed search, tag results, responsive navigation and neutral workspace actions', async ({
  page,
}) => {
  const state = await fixtures(page),
    errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(message.text())
  })
  await mixedResults(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  for (const route of ['search?q=identity', 'tags/5']) {
    await page.goto(`/#${route}`)
    await page.waitForLoadState('networkidle')
    const results = page.locator('.universal-result-row, .compact-result-item')
    await expect(results).toHaveCount(route.startsWith('tags') ? 6 : 8)
    for (const type of route.startsWith('tags')
      ? [
          'data_product',
          'use_case',
          'data_asset',
          'glossary',
          'critical_data_element',
          'business_term',
        ]
      : [
          'data_product',
          'use_case',
          'data_asset',
          'data_domain',
          'glossary',
          'critical_data_element',
          'business_term',
          'user',
        ])
      await expect(results.locator(`[data-entity-type="${type}"]`)).toHaveCount(1)
    await page.screenshot({
      path: path.join(
        output,
        route.startsWith('tags') ? 'mixed-tag-results.png' : 'mixed-search-results.png',
      ),
      fullPage: true,
    })
    // Include the shipped Logical Model/Entity/Attribute and Business Rule search families in the reference.
    await expect(page).toHaveScreenshot(
      route.startsWith('tags')
        ? 'entity-tag-results-catalogue-families-v8.png'
        : 'entity-mixed-search-catalogue-families-v8.png',
      { animations: 'disabled', maxDiffPixelRatio: 0.002 },
    )
  }
  await page.goto('/#products')
  await page.waitForLoadState('networkidle')
  const nav = page.getByRole('navigation', { name: 'Primary navigation', exact: true })
  // Primary navigation uses readable text; entity identities remain on their content.
  await expect(nav.locator('.navigation-link[data-nav-id] [data-entity-type]')).toHaveCount(0)
  await expect(nav.getByRole('link', { name: 'Data products', exact: true })).toBeVisible()
  await expect(page.locator('.global-header')).toHaveScreenshot(
    'entity-navigation-grouped-navbar-v5-shared-frame-v7.png',
    {
      animations: 'disabled',
      maxDiffPixelRatio: 0.002,
    },
  )
  const action = page.getByRole('button', { name: 'Create data product', exact: true }).first()
  const palette = await action.evaluate((element) => ({
    actual: getComputedStyle(element).backgroundColor,
    expected: getComputedStyle(document.documentElement).getPropertyValue('--brand-action').trim(),
  }))
  // Creating a draft is a neutral entry action, distinct from final confirmation.
  await expect(action).toHaveAttribute('data-button-variant', 'standard')
  expect(palette.actual).toBe('rgb(255, 255, 255)')
  expect(palette.expected).toBe('#1d4ed8')
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('button', { name: 'Toggle navigation' }).click()
  await expect(nav).toBeVisible()
  // Narrow navigation exposes the full destination list through More.
  await nav.getByRole('button', { name: 'More', exact: true }).click()
  await expect(nav.locator('a[href="#products"]')).toBeVisible()
  await page.screenshot({ path: path.join(output, 'mobile-navigation.png') })
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
  ).toBeLessThanOrEqual(1)
  expect(errors).toEqual([])
  expect(state.unexpected).toEqual([])
})

test('vocabulary graph keeps canonical glyphs and interaction behavior', async ({ page }) => {
  const state = await fixtures(page),
    errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(message.text())
  })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/#glossary/32/graph')
  await expect(page.locator('.graph-node')).toHaveCount(6)
  await expect(page.locator('.graph-node [data-entity-type="business_term"]')).toHaveCount(6)
  await expect(
    page.locator('.graph-node [data-entity-icon="book-open"] path').first(),
  ).toBeAttached()
  await expect(page).toHaveScreenshot('entity-graph-grouped-navbar-v5-shared-frame-v7.png', {
    animations: 'disabled',
    maxDiffPixelRatio: 0.002,
  })
  const graph = page.locator('.graph-viewport'),
    initial = await graph.getAttribute('transform')
  await page.getByRole('button', { name: 'Zoom in', exact: true }).click()
  await expect(graph).not.toHaveAttribute('transform', initial)
  await page.getByRole('button', { name: 'Fit graph to view' }).click()
  await page.locator('.graph-node').first().click()
  await expect(page.locator('.graph-selection')).toBeVisible()
  await page.screenshot({ path: path.join(output, 'graph-selection.png') })
  await page.evaluate(() => (document.documentElement.dataset.theme = 'dark'))
  await page.screenshot({ path: path.join(output, 'graph-dark.png') })
  expect(errors).toEqual([])
  expect(state.unexpected).toEqual([])
})

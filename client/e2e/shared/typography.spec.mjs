import { test, expect } from '../fixtures/browser.mjs'
import { orangeCatalogue } from '../fixtures/orange-theme.mjs'
import { catalogue } from '../fixtures/typography-catalogue.mjs'
import { readFile, readdir } from 'node:fs/promises'
import path from 'node:path'

test('every shared typography token used by the client is defined', async () => {
  // Missing tokens silently change the reading hierarchy; check every Vue/CSS consumer without importing Node into the client.
  const root = path.resolve('src')
  const files = (await readdir(root, { recursive: true })).filter((file) =>
    /\.(vue|css)$/.test(file),
  )
  const sources = await Promise.all(
    files.map(async (file) => [file, await readFile(path.join(root, file), 'utf8')]),
  )
  const definitions = new Set(
    sources.flatMap(([, source]) =>
      [...source.matchAll(/(--[\w-]+)\s*:/g)].map((match) => match[1]),
    ),
  )
  const missing = sources.flatMap(([file, source]) =>
    [...source.matchAll(/var\((--(?:font|line-height)[\w-]*)\s*[,)]/g)]
      .filter((match) => !definitions.has(match[1]))
      .map((match) => `${file}: ${match[1]}`),
  )
  expect(missing).toEqual([])
})

test('Developer portal uses compact panel typography without changing code blocks', async ({
  page,
}, testInfo) => {
  // Integration guidance follows the same panel hierarchy as catalogue details.
  await catalogue(page)
  await page.route('**/api/openapi.json', (route) =>
    route.fulfill({
      json: {
        openapi: '3.1.0',
        info: { version: '1' },
        paths: {
          '/application/data-products': {
            post: {
              operationId: 'stage_product',
              'x-application-reference': {
                id: 'stage-product',
                group: 'products',
                group_title: 'Data Products',
                title: 'Stage a Data Product',
                body: { declaration: 'REPLACE_WITH_ODPS_DECLARATION', confirmed: true },
              },
              'x-access': {
                alternatives: [
                  {
                    caller: 'external_application',
                    domain_scope: 'Exact Data Domain.',
                    permissions: ['data_product_create_publication_draft'],
                  },
                ],
              },
              parameters: [
                {
                  name: 'Idempotency-Key',
                  in: 'header',
                  required: true,
                  schema: { type: 'string' },
                },
              ],
              responses: { 202: { description: 'Ownership pending' } },
            },
            get: {
              operationId: 'list_products',
              'x-application-reference': {
                id: 'list-products',
                group: 'products',
                group_title: 'Data Products',
                title: 'List Data Products',
              },
              'x-access': {
                alternatives: [
                  {
                    caller: 'external_application',
                    domain_scope: 'Exact Data Domain.',
                    permissions: ['data_product_get'],
                  },
                ],
              },
              responses: {
                200: {
                  description: 'OK',
                  content: { 'application/json': { schema: { type: 'object' } } },
                },
              },
            },
          },
        },
      },
    }),
  )
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  for (const width of [1440, 1920, 768, 390]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height: width === 1920 ? 1080 : 900 })
      await page.emulateMedia({ colorScheme: theme })
      await page.goto('/#developer-portal')
      const overview = page.locator('.developer-portal__overview')
      await expect(overview).toBeVisible()
      for (const heading of await overview.locator('h2').all()) {
        await expect(heading).toHaveCSS('font-size', '19px')
        await expect(heading).toHaveCSS('font-weight', '600')
      }
      for (const paragraph of await overview.locator('p').all()) {
        await expect(paragraph).toHaveCSS('font-size', '14px')
        await expect(paragraph).toHaveCSS('font-weight', '400')
      }
      await page.screenshot({
        path: testInfo.outputPath(`overview-${width}-${theme}.png`),
        fullPage: true,
      })
      await page.getByRole('button', { name: 'Open quickstart', exact: true }).click()
      const guide = page.locator('.developer-quickstart')
      await expect(page.locator('#developer-quickstart-heading')).toBeFocused()
      for (const heading of await guide.locator('h2,h3').all()) {
        await expect(heading).toHaveCSS(
          'font-size',
          (await heading.evaluate((el) => el.tagName)) === 'H2' ? '19px' : '16px',
        )
        await expect(heading).toHaveCSS('font-weight', '600')
      }
      for (const paragraph of await guide.locator('p').all()) {
        await expect(paragraph).toHaveCSS('font-size', '14px')
        await expect(paragraph).toHaveCSS('font-weight', '400')
      }
      // The request and response retain their existing reading size and wrapping.
      for (const block of await guide.locator('pre').all()) {
        await expect(block).toHaveCSS('font-size', '14px')
        await expect(block).toHaveCSS('font-weight', '400')
        await expect(block).toHaveCSS('line-height', '21px')
        await expect(block).toHaveCSS('white-space', 'pre-wrap')
      }
      // Publishing guidance is now an available, bookmarkable guide rather than a disabled placeholder.
      await expect(guide.getByRole('link', { name: 'Publish a Data Product' })).toHaveAttribute(
        'href',
        '#developer-portal?section=guides&guide=publish-product',
      )
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBe(0)
      await page.screenshot({
        path: testInfo.outputPath(`guides-${width}-${theme}.png`),
        fullPage: true,
      })
      await page.getByRole('button', { name: 'API reference', exact: true }).click()
      const reference = page.locator('.developer-reference')
      await expect(reference.locator('[data-reference-response]')).toBeVisible()
      await expect(page.locator('#developer-reference-operation')).toHaveCSS('font-size', '19px')
      await expect(page.locator('#developer-reference-operation')).toHaveCSS('font-weight', '600')
      await expect(reference.getByRole('heading', { name: 'Authentication' })).toHaveCSS(
        'font-size',
        '16px',
      )
      for (const paragraph of await reference.locator('article p').all()) {
        await expect(paragraph).toHaveCSS('font-size', '14px')
        await expect(paragraph).toHaveCSS('font-weight', '400')
      }
      for (const block of await reference.locator('.developer-reference__examples pre').all()) {
        await expect(block).toHaveCSS('font-size', '13px')
        await expect(block).toHaveCSS('font-weight', '400')
        await expect(block).toHaveCSS('line-height', '19.5px')
        await expect(block).toHaveCSS('white-space', width <= 1120 ? 'pre-wrap' : 'pre')
      }
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBe(0)
      await page.screenshot({
        path: testInfo.outputPath(`reference-${width}-${theme}.png`),
        fullPage: true,
      })
    }
  }
  expect(errors).toEqual([])
})

// Recorded catalogue reads exercise actual Vue pages without requiring an account or writing records.
const cases = [
  'products',
  'products/1',
  'domains',
  'domains/11',
  'application-domains',
  'application-domains/1',
  'use-cases',
  'use-cases/2',
  'glossary',
  'glossary/32',
  'business-terms',
  'business-terms/242',
  'assets',
  'assets/425',
  'critical-data-elements',
  'critical-data-elements/13',
  'classifications',
  'tags',
  'tags/5',
  'search?q=customer',
  'business-layer',
  'data-use-contracts',
  'users',
  'users/61',
  'products/create',
  'products/1/edit',
  'use-cases/create',
  'glossary/32/edit',
  'admin/domains',
  'my-tasks',
  'logical-data-models',
  'business-rules',
  'data-quality',
  'data-quality/checks',
]

const filterHeadings = ['.marketplace-filter-panel__heading h2', '.filters-heading h2'].join(',')
const panelHeadings = [
  '.uc-section-header h2',
  '.strategy-panel h2',
  '.bv-card__header h2',
  '.domain-discovery-card__header h2',
  '.domain-discovery-card__identity h2',
  '.business-term-content-card h2',
  '.glossary-terms-heading h2',
  '.tags-overview__heading h2',
  '.classification-definition .classification-heading h2',
].join(',')

for (const route of cases) {
  test(`Product typography roles: ${route}`, async ({ page }, testInfo) => {
    test.setTimeout(120000)
    await catalogue(page)
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    for (const width of [1440, 1920, 768, 390]) {
      for (const theme of ['light', 'dark']) {
        await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 })
        await page.emulateMedia({ colorScheme: theme })
        await page.goto(`/#${route}`)
        const heading = page
          .locator(
            '.marketplace-page-header h1,.marketplace-page-frame__compact-identity h1,.search-results-hero h1',
          )
          .first()
        await expect(heading).toBeVisible({ timeout: 15000 })
        // Advance fixture timers so debounced reads settle before checking or capturing content.
        await page.clock.runFor(1200)
        await page.waitForLoadState('networkidle')
        await page.evaluate(() => document.fonts.ready)
        if (route === 'logical-data-models') {
          await expect(
            page.getByText('Logical Data Model actions could not be loaded.', { exact: false }),
          ).toHaveCount(0)
          await expect(page.locator('.logical-models__results')).toBeVisible()
        }
        const compactTitle = route === 'business-terms/242' || width <= 720
        await expect(heading).toHaveCSS('font-size', compactTitle ? '24px' : '32px')
        await expect(heading).toHaveCSS('font-weight', '700')
        // The flat create heading uses the workspace heading color, without the entity hero wash.
        const titleColor = route === 'products/create' ? 'rgb(16, 38, 74)' : 'rgb(16, 24, 32)'
        await expect(heading).toHaveCSS(
          'color',
          theme === 'light' ? titleColor : 'rgb(245, 247, 245)',
        )
        // Comparable filter and content roles share emphasis even when their surrounding layout differs.
        for (const element of await page.locator(filterHeadings).all()) {
          await expect(element).toHaveCSS('font-size', '15px')
          await expect(element).toHaveCSS('font-weight', '600')
        }
        for (const element of await page.locator(panelHeadings).all()) {
          const compactPanel = route === 'business-terms/242'
          await expect(element).toHaveCSS('font-size', compactPanel ? '16px' : '19px')
          await expect(element).toHaveCSS('font-weight', '600')
        }
        for (const element of await page
          .locator(
            '.marketplace-table thead th,.term-relationships__table thead th,.data-quality__table thead th,.bv-table thead th',
          )
          .all()) {
          await expect(element).toHaveCSS('font-size', '12px')
          await expect(element).toHaveCSS('font-weight', '600')
        }
        if (route === 'products')
          await expect(page.locator('.data-products-table tbody tr').first()).toBeVisible()
        if (route === 'use-cases/2') {
          await expect(page.locator('.use-case-detail__description')).toHaveCSS('font-size', '16px')
          await expect(page.locator('.use-case-detail__objective dd')).toHaveCSS(
            'font-size',
            '16px',
          )
        }
        expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBe(0)
        await expect(
          page.getByRole('heading', { name: 'Page not found', exact: true }),
        ).toHaveCount(0)
        await page.screenshot({
          path: testInfo.outputPath(`${width}-${theme}.png`),
          fullPage: true,
        })
      }
    }
    expect(errors).toEqual([])
  })
}

test('supporting text and warning badges retain normal-text contrast in both themes', async ({
  page,
}) => {
  // Probe semantic roles in the mounted workspace so scoped aliases and real theme surfaces participate.
  await orangeCatalogue(page)
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await page.goto('/#products/1')
    await expect(page.locator('.marketplace-page-header h1')).toBeVisible()
    const ratios = await page.locator('.marketplace-app--workspace').evaluate((workspace) => {
      const probe = document.createElement('span')
      workspace.append(probe)
      const luminance = (rgb) => {
        const values = rgb
          .match(/[\d.]+/g)
          .slice(0, 3)
          .map(Number)
          .map((v) => {
            const channel = v / 255
            return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4
          })
        return values.reduce(
          (sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index],
          0,
        )
      }
      const contrast = (foreground, background) => {
        probe.style.color = `var(${foreground})`
        probe.style.backgroundColor = `var(${background})`
        const style = getComputedStyle(probe)
        const a = luminance(style.color),
          b = luminance(style.backgroundColor)
        return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)
      }
      const result = [
        contrast('--fg-muted', '--bg-surface'),
        contrast('--fg-muted', '--bg-canvas'),
        contrast('--status-warning', '--status-warning-bg'),
      ]
      probe.remove()
      return result
    })
    for (const ratio of ratios) expect(ratio).toBeGreaterThanOrEqual(4.5)
  }
})

test('loading, empty, error and recovery text keeps the same hierarchy in both themes', async ({
  page,
}, testInfo) => {
  // Hold and fail only fixture reads; the real recovery controls still drive each visible state.
  const state = await catalogue(page)
  for (const width of [1440, 390]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height: 900 })
      await page.emulateMedia({ colorScheme: theme })
      state.failProducts = true
      state.emptyProducts = false
      await page.goto('/#products')
      // Re-entering the same hash preserves the mounted catalogue; reload to exercise a new initial-read outcome.
      await page.reload()
      const retry = page.getByRole('button', { name: 'Retry', exact: true })
      await expect(retry).toBeVisible()
      await expect(page.locator('.retry-notice p')).toHaveCSS('font-size', '14px')
      await retry.hover()
      await retry.focus()
      await expect(retry).toBeFocused()
      await page.screenshot({
        path: testInfo.outputPath(`error-focus-${width}-${theme}.png`),
        fullPage: true,
      })
      state.failProducts = false
      state.holdProducts = true
      await retry.click()
      await expect(
        page.getByRole('status').filter({ hasText: 'Loading data products' }),
      ).toBeVisible()
      await page.screenshot({
        path: testInfo.outputPath(`loading-${width}-${theme}.png`),
        fullPage: true,
      })
      state.emptyProducts = true
      state.holdProducts = false
      state.pending.splice(0).forEach((resolve) => resolve())
      const emptyHeading = page.getByRole('heading', { name: 'No data products yet' })
      await expect(emptyHeading).toHaveCSS('font-size', '19px')
      await expect(emptyHeading).toHaveCSS('font-weight', '600')
      const emptyDescription = page.locator('.data-products-state p')
      await expect(emptyDescription).toHaveCSS('font-size', '14px')
      await expect(emptyDescription).toHaveCSS('font-weight', '400')
      const emptyPanel = page.locator('.data-products-state')
      await expect(emptyPanel).toHaveCSS('padding-top', width <= 720 ? '16px' : '24px')
      await expect(emptyPanel).toHaveCSS('row-gap', '8px')
      await expect(emptyPanel).toHaveCSS('justify-items', 'start')
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBe(0)
      await page.screenshot({
        path: testInfo.outputPath(`empty-${width}-${theme}.png`),
        fullPage: true,
      })
    }
  }
})

test('Domain creation keeps the shared title scale and readable form labels', async ({
  page,
}, testInfo) => {
  // Open and leave the existing editor without submitting a Domain or altering the catalogue.
  await catalogue(page)
  for (const width of [1440, 768, 390]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height: 1000 })
      await page.emulateMedia({ colorScheme: theme })
      await page.goto('/#admin/domains')
      await page.getByRole('button', { name: 'Create new domain', exact: true }).click()
      const title = page.locator('#create-domain-title')
      await expect(title).toBeVisible()
      await expect(title).toHaveCSS('font-size', width <= 720 ? '24px' : '32px')
      await expect(page.locator('.domain-form-card-header h2')).toHaveCSS('font-weight', '600')
      const name = page.getByRole('textbox', { name: /^Name/ })
      await name.focus()
      await expect(name).toBeFocused()
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBe(0)
      await page.screenshot({
        path: testInfo.outputPath(`editor-${width}-${theme}.png`),
        fullPage: true,
      })
      await page.getByRole('button', { name: 'Cancel', exact: true }).click()
      await expect(
        page.getByRole('button', { name: 'Create new domain', exact: true }),
      ).toBeVisible()
    }
  }
})

test('relationship graph captions fit their surfaces and preserve inspection', async ({
  page,
}, testInfo) => {
  // Exercise the shipped graph, its zoom controls and term selection in both catalogue themes.
  await catalogue(page)
  for (const width of [1440, 390]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height: 1000 })
      await page.emulateMedia({ colorScheme: theme })
      await page.goto('/#glossary/32/graph')
      await expect(page.locator('.graph-node')).toHaveCount(6)
      for (const label of await page.locator('.graph-node__label,.graph-predicate text').all())
        await expect(label).toHaveCSS('font-size', '13px')
      const clipping = await page.locator('.graph-predicate').evaluateAll(
        (groups) =>
          groups.filter((group) => {
            const text = group.querySelector('text'),
              rect = group.querySelector('rect')
            return text && rect && text.getBBox().width > rect.getBBox().width
          }).length,
      )
      expect(clipping).toBe(0)
      const graph = page.locator('.graph-viewport'),
        initial = await graph.getAttribute('transform')
      await page.getByRole('button', { name: 'Zoom in', exact: true }).click()
      await expect(graph).not.toHaveAttribute('transform', initial)
      await page.getByRole('button', { name: 'Fit graph to view' }).click()
      await page.getByRole('button', { name: 'Readable view', exact: true }).click()
      const effectiveSize = await page
        .locator('.graph-node__label')
        .first()
        .evaluate((element) => {
          const matrix = element.getScreenCTM()
          return parseFloat(getComputedStyle(element).fontSize) * Math.hypot(matrix.a, matrix.b)
        })
      expect(effectiveSize).toBeGreaterThanOrEqual(13)
      await page.locator('.graph-node').first().click()
      await expect(page.locator('.graph-selection')).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBe(0)
      await page.screenshot({
        path: testInfo.outputPath(`graph-${width}-${theme}.png`),
        fullPage: true,
      })
    }
  }
})

test('quality chart captions remain readable in narrow panels and dialogs', async ({
  page,
}, testInfo) => {
  // Check the screen transform as well as CSS size: an SVG viewBox must not shrink 13px captions.
  await catalogue(page)
  for (const width of [1440, 390]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height: 900 })
      await page.emulateMedia({ colorScheme: theme })
      await page.goto('/#assets/425?tab=data-quality')
      const scoreLabel = page
        .locator('.asset-quality-trend:not(.asset-quality-trend--compact) svg text')
        .first()
      await expect(scoreLabel).toBeVisible()
      const effectiveSize = (element) => {
        const matrix = element.getScreenCTM()
        return parseFloat(getComputedStyle(element).fontSize) * Math.hypot(matrix.a, matrix.b)
      }
      expect(await scoreLabel.evaluate(effectiveSize)).toBeGreaterThanOrEqual(13)
      await page.goto('/#data-quality/checks')
      const trigger = page.getByRole('button', { name: 'Customer ID completeness', exact: true })
      await expect(trigger).toBeVisible()
      await trigger.click()
      const dialog = page.getByRole('dialog')
      await expect(dialog).toBeVisible()
      const label = dialog.locator('.check-trend--expanded svg text').first()
      await expect(label).toBeVisible()
      expect(await label.evaluate(effectiveSize)).toBeGreaterThanOrEqual(13)
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBe(0)
      await page.screenshot({
        path: testInfo.outputPath(`chart-${width}-${theme}.png`),
        fullPage: true,
      })
      await page.keyboard.press('Escape')
      await expect(dialog).toHaveCount(0)
      await expect(trigger).toBeFocused()
    }
  }
})

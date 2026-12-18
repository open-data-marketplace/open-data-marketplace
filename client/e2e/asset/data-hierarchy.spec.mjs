import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'
import { sourceOverview } from '../fixtures/sourceOverview.mjs'
import { aggregateFixture } from '../../src/components/data_quality/qualityFixtures.ts'

// Real pages consume a deterministic API path so visual checks never mutate the development catalogue.
const nodes = [
  { id: 300, type: 'source_system', label: 'Source system', name: 'Enterprise Unity Catalog demo' },
  { id: 301, type: 'catalog', label: 'Catalog', name: 'banking_data_reference' },
  { id: 302, type: 'schema', label: 'Schema', name: 'bank_reference_core' },
  { id: 303, type: 'table', label: 'Table', name: 'reference_mortgage_portfolio_banking_product' },
  { id: 304, type: 'column', label: 'Column', name: 'product_code' },
]

async function catalogue(page, columnOverview) {
  // Reuse shell fixtures while checking that the hierarchy adds no parent endpoint requests.
  const { unexpected } = await uxCatalogue(page)
  const requests = []
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname.replace('/api/public/', '/api/')
    const json = (body) => route.fulfill({ json: body })
    if (path === '/api/config/public')
      return json({
        access_mode: 'public',
        authentication_enabled: true,
        registration_enabled: false,
      })
    if (path === '/api/auth/session') return json(null)
    if (path === '/api/authorization/capabilities')
      return json({ resource_type: url.searchParams.get('resource_type'), read: true, edit: false })
    const match = /^\/api\/assets\/(30[1-4])$/.exec(path)
    if (match) {
      requests.push(path)
      const originalNode = nodes.find((item) => item.id === Number(match[1]))
      const node =
        originalNode.id === 302 && columnOverview?.containerCode
          ? {
              ...originalNode,
              type: columnOverview.containerCode,
              label: columnOverview.containerCode === 'database' ? 'Database' : 'Schema',
            }
          : originalNode
      return json({
        id: node.id,
        asset_type_id: node.id,
        name: node.name,
        display_name: null,
        description:
          columnOverview?.description ?? 'Physical data used for mortgage portfolio reporting.',
        status: 'active',
        origin: 'discovered',
        source_system_id: 300,
        source_system: {
          id: 300,
          name: nodes[0].name,
          code: 'demo',
          source_type: 'unity_catalog',
          is_active: true,
        },
        external_id: null,
        external_qualified_name: `display-only://${node.name}`,
        external_url: null,
        metadata_json: null,
        created_at: '2026-11-01T12:00:00Z',
        updated_at: '2026-11-01T12:00:00Z',
        asset_type: { id: node.id, code: node.type, name: node.label },
        attributes: { items: columnOverview?.attributes ?? [], missing_required_codes: [] },
        data_products: [],
        ownership: columnOverview?.ownership ?? { effective: null, conflicts: [] },
        hierarchy: nodes
          .slice(0, nodes.findIndex((item) => item.id === node.id) + 1)
          .map((item) => ({
            ...(item.id === node.id ? node : item),
            is_current: item.id === node.id,
          })),
      })
    }
    if (/^\/api\/assets\/30[1-4]\/business-terms$/.test(path))
      return json(path.includes('/304/') ? (columnOverview?.linkedTerms ?? []) : [])
    if (/^\/api\/assets\/30[1-4]\/relationships$/.test(path)) return json({ items: [], total: 0 })
    if (/^\/api\/assets\/30[1-4]\/data-quality\/aggregate$/.test(path))
      return json(aggregateFixture())
    if (path === '/api/classifications/effective/batch')
      return json(
        route
          .request()
          .postDataJSON()
          .targets.map((target) => ({
            ...target,
            effective_classification: { code: 'UNCLASSIFIED', rank: null },
            direct_classification: null,
            inherited_from: [],
            is_inherited: false,
          })),
      )
    if (/^\/api\/tags\/entities\/data_asset\/\d+\/permissions$/.test(path))
      return json({ can_assign: false, contexts: [] })
    if (/^\/api\/tags\/entities\/data_asset\/\d+$/.test(path)) return json({ items: [], total: 0 })
    if (/^\/api\/comments\/entities\/data_asset\/\d+$/.test(path))
      return json({
        items: [],
        total: 0,
        comment_count: 0,
        viewer_id: null,
        viewer_name: null,
        can_post: false,
      })
    return route.fallback()
  })
  return { unexpected, requests }
}

test('hierarchy matches physical paths, keyboard navigation, responsive placement and themes', async ({
  page,
}, testInfo) => {
  // Inspect the same column in wide, tablet and mobile layouts in both supported themes.
  const { unexpected, requests } = await catalogue(page)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const [width, height] of [
      [1440, 900],
      [1920, 1080],
      [1024, 768],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      await page.goto('/#assets/304')
      const card = page.getByRole('article', { name: 'Data hierarchy', exact: true })
      await expect(card.locator('li')).toHaveCount(5)
      await expect(card.locator('[aria-current="page"]')).toContainText('product_codeCurrent')
      await expect(card.locator('a')).toHaveCount(4)
      const colors = await card.locator('.asset-hierarchy__icon').evaluateAll((nodes) =>
        nodes.map((node) => ({
          entity: node.dataset.entityType,
          color: getComputedStyle(node).color,
          background: getComputedStyle(node).backgroundColor,
        })),
      )
      expect(colors[0].entity).toBe('source_system')
      expect(
        colors
          .slice(1)
          .every(
            (icon) =>
              icon.entity === 'data_asset' &&
              icon.color === colors[1].color &&
              icon.background === colors[1].background,
          ),
      ).toBe(true)
      expect(colors[0].color).not.toBe(colors[1].color)
      expect(colors[0].background).not.toBe(colors[1].background)

      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      // Responsive navigation measures its links asynchronously after viewport/theme changes.
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth > innerWidth))
        .toBe(false)
      const geometry = await card.evaluate((element) => {
        const rail = element.parentElement
        const quality = rail.querySelector('.data-quality-card')
        const bounds = element.getBoundingClientRect()
        const names = [...element.querySelectorAll('.asset-hierarchy__name')]
        // Current identifies the whole Asset, so its badge sits centred at the identity's right edge.
        const identity = element
          .querySelector('[aria-current="page"] .asset-hierarchy__identity')
          .getBoundingClientRect()
        const badge = element.querySelector('.asset-hierarchy__badge').getBoundingClientRect()
        return {
          badgeCentered:
            Math.abs(badge.top + badge.height / 2 - identity.top - identity.height / 2) < 1,
          badgeInset: identity.right - badge.right,
          first: rail.firstElementChild === element,
          aboveQuality: bounds.bottom <= quality.getBoundingClientRect().top,
          fits: names.every((name) => name.getBoundingClientRect().right <= bounds.right),
          // Every connector follows the centreline of its two adjacent physical Asset icons.
          arrowsCentered: [...element.querySelectorAll('.asset-hierarchy__connector svg')].every(
            (arrow) => {
              const center = (node) => {
                const rect = node.getBoundingClientRect()
                return rect.left + rect.width / 2
              }
              const row = arrow.closest('li')
              return (
                Math.abs(center(arrow) - center(row.querySelector('.asset-hierarchy__icon'))) < 1 &&
                Math.abs(
                  center(arrow) -
                    center(row.nextElementSibling.querySelector('.asset-hierarchy__icon')),
                ) < 1
              )
            },
          ),
          scroll: document.documentElement.scrollWidth > innerWidth,
          stacked:
            bounds.top >=
            document.querySelector('.asset-detail-overview__main').getBoundingClientRect().bottom,
        }
      })
      expect(geometry.first && geometry.aboveQuality && geometry.fits).toBe(true)
      expect(geometry.arrowsCentered).toBe(true)
      expect(geometry.badgeCentered).toBe(true)
      expect(geometry.badgeInset).toBeGreaterThan(0)
      expect(geometry.badgeInset).toBeLessThanOrEqual(8)
      expect(geometry.scroll, `page overflow at ${width}x${height} ${theme}`).toBe(false)
      if (width <= 1024) expect(geometry.stacked).toBe(true)
      await page.screenshot({
        path: testInfo.outputPath(`column-${width}-${theme}.png`),
        fullPage: true,
      })
      if (width === 1440) await card.screenshot({ path: testInfo.outputPath(`card-${theme}.png`) })
    }
  }
  const card = page.getByRole('article', { name: 'Data hierarchy', exact: true })
  const table = card.getByRole('link', { name: /reference_mortgage_portfolio/ })
  await table.focus()
  await expect(table).toBeFocused()
  expect(await table.evaluate((element) => getComputedStyle(element).outlineStyle)).toBe('solid')
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/#assets\/303$/)
  await expect(card.locator('li')).toHaveCount(4)
  await card.getByRole('link', { name: /banking_data_reference/ }).click()
  await expect(page).toHaveURL(/#assets\/301$/)
  await expect(card.locator('li')).toHaveCount(2)
  await expect(card.locator('[aria-current="page"]')).toContainText('banking_data_reference')
  await page.screenshot({ path: testInfo.outputPath('catalog-mobile-dark.png'), fullPage: true })
  expect(requests).toContain('/api/assets/303')
  expect(unexpected).toEqual([])
  expect(errors).toEqual([])
})

test('Source System overview shows its single current root', async ({ page }, testInfo) => {
  // Root-resource navigation uses the existing Source System page without inventing an Asset ID.
  const { unexpected } = await sourceOverview(page)
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const [width, height] of [
      [1440, 900],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      await page.goto('/#admin/technical-metadata/source-systems/1')
      const card = page.getByRole('article', { name: 'Data hierarchy', exact: true })
      await expect(card.locator('li')).toHaveCount(1)
      await expect(card.locator('[aria-current="page"]')).toContainText('Current')
      await expect(card.locator('a')).toHaveCount(0)
      await expect(page.locator('.app-breadcrumb__label')).toHaveText([
        'Home',
        'Source systems',
        'Marketplace Database',
      ])
      expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(
        false,
      )
      await page.screenshot({
        path: testInfo.outputPath(`source-${width}-${theme}.png`),
        fullPage: true,
      })
    }
  }
  expect(unexpected).toEqual([])
})

test('asset hero breadcrumb shares the card path and keeps overflow ancestors keyboard accessible', async ({
  page,
}, testInfo) => {
  // The hero consumes the same response as the unchanged card, including long technical names.
  const { unexpected } = await catalogue(page)
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const [width, height] of [
      [1920, 1080],
      [1440, 900],
      [1024, 768],
      [768, 1024],
      [390, 844],
      [320, 844],
    ]) {
      await page.setViewportSize({ width, height })
      await page.goto('/#assets/304')
      const breadcrumb = page.getByRole('navigation', { name: 'Breadcrumb', exact: true })
      await expect(breadcrumb.locator('[aria-current="page"]')).toHaveText('product_code')
      await expect(breadcrumb.locator('.app-breadcrumb__item').first()).toHaveText('Home')
      await expect(breadcrumb.locator('.app-breadcrumb__item').nth(1)).toHaveText('Data assets')
      await expect(breadcrumb.locator('.app-breadcrumb__item').nth(-2)).toContainText(nodes[3].name)
      await expect(breadcrumb.locator('[aria-current="page"]')).not.toHaveAttribute('href')
      // Breadcrumb ancestors expand after the responsive width measurement completes.
      if (width >= 1440)
        await expect
          .poll(() =>
            breadcrumb.locator('.app-breadcrumb__item .app-breadcrumb__label').allTextContents(),
          )
          .toEqual(['Home', 'Data assets', ...nodes.slice(1).map((node) => node.name)])
      const labels = await breadcrumb
        .locator('.app-breadcrumb__item .app-breadcrumb__label')
        .allTextContents()
      const hidden = await breadcrumb.locator('.app-breadcrumb__menu a').allTextContents()
      expect(nodes.slice(1).every((node) => [...labels, ...hidden].includes(node.name))).toBe(true)
      await expect(breadcrumb).not.toContainText(nodes[0].name)
      // Visible levels and collapsed ancestors retain the same type-specific icons as the card.
      for (const node of nodes.slice(1)) {
        const level = breadcrumb.getByText(node.name, { exact: true }).locator('..')
        await expect(level.locator('.entity-icon')).toHaveAttribute(
          'data-entity-icon',
          node.type === 'source_system' ? 'server' : node.type,
        )
      }
      if (width >= 1440)
        expect(labels).toEqual(['Home', 'Data assets', ...nodes.slice(1).map((node) => node.name)])
      // Wait for the shared navigation to settle before checking the breadcrumb's page overflow.
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth > innerWidth))
        .toBe(false)
      const bounds = await breadcrumb.evaluate((element) => {
        const rect = element.getBoundingClientRect()
        const title = document.querySelector('h1').getBoundingClientRect()
        return {
          fits: rect.right <= innerWidth && rect.left >= 0,
          above: rect.bottom <= title.top,
          height: rect.height,
          overflow: document.documentElement.scrollWidth > innerWidth,
          aligned: [...element.querySelectorAll('.app-breadcrumb__item')].every(
            (item) =>
              item.getBoundingClientRect().right <= rect.right &&
              item.querySelector('[title]').getBoundingClientRect().right <=
                item.getBoundingClientRect().right,
          ),
        }
      })
      expect(bounds.fits && bounds.above).toBe(true)
      expect(bounds.aligned).toBe(true)
      expect(bounds.overflow, `breadcrumb page overflow at ${width} ${theme}`).toBe(false)
      expect(bounds.height).toBeLessThan(width <= 360 ? 100 : 60)
      const table = breadcrumb.getByRole('link', { name: nodes[3].name, exact: true })
      await expect(table).toHaveAttribute('title', nodes[3].name)
      await page.screenshot({
        path: testInfo.outputPath(`hero-${width}-${theme}.png`),
        fullPage: true,
      })
    }
  }
  const breadcrumb = page.getByRole('navigation', { name: 'Breadcrumb', exact: true })
  const disclosure = breadcrumb.locator('summary')
  await disclosure.focus()
  await page.keyboard.press('Enter')
  await expect(breadcrumb.locator('details')).toHaveAttribute('open', '')
  await page.keyboard.press('Tab')
  await expect(breadcrumb.getByRole('link', { name: nodes[1].name, exact: true })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(disclosure).toBeFocused()
  await expect(breadcrumb.locator('details')).not.toHaveAttribute('open')
  await disclosure.press('Enter')
  const ancestorLink = breadcrumb.getByRole('link', { name: nodes[1].name, exact: true })
  expect(
    await ancestorLink.evaluate((element) => {
      const rect = element.getBoundingClientRect()
      return (
        document
          .elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2)
          ?.closest('a') === element
      )
    }),
  ).toBe(true)
  await page.screenshot({ path: testInfo.outputPath('overflow-mobile-dark.png'), fullPage: true })
  await breadcrumb.getByRole('link', { name: nodes[1].name, exact: true }).focus()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/#assets\/301$/)
  await expect(breadcrumb.locator('[aria-current="page"]')).toHaveText(nodes[1].name)
  await expect(breadcrumb.locator('.app-breadcrumb__item .app-breadcrumb__label')).toHaveText([
    'Home',
    'Data assets',
    nodes[1].name,
  ])
  await page.goto('/#assets/304')
  await breadcrumb.getByRole('link', { name: nodes[3].name, exact: true }).click()
  await expect(page).toHaveURL(/#assets\/303$/)
  await expect(breadcrumb.locator('[aria-current="page"]')).toHaveText(nodes[3].name)
  await expect(breadcrumb).not.toContainText('product_code')
  expect(unexpected).toEqual([])
})

test('source catalogue hero keeps a single physical root', async ({ page }, testInfo) => {
  // The read-only source page shares the physical breadcrumb without changing its facts or hero.
  const { unexpected } = await uxCatalogue(page)
  await page.route('**/api/source-systems/300', (route) =>
    route.fulfill({
      json: {
        id: 300,
        name: nodes[0].name,
        source_type: 'unity_catalog',
        is_active: true,
        application_domain_id: null,
      },
    }),
  )
  for (const [width, height] of [
    [1440, 900],
    [390, 844],
  ]) {
    await page.setViewportSize({ width, height })
    await page.goto('/#source-systems/300')
    await expect(page.locator('.app-breadcrumb__label')).toHaveText([
      'Home',
      'Source systems',
      nodes[0].name,
    ])
    await expect(page.locator('.app-breadcrumb [aria-current="page"]')).toHaveText(nodes[0].name)
    await expect(page.getByRole('heading', { name: nodes[0].name, exact: true })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false)
    await page.screenshot({
      path: testInfo.outputPath(`catalogue-source-${width}.png`),
      fullPage: true,
    })
  }
  expect(unexpected).toEqual([])
})

// Compare the column overview with the approved sleek-content mockup while preserving the right rail.
for (const [width, height, theme] of [
  [1448, 1086, 'light'],
  [1920, 1080, 'light'],
  [768, 1024, 'light'],
  [390, 844, 'light'],
  [1448, 1086, 'dark'],
  [390, 844, 'dark'],
])
  test(`column overview mockup ${width} ${theme}`, async ({ page }, testInfo) => {
    await catalogue(page, {
      description: 'Batch that loaded the source record.',
      linkedTerms: [
        {
          business_term_id: 137,
          name: 'Account Balance',
          glossary_name: 'Savings & Banking',
          definition: 'The monetary amount recorded for a bank account at a specified time.',
        },
      ],
      attributes: [
        ['data_type', 'LONG'],
        ['native_type', 'bigint'],
        ['nullable', false],
        ['precision', null],
        ['scale', null],
      ].map(([code, value], index) => ({
        attribute_type: {
          id: index + 1,
          code,
          name: code,
          asset_type_id: 304,
          data_type: typeof value === 'boolean' ? 'boolean' : 'string',
          is_required: false,
          is_multi_value: false,
        },
        value,
      })),
    })
    await page.setViewportSize({ width, height })
    await page.emulateMedia({ colorScheme: theme })
    await page.goto('/#assets/304')
    const main = page.locator('.asset-detail-overview__main')
    await expect(
      main.getByRole('heading', { name: 'About this column', exact: true }),
    ).toBeVisible()
    await expect(main.locator('.asset-column-facts')).toContainText('Not nullable')
    await expect(main.locator('.asset-column-facts > div')).toHaveCount(3)
    // A linked Term exposes its business context in a single keyboard-operable row.
    const terms = main.getByRole('region', { name: 'Linked business terms' })
    const term = terms.getByRole('link', { name: /Account Balance/ })
    // Each title starts at the same offset within its own Overview card.
    const titleOffset = (card) =>
      card.evaluate((element) => {
        const cardBox = element.getBoundingClientRect()
        const titleBox = element.querySelector('h2').getBoundingClientRect()
        return [titleBox.x - cardBox.x, titleBox.y - cardBox.y]
      })
    const linkedTitle = await titleOffset(terms)
    for (const card of [
      main.locator('.asset-detail-product-card'),
      main.locator('.asset-column-comments'),
    ]) {
      const expected = await titleOffset(card)
      expect(linkedTitle[0]).toBeCloseTo(expected[0], 0)
      expect(linkedTitle[1]).toBeCloseTo(expected[1], 0)
    }
    await expect(term).toContainText('Savings & Banking')
    await expect(term).toContainText('The monetary amount recorded for a bank account')
    await expect(term).toHaveAttribute('href', '#business-terms/137')
    // Both book icons follow the shared Business Term palette in light and dark themes.
    const termIcons = terms.locator('[data-entity-type="business_term"]')
    await expect(termIcons).toHaveCount(2)
    // The full first row starts below the section icon, even when the heading wraps.
    const sectionIcon = await termIcons.first().boundingBox()
    const firstRow = await term.boundingBox()
    expect(firstRow.y - (sectionIcon.y + sectionIcon.height)).toBeGreaterThanOrEqual(8)
    if (width >= 1448) expect(firstRow.height).toBeLessThan(100)
    for (const icon of await termIcons.all()) {
      // Check the glyph center, including when the row wraps on a narrow screen.
      const offset = await icon.evaluate((tile) => {
        const bounds = tile.getBoundingClientRect()
        const glyph = tile.querySelector('svg').getBoundingClientRect()
        return {
          x: glyph.x + glyph.width / 2 - (bounds.x + bounds.width / 2),
          y: glyph.y + glyph.height / 2 - (bounds.y + bounds.height / 2),
        }
      })
      expect(offset.x).toBeCloseTo(0, 0)
      expect(offset.y).toBeCloseTo(0, 0)
      await expect(icon).toHaveCSS(
        'background-color',
        theme === 'dark' ? 'rgb(49, 39, 70)' : 'rgb(242, 234, 255)',
      )
      await expect(icon).toHaveCSS(
        'color',
        theme === 'dark' ? 'rgb(195, 163, 255)' : 'rgb(124, 58, 237)',
      )
    }
    await expect(
      page.getByRole('article', { name: 'Data hierarchy', exact: true }).locator('li'),
    ).toHaveCount(5)
    await expect
      .poll(() => page.evaluate(() => document.documentElement.scrollWidth > innerWidth))
      .toBe(false)
    const facts = await main
      .locator('.asset-column-facts > div')
      .evaluateAll((nodes) => nodes.map((node) => node.getBoundingClientRect().top))
    if (width > 768) expect(new Set(facts).size).toBe(1)
    else expect(facts[1]).toBeGreaterThan(facts[0])
    await page.screenshot({
      path: testInfo.outputPath(`overview-${width}-${theme}.png`),
      fullPage: true,
    })
    await main.screenshot({ path: testInfo.outputPath(`content-${width}-${theme}.png`) })
    await term.press('Enter')
    await expect(page).toHaveURL(/#business-terms\/137$/)
    await page.goto('/#assets/304')
    await main.getByRole('button', { name: 'View properties', exact: true }).click()
    await expect(page.locator('#asset-panel-properties')).toBeVisible()
    await page.getByRole('tab', { name: 'Overview', exact: true }).click()
    await main.getByRole('button', { name: 'Sign in to comment', exact: true }).click()
    await expect(
      page.getByRole('dialog').getByRole('button', { name: 'Sign in', exact: true }),
    ).toBeVisible()
  })

test('table overview preserves context while searching compact column metadata', async ({
  page,
}) => {
  // The table keeps its hero and rail while search only changes the loaded column rows.
  const { unexpected } = await catalogue(page)
  await page.route('**/api/**/303/relationships?*', async (route) => {
    const outgoing = new URL(route.request().url()).searchParams.get('direction') === 'outgoing'
    const items = ['account_id', 'account_status'].map((name, index) => ({
      id: index + 1,
      relationship_type: { id: 1, code: 'contains', name: 'Contains' },
      source_asset: { id: 303 },
      target_asset: {
        id: 304 + index,
        name,
        display_name: null,
        description: 'Recorded account metadata.',
        status: 'active',
        asset_type: { id: 7, code: 'column', name: 'Column' },
        attributes: {
          items: [{ attribute_type: { code: 'data_type' }, value: 'STRING' }],
          missing_required_codes: [],
        },
      },
    }))
    await route.fulfill({ json: { items: outgoing ? items : [], total: outgoing ? 2 : 0 } })
  })
  await page.goto('/#assets/303')
  await expect(page.getByRole('heading', { name: 'About this table', exact: true })).toBeVisible()
  await expect(page.locator('.asset-table-columns tbody tr')).toHaveCount(2)
  await expect(page.locator('.asset-table-facts')).toContainText('Not recorded')
  const search = page.getByRole('searchbox', { name: 'Find a column', exact: true })
  await search.fill('STATUS')
  await expect(page.locator('.asset-table-columns tbody tr')).toHaveCount(1)
  await expect(page.locator('.asset-table-columns tbody a').first()).toHaveAttribute(
    'href',
    '#assets/305',
  )
  await search.fill('absent')
  await expect(page.getByRole('status').filter({ hasText: 'No columns match' })).toBeVisible()
  await search.fill('')
  await expect(page.locator('.asset-table-columns tbody tr')).toHaveCount(2)
  await expect(page.getByRole('heading', { name: 'Data hierarchy', exact: true })).toBeVisible()
  // Narrow tables scroll as a unit rather than squeezing column names into vertical text.
  for (const colorScheme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme })
    for (const [width, height] of [
      [1448, 1086],
      [1920, 1080],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
        .toBe(true)
      // A taller search field must not push the Columns title below the other card headings.
      const inset = await page
        .locator('.asset-table-columns')
        .evaluate(
          (card) =>
            card.querySelector('h2').getBoundingClientRect().top - card.getBoundingClientRect().top,
        )
      expect(inset).toBeCloseTo(13, 0)
      const name = page.locator('.asset-table-columns tbody a').first()
      expect((await name.boundingBox()).height).toBeLessThan(40)
      await search.focus()
      await expect(page.locator('.asset-table-search')).toHaveCSS('outline-style', 'solid')
    }
  }
  expect(unexpected).toEqual([])
})

for (const code of ['schema', 'database']) {
  test(`${code} overview matches the container mockup and keeps inventory feedback scoped`, async ({
    page,
  }, testInfo) => {
    // Independent inventories preserve loading and failures without treating missing evidence as zero.
    const { unexpected } = await catalogue(page, { containerCode: code })
    let releaseViews
    const firstViewResponse = new Promise((resolve) => {
      releaseViews = resolve
    })
    let failViews = true
    let empty = false
    await page.route('**/api/**/302/relationships?*', async (route) => {
      const params = new URL(route.request().url()).searchParams
      if (params.get('target_asset_type_codes') === 'view') {
        if (failViews) {
          await firstViewResponse
          return route.fulfill({ status: 503, json: {} })
        }
        return route.fulfill({ json: { items: [], total: 3 } })
      }
      if (params.get('target_asset_type_codes') !== 'table')
        return route.fulfill({ json: { items: [], total: 0 } })
      const items = empty
        ? []
        : ['bank_account', 'mortgage_contract'].map((name, index) => ({
            id: index + 1,
            relationship_type: { code: 'contains', name: 'Contains' },
            source_asset: { id: 302 },
            target_asset: {
              id: 303 + index,
              name,
              display_name: null,
              description: 'Tables retained for banking reporting.',
              status: 'active',
              asset_type: { code: 'table', name: 'Table' },
            },
          }))
      return route.fulfill({ json: { items, total: items.length } })
    })
    await page.goto('/#assets/302')
    await expect(
      page.getByRole('heading', { name: `About this ${code}`, exact: true }),
    ).toBeVisible()
    await expect(page.locator('[aria-label="Contained tables"] tbody tr')).toHaveCount(2)
    await expect(page.locator('.asset-container-facts')).toContainText('ViewsLoading…')
    releaseViews()
    await expect(page.locator('.asset-container-facts')).toContainText('Unavailable')
    await expect(page.locator('[aria-label="Contained tables"] tbody tr')).toHaveCount(2)
    failViews = false
    await page.getByRole('button', { name: 'Retry view count' }).click()
    await expect(page.locator('.asset-container-facts')).toContainText('Views3')
    const search = page.getByRole('searchbox', { name: 'Find a table', exact: true })
    await search.fill('MORTGAGE')
    await expect(page.locator('[aria-label="Contained tables"] tbody tr')).toHaveCount(1)
    await expect(page.locator('[aria-label="Contained tables"] tbody a')).toHaveAttribute(
      'href',
      '#assets/304',
    )
    await search.fill('absent')
    await expect(page.getByRole('status').filter({ hasText: 'No tables match' })).toBeVisible()
    await search.fill('')
    for (const theme of ['light', 'dark']) {
      await page.emulateMedia({ colorScheme: theme })
      for (const [width, height] of [
        [1448, 1086],
        [1920, 1080],
        [768, 1024],
        [390, 844],
      ]) {
        await page.setViewportSize({ width, height })
        await expect
          .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
          .toBe(true)
        // The heading and lifecycle badge share the same horizontal centre at every width.
        const status = page.locator('[aria-label="Contained tables"]')
        const headingBox = await status.locator('th.asset-detail-contained-status').boundingBox()
        const badgeBox = await status
          .locator('td.asset-detail-contained-status .marketplace-status-badge')
          .first()
          .boundingBox()
        expect(headingBox.x + headingBox.width / 2).toBeCloseTo(badgeBox.x + badgeBox.width / 2, 0)
        const name = page.locator('[aria-label="Contained tables"] tbody a').first()
        expect((await name.boundingBox()).height).toBeLessThan(60)
        await search.focus()
        await expect(page.locator('.asset-table-search')).toHaveCSS('outline-style', 'solid')
        await search.blur()
        await page.screenshot({
          path: testInfo.outputPath(`${code}-${theme}-${width}.png`),
          fullPage: true,
        })
      }
    }
    empty = true
    await page.reload()
    await expect(
      page.getByText(`No tables are linked to this ${code}.`, { exact: true }),
    ).toBeVisible()
    await expect(page.locator('.asset-container-facts')).toContainText('Tables0')
    expect(unexpected).toEqual([])
  })
}

test('Asset heroes keep classification beside status and type at a shared height', async ({
  page,
}, testInfo) => {
  // All physical Asset levels share compact identity without repeating the hierarchy's Source context.
  const { unexpected } = await catalogue(page)
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const [width, height] of [
      [1448, 1086],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      for (const id of [301, 302, 303, 304]) {
        await page.goto(`/#assets/${id}`)
        const hero = page.locator('.asset-detail-hero')
        const badges = hero.locator('.asset-detail-hero__badges')
        await expect(badges.locator('[data-classification]')).toHaveText('Unclassified')
        await expect(hero.locator('.page-header__eyebrow')).toHaveCount(0)
        await expect(hero.locator('.asset-detail-hero__source')).toHaveCount(0)
        await expect(hero.locator('.asset-detail-title [data-classification]')).toHaveCount(0)
        const geometry = await badges
          .locator(
            ':scope > :is(.marketplace-status-badge, .asset-detail-type-pill, .classification-badge)',
          )
          .evaluateAll((elements) =>
            elements.map((element) => {
              const box = element.getBoundingClientRect()
              return { height: box.height, top: box.top }
            }),
          )
        expect(geometry).toHaveLength(3)
        expect(new Set(geometry.map((item) => item.height)).size).toBe(1)
        expect(new Set(geometry.map((item) => item.top)).size).toBe(1)
        await expect
          .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
          .toBe(true)
        if (id === 302)
          await page.screenshot({
            path: testInfo.outputPath(`compact-schema-${theme}-${width}.png`),
            fullPage: true,
          })
      }
    }
  }
  expect(unexpected).toEqual([])
})

test('Asset quality cards omit empty counters while retaining unavailable and scored evidence', async ({
  page,
}, testInfo) => {
  // No-check summaries stay compact; configured checks still expose evidence gaps and results.
  await catalogue(page)
  let assessment = aggregateFixture({
    score: null,
    rag_status: 'unknown',
    coverage: '0',
    total_checks: 0,
    passed_checks: 0,
    warned_checks: 0,
    failed_checks: 0,
  })
  await page.route('**/api/**/304/data-quality/aggregate?*', (route) =>
    route.fulfill({ json: assessment }),
  )
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const [width, height] of [
      [1448, 1086],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      await page.goto('/#assets/304')
      const card = page.locator('.asset-detail-overview__sidebar .data-quality-card')
      await expect(card.locator('.data-quality-card__badge')).toHaveText('Not assessed')
      await expect(card.locator('.data-quality-card__score > strong')).toHaveCount(0)
      await expect(
        card.locator(
          '.data-quality-card__metrics, .data-quality-card__empty, .data-quality-card__footnote',
        ),
      ).toHaveCount(0)
      await expect(card.getByRole('link', { name: 'View quality details' })).toBeVisible()
      await card.screenshot({ path: testInfo.outputPath(`empty-quality-${theme}-${width}.png`) })
    }
  }
  assessment = aggregateFixture({ score: null, rag_status: 'unknown', missing_checks: 5 })
  await page.reload()
  const card = page.locator('.asset-detail-overview__sidebar .data-quality-card')
  await expect(card.locator('.data-quality-card__metrics')).toBeVisible()
  await expect(card).toContainText('usable current evidence is unavailable')
  await expect(card.locator('.data-quality-card__score > strong')).toHaveCount(0)
  assessment = aggregateFixture()
  await page.reload()
  await expect(card.getByRole('progressbar')).toBeVisible()
  await expect(card.locator('.data-quality-card__score > strong')).toHaveText('90%')
  await expect(card.locator('.data-quality-card__metrics')).toBeVisible()
})

test('compact Asset sidebar preserves quality evidence, owner navigation and classification details', async ({
  page,
}, testInfo) => {
  // The mockup compacts presentation while keeping all accountable identity and evidence reachable.
  await catalogue(page, {
    ownership: {
      effective: {
        owner: { id: 8, firstname: 'Nora', lastname: 'Bakker', username: 'nora' },
        asset_id: 303,
        asset_name: 'Account reconciliation',
        owner_since: '2026-11-01T12:00:00Z',
      },
      conflicts: [],
    },
  })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const [width, height] of [
      [1448, 1086],
      [1920, 1080],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      await page.goto('/#assets/303')
      const quality = page.locator('.asset-detail-overview__sidebar .data-quality-card')
      await expect(quality).toHaveClass(/data-quality-card--compact/)
      await expect(quality.locator('.data-quality-card__metrics > div')).toHaveCount(4)
      await expect(quality).toContainText('100% coverage')
      await expect(quality.getByRole('link', { name: 'View quality details' })).toHaveAttribute(
        'href',
        '#assets/303?tab=data-quality',
      )
      const owner = page.locator('.asset-owner-card')
      await expect(owner).toContainText('NB')
      await expect(owner.getByRole('link')).toHaveAttribute('href', '#users/8')
      const classification = page.locator('.classification-card--sidebar')
      const details = classification.getByRole('button', { name: 'View classification details' })
      await expect(details).toHaveAttribute('aria-expanded', 'false')
      await details.focus()
      await details.press('Enter')
      await expect(classification).toContainText(
        'Highest applicable classification takes precedence.',
      )
      await details.press('Enter')
      await expect(
        classification.getByText('Highest applicable classification takes precedence.', {
          exact: true,
        }),
      ).toHaveCount(0)
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
        .toBe(true)
      await page.screenshot({
        path: testInfo.outputPath(`sidebar-${theme}-${width}.png`),
        fullPage: true,
      })
      expect((await owner.boundingBox()).height).toBeLessThan(140)
      expect((await classification.boundingBox()).height).toBeLessThan(200)
    }
  }
  await page.getByRole('button', { name: 'Details — View ownership', exact: true }).click()
  await expect(page.getByRole('tab', { name: 'Ownership', exact: true })).toHaveAttribute(
    'aria-selected',
    'true',
  )
})

test('Product and Comments text align with the About card heading and description', async ({
  page,
}, testInfo) => {
  // About is the authoritative text alignment reference for the Product and discussion cards.
  await catalogue(page)
  for (const id of [302, 303, 304]) {
    for (const theme of ['light', 'dark']) {
      await page.emulateMedia({ colorScheme: theme })
      for (const [width, height] of [
        [1448, 1086],
        [1920, 1080],
        [768, 1024],
        [390, 844],
      ]) {
        await page.setViewportSize({ width, height })
        await page.goto(`/#assets/${id}`)
        const product = page.locator('.asset-detail-product-card')
        const comments = page.locator('.asset-column-comments')
        await expect(comments.locator('.comment-empty')).toBeVisible()
        const measure = (card, heading, copy) =>
          card.evaluate(
            (element, selectors) => {
              const cardBox = element.getBoundingClientRect()
              const title = element.querySelector(selectors.heading).getBoundingClientRect()
              const text = element.querySelector(selectors.copy).getBoundingClientRect()
              return {
                titleX: title.x - cardBox.x,
                titleY: title.y - cardBox.y,
                textX: text.x - cardBox.x,
                gap: text.top - title.bottom,
              }
            },
            { heading, copy },
          )
        const about = page.locator('.asset-column-overview')
        const expected = await measure(about, 'h2', '.asset-detail-description')
        for (const [name, card, copy] of [
          ['Product', product, '.asset-detail-empty'],
          ['Comments', comments, '.comment-empty'],
        ]) {
          const actual = await measure(card, 'h2', copy)
          for (const key of ['titleX', 'titleY', 'textX', 'gap'])
            expect(actual[key], `${id} ${theme} ${width} ${name} ${key}`).toBeCloseTo(
              expected[key],
              0,
            )
        }
        await expect
          .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
          .toBe(true)
        await page.screenshot({
          path: testInfo.outputPath(`text-${id}-${theme}-${width}.png`),
          fullPage: true,
        })
      }
    }
  }
})

test('Asset overview omits the duplicate Hierarchy card while retaining relationship navigation', async ({
  page,
}, testInfo) => {
  // A recorded parent previously displayed the redundant card on both Table and Column overviews.
  const { unexpected } = await catalogue(page)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.route('**/api/**/relationships?*', async (route) => {
    const url = new URL(route.request().url())
    const id = Number(url.pathname.split('/').at(-2))
    const parent = nodes.find((node) => node.id === id - 1)
    const current = nodes.find((node) => node.id === id)
    const items =
      url.searchParams.get('direction') === 'incoming'
        ? [
            {
              id,
              relationship_type: { id: 1, code: 'contains', name: 'Contains' },
              source_asset: { ...parent, asset_type: { code: parent.type, name: parent.label } },
              target_asset: { ...current, asset_type: { code: current.type, name: current.label } },
            },
          ]
        : []
    await route.fulfill({ json: { items, total: items.length } })
  })
  for (const id of [303, 304]) {
    for (const theme of ['light', 'dark']) {
      await page.emulateMedia({ colorScheme: theme })
      for (const [width, height] of [
        [1440, 900],
        [1920, 1080],
        [768, 1024],
        [390, 844],
      ]) {
        await page.setViewportSize({ width, height })
        await page.goto(`/#assets/${id}`)
        await page.getByRole('tab', { name: 'Overview', exact: true }).click()
        await expect(
          page.getByRole('heading', { name: 'Data hierarchy', exact: true }),
        ).toBeVisible()
        const relationships = page.getByRole('tab', { name: 'Relationships', exact: true })
        await expect(relationships).toBeVisible()
        await expect(page.getByRole('heading', { name: 'Hierarchy', exact: true })).toHaveCount(0)
        await expect
          .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
          .toBe(true)
        await page.screenshot({
          path: testInfo.outputPath(`overview-${id}-${theme}-${width}.png`),
          fullPage: true,
        })
        // Detailed parent navigation stays available through the existing tab.
        await relationships.click()
        await expect(
          page.locator('#asset-panel-relationships').getByRole('link', {
            name: nodes.find((node) => node.id === id - 1).name,
            exact: true,
          }),
        ).toHaveAttribute('href', `#assets/${id - 1}`)
      }
    }
  }
  expect(errors).toEqual([])
  expect(unexpected).toEqual([])
})

test('Asset overview card titles and heading actions share the hierarchy and quality references', async ({
  page,
}, testInfo) => {
  // Each physical Asset overview uses the same title typography and top inset, regardless of card owner.
  const { unexpected } = await catalogue(page)
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const [width, height] of [
      [1440, 900],
      [1920, 1080],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      for (const id of [302, 303, 304]) {
        await page.goto(`/#assets/${id}`)
        const reference = page.locator('.asset-hierarchy h2')
        await expect(reference).toBeVisible()
        await expect(page.locator('.tags-card')).toContainText('No tags assigned yet.')
        const geometry = await page.locator('.marketplace-detail-card').evaluateAll((cards) =>
          cards.map((card) => {
            const heading = card.querySelector('h2')
            const style = getComputedStyle(heading)
            return {
              name: heading.textContent.trim(),
              size: style.fontSize,
              weight: style.fontWeight,
              lineHeight: style.lineHeight,
              margin: style.marginTop,
              inset: heading.getBoundingClientRect().top - card.getBoundingClientRect().top,
            }
          }),
        )
        const baseline = geometry.find((card) => card.name === 'Data hierarchy')
        for (const card of geometry) {
          for (const property of ['size', 'weight', 'lineHeight', 'margin'])
            expect(card[property], `${id} ${theme} ${width} ${card.name} ${property}`).toBe(
              baseline[property],
            )
          expect(card.inset, `${id} ${theme} ${width} ${card.name} inset`).toBeCloseTo(
            baseline.inset,
            0,
          )
        }
        const actions = page.locator(
          '.data-quality-card__link, .asset-detail-card__heading > button, .classification-heading > .classification-link, .comments-section__header > button',
        )
        const typography = await actions.evaluateAll((items) =>
          items.map((item) => {
            const style = getComputedStyle(item)
            return {
              size: style.fontSize,
              weight: style.fontWeight,
              lineHeight: style.lineHeight,
              padding: style.padding,
              border: style.borderWidth,
            }
          }),
        )
        for (const action of typography) expect(action).toEqual(typography[0])
        const details = page.locator('.data-quality-card__link')
        await details.hover()
        await expect(details).toHaveCSS('text-decoration-line', 'underline')
        await details.focus()
        await expect(details).toHaveCSS('outline-style', 'solid')
        await expect
          .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
          .toBe(true)
        await page.screenshot({
          path: testInfo.outputPath(`headings-${id}-${theme}-${width}.png`),
          fullPage: true,
        })
      }
    }
  }
  expect(unexpected).toEqual([])
})

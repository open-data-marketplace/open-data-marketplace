import { mkdir, readFile, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'
import { buttonContrasts } from '../fixtures/button-contrast.mjs'

// UI projections are deliberately isolated; real API/visibility checks are a separate integration scenario.
const output = process.env.E2E_ARTIFACT_DIR ?? 'test-results/typeahead'
const review = process.env.TYPEAHEAD_REVIEW_ONLY === '1'
const results = [
  {
    entity_type: 'data_product',
    id: 1,
    title: 'Customer 360',
    description: 'Unified customer relationship view',
  },
  {
    entity_type: 'business_term',
    id: 242,
    title: 'Customer Profile',
    description: 'Customer identity and contact attributes',
  },
  {
    entity_type: 'data_asset',
    id: 425,
    title: 'Customer Master',
    description: 'Trusted master-data tables',
  },
  {
    entity_type: 'use_case',
    id: 2,
    title: 'Customer Analytics',
    description: 'Segmentation and behavior insights',
  },
]
async function fixture(page) {
  const catalogue = await uxCatalogue(page)
  const state = { mode: 'results', items: results, requests: [], release: null }
  // Additional detail projections come from the same historical read fixtures used by hero regressions.
  const details = JSON.parse(
    await readFile(new URL('../fixtures/hero-responses.json', import.meta.url), 'utf8'),
  )
  await page.route('**/api/**', async (route) => {
    const request = route.request(),
      url = new URL(request.url())
    const record = details[`${request.method()} ${url.pathname}${url.search}`]
    if (record) return route.fulfill({ status: record.status, json: record.body })
    return route.fallback()
  })
  await page.route('**/api/search/suggestions**', async (route) => {
    state.requests.push(new URL(route.request().url()).searchParams)
    if (state.mode === 'loading')
      await new Promise((resolve) => {
        state.release = resolve
      })
    await route.fulfill(
      state.mode === 'error'
        ? { status: 503, json: { detail: 'Internal detail must never be shown' } }
        : { json: state.mode === 'empty' ? [] : state.items },
    )
  })
  await mkdir(output, { recursive: true })
  return { state, catalogue }
}
async function open(page, text = 'customer') {
  // Advance the existing deterministic browser clock past the real debounce, not a fixed sleep.
  await page.locator('#marketplace-search').fill(text)
  await page.clock.runFor(270)
}
for (const [name, width, height, theme] of [
  ['desktop', 1440, 900, 'light'],
  ['reference', 1280, 961, 'light'],
  ['tablet', 768, 1024, 'light'],
  ['mobile', 390, 844, 'light'],
  ['dark', 1440, 900, 'dark'],
])
  test(`compact typeahead visual ${name}`, async ({ page }) => {
    const { catalogue } = await fixture(page)
    const errors = []
    page.on('pageerror', (e) => errors.push(e.message))
    await page.setViewportSize({ width, height })
    await page.goto('/#discover')
    await page.evaluate((theme) => {
      document.documentElement.dataset.theme = theme
    }, theme)
    await page.evaluate(() => document.fonts.ready)
    if (name === 'desktop') await page.screenshot({ path: path.join(output, 'desktop-closed.png') })
    const before = await page.locator('.marketplace-feature').boundingBox()
    await open(page)
    await expect(page.getByRole('option')).toHaveCount(4)
    await expect(page.locator('.marketplace-typeahead__description')).toHaveCount(4)
    // Discovery results keep their entity identity independently of orange selection and focus cues.
    const accents = await page.locator('.marketplace-typeahead__option').evaluateAll((options) =>
      options.map((option) => ({
        icon: getComputedStyle(option.querySelector('.entity-icon__glyph')).color,
        tile: getComputedStyle(option.querySelector('.marketplace-typeahead__icon'))
          .backgroundColor,
        badge: getComputedStyle(option.querySelector('.marketplace-typeahead__badge')).color,
        badgeBackground: getComputedStyle(option.querySelector('.marketplace-typeahead__badge'))
          .backgroundColor,
      })),
    )
    expect(new Set(accents.map((accent) => accent.icon)).size).toBe(4)
    expect(new Set(accents.map((accent) => accent.badge)).size).toBe(4)
    for (const accent of accents) {
      expect(accent.badgeBackground).toBe(accent.tile)
    }
    const panel = page.locator('.marketplace-typeahead')
    const box = await panel.boundingBox()
    expect(box.width).toBeLessThanOrEqual(680)
    expect(box.x).toBeGreaterThanOrEqual(0)
    expect(box.x + box.width).toBeLessThanOrEqual(width)
    expect(box.y + box.height).toBeLessThanOrEqual(height)
    expect(await page.locator('.marketplace-feature').boundingBox()).toEqual(before)
    if (width === 1440) expect(box.width).toBeGreaterThanOrEqual(620)
    await page.screenshot({ path: path.join(output, `${name}-open.png`) })
    await panel.screenshot({ path: path.join(output, `${name}-closeup.png`) })
    if (!review && ['desktop', 'mobile', 'dark'].includes(name))
      // Retain the prior hero references while recording the current shared gutters and border roles.
      await expect(panel).toHaveScreenshot(`typeahead-${name}-current-hero-v8.png`, {
        animations: 'disabled',
      })
    await page.getByRole('option').first().hover()
    await expect(page.locator('.marketplace-typeahead__badge').first()).toHaveCSS(
      'color',
      accents[0].badge,
    )
    await panel.screenshot({ path: path.join(output, `${name}-hover.png`) })
    // Measure actual descendant text and glyph colors, compositing translucent surfaces in both themes.
    const contrast = (await buttonContrasts(page)).filter(
      (item) =>
        item.classes.includes('marketplace-typeahead__option') || item.label === 'See all results',
    )
    expect(contrast.length).toBe(5)
    await writeFile(path.join(output, `${name}-contrast.json`), JSON.stringify(contrast, null, 2))
    for (const item of contrast) expect(item.ratio, item.label).toBeGreaterThanOrEqual(item.minimum)
    await expect(page.locator('#marketplace-search')).not.toHaveAttribute('aria-activedescendant')
    await page.locator('#marketplace-search').press('ArrowDown')
    await expect(page.getByRole('option').first()).toHaveAttribute('aria-selected', 'true')
    await expect(page.locator('#marketplace-search')).toBeFocused()
    const activeId = await page.locator('#marketplace-search').getAttribute('aria-activedescendant')
    expect(activeId).toBe(await page.getByRole('option').first().getAttribute('id'))
    await page.keyboard.press('Escape')
    await expect(panel).toHaveCount(0)
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
    ).toBeLessThanOrEqual(0)
    expect(errors).toEqual([])
    expect(catalogue.unexpected).toEqual([])
  })
test('debounce, categories, detail routes and explicit keyboard selection', async ({ page }) => {
  const { state, catalogue } = await fixture(page)
  await page.goto('/#discover')
  await open(page, 'c')
  expect(state.requests).toHaveLength(0)
  await open(page, 'cu')
  await expect(page.getByRole('option')).toHaveCount(4)
  expect(state.requests[0].get('limit')).toBe('4')
  const routes = ['products/1', 'business-terms/242', 'assets/425', 'use-cases/2']
  for (let index = 0; index < routes.length; index++) {
    // Reuse the restored history entry rather than replacing its query with a new bare URL.
    await open(page)
    await page.getByRole('option').nth(index).click()
    await expect(page).toHaveURL(new RegExp(`#${routes[index]}$`))
    await expect(page.locator('.marketplace-typeahead')).toHaveCount(0)
    await expect(page.locator('#main-content h1').first()).toBeVisible()
    await page.goBack()
    await expect(page).toHaveURL(/#discover\?q=customer$/)
    await expect(page.locator('#marketplace-search')).toHaveValue('customer')
  }
  for (const [entity_type, id, route] of [
    ['domain', 11, 'domains'],
    ['glossary', 32, 'glossary'],
    ['critical_data_element', 13, 'critical-data-elements'],
    ['user', 61, 'users'],
  ]) {
    state.items = [{ entity_type, id, title: 'Customer record' }]
    await page.goto('/#discover')
    await open(page)
    await page.getByRole('option').click()
    await expect(page).toHaveURL(new RegExp(`#${route}/${id}$`))
    await expect(page.locator('#main-content h1').first()).toBeVisible()
  }
  state.items = results
  await page.goto('/#discover')
  await open(page)
  await page.locator('#marketplace-search').press('ArrowDown')
  await page.locator('#marketplace-search').press('ArrowDown')
  await page.locator('#marketplace-search').press('ArrowUp')
  await page.locator('#marketplace-search').press('Enter')
  await expect(page).toHaveURL(/#products\/1$/)
  await page.goto('/#discover')
  await open(page)
  await page.getByRole('option').nth(1).focus()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/#business-terms\/242$/)
  expect(catalogue.unexpected).toEqual([])
})
test('full search entry points preserve encoded query and category, independent of hover', async ({
  page,
}) => {
  const { state } = await fixture(page)
  for (const action of ['Enter', 'See all results', 'Search']) {
    await page.goto('/#discover')
    await page.locator('#search-scope').click()
    await page.getByRole('option', { name: 'Data products', exact: true }).click()
    await open(page, 'customer & 客户')
    await expect(page.locator('.search-suggestion')).toHaveCount(4)
    await page.locator('.search-suggestion').first().hover()
    if (action === 'Enter') await page.locator('#marketplace-search').press('Enter')
    else await page.getByRole('button', { name: action, exact: true }).click()
    await expect(page).toHaveURL(/#search\?/)
    const params = new URLSearchParams(page.url().split('?').at(-1))
    expect(params.get('q')).toBe('customer & 客户')
    expect(params.get('type')).toBe('data-products')
    expect(state.requests.at(-1).get('entity_type')).toBe('data_product')
    // History returns to the actual query and category, without an intermediate search redirect.
    await page.goBack()
    await expect(page.locator('#marketplace-search')).toHaveValue('customer & 客户')
    await expect(page.locator('#search-scope')).toContainText('Data products')
    await page.goForward()
    await expect(page).toHaveURL(/#search\?/)
  }
})
test('long and missing content, outside dismissal, loading, empty, error and recovery', async ({
  page,
}) => {
  const { state } = await fixture(page)
  await page.goto('/#discover')
  state.items = [
    {
      ...results[0],
      title: 'Customer '.repeat(35),
      description: 'Detailed customer data '.repeat(30),
    },
    { ...results[1], description: null },
  ]
  await open(page)
  await expect(page.getByRole('option')).toHaveCount(2)
  await expect(page.locator('.marketplace-typeahead__description')).toHaveCount(1)
  await page
    .locator('.marketplace-typeahead')
    .screenshot({ path: path.join(output, 'desktop-long-text.png') })
  await page.locator('.hero h1').click({ position: { x: 5, y: 5 } })
  await expect(page.locator('.marketplace-typeahead')).toHaveCount(0)
  // Tab follows existing form controls and suggestions, then dismisses when focus leaves the form.
  await page.locator('#marketplace-search').focus()
  await expect(page.locator('.marketplace-typeahead')).toBeVisible()
  for (let index = 0; index < 10 && (await page.locator('.marketplace-typeahead').count()); index++)
    await page.keyboard.press('Tab')
  await expect(page.locator('.marketplace-typeahead')).toHaveCount(0)
  state.mode = 'loading'
  await open(page, 'loading')
  await expect(page.locator('.marketplace-typeahead__skeleton')).toHaveCount(4)
  await page
    .locator('.marketplace-typeahead')
    .screenshot({ path: path.join(output, 'desktop-loading.png') })
  state.mode = 'empty'
  state.release()
  await expect(page.getByText('No matching items found', { exact: true })).toBeVisible()
  await page
    .locator('.marketplace-typeahead')
    .screenshot({ path: path.join(output, 'desktop-no-results.png') })
  state.mode = 'error'
  await open(page, 'failure')
  await expect(page.getByText("Suggestions couldn't be loaded.", { exact: true })).toBeVisible()
  await expect(page.locator('.marketplace-typeahead')).not.toContainText('Internal detail')
  await page
    .locator('.marketplace-typeahead')
    .screenshot({ path: path.join(output, 'desktop-error.png') })
  await page.getByRole('button', { name: 'Search', exact: true }).click()
  await expect(page).toHaveURL(/#search\?q=failure$/)
})

const fixtureFile = process.env.TYPEAHEAD_REAL_FIXTURE
const realRecords = fixtureFile ? JSON.parse(await readFile(fixtureFile, 'utf8')) : null
test('real public and authenticated suggestions preserve visibility and detail navigation', async ({
  page,
}) => {
  test.skip(
    !realRecords,
    'Opt in with an existing isolated MySQL fixture; never use production accounts.',
  )
  expect(new URL(process.env.E2E_BASE_URL).hostname).toBe('127.0.0.1')
  const response = await page.request.get(
    '/api/public/search/suggestions?q=customer&limit=4&entity_type=data_product',
  )
  expect(response.status()).toBe(200)
  const rows = await response.json()
  expect(rows.length).toBeGreaterThan(0)
  expect(rows.length).toBeLessThanOrEqual(4)
  for (const item of rows) {
    expect(item.entity_type).toBe('data_product')
    expect([
      realRecords.internal_product,
      realRecords.draft_product,
      realRecords.unclassified_product,
    ]).not.toContain(item.id)
  }
  expect((await page.request.get('/api/search/suggestions?q=customer')).status()).toBe(401)
  expect(
    await (
      await page.request.get('/api/public/search/suggestions?q=customer&entity_type=user')
    ).json(),
  ).toEqual([])
  await page.goto('/#discover')
  await page.locator('#search-scope').click()
  await page.getByRole('option', { name: 'Data products', exact: true }).click()
  await page.locator('#marketplace-search').fill('customer')
  await expect(page.locator('.search-suggestion')).toHaveCount(rows.length)
  await page.screenshot({ path: path.join(output, 'real-public-open.png') })
  await page.locator('.search-suggestion').first().click()
  await expect(page).toHaveURL(new RegExp(`#products/${rows[0].id}$`))
  await expect(page.locator('#main-content h1').first()).toHaveText(rows[0].title)
  await page.getByRole('button', { name: 'Sign in / Register', exact: true }).click()
  await page.locator('#username').fill(realRecords.username)
  await page.locator('#password').fill('Fixture-Password9!')
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.locator('.profile-menu summary')).toBeVisible()
  const permitted = await page.request.get('/api/search/suggestions?q=customer&limit=4')
  expect(permitted.status()).toBe(200)
  expect((await permitted.json()).length).toBeLessThanOrEqual(4)
  await page.goto('/#discover')
  await page.locator('#marketplace-search').fill('customer')
  await expect(page.locator('.search-suggestion')).toHaveCount((await permitted.json()).length)
  await page.screenshot({ path: path.join(output, 'real-authenticated-open.png') })
})

test('superseded responses and keyboard-sized viewports remain safe', async ({ page }) => {
  const { state } = await fixture(page)
  let release
  await page.route('**/api/search/suggestions**', async (route) => {
    const q = new URL(route.request().url()).searchParams.get('q')
    if (q === 'older')
      await new Promise((resolve) => {
        release = resolve
      })
    await route.fulfill({
      json: [{ ...results[0], title: q === 'older' ? 'Stale record' : 'Newest record' }],
    })
  })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#discover')
  await open(page, 'older')
  await expect(page.locator('.marketplace-typeahead__skeleton')).toHaveCount(4)
  await open(page, 'newer')
  await expect(page.getByRole('option')).toContainText('Newest record')
  release()
  await expect(page.getByRole('option')).not.toContainText('Stale record')
  await page.unroute('**/api/search/suggestions**')
  await page.route('**/api/search/suggestions**', (route) => route.fulfill({ json: results }))
  await open(page, 'customer')
  await expect(page.getByRole('option')).toHaveCount(4)
  await page.setViewportSize({ width: 390, height: 500 })
  const panel = page.locator('.marketplace-typeahead')
  await expect(panel).toHaveClass(/marketplace-typeahead--above/)
  const box = await panel.boundingBox()
  expect(box.y).toBeGreaterThanOrEqual(0)
  expect(box.y + box.height).toBeLessThanOrEqual(500)
  for (let index = 0; index < 4; index++)
    await page.locator('#marketplace-search').press('ArrowDown')
  await expect(page.getByRole('option').last()).toHaveAttribute('aria-selected', 'true')
  await expect
    .poll(async () => {
      const row = await page.getByRole('option').last().boundingBox()
      const scroll = await page.locator('.marketplace-typeahead__scroll').boundingBox()
      return row.y + row.height - scroll.y - scroll.height
    })
    .toBeLessThanOrEqual(1)
  await panel.screenshot({ path: path.join(output, 'mobile-keyboard-size.png') })
  await expect(page.getByRole('button', { name: 'See all results', exact: true })).toBeVisible()
  expect(state.requests).toHaveLength(0)
})

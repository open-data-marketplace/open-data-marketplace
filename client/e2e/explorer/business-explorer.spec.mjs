import { test, expect } from '../fixtures/browser.mjs'
import { readFileSync, mkdirSync } from 'node:fs'

// Persisted catalogue fixtures are supplied by an isolated MySQL browser environment.
const path = process.env.MARKETPLACE_EXPLORER_FIXTURE
const fixture = path ? JSON.parse(readFileSync(path, 'utf8')) : null
const output = process.env.E2E_ARTIFACT_DIR ?? '/tmp/marketplace-data-explorer'
mkdirSync(output, { recursive: true })
test.skip(!fixture, 'Provide isolated persisted Explorer fixtures')
test.beforeEach(async ({ context }) => {
  // Exercise the real browser session and checked API instead of inventing graph evidence.
  await context.addCookies([
    {
      name: 'marketplace_session',
      value: fixture.session,
      url: process.env.E2E_BASE_URL ?? 'http://127.0.0.1:8080',
    },
  ])
})

async function open(page, id = fixture.attribute) {
  // Direct links must initialize the same page shell and selected business concept after refresh.
  await page.goto(`/#business-terms/${id}/explorer`)
  await expect(page.locator('.vue-flow__node').first()).toBeVisible()
  await expect(page.getByText('Loading Data Explorer…')).toHaveCount(0)
}
function card(page, id) {
  // Cards select; explicit inspector actions provide the separate navigation affordance.
  return page.locator(`.vue-flow__node[data-id="${id}"] .explorer-card`)
}
async function geometry(page) {
  // Every actual card must remain within its semantic band with no overlapping cards.
  return page.evaluate(() => {
    const bands = [...document.querySelectorAll('.explorer-band')].map((element) => ({
      lane: [...element.classList]
        .find((name) => name.startsWith('explorer-tone--'))
        .replace('explorer-tone--', ''),
      rect: element.getBoundingClientRect(),
    }))
    const cards = [...document.querySelectorAll('.vue-flow__node .explorer-card')].map(
      (element) => ({
        lane: [...element.classList]
          .find((name) => name.startsWith('explorer-tone--'))
          .replace('explorer-tone--', ''),
        rect: element.getBoundingClientRect(),
      }),
    )
    return cards.every((card, index) => {
      const band = bands.find(
        (band) => band.lane === (card.lane === 'use_case' ? 'product' : card.lane),
      ).rect
      return (
        card.rect.top >= band.top - 1 &&
        card.rect.bottom <= band.bottom + 1 &&
        cards
          .slice(index + 1)
          .every(
            (other) =>
              card.rect.right <= other.rect.left ||
              other.rect.right <= card.rect.left ||
              card.rect.bottom <= other.rect.top ||
              other.rect.bottom <= card.rect.top,
          )
      )
    })
  })
}

test('object path, every inspector kind, partial assets, and shell preservation', async ({
  page,
}) => {
  // The object path ends at exact product entries; an unregistered branch remains visible.
  await page.setViewportSize({ width: 1440, height: 1000 })
  await open(page, fixture.object)
  const response = await page.request.get(`/api/business-terms/${fixture.object}/explorer`)
  expect(response.ok()).toBeTruthy()
  const graph = await response.json()
  expect(graph.counts).toEqual({ business: 1, logical: 1, physical: 2, product: 2, use_case: 2 })
  for (const lane of ['business', 'logical', 'physical', 'product']) {
    const node = graph.nodes.find((node) => node.lane === lane)
    await card(page, node.id).click()
    await expect(page.locator('.explorer-inspector h3')).toHaveText(node.name)
  }
  const partial = graph.nodes.find((node) => node.name === 'collateral_archive')
  await card(page, partial.id).click()
  await expect(page.locator('.explorer-inspector')).toContainText('No linked data products visible')
  expect(await geometry(page)).toBeTruthy()
  const shell = await page.locator('.business-term-page .entity-hero--bleed').boundingBox()
  await page.getByRole('link', { name: 'Overview', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Definition', exact: true })).toBeVisible()
  const overviewShell = await page.locator('.business-term-page .entity-hero--bleed').boundingBox()
  expect(overviewShell.y).toBeCloseTo(shell.y)
  expect(overviewShell.height).toBeCloseTo(shell.height)
  await page.getByRole('link', { name: 'Data Explorer', exact: true }).click()
  await expect(card(page, graph.root_id)).toHaveAttribute('aria-pressed', 'true')
  await page.reload()
  await expect(card(page, graph.root_id)).toHaveAttribute('aria-pressed', 'true')
})

test('column evidence, shared product paths, selection, zoom, pan, fit and minimap', async ({
  page,
}) => {
  // Selection and graph controls must preserve the one-request graph snapshot.
  await page.setViewportSize({ width: 1280, height: 900 })
  let requests = 0
  page.on('request', (request) => {
    if (request.url().includes(`/business-terms/${fixture.attribute}/explorer`)) requests++
  })
  await open(page)
  const graph = await (
    await page.request.get(`/api/business-terms/${fixture.attribute}/explorer`)
  ).json()
  const products = graph.nodes.filter((node) => node.lane === 'product')
  expect(products).toHaveLength(2)
  expect(graph.edges.some((edge) => edge.relationship === 'column_of')).toBeTruthy()
  await expect(page.locator(`.vue-flow__node[data-id="product:${fixture.successor}"]`)).toHaveCount(
    1,
  )
  await card(page, `product:${fixture.successor}`).click()
  await expect(page.locator('.explorer-inspector details')).toHaveCount(2)
  await expect(page.locator('.explorer-inspector')).toContainText(
    'Product includes the parent table',
  )
  await expect(page.locator('.explorer-inspector')).toContainText('2.0.0')
  await page.evaluate(() => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
    window.scrollTo(0, 0)
  })
  await page.evaluate(() => {
    window.scrollTo({ top: 0, left: 0, behavior: 'instant' })
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
  })
  await page.screenshot({ path: `${output}/product-selected-1280-light.png`, fullPage: true })
  const zoom = page.getByLabel('Current zoom')
  const before = await zoom.textContent()
  await page.getByRole('button', { name: 'Zoom in', exact: true }).click()
  await expect(zoom).not.toHaveText(before)
  const viewport = await page.locator('.vue-flow__transformationpane').getAttribute('style')
  await card(page, `asset:${fixture.column}`).focus()
  await page.keyboard.press('Enter')
  await expect(page.locator('.explorer-inspector h3')).toHaveText('accepted_value')
  expect(await page.locator('.vue-flow__transformationpane').getAttribute('style')).toBe(viewport)
  await expect(page.locator('.explorer-inspector')).toContainText('Lending Platform')
  await page.getByRole('button', { name: 'Fit to view' }).click()
  await page.evaluate(() => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
    window.scrollTo(0, 0)
  })
  await page.evaluate(() => {
    window.scrollTo({ top: 0, left: 0, behavior: 'instant' })
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
  })
  await page.screenshot({ path: `${output}/asset-selected-1280-light.png`, fullPage: true })
  expect(await geometry(page)).toBeTruthy()
  const canvas = await page.locator('.data-explorer__canvas').boundingBox()
  await page.mouse.move(canvas.x + canvas.width - 30, canvas.y + 80)
  await page.mouse.down()
  await page.mouse.move(canvas.x + canvas.width - 100, canvas.y + 130)
  await page.mouse.up()
  await page.getByRole('button', { name: 'Center on accepted_value', exact: true }).click()
  await page.getByRole('button', { name: 'Fit to view' }).click()
  for (const node of [...graph.nodes].reverse()) await card(page, node.id).click()
  await expect(page.locator('.explorer-inspector h3')).toHaveText(graph.nodes[0].name)
  expect(requests).toBe(1)
  await page.locator('.explorer-inspector a').focus()
  await expect(page.locator('.explorer-inspector a')).toBeFocused()
})

test('narrow and wide viewports, both themes, empty root, and recoverable failure', async ({
  page,
}) => {
  // Responsive inspection moves below the graph while empty and failed requests remain distinct.
  await open(page)
  for (const width of [1440, 1024, 768, 390, 320]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height: 1000 })
      await page.evaluate((theme) => {
        document.documentElement.dataset.theme = theme
      }, theme)
      await page.getByRole('button', { name: 'Fit to view' }).click()
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      ).toBeTruthy()
      expect(await geometry(page)).toBeTruthy()
      if (width < 1000) {
        const canvas = await page.locator('.data-explorer__canvas').boundingBox()
        const inspector = await page.locator('.explorer-inspector').boundingBox()
        expect(inspector.y).toBeGreaterThanOrEqual(canvas.y + canvas.height)
      }
      await page.evaluate(() => {
        if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
        window.scrollTo(0, 0)
      })
      await page.evaluate(() => {
        window.scrollTo({ top: 0, left: 0, behavior: 'instant' })
        if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
      })
      await page.screenshot({ path: `${output}/workspace-${width}-${theme}.png`, fullPage: true })
    }
  }
  await open(page, fixture.empty)
  await expect(page.locator('.vue-flow__node')).toHaveCount(1)
  await expect(page.locator('.explorer-inspector')).toContainText(
    'No mapped logical concepts visible',
  )
  expect(await geometry(page)).toBeTruthy()
  await page.route(`**/business-terms/${fixture.empty}/explorer`, (route) =>
    route.fulfill({ status: 503, json: { detail: 'Explorer temporarily unavailable' } }),
  )
  await page.reload()
  await expect(page.getByRole('alert')).toContainText('Explorer temporarily unavailable')
  await page.unroute(`**/business-terms/${fixture.empty}/explorer`)
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(page.locator('.vue-flow__node')).toHaveCount(1)
})

test('late graph responses cannot replace a different starting concept', async ({ page }) => {
  // A previously visited root may respond after navigation; its graph must never reappear.
  await open(page)
  const oldGraph = await (
    await page.request.get(`/api/business-terms/${fixture.attribute}/explorer`)
  ).json()
  let release
  let received
  const gate = new Promise((resolve) => {
    release = resolve
  })
  const intercepted = new Promise((resolve) => {
    received = resolve
  })
  await page.route(`**/business-terms/${fixture.attribute}/explorer`, async (route) => {
    received()
    await gate
    await route.fulfill({ json: oldGraph }).catch(() => {})
  })
  await page.reload({ waitUntil: 'domcontentloaded' })
  await intercepted
  await page.evaluate((id) => {
    location.hash = `business-terms/${id}/explorer`
  }, fixture.empty)
  await expect(card(page, `business:${fixture.empty}`)).toHaveAttribute('aria-pressed', 'true')
  release()
  await expect(page.locator('.vue-flow__node')).toHaveCount(1)
  await expect(page.locator('.explorer-inspector')).toContainText('Unmapped Collateral Quality')
})

test('registered Use Cases share the Consumption band and open the correct record', async ({
  page,
}) => {
  // Two exact Product versions share one Use Case without duplicating its card or losing paths.
  await page.setViewportSize({ width: 1440, height: 1000 })
  await open(page)
  await expect(page.locator('.explorer-band strong').last()).toHaveText('Consumption')
  await expect(page.locator(`.vue-flow__node[data-id="use_case:${fixture.use_case}"]`)).toHaveCount(
    1,
  )
  const graph = await (
    await page.request.get(`/api/business-terms/${fixture.attribute}/explorer`)
  ).json()
  // Each connector must land on the selected identity's own card, including stacked major versions.
  expect(
    await page.evaluate(
      (graph) =>
        graph.edges.every((edge) => {
          const path = document.getElementById(edge.id)
          const point = path.getPointAtLength(path.getTotalLength())
          const actual = new DOMPoint(point.x, point.y).matrixTransform(path.getScreenCTM())
          const target = document
            .querySelector(`.vue-flow__node[data-id="${edge.target}"] .explorer-card`)
            .getBoundingClientRect()
          const sideways =
            graph.nodes.find((node) => node.id === edge.target).lane === 'product' ||
            edge.relationship === 'consumed_by'
          const x = sideways ? target.left : target.left + target.width / 2
          const y = sideways ? target.top + target.height / 2 : target.top
          return Math.abs(actual.x - x) < 2 && Math.abs(actual.y - y) < 2
        }),
      graph,
    ),
  ).toBeTruthy()
  await card(page, `product:${fixture.successor}`).click()
  await expect(page.locator('.explorer-inspector')).toContainText('Linked Use Cases')
  await expect(page.locator('.explorer-inspector')).toContainText('Mortgage underwriting')
  await expect(page.locator('.explorer-inspector')).toContainText('Collateral monitoring')
  await card(page, `use_case:${fixture.use_case}`).focus()
  await page.keyboard.press('Enter')
  await expect(page.locator('.explorer-inspector h3')).toHaveText('Mortgage underwriting')
  await expect(page.locator('.explorer-inspector')).toContainText(
    'Assess collateral when underwriting a mortgage.',
  )
  await expect(page.locator('.explorer-inspector details')).toHaveCount(3)
  await expect(page.locator('.explorer-inspector')).toContainText(
    'registration does not prove actual data access',
  )
  expect(await geometry(page)).toBeTruthy()
  await page.evaluate(() => window.scrollTo({ top: 0, left: 0, behavior: 'instant' }))
  await page.screenshot({ path: `${output}/use-case-selected-1440-light.png`, fullPage: true })
  await page.getByRole('link', { name: 'Open use case', exact: true }).click()
  await expect(page).toHaveURL(new RegExp(`#use-cases/${fixture.use_case}$`))
  await expect(
    page.getByRole('heading', { name: 'Mortgage underwriting', exact: true }).first(),
  ).toBeVisible()
})

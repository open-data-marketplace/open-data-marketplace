import { readFile, mkdir, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'

const fixturePath = process.env.MARKETPLACE_PHASE1_SESSION
const audit = path.resolve('../docs/design/layout-audit')
const output = path.join(audit, 'phase-1')
// Optional live audits read their baseline only when the required session fixture is supplied.
const baseline = fixturePath
  ? JSON.parse(
      await readFile(
        process.env.MARKETPLACE_PHASE1_BASELINE ?? path.join(audit, 'measurements.json'),
        'utf8',
      ),
    )
  : null
const viewports = [
  { width: 1440, height: 900 },
  { width: 1920, height: 1080 },
  { width: 2560, height: 1440 },
]
const cases = [
  'products-overview',
  'contract-detail',
  'contract-detail-heavy',
  'use-case-detail',
  'use-case-contracts-detail',
  'tags-management',
  'asset-lineage-populated',
  'lineage-builder',
  'asset-lineage',
]
test.skip(!fixturePath, 'Requires an existing demo session; never prepares or resets data')

async function authenticate(context) {
  // Reuse native authentication without creating accounts or bypassing resource permissions.
  const fixture = JSON.parse(await readFile(fixturePath, 'utf8'))
  await context.addCookies([
    { name: 'marketplace_session', value: fixture.token, domain: '127.0.0.1', path: '/' },
  ])
}
async function open(page, slug, viewport, theme = 'light') {
  // Match the original record and wait for actual content rather than its loading shell.
  const original = baseline.pages.find((row) => row.slug === slug && row.viewport === '1440x900')
  await page.setViewportSize(viewport)
  await page.emulateMedia({ colorScheme: theme })
  await page.goto(`/?phase1=${slug}-${viewport.width}-${theme}#${original.route}`)
  await page.locator('#main-content h1').first().waitFor()
  await page.waitForFunction(
    () =>
      !/Loading[.…]|Checking your access/.test(document.querySelector('#main-content').innerText),
  )
  await page.waitForLoadState('networkidle')
  if (slug === 'tags-management') {
    await page.getByRole('button', { name: 'Manage tags', exact: true }).click()
    await expect(page.locator('dialog[open] tbody tr')).not.toHaveCount(0)
    await page.waitForLoadState('networkidle')
  }
  if (slug === 'asset-lineage-populated') {
    await expect(page.locator('.lineage-canvas .vue-flow__node')).toHaveCount(3)
    await expect(page.locator('.lineage-canvas .vue-flow__edge')).toHaveCount(2)
  }
  if (slug === 'lineage-builder') {
    await expect(page.getByRole('heading', { name: 'Build your data flow' })).toBeVisible()
    await expect(page.locator('.custom-lineage-preview .vue-flow__node')).toHaveCount(1)
  }
  if (slug === 'asset-lineage')
    await expect(page.getByRole('heading', { name: 'No technical lineage recorded' })).toBeVisible()
  await page.evaluate(() => document.fonts.ready)
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.mouse.move(0, 0)
}
async function geometry(page) {
  // Record real boxes and local table budgets independently of the viewport width.
  return page.evaluate(() => {
    const box = (element) => {
      if (!element) return null
      const r = element.getBoundingClientRect(),
        s = getComputedStyle(element)
      return {
        x: r.x,
        y: r.y,
        width: r.width,
        height: r.height,
        padding: s.padding,
        maxWidth: s.maxWidth,
        unit: 'px',
      }
    }
    const main = document.querySelector('#main-content')
    return {
      viewport: { width: innerWidth, height: innerHeight },
      scrollY,
      documentWidth: document.documentElement.scrollWidth,
      applicationWidth: main.clientWidth,
      containers: [...main.querySelectorAll('.app-container,.container')].map(box),
      hero: box(main.querySelector('.use-case-detail__hero')),
      useCaseContent: box(main.querySelector('.use-case-detail__sections')),
      dialog: box(document.querySelector('dialog[open]')),
      tables: [...document.querySelectorAll('.marketplace-table-scroll')].map((element) => ({
        ...box(element),
        scrollWidth: element.scrollWidth,
        clientWidth: element.clientWidth,
        columns: [...element.querySelectorAll('th')].map((th) => ({
          label: th.innerText,
          ...box(th),
        })),
        rows: [...element.querySelectorAll('tbody tr')].map(box),
      })),
      previews: [...main.querySelectorAll('.description-preview__excerpt')].map((element) => ({
        ...box(element),
        lineHeight: getComputedStyle(element).lineHeight,
        clamp: getComputedStyle(element).webkitLineClamp,
      })),
      headings: [...document.querySelectorAll('h1,h2,h3')]
        .filter((e) => e.getBoundingClientRect().width)
        .map((e) => e.textContent.trim()),
    }
  })
}
async function save(page, slug, viewport, theme, full = false) {
  // New screenshots never replace the original audit images, including its partial lineage captures.
  const file = `screenshots/${slug}-${viewport.width}-${theme}${full ? '-full' : ''}.png`
  await page.screenshot({ path: path.join(output, file), fullPage: full })
  return file
}

test('phase 1 desktop comparisons, readable tables and restored lineage', async ({
  page,
  context,
}) => {
  // Compare the original demo records and desktop viewports without submitting edits.
  test.setTimeout(240000)
  await mkdir(path.join(output, 'screenshots'), { recursive: true })
  await authenticate(context)
  const errors = [],
    writes = [],
    runtimeUrls = new Set(),
    results = []
  page.on('pageerror', (error) => errors.push(error.message))
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(message.text())
  })
  page.on('request', (request) => {
    if (/vue\.runtime/.test(request.url())) runtimeUrls.add(new URL(request.url()).pathname)
    if (
      request.url().includes('/api/') &&
      !['GET', 'HEAD', 'OPTIONS'].includes(request.method()) &&
      !request.url().endsWith('/classifications/effective/batch')
    )
      writes.push(request.url())
  })
  for (const viewport of viewports)
    for (const slug of cases) {
      await open(page, slug, viewport)
      const measured = await geometry(page)
      expect(measured.documentWidth).toBeLessThanOrEqual(viewport.width)
      if (slug === 'products-overview') {
        expect(measured.tables[0].rows.slice(0, 3).every((row) => row.height < 170)).toBe(true)
        expect(
          measured.previews.every((p) => p.height <= Number.parseFloat(p.lineHeight) * 3 + 1),
        ).toBe(true)
        const brokenWords = await page
          .locator('.data-product-owner-cell .user-link > span:last-child')
          .evaluateAll((elements) =>
            elements.flatMap((element) =>
              [...element.textContent.matchAll(/\S+/g)]
                .filter((match) => {
                  const range = document.createRange()
                  range.setStart(element.firstChild, match.index)
                  range.setEnd(element.firstChild, match.index + match[0].length)
                  return range.getClientRects().length > 1
                })
                .map((match) => match[0]),
            ),
          )
        expect(brokenWords).toEqual([])
      }
      if (slug.startsWith('contract-detail') || slug === 'tags-management') {
        const table = slug === 'tags-management' ? measured.tables.at(-1) : measured.tables[0]
        expect(table.scrollWidth).toBeLessThanOrEqual(table.clientWidth + 1)
      }
      if (slug.startsWith('use-case-'))
        expect(Math.abs(measured.hero.width - measured.useCaseContent.width)).toBeLessThan(1)
      const initial = await save(page, slug, viewport, 'light')
      const full = viewport.width === 1440 ? await save(page, slug, viewport, 'light', true) : null
      results.push({
        slug,
        viewport,
        theme: 'light',
        timestamp: new Date().toISOString(),
        initial,
        full,
        measured,
      })
      await writeFile(
        path.join(output, 'measurements.json'),
        JSON.stringify({ results, errors, writes, runtimeUrls: [...runtimeUrls] }, null, 2),
      )
    }
  expect(errors).toEqual([])
  expect(writes).toEqual([])
  expect(runtimeUrls.size).toBe(1)
})

test('phase 1 read-only interaction, responsive and dark regression', async ({ page, context }) => {
  // Check restored graph interactions and disclosure controls without persisting decisions.
  test.setTimeout(180000)
  await authenticate(context)
  const errors = [],
    results = []
  page.on('pageerror', (error) => errors.push(error.message))
  for (const [viewport, theme] of [
    [{ width: 1440, height: 900 }, 'dark'],
    [{ width: 1024, height: 900 }, 'light'],
    [{ width: 390, height: 844 }, 'light'],
    [{ width: 1536, height: 1024 }, 'light'],
  ]) {
    for (const slug of [
      'products-overview',
      'contract-detail',
      'use-case-detail',
      'tags-management',
      'asset-lineage-populated',
      'lineage-builder',
    ]) {
      await open(page, slug, viewport, theme)
      const measured = await geometry(page)
      expect(measured.documentWidth).toBeLessThanOrEqual(viewport.width)
      results.push({
        slug,
        viewport,
        theme,
        measured,
        screenshot: await save(page, slug, viewport, theme),
      })
    }
  }
  await open(page, 'products-overview', viewports[0])
  const disclosure = page.locator('tbody details').first()
  await disclosure.locator('summary').focus()
  await page.keyboard.press('Enter')
  await expect(disclosure).toHaveAttribute('open', '')
  await expect(disclosure.locator('.description-preview__full')).toBeVisible()
  await page.keyboard.press('Enter')
  await expect(disclosure).not.toHaveAttribute('open')
  await open(page, 'asset-lineage-populated', viewports[0])
  const canvas = page.getByTestId('technical-lineage-canvas')
  await canvas.scrollIntoViewIfNeeded()
  const transform = () => canvas.locator('.vue-flow__transformationpane').getAttribute('style')
  const beforeZoom = await transform(),
    bounds = await canvas.boundingBox()
  await page.mouse.move(bounds.x + bounds.width / 2, bounds.y + bounds.height / 2)
  await page.mouse.wheel(0, -180)
  await expect.poll(transform).not.toBe(beforeZoom)
  const beforePan = await transform()
  await page.mouse.move(bounds.x + 15, bounds.y + bounds.height - 20)
  await page.mouse.down()
  await page.mouse.move(bounds.x + 90, bounds.y + bounds.height - 50, { steps: 8 })
  await page.mouse.up()
  await expect.poll(transform).not.toBe(beforePan)
  await page.getByRole('button', { name: 'Refresh', exact: true }).click()
  await expect(canvas.locator('.vue-flow__node')).toHaveCount(3)
  const node = canvas.locator('.lineage-asset-card').first()
  const selectedId = await node.getAttribute('data-asset-id')
  await node.click()
  await expect(node).toHaveClass(/lineage-asset-card--inspected/)
  await expect(
    page
      .locator('#lineage-panel-details')
      .getByRole('link', { name: 'Open data asset', exact: true }),
  ).toHaveAttribute('href', `#assets/${selectedId}`)
  await page.getByRole('button', { name: 'Expand graph', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Exit expanded view', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Exit expanded view', exact: true }).click()
  await open(page, 'lineage-builder', viewports[0])
  await page.locator('.custom-lineage-preview .vue-flow__node').click()
  await expect(
    page
      .locator('.custom-lineage-preview')
      .getByRole('button', { name: 'Clear selection', exact: true }),
  ).toBeVisible()
  await page.getByRole('button', { name: 'Fit to canvas', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Create lineage', exact: true })).toBeDisabled()
  await open(page, 'use-case-contracts-detail', viewports[0], 'dark')
  results.push({
    slug: 'use-case-contracts-detail',
    viewport: viewports[0],
    theme: 'dark',
    measured: await geometry(page),
    screenshot: await save(page, 'use-case-contracts-detail', viewports[0], 'dark'),
  })
  await writeFile(
    path.join(output, 'interaction-verification.json'),
    JSON.stringify(
      {
        results,
        errors,
        graph: {
          nodes: 3,
          edges: 2,
          zoom: true,
          pan: true,
          nodeInspection: true,
          expand: true,
          manualSelection: true,
        },
        mutationsSubmitted: false,
      },
      null,
      2,
    ),
  )
  expect(errors).toEqual([])
})

test('Use case hero remains aligned without Business Value information', async ({
  page,
  context,
}) => {
  // Every existing demo Use case has a benefit, so exercise the existing empty API state explicitly.
  await authenticate(context)
  await page.route('**/api/use-cases/*/business-values', (route) => route.fulfill({ json: [] }))
  const results = []
  for (const slug of ['use-case-detail', 'use-case-contracts-detail']) {
    for (const viewport of viewports.slice(0, 2)) {
      await open(page, slug, viewport)
      await expect(page.getByText('No business benefits yet.', { exact: false })).toBeVisible()
      const measured = await geometry(page)
      expect(Math.abs(measured.hero.width - measured.useCaseContent.width)).toBeLessThan(1)
      results.push({
        slug,
        viewport,
        measured,
        screenshot: await save(page, `${slug}-empty-benefits-fixture`, viewport, 'light'),
      })
    }
  }
  await writeFile(
    path.join(output, 'empty-benefits-fixture.json'),
    JSON.stringify(
      {
        source: 'Isolated empty-state API fixture; existing demo records were not modified',
        directlyComparableWithOriginal: false,
        results,
      },
      null,
      2,
    ),
  )
})

test('unrelated catalogue page containers retain their original desktop dimensions', async ({
  page,
  context,
}) => {
  // Shared runtime optimization must leave existing Discover, Asset browse and Search geometry intact.
  test.setTimeout(90000)
  await authenticate(context)
  const results = []
  for (const slug of ['discover', 'assets-overview', 'search'])
    for (const viewport of viewports) {
      await open(page, slug, viewport)
      const measured = await geometry(page)
      const original = baseline.pages.find(
        (row) => row.slug === slug && row.viewport === `${viewport.width}x${viewport.height}`,
      )
      expect(measured.containers).toHaveLength(original.measurements.containers.length)
      measured.containers.forEach((container, index) => {
        expect(
          Math.abs(container.width - original.measurements.containers[index].rect.width),
        ).toBeLessThan(1)
        expect(container.padding).toBe(original.measurements.containers[index].css.padding)
      })
      expect(measured.documentWidth).toBeLessThanOrEqual(viewport.width)
      results.push({ slug, viewport, measured })
    }
  await writeFile(
    path.join(output, 'unrelated-page-verification.json'),
    JSON.stringify(results, null, 2),
  )
})

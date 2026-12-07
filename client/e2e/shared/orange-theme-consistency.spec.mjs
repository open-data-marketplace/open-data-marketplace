import { mkdir, readFile, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'
import { orangeCatalogue } from '../fixtures/orange-theme.mjs'
import { buttonContrasts, forceButtonState } from '../fixtures/button-contrast.mjs'

// Matching captures preserve historical evidence and distinguish source coverage from rendered projections.
const phase = process.env.ORANGE_THEME_PHASE ?? 'after'
const root = process.env.E2E_ARTIFACT_DIR ?? '../docs/design/orange-theme-consistency'
const output = path.join(root, phase)
// Historical layout comparison needs its original route capture; functional checks remain independent.
const historic = process.env.ORANGE_THEME_ROUTE_CAPTURE
  ? JSON.parse(await readFile(process.env.ORANGE_THEME_ROUTE_CAPTURE, 'utf8'))
  : null

const identifiers = {
  domains: 11,
  'application-domains': 1,
  products: 1,
  'use-cases': 2,
  glossary: 32,
  'business-terms': 242,
  assets: 425,
  'critical-data-elements': 13,
  tags: 5,
  'data-use-contracts': 42,
  'access-requests': 1,
  users: 61,
  'source-systems': 2,
  domain: 11,
  product: 1,
}
function concrete(pattern) {
  // These stable IDs belong to the original read-only catalogue fixtures.
  return pattern
    .replace(/([^/]+)\/:id/g, (_, parent) => `${parent}/${identifiers[parent]}`)
    .replace(':code', 'PUBLIC')
    .replace(/^search$/, 'search?q=customer')
    .replace('search?type=', 'search?q=customer&type=')
}
const routes =
  historic?.routePatterns.map((row) => ({ ...row, route: concrete(row.pattern) })) ?? []
const records = []
async function capture(page, name, details = {}) {
  // Record actual paint values rather than assuming a token always represents a brand or semantic state.
  const styles = await page
    .locator('main button,main a,main input,main select,main textarea,main [role=tab],main svg')
    .evaluateAll((elements) =>
      elements
        .filter((e) => e.getClientRects().length)
        .slice(0, 250)
        .map((e) => {
          const s = getComputedStyle(e),
            r = e.getBoundingClientRect()
          return {
            tag: e.tagName,
            text: (e.textContent || e.getAttribute('aria-label') || '').trim().slice(0, 70),
            class: e.getAttribute('class'),
            color: s.color,
            background: s.backgroundColor,
            border: s.borderColor,
            fill: s.fill,
            stroke: s.stroke,
            shadow: s.boxShadow,
            outline: s.outlineColor,
            x: r.x,
            y: r.y,
            width: r.width,
            height: r.height,
          }
        }),
    )
  await page.screenshot({ path: path.join(output, `${name}.png`), animations: 'disabled' })
  records.push({
    name,
    ...details,
    styles,
    overflow: await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
  })
}
test('application-wide matched colour walkthrough', async ({ page }) => {
  test.skip(!historic, 'Set ORANGE_THEME_ROUTE_CAPTURE to the matching historical route inventory')
  test.setTimeout(300000)
  await mkdir(output, { recursive: true })
  const state = await orangeCatalogue(page),
    errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.setViewportSize({ width: 1440, height: 900 })
  for (const [index, row] of routes.entries()) {
    state.unexpected.length = 0
    errors.length = 0
    await page.goto(`/?orange-inspection=${index}#${row.route}`)
    await page.waitForLoadState('networkidle')
    await page.evaluate(() => document.fonts.ready)
    await capture(page, `route-${String(index + 1).padStart(2, '0')}`, {
      pattern: row.pattern,
      route: row.route,
      category: row.category,
      title: (await page.locator('main h1').allTextContents())[0] ?? null,
      missing: [...state.unexpected],
      errors: [...errors],
    })
  }
  await writeFile(path.join(output, 'coverage.json'), JSON.stringify(records, null, 2))
  expect(records.length).toBe(routes.length)
  if (phase !== 'before') {
    // Historical projections may be incomplete; new theme paint must not add errors or move controls.
    const baseline = JSON.parse(
      await readFile(
        process.env.ORANGE_THEME_STYLE_BASELINE ??
          new URL(
            '../../../docs/design/orange-theme-consistency/before/coverage.json',
            import.meta.url,
          ),
        'utf8',
      ),
    )
    // The approved compact landing search intentionally changes its geometry; retain the old audit for all other pages.
    const landingControls = JSON.parse(
      await readFile(
        new URL('../fixtures/landing-controls-geometry.json', import.meta.url),
        'utf8',
      ),
    )
    for (const [index, record] of records.entries()) {
      expect(record.errors, record.route).toEqual(baseline[index].errors)
      expect(record.missing, record.route).toEqual(baseline[index].missing)
      expect(record.overflow, record.route).toBeLessThanOrEqual(0)
      // The historical capture includes hidden account/disclosure descendants inside the outer main.
      // Compare page controls after the final account action so a redesigned header cannot shift indices.
      const bodyStart = (styles) => {
        const boundary = styles.findIndex((control) => control.class === 'logout')
        expect(
          boundary,
          'The authenticated audit fixture retains its account boundary',
        ).toBeGreaterThanOrEqual(0)
        return boundary + 1
      }
      const originalControls =
        record.route === 'discover'
          ? landingControls
          : baseline[index].styles.slice(bodyStart(baseline[index].styles))
      const pageControls = record.styles.slice(bodyStart(record.styles))
      for (const [controlIndex, control] of pageControls.entries()) {
        const original = originalControls[controlIndex]
        if (!original) continue
        expect([control.tag, control.text, control.class], record.route).toEqual([
          original.tag,
          original.text,
          original.class,
        ])
        for (const dimension of ['x', 'y', 'width', 'height'])
          expect(
            Math.abs(control[dimension] - original[dimension]),
            record.route,
          ).toBeLessThanOrEqual(0.5)
      }
    }
  }
})
test('representative dialogs, states, responsive and themes', async ({ page }) => {
  test.setTimeout(120000)
  await mkdir(output, { recursive: true })
  const state = await orangeCatalogue(page)
  for (const [name, route, width, height, theme] of [
    ['glossary-dark', 'glossary/32', 1440, 900, 'dark'],
    ['glossary-tablet', 'glossary/32', 768, 1024, 'light'],
    ['term-mobile', 'business-terms/242', 390, 844, 'light'],
    ['product-wide', 'products/1', 1920, 1080, 'light'],
    ['application-selected', 'application-domains/1', 1440, 900, 'light'],
    ['product-form', 'products/create', 1440, 900, 'light'],
  ]) {
    await page.setViewportSize({ width, height })
    await page.goto(`/?orange-state=${name}#${route}`)
    await page.waitForLoadState('networkidle')
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    await capture(page, name, { route, theme, width, height })
  }
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/?orange-dialog=tags#tags')
  await page.waitForLoadState('networkidle')
  await page.getByRole('button', { name: 'Manage tags', exact: true }).click()
  await capture(page, 'tags-dialog')
  await page.keyboard.press('Escape')
  state.failProducts = true
  await page.goto('/?orange-state=error#products')
  await page.waitForLoadState('networkidle')
  await capture(page, 'product-error')
  const retry = page.getByRole('button', { name: 'Retry', exact: true })
  await retry.hover()
  await capture(page, 'product-retry-hover')
  state.failProducts = false
  state.emptyProducts = true
  await retry.click()
  await page.waitForLoadState('networkidle')
  await capture(page, 'product-empty')
  await writeFile(
    path.join(output, 'states.json'),
    JSON.stringify(
      records.filter((r) => !r.pattern),
      null,
      2,
    ),
  )
})

test('shared interaction states and contrast', async ({ page }) => {
  page.setDefaultTimeout(4000)
  await mkdir(output, { recursive: true })
  const measured = []
  for (const theme of ['light', 'dark']) {
    await page.goto('/e2e/fixtures/button-states.html')
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    for (const state of ['default', 'hover', 'focus', 'active']) {
      await forceButtonState(page, state)
      const controls = await buttonContrasts(page)
      measured.push({ theme, state, controls })
      await page.screenshot({
        path: path.join(output, `controls-${theme}-${state}.png`),
        animations: 'disabled',
      })
      if (phase !== 'before')
        expect(controls.filter((c) => !c.disabled && c.ratio < c.minimum)).toEqual([])
    }
    await page.goto('/e2e/fixtures/button-states.html')
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    await page.locator('#audit-person').focus()
    await page.screenshot({
      path: path.join(output, `controls-${theme}-input-focus.png`),
      animations: 'disabled',
    })
    await page.keyboard.press('Escape')
    await page.getByRole('button', { name: 'Domains', exact: true }).click()
    await page.getByRole('checkbox', { name: /Customer/ }).check()
    const accent = await page
      .getByRole('checkbox', { name: /Customer/ })
      .evaluate((e) => getComputedStyle(e).accentColor)
    await page.screenshot({
      path: path.join(output, `controls-${theme}-selected.png`),
      animations: 'disabled',
    })
    if (phase !== 'before') expect(accent).toBe(await tokenColor(page, '--action-bg'))
    measured.push({ theme, state: 'selected', checkbox: accent })
  }
  await writeFile(path.join(output, 'interactions.json'), JSON.stringify(measured, null, 2))
})

async function tokenColor(page, token) {
  // Resolve semantic tokens through the active theme instead of duplicating palette values.
  return page.evaluate((name) => {
    const probe = document.createElement('span')
    probe.style.color = `var(${name})`
    const host = document.querySelector('.marketplace-app') ?? document.body
    host.append(probe)
    const color = getComputedStyle(probe).color
    probe.remove()
    return color
  }, token)
}

test('primary actions and semantic outcomes retain separate identities', async ({ page }) => {
  await orangeCatalogue(page)
  await page.goto('/#my-tasks')
  await page.waitForLoadState('networkidle')
  const primary = page.getByRole('button', { name: /^Acknowledge ownership of/ }).first()
  await expect(primary).toHaveCSS('background-color', await tokenColor(page, '--action-bg'))
  // Successful outcomes remain green even though action branding is orange.
  expect(await tokenColor(page, '--status-success')).toBe('rgb(31, 122, 77)')
  // Action counts are neutral; semantic outcomes keep their separate palette.
  await expect(page.getByRole('button', { name: /^Open actions:/ })).toBeVisible()
  const tab = page
    .locator(
      '.marketplace-page-navigation [aria-selected="true"], .marketplace-page-navigation [aria-current], .marketplace-page-navigation .is-active',
    )
    .first()
  await expect(tab).toHaveCSS('border-bottom-color', await tokenColor(page, '--link-color'))
  await page.goto('/#tags')
  await page.waitForLoadState('networkidle')
  await page.getByRole('button', { name: 'Manage tags', exact: true }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.waitForLoadState('networkidle')
  await expect(
    page.getByRole('dialog').getByRole('button', { name: 'Create tag', exact: true }),
  ).toHaveAttribute('data-button-variant', 'standard')
  await capture(page, 'management-dialog-actions')
})

test('public discovery retains authentication access against the isolated backend', async ({
  page,
}) => {
  test.skip(
    process.env.ORANGE_THEME_REAL_API !== '1',
    'Opt in only with an isolated local backend.',
  )
  expect(new URL(process.env.E2E_BASE_URL).hostname).toBe('127.0.0.1')
  const response = await page.request.get('/api/config/public')
  expect(response.ok()).toBeTruthy()
  expect((await response.json()).access_mode).toBe('public')
  await page.goto('/#discover')
  await page.waitForLoadState('networkidle')
  await expect(page.getByRole('button', { name: 'Sign in / Register' })).toBeVisible()
  await capture(page, 'public-home-real-api')
  await page.goto('/#products')
  await page.waitForLoadState('networkidle')
  await expect(page.getByRole('heading', { name: 'Data products', exact: true })).toBeVisible()
  // Wait for actual public catalogue content, not merely its synchronously rendered heading.
  await expect(page.locator('.marketplace-loading-rows')).toHaveCount(0, { timeout: 20000 })
  await expect(page.getByText('Data products could not be loaded. Please try again.')).toHaveCount(
    0,
  )
  await expect(page.locator('main table tbody tr').first()).toBeVisible()
  await page.waitForLoadState('networkidle')
  await capture(page, 'public-products-real-api')
  await page.getByRole('button', { name: 'Sign in / Register' }).click()
  await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible()
  await capture(page, 'public-authentication')
})

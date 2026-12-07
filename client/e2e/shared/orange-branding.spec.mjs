import { readFile, mkdir, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'
import { forceButtonState, buttonContrasts } from '../fixtures/button-contrast.mjs'

// Reuse authorized demo response snapshots, keeping browser verification free of database writes.
const responses = {
  ...JSON.parse(
    await readFile(new URL('../fixtures/page-header-responses.json', import.meta.url), 'utf8'),
  ),
  ...JSON.parse(
    await readFile(new URL('../fixtures/hero-responses.json', import.meta.url), 'utf8'),
  ),
}
const cases = [
  ['products', 'products', 'products', 1],
  ['product-detail', 'products/1', 'products', 0],
  ['assets', 'assets', 'assets', 0],
  ['asset-detail', 'assets/425', 'assets', 0],
  ['use-cases', 'use-cases', 'use-cases', 1],
  ['use-case-detail', 'use-cases/2', 'use-cases', 0],
  ['glossaries', 'glossary', 'glossary', 1],
  ['glossary-detail', 'glossary/32', 'glossary', 0],
  ['business-term', 'business-terms/242', 'business-terms', 0],
  ['cde', 'critical-data-elements', 'critical-data-elements', 1],
  ['cde-detail', 'critical-data-elements/13', 'critical-data-elements', 0],
  ['tag-detail', 'tags/5', 'tags', 0],
  ['classifications', 'classifications', 'classifications', 0],
  ['classification-detail', 'classifications/PUBLIC', 'classifications', 0],
  ['domains', 'domains', 'domains', 0],
  ['domain-detail', 'domains/11', 'domains', 0],
  ['domains-admin', 'admin/domains', 'domains', 1],
  ['application-domains', 'application-domains', 'application-domains', 1],
  ['application-domain-detail', 'application-domains/1', 'application-domains', 0],
  ['users', 'users', null, 0],
  ['user-detail', 'users/61', null, 0],
  [
    'source-systems',
    'admin/technical-metadata/source-systems',
    'admin/technical-metadata/source-systems',
    0,
  ],
  [
    'source-detail',
    'admin/technical-metadata/source-systems/2',
    'admin/technical-metadata/source-systems',
    0,
  ],
  ['search', 'search?q=customer', 'discover', 0],
]
const stage = process.env.ORANGE_BRANDING_STAGE ?? 'after'
// Preserve the original branding review when collecting new verification evidence.
const root = pathToFileURL(
  path.resolve(process.env.E2E_ARTIFACT_DIR ?? 'test-results/evidence', 'orange-branding') + '/',
)
const results = []
await mkdir(new URL('screenshots/', root), { recursive: true })
await mkdir(new URL('validation/', root), { recursive: true })

async function replay(page) {
  // Unrecorded reads and mutation operations never escape to the live service.
  const state = await uxCatalogue(page)
  await page.route('**/api/**', async (route) => {
    const q = route.request(),
      u = new URL(q.url())
    const key = `${q.method()} ${u.pathname}${u.search}${q.method() === 'POST' ? ` ${q.postData()}` : ''}`
    const r = responses[key] ?? (q.method() === 'GET' ? responses[`GET ${u.pathname}`] : undefined)
    if (!r) return route.fallback()
    await route.fulfill({ status: r.status, json: r.body })
  })
  return state.unexpected
}

for (const [name, route, parent, actions] of cases) {
  test(`restrained orange branding: ${name}`, async ({ page }) => {
    const unknown = await replay(page),
      errors = []
    page.on('pageerror', (e) => errors.push(e.message))
    page.on('console', (e) => {
      if (
        e.type() === 'error' &&
        !/\/source-systems\/\d+\/(connection|schedule)$/.test(e.location().url)
      )
        errors.push(e.text())
    })
    await page.clock.setFixedTime(new Date('2026-10-24T12:00:00Z'))
    for (const v of [
      { width: 1440, height: 900 },
      { width: 1920, height: 1080 },
      { width: 2560, height: 1440 },
      { width: 390, height: 844 },
      { width: 1440, height: 900, theme: 'dark' },
    ]) {
      await page.setViewportSize(v)
      await page.emulateMedia({ colorScheme: v.theme ?? 'light' })
      await page.goto(`/?orange-branding=${name}#${route}`)
      await page.waitForLoadState('networkidle')
      await expect(page.locator('#main-content h1').first()).toBeVisible()
      // Product visual baselines require a populated, successful collection rather than an error shell.
      if (route === 'products') {
        await expect(page.locator('.data-products-table tbody tr').first()).toBeVisible()
        await expect(page.getByRole('alert')).toHaveCount(0)
      }
      await page.waitForFunction(() => !document.querySelector('#main-content [aria-busy=true]'))
      await page.evaluate(() => document.fonts.ready)
      await expect(page.locator('vite-error-overlay')).toHaveCount(0)
      const crumbs = page.getByRole('navigation', { name: 'Breadcrumb', exact: true })
      await expect(crumbs).toHaveCount(1)
      await expect(crumbs.locator('[aria-current=page]')).toHaveCount(1)
      await expect(crumbs.locator('a[aria-current=page]')).toHaveCount(0)
      // Theme resolution and its short color transition may finish after the page's API reads.
      await expect(page.locator('html')).toHaveAttribute('data-theme', v.theme ?? 'light')
      // The navigation and page columns reflow after a viewport change.
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth))
        .toBeLessThanOrEqual(0)
      // Check the color of whichever navigation owner is active after responsive layout settles.
      if (stage !== 'before' && parent) {
        await expect
          .poll(() =>
            page.evaluate(
              ({ theme }) => {
                const active = document.querySelector(
                  '#primary-navigation > [aria-current=page], .more-trigger.is-active',
                )
                if (!active) return false
                const marker = document.createElement('span')
                marker.style.color = 'var(--navigation-hover-text)'
                active.append(marker)
                const groupedColor = getComputedStyle(marker).color
                marker.remove()
                const expected = active.matches('.more-trigger')
                  ? groupedColor
                  : theme === 'dark'
                    ? 'rgb(245, 247, 245)'
                    : 'rgb(16, 38, 74)'
                return getComputedStyle(active).color === expected
              },
              { theme: v.theme ?? 'light' },
            ),
          )
          .toBe(true)
      }
      const measured = await page.evaluate((parentRoute) => {
        // The global navbar retains its branded indicator independently of breadcrumb text.
        const marker = document.createElement('span')
        marker.style.color = 'var(--navigation-active-indicator)'
        document.querySelector('.primary-navigation').append(marker)
        const navigationIndicator = getComputedStyle(marker).color
        marker.style.color = 'var(--navigation-hover-text)'
        const navigationHoverText = getComputedStyle(marker).color
        marker.remove()
        const box = (e) => {
          const r = e.getBoundingClientRect(),
            s = getComputedStyle(e)
          return {
            x: r.x,
            y: r.y,
            width: r.width,
            height: r.height,
            color: s.color,
            background: s.backgroundColor,
            border: s.borderBottomColor,
            indicator: getComputedStyle(e, '::after').backgroundColor,
            filter: s.backdropFilter,
          }
        }
        return {
          grouped:
            parentRoute &&
            !document.querySelector(`#primary-navigation > a[href="#${parentRoute}"]`),
          navigationIndicator,
          navigationHoverText,
          overflow: document.documentElement.scrollWidth - innerWidth,
          breadcrumb: box(document.querySelector('.app-breadcrumb')),
          current: box(document.querySelector('.app-breadcrumb__current')),
          home: box(document.querySelector('.app-breadcrumb__home')),
          active: [
            ...document.querySelectorAll(
              '#primary-navigation > [aria-current=page], .more-trigger.is-active',
            ),
          ].map((e) => ({ href: e.getAttribute('href'), ...box(e) })),
          actions: [...document.querySelectorAll('.create-button')].map(box),
          headers: [...document.querySelectorAll('.marketplace-page-header')].map(box),
          grids: [...document.querySelectorAll('.marketplace-detail-layout')].map((e) => ({
            columns: getComputedStyle(e).gridTemplateColumns,
            gap: getComputedStyle(e).columnGap,
          })),
        }
      }, parent)
      expect(measured.overflow).toBeLessThanOrEqual(0)
      if (stage !== 'before') {
        expect(measured.active.map((a) => a.href)).toEqual(
          parent ? [measured.grouped ? null : '#' + parent] : [],
        )
        // Draft entry actions are neutral; confirmation actions retain the deliberate orange palette.
        expect(await page.locator('.create-button').count()).toBeGreaterThanOrEqual(actions)
        expect(measured.current.color).toBe(
          v.theme === 'dark' ? 'rgb(183, 200, 232)' : 'rgb(16, 38, 74)',
        )
        expect(measured.home.color).toBe(measured.current.color)
        expect(measured.breadcrumb.filter).toBe('blur(10px)')
        for (const active of measured.active) {
          // Primary destinations use an underline; More uses its selected disclosure surface.
          if (active.href) expect(active.indicator).toBe(measured.navigationIndicator)
        }
        expect(
          Math.min(
            ...(await buttonContrasts(page, '.app-breadcrumb__current')).map(
              (control) => control.ratio,
            ),
          ),
        ).toBeGreaterThanOrEqual(4.5)
      }
      const file = `${name}-${stage}-${v.width}-${v.theme ?? 'light'}.png`
      await page.screenshot({ path: new URL('screenshots/' + file, root).pathname })
      results.push({ name, route, stage, viewport: v, measured, screenshot: 'screenshots/' + file })
    }
    expect(unknown).toEqual([])
    expect(errors).toEqual([])
  })
}

test.afterAll(async () => {
  // Version the new phase's geometry separately from every preserved historical audit.
  if (results.length)
    await writeFile(
      new URL(`${stage}-measurements.json`, root),
      JSON.stringify(results, null, 2) + '\n',
    )
})

// Compare text against its actual rendered surface in resting, hover and keyboard-focus states.
async function contrast(locator, background) {
  return locator.evaluate((e, fallback) => {
    const s = getComputedStyle(e)
    const luminance = (color) => {
      const c = color
        .match(/[\d.]+/g)
        .slice(0, 3)
        .map(Number)
        .map((v) => {
          const n = v / 255
          return n <= 0.04045 ? n / 12.92 : ((n + 0.055) / 1.055) ** 2.4
        })
      return c[0] * 0.2126 + c[1] * 0.7152 + c[2] * 0.0722
    }
    const foreground = luminance(s.color),
      bg = luminance(fallback ?? s.backgroundColor)
    return (Math.max(foreground, bg) + 0.05) / (Math.min(foreground, bg) + 0.05)
  }, background)
}

test('orange actions, keyboard focus, mobile navigation and browser history remain usable', async ({
  page,
}) => {
  test.skip(stage === 'before', 'Interaction assertions target the intentionally updated branding.')
  const unknown = await replay(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/#products/1')
  await expect(page.locator('#primary-navigation > a[aria-current=page]')).toHaveAttribute(
    'href',
    '#products',
  )
  await page.reload()
  await expect(page.locator('#primary-navigation > a[aria-current=page]')).toHaveAttribute(
    'href',
    '#products',
  )
  await page.locator('.app-breadcrumb a[href="#products"]').click()
  const action = page.getByRole('button', { name: 'Create data product', exact: true })
  await expect(action).toHaveAttribute('data-button-variant', 'standard')
  const resting = await action.boundingBox()
  expect(await contrast(action)).toBeGreaterThanOrEqual(4.5)
  await action.hover()
  expect(await contrast(action)).toBeGreaterThanOrEqual(4.5)
  expect(await action.boundingBox()).toEqual(resting)
  await action.focus()
  await page.keyboard.press('Tab')
  await page.keyboard.press('Shift+Tab')
  await expect(action).toBeFocused()
  expect(await action.evaluate((e) => getComputedStyle(e).outlineStyle)).toBe('solid')
  await page.screenshot({ path: new URL('screenshots/products-action-focus.png', root).pathname })
  await page.goBack()
  await expect(page.locator('#primary-navigation > a[aria-current=page]')).toHaveAttribute(
    'href',
    '#products',
  )
  await expect(page.locator('.app-breadcrumb__current')).not.toHaveText('Data products')
  await page.goForward()
  await expect(page.locator('.app-breadcrumb__current')).toHaveText('Data products')
  // The create control still opens the existing route, without saving or submitting any form.
  await action.click()
  await expect(page).toHaveURL(/#products\/create$/)
  await expect(page.locator('#primary-navigation > a[aria-current=page]')).toHaveAttribute(
    'href',
    '#products',
  )
  await page.goBack()
  const clear = page.getByRole('button', { name: 'Clear all', exact: true })
  await expect(clear).not.toHaveClass(/brand-primary/)
  await page.goto('/#business-terms/242')
  const ancestor = page.locator('.app-breadcrumb__link[href="#glossary/32"]')
  await expect(ancestor).toBeVisible()
  await ancestor.click()
  await expect(page).toHaveURL(/#glossary\/32$/)
  await expect(page.locator('#primary-navigation > a[aria-current=page]')).toHaveAttribute(
    'href',
    '#glossary',
  )
  await expect(page.getByRole('heading', { name: 'Workforce', exact: true })).toBeVisible()
  await page.waitForFunction(() => !document.querySelector('#main-content [aria-busy=true]'))
  await page.waitForLoadState('networkidle')
  await page.setViewportSize({ width: 390, height: 844 })
  const toggle = page.getByRole('button', { name: 'Toggle navigation' })
  await toggle.click()
  await expect(toggle).toHaveAttribute('aria-expanded', 'true')
  await page.screenshot({ path: new URL('screenshots/mobile-navigation-open.png', root).pathname })
  await page.getByRole('button', { name: 'More', exact: true }).click()
  await page.locator('#primary-navigation a[href="#use-cases"]').click()
  await expect(toggle).toHaveAttribute('aria-expanded', 'false')
  await expect(page.locator('.more-trigger')).toHaveClass(/is-active/)
  const home = page.locator('.app-breadcrumb a[href="#discover"]')
  await home.focus()
  await page.keyboard.press('Tab')
  // Focus stays visible when moving to the next ordinary control; current breadcrumbs are not links.
  expect(await page.evaluate(() => document.activeElement?.tagName)).not.toBe('BODY')
  expect(unknown).toEqual([])
})

test('Tags management shares orange primary actions and no duplicate breadcrumb', async ({
  page,
}) => {
  test.skip(stage === 'before', 'Dialog verification extends the main-page baseline.')
  const unknown = await replay(page)
  // Browse the existing captured Tag in an isolated paginated response, without creating a record.
  await page.route('**/api/tags?*', (route) =>
    route.fulfill({
      json: { items: [responses['GET /api/tags/5'].body], total: 1, offset: 0, limit: 8 },
    }),
  )
  await page.route('**/api/classifications/effective/batch', async (route) => {
    const targets = route.request().postDataJSON().targets
    const match = Object.values(responses).find(
      (r) =>
        Array.isArray(r.body) && r.body.some((v) => v.target_type === 'TAG' && v.target_id === 5),
    )
    await route.fulfill({
      json: targets.map((t) =>
        match.body.find((v) => v.target_type === t.target_type && v.target_id === t.target_id),
      ),
    })
  })
  await page.goto('/#tags')
  await page.waitForLoadState('networkidle')
  expect(unknown).toEqual([])
  await page.getByRole('button', { name: 'Manage tags', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Manage tags' })
  await expect(dialog.getByText('AI Ready', { exact: true })).toBeVisible()
  await expect(dialog.getByRole('button', { name: 'Create tag', exact: true })).toHaveAttribute(
    'data-button-variant',
    'standard',
  )
  await expect(dialog.locator('.create-button')).toHaveCount(1)
  await page.screenshot({
    path: new URL('screenshots/tags-management-after-1600.png', root).pathname,
  })
  expect(unknown).toEqual([])
})

test('reference viewport retains the current hero and accessible orange accents', async ({
  page,
}) => {
  test.skip(stage === 'before', 'The supplied mockup is compared to the completed implementation.')
  const unknown = await replay(page)
  await page.setViewportSize({ width: 1280, height: 801 })
  await page.goto('/#products')
  await page.waitForLoadState('networkidle')
  // The approved compact navigation now fits this reference desktop width without a hamburger.
  await expect(page.getByRole('button', { name: 'Toggle navigation' })).not.toBeVisible()
  await expect(
    page.getByRole('navigation', { name: 'Primary navigation', exact: true }),
  ).toBeVisible()
  await expect(page.locator('#primary-navigation > a[aria-current=page]')).toHaveAttribute(
    'href',
    '#products',
  )
  await page.screenshot({
    path: new URL('screenshots/products-after-reference-1280.png', root).pathname,
  })
  expect(unknown).toEqual([])
})

for (const theme of ['light', 'dark']) {
  test(`brand action states preserve contrast in ${theme}`, async ({ page }) => {
    test.skip(stage === 'before', 'State probes validate the explicit new variant.')
    const unknown = await replay(page)
    await page.emulateMedia({ colorScheme: theme })
    await page.goto('/#products')
    const action = page.getByRole('button', { name: 'Create data product', exact: true })
    await expect(action).toBeVisible()
    const states = []
    // Reuse the established CDP pseudo-state/alpha-compositing probes without submitting the action.
    for (const disabled of [false, true]) {
      await action.evaluate((e, value) => (e.disabled = value), disabled)
      for (const state of ['default', 'hover', 'focus', 'active']) {
        await forceButtonState(page, state)
        await page.waitForTimeout(200)
        const measurement = (await buttonContrasts(page)).find(
          (c) => c.label === 'Create data product',
        )
        expect(measurement.ratio).toBeGreaterThanOrEqual(measurement.minimum)
        states.push({ disabled, state, ...measurement })
      }
    }
    await writeFile(
      new URL(`validation/action-states-${theme}.json`, root),
      JSON.stringify(states, null, 2) + '\n',
    )
    expect(unknown).toEqual([])
  })
}

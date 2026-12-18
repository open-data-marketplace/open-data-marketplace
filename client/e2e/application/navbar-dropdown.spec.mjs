import { mkdir, writeFile } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { buttonContrasts } from '../fixtures/button-contrast.mjs'
import { orangeCatalogue } from '../fixtures/orange-theme.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'
async function navbarCatalogue(page) {
  // Reuse the audit catalogue; glossary overview counters use valid isolated empty count projections.
  const state = await orangeCatalogue(page)
  // The Tags destination reads its own inventory, independently of tag selectors.
  await page.route(/\/api\/tags\/overview(?:\?|$)/, (route) =>
    route.request().method() === 'GET'
      ? route.fulfill({ json: { items: [], total: 0 } })
      : route.fallback(),
  )
  await page.route(/\/api\/tags(?:\?|$)/, (route) =>
    route.fulfill({ json: { items: [], total: 0 } }),
  )
  await page.route(/\/api\/glossaries\/\d+\/terms(?:\?|$)/, (route) =>
    route.fulfill({ json: { items: [], total: 0, offset: 0, limit: 1 } }),
  )
  return state
}
async function readableNavigation(page) {
  // Measure ordinary navigation links, their descriptions and icon strokes in the actual theme surface.
  const contrast = await buttonContrasts(
    page,
    '.more-panel :is(a, button), .more-trigger, .primary-navigation > a, .header-utilities > :is(a, button), .profile-menu > summary',
  )
  expect(contrast.filter((control) => control.ratio < control.minimum)).toEqual([])
}
const output = process.env.E2E_ARTIFACT_DIR ?? '../docs/design/navbar-validation/current'
const before = process.env.NAV_CAPTURE_PHASE === 'before'
test('More menu retains entity accents across themes and interaction states', async ({ page }) => {
  // Entity tiles retain catalogue identity while text, focus and destinations keep navigation semantics.
  await uxCatalogue(page)
  const accentsOutput = 'test-results/navbar-entity-accents'
  await mkdir(accentsOutput, { recursive: true })
  for (const width of [1440, 390]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height: width === 1440 ? 900 : 844 })
      await page.goto(`/?navbar-entity-accents=${width}-${theme}#discover`)
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
      if (width < 1100)
        await page.getByRole('button', { name: 'Toggle navigation', exact: true }).click()
      const trigger = page.getByRole('button', { name: 'More', exact: true })
      await trigger.click()
      const panel = page.locator('#marketplace-more-panel')
      await expect(panel).toBeVisible()
      const colors = await panel
        .locator('.more-panel__icon:has(.entity-icon)')
        .evaluateAll((tiles) =>
          tiles.map((tile) => ({
            background: getComputedStyle(tile).backgroundColor,
            identity: getComputedStyle(tile.querySelector('.entity-icon')).color,
            glyph: getComputedStyle(tile.querySelector('svg')).color,
          })),
        )
      expect(colors.length).toBeGreaterThan(0)
      expect(new Set(colors.map((color) => color.background)).size).toBeGreaterThan(2)
      expect(new Set(colors.map((color) => color.glyph)).size).toBeGreaterThan(2)
      for (const color of colors) expect(color.glyph).toBe(color.identity)
      await readableNavigation(page)
      await panel.screenshot({ path: `${accentsOutput}/${width}-${theme}.png` })
      const firstItem = panel.locator('section a').first()
      await firstItem.hover()
      await readableNavigation(page)
      await trigger.focus()
      await trigger.press('Tab')
      await expect(firstItem).toBeFocused()
      await expect(firstItem).toHaveCSS('outline-style', 'solid')
      await readableNavigation(page)
      const box = await panel.boundingBox()
      expect(box.x).toBeGreaterThanOrEqual(0)
      expect(box.x + box.width).toBeLessThanOrEqual(width)
      await page.keyboard.press('Escape')
      await expect(panel).toBeHidden()
      await expect(trigger).toBeFocused()
    }
  }
})
// The existing isolated catalogue renders actual navigation without production mutations.
test('grouped navbar visual review', async ({ page }) => {
  await uxCatalogue(page)
  await mkdir(output, { recursive: true })
  const measurements = []
  for (const [name, width, height, theme = 'light'] of [
    ['desktop', 1440, 900],
    ['reference', 1280, 720],
    ['tablet', 768, 1024],
    ['mobile', 390, 844],
    ['dark', 1440, 900, 'dark'],
  ]) {
    await page.setViewportSize({ width, height })
    await page.goto(`/?navbar-review=${name}#discover`)
    await page.waitForLoadState('networkidle')
    await page.evaluate(() => document.fonts.ready)
    await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
    await page.screenshot({ path: `${output}/navbar-${name}-default.png` })
    if (width < 1100)
      await page.getByRole('button', { name: 'Toggle navigation', exact: true }).click()
    await page.locator(before ? '.more-navigation summary' : '.more-navigation > button').click()
    await page.screenshot({ path: `${output}/navbar-${name}-open.png`, fullPage: width < 1100 })
    const panel = page.locator('.more-panel')
    const panelBox = await panel.boundingBox()
    measurements.push({
      name,
      width,
      height,
      theme,
      panel: panelBox,
      header: await page.locator('.global-header').boundingBox(),
    })
    expect(panelBox.x).toBeGreaterThanOrEqual(0)
    expect(panelBox.x + panelBox.width).toBeLessThanOrEqual(width)
    expect(await panel.evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(0)
    // Retain earlier references while covering Source Systems, Integration and sentence-case labels.
    if (width >= 1100 && !before)
      await expect(panel).toHaveScreenshot(`grouped-nav-${name}-catalogue-sections-v8.png`, {
        animations: 'disabled',
        // Rounded borders can differ by a few rasterized edge pixels across Chromium builds.
        maxDiffPixels: 16,
      })
    if (!before) await readableNavigation(page)
    await page.locator('.more-panel a[href="#critical-data-elements"]').hover()
    await page.screenshot({ path: `${output}/navbar-${name}-hover.png` })
    if (!before) await readableNavigation(page)
    if (width < 1100)
      await page
        .locator('.global-header')
        .screenshot({ path: `${output}/navbar-${name}.png`, animations: 'disabled' })
    if (!before) {
      const focused = panel.locator('a[href="#critical-data-elements"]')
      // Keyboard entry exercises :focus-visible rather than pointer-origin programmatic focus.
      await page.locator('.more-trigger').focus()
      // Adaptive promotion changes the number of links before this destination.
      for (const entry of await panel.locator('section a').all()) {
        await page.keyboard.press('Tab')
        if ((await entry.getAttribute('href')) === '#critical-data-elements') break
      }
      await expect(focused).toBeFocused()
      await expect(focused).toHaveCSS('outline-style', 'solid')
      await readableNavigation(page)
      if (width >= 1100) await page.screenshot({ path: `${output}/navbar-${name}-focus.png` })
    }
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
    ).toBeLessThanOrEqual(0)
  }
  await writeFile(`${output}/geometry.json`, JSON.stringify(measurements, null, 2) + '\n')
})

test('navigation disclosure, directory and retained account tools', async ({ page }) => {
  const state = await navbarCatalogue(page)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.goto('/?navbar-actions#discover')
  await page.waitForLoadState('networkidle')
  const nav = page.getByRole('navigation', { name: 'Primary navigation', exact: true })
  const trigger = page.getByRole('button', { name: 'More', exact: true })
  const panel = page.locator('.more-panel')
  // Wider navigation promotes additional destinations while preserving the core order.
  expect((await nav.locator(':scope > a').allTextContents()).slice(0, 5)).toEqual([
    'Home',
    'Data products',
    'Use cases',
    'Data assets',
    'Glossaries',
  ])
  await trigger.click()
  await expect(trigger).toHaveAttribute('aria-expanded', 'true')
  await expect(nav.getByRole('link', { name: 'Home', exact: true })).toHaveAttribute(
    'aria-current',
    'page',
  )
  await expect(trigger).not.toHaveClass(/is-active/)
  await expect(panel.locator('section h2')).toHaveText([
    'Governance',
    'Architecture',
    'Integration',
    'Administration',
  ])
  // Partition coverage is exercised at every transition boundary in navbar-responsive.spec.mjs.
  await expect(panel.getByRole('link', { name: /^Tags/ })).toBeVisible()
  await expect(panel.getByRole('link', { name: /^Application domains/ })).toBeVisible()
  await trigger.click()
  await expect(panel).toBeHidden()
  await trigger.focus()
  await trigger.press('ArrowDown')
  await expect(panel.getByRole('link').first()).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(trigger).toBeFocused()
  await expect(panel).toBeHidden()
  await trigger.press('Space')
  await expect(panel).toBeVisible()
  await page.keyboard.press('Tab')
  await expect(panel.getByRole('link').first()).toBeFocused()
  await page.keyboard.press('Shift+Tab')
  await expect(trigger).toBeFocused()
  await page.locator('.hero h1').click({ position: { x: 2, y: 2 } })
  await expect(panel).toBeHidden()
  // Every real dropdown destination uses the existing hash route without a document reload.
  const documentStarted = await page.evaluate(() => performance.timeOrigin)
  for (const route of [
    'business-terms',
    'critical-data-elements',
    'classifications',
    'domains',
    'application-domains',
  ]) {
    // Adaptive navigation can promote a destination out of More as fonts and available width settle.
    const primaryDestination = nav.locator(`:scope > a[href="#${route}"]`)
    if (await primaryDestination.isVisible()) {
      await primaryDestination.click()
    } else {
      await trigger.click()
      await panel.locator(`a[href="#${route}"]`).click()
    }
    await expect(page).toHaveURL((url) => url.hash === `#${route}`)
    await expect(panel).toBeHidden()
    expect(await page.evaluate(() => performance.timeOrigin)).toBe(documentStarted)
  }
  await trigger.click()
  await panel.getByRole('link', { name: /Tags/ }).click()
  await expect(page).toHaveURL(/#tags$/)
  await expect(page.getByRole('heading', { name: 'Tags', exact: true })).toBeVisible()
  await expect(page.getByRole('status').filter({ hasText: /No (active )?tags yet/ })).toBeVisible()
  await expect(page.getByRole('dialog', { name: 'Manage tags', exact: true })).toHaveCount(0)
  await trigger.click()
  await panel.getByRole('link', { name: 'View all sections', exact: true }).click()
  await expect(page).toHaveURL(/#sections$/)
  await expect(page.getByRole('heading', { name: 'All Marketplace sections' })).toBeVisible()
  await expect(
    page.locator('.section-directory').getByRole('link', { name: 'My tasks', exact: true }),
  ).toBeVisible()
  await page.reload()
  await expect(page.getByRole('heading', { name: 'All Marketplace sections' })).toBeVisible()
  await expect(
    page.locator('.header-utilities').getByRole('link', { name: 'Ask the Agent', exact: true }),
  ).toBeVisible()
  await page.goto('/?navbar-active#domains/11')
  await page.waitForLoadState('networkidle')
  await trigger.click()
  await expect(panel.locator('a[href="#domains"]')).toHaveAttribute('aria-current', 'page')
  await page.screenshot({ path: `${output}/navbar-desktop-active.png`, animations: 'disabled' })
  await page.keyboard.press('Escape')
  expect(errors).toEqual([])
  expect(state.unexpected).toEqual([])
})

test('account and catalogue popups stay exclusive across keyboard navigation and history', async ({
  page,
}) => {
  // Only one header popup should cover the catalogue, and history must dismiss it just like a link.
  await navbarCatalogue(page)
  await mkdir(output, { recursive: true })
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 })
    await page.goto(`/?header-popup-review=${width}#discover`)
    await page.waitForLoadState('networkidle')
    if (width === 390)
      await page.getByRole('button', { name: 'Toggle navigation', exact: true }).click()
    const more = page.locator('.more-trigger')
    const account = page.locator('.profile-menu')
    const summary = account.locator('summary')
    await summary.click()
    await expect(account).toHaveAttribute('open', '')
    // The mobile account panel overlays the navigation, so keyboard users reach More by focus.
    if (width === 390) {
      await more.focus()
      await more.press('Enter')
    } else await more.click()
    await expect(account).not.toHaveAttribute('open', '')
    await expect(more).toHaveAttribute('aria-expanded', 'true')
    await summary.focus()
    await summary.press('Enter')
    await expect(account).toHaveAttribute('open', '')
    await expect(more).toHaveAttribute('aria-expanded', 'false')
    await page.screenshot({ path: `${output}/account-keyboard-${width}.png` })
    await more.focus()
    await more.press('ArrowDown')
    await expect(account).not.toHaveAttribute('open', '')
    await expect(page.locator('.more-panel a').first()).toBeFocused()
    const nav = page.getByRole('navigation', { name: 'Primary navigation', exact: true })
    // Arrow Down has opened More, including promoted destinations on narrow screens.
    await nav.locator('a[href="#products"]').click()
    await summary.focus()
    await summary.press('Enter')
    await expect(account).toHaveAttribute('open', '')
    await page.goBack()
    await expect(page).toHaveURL(/#discover$/)
    await expect(account).not.toHaveAttribute('open', '')
    await page.goForward()
    await expect(page).toHaveURL(/#products$/)
    await expect(account).not.toHaveAttribute('open', '')
  }
})

test('detail routes select their actual navigation owner', async ({ page }) => {
  await navbarCatalogue(page)
  for (const [route] of [
    ['products/1', 'Data Products'],
    ['use-cases/2', 'Use Cases'],
    ['assets/425', 'Data Assets'],
    ['data-quality', 'More'],
    ['glossary/32', 'Glossaries'],
    ['business-terms/242', 'More'],
    ['critical-data-elements/13', 'More'],
    ['classifications/PUBLIC', 'More'],
    ['domains/11', 'More'],
    ['application-domains/1', 'More'],
    ['tags/5', 'More'],
  ]) {
    await page.goto(`/?navbar-owner=${encodeURIComponent(route)}#${route}`)
    await page.waitForLoadState('networkidle')
    const nav = page.getByRole('navigation', { name: 'Primary navigation', exact: true })
    // The same destination can be promoted into the primary row when space permits.
    const owner = nav.locator(':scope > a[aria-current="page"]')
    if (await owner.count()) await expect(owner).toBeVisible()
    else
      await expect(nav.getByRole('button', { name: 'More', exact: true })).toHaveClass(/is-active/)
  }
})

test('primary links and mobile destinations stay reachable', async ({ page }) => {
  await navbarCatalogue(page)
  await page.goto('/?navbar-primary#discover')
  const nav = page.getByRole('navigation', { name: 'Primary navigation', exact: true })
  for (const [label, route] of [
    ['Home', 'discover'],
    ['Data products', 'products'],
    ['Use cases', 'use-cases'],
    ['Data assets', 'assets'],
    ['Glossaries', 'glossary'],
  ]) {
    await nav.getByRole('link', { name: label, exact: true }).click()
    await expect(page).toHaveURL((url) => url.hash === `#${route}`)
    await expect(nav.locator(':scope > a[aria-current="page"]')).toHaveText(label)
  }
  await page.getByRole('button', { name: 'User preferences', exact: true }).click()
  await expect(page.getByRole('dialog', { name: 'User preferences' })).toBeVisible()
  await page.getByRole('button', { name: 'Close preferences', exact: true }).click()
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('button', { name: 'Toggle navigation', exact: true }).click()
  await page.getByRole('button', { name: 'More', exact: true }).click()
  await page.locator('.more-panel a[href="#application-domains"]').click()
  await expect(page).toHaveURL(/#application-domains$/)
  await expect(nav).toBeHidden()
  await expect(page.locator('main h1')).toBeInViewport()
  await page.getByRole('button', { name: 'Toggle navigation', exact: true }).click()
  await page.getByRole('button', { name: 'More', exact: true }).click()
  await page.locator('.more-panel__all').click()
  await expect(page.getByRole('heading', { name: 'All Marketplace sections' })).toBeInViewport()
})

test('public account entry and permission restrictions retain real backend behavior', async ({
  page,
}) => {
  test.skip(process.env.NAV_REAL_API !== '1', 'Opt in only with an isolated local public backend.')
  const config = await page.request.get('/api/config/public')
  expect((await config.json()).access_mode).toBe('public')
  await page.goto('/?navbar-public#discover')
  await page.waitForLoadState('networkidle')
  for (const width of [1440, 1280, 1150, 1024, 768, 390]) {
    await page.setViewportSize({ width, height: 900 })
    await expect(
      page.getByRole('button', { name: 'Sign in / Register', exact: true }),
    ).toBeVisible()
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
    ).toBeLessThanOrEqual(0)
  }
  await page.setViewportSize({ width: 1440, height: 900 })
  await expect(page.locator('.profile-menu')).toHaveCount(0)
  await page.getByRole('button', { name: 'More', exact: true }).click()
  await expect(page.locator('.more-tag-entry')).toBeDisabled()
  await page.locator('.more-panel__all').click()
  await expect(page.locator('.section-directory a[href="#users"]')).toHaveCount(0)
  await expect(
    page.locator('.section-directory').getByRole('button', { name: 'Tags', exact: false }),
  ).toBeDisabled()
  await page.getByRole('button', { name: 'Sign in / Register', exact: true }).click()
  await expect(page.locator('#username')).toBeVisible()
})

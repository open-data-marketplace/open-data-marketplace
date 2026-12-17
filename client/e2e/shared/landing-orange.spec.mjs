import { mkdir, readFile, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'
import { buttonContrasts } from '../fixtures/button-contrast.mjs'

// Keep visual captures deterministic and isolated while exercising the existing page and account components.
const before = process.env.LANDING_CAPTURE_PHASE === 'before'
const review = process.env.LANDING_REVIEW_ONLY === '1'
const output = process.env.E2E_ARTIFACT_DIR ?? 'test-results/landing-orange'
const measurements = []
async function landingCatalogue(page) {
  // Exercise the configured orange preset independently of the bundled installation default.
  return uxCatalogue(page, { preset: 'orange' })
}
test('landing discovery cards precede benefits and keep actions aligned', async ({ page }) => {
  await landingCatalogue(page)
  const recent = JSON.parse(
    await readFile(new URL('../fixtures/page-header-responses.json', import.meta.url), 'utf8'),
  )['GET /api/marketplace-activities/recent'].body
  await page.route('**/api/marketplace-activities/recent', (route) =>
    route.fulfill({
      json: [...recent, { ...recent.at(-1), id: 1149, event_type: 'open' }],
    }),
  )
  await page.goto('/#discover')
  await expect(page.locator('.activity-entry')).toHaveCount(6)
  const breadcrumb = page.getByRole('navigation', { name: 'Breadcrumb', exact: true })
  await expect(breadcrumb).toHaveAttribute('data-breadcrumb-placement', 'integrated')
  await expect(breadcrumb.locator('[aria-current="page"]')).toHaveText('Home')
  await expect(breadcrumb.locator('.app-breadcrumb__home')).toBeVisible()
  await expect(breadcrumb.locator('.app-breadcrumb__active-dot')).toBeVisible()
  await expect(page.locator('.greeting')).toHaveCount(0)
  await page.evaluate(() => document.fonts.ready)
  await mkdir(output, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
    for (const [width, height] of [
      [1280, 984],
      [1440, 900],
      [1920, 1080],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      // Landing content shares the catalogue cap and gutters while the artwork stays full width.
      const containers = await page
        .locator('.welcome > .container, .welcome .hero-inner')
        .evaluateAll((nodes) =>
          nodes.map((node) => {
            const rect = node.getBoundingClientRect()
            return {
              width: rect.width,
              x: rect.x,
              padding: getComputedStyle(node).paddingInlineStart,
            }
          }),
        )
      expect(containers).toHaveLength(2)
      for (const container of containers) {
        expect(container.width).toBe(Math.min(width, 1680))
        expect(container.x).toBe((width - container.width) / 2)
        expect(container.padding).toBe(width <= 540 ? '20px' : width <= 1023 ? '24px' : '32px')
      }
      // The spotlight and the exploration heading share a single spacing step at every width.
      const feature = await page.locator('.marketplace-feature').boundingBox()
      const heading = await page.getByRole('heading', { name: 'Start exploring' }).boundingBox()
      expect(heading.y - (feature.y + feature.height)).toBeCloseTo(16, 1)
      const explore = await page.locator('.explore-grid').boundingBox()
      const benefits = await page.locator('.value-strip').boundingBox()
      expect(explore.y + explore.height).toBeLessThanOrEqual(benefits.y)
      // Desktop choices share a row and a footer baseline; smaller screens wrap naturally.
      if (width >= 1280) {
        const actions = await page
          .locator('.explore-card__action')
          .evaluateAll((nodes) => nodes.map((node) => node.getBoundingClientRect().bottom))
        expect(Math.max(...actions) - Math.min(...actions)).toBeLessThan(1)
      }
      // The navigation recalculates which links fit after a viewport resize.
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth))
        .toBeLessThanOrEqual(0)
      for (const card of await page.locator('.explore-card').all()) {
        const content = await card.locator('.explore-card__content').boundingBox()
        const arrow = await card.locator('.explore-card__action').boundingBox()
        expect(content.y + content.height).toBeLessThanOrEqual(arrow.y)
      }
      await page.screenshot({
        path: path.join(output, `aligned-${width}-${theme}.png`),
        fullPage: true,
      })
    }
  }
})
test.afterAll(async () => {
  // Retain actual control geometry alongside the screenshots used for visual review.
  await mkdir(output, { recursive: true })
  await writeFile(path.join(output, 'measurements.json'), JSON.stringify(measurements, null, 2))
})
test('landing category shortcuts hide whole overflowing chips and restore them on resize', async ({
  page,
}) => {
  await landingCatalogue(page)
  await page.goto('/#discover')
  const row = page.locator('.search-chips')
  await expect(row).toBeVisible()
  await page.evaluate(() => document.fonts.ready)
  for (const theme of ['light', 'dark']) {
    await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
    for (const width of [1920, 1440, 768, 390, 320, 1920]) {
      await page.setViewportSize({ width, height: 900 })
      // Check complete visible controls, not just the absence of a scrollbar.
      await expect(async () => {
        const layout = await row.evaluate((element) => {
          const right =
            element.getBoundingClientRect().right -
            parseFloat(getComputedStyle(element).paddingRight)
          const chips = [...element.querySelectorAll('.chip')]
          return {
            overflow: getComputedStyle(element).overflowX,
            visible: chips
              .filter((chip) => getComputedStyle(chip).visibility !== 'hidden')
              .map((chip) => chip.getBoundingClientRect().right <= right),
            hidden: chips.filter((chip) => getComputedStyle(chip).visibility === 'hidden').length,
            expectedHidden: chips.filter((chip) => chip.getBoundingClientRect().right > right)
              .length,
          }
        })
        expect(layout.overflow).toBe('clip')
        expect(layout.visible.length).toBeGreaterThan(0)
        expect(layout.visible.every(Boolean)).toBe(true)
        expect(layout.hidden).toBe(layout.expectedHidden)
        if (width <= 1440) expect(layout.hidden).toBeGreaterThan(0)
      }).toPass()
      await row.evaluate((element) => (element.scrollLeft = 100))
      expect(await row.evaluate((element) => element.scrollLeft)).toBe(0)
      await expect(page.getByRole('button', { name: 'Business Rules', exact: true })).toHaveCount(
        await row.locator('.chip:visible').filter({ hasText: 'Business Rules' }).count(),
      )
      await page.locator('#search-scope').click()
      await expect(page.getByRole('option', { name: 'Business Rules', exact: true })).toBeVisible()
      await page.keyboard.press('Escape')
      await mkdir(output, { recursive: true })
      await page.screenshot({
        path: path.join(output, `chips-${width}-${theme}.png`),
      })
    }
  }
  // Visible shortcuts retain selection, clearing and keyboard focus feedback.
  const products = row.getByRole('button', { name: 'Data products', exact: true })
  await products.click()
  await expect(products).toHaveAttribute('aria-pressed', 'true')
  await products.click()
  await expect(products).toHaveAttribute('aria-pressed', 'false')
  const terms = row.getByRole('button', { name: 'Business terms', exact: true })
  await terms.focus()
  await expect(terms).toBeFocused()
  await page.setViewportSize({ width: 320, height: 900 })
  await expect(page.locator('#marketplace-search')).toBeFocused()
})
test('landing help browses Data domains and old domain discovery links open the live catalogue', async ({
  page,
}) => {
  // The dialog and retained bookmarks converge on the existing domain catalogue, not sample cards.
  await landingCatalogue(page)
  await page.goto('/#catalogue-domains')
  await expect(page).toHaveURL(/#domains$/)
  await expect(page.getByRole('heading', { name: 'Data domains', exact: true })).toBeVisible()
  await mkdir(output, { recursive: true })
  for (const theme of ['light', 'dark']) {
    for (const width of [1440, 1920, 768, 390]) {
      await page.setViewportSize({ width, height: 900 })
      await page.goto('/#discover')
      await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
      await page.locator('.purpose-panel button').click()
      const dialog = page.getByRole('dialog', { name: 'Trusted data for a brighter tomorrow' })
      await expect(dialog).toBeVisible()
      const browse = dialog.getByRole('link', { name: 'Browse domains', exact: true })
      await expect(browse).toHaveAttribute('href', '#domains')
      await dialog.screenshot({ path: path.join(output, `browse-dialog-${width}-${theme}.png`) })
      await browse.click()
      await expect(page).toHaveURL(/#domains$/)
      await expect(page.getByRole('heading', { name: 'Data domains', exact: true })).toBeVisible()
      await expect(dialog).not.toBeVisible()
      await page.screenshot({ path: path.join(output, `domains-${width}-${theme}.png`) })
    }
  }
})
test('landing search scope fits full labels without resizing its trigger', async ({ page }) => {
  // Only the open panel grows; the integrated search controls keep their existing geometry.
  await landingCatalogue(page)
  await page.goto('/#discover')
  const scope = page.getByRole('combobox', { name: 'Search scope', exact: true })
  await expect(scope).toBeVisible()
  await mkdir(output, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
    for (const width of [1440, 1920, 768, 390, 320]) {
      await page.setViewportSize({ width, height: 900 })
      const triggerBefore = await scope.boundingBox()
      await scope.hover()
      await expect(scope).toHaveCSS('border-radius', '9px')
      await page.locator('.search-control').screenshot({
        path: path.join(output, `scope-hover-${width}-${theme}.png`),
      })
      await scope.click()
      await expect(scope).toHaveAttribute('aria-expanded', 'true')
      await expect(page.getByRole('listbox', { name: 'Search scope', exact: true })).toBeVisible()
      await expect(scope).toHaveCSS('border-radius', '9px')
      expect(await scope.boundingBox()).toEqual(triggerBefore)
      const panel = page.locator('.app-select__menu')
      const bounds = await panel.boundingBox()
      expect(bounds.width).toBeGreaterThanOrEqual(triggerBefore.width)
      if (width > 540) expect(bounds.width).toBeGreaterThan(triggerBefore.width)
      expect(bounds.x).toBeGreaterThanOrEqual(12)
      expect(bounds.x + bounds.width).toBeLessThanOrEqual(width - 12)
      expect(bounds.y).toBeGreaterThanOrEqual(triggerBefore.y + triggerBefore.height)
      const clipped = await panel
        .locator('.app-select__option-label')
        .evaluateAll((labels) =>
          labels
            .filter((label) => label.scrollWidth > label.clientWidth)
            .map((label) => label.textContent),
        )
      expect(clipped).toEqual([])
      await page.screenshot({
        path: path.join(output, `scope-open-${width}-${theme}.png`),
      })
      await page.keyboard.press('Escape')
      await expect(scope).toBeFocused()
      await expect(scope).toHaveCSS('border-radius', '9px')
      await page.locator('.search-control').screenshot({
        path: path.join(output, `scope-focus-${width}-${theme}.png`),
      })
      await scope.press('ArrowDown')
      await scope.press('End')
      await scope.press('Enter')
      await expect(scope).toHaveText('Business Rules')
      expect((await scope.boundingBox()).width).toBe(triggerBefore.width)
      await scope.press('ArrowDown')
      await scope.press('Home')
      await scope.press('Enter')
      await expect(scope).toHaveText('All')
    }
  }
})
for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [1280, 984, 'light'],
  [1920, 1080, 'light'],
  [768, 1024, 'light'],
  [390, 844, 'light'],
  [1440, 900, 'dark'],
]) {
  test(`landing orange composition ${width} ${theme}`, async ({ page }) => {
    const state = await landingCatalogue(page),
      errors = []
    page.on('pageerror', (e) => errors.push(e.message))
    page.on('console', (m) => {
      if (m.type() === 'error') errors.push(m.text())
    })
    await page.setViewportSize({ width, height })
    await page.goto('/#discover')
    await page.waitForLoadState('networkidle')
    await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
    await page.evaluate(() => document.fonts.ready)
    const hero = page.locator('.welcome .hero'),
      avatar = page.locator('.profile-menu .avatar'),
      prefix = `${before ? 'before' : 'after'}-${width}-${theme}`
    await expect(hero.getByRole('heading', { level: 1 })).toHaveText('Discover trusted data')
    await mkdir(output, { recursive: true })
    measurements.push(
      await page.evaluate(
        ({ width, height, theme }) => {
          const box = (selector) => {
            const element = document.querySelector(selector)
            const rect = element.getBoundingClientRect(),
              style = getComputedStyle(element)
            return {
              x: rect.x,
              y: rect.y,
              width: rect.width,
              height: rect.height,
              color: style.color,
              background: style.backgroundColor,
              radius: style.borderRadius,
            }
          }
          return {
            width,
            height,
            theme,
            hero: box('.welcome .hero'),
            search: box('.search-control'),
            avatar: box('.profile-menu .avatar'),
            promo: box('.marketplace-feature'),
            side: box('.purpose-panel'),
            benefits: box('.value-strip'),
            explore: box('.start-exploring'),
            activity: box('.activity-panel'),
            overflow: document.documentElement.scrollWidth - innerWidth,
          }
        },
        { width, height, theme },
      ),
    )
    const geometry = measurements.at(-1)
    expect(Math.abs(geometry.promo.x - geometry.search.x)).toBeLessThanOrEqual(1)
    if (width >= 1280) {
      expect(Math.abs(geometry.promo.y - geometry.side.y)).toBeLessThanOrEqual(1)
      expect(geometry.side.x).toBeGreaterThan(geometry.promo.x + geometry.promo.width)
    }
    await page.screenshot({ path: path.join(output, `${prefix}-page.png`), fullPage: true })
    // Preserve region crops and complete mobile content, including the lower activity sidebar.
    const regions = {
      promo: '.marketplace-feature',
      leaf: '.marketplace-feature__visual',
      benefits: '.value-strip',
      explore: '.start-exploring',
      activity: '.activity-panel',
    }
    for (const [name, selector] of Object.entries(regions)) {
      await expect(page.locator(selector)).toBeVisible()
      await page.locator(selector).screenshot({ path: path.join(output, `${prefix}-${name}.png`) })
    }
    // The folded illustration must remain decorative and scale uniformly in every card layout.
    const leaf = page.locator('.marketplace-feature__leaf')
    await expect(leaf).toHaveAttribute('preserveAspectRatio', 'xMidYMid meet')
    await expect(leaf).toHaveAttribute('aria-hidden', 'true')
    const scale = await leaf.evaluate((node) => ({
      x: node.getScreenCTM().a,
      y: node.getScreenCTM().d,
    }))
    expect(scale.x).toBeCloseTo(scale.y, 5)
    await expect(page.locator('.value-strip__item')).toHaveCount(4)
    await expect(page.locator('.explore-card')).toHaveCount(4)
    await page.evaluate(() => {
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
    })
    // Current discovery includes Glossaries and Logical Models in the shared landing layout.
    if (!before && !review && width === 1440 && theme === 'light') {
      await page.evaluate(() => scrollTo(0, 0))
      await expect(page).toHaveScreenshot('landing-desktop-catalogue-search-types-v9.png', {
        fullPage: true,
        animations: 'disabled',
      })
      for (const name of ['promo', 'leaf', 'explore', 'activity'])
        await expect(page.locator(regions[name])).toHaveScreenshot(
          `landing-${name}-shared-layout-v9.png`,
          {
            animations: 'disabled',
          },
        )
    }
    if (!before && !review && width === 390) {
      // Region captures scroll the page; reset before full-page capture so fixed controls remain off-screen.
      await page.evaluate(() => scrollTo(0, 0))
      await expect(page).toHaveScreenshot('landing-mobile-catalogue-search-types-v9.png', {
        fullPage: true,
        animations: 'disabled',
      })
    }
    await page.evaluate(() => scrollTo(0, 0))
    await hero.screenshot({ path: path.join(output, `${prefix}-hero.png`) })
    await avatar.screenshot({ path: path.join(output, `${prefix}-avatar.png`) })
    if (!before) {
      const button = hero.getByRole('button', { name: 'Search', exact: true })
      await expect(button).toBeVisible()
      // Landing controls keep their brighter palette without recoloring shared application actions.
      const cta = page.locator('.marketplace-feature__cta')
      for (const control of [button, cta])
        expect(await control.evaluate((element) => getComputedStyle(element).backgroundColor)).toBe(
          'rgb(204, 76, 0)',
        )
      expect(
        await page
          .locator('.welcome .search-control > .icon')
          .evaluate((element) => getComputedStyle(element).color),
      ).toBe('rgb(255, 102, 0)')
      if (width >= 1280) {
        const searchBox = await page.locator('.welcome .search-control').boundingBox()
        expect(searchBox.height).toBeLessThanOrEqual(width === 1280 ? 48 : 52)
      }
      await cta.hover()
      expect(
        (await buttonContrasts(page)).find((control) => control.label === 'Explore the marketplace')
          .ratio,
      ).toBeGreaterThanOrEqual(4.5)
      // Account initials use the approved navbar's navy-on-peach treatment in both themes.
      const avatarContrast = await avatar.evaluate((element) => {
        const style = getComputedStyle(element)
        return { color: style.color, background: style.backgroundColor }
      })
      expect(avatarContrast.color).toBe('rgb(7, 27, 58)')
      expect(avatarContrast.background).toBe('rgb(255, 227, 210)')
      await page
        .locator('.search-control')
        .screenshot({ path: path.join(output, `${prefix}-search.png`) })
      expect(
        (await buttonContrasts(page)).find((x) => x.label === 'Search').ratio,
      ).toBeGreaterThanOrEqual(4.5)
      const asset = await hero.evaluate(async (element) => {
        const url = getComputedStyle(element).backgroundImage.match(/url\(["']?(.*?)["']?\)/)[1],
          image = new Image()
        image.src = url
        await image.decode()
        return { url, width: image.naturalWidth, height: image.naturalHeight }
      })
      expect(asset.url).toContain(
        theme === 'dark' ? 'hero-home-acme-dark.webp' : 'hero-home-acme.webp',
      )
      expect(asset.width).toBe(1920)
      expect(asset.height).toBe(640)
      // The integrated breadcrumb and greeting-free layout keep the desktop landing banner compact.
      if (width >= 1280) {
        const compactHeight = width === 1280 ? 291 : width === 1920 ? 302.265625 : 301.375
        expect(geometry.hero.height).toBeCloseTo(compactHeight, 0)
        // The slogan stays legible on the photograph without affecting the search layout.
        const slogan = page.locator('.hero-brand')
        await expect(slogan).toBeVisible()
        const treatment = await slogan.evaluate((element) => {
          const style = getComputedStyle(element)
          return {
            color: style.color,
            background: style.backgroundColor,
            border: style.borderWidth,
          }
        })
        expect(treatment.color).toBe('rgb(255, 255, 255)')
        expect(treatment.background).not.toBe('rgba(0, 0, 0, 0)')
        expect(treatment.border).toBe('0px')

        // The approved bundled photo fills the same frame at every appearance.
        await expect(hero).toHaveCSS('background-size', 'cover')
      }
      if (width === 1440 && !review) {
        // Daylight retains its pixel reference; the new night artwork has a dedicated appearance regression.
        if (theme === 'light')
          await expect(hero).toHaveScreenshot('landing-hero-catalogue-search-types-light-v9.png', {
            animations: 'disabled',
            maxDiffPixelRatio: 0.002,
          })
        await expect(avatar).toHaveScreenshot(`landing-avatar-grouped-navbar-v5-${theme}.png`, {
          animations: 'disabled',
        })
      }
      await button.hover()
      expect(
        (await buttonContrasts(page)).find((x) => x.label === 'Search').ratio,
      ).toBeGreaterThanOrEqual(4.5)
      await button.screenshot({ path: path.join(output, `${prefix}-search-hover.png`) })
      await button.focus()
      expect(await button.evaluate((e) => getComputedStyle(e).outlineStyle)).toBe('solid')
    }
    await avatar.hover()
    await avatar.screenshot({ path: path.join(output, `${prefix}-avatar-hover.png`) })
    await page.locator('.profile-menu summary').click()
    await expect(page.locator('.profile-panel')).toBeVisible()
    await page.screenshot({ path: path.join(output, `${prefix}-account-menu.png`) })
    await page.locator('.profile-menu summary').click()
    if (width === 390) {
      await page.getByRole('button', { name: 'Toggle navigation' }).click()
      await expect(
        page.getByRole('navigation', { name: 'Primary navigation', exact: true }),
      ).toBeVisible()
    }
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
    ).toBeLessThanOrEqual(0)
    expect(errors).toEqual([])
    expect(state.unexpected).toEqual([])
  })
}
test('landing search retains scope, keyboard submission, navbar navigation and public sign-in', async ({
  page,
}) => {
  test.skip(before, 'Before captures do not require the new submit affordance.')
  const state = await landingCatalogue(page)
  await page.goto('/#discover')
  const input = page.locator('#marketplace-search')
  await expect(input).toBeVisible()
  await page.getByRole('button', { name: 'Search', exact: true }).click()
  await expect(page).toHaveURL(/#discover$/)
  await input.fill('Customer')
  await page.getByRole('button', { name: 'Search', exact: true }).click()
  await expect(page).toHaveURL(/#search\?q=Customer$/)
  await expect(page.locator('a[href="#products/1"]').first()).toBeVisible()
  await page.goto('/#discover')
  await page.locator('#marketplace-search').fill('Customer')
  await page.locator('#marketplace-search').press('Enter')
  await expect(page).toHaveURL(/#search\?q=Customer$/)
  await page
    .getByRole('navigation', { name: 'Primary navigation', exact: true })
    .getByRole('link', { name: 'Data products', exact: true })
    .click()
  await expect(page.locator('.data-products-table tbody tr').first()).toBeVisible()
  await page.goto('/#discover')
  await page.locator('#search-scope').click()
  await page.getByRole('option', { name: 'Data products', exact: true }).click()
  await page.locator('#marketplace-search').fill('Customer')
  await page.getByRole('button', { name: 'Search', exact: true }).click()
  await expect(page).toHaveURL(/#search\?q=Customer&type=data-products$/)
  expect(state.unexpected).toEqual([])
  // Anonymous browsing uses the same shell and its existing authentication entry point.
  await page.route('**/api/config/public', (route) =>
    route.fulfill({
      json: { access_mode: 'public', authentication_enabled: true, registration_enabled: true },
    }),
  )
  await page.route('**/api/auth/session', (route) => route.fulfill({ json: null }))
  await page.route('**/api/auth/providers', (route) =>
    route.fulfill({ json: { local: true, microsoft: false, google: false } }),
  )
  await page.route('**/api/auth/me', (route) =>
    route.fulfill({ status: 401, json: { detail: 'Not authenticated' } }),
  )
  await page.goto('/?public-landing#discover')
  await expect(page.getByRole('button', { name: 'Sign in / Register', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Sign in / Register', exact: true }).click()
  await expect(page.locator('#username')).toBeVisible()
})

test('complete landing navigation, shortcuts and approved More dropdown', async ({ page }) => {
  const state = await landingCatalogue(page)
  // These additional destinations use explicit read-only fixtures rather than letting unrecorded reads fail.
  await page.route('**/api/glossaries/*/terms**', (route) => route.fulfill({ json: [] }))
  await page.route('**/api/marketplace-activities/feed**', (route) =>
    route.fulfill({
      json: {
        items: [],
        total: 0,
        summary: { views: 0, opens: 0, favorites: 0, search_clicks: 0 },
      },
    }),
  )
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/#discover')
  const nav = page.getByRole('navigation', { name: 'Primary navigation', exact: true })
  await expect(nav.locator(':scope > a')).toHaveText([
    'Home',
    'Data products',
    'Use cases',
    'Data assets',
    'Glossaries',
    'Data issues',
    'Data quality',
  ])
  await page.locator('.more-navigation > button').click()
  await expect(page.locator('.more-panel')).toBeVisible()
  await page.locator('.more-panel').screenshot({ path: path.join(output, 'more-dropdown.png') })
  await expect(page.locator('.more-panel section h2')).toHaveText([
    'Governance',
    'Architecture',
    'Integration',
    'Administration',
  ])
  await page.keyboard.press('Escape')
  await expect(page.locator('.more-navigation > button')).toHaveAttribute('aria-expanded', 'false')
  await expect(page.locator('.more-navigation > button')).toBeFocused()
  await page.locator('.more-navigation > button').click()
  // The title's centre lies below the open dropdown; use its unobstructed left edge.
  await page.locator('.hero h1').click({ position: { x: 5, y: 5 } })
  await expect(page.locator('.more-panel')).not.toBeVisible()
  for (const route of ['products', 'domains', 'glossary', 'use-cases']) {
    await page.goto('/#discover')
    await page.locator(`.explore-card[href="#${route}"]`).click()
    await expect(page).toHaveURL(new RegExp(`#${route}$`))
    await expect(page.locator('#main-content h1').first()).toBeVisible()
  }
  await page.goto('/#discover')
  await page.locator('.marketplace-feature__cta').click()
  await expect(page).toHaveURL(/#products$/)
  await page.goto('/#discover')
  await page.locator('.purpose-panel button').click()
  await expect(page.locator('dialog[open] #help-title')).toBeVisible()
  await page.getByRole('button', { name: 'Close help', exact: true }).click()
  await page
    .locator('.search-chips')
    .getByRole('button', { name: 'Data products', exact: true })
    .click()
  await expect(page.locator('#search-scope')).toContainText('Data products')
  await page.locator('#marketplace-search').fill('Customer')
  await page.locator('.hero-search-button').click()
  await expect(page).toHaveURL(/type=data-products/)
  await page.goto('/#discover')
  await page.locator('.activity-entry a').first().click()
  await expect(page).toHaveURL(/#domains\/11$/)
  await page.goto('/#discover')
  await page.locator('.activity-panel .section-heading a').click()
  await expect(page).toHaveURL(/#activity$/)
  await page.goto('/#discover')
  await page.locator('.more-navigation > button').click()
  await page.locator('.more-panel a[href="#application-domains"]').click()
  await expect(page).toHaveURL(/#application-domains$/)
  await expect(page.locator('.more-navigation > button')).toHaveClass(/is-active/)
  await page.goBack()
  await expect(page).toHaveURL(/#discover$/)
  await expect(nav.locator(':scope > a[aria-current="page"]')).toHaveText('Home')
  expect(state.unexpected).toEqual([])
})

test('landing activity distinguishes loading, empty and failed reads with recovery', async ({
  page,
}) => {
  await landingCatalogue(page)
  let mode = 'loading',
    release
  await page.route('**/api/marketplace-activities/recent', async (route) => {
    if (mode === 'loading')
      await new Promise((resolve) => {
        release = resolve
      })
    return route.fulfill(
      mode === 'error'
        ? { status: 503, json: { detail: 'Controlled isolated failure' } }
        : { json: [] },
    )
  })
  await page.goto('/#discover')
  await expect(page.locator('.activity-panel [role="status"]')).toContainText(
    'Loading recent activity',
  )
  await page
    .locator('.activity-panel')
    .screenshot({ path: path.join(output, 'activity-loading.png') })
  mode = 'empty'
  release()
  await expect(page.locator('.activity-panel')).toContainText('No recent activity yet.')
  await page
    .locator('.activity-panel')
    .screenshot({ path: path.join(output, 'activity-empty.png') })
  mode = 'error'
  await page.reload()
  await expect(page.locator('.activity-panel [role="alert"]')).toContainText(
    'Recent activity could not be loaded.',
  )
  await page
    .locator('.activity-panel')
    .screenshot({ path: path.join(output, 'activity-error.png') })
  mode = 'empty'
  await page.locator('.activity-panel').getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(page.locator('.activity-panel [role="alert"]')).toHaveCount(0)
  await expect(page.locator('.activity-panel')).toContainText('No recent activity yet.')
})

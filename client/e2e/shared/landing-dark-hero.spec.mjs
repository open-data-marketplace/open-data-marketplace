import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'
import { buttonContrasts } from '../fixtures/button-contrast.mjs'
import branding from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

test('Discover tints the building with each palette and keeps the companion leaf green', async ({
  page,
}, testInfo) => {
  // The installation accent belongs to the photo glaze; the folded companion stays green.
  await uxCatalogue(page)
  await page.goto('/#discover')
  const feature = page.locator('.marketplace-feature')
  const leaf = feature.locator('.marketplace-feature__leaf')
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    let greenFold
    for (const preset of ['blue', 'orange', 'teal', 'purple', 'slate']) {
      await page.evaluate((value) => (document.documentElement.dataset.brand = value), preset)
      const appearance = await leaf.evaluate((element) => {
        const style = getComputedStyle(element)
        return {
          tint: style.getPropertyValue('--landing-leaf-photo-tint').trim(),
          accent: style.getPropertyValue('--brand-motif').trim(),
          opacity: Number(
            getComputedStyle(element.querySelector('.marketplace-feature__photo-glaze')).opacity,
          ),
          fold: style.getPropertyValue('--landing-leaf-fold-start').trim(),
        }
      })
      expect(appearance.tint).toBe(appearance.accent)
      expect(appearance.opacity).toBeGreaterThan(0)
      expect(appearance.opacity).toBeLessThan(0.5)
      if (greenFold === undefined) greenFold = appearance.fold
      expect(appearance.fold).toBe(greenFold)
      await leaf.locator('image').evaluate(async (element) => {
        // Wait for real photo bytes so screenshots also verify the building artwork loaded.
        const image = new Image()
        image.src = element.getAttribute('href') ?? ''
        await image.decode()
      })
      for (const width of [1440, 390]) {
        await page.setViewportSize({ width, height: 900 })
        await feature.screenshot({
          path: testInfo.outputPath(`leaves-${preset}-${theme}-${width}.png`),
        })
      }
    }
  }
})

test('Discover gives default bundled artwork a responsive crop in both themes', async ({
  page,
}, testInfo) => {
  // The bundled photograph keeps its desktop composition and fills the narrow hero.
  await uxCatalogue(page)
  await page.goto('/#discover')
  const hero = page.locator('.welcome .hero')
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    for (const [width, height] of [
      [1440, 900],
      [1920, 1080],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      await expect(hero).toHaveCSS('background-position', width <= 768 ? '65% 50%' : '100% 70%')
      await expect(hero).toHaveCSS('background-size', width <= 768 ? 'cover' : '90% auto')
      await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBe(width)
      await page.screenshot({ path: testInfo.outputPath(`discover-${theme}-${width}.png`) })
    }
  }
})

test('Discover aligns the feature and purpose panels when they sit side by side', async ({
  page,
}) => {
  await uxCatalogue(page)
  await page.goto('/#discover')
  const feature = page.locator('.marketplace-feature')
  const purpose = page.locator('.purpose-panel')
  await expect(feature).toBeVisible()
  await expect(purpose).toBeVisible()
  await page.evaluate(() => document.fonts.ready)

  // The shared row follows the copy as it wraps at different desktop widths.
  for (const width of [1024, 1440, 1920]) {
    await page.setViewportSize({ width, height: 900 })
    const featureBox = await feature.boundingBox()
    const purposeBox = await purpose.boundingBox()
    expect(featureBox.y).toBe(purposeBox.y)
    expect(featureBox.height).toBe(purposeBox.height)
    const explorationBox = await page.locator('.start-exploring').boundingBox()
    const benefitsBox = await page.locator('.value-strip').boundingBox()
    expect(benefitsBox.y).toBeGreaterThan(explorationBox.y + explorationBox.height)
  }

  // Stacked panels can each grow to fit their own content on small screens.
  await page.setViewportSize({ width: 390, height: 844 })
  const featureBox = await feature.boundingBox()
  const purposeBox = await purpose.boundingBox()
  expect(featureBox.y + featureBox.height).toBeLessThan(purposeBox.y)
})

// The bundled imagery and controls follow appearance changes.
test('Discover switches the bundled photo and adapts its controls to dark mode', async ({
  page,
}) => {
  await uxCatalogue(page)
  await page.goto('/#discover')
  const hero = page.locator('.welcome .hero')
  await expect(hero).toBeVisible()
  const readAppearance = () =>
    hero.evaluate((element) => ({
      image: getComputedStyle(element).backgroundImage,
      heading: getComputedStyle(element.querySelector('h1')).color,
      search: getComputedStyle(element.querySelector('.search-control')).backgroundColor,
      placeholder: getComputedStyle(element.querySelector('input'), '::placeholder').color,
      chip: getComputedStyle(element.querySelector('.chip')).backgroundColor,
    }))
  const daylight = await readAppearance()
  expect(daylight.image).toContain('hero-home-acme.webp')
  expect(daylight.heading).toBe('rgb(7, 27, 58)')

  // Mounted content updates immediately when the visitor changes appearance.
  await page.evaluate(() => (document.documentElement.dataset.theme = 'dark'))
  const night = await readAppearance()
  expect(night.image).toContain('hero-home-acme-dark.webp')
  expect(night.heading).toBe('rgb(245, 247, 245)')
  expect(night.search).not.toBe(daylight.search)
  expect(night.placeholder).not.toBe(daylight.placeholder)
  expect(night.chip).not.toBe(daylight.chip)
  // The slogan yields to the message at tablet widths instead of covering the description.
  await page.setViewportSize({ width: 1024, height: 900 })
  await expect(page.locator('.hero-brand')).toBeHidden()
  await page.setViewportSize({ width: 1600, height: 1000 })
  await page.evaluate(() => (document.documentElement.dataset.theme = 'light'))
  expect(await readAppearance()).toEqual(daylight)
})

test('Blue uses the Acme hero and a matching breadcrumb in both appearances', async ({ page }) => {
  await uxCatalogue(page)
  await page.route('**/api/branding/public', (route) =>
    route.fulfill({ json: { ...branding, preset: 'blue', revision: 1 } }),
  )
  await page.goto('/#discover')
  const hero = page.locator('.welcome .hero')
  await expect(hero).toBeVisible()

  // The cooler fallback and breadcrumb follow the saved palette when appearance changes.
  for (const appearance of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: appearance })
    await expect(page.locator('html')).toHaveAttribute('data-theme', appearance)
    const heroImage = appearance === 'dark' ? /hero-home-acme-dark\.webp/ : /hero-home-acme\.webp/
    await expect(hero).toHaveCSS('background-image', heroImage)
    const breadcrumbSurface = await hero
      .locator('.app-breadcrumb')
      .evaluate((element) => getComputedStyle(element).getPropertyValue('--breadcrumb-surface'))
    expect(breadcrumbSurface).toContain('#2563eb')
    if (appearance === 'dark')
      await expect(hero.locator('.app-breadcrumb__current')).toHaveCSS(
        'color',
        'rgb(147, 197, 253)',
      )
  }
})

test('Discover preserves uploaded hero artwork and its focal point in dark mode', async ({
  page,
}) => {
  await uxCatalogue(page)
  await page.route('**/api/branding/public', (route) =>
    route.fulfill({
      json: {
        ...branding,
        preset: 'blue',
        revision: 1,
        hero: 'a'.repeat(32),
        focal_x: 25,
        focal_y: 75,
      },
    }),
  )
  await page.goto('/#discover')
  const hero = page.locator('.welcome .hero')
  await expect(hero).toBeVisible()
  // Custom installations retain their configured artwork in either appearance.
  for (const theme of ['light', 'dark']) {
    await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
    const style = await hero.evaluate((element) => ({
      image: getComputedStyle(element).backgroundImage,
      position: getComputedStyle(element).backgroundPosition,
    }))
    expect(style.image).toContain(`/api/branding/assets/${'a'.repeat(32)}`)
    expect(style.image).toContain('hero-home-acme.webp')
    // Chromium may serialize an identical position for both layers as a single value.
    expect(new Set(style.position.split(', '))).toEqual(new Set(['25% 75%']))
  }
})

// Appearance changes retain the supplied city crop while adapting its glaze and companion fold.
test('Discover retains the city leaf and adapts its shading across appearances', async ({
  page,
}) => {
  await uxCatalogue(page)
  await page.goto('/#discover')
  const leaf = page.locator('.marketplace-feature__leaf')
  const badge = page.locator('.marketplace-feature__eyebrow')
  const photo = leaf.locator('image')
  await expect(leaf).toBeVisible()
  await expect(photo).toHaveAttribute('href', /marketplace-leaf-city\.webp/)
  const appearance = () =>
    badge.evaluate((element) => {
      const style = getComputedStyle(element)
      return { surface: style.backgroundColor, text: style.color, border: style.boxShadow }
    })
  const daylight = await appearance()
  const leafSize = await leaf.boundingBox()
  const cityPhoto = await photo.getAttribute('href')

  // The city remains inside the same mask and crop when the visitor changes appearance.
  await page.emulateMedia({ colorScheme: 'dark' })
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await expect(photo).toHaveAttribute('href', cityPhoto)
  await expect(photo).toHaveAttribute('preserveAspectRatio', 'xMidYMid slice')
  await expect(leaf.locator('foreignObject')).toHaveCount(0)
  await photo.evaluate(async (element) => {
    const image = new Image()
    image.src = element.getAttribute('href') ?? ''
    await image.decode()
  })
  expect(await leaf.boundingBox()).toEqual(leafSize)
  expect(await appearance()).not.toEqual(daylight)
  const contrast = await buttonContrasts(page, '.marketplace-feature__eyebrow')
  expect(contrast[0].ratio).toBeGreaterThanOrEqual(4.5)
  await expect(leaf).toHaveAttribute('aria-hidden', 'true')

  // Returning to daylight restores its original badge, photograph and fold colors.
  await page.emulateMedia({ colorScheme: 'light' })
  await expect(photo).toHaveAttribute('href', cityPhoto)
  expect(await appearance()).toEqual(daylight)
})

test('Discover keeps the dark leaf silhouette when its photo is unavailable', async ({ page }) => {
  await uxCatalogue(page)
  await page.emulateMedia({ colorScheme: 'dark' })
  // Block the image bytes while allowing Vite to resolve the JavaScript URL module.
  await page.route('**/marketplace-leaf-city.webp*', (route) =>
    route.request().resourceType() === 'image' ? route.abort() : route.continue(),
  )
  const failedPhoto = page.waitForEvent('requestfailed', {
    predicate: (request) => request.url().includes('marketplace-leaf-city.webp'),
  })
  await page.goto('/#discover')
  await failedPhoto
  const leaf = page.locator('.marketplace-feature__leaf')
  await expect(leaf.locator('image')).toHaveCount(0)
  await expect(
    leaf.locator('g[clip-path] rect:not(.marketplace-feature__photo-glaze)'),
  ).toBeVisible()

  // Changing appearance preserves the fallback; a new visit recovers when the photo is available.
  await page.emulateMedia({ colorScheme: 'light' })
  await expect(leaf.locator('image')).toHaveCount(0)
  await page.unroute('**/marketplace-leaf-city.webp*')
  await page.reload()
  await expect(leaf.locator('image')).toHaveAttribute('href', /marketplace-leaf-city\.webp/)
})

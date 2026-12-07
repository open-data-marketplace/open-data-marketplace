import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'
import defaults from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

// Keep visual and interaction checks isolated from saved installation settings.
for (const [width, height] of [
  [1440, 900],
  [1920, 1080],
  [1366, 768],
  [1280, 720],
  [768, 1024],
  [390, 844],
]) {
  for (const theme of ['light', 'dark']) {
    test(`branding controls at ${width}px in ${theme}`, async ({ page }) => {
      const state = await uxCatalogue(page)
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      await page.route(/\/api\/admin\/external-agent-tokens(?:\/(?:tools|audit))?$/, (route) =>
        route.fulfill({ json: [] }),
      )
      await page.route('**/api/branding/public', (route) =>
        route.fulfill({ json: { ...defaults, revision: 1 } }),
      )
      await page.route('**/api/admin/branding', (route) =>
        route.fulfill({
          json: { current: { ...defaults, revision: 1 }, defaults },
        }),
      )
      await page.setViewportSize({ width, height })
      await page.goto('/#products')
      await page.locator('.profile-menu summary').click()
      await page.getByRole('link', { name: 'Settings', exact: true }).click()
      await page.getByRole('button', { name: 'Branding & appearance', exact: true }).first().click()
      await page.getByLabel('Organization full name', { exact: true }).waitFor()
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      const panel = page.locator('.branding-panel')
      if (width > 700) {
        expect(
          await page.locator('.settings-sidebar').evaluate((element) => {
            const sidebar = element.getBoundingClientRect()
            const label = element.querySelector('.settings-label').getBoundingClientRect()
            return {
              topPadding: getComputedStyle(element).paddingTop,
              labelOffset: label.top - sidebar.top,
            }
          }),
        ).toEqual({ topPadding: '8px', labelOffset: 8 })
        const note = page.locator('.settings-sidebar-note')
        // The note must remain reachable even when the navigation needs to scroll.
        await note.scrollIntoViewIfNeeded()
        expect(
          await note.evaluate(
            (element) =>
              element.getBoundingClientRect().bottom <=
              element.closest('dialog').getBoundingClientRect().bottom,
          ),
        ).toBe(true)
      }
      const save = panel.getByRole('button', { name: 'Save changes', exact: true }).last()
      await expect(save).toBeDisabled()

      // Check computed geometry and focus against the existing design tokens, not just class names.
      const checkField = async (field) => {
        await page.keyboard.press('Tab')
        await field.focus()
        expect(
          await field.evaluate((element) => {
            const css = getComputedStyle(element)
            const tokens = getComputedStyle(document.documentElement)
            return {
              radius: css.borderTopLeftRadius,
              expectedRadius: tokens.getPropertyValue('--radius-md').trim(),
              border: css.borderTopWidth,
              outline: css.outlineWidth,
              focused: element.matches(':focus-visible'),
              focusBorderMatchesOutline: css.borderTopColor === css.outlineColor,
            }
          }),
        ).toMatchObject({
          radius: '8px',
          expectedRadius: '8px',
          border: '1px',
          outline: '1px',
          focused: true,
          focusBorderMatchesOutline: true,
        })
        const bounds = await field.boundingBox()
        expect(bounds.width).toBeGreaterThan(100)
        expect(bounds.x + bounds.width).toBeLessThanOrEqual(width)
      }
      const capture = async (name) => {
        if (!process.env.E2E_ARTIFACT_DIR) return
        await mkdir(process.env.E2E_ARTIFACT_DIR, { recursive: true })
        await page.screenshot({
          path: `${process.env.E2E_ARTIFACT_DIR}/branding-${name}-${width}-${theme}.png`,
          animations: 'disabled',
        })
      }
      const browserTitle = panel.getByLabel('Browser title', { exact: true })
      const browserPreview = panel.locator('.branding-browser-tab')
      await browserTitle.fill('Draft browser title')
      await expect(browserPreview).toContainText('Draft browser title')
      await expect(page).not.toHaveTitle('Draft browser title')
      await panel.getByRole('button', { name: 'Restore original browser title' }).click()
      await expect(browserPreview).toContainText(defaults.browser_title)
      await expect(save).toBeDisabled()
      await expect(panel.getByLabel('Upload or replace main application logo')).toBeAttached()
      await expect(panel.getByLabel('Upload or replace favicon')).toBeAttached()
      await expect(panel.getByRole('heading', { name: 'Live preview' })).toHaveCount(0)
      const name = page.getByLabel('Organization full name', { exact: true })
      await capture('identity')
      await checkField(name)
      await name.fill('Preview organization')
      await expect(save).toBeEnabled()
      // Section navigation shares keyboard behavior while retaining the same unsaved branding draft.
      const identity = panel.getByRole('tab', { name: 'Identity', exact: true })
      const themeTab = panel.getByRole('tab', { name: 'Theme', exact: true })
      await identity.focus()
      await identity.press('Alt+ArrowRight')
      await expect(identity).toHaveAttribute('aria-selected', 'true')
      await identity.press('ArrowRight')
      await expect(themeTab).toBeFocused()
      await expect(themeTab).toHaveAttribute('aria-selected', 'true')
      await themeTab.press('Home')
      await expect(identity).toBeFocused()
      await expect(name).toHaveValue('Preview organization')
      await expect(save).toBeEnabled()
      await panel.getByRole('button', { name: 'Discard changes', exact: true }).click()
      await expect(name).toHaveValue(defaults.organization_name)
      await expect(save).toBeDisabled()

      await panel.getByRole('tab', { name: 'Landing page', exact: true }).click()
      await capture('landing')
      await checkField(page.getByLabel('Hero headline', { exact: true }))
      await checkField(page.getByLabel('Hero introduction', { exact: true }))
      await expect(panel.getByLabel('Upload or replace hero image', { exact: true })).toBeVisible()
      await panel.getByLabel('Hero headline', { exact: true }).fill('Draft landing headline')
      await expect(panel.getByRole('heading', { name: 'Draft landing headline' })).toBeVisible()
      await panel.getByRole('button', { name: 'Restore original headline' }).click()
      const modes = panel.locator('.branding-preview-modes')
      await modes.scrollIntoViewIfNeeded()
      expect(
        await modes.evaluate((element) => {
          const [desktop, mobile] = [...element.children].map((button) =>
            button.getBoundingClientRect(),
          )
          return mobile.left - desktop.right
        }),
      ).toBe(8)
      await capture('preview-modes')
      const preview = panel.locator('.branding-preview-page')
      const desktopWidth = (await preview.boundingBox()).width
      await modes.getByRole('button', { name: 'Mobile', exact: true }).click()
      expect((await preview.boundingBox()).width).toBeLessThan(desktopWidth)
      await preview.scrollIntoViewIfNeeded()
      await capture('mobile-preview')
      await expect(panel.locator('.branding-preview-page')).toHaveClass(
        /branding-preview-page--mobile/,
      )
      await modes.getByRole('button', { name: 'Desktop', exact: true }).click()
      await expect(panel.locator('.branding-preview-page')).not.toHaveClass(
        /branding-preview-page--mobile/,
      )
      await expect(page.getByLabel('Overlay strength', { exact: true })).toHaveAttribute(
        'type',
        'range',
      )

      // A selected preset stays distinct from a separately keyboard-focused preset.
      await panel.getByRole('tab', { name: 'Theme', exact: true }).click()
      await expect(panel.getByRole('heading', { name: 'Live preview' })).toHaveCount(0)
      await expect(panel.getByRole('heading', { name: 'Component preview' })).toBeVisible()
      const teal = panel.getByRole('button', { name: 'teal', exact: true })
      // All five presets show distinct swatches in both light and dark themes.
      const swatchColors = await panel
        .locator('.branding-swatch')
        .evaluateAll((swatches) =>
          swatches.map((swatch) => getComputedStyle(swatch).backgroundColor),
        )
      expect(new Set(swatchColors).size).toBe(5)
      await teal.click()
      await expect(teal).toHaveAttribute('aria-pressed', 'true')
      await panel.getByRole('button', { name: 'purple', exact: true }).focus()
      await expect(teal).toHaveCSS('outline-style', 'none')
      await expect(teal).toHaveCSS('border-top-width', '1px')
      await capture('theme')
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      expect(errors).toEqual([])
      expect(state.unexpected).toEqual([])
    })
  }
}

test('saved organization and headline appear throughout the Marketplace', async ({ page }) => {
  await uxCatalogue(page)
  let current = { ...defaults, preset: 'blue', revision: 1 }
  await page.route(/\/api\/admin\/external-agent-tokens(?:\/(?:tools|audit))?$/, (route) =>
    route.fulfill({ json: [] }),
  )
  // Round-trip a branding edit without writing to a shared installation.
  await page.route('**/api/branding/public', (route) => route.fulfill({ json: current }))
  await page.route('**/api/admin/branding', (route) => {
    if (route.request().method() === 'PUT') {
      const updated = route.request().postDataJSON()
      expect(updated.revision).toBe(current.revision)
      current = { ...updated, revision: current.revision + 1 }
      return route.fulfill({ json: current })
    }
    return route.fulfill({ json: { current, defaults } })
  })

  await page.goto('/#discover')
  await expect(page.getByRole('heading', { name: defaults.headline, exact: true })).toBeVisible()
  await expect(page.locator('.global-header .brand img')).toHaveAttribute(
    'src',
    /favicon\.svg(?:\?.*)?$/,
  )
  await page.locator('.profile-menu summary').click()
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  await page.getByRole('button', { name: 'Branding & appearance', exact: true }).first().click()
  await page.getByLabel('Organization full name', { exact: true }).fill('Acme Research')
  await page.getByLabel('Organization short name', { exact: true }).fill('Acme')
  await page.getByRole('tab', { name: 'Theme', exact: true }).click()
  await page.getByRole('button', { name: 'orange', exact: true }).click()
  await expect(page.locator('html')).toHaveAttribute('data-brand', 'blue')
  await page.getByRole('tab', { name: 'Landing page', exact: true }).click()
  await page.getByLabel('Hero headline', { exact: true }).fill('Find data at Acme')
  await page.getByRole('button', { name: 'Save changes', exact: true }).last().click()
  await expect(page.getByText('Branding saved for everyone.')).toBeVisible()
  await page.getByRole('button', { name: 'Close settings' }).click()
  await expect(page.locator('.global-header .brand')).toContainText('Acme Research')
  await expect(page.getByRole('heading', { name: 'Find data at Acme', exact: true })).toBeVisible()
  // The saved accent reaches the decorative fold as well as the page controls.
  await expect(page.locator('html')).toHaveAttribute('data-brand', 'orange')
  await expect(page.locator('.marketplace-feature__leaf linearGradient stop').first()).toHaveCSS(
    'stop-color',
    'rgb(243, 146, 0)',
  )
  await page.goto('/#application-domains')
  await expect(page.getByRole('heading', { name: 'Application domains at Acme' })).toBeVisible()
})

test('brand asset replacement previews the staged favicon and discards it', async ({ page }) => {
  await uxCatalogue(page)
  const stagedId = 'draft-favicon'
  let failUpload = true
  let discarded = false
  let finishLoad
  const loadReady = new Promise((resolve) => {
    finishLoad = resolve
  })
  await page.route('**/api/branding/public', (route) =>
    route.fulfill({ json: { ...defaults, revision: 1 } }),
  )
  await page.route('**/api/admin/branding', async (route) => {
    // Hold the initial read so the loading state is observable without a fixed delay.
    await loadReady
    await route.fulfill({ json: { current: { ...defaults, revision: 1 }, defaults } })
  })
  await page.route('**/api/admin/branding/assets/favicon', (route) =>
    failUpload
      ? route.fulfill({ status: 422, json: { detail: 'The favicon could not be decoded.' } })
      : route.fulfill({ json: { id: stagedId } }),
  )
  await page.route(`**/api/admin/branding/assets/${stagedId}/preview`, (route) =>
    route.fulfill({
      contentType: 'image/svg+xml',
      body: '<svg xmlns="http://www.w3.org/2000/svg"/>',
    }),
  )
  await page.route(`**/api/admin/branding/assets/${stagedId}`, (route) => {
    discarded = route.request().method() === 'DELETE'
    return route.fulfill({ status: 204 })
  })

  await page.goto('/#products')
  await page.locator('.profile-menu summary').click()
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  await page.getByRole('button', { name: 'Branding & appearance', exact: true }).first().click()
  const panel = page.locator('.branding-panel')
  await expect(panel.getByRole('status')).toHaveText('Loading branding…')
  finishLoad()

  // Use the compact Replace control and retry after the server rejects the first file.
  const upload = panel.getByLabel('Upload or replace favicon', { exact: true })
  const file = { name: 'icon.png', mimeType: 'image/png', buffer: Buffer.from('mock asset') }
  await upload.setInputFiles(file)
  await expect(panel.getByRole('alert')).toContainText('The favicon could not be decoded.')
  await expect(panel.getByRole('button', { name: 'Save changes', exact: true })).toBeDisabled()
  failUpload = false
  const chooser = page.waitForEvent('filechooser')
  await upload.click()
  await (await chooser).setFiles(file)
  const icon = panel.locator('.branding-browser-tab img')
  await expect(icon).toHaveAttribute('src', `/api/admin/branding/assets/${stagedId}/preview`)
  await expect(panel.getByRole('alert')).toHaveCount(0)
  await expect(panel.getByRole('button', { name: 'Save changes', exact: true })).toBeEnabled()
  await panel.getByRole('button', { name: 'Discard changes', exact: true }).click()
  await expect(icon).toHaveAttribute('src', /favicon\.svg(?:\?.*)?$/)
  await expect.poll(() => discarded).toBe(true)
})

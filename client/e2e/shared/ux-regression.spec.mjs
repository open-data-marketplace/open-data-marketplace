import { mkdir } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/uxBrowser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'
import { buttonContrasts } from '../fixtures/button-contrast.mjs'

// A small, deterministic release gate reuses real pages and components with explicit local transport fixtures.
let states = new WeakMap()
test.beforeEach(async ({ page }) => {
  const state = await uxCatalogue(page)
  states.set(page, state)
  await page.setViewportSize({ width: 1440, height: 900 })
})
test.afterEach(async ({ page }) => {
  const state = states.get(page)
  expect(state.unexpected).toEqual([])
})
async function snapshot(page, name, locator = page) {
  // Historical audits remain immutable; only this curated baseline set is an intentional snapshot contract.
  await page.evaluate(() => document.fonts.ready)
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
  ).toBeLessThanOrEqual(0)
  // The two unchanged discard dialogs still use their original reviewed references.
  const revision = name.startsWith('dirty-confirmation-') ? 'shared-frame-v7' : 'workspace-v10'
  // Report all changed checkpoints without skipping the rest of the interaction contract.
  await expect.soft(locator).toHaveScreenshot(`ux-${name}-${revision}.png`, {
    animations: 'disabled',
    maxDiffPixelRatio: 0.002,
  })
  if (process.env.E2E_ARTIFACT_DIR) {
    await mkdir(process.env.E2E_ARTIFACT_DIR, { recursive: true })
    await locator.screenshot({
      path: path.join(process.env.E2E_ARTIFACT_DIR, `${name}.png`),
      animations: 'disabled',
    })
  }
}
test('saved state agrees after refresh and failed writes never claim success', async ({
  page,
  allowHttpError,
}) => {
  const state = states.get(page)
  await page.goto('/#products/1')
  await page.getByRole('button', { name: 'Actions' }).click()
  const button = page.locator('.favorite-button')
  await expect(button).toBeEnabled()
  await button.click()
  await page.getByRole('button', { name: 'Actions' }).click()
  await expect(button).toHaveAttribute('aria-checked', 'true')
  await page.keyboard.press('Escape')
  await page.goto('/#saved')
  await expect(page.locator('a[href="#products/1"]').first()).toBeVisible()
  // Saved cards use the same packaged Data Product identity as detail and discovery pages.
  await expect(
    page.locator('.product-card [data-entity-type="data_product"][data-entity-icon="package"]'),
  ).toHaveCount(1)
  if (process.env.E2E_ARTIFACT_DIR) {
    await mkdir(process.env.E2E_ARTIFACT_DIR, { recursive: true })
    await page.screenshot({
      path: path.join(process.env.E2E_ARTIFACT_DIR, 'saved-entity-identity.png'),
    })
  }
  await page.reload()
  await expect(page.locator('a[href="#products/1"]').first()).toBeVisible()
  await page.goto('/#products/1')
  await page.getByRole('button', { name: 'Actions' }).click()
  await expect(button).toHaveAttribute('aria-checked', 'true')
  await button.click()
  await page.getByRole('button', { name: 'Actions' }).click()
  await expect(button).toHaveAttribute('aria-checked', 'false')
  await page.keyboard.press('Escape')
  allowHttpError(503, '/api/me/favorites/data-products/1')
  state.failFavorite = true
  await page.getByRole('button', { name: 'Actions' }).click()
  await button.click()
  await expect(page.getByText('Unable to update favorites.')).toBeVisible()
  await page.getByRole('button', { name: 'Actions' }).click()
  await expect(button).toHaveAttribute('aria-checked', 'false')
})
test('curated visual: overview, safe confirmation, error/success, empty/loading feedback', async ({
  page,
  allowHttpError,
}) => {
  const state = states.get(page)
  await page.goto('/#products')
  await expect(page.locator('tbody tr').first()).toBeVisible()
  // Three-line previews preserve scanability while keeping the complete description available.
  const preview = page.locator('.description-preview').first()
  expect(
    await preview.locator('.description-preview__excerpt').evaluate((element) => {
      const css = getComputedStyle(element)
      return element.getBoundingClientRect().height <= Number.parseFloat(css.lineHeight) * 3 + 1
    }),
  ).toBe(true)
  await preview.locator('summary').click()
  await expect(preview.locator('.description-preview__full')).toBeVisible()
  await preview.locator('summary').click()
  // Capture the default row appearance independently of where the preview toggle moved the pointer.
  await page.mouse.move(0, 0)
  await snapshot(page, 'table-1440')
  await page.setViewportSize({ width: 1920, height: 1080 })
  await snapshot(page, 'table-1920')
  await page.setViewportSize({ width: 1440, height: 900 })
  const actions = page.getByRole('button', {
    name: 'Actions for Customer Profile Data Product',
    exact: true,
  })
  // Destructive actions live in the row menu; cancellation restores focus to its trigger.
  const remove = async () => {
    await actions.click()
    await page.getByRole('menuitem', { name: 'Delete data product', exact: true }).click()
  }
  await remove()
  const dialog = page.getByRole('dialog', { name: 'Delete?', exact: true })
  await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(dialog).not.toBeVisible()
  expect(state.deleted.size).toBe(0)
  await expect(actions).toBeFocused()
  await remove()
  allowHttpError(409, '/api/data-products/1')
  state.failDelete = true
  await dialog.getByRole('button', { name: 'Delete', exact: true }).click()
  await expect(page.getByRole('alert').filter({ hasText: 'still referenced' })).toBeVisible()
  expect(state.deleted.size).toBe(0)
  state.failDelete = false
  await remove()
  await dialog.getByRole('button', { name: 'Delete', exact: true }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Deleted data product' })).toBeVisible()
  expect(state.deleted.has(1)).toBe(true)
  allowHttpError(503, '/api/data-products/discovery')
  state.failProducts = true
  await page.reload()
  await expect(page.getByRole('button', { name: 'Retry', exact: true })).toBeVisible()
  await snapshot(page, 'error-retry-light')
  for (const action of ['hover', 'focus']) {
    await page.getByRole('button', { name: 'Retry', exact: true })[action]()
    expect(
      (await buttonContrasts(page)).filter((x) => x.label === 'Retry' && x.ratio < 4.5),
    ).toEqual([])
  }
  // Resolve appearance through the real controller so light-dark() actions use the selected palette.
  await page.emulateMedia({ colorScheme: 'dark' })
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await snapshot(page, 'error-retry-dark')
  await page.emulateMedia({ colorScheme: 'light' })
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  state.failProducts = false
  state.holdProducts = true
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Loading data products' })).toBeVisible()
  expect((await page.locator('.marketplace-loading-rows').boundingBox()).height).toBeGreaterThan(
    300,
  )
  await snapshot(page, 'loading')
  state.emptyProducts = true
  state.holdProducts = false
  state.pending.splice(0).forEach((resolve) => resolve())
  await expect(page.getByRole('heading', { name: 'No data products yet' })).toBeVisible()
  await snapshot(page, 'empty')
})
test('curated visual: editing, draft continuation and discard', async ({ page }) => {
  await page.goto('/#critical-data-elements')
  await page.getByRole('button', { name: /Designate CDE/ }).click()
  await snapshot(page, 'editing-dialog')
  const text = page.locator('#cde-justification')
  await text.fill('Protect this governance rationale.')
  await page.keyboard.press('Escape')
  const dialog = page.getByRole('dialog', { name: 'Discard unsaved changes?', exact: true })
  await expect(dialog.getByRole('button', { name: 'Continue editing' })).toBeFocused()
  await snapshot(page, 'dirty-confirmation-1440')
  await page.setViewportSize({ width: 1920, height: 1080 })
  await snapshot(page, 'dirty-confirmation-1920')
  await page.keyboard.press('Escape')
  await expect(text).toHaveValue('Protect this governance rationale.')
  await expect(text).toBeFocused()
  await page.getByRole('button', { name: 'Cancel', exact: true }).click()
  await dialog.getByRole('button', { name: 'Discard changes' }).click()
  await expect(text).toHaveCount(0)
})
test('curated visual: detail and filtered search survive browser history', async ({ page }) => {
  await page.goto('/#search?q=customer&content_types=data_product')
  await expect(page.locator('a[href="#products/1"]').first()).toBeVisible()
  await snapshot(page, 'filtered-search')
  const route = page.url()
  await page.locator('a[href="#products/1"]').first().click()
  await page.getByRole('button', { name: 'Actions' }).click()
  await expect(page.locator('.favorite-button')).toBeEnabled()
  await snapshot(page, 'detail')
  await page.goBack()
  await expect(page).toHaveURL(route)
  await expect(page.locator('a[href="#products/1"]').first()).toBeVisible()
  await page.goForward()
  await page.getByRole('button', { name: 'Actions' }).click()
  await expect(page.locator('.favorite-button')).toBeVisible()
})
test('curated visual: graph bounds, zoom and list continuity', async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 })
  await page.goto('/#glossary/32/graph')
  await expect(page.locator('.graph-node')).toHaveCount(6)
  await snapshot(page, 'graph-workspace')
  const viewport = page.locator('.graph-viewport'),
    initial = await viewport.getAttribute('transform')
  await page.getByRole('button', { name: 'Zoom in', exact: true }).click()
  await expect(viewport).not.toHaveAttribute('transform', initial)
  const zoomed = await viewport.getAttribute('transform')
  await page.locator('.graph-node').first().click()
  expect(await viewport.getAttribute('transform')).toBe(zoomed)
  await page.getByRole('button', { name: 'Show as list' }).click()
  await expect(page.locator('table').first()).toBeVisible()
  await page.getByRole('button', { name: 'Show as graph' }).click()
  expect(await viewport.getAttribute('transform')).toBe(zoomed)
  await page.getByRole('button', { name: 'Fit graph to view' }).click()
  expect(
    await page.locator('.relationship-graph').evaluate((element) => {
      const r = element.getBoundingClientRect()
      return [...element.querySelectorAll('.graph-node')].every((node) => {
        const n = node.getBoundingClientRect()
        return n.left >= r.left && n.right <= r.right && n.top >= r.top && n.bottom <= r.bottom
      })
    }),
  ).toBe(true)
})

for (const [width, height, theme] of [
  [2560, 1440, 'light'],
  [390, 844, 'dark'],
]) {
  test(`confirmation focus, contrast and cancellation ${width} ${theme}`, async ({ page }) => {
    // The shared modal remains usable without queuing a write on narrow or ultrawide displays.
    await page.setViewportSize({ width, height })
    await page.goto('/#products')
    await page.emulateMedia({ colorScheme: theme })
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    await page
      .getByRole('button', { name: 'Actions for Customer Profile Data Product', exact: true })
      .click()
    await page.getByRole('menuitem', { name: 'Delete data product', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Delete?', exact: true })
    const cancel = dialog.getByRole('button', { name: 'Cancel', exact: true })
    const confirm = dialog.getByRole('button', { name: 'Delete', exact: true })
    await expect(cancel).toBeFocused()
    await page.keyboard.press('Shift+Tab')
    await expect(confirm).toBeFocused()
    for (const state of ['hover', 'focus']) {
      await confirm[state]()
      const controls = (await buttonContrasts(page)).filter((item) => item.label === 'Delete')
      expect(controls.length).toBeGreaterThan(0)
      expect(controls.every((item) => item.ratio >= 4.5)).toBe(true)
    }
    expect(
      await dialog.evaluate((element) => {
        const r = element.getBoundingClientRect()
        return r.left >= 0 && r.right <= innerWidth && r.bottom <= innerHeight
      }),
    ).toBe(true)
    if (process.env.E2E_ARTIFACT_DIR)
      await page.screenshot({
        path: path.join(process.env.E2E_ARTIFACT_DIR, `action-confirmation-${width}-${theme}.png`),
      })
    await cancel.click()
    expect(states.get(page).deleted.size).toBe(0)
  })
}

test('product metadata keeps four readable term and value pairs', async ({ page }) => {
  await page.goto('/#products/1')
  const metadata = page.locator('dl.data-product-metadata')
  await expect(metadata).toBeVisible()
  if (process.env.AXE_CORE_PATH) await page.addScriptTag({ path: process.env.AXE_CORE_PATH })
  for (const [width, theme] of [
    [1440, 'light'],
    [768, 'light'],
    [390, 'dark'],
    [1920, 'dark'],
  ]) {
    // Wrapping must preserve reading order and leave the Domain link operable.
    await page.setViewportSize({ width, height: 900 })
    await page.emulateMedia({ colorScheme: theme })
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    await page.evaluate(() => document.fonts.ready)
    await expect(metadata.locator('dd')).toHaveCount(4)
    expect(await metadata.evaluate((list) => list.scrollWidth <= list.clientWidth)).toBe(true)
    if (process.env.E2E_ARTIFACT_DIR) {
      await mkdir(process.env.E2E_ARTIFACT_DIR, { recursive: true })
      await metadata.screenshot({
        path: path.join(process.env.E2E_ARTIFACT_DIR, `metadata-${width}.png`),
        animations: 'disabled',
      })
    }
    if (process.env.AXE_CORE_PATH) {
      const violations = await metadata.evaluate(
        async (list) =>
          (await window.axe.run(list, { runOnly: ['definition-list', 'dlitem'] })).violations,
      )
      expect(violations).toEqual([])
    }
  }
  const link = metadata.getByRole('link')
  await link.focus()
  await expect(link).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/#domains\/\d+/)
})

test('visible catalogue labels remain available to voice and keyboard users', async ({ page }) => {
  // The home link includes the organization shown next to the logo.
  await page.goto('/#products/1')
  const brand = page.locator('a.brand')
  await expect(brand).toHaveAccessibleName(/Marketplace Your organization/)
  await expect(brand).toHaveText('Marketplace Your organization')
  const quality = page.getByRole('button', { name: /Not assessed.*View Data Quality for/ }).first()
  await expect(quality).toBeVisible()
  await quality.focus()
  await expect(quality).toBeFocused()
  await page.goto('/#assets/425')
  const ownership = page.getByRole('button', { name: /Details.*Manage ownership/ })
  await expect(ownership).toBeVisible()
  await ownership.focus()
  await ownership.press('Enter')
  await expect(page.getByRole('tab', { name: 'Ownership', exact: true })).toHaveAttribute(
    'aria-selected',
    'true',
  )
})

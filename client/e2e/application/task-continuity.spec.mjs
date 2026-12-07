import { readFile, mkdir, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'

// Mutations are opt-in against existing synthetic records in the isolated MySQL test application.
const record = process.env.TASK_CONTINUITY_FIXTURE
  ? JSON.parse(await readFile(process.env.TASK_CONTINUITY_FIXTURE, 'utf8'))
  : null
const output = process.env.E2E_ARTIFACT_DIR ?? 'test-results/task-continuity'
test.skip(!record, 'Requires an isolated TASK_CONTINUITY_FIXTURE; never target production.')
const browserErrors = new WeakMap()
test.beforeEach(async ({ page }) => {
  const errors = []
  browserErrors.set(page, errors)
  page.on('pageerror', (error) => errors.push(error.message))
})
test.afterEach(async ({ page }) => {
  expect(browserErrors.get(page) ?? []).toEqual([])
})
let session
async function login(page) {
  // Reuse the normal authenticated cookie across cases without bypassing authorization.
  if (session) await page.context().addCookies(session.cookies)
  await page.goto('/#discover')
  if (!session) {
    await page.getByRole('button', { name: 'Sign in / Register', exact: true }).click()
    await page.locator('#username').fill(record.username)
    await page.locator('#password').fill('Fixture-Password9!')
    await page.getByRole('button', { name: 'Sign in', exact: true }).click()
    await expect(page.locator('.profile-menu summary')).toBeVisible()
    session = await page.context().storageState()
  }
}
async function capture(page, name) {
  // Preserve historical evidence and measure real document bounds alongside each fresh screenshot.
  await mkdir(output, { recursive: true })
  const bounds = await page.evaluate(() => {
    // Record the actual shared layout, not an estimate inferred from screenshot pixels.
    const measure = (selector) => {
      const element = document.querySelector(selector)
      if (!element) return null
      const rect = element.getBoundingClientRect(),
        css = getComputedStyle(element)
      return {
        x: rect.x,
        y: rect.y,
        width: rect.width,
        height: rect.height,
        right: rect.right,
        maxWidth: css.maxWidth,
        padding: css.padding,
        gap: css.gap,
        columns: css.gridTemplateColumns,
      }
    }
    return {
      viewport: innerWidth,
      document: document.documentElement.scrollWidth,
      container: measure('.data-product-detail, .catalog-page'),
      header: measure('.global-header'),
      main: measure('.data-product-main'),
      sidebar: measure('.data-product-sidebar'),
      grid: measure('.data-product-layout'),
      card: measure('.catalog-page .card'),
      confirmation: measure('.unsaved-changes-dialog[open]'),
    }
  })
  expect(bounds.document).toBeLessThanOrEqual(bounds.viewport + 1)
  if (bounds.main && bounds.sidebar) expect(bounds.main.right).toBeLessThanOrEqual(bounds.sidebar.x)
  if (bounds.confirmation) {
    expect(bounds.confirmation.x).toBeGreaterThanOrEqual(0)
    expect(bounds.confirmation.right).toBeLessThanOrEqual(bounds.viewport)
  }
  await page.screenshot({ path: path.join(output, `${name}.png`) })
  await writeFile(path.join(output, `${name}.json`), JSON.stringify(bounds, null, 2))
}
for (const [width, height] of [
  [1440, 900],
  [1920, 1080],
  [2560, 1440],
]) {
  test(`persisted bookmarks and dirty CDE protection ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await login(page)
    await page.goto(`/#products/${record.product}`)
    await page.getByRole('button', { name: 'Actions' }).click()
    const favorite = page.locator('.favorite-button')
    await expect(favorite).toBeEnabled()
    if ((await favorite.getAttribute('aria-checked')) === 'true') {
      await favorite.click()
      await page.getByRole('button', { name: 'Actions' }).click()
    }
    await expect(favorite).toHaveAttribute('aria-checked', 'false')
    await capture(page, `unsaved-${width}`)
    let release
    await page.route(`**/api/me/favorites/data-products/${record.product}`, async (route) => {
      if (route.request().method() === 'PUT')
        await new Promise((resolve) => {
          release = resolve
        })
      await route.continue()
    })
    await favorite.click()
    await page.getByRole('button', { name: 'Actions' }).click()
    await expect(favorite).toBeDisabled()
    await capture(page, `pending-${width}`)
    release()
    await expect(favorite).toHaveAttribute('aria-checked', 'true')
    await page.unroute(`**/api/me/favorites/data-products/${record.product}`)
    await page.goto('/#saved')
    const savedLink = page.locator(`a[href="#products/${record.product}"]`).first()
    await expect(savedLink).toBeVisible()
    await page.reload()
    await expect(savedLink).toBeVisible()
    await capture(page, `saved-${width}`)
    await savedLink.click()
    await expect(favorite).toHaveAttribute('aria-pressed', 'true')
    await favorite.click()
    await expect(favorite).toHaveAttribute('aria-pressed', 'false')
    await page.goto('/#saved')
    await expect(savedLink).toHaveCount(0)
    // Inject only a transport failure, then retry against the real endpoint without changing business data.
    await page.goto(`/#products/${record.product}`)
    await expect(favorite).toBeEnabled()
    await page.route(`**/api/me/favorites/data-products/${record.product}`, (route) =>
      route.fulfill({ status: 503, json: { detail: 'Isolated failure fixture' } }),
    )
    await favorite.click()
    await expect(page.getByText('Unable to update favorites.')).toBeVisible()
    await expect(favorite).toHaveAttribute('aria-pressed', 'false')
    await capture(page, `save-error-${width}`)
    await page.unroute(`**/api/me/favorites/data-products/${record.product}`)
    // No CDE submission occurs: only local text and dismissal decisions are exercised.
    await page.goto('/#critical-data-elements')
    await page.getByRole('button', { name: /Designate/ }).click()
    const text = page.locator('#cde-justification')
    await text.fill('Important unsaved justification retained during interruption.')
    await page.keyboard.press('Escape')
    const confirmation = page.getByRole('dialog', { name: 'Discard unsaved changes?' })
    await expect(confirmation).toBeVisible()
    await capture(page, `dirty-confirmation-${width}`)
    await confirmation.getByRole('button', { name: 'Continue editing' }).click()
    await expect(text).toHaveValue('Important unsaved justification retained during interruption.')
    await capture(page, `continued-editing-${width}`)
    // Clicking the supported backdrop must use the same decision and retain the text.
    await page.mouse.click(4, height / 2)
    await expect(confirmation).toBeVisible()
    await confirmation.getByRole('button', { name: 'Continue editing' }).click()
    await expect(text).toHaveValue('Important unsaved justification retained during interruption.')
    await page.keyboard.press('Escape')
    await confirmation.getByRole('button', { name: 'Discard changes', exact: true }).click()
    await expect(text).toHaveCount(0)
    await page.getByRole('button', { name: /Designate/ }).click()
    await expect(text).toHaveValue('')
    await page.keyboard.press('Escape')
    await expect(confirmation).not.toBeVisible()
    expect(errors).toEqual([])
  })
}

test('full-page forms, browser history and native refresh preserve work', async ({ page }) => {
  await login(page)
  const confirmation = page.getByRole('dialog', { name: 'Discard unsaved changes?' })
  for (const [route, selector] of [
    ['products/create', '#data-product-name'],
    ['use-cases/create', '#use-case-name'],
    ['glossary', '#glossary-name'],
    [`glossary/${record.glossary}/business-terms/create`, '#business-term-name'],
  ]) {
    await page.goto(`/#${route}`)
    if (route === 'glossary')
      await page.getByRole('button', { name: /Create (new )?glossary/i }).click()
    const field = page.locator(selector)
    await expect(field).toBeVisible()
    await field.fill('Unsaved work is valuable')
    await page.getByRole('button', { name: 'Cancel', exact: true }).click()
    await expect(confirmation).toBeVisible()
    await confirmation.getByRole('button', { name: 'Continue editing' }).click()
    await expect(field).toHaveValue('Unsaved work is valuable')
    await page.locator('.brand').click()
    await expect(confirmation).toBeVisible()
    await confirmation.getByRole('button', { name: 'Discard changes', exact: true }).click()
    await expect(field).toHaveCount(0)
  }
  // API-loaded values are clean; opening an existing editor alone must never prompt.
  await page.goto(`/#products/${record.product}/edit`)
  await expect(page.locator('#data-product-name')).not.toHaveValue('')
  await page.getByRole('button', { name: 'Cancel', exact: true }).first().click()
  await expect(confirmation).not.toBeVisible()
  await expect(page).toHaveURL(/#products$/)
  // Make adjacent SPA history entries so Back can be cancelled without losing the editor.
  await page.goto('/#products')
  await page.getByRole('button', { name: /Create data product/i }).click()
  const name = page.locator('#data-product-name')
  await name.fill('History-protected work')
  await page.goBack()
  await expect(confirmation).toBeVisible()
  await confirmation.getByRole('button', { name: 'Continue editing' }).click()
  await expect(page).toHaveURL(/#products\/create/)
  await expect(name).toHaveValue('History-protected work')
  // Native refresh warning is cancelled; the field must still be present afterwards.
  const native = page.waitForEvent('dialog')
  const reload = page.reload({ timeout: 1500 }).catch(() => undefined)
  const warning = await native
  expect(warning.type()).toBe('beforeunload')
  await warning.dismiss()
  await reload
  await expect(name).toHaveValue('History-protected work')
  await page.goBack()
  await expect(confirmation).toBeVisible()
  await confirmation.getByRole('button', { name: 'Discard changes', exact: true }).click()
  await expect(page).toHaveURL(/#products$/)
  await page.goForward()
  await expect(name).toHaveValue('')
})

test('Business Value, Tag and Classification editors retain unsaved choices', async ({ page }) => {
  await login(page)
  const confirmation = page.getByRole('dialog', { name: 'Discard unsaved changes?' })
  await page.goto('/#use-cases')
  await page.locator('.use-case-card__main').first().click()
  await page.getByRole('button', { name: 'Add value', exact: true }).click()
  await page.locator('#bv-name').fill('Benefit under review')
  await page.keyboard.press('Escape')
  await expect(confirmation).toBeVisible()
  await confirmation.getByRole('button', { name: 'Continue editing' }).click()
  await expect(page.locator('#bv-name')).toHaveValue('Benefit under review')
  await capture(page, 'business-value-continued-1600')
  await page.keyboard.press('Escape')
  await confirmation.getByRole('button', { name: 'Discard changes', exact: true }).click()
  await page.goto(`/#products/${record.product}`)
  await page.getByRole('button', { name: 'Manage tags', exact: true }).click()
  const tagDialog = page.getByRole('dialog', { name: 'Assign tags', exact: true })
  const tag = tagDialog.getByRole('checkbox').first()
  await tag.click()
  await tagDialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(confirmation).toBeVisible()
  await confirmation.getByRole('button', { name: 'Continue editing' }).click()
  await expect(tagDialog).toBeVisible()
  await tagDialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  await confirmation.getByRole('button', { name: 'Discard changes', exact: true }).click()
  await page.getByRole('button', { name: 'Manage classification', exact: true }).click()
  const classification = page.getByRole('dialog', { name: 'Manage classification', exact: true })
  await classification.getByRole('radio', { name: /Internal/ }).check()
  await classification.getByRole('button', { name: /Close Manage classification/ }).click()
  await expect(confirmation).toBeVisible()
  await confirmation.getByRole('button', { name: 'Continue editing' }).click()
  await expect(classification.getByRole('radio', { name: /Internal/ })).toBeChecked()
  await classification.getByRole('button', { name: /Close Manage classification/ }).click()
  await confirmation.getByRole('button', { name: 'Discard changes', exact: true }).click()
})

test('account switching never shares bookmarks', async ({ page }) => {
  await login(page)
  await page.goto(`/#products/${record.product}`)
  await page.getByRole('button', { name: 'Actions' }).click()
  const favorite = page.getByRole('menuitemcheckbox', { name: /favorites/ })
  await expect(favorite).toBeEnabled()
  if ((await favorite.getAttribute('aria-checked')) === 'false') await favorite.click()
  await expect(favorite).toHaveAttribute('aria-checked', 'true')
  await page.goto('/#saved')
  const link = page.locator(`a[href="#products/${record.product}"]`).first()
  await expect(link).toBeVisible()
  const other = JSON.parse(await readFile(process.env.TASK_CONTINUITY_SECOND_FIXTURE, 'utf8'))
  async function switchAccount(username) {
    // The same application instance must clear its shared cache on logout, not just a fresh browser context.
    await page.locator('.profile-menu summary').click()
    await page.getByRole('button', { name: 'Log out', exact: true }).click()
    await page.getByRole('button', { name: 'Sign in / Register', exact: true }).click()
    await page.locator('#username').fill(username)
    await page.locator('#password').fill('Fixture-Password9!')
    await page.getByRole('button', { name: 'Sign in', exact: true }).click()
    await expect(page.locator('.profile-menu summary')).toBeVisible()
    await page.goto('/#saved')
  }
  await switchAccount(other.username)
  await expect(page.getByRole('heading', { name: 'No saved products yet.' })).toBeVisible()
  await switchAccount(record.username)
  session = await page.context().storageState()
  await expect(link).toBeVisible()
  await page.reload()
  await expect(link).toBeVisible()
  await page.getByRole('button', { name: /Remove .* from favorites/ }).click()
  await expect(link).toHaveCount(0)
})

test('confirmation remains usable on mobile and in dark mode', async ({ page }) => {
  await login(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#critical-data-elements')
  await page.getByRole('button', { name: /Designate/ }).click()
  await page.locator('#cde-justification').fill('Keep this mobile draft')
  await page.keyboard.press('Escape')
  await capture(page, 'confirmation-mobile-390')
  const confirmation = page.getByRole('dialog', { name: 'Discard unsaved changes?' })
  await expect(confirmation).toBeVisible()
  await confirmation.getByRole('button', { name: 'Continue editing' }).click()
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'dark'
  })
  await page.keyboard.press('Escape')
  await capture(page, 'confirmation-dark-1440')
  await confirmation.getByRole('button', { name: 'Discard changes', exact: true }).click()
})

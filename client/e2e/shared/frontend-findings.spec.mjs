import { test, expect } from '../fixtures/browser.mjs'
import { catalogue } from '../fixtures/typography-catalogue.mjs'

for (const route of ['products', 'admin/technical-metadata/source-systems']) {
  test(`compact actions remain attached to their context: ${route}`, async ({ page }, testInfo) => {
    // Scrolling or resizing must dismiss old fixed coordinates before actions can float over another row.
    await catalogue(page)
    await page.goto(`/#${route}`)
    await page.clock.runFor(1400)
    const trigger = page.locator('.actions-trigger--compact').first()
    await trigger.click()
    await expect(page.locator('.actions-dropdown--compact')).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(trigger).toBeFocused()
    await trigger.click()
    await page.evaluate(() => window.scrollBy(0, 240))
    await expect(page.locator('.actions-dropdown--compact')).toHaveCount(0)
    await trigger.click()
    await page.setViewportSize({ width: 390, height: 844 })
    await expect(page.locator('.actions-dropdown--compact')).toHaveCount(0)
    await trigger.click()
    const scrolled = await trigger.evaluate((element) => {
      for (let parent = element.parentElement; parent; parent = parent.parentElement) {
        if (
          parent.scrollWidth > parent.clientWidth &&
          /auto|scroll/.test(getComputedStyle(parent).overflowX)
        ) {
          parent.scrollLeft = Math.max(0, parent.scrollLeft - 80)
          parent.dispatchEvent(new Event('scroll'))
          return true
        }
      }
      return false
    })
    if (scrolled) await expect(page.locator('.actions-dropdown--compact')).toHaveCount(0)
    else await page.keyboard.press('Escape')
    await page.screenshot({ path: testInfo.outputPath('resized.png') })
  })
}

for (const theme of ['light', 'dark']) {
  for (const route of [
    'assets',
    'business-rules',
    'logical-data-models',
    'business-terms',
    'data-quality',
    'search?q=customer',
  ]) {
    for (const width of [390, 1440]) {
      test(`responsive filter surface: ${route} ${width}px ${theme}`, async ({
        page,
      }, testInfo) => {
        // One set of facets stays a desktop rail and a compact narrow-screen disclosure.
        await catalogue(page)
        await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 })
        await page.emulateMedia({ colorScheme: theme })
        await page.goto(`/#${route}`)
        await page.clock.runFor(1400)
        await page.waitForLoadState('networkidle')
        const panel = page.locator('.marketplace-filter-panel')
        const trigger = panel.locator('.marketplace-filter-panel__trigger')
        if (width === 390) {
          await expect(trigger).toBeVisible()
          await expect(panel.locator('.marketplace-filter-panel__body')).not.toBeVisible()
          expect((await panel.boundingBox()).height).toBeLessThan(220)
          await page.screenshot({ path: testInfo.outputPath('collapsed.png') })
          await trigger.click()
          await expect(panel.locator('.marketplace-filter-panel__body')).toBeVisible()
          await trigger.press('Escape')
          await expect(trigger).toBeFocused()
          await expect(trigger).toHaveAttribute('aria-expanded', 'false')
        } else {
          await expect(trigger).toHaveCount(0)
          await expect(panel.locator('.marketplace-filter-panel__body')).toBeVisible()
          await page.screenshot({ path: testInfo.outputPath('desktop.png') })
        }
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
          true,
        )
      })
    }
  }
}

test('keyboard page arrivals update the title and leave focus ready for Tab', async ({ page }) => {
  // The browser title identifies the destination and Tab can still reach visibly focused controls.
  await catalogue(page)
  await page.goto('/#products')
  await page.clock.runFor(1400)
  await expect(page.locator('body')).toBeFocused()
  await page.locator('a[href="#use-cases"]').first().focus()
  await page.keyboard.press('Enter')
  const heading = page.locator('main h1')
  await expect(heading).toContainText('Real value')
  await expect(page.locator('body')).toBeFocused()
  await expect(page).toHaveTitle(/Real value.*Marketplace/)
  await page.keyboard.press('Tab')
  await expect(page.locator(':focus-visible')).toHaveCount(1)
  await page.goBack()
  await expect(heading).toContainText('Data products')
  await expect(page.locator('body')).toBeFocused()
})

test('optional designation and Tag failures preserve the term catalogue', async ({
  page,
}, testInfo) => {
  // Supporting lookups fail independently; their retry controls must not replace the main browsing surface.
  await catalogue(page)
  let failed = true
  await page.route('**/api/critical-data-elements?**', (route) =>
    failed
      ? route.fulfill({ status: 503, json: { detail: 'Designation outage' } })
      : route.fulfill({ json: { items: [], total: 0, offset: 0, limit: 100 } }),
  )
  await page.route('**/api/tags?**', (route) =>
    failed
      ? route.fulfill({ status: 503, json: { detail: 'Tag outage' } })
      : route.fulfill({ json: { items: [], total: 0, offset: 0, limit: 100 } }),
  )
  await page.goto('/#business-terms')
  await page.clock.runFor(1400)
  await expect(page.locator('.business-terms-card')).toBeVisible()
  await expect(page.getByText('Business terms could not be loaded.', { exact: false })).toHaveCount(
    0,
  )
  await expect(page.getByRole('button', { name: 'Retry designations' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Retry tags' })).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('optional-outages.png') })
  failed = false
  await page.getByRole('button', { name: 'Retry designations' }).click()
  await page.getByRole('button', { name: 'Retry tags' }).click()
  await expect(page.getByRole('button', { name: 'Retry designations' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Retry tags' })).toHaveCount(0)
})

test('required people selection is exposed in the steward dialog', async ({ page }, testInfo) => {
  // The combobox announces the same required state as its visible User label.
  await catalogue(page)
  await page.goto('/#domains/11')
  await page.clock.runFor(1400)
  const add = page.getByRole('button', { name: /Add steward/i }).first()
  if (!(await add.count())) await page.getByRole('tab', { name: /Steward/i }).click()
  await add.click()
  const input = page.locator('.person-select__input')
  await expect(input).toHaveAttribute('aria-required', 'true')
  await input.fill('Owner')
  await expect(input).toHaveAttribute('aria-required', 'true')
  await page.screenshot({ path: testInfo.outputPath('required-person.png') })
  await page.keyboard.press('Escape')
})

test('leaving the term catalogue cancels remaining pages', async ({ page }) => {
  // A completed abandoned transport must not cause offset 100/200 reads on the destination page.
  await catalogue(page)
  const offsets = []
  let release
  const pending = new Promise((resolve) => {
    release = resolve
  })
  await page.route('**/api/business-terms?**', async (route) => {
    const params = new URL(route.request().url()).searchParams
    offsets.push(Number(params.get('offset')))
    await pending
    await route
      .fulfill({
        json: Array.from({ length: 100 }, (_, id) => ({
          id,
          glossary_id: 32,
          name: `Term ${id}`,
          archived: false,
          kind: 'business_term',
        })),
      })
      .catch(() => {})
  })
  await page.goto('/#business-terms')
  await expect.poll(() => offsets.length).toBeGreaterThan(0)
  try {
    await page.locator('a[href="#products"]').first().click()
    await expect(page.locator('main h1')).toContainText('Data products')
  } finally {
    release()
  }
  await page.clock.runFor(1200)
  expect(offsets).toEqual([0])
})

test('cancelled dirty-draft navigation preserves the page identity and editor focus', async ({
  page,
}) => {
  // A rejected departure must never announce or focus the attempted destination.
  await catalogue(page)
  await page.goto('/#critical-data-elements')
  await page.clock.runFor(1400)
  await page.getByRole('button', { name: /Designate CDE/ }).click()
  const input = page.locator('#cde-justification')
  await input.fill('Keep this governance rationale')
  const title = await page.title()
  await page.evaluate(() => {
    location.hash = '#products'
  })
  const confirmation = page.getByRole('dialog', { name: 'Discard unsaved changes?' })
  await expect(confirmation).toBeVisible()
  await confirmation.getByRole('button', { name: 'Continue editing' }).click()
  await expect(page).toHaveURL(/#critical-data-elements$/)
  await expect(page).toHaveTitle(title)
  await expect(input).toHaveValue('Keep this governance rationale')
  await expect(input).toBeFocused()
})

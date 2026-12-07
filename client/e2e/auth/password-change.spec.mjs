import { expect, test } from '@playwright/test'
import { privateAccessMode } from '../fixtures/browser.mjs'
import { dataProductPage } from '../fixtures/data-products.mjs'
import branding from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

const user = {
  id: 7,
  username: 'emma.vandijk',
  firstname: 'Emma',
  lastname: 'van Dijk',
  email: 'emma@example.test',
  role: 'guest',
  is_disabled: false,
  roles_and_responsibilities: [],
}
const products = ['Customer data', 'Sales transactions', 'Store locations'].map((name, index) => ({
  id: index + 1,
  name,
  definition: 'Governed data for your organization.',
  domain_id: 1,
  data_product_owner_id: 7,
  type: 'subject-oriented',
  status: 'published',
  icon: 'database',
  certification_status: false,
  update_frequency: 'daily',
  last_updated: '2026-10-01T00:00:00Z',
}))

async function accountFixture(
  page,
  { local = true, nativePopover = true, nativeAnchor = true } = {},
) {
  // Keep the navbar and catalogue real while all credential writes use an isolated in-memory API.
  const state = { writes: [], failure: null, pending: null }
  if (!nativePopover)
    await page.addInitScript(() => {
      delete HTMLElement.prototype.showPopover
      delete HTMLElement.prototype.hidePopover
    })
  if (!nativeAnchor)
    await page.addInitScript(() => {
      // Disable the native anchor enhancement without altering component fallback positioning.
      new MutationObserver(() => {
        for (const style of document.querySelectorAll('style'))
          if (style.textContent.includes('@supports (top: anchor(bottom))'))
            style.textContent = style.textContent.replaceAll(
              '@supports (top: anchor(bottom))',
              '@supports (unknown-password-feature: none)',
            )
      }).observe(document, { subtree: true, childList: true })
    })
  await page.route('**/api/**', async (route) => {
    const request = route.request(),
      url = new URL(request.url()),
      path = url.pathname
    if (path === '/api/auth/session') return route.fulfill({ json: user })
    if (path === '/api/auth/providers')
      return route.fulfill({ json: { local, microsoft: !local, google: false } })
    if (path === '/api/branding/public')
      return route.fulfill({ json: { ...branding, preset: 'blue', revision: 1 } })
    if (path === '/api/data-products/ownership-tasks/me/summary')
      return route.fulfill({ json: { open: 0 } })
    if (path === '/api/data-use-contracts/reviews/me/summary')
      return route.fulfill({ json: { pending: 0 } })
    if (path === '/api/data-products/discovery')
      return route.fulfill({ json: dataProductPage(products, url) })
    if (path === '/api/authorization/capabilities')
      return route.fulfill({
        json: { resource_type: url.searchParams.get('resource_type'), read: true, create: false },
      })
    if (path === '/api/users/7' && request.method() === 'PUT') {
      state.writes.push(request.postDataJSON())
      if (state.pending) await state.pending
      if (state.failure)
        return route.fulfill({
          status: state.failure,
          json: {
            detail:
              state.failure === 403
                ? 'Your current password is required and must be correct'
                : 'Password update unavailable. Please try again.',
          },
        })
      return route.fulfill({ json: user })
    }
    return route.fulfill({ json: [] })
  })
  await privateAccessMode(page)
  await page.goto('/#products')
  await expect(page.getByRole('heading', { name: 'Data products', exact: true })).toBeVisible()
  return state
}

async function openPassword(page) {
  // The account action replaces the dropdown without changing the current catalogue route.
  await page.getByLabel("emma.vandijk's profile", { exact: true }).click()
  await page.getByRole('button', { name: 'Change password', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Change password', exact: true })
  await expect(dialog).toBeVisible()
  return dialog
}

async function fillPassword(dialog) {
  // Synthetic credentials remain masked in evidence and never reach a live API.
  await dialog.getByLabel('Current password', { exact: true }).fill('Current-Password9!')
  await dialog.getByLabel('New password', { exact: true }).fill('Replacement-Password9!')
  await dialog.getByLabel('Confirm new password', { exact: true }).fill('Replacement-Password9!')
}

test('matches the reference popover across desktop, tablet and mobile themes', async ({
  page,
}, testInfo) => {
  const pageErrors = []
  page.on('pageerror', (error) => pageErrors.push(error.message))
  await accountFixture(page)
  const viewports = [
    { width: 1440, height: 900 },
    { width: 1920, height: 1080 },
    { width: 1024, height: 768 },
    { width: 768, height: 1024 },
    { width: 390, height: 844 },
  ]
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' })
    for (const viewport of viewports) {
      await page.setViewportSize(viewport)
      await page.getByLabel("emma.vandijk's profile", { exact: true }).click()
      const action = page.getByRole('button', { name: 'Change password', exact: true })
      await expect(action).toBeVisible()
      expect(await action.evaluate((element) => element.previousElementSibling.textContent)).toBe(
        user.username,
      )
      await action.hover()
      await page.screenshot({
        path: testInfo.outputPath(`account-menu-${theme}-${viewport.width}.png`),
        animations: 'disabled',
      })
      await action.click()
      const dialog = page.getByRole('dialog', { name: 'Change password', exact: true })
      await expect(dialog.getByLabel('Current password', { exact: true })).toBeFocused()
      await fillPassword(dialog)
      await expect(dialog.getByText('Passwords match.', { exact: true })).toBeVisible()
      const popup = await dialog.boundingBox(),
        anchor = await page.locator('.profile-menu summary').boundingBox()
      expect(popup.y).toBeGreaterThanOrEqual(anchor.y + anchor.height)
      expect(popup.x).toBeGreaterThanOrEqual(0)
      expect(popup.x + popup.width).toBeLessThanOrEqual(viewport.width)
      expect(popup.y + popup.height).toBeLessThanOrEqual(viewport.height)
      const arrowCenter = await dialog.evaluate((element) => {
        const bounds = element.getBoundingClientRect()
        const arrow = getComputedStyle(element, '::before')
        return bounds.right - parseFloat(arrow.right) - parseFloat(arrow.width) / 2
      })
      expect(Math.abs(arrowCenter - (anchor.x + anchor.width / 2))).toBeLessThanOrEqual(2)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({
        path: testInfo.outputPath(`password-popover-${theme}-${viewport.width}.png`),
        animations: 'disabled',
      })
      await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
      await expect(dialog).not.toBeVisible()
      await expect(page.getByLabel("emma.vandijk's profile", { exact: true })).toBeFocused()
    }
  }
  expect(pageErrors).toEqual([])
})

test('validates, retries errors, prevents duplicate saves and confirms a password change', async ({
  page,
}, testInfo) => {
  const state = await accountFixture(page)
  const dialog = await openPassword(page)
  await dialog.getByRole('button', { name: 'Update password', exact: true }).click()
  await expect(dialog.getByLabel('Current password', { exact: true })).toBeFocused()
  expect(state.writes).toHaveLength(0)
  await fillPassword(dialog)
  await dialog.getByRole('button', { name: 'Show new password', exact: true }).click()
  await expect(dialog.getByLabel('New password', { exact: true })).toHaveAttribute('type', 'text')
  await expect(dialog.getByLabel('Current password', { exact: true })).toHaveAttribute(
    'type',
    'password',
  )
  await dialog.getByRole('button', { name: 'Hide new password', exact: true }).click()
  await dialog.getByLabel('Confirm new password', { exact: true }).fill('Replacement-Password9?')
  await dialog.getByRole('button', { name: 'Update password', exact: true }).click()
  await expect(dialog.getByRole('alert')).toContainText('must match exactly')
  expect(state.writes).toHaveLength(0)
  await fillPassword(dialog)
  state.failure = 403
  await dialog.getByRole('button', { name: 'Update password', exact: true }).click()
  await expect(dialog.getByRole('alert')).toContainText('Your current password')
  await expect(dialog.getByLabel('Current password', { exact: true })).toBeFocused()
  await page.screenshot({ path: testInfo.outputPath('password-proof-error.png') })
  state.failure = 503
  await dialog.getByRole('button', { name: 'Update password', exact: true }).click()
  await expect(dialog.getByRole('alert')).toContainText('Please try again')
  state.failure = null
  let release
  state.pending = new Promise((resolve) => {
    release = resolve
  })
  await dialog.getByRole('button', { name: 'Update password', exact: true }).click()
  await expect(dialog.getByRole('button', { name: 'Updating password…' })).toBeDisabled()
  await expect(dialog.getByLabel('Current password', { exact: true })).toBeDisabled()
  await page.screenshot({ path: testInfo.outputPath('password-saving.png') })
  release()
  await expect(dialog.getByRole('status')).toContainText('Your password has been updated')
  expect(state.writes.at(-1)).toEqual({
    username: user.username,
    email: user.email,
    current_password: 'Current-Password9!',
    password: 'Replacement-Password9!',
  })
  await page.screenshot({ path: testInfo.outputPath('password-success.png') })
  await dialog.getByRole('button', { name: 'Done', exact: true }).click()
  await expect(page).toHaveURL(/#products$/)
  await openPassword(page)
  await expect(dialog.getByLabel('Current password', { exact: true })).toHaveValue('')
  await expect(dialog.getByLabel('New password', { exact: true })).toHaveValue('')
  await fillPassword(dialog)
  await page.getByRole('heading', { name: 'Data products', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  await openPassword(page)
  await expect(dialog.getByLabel('Current password', { exact: true })).toHaveValue('')
  await page.keyboard.press('Escape')
  await expect(dialog).not.toBeVisible()
})

test('hides the password action in SSO-only mode', async ({ page }, testInfo) => {
  // Provider-only deployment menus omit the action entirely, matching the second reference state.
  await accountFixture(page, { local: false })
  await page.getByLabel("emma.vandijk's profile", { exact: true }).click()
  await expect(page.getByRole('button', { name: 'Change password', exact: true })).toHaveCount(0)
  await expect(page.locator('.profile-panel')).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('sso-only-account-menu.png') })
})

test('clears drafts on native outside dismissal and supports browsers without popovers or CSS anchors', async ({
  page,
}) => {
  // Feature detection retains the same anchored non-modal flow without installing polyfills.
  await accountFixture(page, { nativePopover: false, nativeAnchor: false })
  const dialog = await openPassword(page)
  await fillPassword(dialog)
  await page.getByRole('heading', { name: 'Data products', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  await openPassword(page)
  await expect(dialog.getByLabel('Current password', { exact: true })).toHaveValue('')
  await page.getByLabel("emma.vandijk's profile", { exact: true }).click()
  await expect(dialog).not.toBeVisible()
  await expect(page.locator('.profile-panel')).toBeVisible()
  await page.getByRole('button', { name: 'Change password', exact: true }).click()
  await expect(dialog).toBeVisible()
  await page.setViewportSize({ width: 390, height: 844 })
  await expect
    .poll(async () => {
      const bounds = await dialog.boundingBox()
      return bounds.x >= 0 && bounds.x + bounds.width <= 390
    })
    .toBe(true)
  await page.setViewportSize({ width: 640, height: 360 })
  await expect
    .poll(async () => {
      const bounds = await dialog.boundingBox()
      return bounds.y + bounds.height <= 360
    })
    .toBe(true)
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).scrollIntoViewIfNeeded()
  await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeVisible()
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  await openPassword(page)
  await expect(dialog.getByLabel('Current password', { exact: true })).toBeFocused()
  expect(
    await dialog.locator('.password-change__body').evaluate((element) => element.scrollTop),
  ).toBe(0)
  await page.keyboard.press('Escape')
  await expect(dialog).not.toBeVisible()
  await expect(page.getByLabel("emma.vandijk's profile", { exact: true })).toBeFocused()
})

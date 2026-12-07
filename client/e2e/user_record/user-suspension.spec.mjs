import { privateAccessMode } from '../fixtures/browser.mjs'
import { expect, test } from '@playwright/test'

async function userDirectory(page) {
  // Isolate account-management interactions from catalogue data and real user accounts.
  const base = {
    firstname: 'Alex',
    lastname: 'Owner',
    email: 'alex@example.test',
    roles_and_responsibilities: [],
    is_disabled: false,
  }
  const admin = { ...base, id: 1, username: 'administrator', role: 'admin' }
  let users = [
    admin,
    { ...base, id: 2, username: 'alex.owner', role: 'guest' },
    { ...base, id: 3, username: 'disabled.owner', role: 'guest', is_disabled: true },
  ]
  const writes = []
  const state = { failDelete: false, failStatus: false, statusGate: null }
  await page.route('**/api/**', async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (path === '/api/authorization/capabilities') {
      // The shell resolves its editor permission before opening account administration.
      return route.fulfill({ json: { resource_type: 'user', edit: true } })
    }
    if (path === '/api/auth/session') return route.fulfill({ json: admin })
    if (path === '/api/admin/users')
      return route.fulfill({
        json: {
          items: users,
          total: users.length,
          catalogue_total: users.length,
          offset: 0,
          limit: 25,
        },
      })
    if (path === '/api/domains') return route.fulfill({ json: [] })
    if (['PUT', 'PATCH', 'DELETE'].includes(request.method()) && path.startsWith('/api/users/')) {
      writes.push({ method: request.method(), path, data: request.postDataJSON() })
      const id = Number(path.split('/')[3])
      if (request.method() === 'DELETE') {
        if (state.failDelete)
          return route.fulfill({
            status: 409,
            json: { detail: 'User owns content and cannot be deleted' },
          })
        users = users.filter((user) => user.id !== id)
        return route.fulfill({ status: 204 })
      }
      if (state.statusGate) await state.statusGate
      if (state.failStatus)
        return route.fulfill({
          status: 503,
          json: { detail: 'Account status could not be saved. Please retry.' },
        })
      users = users.map((user) => (user.id === id ? { ...user, ...request.postDataJSON() } : user))
      return route.fulfill({ json: users.find((user) => user.id === id) })
    }
    return route.fulfill({ json: [] })
  })
  await privateAccessMode(page)
  await page.goto('/#users')
  await expect(page.getByRole('heading', { name: 'Marketplace users' })).toBeVisible()
  return { writes, state }
}

test('shows disabled owners and an accessible responsive deletion warning', async ({
  page,
}, testInfo) => {
  // Check both themes and page widths, including focus, Escape, hover and status text.
  const { writes } = await userDirectory(page)
  const disabled = page.locator('tbody tr').filter({ hasText: 'disabled.owner' })
  await expect(disabled).toContainText('Disabled')
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1536, 1024, 390]) {
      await page.setViewportSize({ width, height: 1024 })
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      await expect(disabled).toHaveClass(/user-row--disabled/)
      const expectedBackground = await page.evaluate(() => {
        // Resolve the theme token through the browser, allowing theme transitions to settle.
        const marker = document.createElement('span')
        marker.style.backgroundColor = 'var(--status-warning-bg)'
        document.body.append(marker)
        const color = getComputedStyle(marker).backgroundColor
        marker.remove()
        return color
      })
      await expect(disabled).toHaveCSS('background-color', expectedBackground)
      await disabled.hover()
      await expect(disabled).toHaveCSS('background-color', expectedBackground)
      const layout = await page.evaluate(() => ({
        width: innerWidth,
        scroll: document.documentElement.scrollWidth,
        overflow: [...document.querySelectorAll('body *')]
          .filter((element) => element.getBoundingClientRect().right > innerWidth + 1)
          .slice(0, 8)
          .map((element) => element.className),
      }))
      await page.screenshot({
        path: testInfo.outputPath(`debug-${theme}-${width}.png`),
        fullPage: true,
      })
      expect(layout.scroll <= layout.width, JSON.stringify(layout)).toBe(true)
      await page.screenshot({
        path: testInfo.outputPath(`users-${theme}-${width}.png`),
        fullPage: true,
      })
      await page.getByRole('button', { name: 'Delete alex.owner', exact: true }).click()
      const dialog = page.getByRole('dialog', { name: 'Delete user "alex.owner"?' })
      await expect(dialog).toBeVisible()
      await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeFocused()
      await expect(dialog).toContainText('cannot be undone')
      await expect(dialog).toContainText('ownership and responsibilities')
      await page.screenshot({
        path: testInfo.outputPath(`warning-${theme}-${width}.png`),
        fullPage: true,
      })
      await page.keyboard.press('Escape')
      await expect(dialog).not.toBeVisible()
      await expect(
        page.getByRole('button', { name: 'Delete alex.owner', exact: true }),
      ).toBeFocused()
    }
  }
  expect(writes).toHaveLength(0)
})

test('disables instead of deleting and handles pending and failed saves', async ({ page }) => {
  // Failure keeps the warning open; pending saves prevent duplicate or conflicting actions.
  const { writes, state } = await userDirectory(page)
  await page.getByRole('button', { name: 'Delete alex.owner', exact: true }).click()
  const dialog = page.getByRole('dialog')
  state.failStatus = true
  await dialog.getByRole('button', { name: 'Disable user instead' }).click()
  await expect(dialog.getByRole('alert')).toContainText('Please retry')
  let release
  state.statusGate = new Promise((resolve) => {
    release = resolve
  })
  state.failStatus = false
  await dialog.getByRole('button', { name: 'Disable user instead' }).click()
  await expect(dialog.getByRole('button', { name: 'Disabling...' })).toBeDisabled()
  await expect(dialog.getByRole('button', { name: 'Delete user permanently' })).toBeDisabled()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeVisible()
  release()
  await expect(dialog).not.toBeVisible()
  await expect(page.locator('tbody tr').filter({ hasText: 'alex.owner' })).toContainText('Disabled')
  await expect(page.locator('tbody tr')).toHaveCount(3)
  expect(writes.every((write) => write.method === 'PATCH')).toBe(true)
})

test('edits account status and re-enables an existing owner', async ({ page }, testInfo) => {
  // Account settings use the existing edit layout and save suspension with profile details.
  const { writes } = await userDirectory(page)
  await page.getByRole('button', { name: 'Edit alex.owner', exact: true }).click()
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1536, 1024, 390]) {
      await page.setViewportSize({ width, height: 1024 })
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({
        path: testInfo.outputPath(`settings-${theme}-${width}.png`),
        fullPage: true,
      })
    }
  }
  await page.locator('#edit-account-status').click()
  await page.getByRole('option', { name: 'Disabled', exact: true }).click()
  await page.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect(page.locator('tbody tr').filter({ hasText: 'alex.owner' })).toContainText('Disabled')
  await page.getByRole('button', { name: 'Edit alex.owner', exact: true }).click()
  await page.locator('#edit-account-status').click()
  await page.getByRole('option', { name: 'Active', exact: true }).click()
  await page.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect(page.locator('tbody tr').filter({ hasText: 'alex.owner' })).not.toContainText(
    'Disabled',
  )
  expect(writes.map((write) => write.data.is_disabled)).toEqual([true, false])
})

test('retains the disable alternative after deletion is blocked', async ({ page }) => {
  // Ownership constraints remain enforced and the administrator can choose preservation.
  const { writes, state } = await userDirectory(page)
  state.failDelete = true
  await page.getByRole('button', { name: 'Delete alex.owner', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'Delete user permanently' }).click()
  await expect(dialog.getByRole('alert')).toContainText('owns content')
  await dialog.getByRole('button', { name: 'Disable user instead' }).click()
  await expect(dialog).not.toBeVisible()
  expect(writes.map((write) => write.method)).toEqual(['DELETE', 'PATCH'])
})

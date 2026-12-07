import { privateAccessMode } from '../fixtures/browser.mjs'
import { test, expect } from '@playwright/test'

async function directory(page) {
  // A multi-page workforce exposes accidental local filtering or truncated owner/domain matches.
  let users = Array.from({ length: 61 }, (_, index) => ({
    id: index + 1,
    username: `member${String(index + 1).padStart(2, '0')}`,
    firstname: 'Directory',
    lastname: `Member ${index + 1}`,
    email: `member${index + 1}@example.test`,
    role: index === 49 ? 'admin' : 'guest',
    is_disabled: index === 56,
    open_issue_count: index === 56 ? 5 : index % 3,
    roles_and_responsibilities:
      index === 56
        ? [
            {
              id: 1,
              role: 'steward',
              role_label: 'Steward',
              description: '',
              domain: { id: 1, name: 'Finance' },
            },
          ]
        : [],
  }))
  const calls = []
  const errors = []
  const state = { failNext: false, gate: null }
  page.on('pageerror', (error) => errors.push(error.message))
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    if (url.pathname === '/api/auth/session')
      return route.fulfill({ json: { ...users[0], id: 999, username: 'admin', role: 'admin' } })
    if (url.pathname === '/api/authorization/capabilities')
      return route.fulfill({ json: { resource_type: 'platform_administration', edit: true } })
    if (url.pathname === '/api/domains')
      return route.fulfill({
        json: [{ id: 1, name: 'Finance', description: '', functional_owner_id: 56 }],
      })
    if (url.pathname === '/api/admin/users') {
      calls.push(url)
      if (state.gate) await state.gate
      if (state.failNext) {
        state.failNext = false
        return route.fulfill({ status: 503, json: { detail: 'Directory unavailable' } })
      }
      const search = url.searchParams.get('search') ?? ''
      const role = url.searchParams.get('role')
      const domain = url.searchParams.get('domain_id')
      const matching = users.filter(
        (user) =>
          (!search || user.username.includes(search)) &&
          (!role || user.role === role) &&
          (!domain || user.id === 56 || user.id === 57),
      )
      const offset = Number(url.searchParams.get('offset'))
      const limit = Number(url.searchParams.get('limit'))
      return route.fulfill({
        json: {
          items: matching.slice(offset, offset + limit),
          total: matching.length,
          catalogue_total: users.length,
          offset,
          limit,
        },
      })
    }
    if (url.pathname.startsWith('/api/users/') && route.request().method() === 'DELETE') {
      users = users.filter((user) => user.id !== Number(url.pathname.split('/').pop()))
      return route.fulfill({ status: 204 })
    }
    return route.fulfill({ json: [] })
  })
  await privateAccessMode(page)
  await page.goto('/#users')
  await expect(page.locator('tbody tr')).toHaveCount(25)
  return { calls, errors, state }
}

test('keeps assigned open issue counts readable across pages, themes and viewport sizes', async ({
  page,
}) => {
  const { errors } = await directory(page)
  await expect(page.locator('tbody .user-issue-count').first()).toHaveText('0')
  await expect(page.locator('tbody .user-issue-count').nth(1)).toHaveText('1')
  await page.getByRole('button', { name: 'Page 3', exact: true }).click()
  await expect(page.locator('tbody tr')).toHaveCount(11)
  const heading = page.getByRole('columnheader', { name: 'Open issues', exact: true })
  const disabledCount = page.locator('.user-row--disabled .user-issue-count')
  await expect(disabledCount).toHaveText('5')
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: 1000 })
      const table = page.getByRole('region', { name: 'Users table', exact: true })
      if (width === 390) {
        // The complete directory remains keyboard-scrollable on narrow screens.
        await table.evaluate((element) => {
          element.scrollLeft = 0
        })
        await table.focus()
        await page.keyboard.press('ArrowRight')
        await expect.poll(() => table.evaluate((element) => element.scrollLeft)).toBeGreaterThan(0)
      }
      await heading.scrollIntoViewIfNeeded()
      await expect(heading).toBeInViewport()
      await expect(heading).toHaveCSS('text-align', 'right')
      await expect(disabledCount).toHaveCSS('text-align', 'right')
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({
        path: test.info().outputPath(`user-issue-counts-${theme}-${width}.png`),
      })
    }
  }
  expect(errors).toEqual([])
})

async function choose(page, label, option) {
  // Select real accessible controls so keyboard and responsive popovers share the same filter flow.
  await page.getByRole('combobox', { name: label, exact: true }).click()
  const role = label === 'Filter by domain' ? 'radio' : 'option'
  await page.getByRole(role, { name: option, exact: true }).click()
}

test('requests bounded directory pages and filters the entire workforce', async ({ page }) => {
  const { calls, errors } = await directory(page)
  await expect(page.getByRole('navigation', { name: 'User pages' })).toContainText('3')
  await page.getByRole('button', { name: 'Page 3', exact: true }).focus()
  await page.keyboard.press('Enter')
  await expect(page.locator('tbody tr')).toHaveCount(11)
  await expect(page.getByRole('button', { name: 'Page 3', exact: true })).toBeFocused()
  await expect(page.locator('.metadata-pagination')).toContainText('Showing 51–61 of 61 users')
  expect(calls.at(-1).searchParams.get('offset')).toBe('50')
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1536, 1024, 390]) {
      await page.setViewportSize({ width, height: 1024 })
      await expect(page.getByRole('button', { name: 'Next', exact: true })).toBeDisabled()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({
        path: test.info().outputPath(`users-page3-${theme}-${width}.png`),
        fullPage: true,
      })
    }
  }
  await page.locator('#users-search').fill('member50')
  await expect(page.locator('tbody tr')).toHaveCount(1)
  await expect(page.locator('tbody')).toContainText('member50')
  expect(calls.at(-1).searchParams.get('offset')).toBe('0')
  await page.locator('#users-search').fill('')
  await choose(page, 'Filter by role', 'Administrator')
  await expect(page.locator('tbody tr')).toHaveCount(1)
  await expect(page.locator('tbody')).toContainText('member50')
  await choose(page, 'Filter by domain', 'Finance')
  await expect(page.getByRole('heading', { name: 'No matching users found' })).toBeVisible()
  await choose(page, 'Filter by role', 'Guest')
  await expect(page.locator('tbody tr')).toHaveCount(2)
  await expect(page.locator('tbody')).toContainText('member56')
  await expect(page.locator('tbody')).toContainText('member57')
  expect(calls.every((url) => url.searchParams.get('limit') === '25')).toBe(true)
  expect(errors).toEqual([])
})

test('recovers page failures and refreshes counts after deletion', async ({ page }) => {
  const { state, calls, errors } = await directory(page)
  state.failNext = true
  let release
  state.gate = new Promise((resolve) => {
    release = resolve
  })
  await page.getByRole('button', { name: 'Page 3', exact: true }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Loading users' })).toBeVisible()
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1536, 390]) {
      await page.setViewportSize({ width, height: 1024 })
      await expect(page.getByRole('status').filter({ hasText: 'Loading users' })).toBeVisible()
      await page.screenshot({ path: test.info().outputPath(`users-loading-${theme}-${width}.png`) })
    }
  }
  release()
  await expect(page.getByRole('alert')).toContainText('Users could not be loaded')
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1536, 390]) {
      await page.setViewportSize({ width, height: 1024 })
      const retry = page.getByRole('button', { name: 'Retry loading users' })
      await page.keyboard.press('Tab')
      await retry.focus()
      await expect(retry).toBeFocused()
      await page.screenshot({ path: test.info().outputPath(`users-error-${theme}-${width}.png`) })
    }
  }
  state.gate = null
  await page.getByRole('button', { name: 'Retry loading users' }).click()
  await expect(page.locator('tbody tr')).toHaveCount(11)
  expect(calls.at(-1).searchParams.get('offset')).toBe('50')
  await page.getByRole('button', { name: 'Delete member61', exact: true }).click()
  await page.getByRole('button', { name: 'Delete user permanently', exact: true }).click()
  await expect(page.locator('tbody tr')).toHaveCount(10)
  await expect(page.locator('.metadata-pagination')).toContainText('Showing 51–60 of 60 users')
  expect(errors).toEqual([])
})

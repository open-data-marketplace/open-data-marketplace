import { mkdir } from 'node:fs/promises'
import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'
const directory = '/tmp/marketplace-custodian-screenshots'
const owner = { id: 1, display_name: 'Alice Owner', email: 'alice@example.test' }
const custodian = { id: 2, display_name: 'Bob Custodian', email: 'bob@example.test' }
const candidate = { id: 3, display_name: 'Carol Technical', email: 'carol@example.test' }
const domain = {
  id: 10,
  name: 'Insurance',
  description:
    'Software supporting insurance activities, policy administration and customer service.',
  application_domain_owner_id: 1,
  parent_application_domain_id: null,
}
async function catalogue(page, manage = true) {
  // Exercise real views and clients with isolated catalogue records.
  const state = {
    assignments: [
      { id: 20, role: 'data_custodian', created_at: '2026-10-22T12:00:00Z', user: custodian },
    ],
    failRead: false,
    failWrite: false,
    slow: false,
    writeDelay: 0,
    writes: [],
  }
  await page.route('**/api/**', async (route) => {
    const request = route.request(),
      url = new URL(request.url()),
      path = url.pathname
    if (path === '/api/auth/session')
      return route.fulfill({
        json: {
          id: manage ? 1 : 2,
          username: 'alice',
          firstname: 'Alice',
          lastname: 'Owner',
          email: owner.email,
          role: 'guest',
          roles_and_responsibilities: [],
          is_disabled: false,
        },
      })
    if (path === '/api/users/identities')
      return route.fulfill({
        json: [owner, custodian, candidate].map((user) => ({
          ...user,
          username: user.display_name,
          firstname: user.display_name.split(' ')[0],
          lastname: user.display_name.split(' ')[1],
        })),
      })
    if (path.endsWith('/custodians/candidates'))
      return route.fulfill({
        json: [owner, candidate].filter((user) =>
          user.display_name
            .toLowerCase()
            .includes((url.searchParams.get('search') || '').toLowerCase()),
        ),
      })
    if (path.endsWith('/custodians') && request.method() === 'GET') {
      if (state.slow) await new Promise((resolve) => setTimeout(resolve, 700))
      return route.fulfill(
        state.failRead
          ? { status: 503, json: {} }
          : {
              json: {
                application_domain_owner: owner,
                assignments: state.assignments,
                permissions: { can_manage_custodians: manage },
              },
            },
      )
    }
    if (path.includes('/custodians') && request.method() !== 'GET') {
      if (state.writeDelay) await new Promise((resolve) => setTimeout(resolve, state.writeDelay))
      state.writes.push({ method: request.method(), body: request.postDataJSON(), path })
      if (state.failWrite)
        return route.fulfill({ status: request.method() === 'POST' ? 409 : 503, json: {} })
      if (request.method() === 'POST') {
        const row = {
          id: 21,
          role: 'data_custodian',
          created_at: '2026-10-22T14:00:00Z',
          user: candidate,
        }
        state.assignments.push(row)
        return route.fulfill({ status: 201, json: row })
      }
      state.assignments = state.assignments.filter(
        (row) => row.id !== Number(path.split('/').at(-1)),
      )
      return route.fulfill({ status: 204 })
    }
    if (path === '/api/application-domains/10/source-systems')
      return route.fulfill({ json: { items: [], total: 0 } })
    if (path === '/api/application-domains/10') return route.fulfill({ json: domain })
    if (path === '/api/application-domains') return route.fulfill({ json: [domain] })
    if (path === '/api/users/2')
      return route.fulfill({
        json: {
          user: {
            id: 2,
            username: 'bob',
            display_name: custodian.display_name,
            firstname: 'Bob',
            lastname: 'Custodian',
            email: custodian.email,
            role: 'guest',
            updated_at: '2026-10-22T12:00:00Z',
          },
          roles_and_responsibilities: { items: [], total: 0 },
          application_domain_responsibilities: [
            {
              id: 20,
              role: 'data_custodian',
              role_label: 'Data Custodian',
              description:
                'Responsible for safe storage, security, backup, transport and maintenance of data infrastructure.',
              application_domain: { id: 10, name: 'Insurance' },
            },
          ],
          ...Object.fromEntries(
            [
              'data_products',
              'use_cases',
              'data_assets',
              'glossaries',
              'business_terms',
              'source_systems',
            ].map((key) => [key, { items: [], total: 0 }]),
          ),
        },
      })
    return route.fulfill({ json: [] })
  })
  return state
}
async function capture(page, name) {
  // Save review images separately from the existing design references.
  await mkdir(directory, { recursive: true })
  await page.evaluate(() => window.scrollTo({ top: 0, left: 0, behavior: 'instant' }))
  await page.screenshot({ path: `${directory}/${name}.png`, fullPage: true })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  )
}
for (const width of [1536, 390])
  for (const theme of ['light', 'dark']) {
    test(`${theme} ${width}: custody workflow and user profile`, async ({ page }) => {
      // Verify the assignment workflow across both themes and responsive layouts.
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1024 })
      await page.emulateMedia({ reducedMotion: 'no-preference' })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      const state = await catalogue(page)
      await privateAccessMode(page)
      await page.goto('/#application-domains')
      await page.getByRole('button', { name: 'List view', exact: true }).click()
      await page.getByRole('link', { name: 'Insurance', exact: true }).click()
      await expect(page.getByRole('heading', { name: 'Insurance', exact: true })).toBeVisible()
      await page.getByRole('link', { name: 'Responsibilities', exact: true }).click()
      await expect(page).toHaveURL(/#application-domains\/10\/custodians$/)
      await expect(page.locator('tbody tr')).toHaveCount(2)
      await capture(page, `${theme}-${width}-contacts`)
      await page.getByRole('button', { name: 'Add data custodian', exact: true }).click()
      const dialog = page.getByRole('dialog', { name: 'Add data custodian', exact: true })
      await expect(dialog.getByRole('combobox', { name: 'User', exact: true })).toBeFocused()
      await dialog.getByRole('combobox', { name: 'User', exact: true }).fill('Carol')
      await expect(dialog.getByRole('option', { name: /Carol Technical/ })).toBeVisible()
      await capture(page, `${theme}-${width}-candidate-search`)
      await page.keyboard.press('ArrowDown')
      await page.keyboard.press('Enter')
      state.failWrite = true
      await dialog.getByRole('button', { name: 'Add data custodian', exact: true }).click()
      await expect(dialog.getByRole('alert')).toContainText('already a data custodian')
      await capture(page, `${theme}-${width}-assignment-error`)
      state.failWrite = false
      state.writeDelay = 500
      await dialog.getByRole('button', { name: 'Add data custodian', exact: true }).click()
      await expect(dialog.getByRole('button', { name: 'Adding...', exact: true })).toBeDisabled()
      await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeDisabled()
      await expect(dialog).not.toBeVisible()
      await expect(page.locator('tbody tr')).toHaveCount(3)
      expect(state.writes[0].body).toEqual({ user_id: 3 })
      await page.getByRole('button', { name: 'Remove Carol Technical as Data Custodian' }).click()
      const removal = page.getByRole('dialog', { name: 'Remove data custodian?' })
      await expect(removal.getByRole('button', { name: 'Cancel', exact: true })).toBeFocused()
      await capture(page, `${theme}-${width}-remove-confirmation`)
      await page.keyboard.press('Escape')
      await expect(removal).not.toBeVisible()
      await page.getByRole('button', { name: 'Remove Carol Technical as Data Custodian' }).click()
      await removal.getByRole('button', { name: 'Remove data custodian', exact: true }).click()
      await expect(removal.getByRole('button', { name: 'Removing...', exact: true })).toBeDisabled()
      await expect(removal.getByRole('button', { name: 'Cancel', exact: true })).toBeDisabled()
      await expect(page.locator('tbody tr')).toHaveCount(2)
      await page.getByRole('link', { name: "View Bob Custodian's profile", exact: true }).click()
      await expect(page.getByRole('heading', { name: 'Bob Custodian', exact: true })).toBeVisible()
      await page.getByRole('tab', { name: 'Roles & responsibilities', exact: true }).click()
      await expect(page.getByRole('tabpanel')).toContainText('Data Custodian')
      await capture(page, `${theme}-${width}-user-responsibilities`)
      await page.getByRole('link', { name: 'Insurance', exact: true }).click()
      await expect(page).toHaveURL(/#application-domains\/10\/custodians$/)
      expect(errors).toEqual([])
    })
  }
test('loading, retry, empty, filtering and read-only custody', async ({ page }) => {
  // A technical custodian may read contacts but cannot assign additional people.
  const state = await catalogue(page, false)
  state.slow = true
  await privateAccessMode(page)
  await page.goto('/#application-domains/10/custodians')
  await expect(
    page.getByRole('status').filter({ hasText: 'Loading technical responsibilities' }),
  ).toBeVisible()
  await expect(page.locator('tbody tr')).toHaveCount(2)
  await expect(page.getByRole('button', { name: 'Add data custodian', exact: true })).toHaveCount(0)
  await expect(page.locator('tbody button')).toHaveCount(0)
  await page.getByRole('searchbox', { name: 'Search technical responsibilities' }).fill('nobody')
  await expect(page.locator('tbody')).toContainText('No matching people')
  await capture(page, 'filtered-empty')
  state.failRead = true
  state.slow = false
  await page.reload()
  await expect(page.getByRole('alert')).toContainText('could not be loaded')
  await capture(page, 'contacts-error')
  state.failRead = false
  state.assignments = []
  await page.getByRole('button', { name: 'Retry loading responsibilities' }).click()
  await expect(page.locator('tbody tr')).toHaveCount(1)
  await expect(
    page.getByText('No technical responsibilities are currently assigned.', { exact: false }),
  ).toBeVisible()
  await capture(page, 'contacts-empty-reader')
})

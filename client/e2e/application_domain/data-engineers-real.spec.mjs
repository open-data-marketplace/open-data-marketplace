import { readFileSync } from 'node:fs'
import { test, expect } from '../fixtures/browser.mjs'

const path = process.env.DATA_ENGINEER_FIXTURES
const fixture = path ? JSON.parse(readFileSync(path, 'utf8')) : null
const headers = { 'X-Marketplace-CSRF': '1' }
const sessions = new Map()
test.skip(
  !fixture,
  'Requires additive Engineer records in an isolated MySQL development application.',
)

async function login(page, account) {
  // Use real session authentication for each representative responsibility holder.
  if (sessions.has(account)) {
    await page.context().clearCookies()
    await page.context().addCookies(sessions.get(account))
    return
  }
  const { username, password } = fixture.users[account]
  const response = await page.request.post('/api/auth/login', {
    headers,
    data: { username, password },
  })
  expect(response.status()).toBe(200)
  sessions.set(account, await page.context().cookies())
}
async function capture(page, name) {
  // Keep evidence separate from approved reference images and wait out theme transitions.
  await page.screenshot({
    path: `test-results/data-engineers/${name}.png`,
    animations: 'disabled',
    fullPage: true,
  })
}
async function removeAssignment(page, id, role) {
  // Cleanup only an assignment created for this isolated scenario, with its exact role.
  const response = await page.request.delete(
    `/api/application-domains/${fixture.domains.assigned.id}/custodians/${id}?role=${role}`,
    { headers },
  )
  expect(response.status()).toBe(204)
}

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [1440, 900, 'dark'],
  [1920, 1080, 'light'],
  [900, 1100, 'light'],
  [390, 844, 'light'],
  [390, 844, 'dark'],
]) {
  test(`Engineer assignment and scoped editing: ${width} ${theme}`, async ({ page }) => {
    // The same workflow must remain usable across themes and desktop/tablet/mobile layouts.
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    const errors = [],
      failed = []
    page.on('pageerror', (error) => errors.push(error.message))
    page.on('console', (message) => {
      if (message.type() === 'error') errors.push(message.text())
    })
    page.on('requestfailed', (request) => {
      // Navigating away cancels optional detail loads; retain genuine transport failures.
      if (request.failure()?.errorText !== 'net::ERR_ABORTED') failed.push(request.url())
    })
    const domain = fixture.domains.assigned.id
    const contacts = `/api/application-domains/${domain}/custodians`
    await login(page, 'owner')
    // Restore only this fixture user's baseline after a previously interrupted browser run.
    const baseline = await (await page.request.get(contacts)).json()
    for (const row of baseline.assignments.filter(
      (row) => row.user.id === fixture.users.engineer.id && row.role === 'data_engineer',
    )) {
      await removeAssignment(page, row.id, 'data_engineer')
    }
    if (
      !baseline.assignments.some(
        (row) => row.user.id === fixture.users.engineer.id && row.role === 'data_custodian',
      )
    ) {
      expect(
        (
          await page.request.post(contacts, {
            headers,
            data: { user_id: fixture.users.engineer.id },
          })
        ).status(),
      ).toBe(201)
    }
    await page.goto(`/#application-domains/${domain}/custodians`)
    await expect(page.getByRole('heading', { name: 'Technical responsibilities' })).toBeVisible()
    await capture(page, `${width}-${theme}-before`)
    await page.getByRole('button', { name: 'Add data engineer', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Add data engineer', exact: true })
    await expect(dialog).toContainText('without underlying data access')
    // Keyboard submission checks the required selection independently of the search popover.
    await dialog.getByRole('button', { name: 'Add data engineer', exact: true }).focus()
    await dialog.getByRole('button', { name: 'Add data engineer', exact: true }).press('Enter')
    await expect(dialog.getByRole('alert')).toContainText('Choose a user')
    const picker = dialog.getByRole('combobox', { name: 'User', exact: true })
    await picker.fill(fixture.users.engineer.username)
    await dialog
      .getByRole('option', { name: new RegExp(fixture.users.engineer.display_name) })
      .click()
    await expect(dialog.getByRole('alert')).toHaveCount(0)
    await capture(page, `${width}-${theme}-assign-dialog`)
    const saved = page.waitForResponse(
      (response) => response.url().endsWith(contacts) && response.request().method() === 'POST',
    )
    await dialog.getByRole('button', { name: 'Add data engineer', exact: true }).click()
    const response = await saved
    expect(response.status()).toBe(201)
    const assignment = await response.json()
    try {
      await expect(dialog).not.toBeVisible()
      await expect(page.locator('tbody')).toContainText('Data Engineer')
      await expect(page.locator('tbody')).toContainText('Data Custodian')
      await capture(page, `${width}-${theme}-both-roles`)
      await page.getByRole('combobox', { name: 'Role', exact: true }).click()
      await page.getByRole('option', { name: 'Data Engineer', exact: true }).click()
      await expect(page.locator('tbody tr')).toHaveCount(1)
      await expect(page.locator('tbody')).toContainText('Data Engineer')
      await capture(page, `${width}-${theme}-engineer-filter`)
      if (width === 390) {
        // The established table scrolls locally; keyboard focus reveals the role and removal action.
        await page
          .getByRole('button', {
            name: `Remove ${fixture.users.engineer.display_name} as Data Engineer`,
          })
          .focus()
        await capture(page, `${width}-${theme}-engineer-actions`)
        await page.locator('.custodian-table').evaluate((element) => {
          element.scrollLeft = 0
        })
      }
      await page.getByRole('combobox', { name: 'Role', exact: true }).click()
      await page.getByRole('option', { name: 'All roles', exact: true }).click()
      const horizontalOverflow = await page.evaluate(
        () => document.documentElement.scrollWidth > innerWidth,
      )
      expect(horizontalOverflow).toBe(false)
      await page.goto(`/#users/${fixture.users.engineer.id}`)
      await page.getByRole('tab', { name: 'Roles & responsibilities', exact: true }).click()
      await expect(page.getByRole('tabpanel')).toContainText('Data Engineer')
      await expect(page.getByRole('tabpanel')).toContainText('Data Custodian')
      await capture(page, `${width}-${theme}-profile`)
      // Isolate Engineer authority before exercising editing; the initial profile showed coexistence.
      const currentContacts = await (await page.request.get(contacts)).json()
      const initialCustody = currentContacts.assignments.find(
        (row) => row.user.id === fixture.users.engineer.id && row.role === 'data_custodian',
      )
      await removeAssignment(page, initialCustody.id, 'data_custodian')
      await login(page, 'engineer')
      await page.goto(`/#application-domains/${domain}/custodians`)
      await expect(page.locator('tbody')).toContainText('Data Engineer')
      await expect(
        page.getByRole('button', { name: 'Add data engineer', exact: true }),
      ).toHaveCount(0)
      await expect(page.locator('tbody button')).toHaveCount(0)
      await capture(page, `${width}-${theme}-engineer-readonly-roster`)
      for (const name of ['assigned', 'child']) {
        await page.goto(`/#assets/${fixture.assets[name]}/edit`)
        await expect(
          page.getByRole('heading', { name: 'Edit data asset', exact: true }),
        ).toBeVisible()
        await page
          .getByLabel('Definition', { exact: true })
          .fill(`Engineer maintained ${name} metadata at ${width} ${theme} ${Date.now()}`)
        await capture(page, `${width}-${theme}-${name}-edit`)
        await page.getByRole('button', { name: 'Save changes', exact: true }).click()
        await expect(page).toHaveURL(new RegExp(`#assets/${fixture.assets[name]}$`))
      }
      for (const name of ['parent', 'sibling']) {
        await page.goto(`/#assets/${fixture.assets[name]}/edit`)
        await expect(
          page.getByRole('heading', { name: 'Access denied', exact: true }),
        ).toBeVisible()
      }
      await capture(page, `${width}-${theme}-out-of-scope`)
      await login(page, 'owner')
      expect(
        (
          await page.request.post(contacts, {
            headers,
            data: { user_id: fixture.users.engineer.id },
          })
        ).status(),
      ).toBe(201)
      await page.goto(`/#application-domains/${domain}/custodians`)
      await page
        .getByRole('button', {
          name: `Remove ${fixture.users.engineer.display_name} as Data Engineer`,
        })
        .click()
      const removal = page.getByRole('dialog', { name: 'Remove data engineer?', exact: true })
      await capture(page, `${width}-${theme}-remove-dialog`)
      await removal.getByRole('button', { name: 'Remove data engineer', exact: true }).click()
      await expect(removal).not.toBeVisible()
      await expect(page.locator('tbody')).not.toContainText('Data Engineer')
      await expect(page.locator('tbody')).toContainText('Data Custodian')
      const rows = await (await page.request.get(contacts)).json()
      const custody = rows.assignments.find(
        (row) => row.user.id === fixture.users.engineer.id && row.role === 'data_custodian',
      )
      // Custodian rights survive Engineer removal; removing the last grant removes editing.
      await login(page, 'engineer')
      await page.goto(`/#assets/${fixture.assets.child}/edit`)
      await expect(
        page.getByRole('heading', { name: 'Edit data asset', exact: true }),
      ).toBeVisible()
      await login(page, 'owner')
      await removeAssignment(page, custody.id, 'data_custodian')
      try {
        await login(page, 'engineer')
        await page.goto(`/#assets/${fixture.assets.child}/edit`)
        await page.reload()
        await expect(
          page.getByRole('heading', { name: 'Access denied', exact: true }),
        ).toBeVisible()
        await capture(page, `${width}-${theme}-revoked`)
      } finally {
        await login(page, 'owner')
        expect(
          (
            await page.request.post(contacts, {
              headers,
              data: { user_id: fixture.users.engineer.id },
            })
          ).status(),
        ).toBe(201)
      }
      await login(page, 'reader')
      await page.goto(`/#application-domains/${domain}/custodians`)
      await expect(page.getByRole('heading', { name: 'Technical responsibilities' })).toBeVisible()
      await expect(
        page.getByRole('button', { name: 'Add data engineer', exact: true }),
      ).toHaveCount(0)
      expect(errors).toEqual([])
      expect(failed).toEqual([])
    } finally {
      await login(page, 'owner')
      const rows = await (await page.request.get(contacts)).json()
      if (
        !rows.assignments.some(
          (row) => row.user.id === fixture.users.engineer.id && row.role === 'data_custodian',
        )
      ) {
        expect(
          (
            await page.request.post(contacts, {
              headers,
              data: { user_id: fixture.users.engineer.id },
            })
          ).status(),
        ).toBe(201)
      }
      if (rows.assignments.some((row) => row.id === assignment.id))
        await removeAssignment(page, assignment.id, 'data_engineer')
    }
  })
}

test('Administrator can assign and remove an Engineer through the existing responsibility panel', async ({
  page,
}) => {
  // Platform administration retains the same direct assignment workflow as a canonical owner.
  await login(page, 'admin')
  const contacts = `/api/application-domains/${fixture.domains.assigned.id}/custodians`
  await page.goto(`/#application-domains/${fixture.domains.assigned.id}/custodians`)
  await expect(page.getByRole('button', { name: 'Add data engineer', exact: true })).toBeVisible()
  const added = await page.request.post(contacts, {
    headers,
    data: { user_id: fixture.users.reader.id, role: 'data_engineer' },
  })
  expect(added.status()).toBe(201)
  const assignment = await added.json()
  try {
    await page.reload()
    await expect(page.locator('tbody')).toContainText('Data Engineer')
    await capture(page, 'admin-assignment')
  } finally {
    await removeAssignment(page, assignment.id, 'data_engineer')
  }
})

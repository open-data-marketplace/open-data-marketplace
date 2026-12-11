import { privateAccessMode } from '../fixtures/browser.mjs'
import { expect, test } from '@playwright/test'

const domains = [
  { id: 6, name: 'Customer', description: 'Customer data', functional_owner_id: 2, icon: null },
  { id: 7, name: 'Finance', description: 'Finance data', functional_owner_id: 3, icon: null },
]

const user = {
  id: 1,
  username: 'alex.owner',
  firstname: 'Alex',
  lastname: 'Owner',
  email: 'alex@example.test',
  role: 'guest',
  is_disabled: false,
  roles_and_responsibilities: [
    {
      id: 10,
      role: 'steward',
      role_label: 'Steward',
      description: 'Responsible for data stewardship within the domain.',
      domain: { id: 6, name: 'Customer' },
    },
  ],
}

for (const policy of ['oidc', 'unavailable']) {
  test(`keeps profile administration available with ${policy} password policy`, async ({
    page,
  }, testInfo) => {
    // Unknown or OIDC-only policy must never expose local password controls to an administrator.
    const writes = []
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.route('**/api/**', async (route) => {
      const { pathname } = new URL(route.request().url())
      if (pathname === '/api/auth/providers')
        return route.fulfill(
          policy === 'oidc'
            ? { json: { local: false, microsoft: true, google: false } }
            : { status: 503, json: { detail: 'Unavailable' } },
        )
      if (pathname === '/api/auth/session')
        return route.fulfill({ json: { ...user, role: 'admin' } })
      if (pathname === '/api/authorization/capabilities')
        return route.fulfill({ json: { resource_type: 'user', edit: true } })
      if (pathname === '/api/admin/users')
        return route.fulfill({
          json: { items: [user], total: 1, catalogue_total: 1, offset: 0, limit: 25 },
        })
      if (pathname === '/api/domains' || pathname === '/api/admin/domains')
        return route.fulfill({ json: domains })
      if (pathname === '/api/users/1' && route.request().method() === 'PUT') {
        const payload = route.request().postDataJSON()
        writes.push(payload)
        return route.fulfill({ json: { ...user, ...payload, roles_and_responsibilities: [] } })
      }
      return route.fulfill({ json: [] })
    })
    await privateAccessMode(page)
    await page.goto('/#users')
    await page.getByRole('button', { name: 'Edit alex.owner' }).click()
    await expect(page.locator('#edit-firstname')).toBeVisible()
    await expect(page.locator('#edit-password')).toHaveCount(0)
    await expect(page.locator('#edit-current-password')).toHaveCount(0)
    await expect(page.locator('#edit-confirmation')).toHaveCount(0)
    await expect(page.locator('#edit-role')).toBeEnabled()
    await expect(page.getByRole('button', { name: 'Add role' }).first()).toBeEnabled()
    for (const theme of ['light', 'dark']) {
      await page.emulateMedia({ colorScheme: theme })
      for (const width of [1440, 1024, 390]) {
        await page.setViewportSize({ width, height: 1000 })
        await expect
          .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
          .toBe(true)
        await page.screenshot({
          path: testInfo.outputPath(`${policy}-${theme}-${width}.png`),
          fullPage: true,
        })
      }
    }
    // A profile save remains keyboard-operable and omits credentials entirely.
    await page.locator('#edit-firstname').fill('Updated')
    await page.locator('#edit-firstname').focus()
    await page.keyboard.press('Tab')
    await expect(page.locator('#edit-lastname')).toBeFocused()
    await page.getByRole('button', { name: 'Save changes', exact: true }).click()
    await expect.poll(() => writes.length).toBe(1)
    expect(writes[0].firstname).toBe('Updated')
    expect(writes[0]).not.toHaveProperty('password')
    expect(writes[0]).not.toHaveProperty('current_password')
    expect(errors).toEqual([])
  })
}

test('edits domain responsibilities and preserves the staged save flow', async ({
  page,
}, testInfo) => {
  const writes = []
  const pageErrors = []
  // Hold the final save long enough to verify that credential fields cannot be submitted twice.
  let releaseSave
  const saveGate = new Promise((resolve) => {
    releaseSave = resolve
  })
  page.on('pageerror', (error) => pageErrors.push(error.message))
  await page.route('**/api/**', async (route) => {
    const request = route.request()
    const { pathname } = new URL(request.url())
    if (pathname === '/api/authorization/capabilities')
      return route.fulfill({ json: { resource_type: 'user', edit: true } })
    if (pathname === '/api/auth/session') return route.fulfill({ json: { ...user, role: 'admin' } })
    if (pathname === '/api/auth/providers')
      return route.fulfill({ json: { local: true, microsoft: false, google: false } })
    if (pathname === '/api/admin/users')
      return route.fulfill({
        json: { items: [user], total: 1, catalogue_total: 1, offset: 0, limit: 25 },
      })
    if (pathname === '/api/domains' || pathname === '/api/admin/domains')
      return route.fulfill({ json: domains })
    if (pathname === '/api/users/1' && request.method() === 'PUT') {
      const payload = request.postDataJSON()
      await saveGate
      writes.push(payload)
      return route.fulfill({
        json: {
          ...user,
          ...payload,
          roles_and_responsibilities: payload.roles_and_responsibilities.map(
            ({ domain_id, role }, index) => {
              const domain = domains.find((candidate) => candidate.id === domain_id)
              const labels = {
                steward: 'Steward',
                lead_data_steward: 'Lead Data Steward',
                data_domain_owner: 'Data Domain Owner',
              }
              const descriptions = {
                steward: 'Responsible for data stewardship within the domain.',
                lead_data_steward: 'Coordinates data stewardship activities across the domain.',
                data_domain_owner: 'Accountable for governance, quality and value in the domain.',
              }
              return {
                id: index + 20,
                role,
                role_label: labels[role],
                description: descriptions[role],
                domain: { id: domain.id, name: domain.name },
              }
            },
          ),
        },
      })
    }
    return route.fulfill({ json: [] })
  })

  await privateAccessMode(page)

  await page.goto('/#users')
  await expect(page.getByRole('heading', { name: 'Marketplace users' })).toBeVisible()
  await page.getByRole('button', { name: 'Edit alex.owner' }).click()
  await expect(page.getByRole('heading', { name: 'alex.owner' })).toBeVisible()

  // The user API supplies identity and roles but no creation or last-activity timestamps.
  const userSummary = page.locator('.user-information-card')
  await expect(userSummary).toContainText('Alex Owner')
  await expect(userSummary).toContainText('alex@example.test')
  await expect(userSummary).not.toContainText('Added on')
  await expect(userSummary).not.toContainText('Last active')

  // Administrators reset local accounts with two matching new password values.
  await expect(page.getByLabel('Your current password')).toHaveCount(0)
  await page.getByLabel('New password (optional)', { exact: true }).fill('Replacement-Password9!')
  await page.getByLabel('Confirm new password', { exact: true }).fill('Replacement-Password9!')
  await expect(page.getByLabel('Your current password')).toHaveCount(0)
  await expect(page.locator('#edit-password')).toHaveAttribute('autocomplete', 'new-password')

  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    for (const width of [1440, 1024, 390]) {
      await page.setViewportSize({ width, height: 1000 })
      // Responsive navigation and local table scrolling settle after viewport changes.
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), {
          message: `User editor must fit ${width}px in ${theme} mode`,
        })
        .toBe(true)
      if (width >= 1024)
        expect(
          await page
            .locator('.responsibilities-table-wrap')
            .evaluate((element) => element.scrollWidth <= element.clientWidth),
        ).toBeTruthy()
      await page.screenshot({
        path: testInfo.outputPath(`edit-user-${theme}-${width}.png`),
        fullPage: true,
        animations: 'disabled',
      })
    }
  }

  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.emulateMedia({ colorScheme: 'light' })
  // A mismatch blocks the privileged reset before any account update is submitted.
  await page.getByLabel('Confirm new password', { exact: true }).fill('Different-Password9!')
  await page.getByRole('button', { name: /Save changes/ }).click()
  await expect(page.getByRole('alert')).toContainText('Passwords do not match.')
  expect(writes).toHaveLength(0)
  await page.getByLabel('Confirm new password', { exact: true }).fill('Replacement-Password9!')
  await page.locator('#edit-password').focus()
  await page.keyboard.press('Tab')
  await expect(page.locator('#edit-confirmation')).toBeFocused()
  await page.getByRole('button', { name: 'Add role' }).first().click()
  const dialog = page.getByRole('dialog', { name: 'Add role and responsibility' })
  await expect(dialog).toBeVisible()
  await dialog.locator('#new-responsibility-role').click()
  await page.getByRole('option', { name: 'Steward', exact: true }).click()
  await dialog.locator('#new-responsibility-domain').click()
  await page.getByRole('option', { name: 'Customer' }).click()
  await expect(dialog.getByRole('alert')).toContainText('already assigned')
  await expect(dialog.getByRole('button', { name: 'Add role' })).toBeDisabled()
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect(dialog).not.toBeVisible()

  await page.getByRole('button', { name: 'Add role' }).first().click()
  await dialog.locator('#new-responsibility-role').click()
  await page.getByRole('option', { name: 'Lead Data Steward' }).click()
  await dialog.locator('#new-responsibility-domain').click()
  await dialog.getByRole('searchbox', { name: 'Search domains...' }).fill('Finance')
  await page.getByRole('option', { name: 'Finance' }).click()
  await dialog.getByRole('button', { name: 'Add role' }).click()
  await expect(page.locator('.responsibilities-table')).toContainText('Finance')

  await page.getByLabel('First name').fill('Alexandra')
  await page.getByRole('button', { name: 'Remove Steward responsibility for Customer' }).click()
  await expect(page.locator('.responsibilities-table')).not.toContainText('Customer')
  await expect(page.getByRole('status')).toContainText('Save changes to apply it')
  await page.getByRole('button', { name: /Save changes/ }).click()
  await expect(page.locator('#edit-confirmation')).toBeDisabled()
  await expect(page.locator('#edit-password')).toBeDisabled()
  await expect(page.getByRole('button', { name: /Saving/ })).toBeDisabled()
  await page.screenshot({ path: testInfo.outputPath('password-saving.png'), fullPage: true })
  releaseSave()
  await expect.poll(() => writes.length).toBe(1)
  expect(writes[0]).not.toHaveProperty('current_password')
  expect(writes[0]).toMatchObject({
    firstname: 'Alexandra',
    password: 'Replacement-Password9!',
    roles_and_responsibilities: [{ domain_id: 7, role: 'lead_data_steward' }],
  })
  expect(pageErrors).toEqual([])
})

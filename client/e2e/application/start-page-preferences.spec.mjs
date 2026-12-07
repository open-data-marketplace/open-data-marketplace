import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

const artifactDir = process.env.E2E_ARTIFACT_DIR

test('saves one assigned Data Domain as the start page while keeping direct links', async ({
  page,
}) => {
  await uxCatalogue(page)
  const account = {
    id: 21,
    username: 'steward',
    firstname: 'Data',
    lastname: 'Steward',
    email: 'steward@example.test',
    role: 'guest',
    is_disabled: false,
    start_domain_id: null,
    roles_and_responsibilities: [
      responsibility(1, 11, 'Customer', 'data_domain_owner', 'Data Domain Owner'),
      responsibility(2, 11, 'Customer', 'steward', 'Steward'),
      responsibility(3, 12, 'Human Resources', 'steward', 'Steward'),
    ],
  }
  let failSave = true
  await page.route('**/api/auth/session', (route) => route.fulfill({ json: account }))
  await page.route('**/api/auth/preferences/start-page', (route) => {
    expect(route.request().method()).toBe('PUT')
    if (failSave) return route.fulfill({ status: 503, json: { detail: 'Please retry.' } })
    account.start_domain_id = route.request().postDataJSON().start_domain_id
    return route.fulfill({ json: account })
  })

  // Capture the same selected state on desktop and mobile in both themes.
  for (const [width, height] of [
    [1440, 1000],
    [390, 844],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height })
      await page.goto('/#discover')
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
      await openPreferences(page)
      const dialog = page.getByRole('dialog', { name: 'User preferences' })
      await expect(dialog.getByRole('radio', { name: 'Marketplace Home' })).toBeChecked()
      await dialog.getByRole('radio', { name: 'Data Domain overview' }).check()
      await expect(dialog.getByRole('button', { name: 'Save preferences' })).toBeDisabled()
      await expect(
        dialog.getByRole('radio', { name: 'Customer Data Domain Owner, Steward' }),
      ).toHaveCount(1)
      await dialog.getByRole('radio', { name: 'Customer Data Domain Owner, Steward' }).check()
      const bounds = await dialog.boundingBox()
      expect(bounds.x).toBeGreaterThanOrEqual(0)
      expect(bounds.x + bounds.width).toBeLessThanOrEqual(width)
      if (artifactDir)
        await page.screenshot({
          path: `${artifactDir}/preferences-${width}-${theme}.png`,
          animations: 'disabled',
        })
      await page.keyboard.press('Escape')
      await expect(dialog).toBeHidden()
      await expect(
        page.getByRole('button', { name: 'User preferences', exact: true }),
      ).toBeFocused()
    }
  }

  // A failed save keeps the selection open; retrying saves it without moving the current page.
  await page.setViewportSize({ width: 1440, height: 1000 })
  await openPreferences(page)
  const dialog = page.getByRole('dialog', { name: 'User preferences' })
  await dialog.getByRole('radio', { name: 'Data Domain overview' }).check()
  await dialog.getByRole('radio', { name: 'Customer Data Domain Owner, Steward' }).check()
  await dialog.getByRole('button', { name: 'Save preferences' }).click()
  await expect(dialog.getByRole('alert')).toHaveText('Please retry.')
  failSave = false
  await dialog.getByRole('button', { name: 'Save preferences' }).click()
  await expect(dialog).toBeHidden()
  await expect(page).toHaveURL(/#discover$/)
  await page.goto('/')
  await expect(page).toHaveURL(/#domains\/11$/)
  await expect(page.getByRole('heading', { name: 'Customer', exact: true })).toBeVisible()
  await page.goto('/#products/1')
  await expect(page).toHaveURL(/#products\/1$/)

  // Resetting to Home leaves the next root visit at the default destination.
  await openPreferences(page)
  await expect(
    dialog.getByRole('radio', { name: 'Customer Data Domain Owner, Steward' }),
  ).toBeChecked()
  await dialog.getByRole('radio', { name: 'Marketplace Home' }).check()
  await dialog.getByRole('button', { name: 'Save preferences' }).click()
  await expect(dialog).toBeHidden()
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Discover trusted data' })).toBeVisible()

  // Accounts without responsibilities can keep Home and see why no domain is offered.
  account.roles_and_responsibilities = []
  await page.reload()
  await openPreferences(page)
  await expect(dialog.getByRole('radio', { name: 'Data Domain overview' })).toBeDisabled()
  await expect(dialog.getByText('You have no Data Domain assignments.')).toBeVisible()
})

async function openPreferences(page) {
  // The narrow header keeps the same action inside the navigation disclosure.
  const navigation = page.getByRole('button', { name: 'Toggle navigation', exact: true })
  if (
    (await navigation.isVisible()) &&
    (await navigation.getAttribute('aria-expanded')) === 'false'
  )
    await navigation.click()
  await page.getByRole('button', { name: 'User preferences', exact: true }).click()
}

function responsibility(id, domainId, name, role, roleLabel) {
  // Each test assignment mirrors the current account's session response.
  return { id, domain: { id: domainId, name }, role, role_label: roleLabel, description: '' }
}

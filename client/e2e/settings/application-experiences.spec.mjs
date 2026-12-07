import { test, expect } from '../fixtures/browser.mjs'

const settings = {
  catalogue_foundation_enabled: true,
  glossary_business_terms_enabled: true,
  delivery_consumption_enabled: true,
  business_logical_modelling_enabled: true,
  quality_remediation_enabled: true,
}
const domains = [
  {
    domain_id: 1,
    name: 'Finance',
    parent_domain_id: null,
    customized: false,
    version: 'a'.repeat(64),
    settings,
  },
  {
    domain_id: 2,
    name: 'Risk analytics',
    parent_domain_id: 1,
    customized: true,
    version: 'b'.repeat(64),
    settings: {
      ...settings,
      glossary_business_terms_enabled: false,
      quality_remediation_enabled: false,
    },
  },
]
const actor = (role) => ({
  id: 1,
  username: 'alex',
  firstname: 'Alex',
  lastname: 'Example',
  email: 'alex@example.test',
  role,
  roles_and_responsibilities: [],
})

test('application-wide switches override the visible domain matrix and save together', async ({
  page,
}, testInfo) => {
  // Mock only API responses and render the existing Settings dialog in the development app.
  let application = { settings, version: 'c'.repeat(64) }
  const writes = []
  await page.setViewportSize({ width: 1840, height: 1100 })
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/config/public')
      return route.fulfill({
        json: {
          access_mode: 'private',
          authentication_enabled: true,
          registration_enabled: true,
          experiences: application.settings,
        },
      })
    if (path === '/api/auth/session') return route.fulfill({ json: actor('admin') })
    if (path === '/api/admin/experience-scopes') {
      if (route.request().method() === 'PUT') {
        const payload = route.request().postDataJSON()
        writes.push(payload)
        application = { ...payload.application, version: 'd'.repeat(64) }
      }
      return route.fulfill({ json: { application, domains } })
    }
    return route.fulfill({ json: [] })
  })
  await page.goto('/#discover')
  await page.locator('summary[aria-label="alex\'s profile"]').click()
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  await page
    .getByRole('complementary', { name: 'Settings navigation' })
    .getByRole('button', { name: 'Allow contributions' })
    .click()
  const panel = page.getByRole('region', { name: 'Domain feature scope' })
  const global = panel.getByRole('switch', { name: 'Data quality & remediation application-wide' })
  await global.uncheck()
  await expect(panel.getByText('Disabled globally', { exact: true })).toHaveCount(2)
  await expect(panel.getByRole('button', { name: 'Save changes' })).toBeEnabled()
  await panel.screenshot({
    path: testInfo.outputPath('application-experiences-desktop.png'),
    animations: 'disabled',
  })
  await panel.getByRole('button', { name: 'Save changes' }).click()
  await expect(panel.getByRole('status')).toContainText('Experience settings saved')
  expect(writes).toEqual([
    {
      application: {
        settings: { ...settings, quality_remediation_enabled: false },
        version: 'c'.repeat(64),
      },
      changes: [],
    },
  ])
  await page.setViewportSize({ width: 390, height: 844 })
  await page.emulateMedia({ colorScheme: 'dark' })
  const table = panel.getByRole('region', { name: 'Domain feature groups' })
  await table.evaluate((element) => {
    element.scrollLeft = element.scrollWidth
  })
  await expect(table.getByText('Application-wide', { exact: true })).toBeVisible()
  await panel.screenshot({
    path: testInfo.outputPath('application-experiences-mobile-dark.png'),
    animations: 'disabled',
  })
})

for (const visitor of ['anonymous', 'guest']) {
  test(`${visitor} cannot navigate to a disabled experience`, async ({ page }) => {
    // Bootstrap supplies switches before the guest can see navigation or open a direct route.
    const unavailableRequests = []
    await page.route('**/api/**', (route) => {
      const path = new URL(route.request().url()).pathname
      if (path.includes('/data-quality') || path.includes('/glossaries'))
        unavailableRequests.push(path)
      if (path === '/api/config/public')
        return route.fulfill({
          json: {
            access_mode: 'public',
            authentication_enabled: true,
            registration_enabled: true,
            experiences: {
              ...settings,
              quality_remediation_enabled: false,
              glossary_business_terms_enabled: false,
            },
          },
        })
      if (path === '/api/auth/session')
        return route.fulfill({ json: visitor === 'guest' ? actor('guest') : null })
      return route.fulfill({ json: [] })
    })
    await page.goto('/#sections')
    await expect(page.getByRole('heading', { name: 'All Marketplace sections' })).toBeVisible()
    for (const name of ['Data quality', 'Glossaries', 'Business terms'])
      await expect(page.getByRole('link', { name, exact: true })).toHaveCount(0)
    for (const hash of [
      'data-quality',
      'glossary/1',
      'domains/1?tab=data-quality',
      'assets/1?tab=data-quality',
    ]) {
      await page.goto(`/#${hash}`)
      await expect(page.getByRole('heading', { name: "We couldn't find this page" })).toBeVisible()
    }
    expect(unavailableRequests).toEqual([])
  })
}

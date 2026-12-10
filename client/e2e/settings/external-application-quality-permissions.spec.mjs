import { test, expect } from '../fixtures/browser.mjs'
import brandingDefaults from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [390, 844, 'dark'],
]) {
  test(`Application quality permissions remain separate: ${width} ${theme}`, async ({
    page,
  }, testInfo) => {
    // Use the deployed permission catalogue while application updates remain isolated from real registrations.
    const schema = await (await page.request.get('/api/openapi.json')).json()
    const timestamp = '2026-11-21T12:00:00'
    let application = {
      id: 10,
      name: 'Bank quality pipeline',
      description: 'Collect mapped quality evidence',
      domain_id: 2,
      enabled: true,
      api_permissions: ['catalog_scan_scope_read'],
      access: 'data_product_publication',
      tokens: [],
      created_at: timestamp,
      updated_at: timestamp,
    }
    let saved
    await page.route('**/api/**', async (route) => {
      const request = route.request()
      const path = new URL(request.url()).pathname
      if (path === '/api/admin/external-applications/permissions')
        return route.fulfill({ json: schema['x-application-permission-groups'] })
      if (path === '/api/branding/public')
        return route.fulfill({ json: { ...brandingDefaults, revision: 1 } })
      if (path === '/api/config/public')
        return route.fulfill({
          json: {
            access_mode: 'private',
            authentication_enabled: true,
            registration_enabled: false,
          },
        })
      if (path === '/api/auth/session')
        return route.fulfill({
          json: {
            id: 1,
            username: 'administrator',
            firstname: 'Admin',
            lastname: 'Reviewer',
            email: 'admin@example.test',
            role: 'admin',
            is_disabled: false,
            roles_and_responsibilities: [],
          },
        })
      if (path === '/api/domains')
        return route.fulfill({
          json: [
            {
              id: 2,
              name: 'Bank',
              description: 'Banking',
              functional_owner_id: 1,
              created_at: timestamp,
              updated_at: timestamp,
            },
          ],
        })
      if (path === '/api/admin/external-applications') return route.fulfill({ json: [application] })
      if (path === '/api/admin/external-applications/10' && request.method() === 'PUT') {
        saved = request.postDataJSON()
        application = { ...application, ...saved }
        return route.fulfill({ json: application })
      }
      if (path.endsWith('/ownership-tasks/me/summary'))
        return route.fulfill({ json: { open: 0, completed: 0 } })
      if (path.endsWith('/reviews/me/summary'))
        return route.fulfill({ json: { pending: 0, approved: 0, rejected: 0, completed_by_me: 0 } })
      if (path === '/api/agent/readiness')
        return route.fulfill({ json: { ready: false, reason: 'not_configured' } })
      return route.fulfill({
        status: 404,
        json: { detail: 'Not configured in this isolated UI fixture' },
      })
    })
    await page.setViewportSize({ width, height })
    await page.goto('/#data-quality')
    await page.locator('summary[aria-label$="profile"]').click()
    await page.getByRole('link', { name: 'Settings', exact: true }).click()
    await page
      .getByRole('complementary', { name: 'Settings navigation' })
      .getByRole('button', { name: 'External apps', exact: true })
      .click()
    await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
    await page.getByRole('button', { name: 'Edit application', exact: true }).click()
    const group = page
      .getByRole('region', { name: 'API permission matrix', exact: true })
      .getByRole('row')
      .filter({ has: page.getByRole('rowheader', { name: 'Data Quality', exact: true }) })
    await expect(group.getByRole('checkbox')).toHaveCount(7)
    const publish = group.getByRole('checkbox', {
      name: 'Publish quality Results',
      exact: true,
    })
    await expect(publish).not.toBeChecked()
    await publish.check()
    await group.getByRole('checkbox', { name: 'Create quality Checks', exact: true }).check()
    await expect(
      group.getByRole('checkbox', { name: 'Read quality Results', exact: true }),
    ).not.toBeChecked()
    const submit = group.getByRole('checkbox', {
      name: 'Submit quality scans',
      exact: true,
    })
    await expect(submit).not.toBeChecked()
    await submit.check()
    await expect(
      page.getByRole('checkbox', { name: 'Submit catalog scans', exact: true }),
    ).not.toBeChecked()
    await group.screenshot({
      path: testInfo.outputPath(`quality-permissions-${width}-${theme}.png`),
    })
    await page.getByRole('button', { name: 'Save changes', exact: true }).click()
    await expect
      .poll(() => saved?.api_permissions?.toSorted())
      .toEqual(
        [
          'catalog_scan_scope_read',
          'data_quality_result_publish',
          'data_quality_check_create',
          'data_quality_scan_submit',
        ].toSorted(),
      )
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  })
}

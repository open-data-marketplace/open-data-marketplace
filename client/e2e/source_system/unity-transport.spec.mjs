import { test, expect } from '../fixtures/browser.mjs'
import { sourceScanHistoryFixture } from '../fixtures/sourceScanHistory.mjs'

for (const [width, theme] of [
  [1440, 'light'],
  [390, 'dark'],
]) {
  test(`Unity Catalog HTTP shows the transport warning at ${width} in ${theme}`, async ({
    page,
  }, info) => {
    // Use a saved synthetic connection so the test cannot contact a Unity workspace.
    const state = await sourceScanHistoryFixture(page)
    await page.route('**/api/source-systems/filter-options', (route) =>
      route.fulfill({
        json: {
          source_types: [{ code: 'unity_catalog', name: 'Unity Catalog' }],
          connector_configurations: [state.source.connector_configuration],
          environments: [],
          data_domains: [],
        },
      }),
    )
    await page.route('**/api/source-systems/management-options', (route) =>
      route.fulfill({
        json: { can_create: true, allow_no_application_domain: true, application_domains: [] },
      }),
    )
    await page.route('**/api/source-systems/42/connection', (route) =>
      route.fulfill({
        json: {
          id: 1,
          source_system_id: 42,
          connector_type: 'unity_catalog',
          host: 'localhost',
          port: 8081,
          username: '',
          database_name: null,
          credentials_configured: true,
          is_enabled: true,
          credential_version: 1,
          connection_options_json: { protocol: 'https', authentication: 'bearer' },
        },
      }),
    )
    await page.setViewportSize({ width, height: 900 })
    await page.emulateMedia({ colorScheme: theme })
    await page.goto('/#admin/technical-metadata/source-systems/42/edit')
    await page.getByRole('button', { name: 'Next', exact: true }).click()
    const protocol = page.locator('#source-option-protocol')
    const advanced = page.getByText('Advanced options (optional)', { exact: true })
    if (!(await protocol.isVisible()) && (await advanced.isVisible())) await advanced.click()
    await protocol.click({ timeout: 5000 })
    await page.getByRole('option', { name: 'HTTP (local development)' }).click()
    await expect(page.getByText('Bearer tokens require HTTPS.', { exact: false })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Test connection', exact: true })).toBeDisabled()
    expect(state.tested).toBe(0)
    await page.screenshot({ path: info.outputPath('unity-http-bearer.png'), fullPage: true })

    await page.locator('#source-authentication').click()
    await page.getByRole('option', { name: 'None (local server)' }).click()
    await expect(
      page.getByText('HTTP does not encrypt metadata in transit.', { exact: false }),
    ).toBeVisible()
    await expect(page.getByRole('button', { name: 'Test connection', exact: true })).toBeEnabled()
    await page.screenshot({ path: info.outputPath('unity-http-anonymous.png'), fullPage: true })
  })
}

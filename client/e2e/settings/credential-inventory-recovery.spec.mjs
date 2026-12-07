import { mkdir } from 'node:fs/promises'
import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'

const timestamp = '2026-11-10T12:00:00'
const previous = {
  id: 9,
  token_prefix: 'fixture_previous',
  created_by_id: 7,
  expires_at: null,
  revoked_at: null,
  created_at: timestamp,
  updated_at: timestamp,
}
const replacement = { ...previous, id: 10, token_prefix: 'fixture_replacement' }
const revoked = { ...previous, revoked_at: timestamp }
const application = {
  id: 41,
  name: 'Fixture application',
  description: 'Isolated credential registry',
  domain_id: 2,
  enabled: true,
  scan_permissions: [],
  access: 'data_product_publication',
  created_at: timestamp,
  updated_at: timestamp,
}
const agent = {
  agent_id: 4,
  name: 'Fixture agent',
  description: 'Isolated credential registry',
  domain_id: 2,
  domain_role: 'reader',
  enabled: true,
  permissions: [],
}

for (const scenario of ['application issuance', 'application rotation', 'agent rotation']) {
  for (const theme of ['light', 'dark']) {
    test(`${scenario} stays successful when inventory refresh fails in ${theme}`, async ({
      page,
    }) => {
      // Keep administrator operations entirely inside the browser fixture.
      const isAgent = scenario === 'agent rotation'
      const rotates = scenario.endsWith('rotation')
      const inventory = isAgent
        ? '/api/admin/external-agent-tokens'
        : '/api/admin/external-applications'
      const mutation = isAgent
        ? `${inventory}/9/rotate`
        : `${inventory}/41/tokens${rotates ? '/9/rotate' : ''}`
      const audit = []
      let reads = 0
      let releaseRefresh
      const pendingRefresh = new Promise((resolve) => (releaseRefresh = resolve))
      await page.setViewportSize(
        theme === 'light' ? { width: 1440, height: 900 } : { width: 390, height: 844 },
      )
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      await page.route('**/api/**', async (route) => {
        const request = route.request()
        const path = new URL(request.url()).pathname
        const method = request.method()
        if (path === '/api/auth/session')
          return route.fulfill({
            json: {
              id: 7,
              username: 'fixture_admin',
              firstname: 'Fixture',
              lastname: 'Admin',
              role: 'admin',
              roles_and_responsibilities: [],
            },
          })
        if (path === '/api/domains')
          return route.fulfill({ json: [{ id: 2, name: 'Fixture domain' }] })
        if (path === inventory && method === 'GET') {
          audit.push(method)
          reads++
          if (reads === 2) {
            await pendingRefresh
            return route.fulfill({ status: 503, json: { detail: 'Fixture inventory unavailable' } })
          }
          const tokens =
            reads === 1
              ? rotates
                ? [previous]
                : []
              : rotates
                ? [replacement, revoked]
                : [replacement]
          return route.fulfill({
            json: isAgent
              ? tokens.map((token) => ({ ...agent, ...token }))
              : [{ ...application, tokens }],
          })
        }
        if (path === mutation && method === 'POST') {
          audit.push(method)
          return route.fulfill({
            status: 201,
            json: {
              ...(isAgent ? agent : {}),
              ...replacement,
              token: 'synthetic-single-use-credential',
            },
          })
        }
        return route.fulfill({ json: [] })
      })
      await privateAccessMode(page)
      await page.goto('/#discover')
      await page.locator('summary[aria-label="fixture_admin\'s profile"]').click()
      await page.getByRole('link', { name: 'Settings', exact: true }).click()
      const settings = page.getByRole('dialog', { name: 'Settings' })
      await settings
        .getByRole('complementary', { name: 'Settings navigation' })
        .getByRole('button', { name: isAgent ? 'External agents' : 'External apps', exact: true })
        .click()

      // Confirm the write, then check the visible result before the follow-up read completes.
      const confirmation = rotates
        ? settings.getByRole('button', {
            name: isAgent ? 'Confirm rotation' : 'Confirm rotate',
            exact: true,
          })
        : settings.locator('.settings-expiry-editor')
      if (rotates) {
        await settings.getByRole('button', { name: 'Rotate token', exact: true }).click()
        await confirmation.click()
      } else {
        await settings.getByRole('button', { name: 'Generate token', exact: true }).click()
        await confirmation.getByLabel('Token lifetime').selectOption('permanent')
        await confirmation.getByRole('button', { name: 'Generate token', exact: true }).click()
      }
      try {
        const secret = settings.getByRole('region', { name: 'Your token is ready' })
        const success = settings
          .getByRole('status')
          .filter({ hasText: rotates ? 'Token rotated.' : 'Token generated.' })
        await expect(success).toBeVisible()
        await expect(secret).toBeFocused()
        await expect(confirmation).toHaveCount(0)
        await expect(settings.getByText('fixture_replacement…', { exact: true })).toBeVisible()
        releaseRefresh()

        // A failed read leaves the success, replacement metadata and one-time secret usable.
        const warning = settings
          .getByRole('alert')
          .filter({ hasText: 'inventory could not be refreshed.' })
        await expect(warning).toBeVisible()
        await expect(success).toBeVisible()
        await expect(secret.getByRole('button', { name: 'Copy token' })).toBeEnabled()
        const output = process.env.E2E_ARTIFACT_DIR
        if (output) {
          await mkdir(output, { recursive: true })
          await warning.scrollIntoViewIfNeeded()
          await page.screenshot({ path: `${output}/${scenario.replaceAll(' ', '-')}-${theme}.png` })
        }
        const retry = settings.getByRole('button', { name: 'Retry inventory refresh' })
        await retry.focus()
        await retry.press('Enter')
        await expect(warning).toHaveCount(0)
        await expect(
          secret.getByText('synthetic-single-use-credential', { exact: true }),
        ).toBeVisible()
        await expect(confirmation).toHaveCount(0)
        expect(audit).toEqual(['GET', 'POST', 'GET', 'GET'])
      } finally {
        releaseRefresh()
      }
    })
  }
}

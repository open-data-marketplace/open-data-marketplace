import { spawnSync } from 'node:child_process'
import { mkdir } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { test, expect } from '@playwright/test'
import { continueSourceRegistration } from '../fixtures/source-settings.mjs'

// Live acceptance fixtures require an explicitly configured isolated MySQL database.
test.skip(
  process.env.MARKETPLACE_SOURCE_ACCEPTANCE !== '1',
  'Requires explicit disposable Source System acceptance environment',
)

// Browser API writes use the same CSRF proof as Marketplace's authenticated client.
test.use({ extraHTTPHeaders: { 'X-Marketplace-CSRF': '1' } })

const server = fileURLToPath(new URL('../../../server/', import.meta.url))
function fixtureCommand(args) {
  const result = spawnSync(
    `${server}.venv/bin/python`,
    ['-m', 'scripts.source_form_acceptance', ...args],
    {
      cwd: server,
      env: { ...process.env, ENV: 'test' },
      stdio: ['ignore', 'pipe', 'pipe', 'pipe'],
    },
  )
  if (result.status !== 0)
    throw new Error(
      'Local acceptance fixture operation failed; inspect the development database state.',
    )
  return args[0] === 'setup' ? JSON.parse(result.output[3].toString()) : undefined
}

test('create a source system using the live Marketplace MySQL connection', async ({ page }) => {
  const fixture = fixtureCommand(['setup'])
  let sourceId = 0
  const consoleErrors = []
  page.on('pageerror', () => consoleErrors.push('pageerror'))
  page.on('console', (message) => {
    if (message.type() === 'error') {
      // The existing app has no favicon; do not conflate that with UI/API failures.
      if (message.location().url.endsWith('/favicon.ico')) return
      let safe = message.text()
      for (const value of [...Object.values(fixture.connection), ...Object.values(fixture.login)]) {
        if (typeof value === 'string' && value) safe = safe.split(value).join('[redacted]')
      }
      consoleErrors.push(`${safe} (${message.location().url.split('?')[0]})`)
    }
  })
  try {
    const login = await page.request.post('/api/auth/login', { data: fixture.login })
    expect(login.ok()).toBeTruthy()
    await page.goto('/#admin/technical-metadata/source-systems')
    await page.getByRole('button', { name: 'New source system' }).first().click()
    await expect(page.getByRole('heading', { name: 'Add new source system' })).toBeVisible()
    await expect(page.locator('.entity-hero--bleed .domains-hero')).toHaveCount(1)
    await expect(page).toHaveURL(/#admin\/technical-metadata\/source-systems\/create$/)
    await expect(page.locator('[role="progressbar"], .stepper')).toHaveCount(0)
    await expect(page.locator('img[alt*="MySQL"]')).toHaveCount(0)
    await page.getByLabel('Name', { exact: false }).first().fill('Marketplace Database')
    await page.locator('#source-system-code').fill('marketplace_db')
    await page.locator('#source-system-type').click()
    await page.getByRole('option', { name: 'MySQL', exact: true }).click()
    await page.locator('#source-system-environment').click()
    await page.getByRole('option', { name: 'Development', exact: true }).click()
    await expect(page.locator('details.source-additional')).toHaveAttribute('open')
    await page
      .locator('#source-system-description')
      .fill('Marketplace application metadata repository')
    await continueSourceRegistration(page)
    // Never forward credentials through tool arguments, screenshots or traces.
    try {
      await page.locator('#source-connection-host').fill(fixture.connection.host)
      await page.locator('#source-connection-port').fill(String(fixture.connection.port))
      await page.locator('#source-connection-database').fill(fixture.connection.database)
      await page.locator('#source-connection-username').fill(fixture.connection.username)
      await page.locator('#source-connection-password').fill(fixture.connection.password)
    } catch {
      throw new Error('Unable to populate private connection fields')
    }
    await page.locator('#source-scan-interval').fill('1440')
    await expect(page.locator('#source-scan-scope')).toContainText('Selected database')
    await page.locator('#source-ssl-mode').click()
    await page.getByRole('option', { name: 'Require TLS', exact: true }).click()
    await page.locator('#source-option-verify_server_certificate').uncheck()
    const save = page.getByRole('button', { name: 'Create source system', exact: true })
    await expect(save).toBeDisabled()
    await page.getByRole('button', { name: 'Test connection', exact: true }).click()
    await expect(page.getByText('Connection successful', { exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Test connection', exact: true })).toBeEnabled()
    await expect(page.locator('#source-connection-password')).toHaveAttribute('type', 'password')
    await expect(save).toBeEnabled()

    const privateFields = page.locator(
      '#source-connection-host, #source-connection-database, #source-connection-username, #source-connection-password',
    )
    const artifactDir = process.env.E2E_ARTIFACT_DIR
    if (artifactDir) await mkdir(artifactDir, { recursive: true })
    async function screenshot(name) {
      await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }))
      if (artifactDir)
        await page.screenshot({
          path: `${artifactDir}/${name}.png`,
          fullPage: true,
          mask: [privateFields],
          animations: 'disabled',
        })
    }
    await screenshot('source-create-desktop')
    for (const width of [1024, 768, 390]) {
      await page.setViewportSize({ width, height: 1000 })
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      ).toBeTruthy()
      await screenshot(`source-create-${width}`)
    }
    await page.setViewportSize({ width: 1600, height: 1000 })
    await page.evaluate(() => (document.documentElement.dataset.theme = 'dark'))
    await screenshot('source-create-dark')
    await page.evaluate(() => (document.documentElement.dataset.theme = 'light'))
    // This listener captures only the non-secret Source system creation response.
    const creation = page.waitForResponse(
      (response) =>
        response.url().endsWith('/api/source-systems') && response.request().method() === 'POST',
    )
    await save.click()
    const created = await creation
    sourceId = (await created.json()).id
    await expect(page).toHaveURL(new RegExp(`source-systems/${sourceId}$`))
    await expect(
      page.getByRole('heading', { name: 'Marketplace Database', exact: true }),
    ).toBeVisible()
    await expect(page.getByRole('definition').filter({ hasText: 'Configured' })).toBeVisible()
    await expect(page.getByRole('definition').filter({ hasText: /^MySQL$/ })).toBeVisible()
    await expect(
      page.getByRole('button', { name: 'Scan metadata', exact: true }).first(),
    ).toBeEnabled()
    expect(
      (await page.locator('body').innerText()).includes(fixture.connection.password),
    ).toBeFalsy()
    await expect(page.locator('input[type="password"]')).toHaveCount(0)
    await page
      .getByRole('navigation', { name: 'Breadcrumb' })
      .getByRole('link', { name: 'Source systems', exact: true })
      .click()
    await expect(
      page.getByRole('link', { name: 'Marketplace Database', exact: true }),
    ).toBeVisible()
    expect(consoleErrors).toEqual([])
  } finally {
    // Remove isolated records even if a timeout has already disposed the browser page.
    try {
      if (!page.isClosed()) {
        await page.goto('about:blank')
        await page.request.post('/api/auth/logout')
        await page.close()
      }
    } finally {
      fixtureCommand(['cleanup', String(fixture.actor_id), String(sourceId)])
      fixture.connection.password = ''
      fixture.login.password = ''
    }
  }
})

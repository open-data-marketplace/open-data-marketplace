import { spawn, spawnSync } from 'node:child_process'
import { mkdir } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { test, expect } from '@playwright/test'

// Live acceptance fixtures require an explicitly configured isolated MySQL database.
test.skip(
  process.env.MARKETPLACE_SOURCE_ACCEPTANCE !== '1',
  'Requires explicit disposable Source System acceptance environment',
)

// Acceptance requests share the browser's signed-in session and CSRF protection.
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
      'Local detail fixture operation failed; inspect the development database state.',
    )
  return args[0] === 'setup' ? JSON.parse(result.output[3].toString()) : undefined
}
function worker(args) {
  const process = spawn(
    `${server}.venv/bin/python`,
    ['-m', 'scripts.source_form_acceptance', 'scan-detail', ...args],
    {
      cwd: server,
      env: { ...globalThis.process.env, ENV: 'test' },
      stdio: 'ignore',
    },
  )
  return new Promise((resolve, reject) => {
    process.once('error', () => reject(new Error('Unable to start local acceptance worker')))
    process.once('exit', (code) =>
      code === 0 ? resolve() : reject(new Error('Local acceptance worker failed')),
    )
  })
}
test('browse actual scanned Source system metadata and history', async ({ page }) => {
  test.setTimeout(150000)
  const fixture = fixtureCommand(['setup'])
  let sourceId = 0
  let workerResult
  const errors = []
  page.on('pageerror', () => errors.push('Application runtime error'))
  page.on('console', (message) => {
    if (message.type() === 'error' && !message.location().url.endsWith('/favicon.ico'))
      errors.push('Application console error')
  })
  try {
    expect((await page.request.post('/api/auth/login', { data: fixture.login })).ok()).toBeTruthy()
    const actor = await (await page.request.get('/api/auth/me')).json()
    expect(
      (
        await page.request.put(`/api/users/${fixture.actor_id}`, {
          data: {
            username: actor.username,
            email: actor.email,
            firstname: 'Alex',
            lastname: 'Owner',
          },
        })
      ).ok(),
    ).toBeTruthy()
    const created = await page.request.post('/api/source-systems', {
      data: {
        name: `Marketplace ${fixture.actor_id}`,
        code: `browser_detail_${fixture.actor_id}`,
        source_type: 'mysql',
        environment: 'Development',
        description: 'Local Marketplace technical metadata.',
        application_owner_id: fixture.actor_id,
      },
    })
    expect(created.status()).toBe(201)
    const source = await created.json()
    sourceId = source.id
    const base = `/api/source-systems/${sourceId}`
    const configured = await page.request.put(`${base}/connection`, {
      data: {
        connector_type: 'mysql',
        host: fixture.connection.host,
        port: fixture.connection.port,
        database_name: fixture.connection.database,
        username: fixture.connection.username,
        password: fixture.connection.password,
        ssl_mode: 'required',
        connection_options_json: { verify_server_certificate: false },
        is_enabled: true,
      },
    })
    expect(configured.ok()).toBeTruthy()
    expect(
      (
        await page.request.put(`${base}/schedule`, {
          data: { interval_minutes: 1440, is_enabled: true, timezone: 'UTC' },
        })
      ).ok(),
    ).toBeTruthy()
    await page.goto(`/#admin/technical-metadata/source-systems/${sourceId}`)
    await expect(page.getByRole('heading', { name: source.name, exact: true })).toBeVisible()
    const users = await (
      await page.request.get(`/api/users/identities?ids=${fixture.actor_id}`)
    ).json()
    const owner = users.find((user) => user.id === fixture.actor_id)
    const ownerName = [owner.firstname, owner.lastname].filter(Boolean).join(' ') || owner.username
    await expect(
      page.locator('.source-info-card dt').filter({ hasText: /^Application owner$/ }),
    ).toBeVisible()
    await expect(
      page
        .locator('.source-info-card dt')
        .filter({ hasText: /^Application owner$/ })
        .locator('+ dd'),
    ).toHaveText(ownerName)
    await expect(page.getByRole('heading', { name: 'No metadata discovered yet' })).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Scan metadata', exact: true })).toHaveCount(1)
    const testResponse = page.waitForResponse(
      (response) =>
        response.url().endsWith(`${base}/connection/test`) &&
        response.request().method() === 'POST',
    )
    await page.getByRole('button', { name: 'Test connection', exact: true }).click()
    expect((await testResponse).status()).toBe(200)
    await expect(
      page.getByRole('status').filter({ hasText: 'Connection successful' }),
    ).toBeVisible()
    const accepted = page.waitForResponse(
      (response) =>
        response.url().endsWith(`${base}/sync`) && response.request().method() === 'POST',
    )
    await page.getByRole('button', { name: 'Scan metadata', exact: true }).click()
    const run = await (await accepted).json()
    await expect(page.getByRole('button', { name: /Scan queued|Scan running/ })).toBeDisabled()
    workerResult = worker([String(fixture.actor_id), String(sourceId), String(run.id)])
    await workerResult
    await expect(
      page.getByRole('status').filter({ hasText: 'Metadata scan completed successfully' }),
    ).toBeVisible({ timeout: 90000 })
    await page.getByRole('button', { name: 'Dismiss notification' }).click()
    const summary = await (await page.request.get(base)).json()
    expect(summary.asset_counts.database).toBeGreaterThan(0)
    expect(summary.asset_counts.table).toBeGreaterThan(8)
    const databases = await (
      await page.request.get(`${base}/assets?asset_type_codes=database`)
    ).json()
    const database = databases.items.find((item) => item.name === fixture.connection.database)
    expect(Boolean(database)).toBeTruthy()
    await page.getByRole('button', { name: database.name, exact: true }).click()
    await expect(page.getByRole('region', { name: 'Selected database' })).toBeVisible()
    await expect(
      page
        .getByRole('region', { name: 'tables metadata' })
        .getByRole('button', { name: 'asset', exact: true }),
    ).toBeVisible()
    await expect(
      page.getByText(
        new RegExp(
          `Showing 1–8 of ${database.descendant_counts.table + database.descendant_counts.view} tables`,
        ),
      ),
    ).toBeVisible()
    const body = await page.locator('body').innerText()
    expect(body.includes(fixture.connection.password)).toBeFalsy()
    expect(body.includes('encrypted_password')).toBeFalsy()
    const dimensions = await page.locator('.source-overview-grid').evaluate((element) => {
      const left = element.children[0].getBoundingClientRect()
      const right = element.children[1].getBoundingClientRect()
      return { width: left.width, aligned: Math.abs(left.top - right.top) < 2 }
    })
    expect(dimensions.width).toBe(380)
    expect(dimensions.aligned).toBeTruthy()
    async function verifyControlContrast() {
      // Both navigation and source-management actions must remain readable in each theme.
      const controls = page.locator('.source-tabs a, .source-detail-page .button:not(:disabled)')
      for (const control of await controls.all()) {
        const isTab = await control.evaluate((element) => element.matches('.source-tabs a'))
        for (const hovered of isTab ? [true] : [false, true]) {
          if (hovered) await control.hover()
          else await page.mouse.move(0, 0)
          const colors = await control.evaluate((element) => {
            const probe = document.createElement('span')
            probe.style.backgroundColor = 'var(--bg-subtle)'
            element.append(probe)
            const expected = getComputedStyle(probe).backgroundColor
            probe.remove()
            const style = getComputedStyle(element)
            function luminance(color) {
              const channels = color
                .match(/[\d.]+/g)
                .slice(0, 3)
                .map((value) => {
                  const channel = Number(value) / 255
                  return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4
                })
              return channels[0] * 0.2126 + channels[1] * 0.7152 + channels[2] * 0.0722
            }
            const foreground = luminance(style.color)
            const background = luminance(style.backgroundColor)
            return {
              actual: style.backgroundColor,
              expected,
              contrast:
                (Math.max(foreground, background) + 0.05) /
                (Math.min(foreground, background) + 0.05),
            }
          })
          if (isTab) expect(colors.actual).toBe(colors.expected)
          expect(colors.contrast).toBeGreaterThanOrEqual(4.5)
        }
      }
      await page.mouse.move(0, 0)
    }
    await verifyControlContrast()
    const dir = process.env.E2E_ARTIFACT_DIR
    if (dir) await mkdir(dir, { recursive: true })
    async function screenshot(name) {
      await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }))
      if (dir)
        await page.screenshot({
          path: `${dir}/${name}.png`,
          fullPage: true,
          animations: 'disabled',
        })
    }
    await screenshot('source-detail-desktop')
    for (const width of [1024, 768, 390]) {
      await page.setViewportSize({ width, height: 1000 })
      const layout = await page.evaluate(() => ({
        width: innerWidth,
        scrollWidth: document.documentElement.scrollWidth,
        overflow: [...document.querySelectorAll('*')]
          .filter(
            (element) =>
              element.getBoundingClientRect().right > innerWidth &&
              !element.closest('.marketplace-table-scroll, .source-tabs, .app-breadcrumb'),
          )
          .slice(0, 15)
          .map((element) => ({
            tag: element.tagName,
            class: element.className?.baseVal ?? element.className,
            width: element.clientWidth,
            scroll: element.scrollWidth,
            right: element.getBoundingClientRect().right,
            overflow: getComputedStyle(element).overflowX,
          })),
      }))
      await screenshot(`source-detail-${width}`)
      expect(layout.scrollWidth, JSON.stringify(layout)).toBeLessThanOrEqual(layout.width)
    }
    await page.setViewportSize({ width: 1600, height: 1000 })
    await page.evaluate(() => (document.documentElement.dataset.theme = 'dark'))
    await verifyControlContrast()
    await screenshot('source-detail-dark')
    await page.evaluate(() => (document.documentElement.dataset.theme = 'light'))
    await page
      .getByRole('navigation', { name: 'Source system sections' })
      .getByRole('link', { name: 'Scan history' })
      .click()
    await expect(page.getByRole('region', { name: 'Scan history', exact: true })).toContainText(
      'succeeded',
    )
    for (const label of ['Tables', 'Columns', 'Relationships', 'Settings']) {
      await page
        .getByRole('navigation', { name: 'Source system sections' })
        .getByRole('button', { name: new RegExp(`^${label}`) })
        .click()
      await expect(
        page.getByRole('heading', {
          name: label === 'Tables' ? 'Tables and views' : label,
          exact: true,
        }),
      ).toBeVisible()
    }
    await expect(page.getByRole('definition').filter({ hasText: /^Configured$/ })).toBeVisible()
    await page.goBack()
    await expect(page.getByRole('heading', { name: 'Relationships', exact: true })).toBeVisible()
    expect(errors).toEqual([])
  } finally {
    if (workerResult) await Promise.allSettled([workerResult])
    await page.goto('about:blank')
    await page.close()
    await page.request.post('/api/auth/logout')
    fixtureCommand(['cleanup-detail', String(fixture.actor_id), String(sourceId)])
    fixture.connection.password = ''
    fixture.login.password = ''
  }
})

import { mkdir } from 'node:fs/promises'
import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'
import profiles from '../../src/testFixtures/connectorProfiles.json' with { type: 'json' }
import allProfiles from '../../src/testFixtures/allConnectorProfiles.json' with { type: 'json' }

const evidence = process.env.E2E_ARTIFACT_DIR ?? '../test-results/unity-connection/guided'
const connectorEvidence =
  process.env.E2E_ARTIFACT_DIR ?? '../test-results/unity-connection/connectors'

async function fixture(page, editing = false, connectorProfiles = profiles) {
  const state = {
    writes: [],
    failTest: false,
    failCreate: false,
    testCalls: 0,
    hostChecks: [],
    registeredHost: null,
    lineageSupported: true,
    testGate: null,
    testEvidence: null,
    sampleCatalog: null,
  }
  state.deferTest = () => {
    state.testGate = new Promise((resolve) => {
      state.releaseTest = () => {
        state.testGate = null
        resolve()
      }
    })
  }
  const source = {
    id: 42,
    code: 'customer_analytics',
    name: 'Customer Analytics',
    source_type: 'mysql',
    description: null,
    environment: 'Development',
    external_url: null,
    application_owner_id: null,
    data_domain_id: null,
    application_domain_id: null,
    is_active: true,
    asset_count: editing ? 12 : 0,
    created_at: '2026-11-13T10:00:00Z',
    updated_at: '2026-11-13T10:00:00Z',
    connection_configured: true,
    connection_health: 'succeeded',
    asset_counts: {},
    latest_sync_run: null,
  }
  await page.route('**/api/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    const json = (body) => route.fulfill({ json: body })
    if (path === '/api/auth/session')
      return json({
        id: 1,
        username: 'controlled.admin',
        role: 'admin',
        firstname: 'UI',
        lastname: 'Administrator',
        roles_and_responsibilities: [],
      })
    if (path.includes('/authorization/capabilities'))
      return json({ edit: true, create: true, manage: true, scan: true })
    if (path === '/api/source-systems/filter-options')
      return json({
        source_types: [],
        connector_configurations: connectorProfiles,
        environments: [],
      })
    if (path === '/api/source-systems/management-options')
      return json({
        can_create: true,
        allow_no_application_domain: true,
        application_domains: [{ id: 9, name: 'Policy Administration' }],
      })
    if (path === '/api/users/search')
      return json({
        items: [{ id: 7, display_name: 'Alex Owner', email: 'owner@example.test' }],
        total: 1,
      })
    if (path === '/api/users/identities')
      return json([{ id: 7, username: 'owner', firstname: 'Alex', lastname: 'Owner' }])
    if (path === '/api/source-systems/code-availability')
      return json({ code: url.searchParams.get('code'), available: true })
    if (path === '/api/domains') return json([{ id: 8, name: 'Customer' }])
    if (path.includes('/lineage-capabilities/'))
      return json({
        supported: state.lineageSupported,
        fixture_available: false,
        reason: state.lineageSupported ? 'Native metadata lineage' : 'Native lineage unavailable',
      })
    if (path.endsWith('/lineage-settings'))
      return json({
        import_lineage: false,
        provider: 'native',
        fixture: null,
        capability: { supported: state.lineageSupported, reason: 'Native metadata lineage' },
      })
    if (
      path === '/api/source-systems/connection/test' ||
      /\/connection\/test(?:-draft)?$/.test(path)
    ) {
      state.testCalls++
      state.sampleCatalog = url.searchParams.get('catalog')
      if (state.testGate) await state.testGate
      return json({
        success: !state.failTest,
        error_code: state.failTest ? 'connection_unavailable' : null,
        checked_at: '2026-11-13T10:00:00Z',
        latency_ms: 10,
        ...state.testEvidence,
      })
    }
    if (path === '/api/source-systems/host-check') {
      const { host } = request.postDataJSON()
      state.hostChecks.push(host)
      return json({ already_registered: host === state.registeredHost })
    }
    if (['POST', 'PUT', 'PATCH'].includes(request.method())) {
      state.writes.push({ path, data: request.postDataJSON() })
      if (path === '/api/source-systems') {
        if (state.failCreate)
          return route.fulfill({ status: 409, json: { detail: 'Source name already exists' } })
        Object.assign(source, request.postDataJSON())
        return json(source)
      }
      if (path.endsWith('/setup')) {
        Object.assign(source, request.postDataJSON().source)
        return json(source)
      }
      if (path.endsWith('/scan-policies'))
        return json({ id: 2, revision: 1, status: 'draft', ...request.postDataJSON() })
      return json({})
    }
    if (path === '/api/source-systems/42')
      return json({
        ...source,
        connector_configuration: connectorProfiles.find(
          (profile) => profile.code === source.source_type,
        ),
      })
    if (path === '/api/source-systems') return json({ items: [source], total: 1 })
    // The detail page loads scan statistics independently from the saved source configuration.
    if (path.endsWith('/relationship-count') && source.source_type === 'manual')
      return json({ count: 0, status: 'available' })
    if (path.endsWith('/overview'))
      return json({
        days: Number(url.searchParams.get('days')),
        period_started_at: '2026-10-14T10:00:00Z',
        as_of: '2026-11-13T10:00:00Z',
        scans_total: 0,
        scans_succeeded: 0,
        scans_partial: 0,
        assets_created: 0,
        chart_scans: [],
        recent_scans: [],
        latest_completed_scan: null,
        last_successful_scan: null,
      })
    if (path.endsWith('/sync-runs')) return json({ items: [], total: 0 })
    if (editing && path.endsWith('/connection'))
      return json({
        id: 4,
        source_system_id: 42,
        connector_type: 'mysql',
        host: 'metadata.example.test',
        port: 3306,
        database_name: 'analytics',
        username: 'metadata_reader',
        credentials_configured: true,
        ssl_mode: 'verify_identity',
        connection_options_json: {},
        is_enabled: true,
        credential_version: 3,
        last_connection_test_at: '2026-11-13T10:00:00Z',
        last_connection_test_status: 'succeeded',
        last_connection_test_message: null,
        created_at: '2026-11-13T10:00:00Z',
        updated_at: '2026-11-13T10:00:00Z',
      })
    if (editing && path.endsWith('/schedule'))
      return json({
        id: 2,
        source_system_id: 42,
        is_enabled: true,
        interval_minutes: 60,
        timezone: 'UTC',
        cron_expression: null,
        next_run_at: '2026-11-13T11:00:00Z',
        last_enqueued_at: '2026-11-13T10:00:00Z',
        created_at: '2026-11-13T10:00:00Z',
        updated_at: '2026-11-13T10:00:00Z',
      })
    if (path.endsWith('/connection') || path.endsWith('/schedule'))
      return route.fulfill({ status: 404, json: {} })
    return json([])
  })
  await privateAccessMode(page)
  return state
}

for (const profile of allProfiles)
  for (const [width, height, theme] of [
    [1440, 1000, 'light'],
    [390, 844, 'dark'],
  ]) {
    test(`connector-specific connection ${profile.code} ${width} ${theme}`, async ({ page }) => {
      await mkdir(connectorEvidence, { recursive: true })
      await page.setViewportSize({ width, height })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      const state = await fixture(page, false, allProfiles)
      state.lineageSupported = ['mysql', 'postgresql', 'unity_catalog'].includes(profile.code)
      const captureState = async (name) => {
        if (profile.code === 'postgresql') {
          await page.evaluate(() => window.scrollTo(0, 0))
          await page.screenshot({
            path: `${connectorEvidence}/postgresql-${width}-${theme}-${name}.png`,
            fullPage: true,
            animations: 'disabled',
          })
        }
      }
      await page.goto('/#admin/technical-metadata/source-systems/create')
      await general(page, profile.name)
      await page.getByRole('button', { name: 'Next', exact: true }).click()
      await expect(
        page.getByRole('heading', { name: `${profile.name} connection`, exact: true }),
      ).toBeVisible()
      await expect(page.locator('#connector-sidebar-title')).toHaveText(profile.name)
      await expect(page.locator('.page-header__description')).toContainText(
        `Configure the connection details for ${profile.name}.`,
      )
      // Provider names identify connectors while the shared glyph remains decorative.
      const icon = page.locator('.connector-heading svg.connector-icon')
      await expect(icon).toBeVisible()
      await expect(icon).toHaveAttribute('aria-hidden', 'true')
      await expect(page.locator('.source-test')).toContainText('Not tested yet')
      await expect(page.locator('#source-connection-port')).toHaveValue(
        String(profile.default_port),
      )
      await expect(
        page.getByRole('navigation', { name: 'Metadata Configuration sections' }),
      ).toHaveCount(0)
      const consolidated = profile.code === 'unity_catalog'
      const advanced = page.locator(
        consolidated ? '.unity-options > details' : '.connector-advanced',
      )
      await expect(advanced).not.toHaveAttribute('open')
      await captureState('empty')
      await page.locator('#source-connection-host').fill('metadata.example.test')
      if (profile.flow === 'database')
        await page
          .locator('#source-connection-database')
          .fill(profile.code === 'oracle' ? 'FREEPDB1' : 'analytics')
      else await expect(page.locator('#source-connection-database')).toHaveCount(0)
      if (profile.credential_kind !== 'token')
        await page.locator('#source-connection-username').fill('metadata_reader')
      else await expect(page.locator('#source-connection-username')).toHaveCount(0)
      await page.locator('#source-connection-password').fill('synthetic-only-credential')
      await page
        .getByRole('button', {
          name: profile.credential_kind === 'token' ? 'Show token' : 'Show password',
          exact: true,
        })
        .click()
      await expect(page.locator('#source-connection-password')).toHaveAttribute('type', 'text')
      await page
        .getByRole('button', {
          name: profile.credential_kind === 'token' ? 'Hide token' : 'Hide password',
          exact: true,
        })
        .click()
      await advanced.locator(':scope > summary').click()
      for (const field of profile.option_fields)
        await expect(page.locator(`#source-option-${field.key}`)).toBeVisible()
      if (profile.ssl_modes.length) await expect(page.locator('#source-ssl-mode')).toBeVisible()
      else await expect(page.locator('#source-ssl-mode')).toHaveCount(0)
      const option =
        profile.option_fields.find((field) => field.kind === 'number') ??
        profile.option_fields.find((field) => field.key === 'include_view_definitions')
      if (option.kind === 'number')
        await page.locator(`#source-option-${option.key}`).fill(String(option.default + 1))
      else await page.locator(`#source-option-${option.key}`).check()
      await captureState('advanced')
      if (!consolidated) {
        await advanced.locator(':scope > summary').click()
        await advanced.locator(':scope > summary').click()
      }
      if (option.kind === 'number')
        await expect(page.locator(`#source-option-${option.key}`)).toHaveValue(
          String(option.default + 1),
        )
      else await expect(page.locator(`#source-option-${option.key}`)).toBeChecked()
      if (!consolidated) await advanced.locator(':scope > summary').click()
      if (profile.dataset_type === 'collection') {
        await expect(page.locator('#source-option-auth_source')).toBeVisible()
        await expect(page.locator('.connector-sidebar')).toContainText(
          'Collection and field metadata',
        )
        await expect(page.locator('#source-option-schemas')).toHaveCount(0)
      }
      const testConnection = page.locator('.source-test button')
      state.failTest = true
      state.deferTest()
      if (consolidated) {
        await page.getByLabel('Catalog to sample (optional)').focus()
        await page.keyboard.press('Tab')
      } else {
        await page.locator('#source-connection-host').focus()
        await page.keyboard.press('Shift+Tab')
      }
      await expect(testConnection).toBeFocused()
      expect(
        await testConnection.evaluate((button) => {
          const style = getComputedStyle(button)
          return style.outlineStyle !== 'none' && parseFloat(style.outlineWidth) > 0
        }),
      ).toBe(true)
      await captureState('focus')
      await page.keyboard.press('Enter')
      await expect(testConnection).toBeDisabled()
      await expect(page.locator('.source-test-result')).toContainText('Testing connection...')
      await captureState('loading')
      await testConnection.evaluate((button) => button.click())
      expect(state.testCalls).toBe(1)
      state.releaseTest()
      await expect(page.locator('.source-test-result')).toContainText('Connection failed')
      await expect(page.locator('#source-connection-password')).toHaveValue(
        'synthetic-only-credential',
      )
      await expect(page.locator('.save-button')).toBeDisabled()
      if (width < 700) {
        const status = await page.locator('.source-test-result').boundingBox()
        const container = await page.locator('.source-test').boundingBox()
        if (!consolidated) expect(Math.abs(status.width - container.width)).toBeLessThan(2)
        else expect(status.width).toBeLessThanOrEqual(container.width)
      }
      await captureState('error')
      state.failTest = false
      await testConnection.click()
      await expect(page.locator('.source-test-result')).toContainText('Connection successful')
      await expect(page.locator('.save-button')).toBeEnabled()
      await expect(page.locator('.save-button')).toHaveCSS('opacity', '1')
      await page.evaluate(() => window.scrollTo(0, 0))
      await page.screenshot({
        path: `${connectorEvidence}/${profile.code}-${width}-${theme}.png`,
        fullPage: true,
        animations: 'disabled',
      })
      const columns = await page.locator('.source-form--connection').evaluate((form) => {
        const main = form.querySelector('.source-form-main').getBoundingClientRect()
        const sidebar = form.querySelector('.connector-sidebar').getBoundingClientRect()
        return {
          beside: sidebar.left > main.right,
          below: sidebar.top > main.bottom,
          pageFits: document.documentElement.scrollWidth <= innerWidth,
        }
      })
      expect(columns.pageFits).toBe(true)
      expect(width > 1000 ? columns.beside : columns.below).toBe(true)
      await page.getByRole('button', { name: 'Back', exact: true }).click()
      await expect(
        page.getByRole('heading', { name: "Let's start with the basics", exact: true }),
      ).toBeVisible()
      await page.getByRole('button', { name: 'Next', exact: true }).click()
      await expect(page.locator('#source-connection-host')).toHaveValue('metadata.example.test')
      await expect(page.locator('#source-connection-password')).toHaveValue(
        'synthetic-only-credential',
      )
      await expect(page.locator('.source-test-result')).toContainText('Connection successful')
      expect(state.writes).toEqual([])
      await page.getByRole('button', { name: 'Create source system', exact: true }).click()
      await expect(page).toHaveURL(/source-systems\/42$/)
      const source = state.writes.find((write) => write.path === '/api/source-systems').data
      const connection = state.writes.find((write) => write.path.endsWith('/connection')).data
      expect(source.source_type).toBe(profile.code)
      expect(connection.connector_type).toBe(profile.code)
      expect(connection.port).toBe(profile.default_port)
      expect(connection.password).toBe('synthetic-only-credential')
      expect(connection.connection_options_json[option.key]).toBe(
        option.kind === 'number' ? option.default + 1 : true,
      )
      for (const field of profile.option_fields)
        expect(connection.connection_options_json).toHaveProperty(field.key)
      if (profile.credential_kind === 'token') expect(connection).not.toHaveProperty('username')
    })
  }

test('switching PostgreSQL to MongoDB clears incompatible connection settings', async ({
  page,
}) => {
  const state = await fixture(page, false, allProfiles)
  await page.goto('/#admin/technical-metadata/source-systems/create')
  await general(page, 'PostgreSQL')
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  await page.locator('#source-connection-host').fill('old-postgres.example.test')
  await page.locator('#source-connection-password').fill('old-synthetic-credential')
  await page.locator('.connector-advanced summary').click()
  await page.locator('#source-option-schemas').fill('LegacySchema')
  await page.getByRole('button', { name: 'Back', exact: true }).click()
  await page.locator('#source-system-type').click()
  await page.getByRole('option', { name: 'MongoDB', exact: true }).click()
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  await expect(page.locator('#connector-sidebar-title')).toHaveText('MongoDB')
  await expect(page.locator('#source-connection-host')).toHaveValue('')
  await expect(page.locator('#source-connection-password')).toHaveValue('')
  await expect(page.locator('#source-connection-port')).toHaveValue('27017')
  await expect(page.locator('#source-option-schemas')).toHaveCount(0)
  await expect(page.locator('#source-ssl-mode')).toHaveCount(0)
  await expect(page.locator('#source-option-auth_source')).toBeVisible()
  await expect(page.locator('.source-test-result')).toContainText('Not tested yet')
  expect(state.writes).toEqual([])
})

for (const [width, height] of [
  [1440, 900],
  [768, 1024],
  [390, 844],
])
  for (const theme of ['light', 'dark']) {
    test(`saved source editor URL, prefill and state ${width} ${theme}`, async ({ page }) => {
      await mkdir(evidence, { recursive: true })
      await page.setViewportSize({ width, height })
      await page.addInitScript(
        (appearance) => localStorage.setItem('marketplace-appearance', appearance),
        theme,
      )
      const state = await fixture(page, true)
      await page.goto('/#admin/technical-metadata/source-systems')
      await page.getByRole('button', { name: 'Edit Customer Analytics', exact: true }).click()
      await expect(page).toHaveURL(/source-systems\/42\/edit$/)
      await expect(
        page.getByRole('heading', { name: 'Edit Customer Analytics', exact: true }),
      ).toBeVisible()
      await expect(
        page.locator(
          '.technical-metadata-tabs, .source-tabs, .metadata-editor__header, .scan-steps',
        ),
      ).toHaveCount(0)
      await expect(
        page.getByRole('heading', { name: 'Review the basics', exact: true }),
      ).toBeVisible()
      await expect(page.locator('#source-system-name')).toHaveValue('Customer Analytics')
      await expect(page.getByRole('checkbox', { name: 'Active', exact: true })).toHaveCount(0)
      await expect(page.locator('#source-system-code')).toBeDisabled()
      // Name and stable code share a control row; uniqueness guidance belongs below the code.
      const nameBox = await page.locator('#source-system-name').boundingBox()
      const codeBox = await page.locator('#source-system-code').boundingBox()
      const hintBox = await page.locator('#source-system-code-unique').boundingBox()
      expect(hintBox.y).toBeGreaterThanOrEqual(codeBox.y + codeBox.height)
      if (width > 700) {
        expect(Math.abs(nameBox.y - codeBox.y)).toBeLessThan(1)
        expect(Math.abs(nameBox.height - codeBox.height)).toBeLessThan(1)
      }

      await expect(page.locator('#source-system-type')).toBeDisabled()
      await expect(page.locator('#source-system-environment')).toContainText('Development')
      await expect(page.getByRole('button', { name: 'Next', exact: true })).toBeEnabled()
      const gap = await page.locator('.source-form').evaluate((form) => {
        const main = form.querySelector('.source-form-main').getBoundingClientRect()
        const guidance = form.querySelector('.source-basics-guidance').getBoundingClientRect()
        return innerWidth > 1000 ? guidance.left - main.right : guidance.top - main.bottom
      })
      expect(gap).toBeGreaterThan(0)
      await page.evaluate(() => window.scrollTo(0, 0))
      await page.screenshot({
        path: `${evidence}/${width}-${theme}-edit-basics.png`,
        fullPage: true,
      })
      await page.reload()
      await expect(
        page.getByRole('heading', { name: 'Review the basics', exact: true }),
      ).toBeVisible()
      await page.getByRole('button', { name: 'Next', exact: true }).click()
      await expect(page.locator('#source-connection-host')).toHaveValue('metadata.example.test')
      await expect(page.locator('#source-connection-username')).toHaveValue('metadata_reader')
      await expect(page.locator('#source-connection-password')).toHaveValue('')
      await expect(page.locator('#source-connection-password')).toHaveAttribute(
        'placeholder',
        'Stored credential configured',
      )
      await expect(page.locator('#source-scan-interval')).toHaveValue('60')
      await expect(page.getByRole('checkbox', { name: /Enable automatic scans/ })).toBeChecked()
      await expect(page.getByRole('button', { name: 'Save changes', exact: true })).toBeEnabled()
      await page.evaluate(() => window.scrollTo(0, 0))
      await page.screenshot({
        path: `${evidence}/${width}-${theme}-edit-connection.png`,
        fullPage: true,
      })
      expect(state.writes).toEqual([])
      await page.getByRole('button', { name: 'Back', exact: true }).click()
      await expect(page.locator('details.source-additional')).toHaveAttribute('open')
      await page.locator('#source-system-description').fill('Updated source description')
      await page.getByRole('button', { name: 'Next', exact: true }).click()
      await expect(page.locator('#source-connection-username')).toHaveValue('metadata_reader')
      await expect(page.getByRole('button', { name: 'Save changes', exact: true })).toBeEnabled()
      await page.getByRole('button', { name: 'Save changes', exact: true }).click()
      await expect(page).toHaveURL(/source-systems\/42\/settings$/)
      const saved = state.writes.find((item) => item.path.endsWith('/setup')).data
      expect(saved.connection).toBeNull()
      expect(saved.source.description).toBe('Updated source description')
      expect(saved.source.environment).toBe('Development')
      expect(saved.source).not.toHaveProperty('code')
      expect(saved.source).not.toHaveProperty('source_type')
      expect(saved.source).not.toHaveProperty('is_active')
      expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(
        false,
      )
    })
  }

async function general(page, type) {
  await page.locator('#source-system-name').fill('Customer Analytics')
  await page.locator('#source-system-code').fill('customer_analytics')
  await page.locator('#source-system-type').click()
  await page.getByRole('option', { name: type, exact: true }).click()
}
async function connect(page, unity = false) {
  await page.locator('#source-connection-host').fill('metadata.example.test')
  if (!unity) await page.locator('#source-connection-username').fill('reader')
  await page.locator('#source-connection-password').fill('synthetic-fixture')
  await page.getByRole('button', { name: 'Test connection', exact: true }).click()
  await expect(page.getByText('Connection successful', { exact: true })).toBeVisible()
}
async function capture(page, name, width) {
  await page.evaluate(() => window.scrollTo(0, 0))
  const geometry = await page.locator('.source-form').evaluate((element) => {
    const box = element.getBoundingClientRect()
    const container = document
      .querySelector('.technical-metadata-admin__container')
      .getBoundingClientRect()
    const actions = document.querySelector('.glossary-form-actions').getBoundingClientRect()
    return {
      width: box.width,
      containerWidth: container.width,
      actionsBottom: actions.bottom,
      viewportHeight: innerHeight,
      overflow: document.documentElement.scrollWidth > innerWidth,
    }
  })
  expect(geometry.overflow).toBe(false)
  expect(Math.abs(geometry.width - geometry.containerWidth)).toBeLessThan(2)
  await page.screenshot({ path: `${evidence}/${name}.png`, fullPage: true })
  if (width >= 1440)
    expect(geometry.actionsBottom, name).toBeLessThanOrEqual(geometry.viewportHeight)
}

for (const [width, height] of [
  [1440, 1000],
  [390, 844],
])
  for (const theme of ['light', 'dark']) {
    test(`saved configuration opens read-only details ${width} ${theme}`, async ({
      page,
    }, testInfo) => {
      await page.setViewportSize({ width, height })
      await page.addInitScript(
        (appearance) => localStorage.setItem('marketplace-appearance', appearance),
        theme,
      )
      const state = await fixture(page, true)
      await page.goto('/#admin/technical-metadata/source-systems/42/settings')
      const settings = page.locator('.source-settings-grid')
      await expect(settings.getByRole('heading', { name: 'General information' })).toBeVisible()
      await expect(settings.getByRole('heading', { name: 'Connection' })).toBeVisible()
      await expect(settings.getByRole('heading', { name: 'Automatic scanning' })).toBeVisible()
      await expect(page.getByRole('region', { name: 'Lineage', exact: true })).toContainText(
        'Native metadata lineage',
      )
      const trigger = settings.getByRole('button', { name: 'View details for Connection' })
      await trigger.focus()
      await page.keyboard.press('Enter')
      const drawer = page.getByRole('dialog', { name: 'Connection' })
      const close = drawer.getByRole('button', { name: 'Close details' })
      await expect(close).toBeFocused()
      await expect(drawer.getByRole('heading', { name: 'Connector options' })).toBeVisible()
      await expect(drawer).toContainText('metadata.example.test')
      await expect(drawer).toContainText('metadata_reader')
      await expect(drawer).toContainText('utf8mb4')
      await expect(drawer.locator('input, select, textarea, [contenteditable="true"]')).toHaveCount(
        0,
      )
      await page.screenshot({ path: testInfo.outputPath('connection-drawer.png') })
      await page.keyboard.press('Escape')
      await expect(drawer).toBeHidden()
      await expect(trigger).toBeFocused()

      await settings.getByRole('button', { name: 'View details for Automatic scanning' }).click()
      const schedule = page.getByRole('dialog', { name: 'Automatic scanning' })
      await expect(schedule).toContainText('60 minutes')
      await schedule.getByRole('button', { name: 'Close details' }).click()
      await expect(schedule).toBeHidden()
      expect(state.writes).toEqual([])
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.evaluate(() => window.scrollTo(0, 0))
      await page.screenshot({
        path: testInfo.outputPath('settings.png'),
        fullPage: true,
        animations: 'disabled',
      })
      await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
      await expect(page).toHaveURL(/source-systems\/42\/edit$/)
      expect(state.writes).toEqual([])
    })
  }

for (const [width, height] of [
  [1440, 1000],
  [1920, 1080],
  [1024, 1024],
  [768, 1024],
  [390, 844],
])
  for (const theme of ['light', 'dark']) {
    test(`conditional registration layout ${width} ${theme}`, async ({ page }) => {
      await mkdir(evidence, { recursive: true })
      await page.setViewportSize({ width, height })
      await page.addInitScript(
        (appearance) => localStorage.setItem('marketplace-appearance', appearance),
        theme,
      )
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      const state = await fixture(page)
      await page.goto('/#admin/technical-metadata/source-systems/create')
      await expect(page.getByRole('heading', { name: "Let's start with the basics" })).toBeVisible()
      await expect(page.getByRole('button', { name: 'Next', exact: true })).toBeDisabled()
      // The compact registration layout is measured with optional ownership information collapsed.
      const additional = page.locator('details.source-additional')
      if ((await additional.getAttribute('open')) !== null)
        await additional.locator('summary').click()
      await capture(page, `${width}-${theme}-general`, width)
      await general(page, 'MySQL')
      await page.getByRole('button', { name: 'Next', exact: true }).click()
      await expect(page.getByRole('heading', { name: 'MySQL connection' })).toBeFocused()
      await expect(page.getByRole('button', { name: 'Next', exact: true })).toHaveCount(0)
      const create = page.getByRole('button', { name: 'Create source system', exact: true })
      await expect(create).toBeDisabled()
      await connect(page)
      await capture(page, `${width}-${theme}-mysql`, width)
      expect(state.writes).toEqual([])
      await create.click()
      await expect(page).toHaveURL(/source-systems\/42$/)
      expect(state.writes.find((item) => item.path === '/api/source-systems').data).toMatchObject({
        code: 'customer_analytics',
        source_type: 'mysql',
      })
      expect(state.writes.some((item) => item.path.endsWith('/scan-policies'))).toBe(false)

      state.writes = []
      await page.goto('/#admin/technical-metadata/source-systems/create')
      await general(page, 'Unity Catalog (REST)')
      await page.getByRole('button', { name: 'Next', exact: true }).click()
      await connect(page, true)
      await capture(page, `${width}-${theme}-unity-connection`, width)
      await expect(page.getByRole('heading', { name: 'Unity Catalog mapping' })).toHaveCount(0)
      await page.getByRole('button', { name: 'Create source system', exact: true }).click()
      await expect(page).toHaveURL(/source-systems\/42$/)
      expect(state.writes.some((item) => item.path.endsWith('/scan-policies'))).toBe(false)
      expect(state.writes.find((item) => item.path.endsWith('/connection')).data).toMatchObject({
        connector_type: 'unity_catalog',
        port: 443,
        connection_options_json: { authentication: 'bearer', protocol: 'https' },
      })
      expect(errors).toEqual([])
    })
  }

for (const width of [1440, 390])
  for (const theme of ['light', 'dark']) {
    test(`basics guidance, optional information and Back ${width} ${theme}`, async ({ page }) => {
      await mkdir(evidence, { recursive: true })
      await page.setViewportSize({ width, height: 900 })
      await page.addInitScript(
        (appearance) => localStorage.setItem('marketplace-appearance', appearance),
        theme,
      )
      const state = await fixture(page)
      await page.goto('/#admin/technical-metadata/source-systems/create')
      const sourceType = page.getByRole('combobox', { name: 'Source system type', exact: true })
      await expect(page.locator('.source-form [role="combobox"]').first()).toHaveAttribute(
        'id',
        'source-system-type',
      )
      const additional = page.locator('details.source-additional')
      const summary = additional.locator('summary')
      await expect(additional).toHaveAttribute('open')
      await expect(page.locator('#source-system-description')).toBeVisible()
      const main = await page.locator('.source-form-main').boundingBox()
      const sidebar = await page.getByRole('complementary', { name: 'Good to know' }).boundingBox()
      const name = await page
        .locator('.glossary-form-field')
        .filter({ has: page.locator('#source-system-name') })
        .boundingBox()
      const code = await page
        .locator('.glossary-form-field')
        .filter({ has: page.locator('#source-system-code') })
        .boundingBox()
      if (width > 1000) {
        expect(Math.abs(main.y - sidebar.y)).toBeLessThan(2)
        expect(sidebar.width).toBeLessThan(main.width / 2)
        expect(sidebar.x).toBeGreaterThan(main.x + main.width)
        expect(Math.abs(name.y - code.y)).toBeLessThan(2)
      } else {
        expect(sidebar.y).toBeGreaterThan(main.y + main.height)
        expect(code.y).toBeGreaterThan(name.y + name.height)
      }

      const info = page.getByRole('button', { name: 'About the unique code', exact: true })
      await info.focus()
      await page.keyboard.press('Enter')
      const explanation = page.getByRole('dialog', { name: 'Why is this important?' })
      await expect(explanation).toBeVisible()
      await expect(explanation).toContainText('stable identifier')
      await expect(explanation).toContainText('short, descriptive and unique')
      await expect(explanation).toContainText('even if the display name changes')
      // Native popover toggle positioning runs after visibility; wait for its anchored geometry.
      await expect.poll(async () => (await explanation.boundingBox()).x).toBeGreaterThanOrEqual(8)
      const popup = await explanation.boundingBox()
      expect(popup.x).toBeGreaterThanOrEqual(8)
      expect(popup.x + popup.width).toBeLessThanOrEqual(width - 8)
      expect(popup.y).toBeGreaterThanOrEqual(8)
      expect(popup.y + popup.height).toBeLessThanOrEqual(892)
      await page.screenshot({ path: `${evidence}/${width}-${theme}-code-info.png`, fullPage: true })
      await page.keyboard.press('Escape')
      await expect(explanation).toBeHidden()
      await expect(info).toBeFocused()
      await info.click()
      await page.getByRole('heading', { name: "Let's start with the basics" }).click()
      await expect(explanation).toBeHidden()

      const environment = page.getByRole('combobox', { name: 'Environment', exact: true })
      for (const label of ['Development', 'Test', 'Acceptance', 'Production']) {
        await environment.click()
        await expect(page.getByRole('option')).toHaveText([
          'Development',
          'Test',
          'Acceptance',
          'Production',
        ])
        await page.getByRole('option', { name: label, exact: true }).click()
        await expect(environment).toHaveText(label)
      }

      await summary.focus()
      await page.keyboard.press('Enter')
      await expect(additional).not.toHaveAttribute('open')
      await page.keyboard.press('Enter')
      await expect(additional).toHaveAttribute('open')
      await page.locator('#source-system-data-domain').click()
      await page.getByRole('option', { name: 'Customer', exact: true }).click()
      await page.locator('#source-system-application-domain').click()
      await page.getByRole('option', { name: 'Policy Administration', exact: true }).click()
      await page.locator('#source-system-application-owner').click()
      await page.getByRole('option', { name: /Alex Owner/ }).click()
      await page.locator('#source-system-description').fill('Customer reporting platform')
      await page.screenshot({
        path: `${evidence}/${width}-${theme}-additional.png`,
        fullPage: true,
      })
      await summary.click()
      await expect(page.locator('#source-system-description')).toBeHidden()
      await summary.click()
      await expect(page.locator('#source-system-data-domain')).toContainText('Customer')
      await expect(page.locator('#source-system-application-domain')).toContainText(
        'Policy Administration',
      )
      await expect(page.locator('#source-system-application-owner')).toContainText('Alex Owner')
      await expect(page.locator('#source-system-description')).toHaveValue(
        'Customer reporting platform',
      )
      await summary.click()
      await general(page, 'MySQL')
      await expect(sourceType).toContainText('MySQL')
      await page.getByRole('button', { name: 'Next', exact: true }).click()
      await expect(page.getByRole('heading', { name: 'MySQL connection' })).toBeVisible()
      expect(state.writes).toEqual([])
      await page.getByRole('button', { name: 'Back', exact: true }).click()
      await expect(page.locator('#source-system-name')).toHaveValue('Customer Analytics')
      await expect(page.locator('#source-system-code')).toHaveValue('customer_analytics')
      await expect(sourceType).toContainText('MySQL')
      await expect(environment).toHaveText('Production')
      await page.locator('details.source-additional > summary').click()
      await expect(page.locator('#source-system-description')).toHaveValue(
        'Customer reporting platform',
      )
      await expect(page.locator('#source-system-data-domain')).toContainText('Customer')
      await expect(page.locator('#source-system-application-domain')).toContainText(
        'Policy Administration',
      )
      await expect(page.locator('#source-system-application-owner')).toContainText('Alex Owner')
      await page.getByRole('button', { name: 'Next', exact: true }).click()
      await connect(page)
      await page.getByRole('button', { name: 'Create source system', exact: true }).click()
      await expect(page).toHaveURL(/source-systems\/42$/)
      expect(state.writes[0].data).toMatchObject({
        environment: 'production',
        data_domain_id: 8,
        application_domain_id: 9,
        application_owner_id: 7,
        description: 'Customer reporting platform',
      })
    })
  }

test('a late connection check does not carry over after leaving the setup route', async ({
  page,
}) => {
  const state = await fixture(page)
  await page.goto('/#admin/technical-metadata/source-systems/create')
  await general(page, 'MySQL')
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  await page.locator('#source-connection-host').fill('old.example.test')
  await page.locator('#source-connection-username').fill('metadata_reader')
  await page.locator('#source-connection-password').fill('synthetic-fixture')
  state.deferTest()
  await page.getByRole('button', { name: 'Test connection', exact: true }).click()
  await expect.poll(() => state.testCalls).toBe(1)

  await page.evaluate(() => {
    location.hash = '#admin/technical-metadata/source-systems'
  })
  await page.getByRole('button', { name: 'Discard changes', exact: true }).click()
  await expect(page).toHaveURL(/source-systems$/)
  await page.evaluate(() => {
    location.hash = '#admin/technical-metadata/source-systems/create'
  })
  await general(page, 'MySQL')
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  const oldResponse = page.waitForResponse('**/api/source-systems/connection/test')
  state.releaseTest()
  await oldResponse
  await expect(page.locator('#source-connection-host')).toHaveValue('')
  await expect(page.locator('.source-test')).toContainText('Not tested yet')
  await expect(
    page.getByRole('button', { name: 'Create source system', exact: true }),
  ).toBeDisabled()
  expect(state.writes).toEqual([])
})

test('connection and create failures retain input; connector changes isolate settings', async ({
  page,
}) => {
  const state = await fixture(page)
  await page.goto('/#admin/technical-metadata/source-systems/create')
  await general(page, 'Unity Catalog (REST)')
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  state.failTest = true
  await page.locator('#source-connection-host').fill('metadata.example.test')
  await page.locator('#source-connection-password').fill('synthetic-fixture')
  await page.getByRole('button', { name: 'Test connection', exact: true }).click()
  await expect(page.getByText('Connection failed', { exact: true })).toBeVisible()
  await expect(
    page.getByRole('button', { name: 'Create source system', exact: true }),
  ).toBeDisabled()
  await page.getByRole('button', { name: 'Back', exact: true }).click()
  await expect(page.locator('#source-system-name')).toHaveValue('Customer Analytics')
  await page.locator('#source-system-type').click()
  await page.getByRole('option', { name: 'MySQL', exact: true }).click()
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  await expect(page.locator('#source-connection-host')).toHaveValue('')
  await expect(page.locator('#source-connection-password')).toHaveValue('')
  state.failTest = false
  await connect(page)
  state.failCreate = true
  await page.getByRole('button', { name: 'Create source system', exact: true }).click()
  await expect(page.getByText('Source name already exists', { exact: true })).toBeVisible()
  await expect(page.locator('#source-connection-host')).toHaveValue('metadata.example.test')
  state.failCreate = false
  await page.getByRole('button', { name: 'Create source system', exact: true }).click()
  await expect(page).toHaveURL(/source-systems\/42$/)
  const connection = state.writes.find((item) => item.path.endsWith('/connection')).data
  expect(connection.connector_type).toBe('mysql')
  expect(connection.connection_options_json).not.toHaveProperty('authentication')
})

for (const width of [1440, 390])
  for (const theme of ['light', 'dark']) {
    test(`Manual source setup ${width} ${theme}`, async ({ page }) => {
      // Exercise the real setup screen against isolated API fixtures in both themes.
      await mkdir(evidence, { recursive: true })
      await page.setViewportSize({ width, height: 900 })
      await page.addInitScript(
        (appearance) => localStorage.setItem('marketplace-appearance', appearance),
        theme,
      )
      const state = await fixture(page)
      await page.goto('/#admin/technical-metadata/source-systems/create')
      const next = page.getByRole('button', { name: 'Next', exact: true })
      await expect(next).toBeDisabled()
      await general(page, 'Manual')
      await next.click()
      const heading = page.getByRole('heading', { name: 'Maintain Assets manually' })
      await expect(heading).toBeFocused()
      await expect(
        page.getByText(/uploads and External Application maintenance APIs are planned/),
      ).toBeVisible()
      await expect(page.getByRole('button', { name: 'Test connection' })).toHaveCount(0)
      await expect(page.locator('#source-scan-interval')).toHaveCount(0)
      await expect(page.getByRole('button', { name: 'Create source system' })).toBeEnabled()
      await page.screenshot({ path: `${evidence}/manual-setup-${width}-${theme}.png` })

      // Back retains the draft, and a failed registration leaves the explanation available for retry.
      await page.getByRole('button', { name: 'Back', exact: true }).click()
      await expect(page.locator('#source-system-name')).toHaveValue('Customer Analytics')
      await next.click()
      const create = page.getByRole('button', { name: 'Create source system', exact: true })
      state.failCreate = true
      await create.click()
      await expect(page.getByText('Source name already exists')).toBeVisible()
      state.failCreate = false
      await create.click()
      await expect(page).not.toHaveURL(/\/create$/)
      expect(state.hostChecks).toEqual([])
      expect(state.writes.map(({ path }) => path)).toEqual([
        '/api/source-systems',
        '/api/source-systems',
      ])
      expect(state.writes.at(-1).data.source_type).toBe('manual')

      await page.goto('/#admin/technical-metadata/source-systems/42')
      await expect(
        page.getByRole('heading', { name: 'Metadata maintained manually' }),
      ).toBeVisible()
      await expect(page.getByRole('button', { name: 'Scan metadata' })).toHaveCount(0)
      await expect(page.getByRole('link', { name: /Tables & views/ })).toBeVisible()
      await expect(page.getByRole('link', { name: 'Source settings' })).toBeAttached()
      await page.screenshot({ path: `${evidence}/manual-overview-${width}-${theme}.png` })
    })
  }

for (const [width, theme] of [
  [1440, 'light'],
  [390, 'dark'],
]) {
  test(`duplicate source host is advisory ${width} ${theme}`, async ({ page }) => {
    // A registered Unity host remains usable, and changing the host clears its warning.
    await mkdir(evidence, { recursive: true })
    await page.setViewportSize({ width, height: 1000 })
    await page.addInitScript(
      (appearance) => localStorage.setItem('marketplace-appearance', appearance),
      theme,
    )
    const state = await fixture(page)
    state.registeredHost = 'metadata.example.test'
    await page.goto('/#admin/technical-metadata/source-systems/create')
    await general(page, 'Unity Catalog (REST)')
    await page.getByRole('button', { name: 'Next', exact: true }).click()
    const host = page.getByLabel('Host / IP address')
    await host.fill('metadata.example.test')
    const warning = page.getByText(/hostname or IP address is already used/)
    await expect(warning).toBeVisible()
    await expect(host).toHaveAttribute('aria-describedby', 'source-connection-host-warning')
    await page.screenshot({ path: `${evidence}/duplicate-host-${width}-${theme}.png` })
    await host.fill('another.example.test')
    await expect(warning).toHaveCount(0)
    await expect.poll(() => state.hostChecks.at(-1)).toBe('another.example.test')
    await connect(page, true)
    await expect(warning).toBeVisible()
    await expect(
      page.getByRole('button', { name: 'Create source system', exact: true }),
    ).toBeEnabled()
  })
}

for (const [width, theme] of [
  [1440, 'light'],
  [1920, 'dark'],
  [768, 'light'],
  [390, 'dark'],
]) {
  test(`Unity metadata connection evidence ${width} ${theme}`, async ({ page }) => {
    // Fixture responses exercise the actual setup controls without storing connection credentials.
    const pageErrors = []
    page.on('pageerror', (error) => pageErrors.push(error.message))
    await mkdir(evidence, { recursive: true })
    await page.setViewportSize({ width, height: 900 })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    const state = await fixture(page)
    await page.goto('/#admin/technical-metadata/source-systems/create')
    await general(page, 'Unity Catalog (REST)')
    await page.getByRole('button', { name: 'Next', exact: true }).click()
    const button = page.locator('.source-test button')
    await expect(button).toBeDisabled()
    await page.locator('#source-connection-host').fill('metadata.example.test')
    await page.locator('#source-connection-password').fill('synthetic-fixture')
    const status = page.locator('.source-test-result')
    // Standard-height controls stay centered beside results that can grow to show all evidence.
    const tester = page.locator('.source-test--sample')
    const aligned = async () => {
      const boxes = await Promise.all(
        [tester.locator('input'), button, status].map((item) => item.boundingBox()),
      )
      expect(boxes.every(Boolean)).toBe(true)
      if (width > 700) {
        expect(Math.abs(boxes[1].y - boxes[0].y)).toBeLessThan(1)
        expect(Math.abs(boxes[1].height - boxes[0].height)).toBeLessThan(1)
        expect(
          Math.abs(boxes[2].y + boxes[2].height / 2 - boxes[0].y - boxes[0].height / 2),
        ).toBeLessThan(1)
        expect(boxes[2].height).toBeGreaterThanOrEqual(boxes[0].height)
      }
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
    }
    await aligned()
    await tester.screenshot({ path: `${evidence}/unity-row-initial-${width}-${theme}.png` })
    // Pending requests retain the shared row while preventing a second test submission.
    state.deferTest()
    await button.click()
    await expect(button).toBeDisabled()
    await expect(tester.locator('input')).toBeDisabled()
    await aligned()
    await tester.screenshot({ path: `${evidence}/unity-row-loading-${width}-${theme}.png` })
    state.releaseTest()
    await expect(button).toBeEnabled()
    for (const [evidenceName, response, label] of [
      [
        'credential',
        { success: false, error_code: 'authentication_failed' },
        'Credential rejected',
      ],
      ['access', { success: false, error_code: 'permission_denied' }, 'Access denied'],
      ['empty', { success: true, catalogs_visible: false }, 'Connected · no catalogs visible'],
    ]) {
      state.testEvidence = response
      await button.click()
      await expect(status.getByText(label, { exact: true })).toBeVisible()
      await aligned()
      await tester.screenshot({ path: `${evidence}/unity-${evidenceName}-${width}-${theme}.png` })
    }
    await page.getByLabel('Catalog to sample (optional)').fill('sample_catalog')
    state.testEvidence = {
      success: true,
      catalogs_visible: true,
      metadata_samples: [
        { kind: 'table', status: 'verified' },
        {
          kind: 'view',
          status: 'limited',
          missing_fields: ['columns.type_name or columns.type_text'],
        },
      ],
    }
    await button.focus()
    await expect(button).toBeFocused()
    await page.keyboard.press('Enter')
    await expect(status.getByText('Table — Metadata verified for sample')).toBeVisible()
    await expect(status.getByText(/View — Limited metadata.*columns.type_name/)).toBeVisible()
    expect(state.sampleCatalog).toBe('sample_catalog')
    await aligned()
    await tester.screenshot({ path: `${evidence}/unity-sample-${width}-${theme}.png` })
    expect(pageErrors).toEqual([])
  })
}

for (const [width, theme] of [
  [1440, 'light'],
  [1920, 'dark'],
  [390, 'light'],
]) {
  test(`optional runtime lineage configuration ${width} ${theme}`, async ({ page }) => {
    const pageErrors = []
    page.on('pageerror', (error) => pageErrors.push(error.message))
    // Controlled workspace responses verify setup without requiring a live paid SQL warehouse.
    await mkdir(evidence, { recursive: true })
    await page.setViewportSize({ width, height: 1080 })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    const state = await fixture(page)
    let storedConnection = null
    let declared = false
    await page.route('**/api/source-systems/42/connection', async (route) => {
      if (route.request().method() === 'GET') {
        if (!storedConnection) return route.fulfill({ status: 404, json: {} })
        return route.fulfill({ json: storedConnection })
      }
      const data = route.request().postDataJSON()
      storedConnection = {
        username: 'metadata_reader',
        database_name: null,
        ssl_mode: null,
        ...data,
        id: 42,
        source_system_id: 42,
        credentials_configured: true,
        credential_version: 1,
        created_at: '2026-11-29T10:00:00Z',
        updated_at: '2026-11-29T10:00:00Z',
        last_connection_test_at: null,
        last_connection_test_status: null,
        last_connection_test_message: null,
      }
      delete storedConnection.password
      await route.fulfill({ json: storedConnection })
    })
    await page.route('**/api/source-systems/42/lineage-settings', async (route) => {
      if (route.request().method() === 'PUT')
        declared = route.request().postDataJSON().import_lineage
      await route.fulfill({
        json: {
          import_lineage: declared,
          provider: 'native',
          fixture: null,
          capability: {
            supported: true,
            provider: 'unity_catalog_dependencies',
            fixture_available: true,
          },
        },
      })
    })
    let sqlTests = 0
    await page.route('**/api/source-systems/connection/runtime-lineage/test', async (route) => {
      sqlTests++
      const data = route.request().postDataJSON()
      expect(data.connection_options_json.sql_warehouse_id).toBe('warehouse-123')
      expect(data.password).toBe('synthetic-fixture')
      await route.fulfill({
        json: {
          success: true,
          code: 'empty',
          rows: 0,
          message: 'Runtime lineage query succeeded; no recent events returned.',
          action: 'Runtime lineage is available for the configured warehouse.',
        },
      })
    })
    await page.goto('/#admin/technical-metadata/source-systems/create')
    await general(page, 'Unity Catalog (REST)')
    await page.getByRole('button', { name: 'Next', exact: true }).click()
    const warehouse = page.getByRole('combobox', { name: 'SQL warehouse', exact: true })
    await expect(warehouse).toBeVisible()
    await expect(warehouse).toBeDisabled()
    await expect(warehouse).toHaveAttribute('aria-required', 'false')
    await page.locator('.source-connection-fields').screenshot({
      path: `${evidence}/rest-warehouse-empty-host-${width}-${theme}.png`,
    })
    await page.locator('#source-connection-host').fill('workspace')
    await expect(warehouse).toHaveCount(0)
    await page.locator('#source-connection-host').fill('workspace.cloud.databricks.com')
    await page.locator('#source-connection-password').fill('synthetic-fixture')
    state.testEvidence = {
      warehouses: [{ id: 'warehouse-123', name: 'Analytics', state: 'RUNNING' }],
      selected_warehouse_id: 'warehouse-123',
    }
    await page.locator('.source-test button').click()
    await expect(warehouse).toBeEnabled()
    const options = page.locator('.unity-options')
    await expect(options).toContainText(
      'Configure lineage, SQL warehouse access, metadata collection, and automatic scans.',
    )
    await expect(warehouse).toBeVisible()
    await expect(warehouse).toContainText('Analytics · warehouse-123')
    await expect(page.locator('.source-test button')).toBeEnabled()
    await page.locator('.source-connection-fields').screenshot({
      path: `${evidence}/rest-warehouse-${width}-${theme}.png`,
    })
    await options.screenshot({ path: `${evidence}/runtime-collapsed-${width}-${theme}.png` })
    await options.getByRole('button', { name: 'Optional settings' }).click()
    const panel = page.getByRole('dialog', { name: 'Optional settings' })
    await panel.getByText('SQL Warehouse & lineage', { exact: true }).click()
    const runtime = page.getByLabel('Import runtime lineage', { exact: true })
    const declaredSwitch = page.getByLabel('Import declared lineage', { exact: true })
    await expect(runtime).not.toBeChecked()
    await expect(declaredSwitch).not.toBeChecked()
    await expect(panel.locator('#unity-warehouse')).toHaveCount(0)
    await panel.screenshot({ path: `${evidence}/runtime-off-${width}-${theme}.png` })
    await declaredSwitch.check()
    await runtime.check()
    await declaredSwitch.uncheck()
    await expect(runtime).toBeChecked()
    await panel.screenshot({ path: `${evidence}/runtime-on-${width}-${theme}.png` })
    await page.getByRole('button', { name: 'Test runtime lineage', exact: true }).click()
    await expect(
      panel.getByText('Runtime lineage query succeeded; no recent events returned.'),
    ).toBeVisible()
    expect(sqlTests).toBe(1)
    await panel.screenshot({ path: `${evidence}/runtime-test-empty-${width}-${theme}.png` })
    await declaredSwitch.check()
    await expect(runtime).toBeChecked()
    await panel.getByRole('button', { name: 'Save settings', exact: true }).click()
    await expect(panel).toHaveCount(0)
    await expect(warehouse).toHaveAttribute('aria-required', 'true')
    await page.locator('.source-test button').click()
    await expect(page.locator('.source-test-result')).toContainText('Connection successful')
    await page.getByRole('button', { name: 'Create source system', exact: true }).click()
    await expect
      .poll(() => storedConnection?.connection_options_json?.import_runtime_lineage)
      .toBe(true)
    expect(storedConnection.connection_options_json.sql_warehouse_id).toBe('warehouse-123')
    expect(declared).toBe(true)
    await page.goto('/#admin/technical-metadata/source-systems/42/settings')
    const loaded = page.waitForResponse(
      (response) =>
        response.url().endsWith('/42/lineage-settings') && response.request().method() === 'GET',
    )
    await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
    await loaded
    await page.getByRole('button', { name: 'Next', exact: true }).click()
    await expect(page.locator('#source-connection-host')).toBeVisible({ timeout: 5000 })
    await page.locator('.unity-options').getByRole('button', { name: 'Optional settings' }).click()
    await panel.getByText('SQL Warehouse & lineage', { exact: true }).click()
    await expect(page.getByLabel('Import runtime lineage', { exact: true })).toBeChecked()
    await expect(page.getByLabel('Import declared lineage', { exact: true })).toBeChecked()
    await expect(warehouse).toContainText('warehouse-123')
    await expect(page.locator('#source-connection-password')).toHaveValue('')
    await runtime.uncheck()
    await panel.getByRole('button', { name: 'Save settings', exact: true }).click()
    await expect(warehouse).toContainText('warehouse-123')
    // OSS cannot expose a warehouse control when the connection returns to loopback transport.
    await page.locator('#source-connection-host').fill('localhost')
    await expect(runtime).toHaveCount(0)
    await expect(page.locator('#unity-warehouse')).toHaveCount(0)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    expect(state.writes.some((write) => write.path === '/api/source-systems')).toBe(true)
    expect(pageErrors).toEqual([])
  })
}

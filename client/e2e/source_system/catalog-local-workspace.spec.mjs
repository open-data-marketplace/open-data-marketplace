import { mkdir, writeFile } from 'node:fs/promises'
import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'
import profiles from '../../src/testFixtures/connectorProfiles.json' with { type: 'json' }

const evidence = new URL('../../../test-results/catalog-local/', import.meta.url).pathname
const focusEvidence = new URL('../../../test-results/scan-search-focus/', import.meta.url).pathname
const fetchEvidence = new URL('../../../test-results/catalog-fetch/', import.meta.url).pathname
const fetchDismissalEvidence = new URL(
  '../../../test-results/catalog-fetch-dismissal/',
  import.meta.url,
).pathname
const successEvidence = new URL('../../../test-results/catalog-fetch-success/', import.meta.url)
  .pathname
const regexEvidence = new URL('../../../test-results/catalog-no-regex/', import.meta.url).pathname
const optInEvidence = new URL('../../../test-results/unity-opt-in/browser/', import.meta.url)
  .pathname
const publishEvidence = new URL(
  '../../../test-results/mapping-publication-performance/browser/',
  import.meta.url,
).pathname
const filterGroupsEvidence = new URL('../../../test-results/filter-groups-rename/', import.meta.url)
  .pathname
const key = '12345678-1234-1234-1234-123456789012'
const source = {
  id: 42,
  code: 'local_catalogs',
  name: 'Unity Catalog local workspace',
  source_type: 'unity_catalog',
  is_active: true,
  asset_count: 0,
  application_domain_id: null,
  data_domain_id: null,
  application_owner_id: null,
  environment: 'Development',
  description: null,
  external_url: null,
  created_at: '',
  updated_at: '',
  connection_configured: true,
  credentials_configured: false,
  connection_health: 'untested',
  last_connection_test_at: null,
  sync_status: null,
  latest_sync_run: null,
  last_successful_sync_at: null,
  next_scheduled_sync_at: null,
  asset_counts: { catalog: 0, database: 0, schema: 0, table: 0, view: 0, column: 0 },
  relationship_count: null,
  connector_configuration: profiles.find((profile) =>
    profile.source_types.includes('unity_catalog'),
  ),
}

const discoveryResult = {
  id: 25,
  status: 'succeeded',
  job_kind: 'discovery',
  containers_discovered: 205,
  assets_created: 0,
  assets_discovered: 0,
  domain_conflicts: 0,
}

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [1920, 1080, 'dark'],
  [768, 1024, 'light'],
  [768, 1024, 'dark'],
  [390, 844, 'light'],
  [390, 844, 'dark'],
]) {
  test(`Catalog rule suggestions and inline errors ${width} ${theme}`, async ({ page }) => {
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    const state = await fixture(page, false)
    state.policy.scope_rules.push({
      ...state.policy.scope_rules[1],
      name: 'Include catalog_000, catalog_001',
      pattern: 'already_reviewed',
      logical_key: 'suggestion-collision',
    })
    await page.goto('/#admin/technical-metadata/source-systems/42/mapping-catalogs')
    await page.getByRole('checkbox', { name: 'Select catalog catalog_000', exact: true }).check()
    await page.getByRole('checkbox', { name: 'Select catalog catalog_001', exact: true }).check()
    await page.getByRole('button', { name: 'Include & assign domain' }).click()
    const editor = page.locator('.rule-editor-panel')
    const name = editor.getByRole('textbox', { name: 'Rule name', exact: true })
    const expression = editor.getByRole('textbox', { name: 'Catalog name/expression' })
    const stage = editor.getByRole('button', { name: 'Stage rule', exact: true })
    const error = editor.getByRole('alert')
    await expect(name).toHaveValue('Include catalog_000, catalog_001 (2)')
    await expect(expression).toHaveValue('catalog_000, catalog_001')
    await editor.getByRole('combobox', { name: 'Data domain', exact: true }).click()
    await page.getByRole('radio', { name: 'Unassigned', exact: true }).click()

    await name.fill('')
    await stage.click()
    await expect(error).toHaveText('Enter a rule name.')
    const errorBox = await error.boundingBox()
    const stageBox = await stage.boundingBox()
    expect(errorBox.y + errorBox.height).toBeLessThan(stageBox.y)
    expect(stageBox.y - errorBox.y - errorBox.height).toBeLessThanOrEqual(16)
    await editor.screenshot({ path: test.info().outputPath('missing-rule-name.png') })
    await name.fill('Included catalogs')
    await stage.click()
    await expect(error).toHaveText(
      'A rule with this name already exists. Enter a different rule name.',
    )
    await name.fill('Include catalog_000, catalog_001 (2)')
    await stage.click()
    await expect(error).toHaveCount(0)
    await expect(page.getByText('Changes staged locally. Publish to activate them.')).toBeVisible()

    await name.fill('Manual mapping')
    await editor.getByRole('combobox', { name: 'Data domain', exact: true }).click()
    await page.getByRole('radio', { name: 'Unassigned', exact: true }).click()
    await stage.click()
    await expect(error).toHaveText('Enter a catalog name or expression.')
    await editor.screenshot({ path: test.info().outputPath('missing-catalog-expression.png') })
    await expression.fill('future_*')
    await stage.click()
    await expect(error).toHaveCount(0)
    expect(state.batches).toEqual([])
    expect(state.published).toBe(0)
    expect(errors).toEqual([])
    await page.screenshot({ path: test.info().outputPath('staged-rules.png'), fullPage: true })
  })
}

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [1920, 1080, 'light'],
  [1920, 1080, 'dark'],
  [768, 1024, 'light'],
  [390, 844, 'dark'],
]) {
  test(`Unity fetching popup preserves work through timeout and repeated retry ${width} ${theme}`, async ({
    page,
  }) => {
    await mkdir(fetchEvidence, { recursive: true })
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    await page.clock.install()
    await fixture(page, false)
    const requests = []
    await page.route('**/api/source-systems/42/catalog-discovery', (route) => {
      requests.push(route)
    })
    await page.goto('/#admin/technical-metadata/source-systems/42/mapping-catalogs')
    const dialog = page.getByRole('dialog')
    await expect(dialog).toHaveAccessibleName('Fetching catalogs...')
    await expect(dialog.getByText('Retrieving catalogs from Unity Catalog.')).toBeVisible()
    await expect(dialog.getByText('This window will close automatically.')).toBeVisible()
    await expect(dialog.getByRole('button')).toHaveCount(0)
    await expect(page.getByText('Catalog discovery in progress', { exact: true })).toBeVisible()
    expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
      true,
    )
    const box = await dialog.boundingBox()
    expect(box.x).toBeGreaterThanOrEqual(0)
    expect(box.x + box.width).toBeLessThanOrEqual(width)
    await page.screenshot({
      path: `${fetchEvidence}/loading-${width}-${theme}.png`,
      animations: 'disabled',
    })
    await writeFile(
      `${fetchEvidence}/geometry-${width}-${theme}.json`,
      JSON.stringify(
        await dialog.evaluate((element) =>
          [element, ...element.querySelectorAll('header, h2, p, .tag-dialog__body, footer')].map(
            (node) => {
              const style = getComputedStyle(node)
              const box = node.getBoundingClientRect()
              return {
                tag: node.tagName,
                class: node.className,
                height: box.height,
                display: style.display,
                padding: style.padding,
                margin: style.margin,
              }
            },
          ),
        ),
        null,
        2,
      ),
    )
    await page.keyboard.press('Escape')
    await expect(dialog).toBeVisible()
    await expect.poll(() => requests.length).toBe(1)
    await requests[0].fulfill({ json: discoveryResult })
    await expect(dialog).toHaveCount(0)
    const siba = page.getByRole('checkbox', { name: 'Select catalog bank_siba_dev', exact: true })
    await expect(siba).toBeVisible()
    await expect(page.getByRole('searchbox', { name: 'Search catalogs' })).toBeFocused()
    await expect(page.locator('.scan-workflow > .scan-notice')).toHaveCount(0)
    await mkdir(successEvidence, { recursive: true })
    await page.screenshot({
      path: `${successEvidence}/success-${width}-${theme}.png`,
      animations: 'disabled',
    })

    // Both staged decisions and unfinished form values belong to the editor, not to retrieval.
    await siba.check()
    await page.getByRole('button', { name: 'Exclude', exact: true }).click()
    await page.getByPlaceholder('e.g. Exclude development catalogs').fill('Selected exclusions')
    await page.getByRole('button', { name: 'Stage rule', exact: true }).click()
    const frtdl = page.getByRole('checkbox', {
      name: 'Select catalog bank_frtdl_dev',
      exact: true,
      includeHidden: true,
    })
    await frtdl.check()
    const name = page.getByPlaceholder('e.g. Exclude development catalogs')
    const pattern = page.getByPlaceholder('e.g. dev_*')
    const domain = page.getByRole('combobox', {
      name: 'Data domain',
      exact: true,
      includeHidden: true,
    })
    await name.fill('Preserved unfinished rule')
    await pattern.fill('finance_*')
    await domain.click()
    await page.getByRole('radio', { name: 'Finance', exact: true }).click()
    await page.getByRole('button', { name: 'Refresh discovery', exact: true }).click()
    await expect(dialog).toHaveAccessibleName('Fetching catalogs...')
    await expect(page.locator('.scan-workflow > .scan-notice')).not.toContainText('succeeded')
    await expect.poll(() => requests.length).toBe(2)
    await page.clock.fastForward(30_001)
    await expect(dialog).toHaveAccessibleName('Fetching catalogs is taking too long')
    await expect(dialog.getByText('Your settings and rules are safe.')).toBeVisible()
    await expect(dialog.getByRole('button', { name: 'Retry fetching', exact: true })).toBeFocused()
    await page.keyboard.press('Tab')
    await expect(dialog.getByRole('button', { name: 'Close', exact: true })).toBeFocused()
    await page.keyboard.press('Shift+Tab')
    await expect(dialog.getByRole('button', { name: 'Retry fetching', exact: true })).toBeFocused()
    await page.screenshot({
      path: `${fetchEvidence}/timeout-${width}-${theme}.png`,
      animations: 'disabled',
    })
    await dialog.getByRole('button', { name: 'Close', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    await expect(page.getByText('Catalog discovery interrupted', { exact: true })).toBeVisible()
    await expect(page.locator('.catalog-resolution')).toBeHidden()
    await expect(page.getByRole('button', { name: 'Retry fetching', exact: true })).toBeFocused()
    await expect(name).toHaveValue('Preserved unfinished rule')
    await expect(pattern).toHaveValue('finance_*')
    await expect(domain).toContainText('Finance')
    await expect(frtdl).toBeChecked()
    await expect(siba).toHaveCount(0)
    await expect(page.getByText('Unpublished local changes.')).toBeHidden()
    await mkdir(fetchDismissalEvidence, { recursive: true })
    await page.screenshot({
      path: `${fetchDismissalEvidence}/timeout-dismissed-${width}-${theme}.png`,
      fullPage: true,
    })

    await page.getByRole('button', { name: 'Retry fetching', exact: true }).evaluate((button) => {
      button.click()
      button.click()
    })
    await expect(dialog).toHaveAccessibleName('Fetching catalogs...')
    await expect(page.locator('.catalog-resolution')).toBeHidden()
    await expect.poll(() => requests.length).toBe(3)
    await requests[2].fulfill({
      status: 503,
      json: { detail: 'Private provider error must not be echoed' },
    })
    await expect(dialog).toHaveAccessibleName("Couldn't fetch catalogs")
    await expect(dialog).not.toContainText('Private provider error')
    await expect(dialog.getByRole('button', { name: 'Retry fetching', exact: true })).toBeFocused()
    await dialog.getByRole('button', { name: 'Close', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    await expect(page.locator('.catalog-resolution')).toBeHidden()
    await expect(page.getByRole('button', { name: 'Retry fetching', exact: true })).toBeFocused()
    await page.screenshot({
      path: `${fetchDismissalEvidence}/error-dismissed-${width}-${theme}.png`,
      fullPage: true,
    })
    await page.getByRole('button', { name: 'Retry fetching', exact: true }).press('Enter')
    await expect(dialog).toHaveAccessibleName('Fetching catalogs...')
    await expect.poll(() => requests.length).toBe(4)
    await requests[3].fulfill({ json: discoveryResult })
    await expect(dialog).toHaveCount(0)
    await expect(page.locator('.catalog-resolution')).toBeVisible()
    await expect(page.getByRole('searchbox', { name: 'Search catalogs' })).toBeFocused()
    await expect(name).toHaveValue('Preserved unfinished rule')
    await expect(pattern).toHaveValue('finance_*')
    await expect(domain).toContainText('Finance')
    await expect(frtdl).toBeChecked()
    await expect(siba).toHaveCount(0)
    await expect(page.locator('.scan-workflow > .scan-notice')).toHaveCount(0)
    await expect(page.getByText('Unpublished local changes.')).toBeVisible()
    await page.screenshot({
      path: `${fetchDismissalEvidence}/restored-${width}-${theme}.png`,
      fullPage: true,
    })
    expect(requests).toHaveLength(4)
    expect(errors).toEqual([])
  })
}

test('Unity fetching treats an empty successful result as success', async ({ page }) => {
  await fixture(page, false, true)
  let pending
  await page.route('**/api/source-systems/42/catalog-discovery', (route) => {
    pending = route
  })
  await page.goto('/#admin/technical-metadata/source-systems/42/mapping-catalogs')
  await expect(page.getByRole('dialog')).toHaveAccessibleName('Fetching catalogs...')
  await expect.poll(() => !!pending).toBe(true)
  await pending.fulfill({ json: { ...discoveryResult, containers_discovered: 0 } })
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(
    page.getByText('No catalog names discovered. Refresh discovery to get started.'),
  ).toBeVisible()
  await expect(page.locator('.scan-workflow > .scan-notice')).toHaveCount(0)
})

test('Unity fetching popup does not appear in the MySQL connection flow', async ({ page }) => {
  await fixture(page)
  await page.route(/\/api\/source-systems\/42(?:\?.*)?$/, (route) =>
    route.fulfill({
      json: {
        ...source,
        source_type: 'mysql',
        connector_configuration: profiles.find((profile) => profile.code === 'mysql'),
      },
    }),
  )
  await page.route(/\/api\/source-systems\/filter-options(?:\?.*)?$/, (route) =>
    route.fulfill({
      json: {
        source_types: [{ code: 'mysql', name: 'MySQL' }],
        connector_configurations: profiles,
        environments: [],
        data_domains: [],
      },
    }),
  )
  await page.route('**/api/source-systems/42/connection', (route) =>
    route.fulfill({
      json: {
        id: 1,
        source_system_id: 42,
        connector_type: 'mysql',
        host: 'localhost',
        port: 3306,
        username: 'fixture',
        credentials_configured: true,
        is_enabled: true,
        connection_options_json: null,
      },
    }),
  )
  let catalogRequests = 0
  page.on('request', (request) => {
    if (request.url().endsWith('/catalog-discovery')) catalogRequests++
  })
  await page.goto('/#admin/technical-metadata/source-systems/42/edit')
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  await expect(page.getByText('MySQL connection', { exact: true })).toBeVisible()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  expect(catalogRequests).toBe(0)
})
const original = {
  id: 2,
  source_system_id: 42,
  version: 2,
  revision: 1,
  status: 'draft',
  catalog_review_enabled: true,
  default_scan_action: 'exclude',
  unmatched_domain_action: 'unassigned',
  created_at: '',
  updated_at: '',
  scope_rules: [
    {
      name: 'Included catalogs',
      kind: 'catalog',
      match: 'exact',
      pattern: 'bank_included',
      action: 'include',
      enabled: true,
      logical_key: key,
    },
    {
      name: 'Excluded catalogs',
      kind: 'catalog',
      match: 'exact',
      pattern: 'bank_excluded',
      action: 'exclude',
      enabled: true,
      logical_key: key.replace('1', '2'),
    },
  ],
  domain_rules: [
    {
      name: 'Included catalogs',
      kind: 'catalog',
      match: 'exact',
      pattern: 'bank_included',
      action: 'unassigned',
      enabled: true,
      logical_key: key,
    },
  ],
}
async function fixture(page, conflicts = true, empty = false) {
  const state = {
    policy: structuredClone(original),
    domainChoices: [{ id: 2, name: 'Finance' }],
    snapshots: 0,
    batches: [],
    published: 0,
    discoveries: 0,
    rejectBatchOnce: false,
    failBatchResponse: false,
    applied: new Map(),
  }
  const names = empty
    ? []
    : [
        'bank_siba_dev',
        'bank_frtdl_dev',
        'bank_included',
        'bank_excluded',
        'bank_conflict',
        ...Array.from({ length: 200 }, (_, index) => `catalog_${String(index).padStart(3, '0')}`),
      ]
  state.catalogNames = names
  function snapshot(candidate = state.policy) {
    const items = names.map((name, index) => {
      const scopes = candidate.scope_rules.filter((rule) =>
        rule.match === 'exact'
          ? rule.pattern === name
          : name.startsWith(rule.pattern.replace('*', '')),
      )
      const excluded = scopes.some((rule) => rule.action === 'exclude')
      const included = scopes.some((rule) => rule.action === 'include')
      const overlap = new Set(scopes.map((rule) => rule.logical_key)).size > 1
      const status =
        overlap || (conflicts && name === 'bank_conflict')
          ? 'conflicts'
          : excluded
            ? 'excluded'
            : included
              ? 'included'
              : 'needs_review'
      return {
        id: index + 1,
        name,
        identity: `unitycatalog://local_catalogs/${name}`,
        state: status,
        decision: {
          eligible: status === 'included',
          pending: status === 'needs_review',
          conflict: status === 'conflicts',
          domain_kind: 'unassigned',
          explanation: ['Fixture catalog decision'],
        },
      }
    })
    const counts = {
      all: items.length,
      needs_review: 0,
      included: 0,
      excluded: 0,
      conflicts: 0,
      resolved: 0,
    }
    for (const item of items) counts[item.state]++
    counts.resolved = counts.included + counts.excluded
    const rules = [...new Set(candidate.scope_rules.map((rule) => rule.logical_key))].map(
      (logicalKey) => {
        const scopes = candidate.scope_rules.filter((rule) => rule.logical_key === logicalKey)
        const domain = candidate.domain_rules.find((rule) => rule.logical_key === logicalKey)
        return {
          key: logicalKey,
          name: scopes[0].name,
          action: scopes[0].action,
          match: scopes[0].match,
          expression: scopes[0].pattern,
          names: scopes.map((rule) => rule.pattern),
          domain_kind: domain?.action,
          domain_id: domain?.domain_id,
          matching_catalogs: scopes.length,
        }
      },
    )
    return {
      policy: state.policy,
      items,
      total: items.length,
      counts,
      rules,

      domains: state.domainChoices,
      allow_shared: true,
      allow_unassigned: true,
      enabled: true,
    }
  }
  await page.route('**/api/**', async (route) => {
    const request = route.request(),
      path = new URL(request.url()).pathname
    const json = (value) => route.fulfill({ json: value })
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
    if (path.endsWith('/filter-options'))
      return json({
        source_types: [{ code: 'unity_catalog', name: 'Unity Catalog' }],
        connector_configurations: profiles,
        environments: [],
        data_domains: [],
      })
    if (path.endsWith('/management-options'))
      return json({ can_create: true, allow_no_application_domain: true, application_domains: [] })
    if (path === '/api/source-systems/42') return json(source)
    if (path === '/api/source-systems/42/relationship-count')
      return json({ count: 0, status: 'available' })
    if (path === '/api/source-systems/42/overview')
      return json({
        days: 30,
        period_started_at: '2026-01-01T00:00:00Z',
        as_of: '2026-01-31T00:00:00Z',
        scans_total: 0,
        scans_succeeded: 0,
        scans_partial: 0,
        assets_created: 0,
        chart_scans: [],
        recent_scans: [],
        latest_completed_scan: null,
        last_successful_scan: null,
      })
    if (path === '/api/source-systems') return json({ items: [source], total: 1 })
    if (path.endsWith('/scan-policies')) {
      if (request.method() === 'POST') {
        state.policy = {
          ...state.policy,
          ...request.postDataJSON(),
          id: state.policy.id + 1,
          version: state.policy.version + 1,
          status: 'draft',
          revision: 1,
        }
        return json(state.policy)
      }
      return json([state.policy])
    }
    if (path.endsWith('/schedule')) return route.fulfill({ status: 404, json: {} })
    if (path.endsWith('/sync-runs')) return json({ items: [], total: 0 })
    if (path.endsWith('/connection'))
      return json({
        id: 1,
        source_system_id: 42,
        connector_type: 'unity_catalog',
        host: 'localhost',
        port: 8081,
        username: '',
        credentials_configured: false,
        is_enabled: true,
        connection_options_json: { protocol: 'http', authentication: 'none' },
      })
    if (path.endsWith('/catalog-editor'))
      return json({ revision: 0, base_policy_revision: 1, content: null })
    if (path.endsWith('/catalog-discovery')) {
      state.discoveries++
      return json({
        id: 25,
        status: 'succeeded',
        job_kind: 'discovery',
        containers_discovered: names.length,
        assets_created: 0,
        assets_discovered: 0,
        domain_conflicts: 0,
      })
    }
    if (path.endsWith('/catalog-review/snapshot')) {
      state.snapshots++
      return json(
        snapshot(request.method() === 'POST' ? request.postDataJSON().restore : undefined),
      )
    }
    if (path.endsWith('/catalog-review') && request.method() === 'POST') {
      const data = request.postDataJSON()
      state.batches.push(data)
      if (state.rejectBatchOnce) {
        state.rejectBatchOnce = false
        return route.fulfill({
          status: 409,
          json: { detail: 'The policy revision changed. Reload before saving.' },
        })
      }
      if (!state.applied.has(data.request_id)) {
        const previous = structuredClone(state.policy)
        state.policy = { ...state.policy, ...data.restore, revision: state.policy.revision + 1 }
        state.applied.set(data.request_id, { policy: state.policy, previous, impact: {} })
      }
      if (state.failBatchResponse) {
        state.failBatchResponse = false
        return route.fulfill({ status: 500, json: { detail: 'The response was interrupted.' } })
      }
      return json(state.applied.get(data.request_id))
    }
    if (path.endsWith('/preview')) {
      const counts = snapshot().counts
      return json({
        token: 'reviewed-token',
        policy: state.policy,
        containers: names.length,
        eligible: counts.included,
        conflicts: 0,
        existing_assets: null,
        excluded_assets: null,
        domain_changes: null,
        ownership_exceptions: null,
        leaving_assets: null,
        validation: [],
        summary: {
          included: counts.included,
          excluded: counts.excluded,
          pending: counts.needs_review,
          conflicting: counts.conflicts,
          unmapped: 0,
          newly_discovered: 0,
        },
        domain_summary: [],
      })
    }
    if (path.endsWith('/publish')) {
      expect(request.postDataJSON()).toEqual({
        preview_token: 'reviewed-token',
        launch_scan: false,
      })
      state.published++
      state.policy.status = 'published'
      return json(state.policy)
    }
    return json([])
  })
  await privateAccessMode(page)
  return state
}

// Shared navigation must preserve local catalog review state in both responsive layouts and themes.
for (const width of [1440, 390])
  for (const theme of ['light', 'dark']) {
    test(`shared catalog tabs retain local review state ${width} ${theme}`, async ({ page }) => {
      const state = await fixture(page, false)
      await page.setViewportSize({ width, height: 900 })
      await page.goto('/#admin/technical-metadata/source-systems/42/mapping-catalogs')
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
      const tabs = page.getByRole('tablist', { name: 'Catalog configuration' })
      const catalogs = tabs.getByRole('tab', { name: 'Catalogs', exact: true })
      const rules = tabs.getByRole('tab', { name: /^Rules\s+2$/ })
      const search = page.getByRole('searchbox', { name: 'Search catalogs' })
      // Discovery can replace the initial editor; wait for its classified catalog rows.
      await expect(
        page.getByRole('checkbox', { name: 'Select catalog bank_siba_dev', exact: true }),
      ).toBeVisible()
      await search.fill('bank')
      await expect(search).toHaveValue('bank')
      await catalogs.focus()
      await catalogs.press('Alt+ArrowRight')
      await expect(catalogs).toHaveAttribute('aria-selected', 'true')
      await catalogs.press('ArrowRight')
      await expect(rules).toBeFocused()
      await expect(rules).toHaveAttribute('aria-selected', 'true')
      await expect(page.locator('#catalog-worklist-rules-panel')).toHaveAttribute(
        'aria-labelledby',
        'catalog-worklist-rules-tab',
      )
      await rules.press('Home')
      await expect(catalogs).toBeFocused()
      await expect(search).toHaveValue('bank')
      expect(state.batches).toHaveLength(0)
      expect(state.published).toBe(0)
      expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(
        false,
      )
      await page.screenshot({ path: test.info().outputPath('catalog-tabs.png'), fullPage: true })
    })
  }

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [1920, 1080, 'dark'],
  [768, 1024, 'light'],
  [390, 844, 'dark'],
]) {
  test(`catalog overview is read-only and local ${width} ${theme}`, async ({ page }) => {
    await mkdir(evidence, { recursive: true })
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    const state = await fixture(page)
    await page.goto('/#admin/technical-metadata/source-systems/42/mapping-catalogs')
    await expect(
      page.getByRole('checkbox', { name: 'Select catalog bank_siba_dev', exact: true }),
    ).toBeVisible()
    await expect(page.getByRole('button', { name: /Manage legacy advanced rules/ })).toHaveCount(0)
    const ruleName = page.getByRole('textbox', { name: 'Rule name', exact: true })
    await ruleName.focus()
    const inputOutline = await ruleName.evaluate((input) => getComputedStyle(input).outline)
    const search = page.getByRole('searchbox', { name: 'Search catalogs' })
    await search.focus()
    await expect(page.locator('.scan-search')).toHaveCSS('outline', inputOutline)
    await expect(search).toHaveCSS('outline-style', 'none')
    await mkdir(focusEvidence, { recursive: true })
    await page.screenshot({
      path: `${focusEvidence}/focused-${width}-${theme}.png`,
      fullPage: true,
    })
    await page.getByRole('checkbox', { name: 'Select catalog bank_siba_dev', exact: true }).check()
    await expect(page.getByLabel('Selected catalog actions')).toBeVisible()
    await page.screenshot({
      path: `${evidence}/needs-review-${width}-${theme}.png`,
      fullPage: true,
    })
    const timings = []
    for (const label of ['Included', 'Excluded', 'Conflicts', 'All']) {
      const duration = await page
        .getByRole('button', { name: new RegExp(`^${label} \\d+$`) })
        .evaluate(async (button) => {
          const start = performance.now()
          button.click()
          await new Promise((resolve) =>
            requestAnimationFrame(() => requestAnimationFrame(resolve)),
          )
          return performance.now() - start
        })
      timings.push({ label, duration })
      expect(duration).toBeLessThan(100)
      await expect(page.getByRole('checkbox')).toHaveCount(0)
      await expect(page.getByLabel('Selected catalog actions')).toHaveCount(0)
      await expect(page.getByRole('heading', { name: 'Create rule' })).toHaveCount(0)
    }
    await page.getByRole('searchbox', { name: 'Search catalogs' }).fill('bank_')
    await expect(page.locator('.catalog-table tbody tr')).toHaveCount(5)
    await page.getByRole('searchbox', { name: 'Search catalogs' }).fill('does_not_exist')
    await expect(page.getByText('No catalogs match this search.')).toBeVisible()
    await page.getByRole('searchbox', { name: 'Search catalogs' }).fill('')
    await page.getByRole('button', { name: /^Excluded \d+$/ }).click()
    await page.getByRole('button', { name: 'Details for bank_excluded' }).click()
    await expect(page.getByText('Fixture catalog decision')).toBeVisible()
    await page.screenshot({ path: `${evidence}/overview-${width}-${theme}.png`, fullPage: true })
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)
    expect(overflow).toBe(false)
    expect(state.snapshots).toBe(1)
    expect(state.batches).toHaveLength(0)
    expect(errors).toEqual([])
    await writeFile(`${evidence}/tab-timings-${width}-${theme}.json`, JSON.stringify(timings))
  })
}

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [1920, 1080, 'dark'],
  [768, 1024, 'light'],
  [390, 844, 'dark'],
]) {
  test(`Unity Regex retirement remains staged until review ${width} ${theme}`, async ({ page }) => {
    await mkdir(regexEvidence, { recursive: true })
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    const state = await fixture(page, false)
    const legacy = {
      name: 'Old Regex inclusion',
      kind: 'catalog',
      match: 'regex',
      pattern: '^catalog_.*',
      logical_key: key.replace('1', '3'),
    }
    state.policy.scope_rules.push({ ...legacy, action: 'include' })
    state.policy.domain_rules.push({ ...legacy, action: 'unassigned' })
    await page.goto('/#admin/technical-metadata/source-systems/42/mapping-catalogs')
    await expect(
      page.getByText('Existing Regex rules were removed from this working copy.', { exact: false }),
    ).toBeVisible()
    await expect(
      page.getByRole('combobox', { name: 'Match type', exact: true }).locator('option'),
    ).toHaveText(['Exact', 'Glob'])
    expect(state.batches).toHaveLength(0)
    expect(state.policy.scope_rules.some((rule) => rule.match === 'regex')).toBe(true)
    await page.getByRole('button', { name: 'Refresh discovery', exact: true }).click()
    await expect(page.getByRole('dialog')).toHaveCount(0)
    await expect(page.getByText('Unpublished local changes', { exact: false })).toBeVisible()
    await page.screenshot({ path: `${regexEvidence}/source-${width}-${theme}.png`, fullPage: true })
    expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false)
    expect(state.batches).toHaveLength(0)
    await page.getByRole('button', { name: 'Publish', exact: true }).click()
    await expect(page).toHaveURL(/#admin\/technical-metadata\/source-systems\/42$/)
    expect(state.batches).toHaveLength(1)
    expect(state.batches[0].restore.scope_rules).toEqual(original.scope_rules)
    expect(state.batches[0].restore.domain_rules).toEqual(original.domain_rules)
    expect(state.published).toBe(1)
  })

  test(`Unity group Regex retirement retries safely and preserves historical filters ${width} ${theme}`, async ({
    page,
  }) => {
    await mkdir(regexEvidence, { recursive: true })
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    await fixture(page, false)
    const group = {
      id: 4,
      source_system_id: 42,
      name: 'Banking catalogs',
      source_rule_key: key,
      description: '',
      active: true,
      revision: 1,
      active_policy_id: 11,
      author_id: 1,
      created_at: '',
      updated_at: '',
      scope_count: 15,
      published_version: 1,
      source_rule: {
        key,
        name: 'Banking inclusion',
        rules: [
          {
            name: 'Banking inclusion',
            kind: 'catalog',
            match: 'glob',
            pattern: 'bank_*',
            action: 'include',
          },
        ],
        domain_kind: 'domain',
        domain_id: 2,
        domain_name: 'Finance',
        connected_group_id: 4,
      },
      members: [],
      capabilities: { administer: true, edit_policy: true, publish_policy: true, reason: '' },
    }
    const old = {
      id: 11,
      source_system_id: 42,
      group_id: 4,
      version: 1,
      revision: 1,
      group_revision: 1,
      status: 'published',
      author_id: 1,
      created_at: '',
      updated_at: '',
      published_at: '',
      settings: {
        default_scan_action: 'include',
        unmatched_domain_action: 'source_default',
        domain_rules: [],
        scope_rules: [
          {
            id: key,
            name: 'Old Regex filter',
            kind: 'table',
            match: 'regex',
            pattern: '^tmp_.*',
            action: 'exclude',
          },
          {
            id: key.replace('1', '2'),
            name: 'Keep Glob filter',
            kind: 'schema',
            match: 'glob',
            pattern: 'tmp_*',
            action: 'exclude',
          },
        ],
      },
    }
    const policies = [old]
    const saves = []
    await page.route('**/api/source-systems/42/filter-groups/**', (route) => {
      const path = new URL(route.request().url()).pathname
      if (path.endsWith('/workspace/summary'))
        return route.fulfill({
          json: {
            groups: [group],
            can_create: true,
            can_view_platform_policy: true,
            delegated_catalogs: 15,
            boundary_conflicts: 0,
            inclusion_rules: [group.source_rule],
          },
        })
      if (path.endsWith('/policies')) return route.fulfill({ json: policies })
      if (path.endsWith('/decisions')) return route.fulfill({ json: { items: [], total: 0 } })
      if (path.endsWith('/filters')) {
        const request = route.request().postDataJSON()
        saves.push(request)
        if (saves.length === 1)
          return route.fulfill({ status: 409, json: { detail: 'Please retry filter removal.' } })
        expect(request.group_revision).toBe(1)
        expect(request.active_policy_id).toBe(11)
        expect(request.settings.scope_rules).toEqual([old.settings.scope_rules[1]])
        const saved = { ...old, id: 12, version: 2, settings: request.settings }
        policies.push(saved)
        group.active_policy_id = 12
        group.revision = 2
        group.published_version = 2
        return route.fulfill({ json: saved })
      }
      return route.fulfill({ json: [] })
    })
    await page.goto('/#admin/technical-metadata/source-systems/42/filter-groups')
    await expect(page).toHaveURL(/\/filter-groups\?group=4/)
    await expect(page.getByRole('heading', { name: 'Filter Groups', exact: true })).toHaveCount(2)
    const navigation = page.getByRole('navigation', { name: 'Source system sections' })
    await expect(
      navigation.getByRole('link', { name: 'Filter Groups', exact: true }),
    ).toHaveAttribute('aria-current', 'page')
    await expect(
      page.getByRole('button', { name: 'Create Filter Group', exact: true }),
    ).toBeVisible()
    await expect(
      page.getByRole('searchbox', { name: 'Find Filter Group', exact: true }),
    ).toBeVisible()
    await page.getByRole('tab', { name: 'Additional filters', exact: true }).click()
    expect(saves).toHaveLength(0)
    await page.getByRole('button', { name: 'Remove legacy Regex filters', exact: true }).click()
    await expect(page.getByRole('dialog')).toContainText('broaden scan scope')
    await page.screenshot({
      path: test.info().outputPath('regex-removal-confirmation.png'),
      fullPage: true,
    })
    await page.keyboard.press('Escape')
    expect(saves).toHaveLength(0)
    await page.getByRole('button', { name: 'Remove legacy Regex filters', exact: true }).click()
    await page
      .getByRole('dialog')
      .getByRole('button', { name: 'Remove Regex filters', exact: true })
      .click()
    await expect(page.getByRole('alert')).toContainText('Please retry filter removal.')
    await page.getByRole('button', { name: 'Remove legacy Regex filters', exact: true }).click()
    await page
      .getByRole('dialog')
      .getByRole('button', { name: 'Remove Regex filters', exact: true })
      .click()
    await expect(
      page.getByText('Existing Regex filters removed. Exact and Glob filters are unchanged.'),
    ).toBeVisible()
    await expect(
      page.getByRole('combobox', { name: 'Match type', exact: true }).locator('option'),
    ).toHaveText(['Exact', 'Glob'])
    await expect(page.getByRole('button', { name: /^Keep Glob filter/ })).toBeVisible()
    expect(saves).toHaveLength(2)
    expect(old.settings.scope_rules[0].match).toBe('regex')
    await page.screenshot({ path: `${regexEvidence}/group-${width}-${theme}.png`, fullPage: true })
    await mkdir(filterGroupsEvidence, { recursive: true })
    await page.screenshot({
      path: `${filterGroupsEvidence}/workspace-${width}-${theme}.png`,
      fullPage: true,
    })
    expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false)
    await page.goto(
      '/#admin/technical-metadata/source-systems/42/filter-groups?group=4&groupTab=rules&groupPolicy=11',
    )
    await page.reload()
    await expect(page.getByText('Viewing saved version 1.', { exact: false })).toBeVisible()
    await page.getByRole('button', { name: /Old Regex filter/ }).click()
    await expect(page.getByRole('combobox', { name: 'Match type', exact: true })).toBeDisabled()
    await expect(page.getByRole('combobox', { name: 'Match type', exact: true })).toHaveValue(
      'regex',
    )
    expect(saves).toHaveLength(2)
  })
}

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [1920, 1080, 'dark'],
  [768, 1024, 'light'],
  [390, 844, 'dark'],
]) {
  test(`catalog rule actions stay side by side ${width} ${theme}`, async ({ page }) => {
    const actionEvidence = new URL('../../../test-results/catalog-rule-actions/', import.meta.url)
      .pathname
    await mkdir(actionEvidence, { recursive: true })
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    const state = await fixture(page, false)
    const rule = state.policy.scope_rules[0]
    rule.name = 'Include selected Bank catalogs'
    rule.pattern = 'bank_siba_dev'
    state.policy.scope_rules.push({ ...rule, pattern: 'bank_frtdl_dev' })
    await page.goto('/#admin/technical-metadata/source-systems/42/mapping-catalogs')
    await page.getByRole('tab', { name: /^Rules\s+2$/, exact: true }).click()
    const edit = page.getByRole('button', { name: `Edit rule ${rule.name}`, exact: true })
    const remove = page.getByRole('button', { name: `Delete rule ${rule.name}`, exact: true })
    // Measure both controls in one frame so automatic page scrolling cannot skew their alignment.
    const [editBox, removeBox] = await edit
      .locator('..')
      .locator('button')
      .evaluateAll((buttons) =>
        buttons.map((button) => {
          const bounds = button.getBoundingClientRect()
          return { x: bounds.x, y: bounds.y, width: bounds.width }
        }),
      )
    expect(editBox).not.toBeNull()
    expect(removeBox).not.toBeNull()
    expect(removeBox.y).toBeCloseTo(editBox.y, 1)
    expect(removeBox.x).toBeGreaterThanOrEqual(editBox.x + editBox.width)
    await remove.scrollIntoViewIfNeeded()
    await page.screenshot({
      path: `${actionEvidence}/actions-${width}-${theme}.png`,
      fullPage: true,
    })
    expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false)
    await edit.focus()
    await page.keyboard.press('Enter')
    await expect(page.getByRole('heading', { name: 'Edit rule', exact: true })).toBeVisible()
    await remove.focus()
    await page.keyboard.press('Enter')
    await expect(page.getByRole('dialog')).toContainText('Remove draft rule')
    await page.getByRole('button', { name: 'Remove catalog rule', exact: true }).click()
    await expect(remove).toHaveCount(0)
    expect(state.batches).toHaveLength(0)
  })

  test(`editing a catalog rule retains the full Banking selection ${width} ${theme}`, async ({
    page,
  }) => {
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    const state = await fixture(page, false)
    const names = [
      'bank_frtdl_dev',
      'bank_mortgages_dev',
      'bank_siba_dev',
      'bnkpaymentsdev',
      'bnksibadev',
      'bnkunifiedaggregatedlayerdev',
    ]
    const rule = state.policy.scope_rules[0]
    state.policy.scope_rules = [
      ...names.map((pattern) => ({ ...rule, name: 'Banking catalogs', pattern })),
      state.policy.scope_rules[1],
    ]
    state.policy.domain_rules = names.map((pattern) => ({
      ...state.policy.domain_rules[0],
      name: 'Banking catalogs',
      action: 'domain',
      domain_id: 2,
      pattern,
    }))
    state.domainChoices = [{ id: 2, name: 'Banking' }]
    await page.goto('/#admin/technical-metadata/source-systems/42/mapping-catalogs')
    await page.getByRole('tab', { name: /^Rules\s+2$/, exact: true }).click()
    await page
      .getByRole('button', { name: 'Edit rule Banking catalogs', exact: true })
      .press('Enter')
    const editor = page.locator('.rule-editor-panel')
    const expression = editor.getByRole('textbox', { name: 'Catalog name/expression' })
    await expect(expression).toHaveValue(names.join(', '))
    await expect(expression).toHaveAttribute('readonly')
    await expect(editor.getByText('6 exact catalog names selected.')).toBeVisible()
    await expect(editor.getByRole('combobox', { name: 'Data domain', exact: true })).toContainText(
      'Banking',
    )
    await editor.getByRole('textbox', { name: 'Rule name', exact: true }).fill('Updated Banking')
    await editor.getByRole('button', { name: 'Stage rule', exact: true }).click()
    await page.getByRole('button', { name: 'Edit rule Updated Banking', exact: true }).click()
    await expect(expression).toHaveValue(names.join(', '))
    await expect(editor.getByRole('combobox', { name: 'Data domain', exact: true })).toContainText(
      'Banking',
    )
    await expression.focus()
    await page.keyboard.press('End')
    await editor.screenshot({ path: test.info().outputPath('banking-rule-editor.png') })
    expect(state.batches).toEqual([])
    expect(state.published).toBe(0)
    expect(errors).toEqual([])
  })

  test(`direct Publish stays on mappings on failure and returns to overview on success ${width} ${theme}`, async ({
    page,
  }) => {
    await mkdir(publishEvidence, { recursive: true })
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    const errors = []
    const scans = []
    page.on('pageerror', (error) => errors.push(error.message))
    page.on('request', (request) => {
      if (request.method() === 'POST' && new URL(request.url()).pathname.endsWith('/sync'))
        scans.push(request.url())
    })
    const state = await fixture(page, false)
    let attempts = 0
    let pending
    await page.route('**/api/source-systems/42/scan-policies/2/publish', async (route) => {
      expect(route.request().postDataJSON()).toEqual({
        preview_token: 'reviewed-token',
        launch_scan: false,
      })
      if (++attempts === 1)
        return route.fulfill({
          status: 503,
          json: { detail: 'Publication temporarily unavailable' },
        })
      pending = route
    })
    await page.goto('/#admin/technical-metadata/source-systems/42/mapping-catalogs')
    const publish = page.getByRole('button', { name: /^Publish/ })
    await expect(publish).toBeEnabled()
    await publish.focus()
    await expect(publish).toBeFocused()
    await page.screenshot({
      path: `${publishEvidence}/mapping-${width}-${theme}.png`,
      fullPage: true,
    })
    await publish.click()
    await expect(page.getByRole('alert')).toContainText('Publication temporarily unavailable')
    await expect(page).toHaveURL(/\/42\/mapping-catalogs$/)
    await expect(publish).toBeEnabled()
    await expect(page.getByText('Policy ready to apply.', { exact: false })).toHaveCount(0)
    await page.screenshot({
      path: `${publishEvidence}/error-${width}-${theme}.png`,
      fullPage: true,
    })
    await publish.click()
    await expect.poll(() => attempts).toBe(2)
    await expect(publish).toBeDisabled()
    await expect(publish).toHaveText('Publishing…')
    await expect(page.getByRole('status')).toContainText(
      'Existing Assets update during the next metadata scan',
    )
    await page.screenshot({
      path: `${publishEvidence}/publishing-${width}-${theme}.png`,
      fullPage: true,
    })
    state.policy.status = 'published'
    state.published++
    await pending.fulfill({ json: state.policy })
    await expect(page).toHaveURL(/#admin\/technical-metadata\/source-systems\/42$/)
    await expect(page.locator('.scan-workflow')).toHaveCount(0)
    await expect(
      page
        .locator('.source-header-buttons')
        .getByRole('button', { name: 'Scan metadata', exact: true }),
    ).toBeEnabled()
    expect(scans).toEqual([])
    expect(errors).toEqual([])
    expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false)
    await page.screenshot({
      path: `${publishEvidence}/overview-${width}-${theme}.png`,
      fullPage: true,
    })
  })
}

test('stages locally, recovers one batch and publishes directly to the source overview', async ({
  page,
}) => {
  const state = await fixture(page, false)
  await page.goto('/#admin/technical-metadata/source-systems/42/mapping-catalogs')
  await page.getByRole('checkbox', { name: 'Select catalog bank_siba_dev', exact: true }).check()
  await page.getByRole('checkbox', { name: 'Select catalog bank_frtdl_dev', exact: true }).check()
  await page.getByRole('button', { name: 'Exclude', exact: true }).click()
  await page.getByPlaceholder('e.g. Exclude development catalogs').fill('Selected exclusions')
  await page.getByRole('button', { name: 'Stage rule', exact: true }).click()
  await expect(
    page.getByRole('checkbox', { name: 'Select catalog bank_siba_dev', exact: true }),
  ).toHaveCount(0)
  expect(state.batches).toHaveLength(0)
  expect(state.snapshots).toBe(1)
  await page.getByRole('button', { name: /^Excluded \d+$/ }).click()
  await expect(page.getByText('bank_siba_dev', { exact: true })).toBeVisible()
  await expect(page.getByText('bank_frtdl_dev', { exact: true })).toBeVisible()
  state.failBatchResponse = true
  await page.getByRole('button', { name: 'Publish', exact: true }).click()
  await expect(page.getByText('The response was interrupted.')).toBeVisible()
  await page.screenshot({ path: `${evidence}/batch-error.png`, fullPage: true })
  await page.getByRole('button', { name: 'Publish', exact: true }).click()
  await expect(page).toHaveURL(/#admin\/technical-metadata\/source-systems\/42$/)
  expect(state.batches).toHaveLength(2)
  expect(state.batches[0]).toEqual(state.batches[1])
  const exclusions = state.batches[0].restore.scope_rules.filter(
    (rule) => rule.name === 'Selected exclusions',
  )
  expect(exclusions.map((rule) => rule.pattern).sort()).toEqual(['bank_frtdl_dev', 'bank_siba_dev'])
  expect(new Set(exclusions.map((rule) => rule.logical_key)).size).toBe(1)
  expect(state.applied.size).toBe(1)
  await expect(
    page
      .locator('.source-header-buttons')
      .getByRole('button', { name: 'Scan metadata', exact: true }),
  ).toBeEnabled()
  await expect(page.getByText('Policy ready to apply.', { exact: false })).toHaveCount(0)
  expect(state.published).toBe(1)
})

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [1920, 1080, 'dark'],
  [768, 1024, 'light'],
  [390, 844, 'dark'],
]) {
  test(`Unity opt-in: zero Includes explains no-op and blocks scan action ${width} ${theme}`, async ({
    page,
  }) => {
    await mkdir(optInEvidence, { recursive: true })
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    const state = await fixture(page, false)
    state.policy.scope_rules = []
    state.policy.domain_rules = []
    await page.goto('/#admin/technical-metadata/source-systems/42/mapping-catalogs')
    await expect(
      page.getByRole('heading', {
        name: 'Give Data Domain teams ownership of their catalogs',
        exact: true,
      }),
    ).toBeVisible()
    await expect(
      page.getByText('No catalogs are enabled by this draft.', { exact: false }),
    ).toBeVisible()
    await expect(page.getByRole('button', { name: 'Needs review 205', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Included 0', exact: true })).toBeVisible()
    await page.screenshot({
      path: `${optInEvidence}/no-includes-${width}-${theme}.png`,
      fullPage: true,
    })
    await page.getByRole('button', { name: 'Publish', exact: true }).click()
    await expect(page).toHaveURL(/#admin\/technical-metadata\/source-systems\/42$/)
    await expect(
      page
        .locator('.source-header-buttons')
        .getByRole('button', { name: 'Scan metadata', exact: true }),
    ).toBeVisible()
    await page.screenshot({
      path: `${optInEvidence}/zero-scope-published-${width}-${theme}.png`,
      fullPage: true,
    })
    expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false)
    expect(state.published).toBe(1)
  })

  test(`Unity opt-in: publish Glob, block overlaps and match future names ${width} ${theme}`, async ({
    page,
  }) => {
    await mkdir(optInEvidence, { recursive: true })
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    const state = await fixture(page, false)
    state.policy.scope_rules = []
    state.policy.domain_rules = []
    state.catalogNames.push('bank_test_dev')
    await page.goto('/#admin/technical-metadata/source-systems/42/mapping-catalogs')
    await page.getByPlaceholder('e.g. Exclude development catalogs').fill('Bank admission')
    await page.getByRole('combobox', { name: 'Match type', exact: true }).selectOption('glob')
    await page.getByPlaceholder('e.g. dev_*').fill('bank_*')
    await page.getByRole('combobox', { name: 'Data domain', exact: true }).click()
    await page.getByRole('radio', { name: 'Unassigned', exact: true }).click()
    await page.getByRole('button', { name: 'Stage rule', exact: true }).click()
    expect(state.published).toBe(0)
    expect(state.policy.scope_rules).toHaveLength(0)
    await expect(page.getByRole('button', { name: 'Included 6', exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Publish', exact: true }).click()
    await expect(page).toHaveURL(/#admin\/technical-metadata\/source-systems\/42$/)
    expect(state.published).toBe(1)
    await page.goto('/#admin/technical-metadata/source-systems/42/mapping-catalogs')
    await page.getByPlaceholder('e.g. Exclude development catalogs').fill('Test catalog veto')
    await page
      .getByRole('group', { name: 'Action', exact: true })
      .getByText('Exclude', { exact: true })
      .click()
    await page.getByRole('combobox', { name: 'Match type', exact: true }).selectOption('glob')
    await page.getByPlaceholder('e.g. dev_*').fill('bank_test_*')
    await page.getByRole('button', { name: 'Stage rule', exact: true }).click()
    await expect(page.getByRole('button', { name: 'Excluded 0', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Included 5', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Conflicts 1', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Publish', exact: true })).toBeDisabled()
    expect(state.published).toBe(1)
    await page.getByRole('tab', { name: /^Rules\b/ }).click()
    await page.getByRole('button', { name: 'Delete rule Test catalog veto', exact: true }).click()
    await page.getByRole('button', { name: 'Remove catalog rule', exact: true }).click()
    await page.getByRole('tab', { name: 'Catalogs', exact: true }).click()
    state.catalogNames.push('bank_de', 'bank_test_qa')
    await page.reload()
    await expect(page.getByRole('button', { name: 'Included 8', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Excluded 0', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Needs review 200', exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Included 8', exact: true }).click()
    await expect(page.getByText('bank_test_dev', { exact: true })).toBeVisible()
    await expect(page.getByText('bank_test_qa', { exact: true })).toBeVisible()
    await expect(page.getByRole('checkbox')).toHaveCount(0)
    await page.screenshot({
      path: `${optInEvidence}/overlap-resolved-${width}-${theme}.png`,
      fullPage: true,
    })
    expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false)
    expect(errors).toEqual([])
  })
}

test('opens an empty legacy policy with every catalog in Needs review and no policy writes', async ({
  page,
}) => {
  const state = await fixture(page, false)
  state.policy = {
    ...state.policy,
    catalog_review_enabled: false,
    default_scan_action: 'include',
    scope_rules: [],
    domain_rules: [],
  }
  const baseline = structuredClone(state.policy)
  await page.goto('/#admin/technical-metadata/source-systems/42/mapping-catalogs')
  await expect(page.getByRole('button', { name: 'Needs review 205', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Included 0', exact: true })).toBeVisible()
  await expect(page.getByRole('tab', { name: /^Rules\s+0$/, exact: true })).toBeVisible()
  await expect(
    page.getByRole('progressbar', { name: 'Catalog resolution progress' }),
  ).toHaveAttribute('value', '0')
  await expect(
    page.getByRole('checkbox', { name: 'Select catalog bank_siba_dev', exact: true }),
  ).toBeVisible()
  expect(state.policy).toEqual(baseline)
  expect(state.batches).toHaveLength(0)
  expect(state.published).toBe(0)
})

test('keeps fetching visible until the complete snapshot is classified', async ({ page }) => {
  const state = await fixture(page, false)
  let release
  const prepared = new Promise((resolve) => {
    release = resolve
  })
  let requested = false
  await page.route('**/catalog-review/snapshot', async (route) => {
    requested = true
    await prepared
    await route.fallback()
  })
  await page.goto('/#admin/technical-metadata/source-systems/42/mapping-catalogs')
  await expect.poll(() => requested).toBe(true)
  await expect(page.getByRole('dialog')).toHaveAccessibleName('Fetching catalogs...')
  expect(state.discoveries).toBe(1)
  release()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(
    page.getByRole('checkbox', { name: 'Select catalog bank_siba_dev', exact: true }),
  ).toBeVisible()
  expect(state.snapshots).toBe(1)
})

test('blocks publication after a failed refreshed snapshot without losing staged rules', async ({
  page,
}) => {
  const state = await fixture(page, false)
  await page.goto('/#admin/technical-metadata/source-systems/42/mapping-catalogs')
  await page.getByRole('checkbox', { name: 'Select catalog bank_siba_dev', exact: true }).check()
  await page.getByRole('button', { name: 'Exclude', exact: true }).click()
  await page.getByPlaceholder('e.g. Exclude development catalogs').fill('Preserved exclusion')
  await page.getByRole('button', { name: 'Stage rule', exact: true }).click()
  await page.route(
    '**/catalog-review/snapshot',
    (route) =>
      route.fulfill({
        status: 503,
        json: { detail: 'Inventory unavailable' },
      }),
    { times: 1 },
  )
  await page.getByRole('button', { name: 'Refresh discovery', exact: true }).click()
  await expect(page.getByRole('dialog')).toHaveAccessibleName("Couldn't fetch catalogs")
  await page.getByRole('dialog').getByRole('button', { name: 'Close', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Publish', exact: true })).toBeDisabled()
  await expect(
    page.getByRole('region', { name: 'Catalog resolution workspace', exact: true }),
  ).toBeHidden()
  expect(state.batches).toHaveLength(0)
  expect(state.published).toBe(0)
  await page.screenshot({
    path: test.info().outputPath('failed-refresh-publication-blocked.png'),
    fullPage: true,
  })
  await page.getByRole('button', { name: 'Retry fetching', exact: true }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Publish', exact: true })).toBeEnabled()
  await expect(page.getByText('Unpublished local changes', { exact: false })).toBeVisible()
  expect(state.batches).toHaveLength(0)
})

test('distinguishes partial discovery and retries before presenting a complete inventory', async ({
  page,
}) => {
  const state = await fixture(page, false)
  let attempts = 0
  await page.route('**/catalog-discovery', (route) =>
    route.fulfill({
      json: { ...discoveryResult, status: ++attempts === 1 ? 'partially_succeeded' : 'succeeded' },
    }),
  )
  await page.goto('/#admin/technical-metadata/source-systems/42/mapping-catalogs')
  await expect(page.getByRole('dialog')).toHaveAccessibleName('Catalog discovery incomplete')
  expect(state.snapshots).toBe(0)
  await page
    .getByRole('dialog')
    .getByRole('button', { name: 'Retry fetching', exact: true })
    .click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(
    page.getByRole('checkbox', { name: 'Select catalog bank_siba_dev', exact: true }),
  ).toBeVisible()
  expect(attempts).toBe(2)
  expect(state.snapshots).toBe(1)
})

test('preserves local rules after cancelling tab navigation and an authoritative save rejection', async ({
  page,
}) => {
  const state = await fixture(page, false)
  const baseline = structuredClone(state.policy)
  await page.goto('/#admin/technical-metadata/source-systems/42/mapping-catalogs')
  await page.getByRole('checkbox', { name: 'Select catalog bank_siba_dev', exact: true }).check()
  await page.getByRole('button', { name: 'Exclude', exact: true }).click()
  expect(state.batches).toHaveLength(0)
  await expect(page.getByRole('combobox', { name: 'Data domain', exact: true })).toHaveCount(0)
  await page.getByPlaceholder('e.g. Exclude development catalogs').fill('Preserved exclusion')
  await page.getByRole('button', { name: 'Stage rule', exact: true }).click()
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  const navigationConfirmation = page.getByRole('dialog', {
    name: 'Discard unsaved changes?',
    exact: true,
  })
  await navigationConfirmation
    .getByRole('button', { name: 'Continue editing', exact: true })
    .click()
  expect(state.discoveries).toBe(1)
  expect(state.snapshots).toBe(1)
  state.rejectBatchOnce = true
  await page.getByRole('button', { name: 'Publish', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText(
    'The policy revision changed. Reload before saving.',
  )
  expect(state.policy).toEqual(baseline)
  expect(state.published).toBe(0)
  await expect(
    page.getByRole('status').filter({ hasText: 'Unpublished local changes.' }),
  ).toBeVisible()
  await page.getByRole('tab', { name: /^Rules\b/ }).click()
  await expect(page.getByRole('row').filter({ hasText: 'Preserved exclusion' })).toContainText(
    'bank_siba_dev',
  )
  expect(state.discoveries).toBe(1)
})

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [768, 1024, 'light'],
  [390, 844, 'dark'],
]) {
  test(`Discarding a glob once lets selected catalogs be assigned ${width} ${theme}`, async ({
    page,
  }) => {
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    await fixture(page, false)
    await page.goto('/#admin/technical-metadata/source-systems/42/mapping-catalogs')
    const name = page.getByPlaceholder('e.g. Exclude development catalogs')
    const expression = page.getByPlaceholder('e.g. dev_*')
    await name.fill('Unfinished rule')
    await page.getByRole('combobox', { name: 'Match type', exact: true }).selectOption('glob')
    await expression.fill('dev_*')

    const catalog = page.getByRole('checkbox', { name: 'Select catalog catalog_000', exact: true })
    const discard = page.getByRole('dialog', { name: 'Discard unsaved changes?' })
    await catalog.click()
    await expect(discard).toBeVisible()
    await page.screenshot({ path: test.info().outputPath('discard.png'), fullPage: true })
    await discard.getByRole('button', { name: 'Continue editing' }).click()
    await expect(catalog).not.toBeChecked()
    await expect(expression).toHaveValue('dev_*')

    await catalog.click()
    await discard.getByRole('button', { name: 'Discard changes' }).click()
    await expect(catalog).toBeChecked()
    await expect(expression).toHaveValue('')
    await page.getByRole('button', { name: 'Include & assign domain' }).click()
    await expect(discard).toHaveCount(0)
    await expect(expression).toHaveValue('catalog_000')
    await page.screenshot({ path: test.info().outputPath('assignment.png'), fullPage: true })

    await name.fill('Exact assignment')
    await page.getByRole('combobox', { name: 'Data domain', exact: true }).click()
    await page.getByRole('radio', { name: 'Unassigned', exact: true }).click()
    await page.getByRole('button', { name: 'Stage rule', exact: true }).click()
    await expect(page.getByText('Changes staged locally. Publish to activate them.')).toBeVisible()
    expect(errors).toEqual([])
  })
}

// Catalog ownership assigns exactly one permitted Domain, independently of its descendants.
for (const width of [1440, 1920, 768, 390])
  for (const theme of ['light', 'dark']) {
    test(`compact domain hierarchy ${width} ${theme}`, async ({ page }) => {
      const state = await fixture(page, false)
      state.domainChoices = [
        { id: 1, name: 'Corporate' },
        { id: 2, name: 'Finance' },
        { id: 3, name: 'Reporting' },
      ]
      await page.route('**/api/domains?**', (route) =>
        route.fulfill({
          json: [
            { id: 1, name: 'Corporate', parent_domain_id: null },
            { id: 2, name: 'Finance', parent_domain_id: 1 },
            { id: 3, name: 'Reporting', parent_domain_id: 2 },
            { id: 99, name: 'Restricted', parent_domain_id: 1 },
          ],
        }),
      )
      await page.setViewportSize({ width, height: 1000 })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      await page.goto('/#admin/technical-metadata/source-systems/42/mapping-catalogs')
      const picker = page.getByRole('combobox', { name: 'Data domain', exact: true })
      await picker.click()
      await expect(page.getByRole('radio', { name: 'Corporate', exact: true })).toBeVisible()
      await expect(page.getByRole('radio', { name: 'Finance', exact: true })).toHaveCount(0)
      await page.getByRole('button', { name: 'Expand Corporate', exact: true }).click()
      await page.getByRole('button', { name: 'Expand Finance', exact: true }).click()
      await expect(page.getByRole('radio', { name: 'Restricted', exact: true })).toHaveCount(0)
      await expect(picker).toHaveAttribute('aria-expanded', 'true')
      await page.screenshot({
        path: test.info().outputPath(`domain-tree-${width}-${theme}.png`),
        fullPage: true,
      })
      // The label should select a child even when the search field has focus.
      const menu = page.getByRole('dialog', { name: 'Data domain' })
      const search = menu.getByRole('searchbox', { name: 'Search data domains…', exact: true })
      await search.focus()
      await menu.getByText('Reporting', { exact: true }).click()
      await expect(picker).toContainText('Reporting')
      await expect(picker).toHaveAttribute('aria-expanded', 'false')
      await picker.click()
      await expect(page.getByRole('radio', { checked: true })).toHaveCount(1)
      await search.fill('Finance')
      // The empty space at the left of the row is also part of the selection target.
      await menu
        .getByRole('listitem')
        .filter({ has: page.getByRole('radio', { name: 'Finance', exact: true }) })
        .click({ position: { x: 4, y: 12 } })
      await expect(picker).toContainText('Finance')
      await picker.click()
      // The radio remains available to keyboard users after expanding the selection target.
      const corporate = menu.getByRole('radio', { name: 'Corporate', exact: true })
      await corporate.focus()
      await corporate.press('Space')
      await expect(picker).toContainText('Corporate')
      await picker.focus()
      await page.keyboard.press('Enter')
      await page.keyboard.press('Escape')
      await expect(picker).toBeFocused()
      expect(await picker.evaluate((el) => el.getBoundingClientRect().height)).toBeLessThanOrEqual(
        40,
      )
      expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(
        false,
      )
      expect(state.batches).toEqual([])
    })
  }

for (const sourceType of ['unity_catalog', 'databricks_unity_catalog', 'mysql']) {
  test(`mapping tab is Unity-specific and connection editing ends after save ${sourceType}`, async ({
    page,
  }) => {
    // Catalog configuration is a direct destination; saving a connection never opens it implicitly.
    await fixture(page, false)
    if (sourceType !== 'unity_catalog') {
      const profile = profiles.find((item) => item.source_types.includes(sourceType))
      await page.route('**/api/source-systems/42', (route) =>
        route.fulfill({
          json: { ...source, source_type: sourceType, connector_configuration: profile },
        }),
      )
    }
    await page.goto('/#admin/technical-metadata/source-systems/42/settings')
    const mappingTab = page.getByRole('link', { name: 'Mapping Catalogs', exact: true })
    if (sourceType === 'mysql') {
      await expect(mappingTab).toHaveCount(0)
      return
    }
    await expect(mappingTab).toBeVisible()
    const tabs = await page
      .getByRole('navigation', { name: 'Source system sections' })
      .getByRole('link')
      .allTextContents()
    const labels = tabs.map((label) => label.trim())
    expect(labels.indexOf('Mapping Catalogs')).toBeGreaterThanOrEqual(0)
    expect(labels.indexOf('Mapping Catalogs')).toBeLessThan(labels.indexOf('Filter Groups'))
    await mappingTab.click()
    await expect(page).toHaveURL(/mapping-catalogs$/)
    await expect(page.getByRole('heading', { name: 'Mapping Catalogs', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Publish', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Back to connection', exact: true })).toHaveCount(
      0,
    )
    await page.goto('/#admin/technical-metadata/source-systems/42/edit')
    await page.getByRole('button', { name: 'Next', exact: true }).click()
    await expect(page.getByRole('button', { name: 'Save changes', exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Save changes', exact: true }).click()
    await expect(page).toHaveURL(/settings$/)
    await expect(page.getByRole('heading', { name: 'Mapping Catalogs', exact: true })).toHaveCount(
      0,
    )
  })
}

for (const [width, height] of [
  [1440, 1320],
  [1920, 1080],
  [768, 1024],
  [390, 844],
])
  for (const theme of ['light', 'dark'])
    test(`catalog ownership introduction matches approved mockup ${width} ${theme}`, async ({
      page,
    }) => {
      // The approved explanatory block introduces ownership and explicit Filter Group access before the mapping workspace.
      await fixture(page)
      await page.setViewportSize({ width, height })
      await page.addInitScript(
        (appearance) => localStorage.setItem('marketplace-appearance', appearance),
        theme,
      )
      await page.goto('/#admin/technical-metadata/source-systems/42/mapping-catalogs')
      const introduction = page.getByRole('region', {
        name: 'Give Data Domain teams ownership of their catalogs',
      })
      await expect(introduction).toBeVisible()
      await expect(introduction.getByRole('listitem')).toHaveCount(3)
      await expect(introduction).toContainText('Use Filter Groups to authorize team members')
      await expect(introduction).toContainText(
        'Only administrators can change catalog-to-domain mappings.',
      )
      await expect(
        page.getByText('Create rules to work through discovered catalogs.', { exact: false }),
      ).toHaveCount(0)
      await expect(
        page.getByText('Unity Catalog asset scanning is opt-in.', { exact: false }),
      ).toHaveCount(0)
      const steps = await introduction.getByRole('listitem').evaluateAll((items) =>
        items.map((item) => ({
          top: item.getBoundingClientRect().top,
          left: item.getBoundingClientRect().left,
        })),
      )
      if (width > 768) expect(new Set(steps.map((item) => item.top)).size).toBe(1)
      else expect(new Set(steps.map((item) => item.left)).size).toBe(1)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.getByRole('button', { name: 'Excluded 1', exact: true }).click()
      await page.getByRole('button', { name: 'Details for bank_excluded', exact: true }).click()
      await page.getByRole('heading', { name: 'Mapping Catalogs', exact: true }).click()
      await mkdir('../test-results/mapping-introduction-implementation', { recursive: true })
      await page.screenshot({
        path: `../test-results/mapping-introduction-implementation/page-${width}-${theme}.png`,
        fullPage: true,
      })
      await introduction.screenshot({
        path: `../test-results/mapping-introduction-implementation/block-${width}-${theme}.png`,
      })
      await expect(page.getByRole('button', { name: 'Publish', exact: true })).toBeEnabled()
    })

test('Mapping Catalogs loads immediately while a metadata scan remains running', async ({
  page,
}) => {
  // Navigating to mappings fetches names independently; it must never call a cancellation or setup-save API.
  const state = await fixture(page, false)
  const run = {
    id: 999,
    source_system_id: 42,
    status: 'running',
    job_kind: 'scan',
    trigger_type: 'manual',
    started_at: '2026-11-28T20:00:00Z',
    created_at: '2026-11-28T20:00:00Z',
    completed_at: null,
  }
  await page.route(/\/api\/source-systems\/42(?:\?.*)?$/, (route) =>
    route.fulfill({
      json: { ...source, active_sync_run: run, latest_sync_run: run, sync_status: 'running' },
    }),
  )
  await page.route('**/api/source-systems/42/sync-runs?**', (route) =>
    route.fulfill({ json: { items: [run], total: 1 } }),
  )
  await page.route('**/api/source-systems/42/sync-runs/999', (route) =>
    route.fulfill({ json: run }),
  )
  await page.route('**/api/source-systems/42/sync-runs/999/events', (route) =>
    route.fulfill({ contentType: 'text/event-stream', body: '' }),
  )
  await page.route('**/api/source-systems/42/sync-runs/999/progress', (route) =>
    route.fulfill({
      json: {
        run_id: 999,
        source_system_id: 42,
        status: 'running',
        activities: [],
        assets_discovered: 0,
        assets_created: 0,
        assets_updated: 0,
        assets_unchanged: 0,
      },
    }),
  )
  const cancelled = []
  page.on('request', (request) => {
    if (
      request.url().includes('/cancel') ||
      (request.method() === 'PUT' && request.url().endsWith('/setup'))
    )
      cancelled.push(request.url())
  })
  await page.goto('/#admin/technical-metadata/source-systems/42/settings')
  await page.getByRole('link', { name: 'Mapping Catalogs', exact: true }).click()
  await expect(
    page.getByRole('checkbox', { name: 'Select catalog bank_siba_dev', exact: true }),
  ).toBeVisible()
  expect(state.discoveries).toBe(1)
  expect(cancelled).toEqual([])
  await expect(
    page.getByText('Scan cancelled. Review scan history before retrying.', { exact: true }),
  ).toHaveCount(0)
  await page.screenshot({
    path: '../test-results/catalog-loading-during-scan/mapping-with-running-scan.png',
    fullPage: true,
  })
})

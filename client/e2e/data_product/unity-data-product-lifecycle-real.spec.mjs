import { expect, test } from '@playwright/test'
import { readFileSync, writeFileSync, mkdirSync, existsSync } from 'node:fs'
import { join } from 'node:path'

// Explicit manifests isolate each live run without resetting shared source or publication history.
const manifest = process.env.UNITY_LIFECYCLE_MANIFEST
const fixture = manifest ? JSON.parse(readFileSync(manifest, 'utf8')) : null
test.skip(!fixture, 'Requires an explicitly prepared, uniquely owned live lifecycle fixture.')
test.setTimeout(600000)
let context, page
const diagnostics = []
const root = fixture?.artifact_dir
const sourcePath = `/source-systems/${fixture?.source_id}`
let productPath = `/data-products/${fixture?.product_id}`

function save(name, value) {
  // Preserve readable, credential-free evidence independently of runner output.
  writeFileSync(
    join(root, name),
    typeof value === 'string' ? value : JSON.stringify(value, null, 2),
  )
}
async function get(path) {
  // Read persisted contracts through the same authorized session as the browser.
  const response = await page.request.get(`/api${path}`)
  expect(response.ok(), `${path}: HTTP ${response.status()}`).toBe(true)
  return response.json()
}
async function screenshot(name) {
  // Keep scenario screenshots separate from the repository's design references.
  await page.screenshot({ path: join(root, 'screenshots', `${name}.png`), fullPage: true })
}
async function detail(version) {
  // Confirm the browser's displayed release, rather than relying on a save notification.
  await page.goto(`/#products/${fixture.product_id}`)
  await expect(page.locator('.product-version-badge')).toHaveText(`v${version}`)
}
async function snapshot(label, version) {
  // Pin immutable release evidence alongside mutable lifecycle and compatibility state.
  const release = await get(`${productPath}/releases/${version}`)
  const yaml = await get(`${productPath}/releases/${version}/yaml`)
  save(`baselines/${label}-release.json`, release)
  save(`baselines/${label}-product.json`, await get(productPath))
  save(`baselines/${label}-compatibility.json`, await get(`${productPath}/compatibility`))
  save(`yaml/${label}.yaml`, yaml.yaml_text)
  return release
}
async function scan(label) {
  // Queue synchronization through the actual source UI and await its durable terminal record.
  await page.goto(`/#admin/technical-metadata/source-systems/${fixture.source_id}`)
  const button = page.getByRole('button', { name: 'Scan metadata', exact: true })
  await expect(button).toBeEnabled()
  const queued = page.waitForResponse(
    (r) => r.url().includes(`${sourcePath}/sync`) && r.request().method() === 'POST',
  )
  await button.click()
  const response = await queued
  expect(response.ok()).toBe(true)
  const job = await response.json()
  save(`logs/${label}-queued.json`, job)
  let run
  await expect
    .poll(
      async () => {
        run = (await get(`${sourcePath}/sync-runs?limit=1`)).items[0]
        return run.status
      },
      { timeout: 540000, intervals: [250, 500, 1000, 2000] },
    )
    .toMatch(/^(succeeded|partially_succeeded|failed|cancelled)$/)
  save(`logs/${label}-scan.json`, run)
  await screenshot(`${label}-scan-complete`)
  await page.reload()
  await expect(button).toBeEnabled()
  return run
}
async function historyUnchanged() {
  // Re-read every earlier release; scanning or publication must never rewrite its evidence.
  for (const version of ['1.0.0', '1.0.1', '1.1.0']) {
    const file = join(root, 'baselines', `${version}-release.json`)
    let original
    try {
      original = JSON.parse(readFileSync(file, 'utf8'))
    } catch {
      continue
    }
    const now = await get(`${productPath}/releases/${version}`)
    for (const key of [
      'id',
      'created_at',
      'updated_at',
      'declaration',
      'schema_snapshot',
      'declaration_sha256',
      'schema_snapshot_sha256',
      'declaration_yaml',
    ])
      expect(now[key], `${version}: immutable ${key}`).toEqual(original[key])
  }
}
async function unityTable(name) {
  // Source verification uses Unity Catalog directly, independently of Marketplace metadata.
  const response = await page.request.get(
    `${fixture.unity_url}/api/2.1/unity-catalog/tables/${fixture.catalog}.${fixture.schema}.${name}`,
  )
  return { status: response.status(), table: response.ok() ? await response.json() : null }
}
async function rename(from, to) {
  // The installed server exposes its provider-preserving rename through the Delta REST surface.
  const response = await page.request.post(
    `${fixture.unity_url}/api/2.1/unity-catalog/delta/v1/catalogs/${fixture.catalog}/schemas/${fixture.schema}/tables/${from}/rename`,
    { data: { 'new-name': to } },
  )
  save(`logs/unity-rename-${from}-to-${to}.json`, {
    status: response.status(),
    body: await response.text(),
  })
  expect(response.ok(), 'Unity Catalog rename must succeed without replacing the table').toBe(true)
}

async function inventory() {
  // Exhaust the source's persisted inventory so inserted records are distinct from existing Assets.
  const assets = []
  for (let offset = 0; ; offset += 100) {
    const result = await get(`${sourcePath}/assets?limit=100&offset=${offset}`)
    assets.push(...result.items)
    if (assets.length >= result.total) return assets
  }
}

async function choose(id, label) {
  // Shared selects expose their business choices through accessible options.
  await page.locator(`#${id}`).click()
  await page.getByRole('option', { name: new RegExp(`^${label}`) }).click()
}

async function signIn(loginPage, username, password) {
  // Wait for the intended identity before navigating to authenticated pages or starting traces.
  await loginPage.goto('/')
  await loginPage.getByRole('button', { name: 'Sign in / Register' }).click()
  await loginPage.getByLabel('Username', { exact: true }).fill(username)
  await loginPage.getByLabel('Password', { exact: true }).fill(password)
  const login = loginPage.waitForResponse(
    (response) =>
      response.url().endsWith('/api/auth/login') && response.request().method() === 'POST',
  )
  await loginPage.getByRole('button', { name: 'Sign in', exact: true }).click()
  expect((await login).status()).toBe(200)
  const session = await loginPage.request.get('/api/auth/session')
  expect(session.ok()).toBe(true)
  expect((await session.json()).username).toBe(username)
}

async function ownerAcknowledgement() {
  // The nominated owner accepts responsibility in a separate real authenticated browser session.
  const ownerContext = await context.browser().newContext({ baseURL: fixture.base_url })
  const ownerPage = await ownerContext.newPage()
  try {
    await signIn(ownerPage, fixture.owner_username, process.env.E2E_OWNER_PASSWORD)
    await expect(ownerPage.getByRole('heading', { name: 'Discover trusted data' })).toBeVisible()
    await ownerContext.tracing.start({ screenshots: true, snapshots: true, sources: true })
    await ownerPage.goto('/#my-tasks')
    await ownerPage
      .getByRole('button', {
        name: `Acknowledge ownership of ${fixture.product_name}`,
        exact: true,
      })
      .click()
    const dialog = ownerPage.getByRole('dialog', { name: 'Acknowledge ownership?' })
    await dialog
      .getByLabel('Motivation')
      .fill(
        'I accept ownership and publication responsibility for this isolated synthetic Banking lifecycle test product.',
      )
    await ownerPage.screenshot({
      path: join(root, 'screenshots/07-ownership-acknowledgement.png'),
      fullPage: true,
    })
    await dialog.getByRole('button', { name: 'Acknowledge', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    await ownerContext.tracing.stop({ path: join(root, 'traces/owner-acknowledgement.zip') })
  } finally {
    await ownerContext.close()
  }
}

function publishedFields(product) {
  // Compatibility changes must not make the published Product or its business timestamp look revised.
  return Object.fromEntries(
    Object.entries(product).filter(
      ([key]) =>
        !['compatibility_status', 'compatibility_version', 'compatibility_checked_at'].includes(
          key,
        ),
    ),
  )
}

test.beforeAll(async ({ browser }) => {
  // Reuse existing accounts through real sign-in; never forge cookies or change account roles.
  mkdirSync(root, { recursive: true })
  context = await browser.newContext({
    baseURL: fixture.base_url,
    viewport: { width: 1440, height: 1000 },
  })
  page = await context.newPage()
  page.on('console', (message) => {
    if (message.type() === 'error') diagnostics.push({ type: 'console', message: message.text() })
  })
  page.on('pageerror', (error) => diagnostics.push({ type: 'pageerror', message: error.message }))
  page.on('requestfailed', (request) =>
    diagnostics.push({ type: 'network', url: request.url(), error: request.failure() }),
  )
  page.on('response', (response) => {
    if (response.status() >= 400)
      diagnostics.push({ type: 'http', url: response.url(), status: response.status() })
  })
  await signIn(page, process.env.E2E_USERNAME, process.env.E2E_PASSWORD)
  await expect(page.getByRole('heading', { name: 'Discover trusted data' })).toBeVisible()
  // Begin tracing after authentication so credentials never enter preserved artifacts.
})
test.beforeEach(async () => {
  // Retain a trace even when a soft business assertion fails.
  await context.tracing.start({ screenshots: true, snapshots: true, sources: true })
})
test.afterEach(async ({ browserName: _browserName }, info) => {
  // Keep per-scenario outcomes across worker restarts following an assertion failure.
  await screenshot(`scenario-${info.title.slice(0, 2)}-final`).catch(() => {})
  await context.tracing.stop({
    path: join(root, 'traces', `scenario-${info.title.slice(0, 2)}.zip`),
  })
  save(`logs/suite-browser-${info.title.slice(0, 2)}.json`, diagnostics)
  let results = []
  try {
    results = JSON.parse(readFileSync(join(root, 'suite-results.json'), 'utf8'))
  } catch {
    /* First scenario starts the ledger. */
  }
  results.push({
    scenario: info.title,
    status: info.status,
    errors: info.errors.map((error) => error.message),
  })
  save('suite-results.json', results)
})
test.afterAll(async () => {
  // Always restore the dedicated table if an interrupted breaking-change scenario left it renamed.
  if (page) {
    const renamed = await unityTable(fixture.renamed_table)
    if (renamed.status === 200) await rename(fixture.renamed_table, fixture.original_table)
    await context.close()
  }
})

test('01 Sign in and verify administrator navigation', async () => {
  // The preparatory UI login and this fresh login both establish the real administrator identity.
  expect((await get('/auth/session')).username).toBe(process.env.E2E_USERNAME)
  await expect(page.getByRole('link', { name: 'Data products', exact: true })).toBeVisible()
  await screenshot('01-suite-sign-in')
  await page.goto(`/#admin/technical-metadata/source-systems/${fixture.source_id}`)
  await expect(
    page.getByRole('heading', { name: fixture.source_name ?? 'Unity Catalog', exact: true }),
  ).toBeVisible()
})
test('02 Reuse Unity Catalog and test persisted connectivity', async () => {
  // Reuse avoids duplicating the existing local source and its discovered asset identities.
  await page.goto(`/#admin/technical-metadata/source-systems/${fixture.source_id}`)
  await page.getByRole('button', { name: 'Test connection', exact: true }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Connection successful' })).toBeVisible()
  const connection = await get(`${sourcePath}/connection`)
  expect(connection.port).toBe(Number(new URL(fixture.unity_url).port))
  expect(connection.last_connection_test_status).toBe('succeeded')
  save('comparisons/connection-reverified.json', connection)
  await screenshot('02-suite-connected')
})
test('03 Verify UI-published banking glob mapping after reload', async () => {
  // Verify the exact Banking mapping for this fixture without relying on unrelated shared rules.
  const pattern = fixture.domain_pattern ?? 'banking_*'
  const policies = await get(`${sourcePath}/scan-policies`)
  const published = policies.find((policy) => policy.status === 'published')
  const rule = published.domain_rules.find((entry) => entry.pattern === pattern)
  expect(rule).toMatchObject({ kind: 'catalog', match: 'glob', domain_id: fixture.domain_id ?? 7 })
  await page.goto(`/#admin/technical-metadata/source-systems/${fixture.source_id}/settings`)
  const ruleCount = published.scope_rules.length + published.domain_rules.length
  await page.getByText(`View published rules (${ruleCount})`, { exact: true }).click()
  await expect(
    page.getByText(`Bank · catalog · glob “${pattern}” · domain`, { exact: true }),
  ).toBeVisible()
  await screenshot('03-suite-persisted-mapping')
})
test('04 Reconcile the UI-triggered initial scan', async () => {
  // Count source totals separately from newly inserted records; the full reconciliation is preserved.
  const before = await inventory()
  save('comparisons/marketplace-before.json', before)
  const run = await scan('04-initial')
  expect(run.scope_json).toMatchObject({
    effective: { include_columns: true },
    requested: { include_relationships: true },
  })
  const after = await inventory()
  save('comparisons/marketplace-after-initial.json', after)
  const counts = Object.fromEntries(
    ['catalog', 'schema', 'table', 'view', 'column'].map((kind) => [
      kind,
      {
        before: before.filter((a) => a.asset_type_code === kind).length,
        after: after.filter((a) => a.asset_type_code === kind).length,
        source: fixture.expected_counts[kind],
      },
    ]),
  )
  save('comparisons/counts.json', counts)
  for (const [kind, values] of Object.entries(counts))
    expect(values.after, kind).toBe(values.source)
  expect(run.assets_created).toBe(fixture.expected_created)
  expect(after.length - before.length).toBe(fixture.expected_created)
  expect(new Set(after.map((a) => a.id)).size).toBe(after.length)
  const tables = after.filter((a) => a.asset_type_code === 'table')
  const sourceTables = JSON.parse(
    readFileSync(join(root, 'comparisons/unity-inventory-before-scan.json'), 'utf8'),
  ).tables
  expect(tables.map((a) => a.metadata_json._source_sync.properties.table_id).sort()).toEqual(
    sourceTables.map((t) => t.table_id).sort(),
  )
  await page.goto('/#assets')
  await page.getByLabel('Search data assets', { exact: true }).fill(fixture.original_table)
  await expect(page.getByText(fixture.original_table, { exact: true })).toBeVisible()
  await screenshot('05-discovered-test-assets')
  expect.soft(run.status, 'Scan acceptance requires a successful terminal result').toBe('succeeded')
})
test('05 Create, acknowledge ownership and publish immutable v1.0.0 through UI', async () => {
  // Creation and both ownership decisions use real UI writes before the initial immutable publication.
  await page.goto('/#products/create')
  await page.locator('#data-product-name').fill(fixture.product_name)
  await page.locator('#data-product-definition').fill(fixture.initial_description)
  await choose('data-product-domain', 'Banking')
  await choose('data-product-type', 'Subject-oriented')
  await choose('data-product-status', 'Build')
  await choose('data-product-frequency', 'Daily')
  await page.locator('input[type=radio][value=false]').check()
  await page.locator('#data-product-owner').click()
  await page.getByRole('searchbox', { name: 'Search people...' }).fill(fixture.owner_username)
  await page
    .getByRole('option')
    .filter({ hasText: fixture.owner_name ?? 'Giulia Romano' })
    .click()
  await page.getByRole('button', { name: 'Add data assets', exact: true }).click()
  await page.getByLabel('Search data assets', { exact: true }).fill(fixture.table_prefix)
  for (const name of fixture.initial_tables)
    await page.getByRole('checkbox', { name: new RegExp(`^${name}`) }).check()
  await screenshot('06-creation-asset-selection')
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  await page
    .getByLabel('Why are you adding these assets?', { exact: true })
    .fill('Validate the governed synthetic Banking contract and automatic source recovery.')
  await page.getByRole('button', { name: 'Add assets', exact: true }).click()
  await page.getByRole('button', { name: 'Continue', exact: true }).click()
  await screenshot('06-data-product-creation')
  const creation = page.waitForResponse(
    (r) => r.url().endsWith('/data-products/ui-creations') && r.request().method() === 'POST',
  )
  await page.getByRole('button', { name: 'Create data product', exact: true }).click()
  const created = await creation
  expect(created.status()).toBe(201)
  const draft = await created.json()
  fixture.product_id = draft.id
  productPath = `/data-products/${draft.id}`
  writeFileSync(manifest, JSON.stringify(fixture, null, 2))
  save('baselines/product-created.json', draft)
  expect(draft).toMatchObject({
    status: 'build',
    ownership_acknowledged: false,
    current_published_version: null,
  })
  await page.goto(`/#products/${draft.id}/edit`)
  await choose('data-product-status', 'Published')
  await page.locator('.data-product-editor__save').click()
  await expect(page.getByRole('alert')).toContainText(/acknowledge/i)
  await screenshot('07-ownership-required')
  expect((await get(`${productPath}/release-summaries`)).total).toBe(0)
  await ownerAcknowledgement()
  const acknowledged = await get(productPath)
  expect(acknowledged.ownership_acknowledged).toBe(true)
  save('baselines/ownership-acknowledged.json', acknowledged)
  await page.reload()
  await choose('data-product-status', 'Published')
  // The ownership task is complete, but only a successful publication can finish this scenario.
  const publication = page.waitForResponse(
    (response) =>
      response.url().endsWith(`${productPath}/ui-updates`) && response.request().method() === 'PUT',
  )
  await page.locator('.data-product-editor__save').click()
  const published = await publication
  const publicationBody = await published.json()
  save('logs/05-publication-response.json', { status: published.status(), body: publicationBody })
  expect(published.request().postDataJSON()).toMatchObject({ status: 'published' })
  expect(published.status(), JSON.stringify(publicationBody)).toBe(200)
  expect(publicationBody).toMatchObject({
    id: draft.id,
    status: 'published',
    current_published_version: '1.0.0',
  })
  await expect(page).toHaveURL(/#products$/)
  await detail('1.0.0')
  await page.reload()
  await expect(page.locator('.product-version-badge')).toHaveText('v1.0.0')
  const product = await get(productPath)
  expect(product).toMatchObject({
    status: 'published',
    ownership_acknowledged: true,
    data_product_owner_id: fixture.owner_id ?? 99,
    current_published_version: '1.0.0',
  })
  const history = await get(`${productPath}/release-summaries`)
  expect(history.total).toBe(1)
  expect(history.items).toMatchObject([{ data_product_id: product.id, version: '1.0.0' }])
  const release = await get(`${productPath}/releases/1.0.0`)
  expect(release).toMatchObject({
    id: history.items[0].id,
    data_product_id: product.id,
    version: '1.0.0',
  })
  expect(
    Object.values(release.schema_snapshot.elements).filter((e) => e.kind === 'column'),
  ).toHaveLength(16)
  await historyUnchanged()
  await snapshot('1.0.0', '1.0.0')
  await screenshot('08-published-1.0.0')
  await page.getByRole('button', { name: 'View contract', exact: true }).click()
  await expect(page.getByLabel('Complete read-only ODPS YAML')).toContainText('version: 1.0.0')
  await screenshot('09-suite-initial-yaml')
  await page.keyboard.press('Escape')
  await scan('05-assess-1.0.0')
  const assessed = await get(`${productPath}/compatibility`)
  save('baselines/1.0.0-after-scan-compatibility.json', assessed)
  expect
    .soft(
      assessed.status,
      'Expected healthy compatibility after an unchanged complete metadata scan',
    )
    .toBe('compatible')
})
test('06 Description-only UI update publishes v1.0.1', async () => {
  // An ordinary description save must publish only a patch and retain the original schema.
  test.skip(!existsSync(join(root, 'baselines/1.0.0-release.json')), 'Requires Published v1.0.0.')
  await page.goto(`/#products/${fixture.product_id}/edit`)
  await page.locator('#data-product-definition').fill(fixture.revised_description)
  await page.locator('.data-product-editor__save').click()
  await expect(page).toHaveURL(/#products$/)
  await detail('1.0.1')
  await screenshot('10-description-revision-1.0.1')
  const release = await snapshot('1.0.1', '1.0.1')
  const original = JSON.parse(readFileSync(join(root, 'baselines/1.0.0-release.json'), 'utf8'))
  expect(release.schema_snapshot).toEqual(original.schema_snapshot)
  expect(release.schema_snapshot_sha256).toBe(original.schema_snapshot_sha256)
  expect((await get(productPath)).definition).toBe(fixture.revised_description)
  await historyUnchanged()
  await scan('06-assess-1.0.1')
  const assessment = await get(`${productPath}/compatibility`)
  save('baselines/1.0.1-after-scan-compatibility.json', assessment)
  expect
    .soft(assessment.status, 'Metadata-only patch should remain healthy after rescan')
    .toBe('compatible')
})
test('07 Add a scanned table and publish v1.1.0 through validation', async () => {
  // Existing memberships stay pinned while the explicit third output is staged and reviewed.
  test.skip(!existsSync(join(root, 'baselines/1.0.1-release.json')), 'Requires Published v1.0.1.')
  await page.goto(`/#products/${fixture.product_id}/edit`)
  await page.getByRole('button', { name: /Manage data assets/ }).click()
  await page.getByRole('button', { name: 'Add data assets', exact: true }).click()
  await page.getByLabel('Search data assets', { exact: true }).fill(fixture.added_table)
  await page.getByRole('checkbox', { name: new RegExp(`^${fixture.added_table}`) }).check()
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  await page
    .getByLabel('Why are you adding these assets?', { exact: true })
    .fill(
      'Extend the synthetic Banking output contract with savings while retaining all existing tables.',
    )
  await page.getByRole('button', { name: 'Add assets', exact: true }).click()
  await page.getByRole('button', { name: 'Go to publish', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Publish a Data Product release' })
  await expect(dialog.getByLabel('Semantic version')).toHaveValue('1.1.0')
  await dialog.getByRole('button', { name: 'Validate publication', exact: true }).click()
  await expect(dialog.getByRole('heading', { name: 'Publication preview' })).toBeVisible()
  await expect(dialog.getByRole('button', { name: 'Publish validated release' })).toBeDisabled()
  await dialog.getByRole('checkbox', { name: /I confirm this validated release/ }).check()
  await screenshot('11-addition-validated-preview')
  await dialog.getByRole('button', { name: 'Publish validated release', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  await detail('1.1.0')
  await screenshot('11-table-addition-1.1.0')
  const release = await snapshot('1.1.0', '1.1.0')
  expect(
    Object.values(release.schema_snapshot.elements).filter((e) => e.kind === 'table'),
  ).toHaveLength(3)
  expect(
    Object.values(release.schema_snapshot.elements).filter((e) => e.kind === 'column'),
  ).toHaveLength(24)
  await historyUnchanged()
  await scan('07-assess-1.1.0')
  const assessment = await get(`${productPath}/compatibility`)
  save('baselines/1.1.0-after-scan-compatibility.json', assessment)
  expect
    .soft(assessment.status, 'Compatible table addition should be healthy after rescan')
    .toBe('compatible')
})
test('08 Rename the source table and detect Broken without rewriting v1.1.0', async () => {
  // A real provider-preserving rename changes the published locator while retaining the Asset link.
  test.skip(!existsSync(join(root, 'baselines/1.1.0-release.json')), 'Requires Published v1.1.0.')
  const actualVersion = (await get(productPath)).current_published_version
  save('baselines/before-breaking-product.json', await get(productPath))
  // Keep the required-version assertion while continuing independent drift checks on the available release.
  expect
    .soft(actualVersion, 'Required minor release must exist before the breaking scenario')
    .toBe('1.1.0')
  const original = await unityTable(fixture.original_table)
  expect(original.status).toBe(200)
  save('comparisons/unity-before-rename.json', original.table)
  await rename(fixture.original_table, fixture.renamed_table)
  expect((await unityTable(fixture.original_table)).status).toBe(404)
  const renamed = await unityTable(fixture.renamed_table)
  expect(renamed.table.table_id).toBe(original.table.table_id)
  expect(renamed.table.columns).toEqual(original.table.columns)
  save('comparisons/unity-after-rename.json', renamed.table)
  await page.goto(
    `${fixture.unity_ui}/data/${fixture.catalog}/${fixture.schema}/${fixture.renamed_table}`,
  )
  await expect(
    page.getByText(`${fixture.catalog}.${fixture.schema}.${fixture.renamed_table}`, {
      exact: true,
    }),
  ).toBeVisible()
  await screenshot('12-unity-source-renamed')
  await scan('13-breaking')
  await detail(actualVersion)
  const compatibility = await get(`${productPath}/compatibility`)
  save(
    'comparisons/breaking-assets.json',
    await get(`${sourcePath}/assets?search=lifecycle_&limit=100`),
  )
  await snapshot('broken', actualVersion)
  await screenshot('14-broken-data-product')
  expect(compatibility.status).toBe('broken')
  await expect(page.getByRole('status', { name: 'Published schema compatibility' })).toContainText(
    /break/i,
  )
  expect((await get(productPath)).status).toBe('published')
  await historyUnchanged()
  expect(publishedFields(await get(productPath))).toEqual(
    publishedFields(
      JSON.parse(readFileSync(join(root, 'baselines/before-breaking-product.json'), 'utf8')),
    ),
  )
})
test('09 Restore source and verify automatic healthy recovery without a release', async () => {
  // Restoration is idempotent so a failed earlier assertion cannot strand the source table.
  test.skip(
    !existsSync(join(root, 'comparisons/unity-after-rename.json')),
    'Recovery requires a verified source rename; do not simulate recovery from an unchanged source.',
  )
  const actualVersion = (await get(productPath)).current_published_version
  expect
    .soft(actualVersion, 'Required minor release must exist before the recovery scenario')
    .toBe('1.1.0')
  if ((await unityTable(fixture.renamed_table)).status === 200)
    await rename(fixture.renamed_table, fixture.original_table)
  const restored = await unityTable(fixture.original_table)
  const original = JSON.parse(
    readFileSync(join(root, 'comparisons/unity-before-rename.json'), 'utf8'),
  )
  expect(restored.status).toBe(200)
  expect(restored.table.table_id).toBe(original.table_id)
  expect(restored.table.columns).toEqual(original.columns)
  save('comparisons/unity-restored.json', restored.table)
  await page.goto(
    `${fixture.unity_ui}/data/${fixture.catalog}/${fixture.schema}/${fixture.original_table}`,
  )
  await expect(
    page.getByText(`${fixture.catalog}.${fixture.schema}.${fixture.original_table}`, {
      exact: true,
    }),
  ).toBeVisible()
  await screenshot('15-unity-source-restored')
  await scan('16-recovery')
  await detail(actualVersion)
  await snapshot('recovered', actualVersion)
  save(
    'comparisons/recovered-assets.json',
    await get(`${sourcePath}/assets?search=lifecycle_&limit=100`),
  )
  save('baselines/final-release-history.json', await get(`${productPath}/release-summaries`))
  await screenshot('17-recovered-data-product')
  expect((await get(productPath)).status).toBe('published')
  await historyUnchanged()
  expect((await get(`${productPath}/compatibility`)).status).toBe('compatible')
  await expect(page.getByRole('status', { name: 'Published schema compatibility' })).toHaveCount(0)
  expect(publishedFields(await get(productPath))).toEqual(
    publishedFields(
      JSON.parse(readFileSync(join(root, 'baselines/before-breaking-product.json'), 'utf8')),
    ),
  )
})

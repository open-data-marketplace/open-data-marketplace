import { readFile, mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

const fixturePath = process.env.LINEAGE_DEMO_SESSION
const directory = new URL('../../../docs/design/lineage/', import.meta.url).pathname

test('creates custom lineage through the real Marketplace API and graph', async ({
  page,
  context,
}) => {
  // Run only with explicitly prepared development metadata; API responses are never mocked.
  test.skip(
    !fixturePath,
    'Run server/scripts/prepare_custom_lineage_demo.py and set LINEAGE_DEMO_SESSION',
  )
  const fixture = JSON.parse(await readFile(fixturePath, 'utf8'))
  await context.addCookies([
    { name: 'marketplace_session', value: fixture.cookie, domain: '127.0.0.1', path: '/' },
  ])
  await page.setViewportSize({ width: 1440, height: 900 })
  await mkdir(directory, { recursive: true })
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  const capture = async (name) => {
    // Screenshots come from the running Vue application after actual browser interactions.
    await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }))
    await page.mouse.move(0, 0)
    await page.screenshot({ path: `${directory}/${name}`, fullPage: true })
  }
  await page.goto(`/#assets/${fixture.asset_ids[0]}`)
  await page.getByRole('tab', { name: 'Lineage', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Technical lineage' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Create custom lineage' })).toBeVisible()
  await expect(page.getByTestId('technical-lineage-canvas')).toBeVisible()
  await expect(page.locator('.vue-flow__edge')).toHaveCount(1)
  await capture('01-asset-lineage.png')
  await page.getByRole('button', { name: 'Create custom lineage' }).click()
  await expect(page.getByRole('heading', { name: 'Create lineage', exact: true })).toBeVisible()
  await expect(
    page
      .getByRole('navigation', { name: 'Primary navigation' })
      .getByRole('link', { name: 'Data assets', exact: true }),
  ).toHaveAttribute('aria-current', 'page')
  await page.getByRole('searchbox', { name: 'Search existing assets' }).fill(fixture.run)
  await page.getByRole('button', { name: 'Search', exact: true }).click()
  await page.getByRole('button', { name: '+ Claims staging', exact: true }).click()
  await page.getByRole('button', { name: '+ Claims mart', exact: true }).click()
  await page.getByLabel('Source', { exact: true }).selectOption(String(fixture.asset_ids[0]))
  await page.getByLabel('Target', { exact: true }).selectOption(String(fixture.asset_ids[1]))
  await page.getByLabel('Transformation', { exact: true }).fill('Extract and normalize policy data')
  await page.getByRole('button', { name: 'Add relationship' }).click()
  await page.getByLabel('Source', { exact: true }).selectOption(String(fixture.asset_ids[1]))
  await page.getByLabel('Target', { exact: true }).selectOption(String(fixture.asset_ids[2]))
  await page.getByLabel('Transformation', { exact: true }).fill('Aggregate claims information')
  await page.getByRole('button', { name: 'Add relationship' }).click()
  await expect(page.locator('.custom-lineage-preview .vue-flow__edge')).toHaveCount(2)
  await capture('02-create-lineage-manual.png')
  const assetWidth = await page.locator('.custom-lineage-page').boundingBox()
  expect(assetWidth.width).toBeLessThanOrEqual(1440)
  await page.getByRole('tab', { name: 'Upload lineage', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Upload lineage', exact: true })).toBeVisible()
  const document = {
    version: '1.0',
    metadata: {
      name: 'Claims Analytics Lineage',
      description: 'Policy data flowing into claims analytics',
      source: 'manual',
      externalReference: 'CLAIMS-001',
    },
    assets: [
      { uri: fixture.asset_uris[0], type: 'table' },
      { uri: `${fixture.asset_uris[1]}-import`, type: 'table' },
      { uri: fixture.asset_uris[2], type: 'table' },
    ],
    relations: [
      {
        from: fixture.asset_uris[0],
        to: `${fixture.asset_uris[1]}-import`,
        type: 'data_flow',
        transformation: { type: 'sql', description: 'Extract and normalize policy data' },
      },
      {
        from: `${fixture.asset_uris[1]}-import`,
        to: fixture.asset_uris[2],
        type: 'data_flow',
        transformation: { type: 'sql', description: 'Aggregate claims information' },
      },
    ],
  }
  await expect(page.getByLabel('Browse files')).toBeEnabled()
  await page.getByLabel('Browse files').setInputFiles({
    name: 'claims-analytics.json',
    mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify(document, null, 2)),
  })
  await expect(page.getByText('claims-analytics.json', { exact: true })).toBeVisible()
  await capture('03-upload-lineage.png')
  await page.getByRole('button', { name: 'Validate file' }).click()
  await page.getByText('Validation messages', { exact: true }).click()
  await expect(page.getByText('ASSET_NOT_FOUND', { exact: false })).toBeVisible()
  await page.getByText('Validation messages', { exact: true }).click()
  await expect(page.getByRole('button', { name: 'Continue to review' })).toBeDisabled()
  await expect(page.locator('tbody tr')).toHaveCount(3)
  await capture('04-lineage-validation.png')
  await page.getByRole('button', { name: 'Resolve mappings →' }).click()
  await page.getByRole('searchbox', { name: 'Find an existing asset' }).fill('claims')
  await page.getByRole('button', { name: 'Search', exact: true }).click()
  await page
    .getByRole('combobox', {
      name: `Resolve ${fixture.asset_uris[1]}-import`,
      exact: true,
    })
    .selectOption(String(fixture.asset_ids[1]))
  await expect(page.getByRole('button', { name: 'Continue to review' })).toBeDisabled()
  await page.getByRole('button', { name: 'Validate file' }).click()
  await expect(page.getByText('Ready to review', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Continue to review' }).click()
  await expect(page.getByRole('button', { name: 'Import lineage' })).toBeEnabled()
  await capture('05-lineage-import-review.png')
  await page.getByRole('button', { name: 'Import lineage' }).click()
  await expect(page).toHaveURL(new RegExp(`assets/${fixture.asset_ids[0]}\\?tab=lineage`))
  await expect(page.getByText('Custom lineage created successfully.')).toBeVisible()
  await expect(page.locator('.lineage-asset-card').filter({ hasText: 'claims' })).toHaveCount(2)
  await expect(page.locator('.vue-flow__edge')).toHaveCount(3)
  await capture('06-lineage-result.png')
  // Verify idempotency through the authenticated server, independent of the browser's previous report.
  const response = await page.request.post('/api/lineage/import', {
    headers: { 'x-marketplace-csrf': '1' },
    data: {
      content: JSON.stringify(document),
      mappings: { [`${fixture.asset_uris[1]}-import`]: fixture.asset_ids[1] },
    },
  })
  expect(response.status()).toBe(200)
  expect((await response.json()).summary.created).toBe(0)
  // Check dark and narrow layouts using the same implemented route and real metadata.
  await page.getByRole('button', { name: 'Create custom lineage' }).click()
  await page.evaluate(() => {
    localStorage.setItem('marketplace-appearance', 'dark')
  })
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await expect(page.getByRole('heading', { name: 'Assets & details' })).toBeVisible()
  await expect(page.locator('.custom-lineage-preview .vue-flow__node')).toHaveCount(1)
  await capture('07-create-lineage-dark.png')
  await page.setViewportSize({ width: 390, height: 844 })
  await expect
    .poll(async () => {
      const canvas = await page.locator('.custom-lineage-preview').boundingBox()
      const node = await page.locator('.custom-lineage-preview .vue-flow__node').boundingBox()
      return (
        !!canvas && !!node && node.x >= canvas.x && node.x + node.width <= canvas.x + canvas.width
      )
    })
    .toBe(true)
  await capture('08-create-lineage-mobile.png')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  )
  expect(errors).toEqual([])
})

test('publishes manual lineage and returns to the originating asset', async ({ page, context }) => {
  // Manual publishing uses the real shared transaction service and a separate pending relationship.
  test.skip(!fixturePath, 'Requires explicitly prepared development metadata')
  const fixture = JSON.parse(await readFile(fixturePath, 'utf8'))
  await context.addCookies([
    { name: 'marketplace_session', value: fixture.cookie, domain: '127.0.0.1', path: '/' },
  ])
  await page.goto(`/#assets/${fixture.asset_ids[3]}/lineage/create`)
  await expect(page.getByRole('heading', { name: 'Create lineage', exact: true })).toBeVisible()
  await expect(
    page
      .getByRole('navigation', { name: 'Primary navigation' })
      .getByRole('link', { name: 'Data assets', exact: true }),
  ).toHaveAttribute('aria-current', 'page')
  await page.getByRole('searchbox', { name: 'Search existing assets' }).fill(fixture.run)
  await page.getByRole('button', { name: 'Search', exact: true }).click()
  await page.getByRole('button', { name: '+ Claims mart', exact: true }).click()
  await page.getByLabel('Lineage name', { exact: true }).fill('Policy snapshot reconciliation')
  await page.getByLabel('Source', { exact: true }).selectOption(String(fixture.asset_ids[3]))
  await page.getByLabel('Target', { exact: true }).selectOption(String(fixture.asset_ids[2]))
  await page
    .getByLabel('Transformation', { exact: true })
    .fill('Reconcile policy snapshots into claims analytics')
  await page.getByRole('button', { name: 'Add relationship' }).click()
  await page.getByRole('button', { name: 'Create lineage', exact: true }).click()
  await expect(page.getByText('Custom lineage created successfully.')).toBeVisible()
  await expect(page).toHaveURL(new RegExp(`assets/${fixture.asset_ids[3]}\\?tab=lineage`))
  const response = await page.request.get(`/api/assets/${fixture.asset_ids[3]}/lineage`)
  expect(response.status()).toBe(200)
  expect((await response.json()).edges).toEqual(
    expect.arrayContaining([
      expect.objectContaining({
        source_asset_id: fixture.asset_ids[3],
        target_asset_id: fixture.asset_ids[2],
        metadata: expect.objectContaining({ origin: 'manual' }),
      }),
    ]),
  )
})

test('keeps upload validation usable on tablet and mobile in both themes', async ({
  page,
  context,
}) => {
  // Responsive checks use the actual validator and deliberately scroll only the resolution table.
  test.skip(!fixturePath, 'Requires explicitly prepared development metadata')
  const fixture = JSON.parse(await readFile(fixturePath, 'utf8'))
  await context.addCookies([
    { name: 'marketplace_session', value: fixture.cookie, domain: '127.0.0.1', path: '/' },
  ])
  for (const [theme, width, height, screenshot] of [
    ['light', 768, 1024, '09-upload-tablet.png'],
    ['dark', 390, 844, '10-upload-mobile-dark.png'],
  ]) {
    await page.setViewportSize({ width, height })
    await page.goto(`/#assets/${fixture.asset_ids[0]}/lineage/create`)
    await page.evaluate((value) => localStorage.setItem('marketplace-appearance', value), theme)
    await page.reload()
    await expect(page.getByRole('tab', { name: 'Upload lineage', exact: true })).toBeVisible()
    await page.getByRole('tab', { name: 'Upload lineage', exact: true }).click()
    const document = {
      version: '1.0',
      metadata: { name: 'Responsive claims review' },
      assets: fixture.asset_uris.slice(0, 3).map((uri) => ({ uri, type: 'table' })),
      relations: [{ from: fixture.asset_uris[0], to: fixture.asset_uris[1], type: 'data_flow' }],
    }
    await expect(page.getByLabel('Browse files')).toBeEnabled()
    await page.getByLabel('Browse files').setInputFiles({
      name: 'claims.json',
      mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify(document, null, 2)),
    })
    await page.getByRole('button', { name: 'Validate file' }).click()
    await expect(page.getByText('Ready to review', { exact: true })).toBeVisible()
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    expect(
      await page.locator('.custom-lineage-page').evaluate((element) => {
        const style = getComputedStyle(element)
        return style.paddingInlineStart === style.getPropertyValue('--app-page-padding').trim()
      }),
    ).toBe(true)
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true)
    await page.getByRole('button', { name: 'Continue to review' }).focus()
    await expect(page.getByRole('button', { name: 'Continue to review' })).toBeFocused()
    await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }))
    await page.screenshot({ path: `${directory}/${screenshot}`, fullPage: true })
  }
})

test('custodian creates a missing table only within an authorized source system', async ({
  page,
  context,
}) => {
  // Use a real custodian session, registered sources and the actual transactional import endpoint.
  const creationFixture = process.env.LINEAGE_CREATION_SESSION
  test.skip(!creationFixture, 'Requires the development custodian creation fixture')
  const fixture = JSON.parse(await readFile(creationFixture, 'utf8'))
  await context.addCookies([
    { name: 'marketplace_session', value: fixture.cookie, domain: '127.0.0.1', path: '/' },
  ])
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto(`/#assets/${fixture.asset_id}?tab=lineage`)
  await page.getByRole('button', { name: 'Create custom lineage' }).click()
  await page.getByRole('tab', { name: 'Upload lineage', exact: true }).click()
  const document = {
    version: '1.0',
    metadata: { name: 'Custodian claims import' },
    assets: [
      { uri: fixture.uri, type: 'table' },
      { uri: fixture.new_uri, type: 'table' },
    ],
    relations: [{ from: fixture.uri, to: fixture.new_uri, type: 'data_flow' }],
  }
  await page.getByLabel('Browse files').setInputFiles({
    name: 'custodian-claims.json',
    mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify(document, null, 2)),
  })
  await page.getByRole('button', { name: 'Validate file' }).click()
  await expect(page.getByRole('button', { name: 'Continue to review' })).toBeDisabled()
  await page.getByRole('button', { name: 'Resolve mappings →' }).click()
  const creation = page.getByRole('checkbox', { name: `Create during import ${fixture.new_uri}` })
  await expect(creation).not.toBeChecked()
  await expect(page.getByText(`Create during import in ${fixture.source_name}`)).toBeVisible()
  await creation.check()
  await expect(page.getByRole('button', { name: 'Continue to review' })).toBeDisabled()
  await page.getByRole('button', { name: 'Validate file' }).click()
  await expect(page.getByText('Create on import', { exact: true })).toBeVisible()
  await page.getByRole('heading', { name: 'Upload lineage', exact: true }).click()
  await page.mouse.move(0, 0)
  await page.screenshot({ path: `${directory}/11-custodian-create-asset.png`, fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  )
  await expect(creation).toBeChecked()
  await page.screenshot({ path: `${directory}/14-custodian-creation-mobile.png`, fullPage: true })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.getByRole('button', { name: 'Continue to review' }).click()
  await expect(page.getByText('1 assets to create', { exact: false })).toBeVisible()
  await page.screenshot({ path: `${directory}/12-custodian-creation-review.png`, fullPage: true })
  await page.getByRole('button', { name: 'Import lineage' }).click()
  await expect(page.getByText('Custom lineage created successfully.')).toBeVisible()
  await expect(
    page.locator('.lineage-asset-card').filter({ hasText: 'claims_created' }),
  ).toHaveCount(1)
  await expect(page.locator('.vue-flow__edge')).toHaveCount(1)
  await page.screenshot({ path: `${directory}/13-custodian-creation-result.png`, fullPage: true })
  // Reimport independently checks the new identity and reuses both the asset and relationship.
  const repeat = await page.request.post('/api/lineage/import', {
    headers: { 'x-marketplace-csrf': '1' },
    data: { content: JSON.stringify(document), create_assets: [fixture.new_uri] },
  })
  expect(repeat.status()).toBe(200)
  expect((await repeat.json()).summary).toMatchObject({ assets_created: 0, created: 0, reused: 1 })
  document.assets[1].uri = fixture.outside_uri
  document.relations[0].to = fixture.outside_uri
  const forbidden = await page.request.post('/api/lineage/import/validate', {
    headers: { 'x-marketplace-csrf': '1' },
    data: { content: JSON.stringify(document), create_assets: [fixture.outside_uri] },
  })
  const report = await forbidden.json()
  expect(report.valid).toBe(false)
  expect(report.resolutions[1]).toMatchObject({
    status: 'Unauthorized',
    can_create: false,
    asset_id: null,
    name: null,
  })
  const denied = await page.request.post('/api/lineage/import', {
    headers: { 'x-marketplace-csrf': '1' },
    data: { content: JSON.stringify(document), create_assets: [fixture.outside_uri] },
  })
  expect(denied.status()).toBe(422)
})

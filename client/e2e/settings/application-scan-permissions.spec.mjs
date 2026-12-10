import { mkdir } from 'node:fs/promises'
import { test, expect } from '@playwright/test'
import { privateAccessMode } from '../fixtures/browser.mjs'

test('configures independent application scanning grants across responsive themes', async ({
  page,
}) => {
  // This deterministic visual test exercises the actual Settings UI; backend authorization has separate MySQL coverage.
  const directory = process.env.E2E_ARTIFACT_DIR ?? '../test-results/application-api-permissions'
  await mkdir(directory, { recursive: true })
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  const schemaResponse = await page.request.get('/api/openapi.json')
  expect(schemaResponse.ok()).toBe(true)
  const schema = await schemaResponse.json()
  const catalogue = schema['x-application-permission-groups']
  let applications = []
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/openapi.json') return route.fulfill({ json: schema })
    if (path === '/api/auth/session')
      return route.fulfill({
        json: {
          id: 7,
          username: 'alex',
          firstname: 'Alex',
          lastname: 'Example',
          email: 'alex@example.test',
          role: 'admin',
          roles_and_responsibilities: [],
        },
      })
    if (path === '/api/domains')
      return route.fulfill({
        json: [
          {
            id: 2,
            name: 'Scan acceptance domain',
            description: 'Isolated fixture',
            functional_owner_id: 7,
          },
        ],
      })
    if (path === '/api/admin/external-applications/permissions')
      return route.fulfill({ json: catalogue })
    if (path === '/api/admin/external-applications' && route.request().method() === 'GET')
      return route.fulfill({ json: applications })
    if (path === '/api/admin/external-applications' && route.request().method() === 'POST') {
      const input = route.request().postDataJSON()
      const saved = {
        ...input,
        id: 41,
        access: 'data_product_publication',
        tokens: [],
        created_at: '2026-11-10T12:00:00',
        updated_at: '2026-11-10T12:00:00',
      }
      applications = [saved]
      return route.fulfill({ status: 201, json: saved })
    }
    if (path === '/api/authorization/capabilities') return route.fulfill({ json: {} })
    return route.fulfill({ json: [] })
  })
  await privateAccessMode(page)
  await page.goto('/#discover')
  await page.locator('summary[aria-label="alex\'s profile"]').click()
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  await page
    .getByRole('complementary', { name: 'Settings navigation' })
    .getByRole('button', { name: 'External apps', exact: true })
    .click()
  const panel = page.locator('section[aria-labelledby="external-applications-title"]')
  const grants = panel
    .getByRole('row')
    .filter({ has: page.getByRole('rowheader', { name: /^Catalog scanning/ }) })
  await expect(grants.getByRole('checkbox')).toHaveCount(3)
  for (const checkbox of await grants.getByRole('checkbox').all())
    await expect(checkbox).not.toBeChecked()
  await page.locator('#external-application-name').fill('Isolated scan acceptance pipeline')
  await page
    .locator('#external-application-description')
    .fill('Scan authorized metadata before validating a Product declaration.')
  await page.locator('#external-application-domain').click()
  await page.getByRole('option', { name: 'Scan acceptance domain', exact: true }).click()
  await grants.getByRole('checkbox', { name: 'Read scan scope' }).check()
  await grants.getByRole('checkbox', { name: 'Submit catalog scans' }).focus()
  await page.keyboard.press('Space')
  await grants.getByRole('checkbox', { name: 'Read catalog scan jobs' }).check()
  await panel.getByRole('button', { name: 'Register application', exact: true }).click()
  await expect(panel.getByRole('article')).toContainText(
    'Read catalog scan jobs, Read scan scope, Submit catalog scans',
  )
  expect(applications[0].api_permissions).toEqual([
    'catalog_scan_job_read',
    'catalog_scan_scope_read',
    'catalog_scan_submit',
  ])
  await panel.getByRole('button', { name: 'Edit application', exact: true }).click()
  await expect(panel.getByRole('checkbox', { name: 'Read Issues', exact: false })).toBeDisabled()
  // Newly available catalogue reads remain opt-in for existing registrations.
  for (const name of [
    'Read public Glossaries and published Terms',
    'Read domain responsibilities',
    'Read Asset relationships',
    'Read published Term relationships',
    'Read persisted Asset lineage',
    'Create and edit public Glossaries',
    'Create draft Business Terms',
    'Update Asset descriptions',
    'Assign Asset Data Owners',
  ]) {
    const permission = panel.getByRole('checkbox', { name, exact: true })
    await expect(permission).toBeEnabled()
    await expect(permission).not.toBeChecked()
    await permission.check()
  }
  await expect(panel.getByRole('checkbox', { name: 'Read Assets', exact: true })).toBeChecked()
  await panel.getByRole('checkbox', { name: 'Assign Asset Data Owners', exact: true }).uncheck()
  await expect(
    panel.getByRole('checkbox', { name: 'Update Asset descriptions', exact: true }),
  ).toBeChecked()
  await panel.getByRole('checkbox', { name: 'Assign Asset Data Owners', exact: true }).check()
  await expect(
    panel.getByRole('checkbox', { name: 'Publish Product releases', exact: true }),
  ).not.toBeChecked()
  await panel.getByRole('checkbox', { name: 'Publish Product releases', exact: true }).check()
  await expect(
    panel.getByRole('checkbox', { name: 'Read Data Products', exact: true }),
  ).toBeChecked()
  await panel.getByRole('checkbox', { name: 'Read Data Products', exact: true }).uncheck()
  await expect(
    panel.getByRole('checkbox', { name: 'Publish Product releases', exact: true }),
  ).not.toBeChecked()
  for (const [width, height] of [
    [1440, 900],
    [1920, 1080],
    [900, 1100],
    [390, 844],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height })
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await panel
        .getByRole('heading', { name: 'Edit external application', exact: true })
        .scrollIntoViewIfNeeded()
      await page.screenshot({
        path: `${directory}/form-${width}-${theme}.png`,
        animations: 'disabled',
      })
      const assets = panel
        .getByRole('row')
        .filter({ has: page.getByRole('rowheader', { name: 'Assets', exact: true }) })
      await assets.scrollIntoViewIfNeeded()
      await page.screenshot({
        path: `${directory}/asset-writes-${width}-${theme}.png`,
        animations: 'disabled',
      })
      const glossaryGrants = panel.getByRole('row').filter({
        has: page.getByRole('rowheader', { name: 'Glossaries and Terms', exact: true }),
      })
      await glossaryGrants.scrollIntoViewIfNeeded()
      await page.screenshot({
        path: `${directory}/glossary-writes-${width}-${theme}.png`,
        animations: 'disabled',
      })
      const products = panel
        .getByRole('row')
        .filter({ has: page.getByRole('rowheader', { name: 'Data Products', exact: true }) })
      await products.scrollIntoViewIfNeeded()
      await products
        .getByRole('button', { name: 'View affected APIs for Data Products', exact: true })
        .click()
      await page.screenshot({
        path: `${directory}/products-${width}-${theme}.png`,
        animations: 'disabled',
      })
      await page
        .getByRole('dialog', { name: 'Data Products API access', exact: true })
        .getByRole('button', { name: 'Done', exact: true })
        .click()
      await grants.scrollIntoViewIfNeeded()
      await expect(grants.getByRole('checkbox', { name: 'Submit catalog scans' })).toBeChecked()
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      ).toBe(true)
      await page.screenshot({
        path: `${directory}/permissions-${width}-${theme}.png`,
        animations: 'disabled',
      })
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/#developer-portal?section=reference&operation=list-products')
  await page.reload()
  await expect(page.getByRole('heading', { name: 'List Data Products', exact: true })).toBeVisible()
  await expect(page.getByText('Requires an', { exact: false })).toContainText('Read Data Products')
  await page.screenshot({ path: `${directory}/developer-reference.png`, animations: 'disabled' })
  await page.goto('/#developer-portal?section=guides&guide=quickstart')
  await expect(page.getByText('Read Data Products', { exact: true })).toBeVisible()
  for (const [width, height] of [
    [1440, 900],
    [390, 844],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height })
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await page.screenshot({
        path: `${directory}/quickstart-${width}-${theme}.png`,
        animations: 'disabled',
      })
    }
  }
  // New read references use the live OpenAPI contract across narrow and wide layouts.
  for (const [width, height] of [
    [1440, 900],
    [390, 844],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height })
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await page.goto('/#developer-portal')
      await expect(
        page.getByRole('heading', { name: 'Glossaries and Terms', exact: true }),
      ).toBeVisible()
      await expect(
        page.getByRole('heading', { name: 'Domain responsibilities', exact: true }),
      ).toBeVisible()
      await page.screenshot({ path: `${directory}/overview-${width}-${theme}.png`, fullPage: true })
      await page.getByRole('button', { name: 'View Glossaries and Terms API', exact: true }).click()
      await expect(
        page.getByRole('heading', { name: 'List Glossaries', exact: true }),
      ).toBeVisible()
      await expect(page.locator('table').first()).toContainText('search')
      await expect(page.getByText('Requires an', { exact: false })).toContainText(
        'Read public Glossaries and published Terms',
      )
      await page.screenshot({
        path: `${directory}/glossaries-${width}-${theme}.png`,
        fullPage: true,
      })
      await page.goto('/#developer-portal?section=reference&operation=list-domain-responsibilities')
      await expect(
        page.getByRole('heading', { name: 'List domain responsibilities', exact: true }),
      ).toBeVisible()
      await expect(page.locator('table').first()).toContainText('role')
      await expect(page.locator('table').first()).toContainText('search')
      await page.screenshot({ path: `${directory}/roster-${width}-${theme}.png`, fullPage: true })
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      ).toBe(true)
    }
  }
  // Field-scoped writes show separate grants and request bodies from the served contract.
  for (const [width, height] of [
    [1440, 900],
    [390, 844],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height })
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      for (const [operation, title, grant, field] of [
        [
          'update-asset-description',
          'Update an Asset description',
          'Update Asset descriptions',
          'description',
        ],
        [
          'update-asset-ownership',
          'Assign an Asset Data Owner',
          'Assign Asset Data Owners',
          'data_owner_id',
        ],
      ]) {
        await page.goto(`/#developer-portal?section=reference&operation=${operation}`)
        await expect(page.getByRole('heading', { name: title, exact: true })).toBeVisible()
        await expect(page.getByText('Requires an', { exact: false })).toContainText(grant)
        await expect(page.locator('[data-reference-request]')).toContainText(field)
        await page.screenshot({
          path: `${directory}/${operation}-${width}-${theme}.png`,
          fullPage: true,
        })
        expect(
          await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
        ).toBe(true)
      }
    }
  }
  // Integrators can discover draft authoring without being offered Term publication.
  for (const [width, height] of [
    [1440, 900],
    [390, 844],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height })
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      for (const [operation, title, grant, field] of [
        [
          'create-glossary',
          'Create a Glossary',
          'Create and edit public Glossaries',
          'glossary_owner_id',
        ],
        ['edit-glossary', 'Edit a Glossary', 'Create and edit public Glossaries', 'description'],
        [
          'create-draft-term',
          'Create a draft Business Term',
          'Create draft Business Terms',
          'business_term_owner_id',
        ],
      ]) {
        await page.goto(`/#developer-portal?section=reference&operation=${operation}`)
        await expect(page.getByRole('heading', { name: title, exact: true })).toBeVisible()
        await expect(page.getByText('Requires an', { exact: false })).toContainText(grant)
        await expect(page.locator('[data-reference-request]')).toContainText(field)
        await page.screenshot({
          path: `${directory}/${operation}-${width}-${theme}.png`,
          fullPage: true,
        })
        expect(
          await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
        ).toBe(true)
      }
    }
  }
  // Relationship and lineage references document separate read-only grants and bounded query controls.
  for (const [width, height] of [
    [1440, 900],
    [390, 844],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height })
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      for (const [operation, title, grant, parameter] of [
        [
          'list-asset-relationships',
          'List Asset relationships',
          'Read Asset relationships',
          'direction',
        ],
        [
          'list-term-relationships',
          'List published Term relationships',
          'Read published Term relationships',
          'limit',
        ],
        [
          'list-relationship-types',
          'List Glossary relationship types',
          'Read published Term relationships',
          'include_retired',
        ],
        [
          'get-asset-lineage',
          'Read persisted Asset lineage',
          'Read persisted Asset lineage',
          'depth',
        ],
      ]) {
        await page.goto(`/#developer-portal?section=reference&operation=${operation}`)
        await expect(page.getByRole('heading', { name: title, exact: true })).toBeVisible()
        await expect(page.getByText('Requires an', { exact: false })).toContainText(grant)
        await expect(
          page.getByRole('table', { name: 'Query parameters', exact: true }),
        ).toContainText(parameter)
        await page.screenshot({
          path: `${directory}/${operation}-${width}-${theme}.png`,
          fullPage: true,
        })
        expect(
          await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
        ).toBe(true)
      }
    }
  }
  expect(errors).toEqual([])
})

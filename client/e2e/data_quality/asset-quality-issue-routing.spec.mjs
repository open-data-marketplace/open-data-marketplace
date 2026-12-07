import { test, expect } from '../fixtures/browser.mjs'

const user = {
  id: 1,
  username: 'alice',
  firstname: 'Alice',
  lastname: 'Example',
  email: 'alice@example.test',
  is_disabled: false,
  roles_and_responsibilities: [],
  role: 'admin',
}
const domain = {
  id: 21,
  name: 'Customer',
  description: 'Customer data',
  functional_owner_id: 1,
  icon: 'users',
}
const source = {
  id: 3,
  name: 'Customer warehouse',
  data_domain_id: 21,
  data_domain_name: 'Customer',
  application_domain_id: 8,
  application_domain_name: 'Customer applications',
}
const asset = {
  id: 1339,
  asset_type_id: 4,
  name: 'absence_category',
  display_name: 'Absence category',
  description: 'Absence category used by the warehouse.',
  status: 'active',
  origin: 'discovered',
  source_system_id: 3,
  source_system: {
    id: 3,
    code: 'customer_warehouse',
    name: source.name,
    source_type: 'mysql',
    environment: null,
    is_active: true,
  },
  asset_type: { id: 4, code: 'column', name: 'Column', icon: null },
  external_id: 'column-1339',
  external_qualified_name: 'warehouse.absence_category',
  external_url: null,
  metadata_json: null,
  attributes: { items: [], missing_required_codes: [] },
  data_product: null,
  ownership: { effective: null, conflicts: [] },
  created_at: '2026-10-20T10:00:00Z',
  updated_at: '2026-10-20T10:00:00Z',
  first_discovered_at: '2026-10-20T10:00:00Z',
  last_seen_at: '2026-10-20T10:00:00Z',
  metadata_updated_at: null,
}
const emptyQuality = {
  score: null,
  coverage: '0.00',
  rag_status: 'unknown',
  total_checks: 0,
  passed_checks: 0,
  warned_checks: 0,
  failed_checks: 0,
  error_checks: 0,
  missing_checks: 0,
  latest_execution_at: null,
  critical_failure: false,
}

async function openQualityPage(page, sourceContext, reports, canReport = true) {
  // The fixture keeps catalogue reads stable while exercising the real issue dialog and route.
  await page.route('**/api/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const apiPath = url.pathname.replace(/^\/api/, '')
    if (apiPath === '/config/public')
      return route.fulfill({
        json: { access_mode: 'private', authentication_enabled: true, registration_enabled: true },
      })
    if (apiPath === '/auth/session') return route.fulfill({ json: user })
    if (apiPath === '/agent/readiness') return route.fulfill({ json: { ready: false } })
    if (apiPath === '/assets/1339')
      return route.fulfill({
        json: { ...asset, effective_data_domain_id: sourceContext.data_domain_id },
      })
    if (apiPath === '/source-systems/3') return route.fulfill({ json: sourceContext })
    if (apiPath === '/domains') return route.fulfill({ json: [domain] })
    if (apiPath === '/authorization/capabilities/domains')
      return route.fulfill({
        json: {
          resource_type: 'data_issue',
          items: [
            { resource_id: domain.id, capabilities: { resource_type: 'data_issue', create: true } },
          ],
        },
      })
    if (apiPath === '/authorization/capabilities')
      return route.fulfill({
        json: {
          resource_type: url.searchParams.get('resource_type'),
          edit: canReport,
          create: canReport && url.searchParams.get('resource_type') === 'data_issue',
        },
      })
    if (apiPath === '/assets/1339/relationships')
      return route.fulfill({ json: { items: [], total: 0 } })
    if (apiPath === '/assets/1339/data-quality/aggregate')
      return route.fulfill({
        json: {
          ...emptyQuality,
          asset_id: 1339,
          aggregation_type: 'direct',
          direct: emptyQuality,
          descendant_assets: 0,
          contributing_assets: 0,
          contributing_descendant_assets: 0,
          assets: [],
          offset: 0,
          limit: 10,
        },
      })
    if (apiPath === '/assets/1339/data-quality')
      return route.fulfill({
        json: {
          asset: {
            id: 1339,
            name: asset.name,
            asset_type_id: 4,
            asset_type_name: 'Column',
            source_system_id: 3,
          },
          assessment: null,
          latest_execution_at: null,
          checks: [],
          check_count: 0,
        },
      })
    if (apiPath === '/data-quality/trend') return route.fulfill({ json: { points: [] } })
    if (apiPath === '/data-quality/checks' || apiPath === '/data-quality/executions')
      return route.fulfill({ json: { items: [], total: 0, offset: 0, limit: 10 } })
    if (apiPath === '/tags/entities/asset/1339')
      return route.fulfill({ json: { items: [], total: 0 } })
    if (apiPath === '/tags/entities/asset/1339/permissions')
      return route.fulfill({ json: { can_assign: false, contexts: [] } })
    if (apiPath === '/comments/entities/asset/1339')
      return route.fulfill({ json: { items: [], total: 0 } })
    if (apiPath === '/data-issues' && request.method() === 'POST') {
      reports.push(request.postDataJSON())
      return route.fulfill({
        status: 201,
        json: { reference: 'DI-ASSET-QUALITY', data_domain: { id: 21, name: domain.name } },
      })
    }
    return route.fulfill({ status: 404, json: { detail: 'No fixture for this request.' } })
  })
  await page.goto('/#assets/1339?tab=data-quality')
  await expect(page.getByRole('tab', { name: 'Data quality' })).toHaveAttribute(
    'aria-selected',
    'true',
  )
}

for (const width of [1440, 390])
  for (const theme of ['light', 'dark'])
    test(`${width} ${theme}: Asset quality issue uses Source System domain`, async ({ page }) => {
      const reports = []
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      await openQualityPage(page, source, reports)
      const actions = page.getByRole('button', { name: 'Actions' })
      await actions.click()
      const menu = page.getByRole('menu', { name: 'Data asset actions' })
      await expect(menu.getByRole('menuitem', { name: 'Edit asset' })).toBeVisible()
      await expect(menu.getByRole('menuitem', { name: 'Report an issue' })).toBeVisible()
      const menuBox = await menu.boundingBox()
      expect(menuBox.x).toBeGreaterThanOrEqual(0)
      expect(menuBox.x + menuBox.width).toBeLessThanOrEqual(width)
      await page.screenshot({ path: test.info().outputPath('asset-quality-actions-menu.png') })
      await menu.getByRole('menuitem', { name: 'Report an issue' }).click()
      const dialog = page.getByRole('dialog', { name: 'Report an issue' })
      await expect(dialog).toContainText('Customer warehouse')
      await expect(dialog).toContainText('Customer applications')
      await expect(dialog).toContainText('Customer')
      await expect(dialog.getByRole('combobox', { name: 'Responsible Data Domain' })).toHaveCount(0)
      await expect(dialog.getByRole('combobox', { name: 'Issue type' })).toContainText(
        'Data quality',
      )
      await page.screenshot({ path: test.info().outputPath('asset-quality-issue-dialog.png') })
      await dialog
        .getByRole('textbox', { name: 'What is wrong?' })
        .fill('Check result is incorrect')
      await dialog
        .getByRole('textbox', { name: 'Describe the issue' })
        .fill('The quality check reports an unexpected result.')
      await dialog.getByRole('button', { name: 'Submit issue' }).click()
      await expect(dialog).toBeHidden()
      expect(reports[0]).toMatchObject({
        category: 'QUALITY',
        data_domain_id: 21,
        subjects: [{ subject_type: 'asset', subject_id: 1339, role: 'PRIMARY' }],
      })
      expect(errors).toEqual([])
    })

test('enterprise-shared Asset Source System requires a chosen Data Domain', async ({ page }) => {
  const reports = []
  await openQualityPage(
    page,
    { ...source, data_domain_id: null, data_domain_name: null, application_domain_id: null },
    reports,
  )
  await page.getByRole('button', { name: 'Actions' }).click()
  await page.getByRole('menuitem', { name: 'Report an issue' }).click()
  const dialog = page.getByRole('dialog', { name: 'Report an issue' })
  await expect(dialog.getByRole('combobox', { name: 'Responsible Data Domain' })).toBeVisible()
  await dialog.getByRole('combobox', { name: 'Responsible Data Domain' }).click()
  await dialog.getByRole('option', { name: 'Customer' }).click()
  await dialog.getByRole('textbox', { name: 'What is wrong?' }).fill('Check result is incorrect')
  await dialog.getByRole('textbox', { name: 'Describe the issue' }).fill('Unexpected result.')
  await dialog.getByRole('button', { name: 'Submit issue' }).click()
  await expect(dialog).toBeHidden()
  expect(reports[0].data_domain_id).toBe(21)
})

test('Source System lookup failure blocks issue submission until retry succeeds', async ({
  page,
}) => {
  // A transient metadata failure must not send an Asset issue to a guessed Data Domain.
  await openQualityPage(page, source, [])
  let attempts = 0
  await page.route('**/api/source-systems/3', (route) => {
    attempts += 1
    return attempts === 1
      ? route.fulfill({ status: 503, json: { detail: 'Source unavailable' } })
      : route.fulfill({ json: source })
  })
  await page.getByRole('button', { name: 'Actions' }).click()
  await page.getByRole('menuitem', { name: 'Report an issue' }).click()
  const dialog = page.getByRole('dialog', { name: 'Report an issue' })
  await expect(dialog.getByRole('alert')).toContainText('Source System context could not be loaded')
  await expect(dialog.getByRole('button', { name: 'Submit issue' })).toBeDisabled()
  await dialog.getByRole('button', { name: 'Retry' }).click()
  await expect(dialog).toContainText('Customer applications')
  await expect(dialog.getByRole('button', { name: 'Submit issue' })).toBeEnabled()
})

test('disabling Data quality contributions keeps the Asset evidence tab and hides issue reporting', async ({
  page,
}, testInfo) => {
  await openQualityPage(page, source, [], false)
  const panel = page.getByRole('tabpanel', { name: 'Data quality' })
  await expect(panel).toBeVisible()
  await expect(page.getByRole('button', { name: 'Report an issue', exact: true })).toHaveCount(0)
  await panel.screenshot({ path: testInfo.outputPath('asset-quality-contributions-off.png') })
})

import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'

async function mockCatalogue(page, role = 'admin') {
  // Exercise the real application and HTML dialog against isolated API responses.
  const state = { deleted: false, fail: false, writes: 0, retention: [] }
  const system = {
    id: 42,
    code: 'finance',
    name: 'Finance Platform',
    source_type: 'mysql',
    environment: 'Production',
    description: null,
    application_owner_id: null,
    application_domain_id: 9,
    data_domain_id: null,
    is_active: true,
    asset_count: 42,
    created_at: '2026-11-09T08:00:00Z',
    updated_at: '2026-11-09T08:00:00Z',
  }
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/auth/session')
      return route.fulfill({
        json: {
          id: 1,
          username: 'admin',
          firstname: 'Alex',
          lastname: 'Owner',
          email: 'alex@example.test',
          role,
          is_disabled: false,
          roles_and_responsibilities: [],
        },
      })
    if (path.includes('/authorization/capabilities'))
      return route.fulfill({
        json: {
          resource_type: 'source_system',
          edit: true,
          create: true,
          manage: true,
          scan: true,
          manage_assets: true,
        },
      })
    if (path === '/api/source-systems/filter-options')
      return route.fulfill({
        json: {
          source_types: [{ code: 'mysql', name: 'MySQL' }],
          environments: ['Production'],
          data_domains: [],
        },
      })
    if (path === '/api/source-systems/42/permanent') {
      state.writes += 1
      state.retention.push(new URL(route.request().url()).searchParams.get('retain_assets'))
      if (state.fail)
        return route.fulfill({
          status: 409,
          json: { detail: 'Finish active source jobs before deleting this source system' },
        })
      state.deleted = true
      return route.fulfill({ status: 204 })
    }
    if (path === '/api/source-systems')
      return route.fulfill({
        json: { items: state.deleted ? [] : [system], total: state.deleted ? 0 : 1 },
      })
    return route.fulfill({ json: [] })
  })
  await privateAccessMode(page)
  return state
}
async function capture(page, name, fullPage = false) {
  // Keep the mobile menu open by avoiding a full-document resize while it is visible.
  await page.screenshot({ path: test.info().outputPath(`${name}.png`), fullPage })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
}
for (const width of [390, 768, 1440, 1920]) {
  for (const theme of ['light', 'dark']) {
    test(`${width} ${theme}: confirm, cancel, error and delete`, async ({ page }) => {
      // Check the destructive decision and its safe keyboard default across supported layouts.
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1080 })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      const state = await mockCatalogue(page)
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      await page.goto('/#admin/technical-metadata/source-systems')
      // Native details summaries expose their control through the accessible label.
      await page.getByLabel('More actions for Finance Platform').click()
      await page.getByRole('menuitem', { name: 'Delete Finance Platform', exact: true }).hover()
      await capture(page, `${width}-${theme}-menu`, false)
      await page.getByRole('menuitem', { name: 'Delete Finance Platform', exact: true }).click()
      const dialog = page.getByRole('dialog')
      await expect(dialog).toBeVisible()
      const bounds = await dialog.boundingBox()
      expect(bounds.y).toBeGreaterThanOrEqual(0)
      expect(bounds.y + bounds.height).toBeLessThanOrEqual(page.viewportSize().height)
      await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeFocused()
      await expect(dialog.getByRole('checkbox', { name: 'Retain all data assets' })).toBeChecked()
      await expect(dialog).toContainText('will be retained')
      await dialog.getByRole('checkbox', { name: 'Retain all data assets' }).uncheck()
      await expect(dialog).toContainText('All 42 related data assets and their lineage')
      await capture(page, `${width}-${theme}-delete-assets`)
      await dialog.getByRole('checkbox').check()
      await capture(page, `${width}-${theme}-retain-assets`)
      await page.keyboard.press('Escape')
      await expect(dialog).not.toBeVisible()
      expect(state.writes).toBe(0)
      await expect(page.getByLabel('More actions for Finance Platform')).toBeFocused()
      await page.getByLabel('More actions for Finance Platform').click()
      await page.getByRole('menuitem', { name: 'Delete Finance Platform', exact: true }).click()
      await expect(dialog.getByRole('checkbox')).toBeChecked()
      await dialog.getByRole('checkbox').uncheck()
      state.fail = true
      await dialog.getByRole('button', { name: 'Delete source system', exact: true }).click()
      await expect(page.getByRole('alert')).toContainText('Finish active source jobs')
      await capture(page, `${width}-${theme}-error`)
      state.fail = false
      await page.getByLabel('More actions for Finance Platform').click()
      await page.getByRole('menuitem', { name: 'Delete Finance Platform', exact: true }).click()
      await dialog.getByRole('button', { name: 'Delete source system', exact: true }).click()
      await expect(
        page.getByRole('heading', { name: 'No source systems found', exact: true }),
      ).toBeVisible()
      expect(state.writes).toBe(2)
      expect(state.retention).toEqual(['false', 'true'])
      expect(errors).toEqual([])
    })
  }
}

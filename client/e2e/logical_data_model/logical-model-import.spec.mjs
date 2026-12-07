import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

const targets = {
  can_import: true,
  domains: [{ id: 1, name: 'Customer' }],
  application_domains: [{ id: 2, name: 'CRM' }],
  models: [
    {
      id: 7,
      name: 'Customer & Party Logical Data Model',
      description: 'Defines parties and customers.',
      data_domain_id: 1,
      application_domain_id: 2,
      data_domain_name: 'Customer',
      application_domain_name: 'CRM',
      can_set_data_domain: true,
      can_set_application_domain: true,
    },
  ],
}
const source = 'Table party {\n id integer [pk]\n}\n'

for (const [width, height] of [
  [390, 844],
  [768, 1024],
  [1440, 1000],
  [1920, 1080],
]) {
  for (const theme of ['light', 'dark']) {
    test(`logical model import configuration and review at ${width}px in ${theme}`, async ({
      page,
    }, testInfo) => {
      // Recorded target projections isolate browser interaction checks from database mutations.
      await uxCatalogue(page)
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      await page.route('**/api/logical-data-models/import/options', (route) =>
        route.fulfill({ json: targets }),
      )
      let published = 0
      await page.route('**/api/logical-data-models/import/preview', (route) =>
        route.fulfill({
          json: {
            preview_token: 'signed-review',
            changes: [{ object_type: 'attribute', name: 'party.old_name', action: 'remove' }],
            warnings: ['Codes match exact DBML names.'],
            errors: [],
            added: 1,
            updated: 2,
            removed: 1,
            retained: 3,
            status: 'published',
          },
        }),
      )
      await page.route('**/api/logical-data-models/import/commit', (route) => {
        published++
        return route.fulfill({
          json: { model_id: 7, name: targets.models[0].name, status: 'published' },
        })
      })
      await page.setViewportSize({ width, height })
      await page.goto('/#logical-data-models/import/dbml')
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await expect(page.getByRole('heading', { name: 'Import Logical Data Model' })).toBeVisible()
      await expect(page.getByRole('button', { name: 'Review changes', exact: true })).toBeDisabled()
      await page.getByRole('radio', { name: 'Update existing model', exact: true }).check()
      await page.locator('#import-target').selectOption('7')
      await expect(page.locator('#import-name')).toHaveValue(targets.models[0].name)
      await page.getByRole('radio', { name: 'Synchronize', exact: false }).check()
      await page.locator('input[type="file"]').setInputFiles({
        name: 'customer_party.dbml',
        mimeType: 'text/plain',
        buffer: Buffer.from(source),
      })
      const button = page.getByRole('button', { name: 'Review changes', exact: true })
      await page.locator('#import-domain').selectOption('')
      await page.locator('#import-application-domain').selectOption('')
      await expect(button).toBeDisabled()
      await page.locator('#import-application-domain').selectOption('2')
      await expect(button).toBeEnabled()
      await page.locator('#import-domain').selectOption('1')
      await button.focus()
      await expect(button).toBeFocused()
      await button.hover()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({
        path: testInfo.outputPath(`configure-${width}-${theme}.png`),
        fullPage: true,
      })
      await button.click()
      await expect(page.getByRole('heading', { name: 'Review changes' })).toBeFocused()
      expect(published).toBe(0)
      const commit = page.getByRole('button', { name: 'Import model', exact: true })
      await expect(commit).toBeDisabled()
      await page.getByRole('checkbox').check()
      await expect(commit).toBeEnabled()
      await page.screenshot({
        path: testInfo.outputPath(`review-${width}-${theme}.png`),
        fullPage: true,
      })
      await commit.click()
      await expect(page.getByRole('heading', { name: 'Logical Data Model imported' })).toBeVisible()
      expect(published).toBe(1)
      await expect(page.getByRole('link', { name: 'Browse entities' })).toHaveAttribute(
        'href',
        '#logical-data-models/7/entities',
      )
      expect(errors).toEqual([])
    })
  }
}

test('import failures and empty target permissions remain recoverable', async ({ page }) => {
  // Unavailable options, permission denial and malformed files remain explicit states.
  await uxCatalogue(page)
  await page.route('**/api/logical-data-models/import/options', (route) =>
    route.fulfill({ status: 503, json: { detail: 'Import options unavailable.' } }),
  )
  await page.goto('/#logical-data-models/import/dbml')
  await expect(page.getByRole('alert')).toContainText('Import options unavailable.')
  await page.route('**/api/logical-data-models/import/options', (route) =>
    route.fulfill({
      json: { can_import: false, domains: [], application_domains: [], models: [] },
    }),
  )
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Import is unavailable' })).toBeVisible()
  await page.route('**/api/logical-data-models/import/options', (route) =>
    route.fulfill({ json: targets }),
  )
  await page.reload()
  await page.locator('#import-name').fill('New model')
  await page.locator('#import-domain').selectOption('1')
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: 'model.sql', mimeType: 'text/plain', buffer: Buffer.from(source) })
  await expect(page.getByRole('alert')).toContainText('Select a .dbml file.')
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: 'model.dbml', mimeType: 'text/plain', buffer: Buffer.from(source) })
  await page.route('**/api/logical-data-models/import/preview', (route) =>
    route.fulfill({ status: 422, json: { detail: 'DBML line 3: Unknown Table.' } }),
  )
  await page.getByRole('button', { name: 'Review changes', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('Unknown Table.')
  await expect(page.locator('#import-name')).toHaveValue('New model')
})

for (const [role, domains, applicationDomains, enabled, disabled] of [
  ['steward', [{ id: 1, name: 'Customer' }], [], '#import-domain', '#import-application-domain'],
  ['custodian', [], [{ id: 2, name: 'CRM' }], '#import-application-domain', '#import-domain'],
]) {
  test(`${role} creates a model with only their assigned domain`, async ({ page }) => {
    // The rendered create form projects field authority and sends null for the unused domain.
    await uxCatalogue(page)
    await page.route('**/api/logical-data-models/import/options', (route) =>
      route.fulfill({
        json: { can_import: true, domains, application_domains: applicationDomains, models: [] },
      }),
    )
    await page.goto('/#logical-data-models/import/dbml')
    await expect(page.locator(enabled)).toBeEnabled()
    await expect(page.locator(enabled)).toHaveValue(role === 'steward' ? '1' : '2')
    await expect(page.locator(disabled)).toBeDisabled()
    await page.locator('#import-name').fill('New model')
    await page
      .locator('input[type="file"]')
      .setInputFiles({ name: 'model.dbml', mimeType: 'text/plain', buffer: Buffer.from(source) })
    const review = page.getByRole('button', { name: 'Review changes', exact: true })
    await page.locator(enabled).selectOption('')
    await expect(review).toBeDisabled()
    await page.locator(enabled).selectOption(role === 'steward' ? '1' : '2')
    await page.route('**/api/logical-data-models/import/preview', (route) => {
      const payload = route.request().postDataJSON()
      expect(payload.data_domain_id).toBe(role === 'steward' ? 1 : null)
      expect(payload.application_domain_id).toBe(role === 'custodian' ? 2 : null)
      return route.fulfill({
        json: {
          preview_token: 'review',
          changes: [],
          warnings: [],
          errors: [],
          added: 1,
          updated: 0,
          removed: 0,
          retained: 0,
          status: 'published',
        },
      })
    })
    await review.click()
    await expect(page.getByRole('heading', { name: 'Review changes' })).toBeVisible()
  })
}

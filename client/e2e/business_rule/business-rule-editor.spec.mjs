import { test, expect } from '../fixtures/browser.mjs'
import fs from 'node:fs'

const live = process.env.MARKETPLACE_RULE_ACCEPTANCE === '1'
const fixture = live
  ? JSON.parse(fs.readFileSync(process.env.MARKETPLACE_RULE_FIXTURE, 'utf8'))
  : null

test('Business Rule creation and immutable editing with current domain authority', async ({
  page,
}, testInfo) => {
  test.skip(!live, 'Requires the explicitly supplied isolated MySQL acceptance fixture')
  test.setTimeout(120000)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  const login = await page.request.post('/api/auth/login', {
    headers: { 'x-marketplace-csrf': '1' },
    data: { username: 'br_editor', password: 'Local-rule-browser-123!' },
  })
  expect(login.status()).toBe(200)
  await page.goto('/#business-rules')
  await expect(page.getByRole('heading', { name: 'Business Rules', exact: true })).toBeVisible()
  await page.getByRole('link', { name: '+ Create business rule' }).click()
  await expect(
    page.getByRole('heading', { name: 'Create business rule', exact: true }),
  ).toBeVisible()
  await expect(page.locator('[name=data_domain_id]')).toHaveValue(String(fixture.domain_id))
  await expect(page.locator('[name=data_domain_id] option')).toHaveCount(2)
  for (const width of [1440, 1920, 768, 390]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height: 900 })
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({
        path: testInfo.outputPath(`create-${width}-${theme}.png`),
        fullPage: true,
        animations: 'disabled',
      })
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'light'
  })
  await page.screenshot({
    path: testInfo.outputPath('create-wide-light.png'),
    fullPage: true,
    animations: 'disabled',
  })
  // Native required validation and visible keyboard focus precede the first save.
  await page.getByRole('button', { name: 'Create business rule', exact: true }).click()
  await expect(page.locator('[name=name]')).toBeFocused()
  await expect(page.locator('[name=name]')).toHaveCSS('outline-style', 'solid')
  await page.locator('[name=rule_type]').selectOption('VALIDATION')
  await page.locator('[name=name]').fill('Acceptance rule')
  await page.locator('[name=code]').fill('BR-ACCEPTANCE')
  await page.locator('[name=rule_key]').fill(`ACCEPTANCE-${Date.now()}`)
  await page.getByRole('button', { name: '+ Add entities', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('checkbox')).toHaveCount(25)
  await dialog.getByRole('checkbox').first().check()
  await dialog.getByRole('button', { name: 'Next', exact: true }).click()
  await expect(dialog.getByRole('checkbox')).toHaveCount(4)
  await dialog.getByRole('checkbox').first().check()
  await expect(dialog.getByRole('status')).toContainText('2 selected')
  await dialog.getByRole('button', { name: 'Add 2 entities' }).click()
  await page.getByRole('button', { name: '+ Add attributes', exact: true }).click()
  await page.getByRole('dialog').getByRole('checkbox').first().check()
  await page.getByRole('dialog').getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(page.getByRole('region', { name: 'Logical Attributes' })).toContainText(
    'None selected',
  )
  await page.getByRole('button', { name: 'Create business rule', exact: true }).click()
  await expect(page).toHaveURL(/saved=\d+&version=1/)
  const createdId = Number(new URLSearchParams(page.url().split('?')[1]).get('saved'))
  const created = await (await page.request.get(`/api/business-rules/${createdId}`)).json()
  expect(created.logical_entities).toHaveLength(2)
  expect(created.logical_attributes).toHaveLength(0)
  await page.goto(`/#business-rules/${fixture.rule_id}/edit`)
  await expect(page.getByRole('heading', { name: 'Edit business rule', exact: true })).toBeVisible()
  await expect(page.locator('[name=name]')).toHaveValue('Policy dates must be consistent')
  for (const width of [1440, 1920, 768, 390]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height: width === 1920 ? 1080 : 900 })
      await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
      await expect(page.locator('.rule-editor')).toBeVisible()
      expect(
        (await page.locator('[name=expression_language]').boundingBox()).width,
      ).toBeGreaterThan(180)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({
        path: testInfo.outputPath(`edit-${width}-${theme}.png`),
        fullPage: true,
        animations: 'disabled',
      })
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.evaluate(() => (document.documentElement.dataset.theme = 'light'))
  await page.locator('[name=name]').fill('Policy dates clarified')
  await page.getByRole('button', { name: 'Remove Policy date sequence', exact: true }).click()
  await page.getByRole('button', { name: 'Save new version', exact: true }).click()
  await expect(page).toHaveURL(/saved=\d+&version=2/)
  const updatedId = Number(new URLSearchParams(page.url().split('?')[1]).get('saved'))
  const previous = await (await page.request.get(`/api/business-rules/${fixture.rule_id}`)).json()
  const updated = await (await page.request.get(`/api/business-rules/${updatedId}`)).json()
  expect(previous.name).toBe('Policy dates must be consistent')
  expect(previous.data_quality_checks).toHaveLength(2)
  expect(updated.data_quality_checks).toHaveLength(1)
  expect(updated.previous_version_id).toBe(previous.id)
  await page.goto(`/#business-rules/${updatedId}/edit`)
  await page.locator('[name=name]').fill('My stale draft')
  const concurrent = await page.request.post(`/api/business-rules/${updatedId}/versions`, {
    headers: { 'x-marketplace-csrf': '1' },
    data: { name: 'Other author version' },
  })
  expect(concurrent.status()).toBe(201)
  await page.getByRole('button', { name: 'Save new version', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('stale')
  await expect(page.locator('[name=name]')).toHaveValue('My stale draft')
  await expect(page.getByRole('button', { name: 'Open latest version' })).toBeVisible()
  const forbidden = await page.request.post('/api/business-rules', {
    headers: { 'x-marketplace-csrf': '1' },
    data: {
      rule_key: 'FORBIDDEN',
      code: 'FORBIDDEN',
      name: 'Forbidden',
      rule_type: 'VALIDATION',
      data_domain_id: fixture.restricted_domain_id,
    },
  })
  expect(forbidden.status()).toBe(403)
  await page.getByRole('button', { name: 'Open latest version' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Discard changes' }).click()
  await expect(page.locator('[name=name]')).toHaveValue('Other author version')
  // Direct navigation into a historical version is read-only, even after a successful edit.
  await page.goto(`/#business-rules/${fixture.rule_id}/edit`)
  await expect(page.getByText('A newer version exists.', { exact: false })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Save new version' })).toBeDisabled()
  await page.goto('/#business-rules/create')
  await page.locator('[name=name]').fill('Unsaved acceptance draft')
  await page.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page
    .getByRole('dialog')
    .getByRole('button', { name: /Continue editing/ })
    .click()
  await expect(page.locator('[name=name]')).toHaveValue('Unsaved acceptance draft')
  expect(errors).toEqual([])
})

test('Business Rule editor permission, loading and recovery states', async ({ page }, testInfo) => {
  test.skip(!live, 'Requires the explicitly supplied isolated MySQL acceptance fixture')
  await page.request.post('/api/auth/login', {
    headers: { 'x-marketplace-csrf': '1' },
    data: { username: 'br_editor', password: 'Local-rule-browser-123!' },
  })
  let release
  const waitForPermission = new Promise((resolve) => {
    release = resolve
  })
  await page.route('**/api/business-rules/management-domains', async (route) => {
    await waitForPermission
    await route.fulfill({ json: [] })
  })
  await page.goto('/#business-rules/create', { waitUntil: 'domcontentloaded' })
  await expect(page.getByText('Loading Business Rule editor…')).toBeVisible()
  await page.screenshot({
    path: testInfo.outputPath('editor-loading.png'),
    fullPage: true,
    animations: 'disabled',
  })
  release()
  await expect(page.getByRole('alert')).toContainText('no Data Domain management assignments')
  await expect(
    page.getByRole('button', { name: 'Create business rule', exact: true }),
  ).toBeDisabled()
  await page.screenshot({
    path: testInfo.outputPath('create-no-domains.png'),
    fullPage: true,
    animations: 'disabled',
  })
  await page.unroute('**/api/business-rules/management-domains')
  await page.route('**/api/business-rules/management-domains', (route) =>
    route.fulfill({ status: 503, json: { detail: 'Domain choices are temporarily unavailable.' } }),
  )
  await page.reload()
  await expect(page.getByRole('alert')).toContainText('Domain choices are temporarily unavailable')
  await page.screenshot({
    path: testInfo.outputPath('editor-lookup-error.png'),
    fullPage: true,
    animations: 'disabled',
  })
  await page.unroute('**/api/business-rules/management-domains')
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(page.locator('[name=data_domain_id]')).toHaveValue(String(fixture.domain_id))
  await expect(
    page.getByRole('button', { name: 'Create business rule', exact: true }),
  ).toBeEnabled()
})

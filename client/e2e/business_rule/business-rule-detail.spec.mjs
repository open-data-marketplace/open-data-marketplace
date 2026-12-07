import { test, expect } from '../fixtures/browser.mjs'

// Live authentication preserves application access behavior; relationship fixtures never write catalogue data.
test.skip(process.env.ASSET_QUALITY_LIVE !== '1', 'Requires the seeded development catalogue')
const stamp = '2026-11-07T09:30:00Z'
const rule = {
  id: 7,
  rule_key: 'CUSTOMER_IDENTIFIER_REQUIRED',
  version: 3,
  previous_version_id: 6,
  name: 'Customer profiles must have an identifier',
  code: 'BR-CUS-001',
  description:
    'Every customer profile must contain a customer identifier before it can be used for servicing.\nRecords without an identifier must be resolved before downstream use.',
  rule_type: 'VALIDATION',
  expression: 'customer_profile_id IS NOT NULL',
  expression_language: 'SQL',
  status: 'published',
  severity: 'high',
  change_reason: 'Clarified the customer identifier requirement.',
  data_domain: { id: 1, name: 'Customer' },
  owner: { id: 10, display_name: 'Emma van Dijk' },
  steward: { id: 11, display_name: 'Thomas de Boer' },
  created_by: { id: 10, display_name: 'Emma van Dijk' },
  logical_entities: [
    {
      id: 20,
      name: 'Customer profile',
      code: 'CUSTOMER_PROFILE',
      logical_data_model_id: 3,
      logical_data_model_name: 'Customer foundations',
    },
  ],
  logical_attributes: [
    {
      id: 30,
      name: 'Customer identifier',
      code: 'CUSTOMER_ID',
      logical_entity_id: 20,
      logical_entity_name: 'Customer profile',
      logical_data_model_name: 'Customer foundations',
    },
  ],
  data_quality_checks: [
    {
      id: 40,
      name: 'Customer profile identifier must be present',
      check_type: 'completeness',
      severity: 'high',
      status: 'active',
      asset_id: 5,
      asset_name: 'customer_profile',
      source_system_name: 'Customer Data Platform',
    },
    {
      id: 41,
      name: 'Customer identifier must be present',
      check_type: 'completeness',
      severity: 'high',
      status: 'active',
      asset_id: 6,
      asset_name: 'crm_customer',
      source_system_name: 'Customer Analytics',
    },
  ],
  is_latest_version: true,
  latest_version_id: 7,
  latest_version: 3,
  created_at: stamp,
  updated_at: stamp,
}
const older = {
  ...rule,
  id: 6,
  version: 2,
  previous_version_id: null,
  is_latest_version: false,
  description: 'Earlier requirement wording.',
  logical_entities: [],
  logical_attributes: [],
  data_quality_checks: [],
  change_reason: 'Initial requirement.',
}
const first = { ...older, id: 4, version: 1, status: 'draft' }
const version = (value) => ({ ...value, data_domain_id: 1, data_domain_name: 'Customer' })
async function signIn(page) {
  // Use the established synthetic demo identity without altering its account or responsibilities.
  const result = await page.request.post('/api/auth/login', {
    headers: { 'x-marketplace-csrf': '1' },
    data: {
      username: process.env.DQ_RULE_USERNAME ?? 'emma.vandijk',
      password: process.env.DQ_RULE_PASSWORD ?? 'fixture-password',
    },
  })
  expect(result.status()).toBe(200)
}
async function fixture(page, readOnly = false) {
  // One complete record mirrors the approved mockup while exact version reads stay separate.
  await page.route('**/api/business-rules**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/management-domains'))
      return route.fulfill({ json: readOnly ? [] : [rule.data_domain] })
    if (path.endsWith('/versions'))
      return route.fulfill({
        json: {
          items: [version(rule), version(older), version(first)],
          total: 3,
          offset: 0,
          limit: 25,
        },
      })
    if (path === '/api/business-rules/7') return route.fulfill({ json: rule })
    if (path === '/api/business-rules/6') return route.fulfill({ json: older })
    if (path === '/api/business-rules/4') return route.fulfill({ json: first })
    if (path === '/api/business-rules')
      return route.fulfill({
        json: {
          items: [
            {
              ...rule,
              data_domain_id: 1,
              data_domain_name: 'Customer',
              owner_id: 10,
              owner_name: 'Emma van Dijk',
              steward_id: 11,
              steward_name: 'Thomas de Boer',
              logical_entity_count: 1,
              logical_attribute_count: 1,
              data_quality_check_count: 2,
            },
          ],
          total: 1,
          offset: 0,
          limit: 25,
          summary: { rule_count: 1, domain_count: 1, linked_check_rule_count: 1 },
        },
      })
    return route.continue()
  })
}

test('approved detail layout, navigation and immutable versions across responsive themes', async ({
  page,
}, testInfo) => {
  test.setTimeout(120000)
  await signIn(page)
  await fixture(page)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.goto('/#business-rules?q=customer')
  await page.getByRole('link', { name: rule.name, exact: true }).click()
  await expect(page).toHaveURL(/#business-rules\/7$/)
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(rule.name)
  await expect(page.getByText('Loading version history…')).toHaveCount(0)
  for (const [width, height] of [
    [1440, 900],
    [1920, 1080],
    [1024, 768],
    [768, 1024],
    [390, 844],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height })
      await page.evaluate((theme) => {
        document.documentElement.dataset.theme = theme
        scrollTo(0, 0)
      }, theme)
      const overflow = await page.evaluate(() => ({
        width: innerWidth,
        document: document.documentElement.scrollWidth,
        elements: [...document.querySelectorAll('.rule-detail *')]
          .filter((el) => el.getBoundingClientRect().right > innerWidth + 1)
          .slice(0, 12)
          .map((el) => ({
            tag: el.tagName,
            cls: el.className,
            width: el.getBoundingClientRect().width,
          })),
      }))
      if (overflow.document > overflow.width + 1)
        console.log('Detail overflow', JSON.stringify(overflow))
      await page.screenshot({
        path: testInfo.outputPath(`detail-${width}-${theme}.png`),
        fullPage: true,
        animations: 'disabled',
      })
      expect(overflow.document <= overflow.width + 1).toBe(true)
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.getByRole('button', { name: 'Logical attributes 1', exact: true }).click()
  await expect(page.locator('[data-rule-section=attributes]')).toBeInViewport()
  await page.getByRole('button', { name: 'Version history', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Version history', exact: true })).toBeVisible()
  await page
    .locator('[data-rule-section=history]')
    .getByRole('link', { name: 'Version 2', exact: true })
    .click()
  await expect(page.locator('.rule-detail__historical')).toContainText('viewing version 2')
  await expect(page.getByRole('link', { name: 'Edit rule', exact: true })).toHaveCount(0)
  await expect(page.getByText('No logical entities linked.')).toBeVisible()
  await page.getByRole('link', { name: 'Open latest version' }).click()
  await expect(page.locator('.rule-detail__expression')).toHaveText(rule.expression)
  await page.getByRole('combobox', { name: 'Rule version' }).click()
  await page.getByRole('option', { name: 'Version 2', exact: true }).click()
  await expect(page.locator('.rule-detail__historical')).toContainText('viewing version 2')
  await page.getByRole('link', { name: 'Open latest version' }).click()
  await page.getByRole('link', { name: 'Back to Business Rules', exact: true }).click()
  await expect(page).toHaveURL(/#business-rules\?q=customer/)
  expect(errors).toEqual([])
})

test('workspace colors remain independent from Business Rule identity', async ({
  page,
}, testInfo) => {
  // The real detail route shares navigation colors with other workspaces in both themes.
  await signIn(page)
  await page.goto('/#business-rules/36')
  await expect(page.locator('.rule-detail__expression')).toBeVisible()
  const selected = page.locator('.rule-detail__navigation button[aria-current]')
  const link = page.locator('.rule-detail__governance a').first()
  for (const width of [1440, 1920, 768, 390]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height: 900 })
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
        scrollTo(0, 0)
      }, theme)
      await page.mouse.move(0, 0)
      const color = theme === 'light' ? 'rgb(16, 38, 74)' : 'rgb(183, 200, 232)'
      const hover = theme === 'light' ? 'rgb(13, 30, 57)' : 'rgb(216, 226, 242)'
      await expect(selected).toHaveCSS('color', color)
      await expect(selected).toHaveCSS('border-bottom-color', color)
      await expect(link).toHaveCSS('color', color)
      await link.hover()
      await expect(link).toHaveCSS('color', hover)
      await selected.focus()
      await expect(selected).toBeFocused()
      await expect(selected).not.toHaveCSS('outline-style', 'none')
      // Entity counts remain distinct from the selected navigation interaction.
      await expect(page.locator('.rule-detail__count').first()).not.toHaveCSS('color', color)
      await page.screenshot({
        path: testInfo.outputPath(`workspace-rule-36-${width}-${theme}.png`),
        fullPage: true,
        animations: 'disabled',
      })
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
      ).toBe(true)
    }
  }
})

test('reader access, support-panel errors, missing record retry and loading state', async ({
  page,
}) => {
  await signIn(page)
  await fixture(page, true)
  let release
  const gate = new Promise((resolve) => {
    release = resolve
  })
  await page.route('**/api/business-rules/7', async (route) => {
    await gate
    return route.fulfill({ status: 404, json: { detail: 'Not found' } })
  })
  await page.goto('/#business-rules/7')
  await expect(page.getByText('Loading Business Rule…')).toBeVisible()
  release()
  await expect(page.getByRole('alert')).toContainText('Business Rule not found.')
  await page.unroute('**/api/business-rules/7')
  await page.route('**/api/business-rules/7/versions?**', (route) =>
    route.fulfill({ status: 503, json: { detail: 'Unavailable' } }),
  )
  await page.getByRole('button', { name: 'Retry Business Rule' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(rule.name)
  await expect(page.getByRole('link', { name: 'Edit rule', exact: true })).toHaveCount(0)
  await expect(page.getByRole('alert')).toContainText('Version history could not be loaded.')
  await page.unroute('**/api/business-rules/7/versions?**')
  await page.getByRole('button', { name: 'Retry version history' }).click()
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('real seeded Rule opens from the catalogue and launches related Check evidence', async ({
  page,
}, testInfo) => {
  await signIn(page)
  await page.goto('/#business-rules/1')
  await expect(page.locator('.rule-detail__expression')).toBeVisible()
  await expect(page.getByText('Loading version history…')).toHaveCount(0)
  await page.setViewportSize({ width: 1920, height: 1080 })
  await page.screenshot({ path: testInfo.outputPath('live-seeded-detail.png'), fullPage: true })
  await page.getByRole('button', { name: 'View check', exact: false }).first().click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toBeVisible()
  await expect(dialog.getByText('Loading check history…')).toHaveCount(0)
  await page.screenshot({ path: testInfo.outputPath('related-check-dialog.png') })
  await dialog.getByRole('link', { name: 'View rule', exact: false }).first().click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.locator('.rule-detail__expression')).toBeVisible()
})

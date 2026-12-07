import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

// Keep overview counts and relationship names deterministic without changing application data.
const rule = {
  id: 7,
  rule_key: 'POLICY-DATES',
  version: 3,
  name: 'Policy dates must be consistent',
  code: 'BR-POL-001',
  description: 'End date follows start date.',
  rule_type: 'VALIDATION',
  status: 'published',
  severity: 'high',
  data_domain_id: 2,
  data_domain_name: 'Insurance',
  logical_entity_count: 1,
  logical_attribute_count: 2,
  data_quality_check_count: 1,
}
const detail = {
  logical_entities: [{ id: 1, name: 'Policy', logical_data_model_name: 'Insurance model' }],
  logical_attributes: [
    {
      id: 2,
      name: 'Start date',
      logical_entity_name: 'Policy',
      logical_data_model_name: 'Insurance model',
    },
    {
      id: 3,
      name: 'End date',
      logical_entity_name: 'Policy',
      logical_data_model_name: 'Insurance model',
    },
  ],
  data_quality_checks: [
    {
      id: 4,
      name: 'Policy dates in order',
      asset_name: 'policy_dates',
      source_system_name: 'Policy administration',
    },
  ],
}

test.use({ hasTouch: true })

test('separate linked previews support hover, keyboard, touch and both themes', async ({
  page,
}, testInfo) => {
  // Reuse the signed-in catalogue shell and isolate only the Business Rule responses.
  await uxCatalogue(page)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  let reads = 0
  let mode = 'success'
  let release
  await page.route(/\/api\/business-rules(?:\?|$)/, (route) =>
    route.fulfill({
      json: {
        items: [
          rule,
          {
            ...rule,
            id: 8,
            name: 'Unlinked rule',
            logical_entity_count: 0,
            logical_attribute_count: 0,
            data_quality_check_count: 0,
          },
        ],
        total: 2,
        offset: 0,
        limit: 25,
        summary: { rule_count: 2, domain_count: 1, linked_check_rule_count: 1 },
      },
    }),
  )
  await page.route('**/api/business-rules/management-domains', (route) =>
    route.fulfill({ json: [] }),
  )
  await page.route('**/api/business-rules/7', async (route) => {
    reads++
    if (mode === 'loading')
      await new Promise((resolve) => {
        release = resolve
      })
    if (mode === 'error') return route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
    return route.fulfill({ json: mode === 'empty' ? { ...detail, logical_entities: [] } : detail })
  })
  const panel = page.locator('.business-rule-popover')
  for (const [width, height] of [
    [1440, 900],
    [1920, 1080],
    [768, 1024],
    [390, 844],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.mouse.move(0, 0)
      await page.setViewportSize({ width, height })
      await page.goto('/#business-rules')
      await page.reload()
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await expect(page.locator('tbody tr')).toHaveCount(2)
      const row = page.locator('tbody tr').first()
      for (const [label, expected, excluded] of [
        ['1 linked Logical Entities', 'Policy', 'Start date'],
        ['2 linked Logical Attributes', 'Start date', 'Policy dates in order'],
        ['1 linked Data Quality Checks', 'Policy dates in order', 'Start date'],
      ]) {
        const trigger = row.getByRole('button', { name: label, exact: true })
        if (width === 390) await trigger.tap()
        else await trigger.hover()
        await expect(panel).toBeVisible()
        await expect(panel.locator('li').first()).toContainText(expected)
        await expect(panel).not.toContainText(excluded)
        const box = await panel.boundingBox()
        expect(box.x).toBeGreaterThanOrEqual(0)
        expect(box.x + box.width).toBeLessThanOrEqual(width)
        expect(box.y).toBeGreaterThanOrEqual(0)
        expect(box.y + box.height).toBeLessThanOrEqual(height)
        await page.screenshot({
          path: testInfo.outputPath(`${width}-${theme}-${label.split(' ').at(-1)}.png`),
        })
        await page.keyboard.press('Escape')
        await expect(panel).toHaveCount(0)
      }
      const zero = page.locator('tbody tr').last().getByLabel('0 linked Logical Entities')
      await zero.hover()
      await expect(panel).toHaveCount(0)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
    }
  }
  // Focus opens the same surface, Tab reaches its scroll area, and Escape restores the badge.
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/#business-rules')
  await page.reload()
  const trigger = page.getByRole('button', { name: '1 linked Logical Entities', exact: true })
  await trigger.focus()
  await expect(panel).toBeVisible()
  await expect(trigger).toHaveCSS('outline-style', 'solid')
  await trigger.press('Tab')
  await expect(panel).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(panel).toHaveCount(0)
  await expect(trigger).toBeFocused()
  expect(reads).toBe(9)
  // Error, retry, loading and empty states stay inside the preview instead of replacing the table.
  mode = 'error'
  await page.reload()
  await trigger.hover()
  await expect(panel).toContainText('could not be loaded')
  mode = 'loading'
  await panel.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(panel).toContainText('Loading linked items')
  await expect.poll(() => typeof release).toBe('function')
  mode = 'empty'
  release()
  await expect(panel).toContainText('No linked items available')
  await page.screenshot({ path: testInfo.outputPath('empty.png') })
  expect(errors).toEqual([])
})

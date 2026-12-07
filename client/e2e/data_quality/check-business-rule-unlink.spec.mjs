import { test, expect } from '../fixtures/browser.mjs'
import { catalogue } from '../fixtures/typography-catalogue.mjs'

const rule = {
  id: 11,
  rule_key: 'customer-identifier',
  name: 'Customer profiles must have an identifier',
  code: 'BR-CUS-001',
  description: 'Every customer profile must contain a customer identifier.',
  version: 3,
  status: 'published',
  data_domain: { id: 1, name: 'Customer' },
  can_manage: true,
}

async function prepare(page) {
  // The real nested dialogs use isolated relationship responses; no catalogue records are changed.
  await catalogue(page)
  const state = { linked: [rule], failure: 0, hold: null, writes: [] }
  await page.route('**/api/business-rules/checks/**', async (route) => {
    if (route.request().method() === 'POST') {
      state.writes.push(route.request().postDataJSON())
      if (state.hold) await state.hold
      if (state.failure)
        return route.fulfill({
          status: state.failure,
          json: { detail: 'Evidence link could not be removed.' },
        })
      state.linked = []
    }
    return route.fulfill({
      json: {
        items: state.linked,
        total: state.linked.length,
        offset: 0,
        limit: 25,
        can_link: true,
      },
    })
  })
  await page.goto('/#data-quality/checks')
  await page.clock.runFor(1400)
  await page.locator('.quality-checks__check-link').first().click()
  await expect(page.locator('.rule-evidence__row')).toContainText(rule.name)
  return state
}

for (const width of [390, 768, 1440]) {
  for (const theme of ['light', 'dark']) {
    test(`confirmed evidence unlink: ${width} ${theme}`, async ({ page }, testInfo) => {
      // Cancel and failures retain evidence; only an acknowledged, successful save removes the reviewed link.
      await page.setViewportSize({ width, height: 1000 })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      const state = await prepare(page)
      const card = page.locator('.rule-evidence')
      const trigger = card.getByRole('button', {
        name: `Unlink business rule ${rule.code}`,
        exact: true,
      })
      const popup = page.getByRole('dialog', { name: 'Unlink business rule?', exact: true })
      await card.screenshot({ path: testInfo.outputPath('row-actions.png') })
      await trigger.click()
      await expect(popup).toHaveJSProperty('open', true)
      await expect(popup.getByRole('button', { name: 'Cancel', exact: true })).toBeFocused()
      await expect(popup).toContainText(`${rule.code} · v3`)
      await expect(popup).toContainText('business rule and check will remain available')
      await page.screenshot({ path: testInfo.outputPath('confirmation.png') })
      await popup.getByRole('button', { name: 'Cancel', exact: true }).click()
      await expect(popup).toHaveCount(0)
      await expect(trigger).toBeFocused()
      expect(state.writes).toEqual([])
      await trigger.click()
      await page.keyboard.press('Escape')
      await expect(popup).toHaveCount(0)
      await expect(card).toContainText(rule.name)
      expect(state.writes).toEqual([])
      state.failure = 503
      await trigger.click()
      await popup.getByRole('button', { name: 'Unlink business rule', exact: true }).click()
      await expect(popup.getByRole('alert')).toContainText('could not be removed')
      await expect(card.locator('.rule-evidence__row')).toHaveCount(1)
      await page.screenshot({ path: testInfo.outputPath('retry-error.png') })
      state.failure = 0
      let release
      state.hold = new Promise((resolve) => {
        release = resolve
      })
      try {
        await popup.getByRole('button', { name: 'Unlink business rule', exact: true }).click()
        await expect(popup).toHaveAttribute('aria-busy', 'true')
        await expect(popup.getByRole('button', { name: 'Cancel', exact: true })).toBeDisabled()
        await expect(popup.getByRole('button', { name: 'Unlinking…', exact: true })).toBeDisabled()
        await page.keyboard.press('Escape')
        await expect(popup).toBeVisible()
        await expect.poll(() => state.writes.length).toBe(2)
        await page.screenshot({ path: testInfo.outputPath('saving.png') })
      } finally {
        release()
      }
      await expect(popup).toHaveCount(0)
      expect(state.writes[1]).toEqual({ source_rule_id: 11, target_rule_id: null })
      await expect(card.locator('.rule-evidence__row')).toHaveCount(0)
      await expect(card).toContainText('No business rules linked.')
      await expect(card.getByRole('status')).toContainText('Business rule unlinked.')
      await expect(
        card.getByRole('button', { name: 'Link business rule', exact: true }),
      ).toBeFocused()
      await page.screenshot({ path: testInfo.outputPath('unlinked.png') })
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
    })
  }
}

test('a stale evidence confirmation requires reloading before a new review', async ({ page }) => {
  // The current reviewed version remains visible after a conflict; the UI never silently retries its successor.
  const state = await prepare(page)
  state.failure = 409
  await page.getByRole('button', { name: `Unlink business rule ${rule.code}`, exact: true }).click()
  const popup = page.getByRole('dialog', { name: 'Unlink business rule?', exact: true })
  await popup.getByRole('button', { name: 'Unlink business rule', exact: true }).click()
  await expect(popup.getByRole('alert')).toContainText('Reload linked rules')
  await expect(
    popup.getByRole('button', { name: 'Unlink business rule', exact: true }),
  ).toBeDisabled()
  await popup.getByRole('button', { name: 'Reload linked rules', exact: true }).click()
  await expect(popup).toHaveCount(0)
  await expect(page.locator('.rule-evidence__row')).toContainText(rule.name)
  expect(state.writes).toHaveLength(1)
})

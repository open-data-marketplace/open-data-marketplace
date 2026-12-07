import { writeFile } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { catalogue } from '../fixtures/typography-catalogue.mjs'

const rules = Array.from({ length: 25 }, (_, index) => ({
  id: 100 + index,
  rule_key: `customer-requirement-${index}`,
  name: `Customer requirement ${index + 1}`,
  code: `BR-CUS-${index + 1}`,
  description: 'A governed customer requirement supported by data quality evidence.',
  version: 1,
  status: 'published',
  data_domain: { id: 1, name: 'Customer' },
  can_manage: true,
}))

async function prepare(page) {
  // A populated picker exercises scrolling and focus without reading or writing application records.
  await catalogue(page)
  const writes = []
  await page.route('**/api/business-rules/management-domains', (route) =>
    route.fulfill({ json: [rules[0].data_domain] }),
  )
  await page.route('**/api/business-rules/checks/**', (route) => {
    const url = new URL(route.request().url())
    if (route.request().method() !== 'GET') writes.push(route.request().postDataJSON())
    const search = url.searchParams.get('search')?.toLowerCase() ?? ''
    const items = url.pathname.endsWith('/choices')
      ? rules.filter((rule) => rule.name.toLowerCase().includes(search))
      : [{ ...rules[0], id: 11, rule_key: 'linked-customer-rule', code: 'BR-CUS-LINKED' }]
    return route.fulfill({
      json: { items, total: items.length, offset: 0, limit: 25, can_link: true },
    })
  })
  await page.goto('/#data-quality/checks')
  await page.clock.runFor(1400)
  await page.locator('.quality-checks__check-link').first().click()
  await expect(page.locator('.rule-evidence__row')).toBeVisible()
  return writes
}

for (const [width, height] of [
  [390, 844],
  [768, 1024],
  [1440, 900],
  [1440, 600],
]) {
  for (const theme of ['light', 'dark']) {
    test(`rule picker control layout: ${width}x${height} ${theme}`, async ({ page }, testInfo) => {
      // Keyboard focus and selected borders stay visible inside a genuinely scrolling nested modal.
      await page.setViewportSize({ width, height })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      const writes = await prepare(page)
      const card = page.locator('.rule-evidence')
      const link = card.getByRole('button', { name: 'Link business rule', exact: true })
      const change = card.getByRole('button', {
        name: 'Change linked rule BR-CUS-LINKED',
        exact: true,
      })
      await expect(link).not.toHaveClass(/\bbutton-primary\b/)
      await page.keyboard.press('Tab')
      await change.focus()
      const standard = await change.evaluate((element) => {
        const style = getComputedStyle(element)
        return { border: style.borderColor, foreground: style.color, focus: style.outlineColor }
      })
      await link.focus()
      await expect(link).toHaveCSS('border-color', standard.border)
      await expect(link).toHaveCSS('color', standard.foreground)
      await expect(link).toHaveCSS('outline-color', standard.focus)
      await link.press('Enter')
      const picker = page.getByRole('dialog', { name: 'Link business rule', exact: true })
      const input = picker.getByRole('searchbox', { name: 'Search business rules', exact: true })
      await expect(input).toBeFocused()
      await expect(picker.getByRole('radio')).toHaveCount(25)
      const fieldFocus = await picker
        .locator('.domain-search')
        .evaluate((element) => getComputedStyle(element).outlineColor)
      const domain = picker.getByRole('combobox', { name: 'Data Domain', exact: true })
      await domain.click()
      await expect(domain).toHaveCSS('outline-color', fieldFocus)
      await expect(domain).toHaveCSS('border-color', standard.border)
      await expect(picker.getByRole('option', { name: 'Customer', exact: true })).toBeVisible()
      await page.keyboard.press('Escape')
      await expect(picker).toBeVisible()
      await input.focus()
      const geometry = await picker.evaluate((element) => {
        const body = element.querySelector('.tag-dialog__body').getBoundingClientRect()
        const search = element.querySelector('.domain-search')
        const style = getComputedStyle(search)
        const field = search.getBoundingClientRect()
        const select = element.querySelector('#check-rule-domain').getBoundingClientRect()
        const close = element.querySelector('.tag-dialog__heading > button').getBoundingClientRect()
        const dialog = element.getBoundingClientRect()
        return {
          gutter: field.top - body.top,
          selectGutter: select.top - body.top,
          ring: parseFloat(style.outlineWidth) + parseFloat(style.outlineOffset),
          closeTop: close.top,
          dialogTop: dialog.top,
          closeBottom: close.bottom,
          dialogBottom: dialog.bottom,
        }
      })
      await page.screenshot({ path: testInfo.outputPath('focused-search.png') })
      await writeFile(testInfo.outputPath('geometry.json'), JSON.stringify(geometry, null, 2))
      expect(geometry.gutter).toBeGreaterThanOrEqual(geometry.ring)
      expect(geometry.selectGutter).toBeGreaterThanOrEqual(geometry.ring)
      expect(geometry.closeTop).toBeGreaterThan(geometry.dialogTop)
      expect(geometry.closeBottom).toBeLessThan(geometry.dialogBottom)
      const focusColor = await picker
        .locator('.domain-search')
        .evaluate((element) => getComputedStyle(element).outlineColor)
      await input.fill('No matching requirement')
      await page.clock.runFor(350)
      await expect(picker).toContainText('No matching business rules.')
      await input.fill('Customer requirement')
      await page.clock.runFor(350)
      await expect(picker.getByRole('radio')).toHaveCount(25)
      await picker.getByRole('radio').first().check()
      await expect(picker.locator('.rule-evidence-picker__choice').first()).toHaveCSS(
        'border-color',
        focusColor,
      )
      await page.screenshot({ path: testInfo.outputPath('selected-rule.png') })
      await picker.getByRole('button', { name: 'Cancel', exact: true }).click()
      await expect(link).toBeFocused()
      expect(writes).toEqual([])
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
    })
  }
}

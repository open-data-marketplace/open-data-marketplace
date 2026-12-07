import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

// Exercise real picker rendering while keeping catalogue reads isolated from application data.
test('compact relationship pickers preserve draft selections and keyboard access', async ({
  page,
}, testInfo) => {
  await uxCatalogue(page)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.route('**/api/business-rules/management-domains', (route) =>
    route.fulfill({ json: [{ id: 2, name: 'Insurance' }] }),
  )
  let state = 'success'
  let releaseChoices
  await page.route('**/api/business-rules/lookups/**', async (route) => {
    if (state === 'loading')
      await new Promise((resolve) => {
        releaseChoices = resolve
      })
    const url = new URL(route.request().url())
    const kind = url.pathname.split('/').at(-1)
    const search = url.searchParams.get('search') || ''
    const offset = Number(url.searchParams.get('offset'))
    if (state === 'error')
      return route.fulfill({ status: 503, json: { detail: 'Choices temporarily unavailable.' } })
    const rows = Array.from({ length: 29 }, (_, i) => ({
      id: i + 1,
      name:
        kind === 'entities'
          ? `Policy ${i + 1}`
          : kind === 'attributes'
            ? `Policy.Start date ${i + 1}`
            : `Policy dates in order ${i + 1}`,
      context:
        kind === 'entities'
          ? 'Insurance model'
          : kind === 'attributes'
            ? 'Insurance model · Policy'
            : 'policy_dates · Policy administration',
    })).filter((item) => item.name.toLowerCase().includes(search.toLowerCase()))
    await route.fulfill({
      json: { items: rows.slice(offset, offset + 25), total: rows.length, offset, limit: 25 },
    })
  })
  await page.goto('/#business-rules/create')
  await expect(
    page.getByRole('heading', { name: 'Create business rule', exact: true }),
  ).toBeVisible()
  for (const [kind, title, region] of [
    ['entities', 'Add entities', 'Logical Entities'],
    ['attributes', 'Add attributes', 'Logical Attributes'],
    ['checks', 'Link checks', 'Linked checks'],
  ]) {
    const trigger = page.getByRole('button', { name: `+ ${title}`, exact: true })
    await trigger.click()
    const dialog = page.getByRole('dialog')
    await expect(dialog.getByRole('checkbox')).toHaveCount(25)
    await expect(dialog.getByRole('searchbox')).toBeFocused()
    await dialog.getByRole('checkbox').first().check()
    await expect(dialog.locator('tbody tr').first()).toHaveClass('is-selected')
    await dialog.getByRole('button', { name: 'Next', exact: true }).click()
    await expect(dialog.getByRole('checkbox')).toHaveCount(4)
    await dialog.getByRole('checkbox').first().check()
    await expect(dialog.getByRole('status')).toContainText('2 selected')
    await dialog.getByRole('searchbox').fill('no-match')
    await page.clock.runFor(300)
    await expect(dialog.getByText('No matching choices.')).toBeVisible()
    await expect(dialog.getByRole('status')).toContainText('2 selected')
    await dialog.getByRole('button', { name: 'Clear', exact: true }).click()
    await expect(dialog.getByRole('status')).toContainText('0 selected')
    await dialog.getByRole('searchbox').fill('')
    await page.clock.runFor(300)
    await expect(dialog.getByRole('checkbox')).toHaveCount(25)
    await dialog.getByRole('checkbox').first().check()
    for (const [width, height] of [
      [1440, 900],
      [1920, 1080],
      [768, 1024],
      [390, 844],
    ]) {
      for (const theme of ['light', 'dark']) {
        await page.setViewportSize({ width, height })
        await page.evaluate((value) => {
          document.documentElement.dataset.theme = value
        }, theme)
        const box = await dialog.boundingBox()
        expect(box.width).toBeLessThanOrEqual(Math.min(822, width - 30))
        expect(box.height).toBeLessThanOrEqual(height * 0.85 + 2)
        expect(box.x).toBeGreaterThanOrEqual(0)
        await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeInViewport()
        const before = await dialog.locator('header').boundingBox()
        await dialog.locator('.picker-results').evaluate((el) => {
          el.scrollTop = el.scrollHeight
        })
        expect((await dialog.locator('header').boundingBox()).y).toBe(before.y)
        await dialog.locator('.picker-results').evaluate((el) => {
          el.scrollTop = 0
        })
        await page.screenshot({
          path: testInfo.outputPath(`${kind}-${width}-${theme}.png`),
          animations: 'disabled',
        })
      }
    }
    await page.setViewportSize({ width: 1440, height: 900 })
    // The shell wraps focus and Escape returns to the opening action without applying.
    const action = dialog.getByRole('button', {
      name:
        kind === 'checks'
          ? 'Link 1 check'
          : `Add 1 ${kind === 'entities' ? 'entity' : 'attribute'}`,
      exact: true,
    })
    await action.focus()
    await page.keyboard.press('Tab')
    await expect(dialog.getByRole('button', { name: `Close ${title}` })).toBeFocused()
    await page.keyboard.press('Shift+Tab')
    await expect(action).toBeFocused()
    await action.click()
    await expect(page.getByRole('region', { name: region })).not.toContainText('None selected.')
    await trigger.click()
    await expect(dialog.getByRole('checkbox').first()).toBeChecked()
    await dialog.getByRole('button', { name: 'Clear', exact: true }).click()
    await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
    await trigger.click()
    await expect(dialog.getByRole('checkbox').first()).toBeChecked()
    await page.keyboard.press('Escape')
    await expect(dialog).not.toBeVisible()
    await expect(trigger).toBeFocused()
    state = 'error'
    await trigger.click()
    await expect(dialog.getByRole('alert')).toContainText('Choices temporarily unavailable')
    state = 'loading'
    await dialog.getByRole('button', { name: 'Retry', exact: true }).click()
    await expect(dialog.getByText('Loading choices…')).toBeVisible()
    await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeInViewport()
    await page.screenshot({ path: testInfo.outputPath(`${kind}-loading.png`) })
    state = 'success'
    releaseChoices()
    await expect(dialog.getByRole('checkbox')).toHaveCount(25)
    await dialog.getByRole('button', { name: `Close ${title}` }).click()
  }
  expect(errors).toEqual([])
})

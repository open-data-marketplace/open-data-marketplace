import { test, expect } from '../fixtures/browser.mjs'

// These scenarios read the existing development quality catalogue; all relationship writes are intercepted.
test.skip(
  process.env.ASSET_QUALITY_LIVE !== '1',
  'Requires the seeded development quality catalogue',
)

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
const target = {
  ...rule,
  id: 12,
  rule_key: 'customer-identity',
  name: 'Customer identification is mandatory',
  code: 'BR-CUS-014',
  version: 2,
}
const pageOf = (items) => ({ items, total: items.length, offset: 0, limit: 25, can_link: true })

// Exercise actual dialog rendering and interactions without changing the development catalogue.
test('link and replace preserve draft cancellation, keyboard focus and server errors', async ({
  page,
}) => {
  let linked = [rule]
  const writes = []
  let fail = false
  const login = await page.request.post('/api/auth/login', {
    headers: { 'x-marketplace-csrf': '1' },
    data: {
      username: process.env.DQ_RULE_USERNAME ?? 'emma.vandijk',
      password: process.env.DQ_RULE_PASSWORD ?? 'fixture-password',
    },
  })
  expect(login.status()).toBe(200)
  await page.route('**/api/business-rules/management-domains', (route) =>
    route.fulfill({ json: [rule.data_domain] }),
  )
  await page.route('**/api/business-rules/checks/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    if (url.pathname.endsWith('/choices')) return route.fulfill({ json: pageOf([target]) })
    if (request.method() === 'POST') {
      if (fail)
        return route.fulfill({ status: 409, json: { detail: 'Business Rule version is stale' } })
      writes.push(request.postDataJSON())
      linked = [{ ...target, version: 3 }]
    }
    return route.fulfill({ json: pageOf(linked) })
  })
  await page.goto('/#data-quality/checks')
  await page.locator('.quality-checks__check-link').first().click()
  const card = page.locator('.rule-evidence')
  await expect(card).toContainText(rule.name)
  await card.getByRole('button', { name: 'Link business rule', exact: true }).click()
  let dialog = page.locator('.rule-evidence-picker')
  await expect(
    dialog.getByRole('button', { name: 'Link business rule', exact: true }),
  ).toBeDisabled()
  await dialog.getByRole('radio').check()
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  expect(writes).toEqual([])
  await expect(card.getByRole('button', { name: 'Link business rule', exact: true })).toBeFocused()
  await card.getByRole('button', { name: `Change linked rule ${rule.code}` }).click()
  dialog = page.locator('.rule-evidence-picker')
  await dialog.getByRole('radio').check()
  await expect(dialog).toContainText(`Replace ${rule.code} with ${target.code}`)
  await dialog.getByRole('button', { name: 'Save change', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  expect(writes).toHaveLength(1)
  expect(writes[0]).toEqual({ source_rule_id: rule.id, target_rule_id: target.id })
  await expect(card).toContainText(target.name)
  await expect(card).toContainText('Linked business rule changed.')
  // A stale save keeps the picker open and requires a fresh reviewed source version.
  fail = true
  await card.getByRole('button', { name: 'Link business rule', exact: true }).click()
  dialog = page.locator('.rule-evidence-picker')
  await dialog.getByRole('radio').check()
  await dialog.getByRole('button', { name: 'Link business rule', exact: true }).click()
  await expect(dialog.getByRole('alert')).toContainText('Reload linked rules')
  await expect(
    dialog.getByRole('button', { name: 'Link business rule', exact: true }),
  ).toBeDisabled()
  await dialog.getByRole('button', { name: 'Reload linked rules', exact: true }).click()
  await expect(dialog).toHaveCount(0)
})

test('live demo comparison captures modal and both pickers across themes and sizes', async ({
  page,
}, testInfo) => {
  test.skip(
    process.env.ASSET_QUALITY_LIVE !== '1',
    'Requires the existing development quality demo',
  )
  test.setTimeout(120000)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  const login = await page.request.post('/api/auth/login', {
    headers: { 'x-marketplace-csrf': '1' },
    data: {
      username: process.env.DQ_RULE_USERNAME ?? 'emma.vandijk',
      password: process.env.DQ_RULE_PASSWORD ?? 'fixture-password',
    },
  })
  expect(login.status()).toBe(200)
  await page.goto('/#data-quality/checks')
  await page.locator('.quality-checks__check-link').first().click()
  const card = page.locator('.rule-evidence')
  await expect(card.locator('.rule-evidence__row').first()).toBeVisible()
  for (const [width, height] of [
    [1440, 900],
    [1920, 1080],
    [768, 1024],
    [390, 844],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height })
      await page.evaluate((theme) => {
        document.documentElement.dataset.theme = theme
      }, theme)
      const outer = page.locator('.quality-check-dialog')
      await outer
        .locator('.tag-dialog__body')
        .first()
        .evaluate((el) => {
          el.scrollTop = 0
        })
      if (width <= 600) await card.scrollIntoViewIfNeeded()
      else if (width < 1000)
        await outer.getByRole('button', { name: 'Business rules', exact: true }).click()
      await page.screenshot({
        path: testInfo.outputPath(`modal-${width}-${theme}.png`),
        animations: 'disabled',
      })
      // The linked Rule card remains above history and never overflows its modal.
      const cardBounds = await card.boundingBox()
      const historyBounds = await page.locator('.quality-check-dialog__history').boundingBox()
      expect(cardBounds.y).toBeLessThan(historyBounds.y)
      expect(await outer.evaluate((el) => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
      for (const kind of ['connect', 'change']) {
        if (kind === 'connect')
          await card.getByRole('button', { name: 'Link business rule', exact: true }).click()
        else
          await card
            .getByRole('button', { name: 'Change linked rule', exact: false })
            .first()
            .click()
        const picker = page.locator('.rule-evidence-picker')
        await picker
          .getByRole('searchbox', { name: 'Search business rules' })
          .fill('Customer master')
        await expect(picker.getByRole('radio').first()).toBeVisible()
        await picker.getByRole('radio').first().check()
        if (width <= 600)
          await picker.locator('.rule-evidence-picker__choice').first().scrollIntoViewIfNeeded()
        await expect(
          picker.getByRole('button', {
            name: kind === 'connect' ? 'Link business rule' : 'Save change',
            exact: true,
          }),
        ).toBeEnabled()
        expect(await picker.evaluate((el) => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
        await page.screenshot({
          path: testInfo.outputPath(`${kind}-${width}-${theme}.png`),
          animations: 'disabled',
        })
        // Native dialog focus stays on the top dialog and restores to its trigger on Cancel.
        await picker.getByRole('button', { name: 'Cancel', exact: true }).click()
        await expect(picker).toHaveCount(0)
      }
    }
  }
  expect(errors).toEqual([])
})

// Empty, loading and failed reads remain distinct from an actually unlinked requirement.
test('relationship empty, loading and retry states stay usable', async ({ page }, testInfo) => {
  const login = await page.request.post('/api/auth/login', {
    headers: { 'x-marketplace-csrf': '1' },
    data: {
      username: process.env.DQ_RULE_USERNAME ?? 'emma.vandijk',
      password: process.env.DQ_RULE_PASSWORD ?? 'fixture-password',
    },
  })
  expect(login.status()).toBe(200)
  let readFailed = true
  let choiceState = 'loading'
  let release
  const gate = new Promise((resolve) => {
    release = resolve
  })
  await page.route('**/api/business-rules/management-domains', (route) =>
    route.fulfill({ json: [rule.data_domain] }),
  )
  await page.route('**/api/business-rules/checks/**', async (route) => {
    if (new URL(route.request().url()).pathname.endsWith('/choices')) {
      if (choiceState === 'loading') await gate
      if (choiceState === 'error')
        return route.fulfill({ status: 503, json: { detail: 'Temporarily unavailable' } })
      return route.fulfill({ json: pageOf(choiceState === 'ready' ? [target] : []) })
    }
    return readFailed
      ? route.fulfill({ status: 503, json: { detail: 'Temporarily unavailable' } })
      : route.fulfill({ json: pageOf([]) })
  })
  await page.goto('/#data-quality/checks')
  await page.locator('.quality-checks__check-link').first().click()
  const card = page.locator('.rule-evidence')
  await expect(card.getByRole('alert')).toContainText('Business rules could not be loaded.')
  readFailed = false
  await card.getByRole('button', { name: 'Retry business rules' }).click()
  await expect(card).toContainText('No business rules linked.')
  await page.screenshot({ path: testInfo.outputPath('empty-rules.png') })
  await card.getByRole('button', { name: 'Link business rule', exact: true }).click()
  const picker = page.locator('.rule-evidence-picker')
  await expect(picker).toContainText('Loading business rule choices…')
  choiceState = 'empty'
  release()
  await expect(picker).toContainText('No matching business rules.')
  await picker.getByRole('button', { name: 'Cancel' }).click()
  choiceState = 'error'
  await card.getByRole('button', { name: 'Link business rule', exact: true }).click()
  await expect(picker.getByRole('alert')).toContainText(
    'Business rule choices could not be loaded.',
  )
  await page.screenshot({ path: testInfo.outputPath('choices-error.png') })
  choiceState = 'ready'
  await picker.getByRole('button', { name: 'Retry choices' }).click()
  await expect(picker.getByRole('radio')).toBeVisible()
  await picker.getByRole('button', { name: 'Cancel' }).click()
  await expect(card).toContainText('No business rules linked.')
})

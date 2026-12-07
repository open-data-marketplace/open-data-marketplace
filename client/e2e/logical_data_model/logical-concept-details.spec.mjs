import { readFile } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

const records = JSON.parse(
  await readFile(new URL('../fixtures/logical-detail-responses.json', import.meta.url), 'utf8'),
)
async function catalogue(page) {
  // Reuse the signed-in catalogue shell while isolating the new logical detail responses.
  await uxCatalogue(page)
  const state = { fail: false, empty: false, hold: null, requests: [] }
  await page.route(/\/api\/(logical-data-models|logical-entities)\//, async (route) => {
    const url = new URL(route.request().url())
    state.requests.push(url.pathname + url.search)
    if (state.hold) await state.hold
    let body = url.pathname.endsWith('/entities/11')
      ? structuredClone(records.entity)
      : url.pathname.endsWith('/attributes/31')
        ? structuredClone(records.attribute)
        : url.pathname === '/api/logical-entities/11/attributes'
          ? structuredClone(records.attributes)
          : url.pathname.endsWith('/entities')
            ? structuredClone(records.entities)
            : url.pathname.endsWith('/attributes')
              ? structuredClone(records.modelAttributes)
              : null
    if (!body) return route.fulfill({ status: 404, json: { detail: 'Not found' } })
    if (state.fail) return route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
    if (state.empty && body.business_mappings) {
      body.business_mappings = { items: [], total: 0, offset: 0, limit: 10 }
      body.physical_mappings = { items: [], total: 0, offset: 0, limit: 10 }
    }
    return route.fulfill({ json: body })
  })
  return state
}
for (const [width, height] of [
  [1440, 900],
  [1920, 1080],
  [768, 1024],
  [390, 844],
]) {
  for (const theme of ['light', 'dark']) {
    test(`logical details ${width}px ${theme}`, async ({ page }, testInfo) => {
      // Validate both entry links and refreshable destinations in the running Vite application.
      await catalogue(page)
      await page.setViewportSize({ width, height })
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      await page.goto('/#logical-data-models/3/entities')
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
      const modelHero = await page.locator('.marketplace-page-frame__hero').boundingBox()
      await page.getByRole('link', { name: 'Customer', exact: true }).click()
      await expect(page).toHaveURL(/#logical-data-models\/3\/entities\/11$/)
      await expect(page.getByRole('heading', { name: 'Customer', exact: true })).toBeVisible()
      for (const kind of ['entity', 'attribute']) {
        if (kind === 'attribute')
          await page.getByRole('link', { name: 'Customer identifier', exact: true }).click()
        await expect(
          page.getByRole('heading', {
            name: kind === 'entity' ? 'Customer' : 'Customer identifier',
            exact: true,
          }),
        ).toBeVisible()
        await expect(page.getByRole('heading', { name: 'Physical implementations' })).toBeVisible()
        await expect(page.getByRole('button', { name: /^(Create|Edit)/ })).toHaveCount(0)
        await expect(page.getByText('Data Explorer', { exact: true })).toHaveCount(0)
        const hero = page.locator('.marketplace-page-frame__hero')
        expect((await hero.boundingBox()).x).toBe(modelHero.x)
        expect((await hero.boundingBox()).width).toBe(modelHero.width)
        await expect(page.locator('.entity-hero--bleed').first()).toHaveAttribute(
          'data-hero-family',
          'logical-data-model',
        )
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
          true,
        )
        const firstCard = page.getByRole('region', { name: 'Definition', exact: true })
        expect((await firstCard.boundingBox()).x).toBeGreaterThanOrEqual(modelHero.x)
        // Detail tables retain the model browse hierarchy instead of inheriting body text sizing.
        for (const table of await page.locator('.logical-concept-detail__table').all()) {
          await expect(table.locator('th').first()).toHaveCSS('font-size', '12px')
          await expect(table.locator('td').first()).toHaveCSS('font-size', '13px')
          await expect(table.locator('td a').first()).toHaveCSS('font-size', '14px')
        }
        for (const code of await page.locator('.logical-concept-detail__code').all())
          await expect(code).toHaveCSS('font-size', '12px')
        await page.screenshot({
          path: testInfo.outputPath(`${kind}-${width}-${theme}.png`),
          fullPage: true,
        })
        const link = page.getByRole('link', {
          name: kind === 'entity' ? 'customer_master' : 'customer_id',
          exact: true,
        })
        await link.hover()
        await page.keyboard.press('Tab')
        await link.focus()
        await expect(link).toBeFocused()
        await expect(link).toHaveCSS('outline-style', 'solid')
      }
      await page.reload()
      await expect(
        page.getByRole('heading', { name: 'Customer identifier', exact: true }),
      ).toBeVisible()
      await page
        .getByRole('region', { name: 'Attribute properties' })
        .getByRole('link', { name: 'Customer', exact: true })
        .click()
      await expect(page).toHaveURL(/\/entities\/11$/)
      expect(errors).toEqual([])
    })
  }
}
test('logical details loading, empty mappings and failure recovery', async ({ page }, testInfo) => {
  // Page identity and recovery stay understandable when detail reads are pending or fail.
  const state = await catalogue(page)
  let release
  state.hold = new Promise((resolve) => {
    release = resolve
  })
  await page.goto('/#logical-data-models/3/attributes/31')
  await expect(
    page.getByRole('status').filter({ hasText: 'Loading logical attribute' }),
  ).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('loading.png'), fullPage: true })
  state.hold = null
  state.empty = true
  release()
  await expect(page.getByText('No readable active business mappings recorded.')).toBeVisible()
  await expect(page.getByText('No active physical implementations recorded.')).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('empty.png'), fullPage: true })
  state.fail = true
  await page.reload()
  await expect(page.getByRole('alert')).toContainText('could not be loaded')
  await page.screenshot({ path: testInfo.outputPath('error.png'), fullPage: true })
  state.fail = false
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: 'Customer identifier', exact: true }),
  ).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Attribute properties' })).toBeVisible()
})

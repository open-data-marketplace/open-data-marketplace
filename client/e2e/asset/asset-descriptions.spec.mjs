import { readFile, mkdir } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'

const fixturePath = process.env.MARKETPLACE_ASSET_DESCRIPTION_FIXTURE
const output = path.resolve('../docs/design/implemented/asset-descriptions')
test.skip(
  !fixturePath,
  'requires the existing demo seed executed in a non-production Marketplace database',
)
for (const [label, width, height] of [
  ['desktop', 1440, 900],
  ['laptop', 1280, 800],
  ['tablet', 768, 1024],
]) {
  test(`seeded descriptions, full detail text, navigation and overflow at ${label}`, async ({
    browser,
  }) => {
    // The actual demo API and real session exercise catalogue and classification integrations without interception.
    test.setTimeout(120000)
    const fixture = JSON.parse(await readFile(fixturePath, 'utf8'))
    const context = await browser.newContext({ viewport: { width, height } })
    await context.addCookies([
      {
        name: 'marketplace_session',
        value: fixture.token,
        domain: '127.0.0.1',
        path: '/',
        httpOnly: true,
        sameSite: 'Lax',
      },
    ])
    const page = await context.newPage()
    const failures = []
    page.on('pageerror', (error) => failures.push(error.message))
    page.on('response', (response) => {
      // An unconfigured demo source deliberately returns 404 for optional connection and schedule settings.
      const pathname = new URL(response.url()).pathname
      if (
        response.status() === 404 &&
        /^\/api\/source-systems\/\d+\/(connection|schedule)$/.test(pathname)
      )
        return
      if (response.url().includes('/api/') && response.status() >= 400)
        failures.push(`${response.status()} ${pathname}`)
    })
    async function capture(name) {
      // Dense tables may scroll locally; the surrounding page must fit every supported viewport.
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.waitForFunction(() => !document.querySelector('[aria-busy="true"]'))
      await page.mouse.move(0, 0)
      await page.screenshot({ path: path.join(output, `${label}-${name}.png`), fullPage: false })
    }
    try {
      await mkdir(output, { recursive: true })
      await page.goto('/#assets')
      await expect(page.getByRole('searchbox', { name: 'Search data assets' })).toBeVisible()
      await page
        .getByRole('searchbox', { name: 'Search data assets' })
        .fill('databricks_customer_analytics')
      await expect(page.locator('.assets-browse__table tbody tr').first()).toBeVisible()
      await expect(page.getByText('353 data assets', { exact: true })).toBeVisible()
      await expect(
        page.locator('.assets-browse__table [data-classification]').first(),
      ).toBeVisible()
      await capture('overview')
      const more = page.locator('.assets-browse__description summary').first()
      if (await more.count()) {
        await more.focus()
        await page.keyboard.press('Enter')
        await expect(page.locator('.assets-browse__description details[open]')).toHaveCount(1)
        await capture('overview-expanded')
      }
      // Each example is resolved from a source-defined identity, then checked against the persisted API representation.
      for (const [length, item] of Object.entries(fixture.examples)) {
        const response = await context.request.get(`/api/assets/${item.id}`)
        expect(response.ok()).toBe(true)
        expect((await response.json()).description).toBe(item.description)
        await page.goto(`/#assets/${item.id}`)
        await expect(page.locator('.asset-detail-description').first()).toHaveText(item.description)
        await expect(page.locator('.classification-card')).toBeVisible()
        await capture(`detail-${length}`)
      }
      await page.goto(`/#assets/${fixture.table_id}`)
      await expect(page.locator('.asset-detail-columns')).toBeVisible()
      await expect(
        page.locator('.asset-detail-columns').getByText('Description', { exact: true }),
      ).toBeVisible()
      await capture('table-columns')
      await page.locator('.asset-detail-columns').scrollIntoViewIfNeeded()
      await capture('table-columns-reading')
      await page.goto(`/#assets/${fixture.catalog_id}`)
      await expect(page.locator('main h1')).toBeVisible()
      await capture('catalog')
      await page.goto(`/#assets/${fixture.schema_id}`)
      await expect(page.locator('main h1')).toBeVisible()
      await capture('schema')
      await page.goto(`/#admin/technical-metadata/source-systems/${fixture.source_id}/databases`)
      await expect(
        page.getByRole('heading', { name: 'Customer Analytics Unity Catalog' }),
      ).toBeVisible()
      await expect(page.locator('.source-asset-browser tbody tr').first()).toBeVisible()
      await capture('source-schemas')
      await page.goto('/#search?q=consent&type=assets')
      await expect(page.locator('.universal-result-row').first()).toBeVisible()
      await capture('search-assets')
      if (label === 'desktop') {
        await page.goto(`/#assets/${fixture.examples['very-long'].id}`)
        await expect(page.locator('.asset-detail-description').first()).toHaveText(
          fixture.examples['very-long'].description,
        )
        await page.evaluate(() => (document.documentElement.dataset.theme = 'dark'))
        await capture('detail-dark')
      }
      expect(failures).toEqual([])
    } finally {
      await context.close()
    }
  })
}

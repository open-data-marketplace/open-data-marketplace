import { readFile, mkdir } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'

const fixturePath = process.env.MARKETPLACE_CLASSIFICATION_SEED_FIXTURE
const output = path.resolve('../docs/design/implemented/classification-seeds')
test.skip(!fixturePath, 'requires the actual demo sequence in an isolated test database')

test('source-seeded confidentiality appears consistently across supported catalogue pages', async ({
  browser,
}) => {
  // Use a real signed test session and the unmodified Vue/API stack; no response or authorization interception.
  test.setTimeout(120000)
  const fixture = JSON.parse(await readFile(fixturePath, 'utf8'))
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } })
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
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  page.on('response', (response) => {
    if (response.url().includes('/api/') && response.status() >= 400)
      errors.push(`${response.status()} ${new URL(response.url()).pathname}`)
  })
  try {
    await mkdir(output, { recursive: true })
    for (const [name, route] of [
      ['01-assets-overview', 'assets'],
      ['02-asset-inheritance', `assets/${fixture.refs.DATA_ASSET}`],
      ['03-cde-classification', `critical-data-elements/${fixture.refs.CRITICAL_DATA_ELEMENT}`],
      ['04-product-classification', `products/${fixture.refs.DATA_PRODUCT}`],
      ['05-tag-classification', `tags/${fixture.refs.TAG}`],
      ['06-classification-overview', 'classifications'],
    ]) {
      await page.goto(`/#${route}`)
      await expect(page.locator('main h1').first()).toBeVisible({ timeout: 20000 })
      if (route === 'assets')
        await expect(
          page.locator('.assets-browse__table [data-classification]').first(),
        ).toBeVisible()
      else if (route === 'classifications')
        await expect(page.locator('.classification-definition')).toHaveCount(4)
      else
        await expect(
          page.locator('.classification-card [data-classification]').first(),
        ).toBeVisible({ timeout: 20000 })
      if (route.startsWith('assets/')) {
        // Source Product membership makes the effective label stricter than this table's Internal direct label.
        await expect(
          page.locator('.classification-levels [data-classification="HIGHLY_CONFIDENTIAL"]'),
        ).toBeVisible()
        await expect(
          page.locator('.classification-levels [data-classification="INTERNAL"]'),
        ).toBeVisible()
        await expect(page.locator('.classification-card')).toContainText('Sensitive Data')
      }
      if (route.startsWith('tags/'))
        await expect(page.locator('.universal-result-row').first()).toBeVisible()
      await page.waitForFunction(() => !document.querySelector('[aria-busy="true"]'))
      await page.locator('h1').first().click()
      await page.mouse.move(0, 0)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({ path: path.join(output, `${name}.png`), fullPage: true })
    }
    expect(errors).toEqual([])
  } catch (error) {
    console.error(errors)
    throw error
  } finally {
    await context.close()
  }
})

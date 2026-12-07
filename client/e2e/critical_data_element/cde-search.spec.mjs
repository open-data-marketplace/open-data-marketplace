import { readFile, mkdir } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'
const fixturePath = process.env.MARKETPLACE_CDE_FIXTURE
const output = path.resolve(
  process.env.E2E_ARTIFACT_DIR ?? '../test-results/search-sidebar/cde-search',
)
let fixture
test.skip(!fixturePath, 'requires isolated prepare_cde_ui fixture')
test.beforeAll(async () => {
  // Existing guarded CDE fixtures provide real sessions and designation identities.
  if (fixturePath) fixture = JSON.parse(await readFile(fixturePath, 'utf8'))
  await mkdir(output, { recursive: true })
})
async function session(browser, viewport = { width: 1440, height: 1000 }, dark = false) {
  // Read-only users search through the actual FastAPI privacy checks.
  const context = await browser.newContext({ viewport, colorScheme: dark ? 'dark' : 'light' })
  await context.addCookies([
    {
      name: 'marketplace_session',
      value: fixture.sessions.reader,
      domain: '127.0.0.1',
      path: '/',
      httpOnly: true,
      sameSite: 'Lax',
    },
  ])
  const page = await context.newPage()
  await page.addInitScript(
    (theme) => localStorage.setItem('marketplace-appearance', theme),
    dark ? 'dark' : 'light',
  )
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  return { context, page, errors }
}
async function shot(page, name) {
  // Screenshots retain the real rendered page, including responsive search filters and result rows.
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.screenshot({ path: path.join(output, name), fullPage: true })
}
test('CDE previews, scoped results, filters and detail navigation', async ({ browser }) => {
  const { context, page, errors } = await session(browser)
  try {
    await page.goto('/#search?q=Policy')
    await expect(
      page.getByRole('heading', { name: 'Critical data elements (1)', exact: true }),
    ).toBeVisible()
    await expect(page.getByText('Enterprise CDE', { exact: true })).toBeVisible()
    await shot(page, 'search-all-desktop.png')
    await page.getByRole('combobox', { name: 'Search scope', exact: true }).click()
    await page.getByRole('option', { name: 'Critical data elements', exact: true }).click()
    await expect(page).toHaveURL(/type=critical-data-elements/)
    await expect(page.locator('.universal-result-title')).toHaveCount(1)
    await shot(page, 'search-cdes-desktop.png')
    await page.getByRole('link', { name: 'Policy Number', exact: true }).click()
    await expect(page).toHaveURL(new RegExp(`critical-data-elements/${fixture.cdes[0]}$`))
    await expect(page.getByRole('heading', { name: 'Business Term definition' })).toBeVisible()
    await page.goto('/#search?q=reporting&type=critical-data-elements')
    await expect(page.locator('.universal-result-title')).toHaveCount(13)
    // Lifecycle filters retain the exact uppercase API vocabulary while using readable labels.
    await page.getByLabel('Approved', { exact: false }).check()
    await expect(page.locator('.universal-result-title')).toHaveCount(5)
    await shot(page, 'search-cdes-filtered.png')
    expect(errors).toEqual([])
  } finally {
    await context.close()
  }
})
test('CDE scope from Discover opens the shared results page', async ({ browser }) => {
  const { context, page, errors } = await session(browser)
  try {
    await page.goto('/#discover')
    await page.getByRole('button', { name: 'Critical data elements', exact: true }).click()
    const input = page.locator('#marketplace-search')
    await input.fill('Policy')
    await input.press('Enter')
    await expect(page).toHaveURL(/type=critical-data-elements/)
    await expect(page.locator('.universal-result-title')).toHaveCount(1)
    expect(errors).toEqual([])
  } finally {
    await context.close()
  }
})
test('CDE results remain readable on tablet, mobile and in dark mode', async ({ browser }) => {
  for (const [name, viewport, dark] of [
    ['tablet', { width: 820, height: 1180 }, false],
    ['mobile', { width: 390, height: 844 }, false],
    ['dark', { width: 1440, height: 1000 }, true],
  ]) {
    const { context, page, errors } = await session(browser, viewport, dark)
    try {
      await page.goto('/#search?q=Policy&type=critical-data-elements')
      await expect(page.locator('.universal-result-title')).toHaveCount(1)
      await expect(page.locator('#navigation-search-scope')).toBeInViewport({
        ratio: 1,
      })
      await shot(page, `search-cdes-${name}.png`)
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      ).toBe(true)
      expect(errors).toEqual([])
    } finally {
      await context.close()
    }
  }
})

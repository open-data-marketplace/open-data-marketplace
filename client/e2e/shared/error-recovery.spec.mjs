import { mkdir, readFile, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'
import { buttonContrasts } from '../fixtures/button-contrast.mjs'

// These scenarios use authenticated, synthetic catalogue records and never submit entity mutations.
const fixture = process.env.ERROR_RECOVERY_FIXTURE
  ? JSON.parse(await readFile(process.env.ERROR_RECOVERY_FIXTURE, 'utf8'))
  : null
const before = process.env.ERROR_RECOVERY_BASELINE === '1'
const output = process.env.E2E_ARTIFACT_DIR ?? 'test-results/error-recovery'
test.skip(
  !fixture,
  'Requires the existing isolated MySQL access fixture; never use production data.',
)
let session
async function login(page) {
  // Reuse the real login flow and cookies without weakening authorization or exhausting login limits.
  if (session) await page.context().addCookies(session.cookies)
  await page.goto('/#discover')
  if (!session) {
    await page.getByRole('button', { name: 'Sign in / Register', exact: true }).click()
    await page.locator('#username').fill(fixture.username)
    await page.locator('#password').fill('Fixture-Password9!')
    await page.getByRole('button', { name: 'Sign in', exact: true }).click()
    await expect(page.locator('.profile-menu summary')).toBeVisible()
    session = await page.context().storageState()
  }
}
async function capture(page, name, region) {
  // Fresh before/after files are separate from all historical audit screenshots.
  await mkdir(output, { recursive: true })
  const geometry = await page.evaluate(() => ({
    viewport: { width: innerWidth, height: innerHeight },
    document: document.documentElement.scrollWidth,
  }))
  expect(geometry.document).toBeLessThanOrEqual(geometry.viewport.width + 1)
  await (region ?? page).screenshot({ path: path.join(output, `${name}.png`) })
  await writeFile(path.join(output, `${name}.json`), JSON.stringify(geometry, null, 2))
}
async function readable(page, button, name, measurements) {
  // Reuse the existing alpha-compositing contrast probe on the actual error ancestor, not a specimen.
  for (const state of ['default', 'hover', 'focus']) {
    if (state === 'hover') await button.hover()
    if (state === 'focus') {
      await page.mouse.move(0, 0)
      await page.keyboard.press('Tab')
      await button.focus()
    }
    const value = (await buttonContrasts(page)).filter((item) => item.label === 'Retry')
    expect(value.length).toBeGreaterThan(0)
    expect(value.filter((item) => item.ratio < 4.5)).toEqual([])
    if (state === 'focus')
      expect(await button.evaluate((element) => getComputedStyle(element).outlineStyle)).not.toBe(
        'none',
      )
    measurements.push({ name, state, controls: value })
    if (state !== 'default') await capture(page, `${name}-${state}`, button)
  }
}
const sizes = [
  [1440, 900, 'light'],
  [1920, 1080, 'light'],
  [2560, 1440, 'light'],
  [1440, 900, 'dark'],
  [768, 1024, 'light'],
  [390, 844, 'light'],
]
for (const [width, height, theme] of sizes.filter(
  ([, , theme], index) => !before || (theme === 'light' && index < 3),
)) {
  test(`actual Product error and owner recovery ${width} ${theme}`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    const runtime = [],
      measurements = [],
      queries = []
    page.on('pageerror', (error) => runtime.push(error.message))
    await login(page)
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    let failProducts = true,
      releaseProducts
    await page.route('**/api/data-products/discovery?**', async (route) => {
      if (failProducts)
        return route.fulfill({ status: 503, json: { detail: 'Isolated Product read failure' } })
      await new Promise((resolve) => {
        releaseProducts = resolve
      })
      await route.continue()
    })
    await page.goto('/#products')
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    await expect(
      page.getByRole('alert').filter({ hasText: 'Data products could not be loaded' }),
    ).toBeVisible()
    const suffix = `${width}-${theme}`
    await capture(page, `product-failure-${suffix}`)
    await readable(
      page,
      page.getByRole('button', { name: 'Retry', exact: true }),
      `product-retry-${suffix}`,
      measurements,
    )
    if (!before) {
      failProducts = false
      await page.getByRole('button', { name: 'Retry', exact: true }).click()
      await expect(
        page.getByRole('status').filter({ hasText: 'Loading data products' }),
      ).toBeVisible()
      await capture(page, `product-retrying-${suffix}`)
      await expect.poll(() => typeof releaseProducts).toBe('function')
      releaseProducts()
      await expect(page.locator('.data-product-detail-link').first()).toBeVisible()
      await capture(page, `product-recovered-${suffix}`)
    }
    await page.goto(`/#assets/${fixture.asset}/edit`)
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    let failure = 'server',
      release
    await page.route('**/api/users/search?**', async (route) => {
      const url = new URL(route.request().url())
      if (url.searchParams.get('search') !== 'Access') return route.continue()
      queries.push(url.search)
      if (failure === 'server')
        return route.fulfill({ status: 503, json: { detail: 'Isolated directory failure' } })
      if (failure === 'network') return route.abort('failed')
      await new Promise((resolve) => {
        release = resolve
      })
      await route.continue()
    })
    await expect(page.locator('#asset-definition')).toBeVisible()
    const clearOwner = page.getByRole('button', { name: /Remove .* selection/ })
    if (await clearOwner.count()) await clearOwner.click()
    const input = page.getByRole('combobox', { name: 'Data asset owner', exact: true })
    await input.fill('Access')
    await expect(
      page.getByRole('alert').filter({ hasText: "Users couldn't be loaded" }),
    ).toBeVisible()
    await capture(page, `owner-failure-${suffix}`)
    if (!before) {
      const retry = page.locator('.person-select .retry-notice button')
      await readable(page, retry, `owner-retry-${suffix}`, measurements)
      failure = 'network'
      await retry.click()
      await expect(
        page.getByRole('alert').filter({ hasText: "Users couldn't be loaded" }),
      ).toBeVisible()
      await expect(input).toHaveValue('Access')
      failure = 'recover'
      await retry.focus()
      await page.keyboard.press('Enter')
      await expect(retry).toBeDisabled()
      await capture(page, `owner-retrying-${suffix}`)
      await expect.poll(() => typeof release).toBe('function')
      release()
      await expect(page.locator('.person-select [role=option]').first()).toBeVisible()
      await expect(input).toHaveValue('Access')
      await expect(input).toBeFocused()
      expect(queries).toHaveLength(3)
      expect(new Set(queries).size).toBe(1)
      const optionIds = await page
        .locator('.person-select [role=option]')
        .evaluateAll((elements) => elements.map((element) => element.id))
      expect(new Set(optionIds).size).toBe(optionIds.length)
      await capture(page, `owner-recovered-${suffix}`)
    } else expect(queries).toHaveLength(1)
    expect(runtime).toEqual([])
    await writeFile(
      path.join(output, `verification-${suffix}.json`),
      JSON.stringify(
        {
          measurements,
          queries,
          runtime,
          expectedFailures: 'Controlled HTTP503 and request.abort in this isolated browser only',
        },
        null,
        2,
      ),
    )
  })
}

if (!before) {
  test('comparable remote owner, relationship and Asset finder recovery', async ({ page }) => {
    // Read failures are injected only in this browser; successful retries reach the isolated real API.
    await page.setViewportSize({ width: 1920, height: 1080 })
    await login(page)
    const cases = [
      {
        name: 'remote-owner',
        route: '/#critical-data-elements',
        open: async () => {
          await page.getByRole('button', { name: /Designate CDE/ }).click()
          await page.locator('#cde-owner').click()
        },
        input: '#cde-owner-search',
        endpoint: '**/api/users/search?**',
        parameter: 'search',
        query: 'Access',
      },
      {
        name: 'relationship',
        route: `/#business-terms/${fixture.term}`,
        open: async () => {
          await page.getByRole('button', { name: 'Add relationship', exact: true }).first().click()
        },
        input: '#relationship-target-search',
        endpoint: '**/api/business-terms?**',
        parameter: 'q',
        query: 'Public',
      },
      {
        name: 'asset-finder',
        route: `/#products/${fixture.product}/edit`,
        open: async () => {
          await page.locator('#data-product-editor-tab-assets').click()
        },
        input: '.asset-manager input[type=search]',
        endpoint: `**/api/data-products/${fixture.product}/available-assets?**`,
        parameter: 'search',
        query: 'Public',
      },
    ]
    for (const item of cases) {
      await page.goto(item.route)
      await item.open()
      let failed = true,
        release
      const queries = []
      await page.route(item.endpoint, async (route) => {
        const url = new URL(route.request().url())
        if (url.searchParams.get(item.parameter) !== item.query) return route.continue()
        queries.push(url.search)
        if (failed)
          return route.fulfill({ status: 503, json: { detail: 'Isolated lookup failure' } })
        await new Promise((resolve) => {
          release = resolve
        })
        await route.continue()
      })
      const input = page.locator(item.input)
      await input.fill(item.query)
      const retry = page.locator('.retry-notice button').filter({ hasText: 'Retry' })
      await expect(retry).toBeVisible()
      await capture(page, `${item.name}-failure-1920`)
      failed = false
      await retry.click()
      await expect(retry).toBeDisabled()
      await capture(page, `${item.name}-retrying-1920`)
      await expect.poll(() => typeof release).toBe('function')
      release()
      await expect(page.locator('.retry-notice')).toHaveCount(0)
      await expect(input).toHaveValue(item.query)
      expect(queries).toHaveLength(2)
      expect(new Set(queries).size).toBe(1)
      await capture(page, `${item.name}-recovered-1920`)
      await page.unroute(item.endpoint)
    }
  })
}

import { mkdir, readFile, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'

// Reuse the existing isolated account mechanism; leaf captures never require production writes.
const fixture = process.env.SEARCH_STATE_FIXTURE ?? process.env.ACCESS_MODE_FIXTURE
const records = fixture ? JSON.parse(await readFile(fixture, 'utf8')) : null
const output = process.env.E2E_ARTIFACT_DIR ?? 'test-results/welcome-leaf'
let signedInState
const phase = process.env.LEAF_CAPTURE_PHASE ?? 'after'
test.skip(
  !records,
  'Use an existing isolated MySQL account fixture for welcome-page visual verification.',
)
for (const viewport of [
  { width: 1440, height: 900 },
  { width: 768, height: 1024 },
  { width: 390, height: 844 },
  { width: 1440, height: 900, theme: 'dark' },
]) {
  test(`welcome leaf proportions and surrounding layout ${viewport.width}${viewport.theme ? ` ${viewport.theme}` : ''}`, async ({
    page,
  }) => {
    // The illustration remains decorative, stable and contained at each supported viewport.
    const suffix = `${viewport.width}${viewport.theme ? `-${viewport.theme}` : ''}`
    const errors = [],
      failures = []
    page.on('pageerror', (error) => errors.push(error.message))
    page.on('response', (response) => {
      if (response.url().includes('/api/') && response.status() >= 400)
        failures.push(`${response.status()} ${response.url()}`)
    })
    await page.setViewportSize({ width: viewport.width, height: viewport.height })
    await page.emulateMedia({ colorScheme: viewport.theme ?? 'light' })
    if (signedInState) await page.context().addCookies(signedInState.cookies)
    await page.goto('/#discover')
    if (!signedInState) {
      await page.getByRole('button', { name: 'Sign in / Register', exact: true }).click()
      await page.locator('#username').fill(records.username)
      await page.locator('#password').fill('Fixture-Password9!')
      await page.getByRole('button', { name: 'Sign in', exact: true }).click()
      await expect(page.locator('.profile-menu summary')).toBeVisible()
      signedInState = await page.context().storageState()
    }
    await page.waitForLoadState('networkidle')
    const feature = page.locator('.marketplace-feature')
    await expect(feature).toBeVisible()
    await page.evaluate(() => document.fonts.ready)
    const geometry = await page.evaluate(() => {
      const measure = (selector) => {
        const node = document.querySelector(selector),
          r = node.getBoundingClientRect()
        return { x: r.x + scrollX, y: r.y + scrollY, width: r.width, height: r.height }
      }
      return Object.fromEntries(
        [
          '.global-header',
          '.hero-marketplace',
          '.marketplace-feature',
          '.marketplace-feature__content',
          '.marketplace-feature__visual',
          '.value-strip',
          '.start-exploring',
        ]
          .filter((selector) => document.querySelector(selector))
          .map((selector) => [selector, measure(selector)]),
      )
    })
    await mkdir(output, { recursive: true })
    await page.screenshot({
      path: path.join(output, `${phase}-page-${suffix}.png`),
      fullPage: true,
    })
    await feature.screenshot({ path: path.join(output, `${phase}-feature-${suffix}.png`) })
    await writeFile(
      path.join(output, `${phase}-geometry-${suffix}.json`),
      JSON.stringify(geometry, null, 2),
    )
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
    ).toBeLessThanOrEqual(1)
    if (phase !== 'before') {
      const art = page.locator('.marketplace-feature__leaf')
      await expect(art).toHaveAttribute('preserveAspectRatio', 'xMidYMid meet')
      await expect(art).toHaveAttribute('aria-hidden', 'true')
      // A wide/shallow or tall card must not stretch the traced Bézier silhouette.
      const imageReady = await art.locator('image').evaluate(async (node) => {
        const img = new Image()
        img.src = node.getAttribute('href')
        await img.decode()
        return img.naturalWidth > 0
      })
      expect(imageReady).toBe(true)
    }
    expect(errors).toEqual([])
    expect(failures).toEqual([])
  })
}

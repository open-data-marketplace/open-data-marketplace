import { mkdir, readFile } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import brandingDefaults from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

const recorded = JSON.parse(
  await readFile(new URL('../fixtures/page-header-responses.json', import.meta.url), 'utf8'),
)
const productBase = recorded['GET /api/data-products/1'].body
const directory = process.env.E2E_ARTIFACT_DIR ?? '/tmp/marketplace-public-publication-guidance'

async function publicCatalogue(page) {
  // Replay a representative public Product at each affected route without accessing private declarations.
  const state = { publicationRequests: 0 }
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname.replace('/api/public/', '/api/')
    if (path === '/api/config/public')
      return route.fulfill({
        json: { access_mode: 'public', authentication_enabled: true, registration_enabled: true },
      })
    if (path === '/api/branding/public')
      return route.fulfill({ json: { ...brandingDefaults, revision: 1 } })
    if (path === '/api/auth/session') return route.fulfill({ json: null })
    if (path.endsWith('/publication-detail')) {
      state.publicationRequests++
      return route.fulfill({ status: 401, json: { detail: 'Sign in required' } })
    }
    const match = path.match(/^\/api\/data-products\/(1|22|24)$/)
    if (match) return route.fulfill({ json: { ...productBase, id: Number(match[1]) } })
    if (/\/data-products\/\d+\/assets$/.test(path))
      return route.fulfill({ json: { items: [], total: 0, offset: 0, limit: 100 } })
    const quality = path.match(/\/data-quality\/products\/(\d+)\/assessment$/)
    if (quality)
      return route.fulfill({
        json: {
          product_id: Number(quality[1]),
          score: null,
          rag_status: 'unknown',
          coverage: '0.00',
          asset_coverage: '0.00',
          total_assets: 0,
          assets_with_valid_assessments: 0,
          assets_without_assessments: 0,
          assets_with_unknown_assessments: 0,
          total_checks: 0,
          passed_checks: 0,
          warned_checks: 0,
          failed_checks: 0,
          error_checks: 0,
          missing_checks: 0,
          assessed_at: null,
          assets: [],
          contributing_assets: [],
          unknown_assets: [],
        },
      })
    if (path === '/api/classifications/effective/batch')
      return route.fulfill({
        json: route
          .request()
          .postDataJSON()
          .targets.map((target) => ({
            ...target,
            direct_classification: null,
            direct_assignment_id: null,
            effective_classification: { code: 'UNCLASSIFIED', rank: null },
            is_inherited: false,
            inherited_from: [],
          })),
      })
    if (path === '/api/comments')
      return route.fulfill({ json: { items: [], total: 0, offset: 0, limit: 20 } })
    if (path.startsWith('/api/tags/entities/'))
      return route.fulfill({ json: { items: [], total: 0, offset: 0, limit: 100 } })
    const response = recorded[`GET ${path}`]
    return response
      ? route.fulfill({ status: response.status, json: response.body })
      : route.fulfill({ json: [] })
  })
  return state
}

for (const productId of [1, 22, 24]) {
  for (const width of [1440, 1920, 2560, 390]) {
    for (const theme of ['light', 'dark']) {
      test(`one contextual publication sign-in on Product ${productId}, ${width} ${theme}`, async ({
        page,
      }) => {
        await page.setViewportSize({ width, height: 900 })
        await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' })
        await page.addInitScript(
          (value) => localStorage.setItem('marketplace-appearance', value),
          theme,
        )
        const state = await publicCatalogue(page)
        const problems = []
        page.on('pageerror', (error) => problems.push(error.message))
        page.on('console', (message) => {
          if (message.type() === 'warning' && message.text().includes('[Vue warn]'))
            problems.push(message.text())
        })
        await page.goto(`/#products/${productId}`)
        const hero = page.locator('.entity-hero--bleed')
        await expect(hero.locator('.data-product-publication-badges')).toBeVisible()
        await expect(
          page.locator('.description-product-card .data-product-introduction__definition'),
        ).toHaveText(productBase.definition)
        await expect(page.locator('.data-product-introduction__definition')).toHaveCount(1)
        await expect(hero.locator('.data-product-introduction__definition')).toHaveCount(0)
        await expect(page.locator('.product-release-strip')).toHaveCount(0)
        await expect(page.locator('.publication-card')).toHaveCount(0)
        const guidance = page.locator('.publication-signin-note')
        await expect(guidance).toHaveCount(1)
        await expect(guidance).toContainText(
          'to view publication details and immutable declarations.',
        )
        await expect(
          page.getByText('to view publication details and immutable declarations.', {
            exact: false,
          }),
        ).toHaveCount(1)
        await expect(guidance.getByRole('alert')).toHaveCount(0)
        await expect(
          page.locator('.data-product-tabs').locator('..').getByRole('alert'),
        ).toHaveCount(0)
        await expect(
          page.getByText('No managed release has been published.', { exact: false }),
        ).toHaveCount(0)
        expect(state.publicationRequests).toBe(0)
        // Expected anonymous access has a keyboard-operable action, using the established sign-in flow.
        const signIn = guidance.getByRole('button', { name: 'Sign in', exact: true })
        await signIn.focus()
        await signIn.press('Enter')
        const dialog = page.getByRole('dialog', { name: 'Sign in to contribute' })
        await expect(dialog).toBeVisible()
        await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
        await expect(dialog).not.toBeVisible()
        await expect(signIn).toBeFocused()
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
          true,
        )
        await mkdir(directory, { recursive: true })
        await page.screenshot({
          path: `${directory}/product-${productId}-${width}-${theme}.png`,
          fullPage: true,
          animations: 'disabled',
        })
        expect(problems).toEqual([])
      })
    }
  }
}

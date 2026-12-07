import { test, expect } from '../fixtures/browser.mjs'
import { businessTermsResponse } from '../fixtures/collection-members.mjs'

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [1920, 1080, 'light'],
  [768, 1024, 'dark'],
  [390, 844, 'dark'],
]) {
  test(`anonymous AI Mapper access at ${width}px in ${theme}`, async ({ page }, testInfo) => {
    // Anonymous catalogue fixtures prove that hiding a tab also protects its deep link.
    const calls = []
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.route('**/api/**', (route) => {
      const url = new URL(route.request().url())
      calls.push(url.pathname)
      const path = url.pathname.replace('/api/public', '').replace('/api', '')
      let body = []
      if (path === '/config/public')
        body = { access_mode: 'public', authentication_enabled: true, registration_enabled: true }
      else if (path === '/auth/session') body = null
      else if (path === '/glossaries/60')
        body = {
          id: 60,
          name: 'Customer collection',
          description: 'Shared customer concepts',
          status: 'public',
          domain_id: 1,
          glossary_owner_id: 7,
          is_collection: true,
        }
      else if (path.includes('/members') || path === '/business-terms')
        body = businessTermsResponse(url, [])
      return route.fulfill({ json: body })
    })
    await page.setViewportSize({ width, height })
    await page.emulateMedia({ colorScheme: theme })
    await page.goto('/#business-layer/collections/60')
    await expect(page.getByRole('tab', { name: 'Objects & attributes', exact: true })).toBeVisible()
    await expect(page.getByRole('tab', { name: /AI mapper/i })).toHaveCount(0)
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    await page.screenshot({ path: testInfo.outputPath('collection.png'), fullPage: true })
    for (const route of [
      'business-layer/collections/60/ai-mapper?analysis=7',
      'glossary/60/ai-mapper',
    ]) {
      await page.goto(`/#${route}`)
      await expect(
        page.getByRole('heading', { name: 'Sign in to continue', exact: true }),
      ).toBeVisible()
      await expect(page.locator('#glossary-ai-mapper-panel')).toHaveCount(0)
      await page.screenshot({
        path: testInfo.outputPath(
          route.startsWith('business-layer') ? 'blocked-collection.png' : 'blocked-glossary.png',
        ),
        fullPage: true,
      })
    }
    expect(calls.some((path) => path.includes('ai-mapping-analyses'))).toBe(false)
    expect(errors).toEqual([])
  })
}

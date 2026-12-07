import { test, expect } from '../fixtures/browser.mjs'

test('empty maturity indicators keep their message and description inside the card', async ({
  page,
}, testInfo) => {
  // Isolate empty populations without changing the development catalogue.
  const items = [
    { key: 'product_reuse', numerator: 0, denominator: 0, percentage: null },
    { key: 'cde_coverage', numerator: 0, denominator: 3, percentage: '0.0' },
    { key: 'missing_business_value', numerator: 0, denominator: 2, percentage: '0.0' },
  ]
  const qualitySummary = {
    total_assets: 0,
    monitored_assets: 0,
    assessed_assets: 0,
    unassessed_assets: 0,
    total_active_checks: 0,
    green_assets: 0,
    amber_assets: 0,
    red_assets: 0,
    unknown_assets: 0,
    average_score: null,
    average_coverage: null,
  }
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    let json
    if (path === '/api/config/public')
      json = { access_mode: 'private', authentication_enabled: true, registration_enabled: false }
    else if (path === '/api/auth/session')
      json = {
        id: 7,
        username: 'maturity-reader',
        role: 'admin',
        is_disabled: false,
        roles_and_responsibilities: [],
      }
    else if (path === '/api/domains/17')
      json = { id: 17, name: 'International', description: 'International business data.' }
    else if (path === '/api/domains/17/maturity-summary') json = { items }
    else if (path.includes('/maturity/') && path.endsWith('/records'))
      json = { items: [], total: 0, offset: 0, limit: 10 }
    else if (path === '/api/domains/17/stewards') json = { domain_owner: null, assignments: [] }
    else if (path === '/api/data-products/discovery') json = { items: [], total: 0 }
    else if (path === '/api/authorization/capabilities') json = { read: true, create: false }
    else if (path === '/api/data-quality/overview')
      json = { items: [], total: 0, offset: 0, limit: 10, summary: qualitySummary }
    else if (path === '/api/data-quality/domains/overview')
      json = { items: [], total: 0, offset: 0, limit: 10 }
    else if (path === '/api/data-quality/trend') json = { points: [] }
    else if (
      path === '/api/domains' ||
      path === '/api/glossaries' ||
      path === '/api/marketplace/activities/recent'
    )
      json = []
    else return route.fulfill({ status: 503, json: { detail: 'Outside this layout fixture.' } })
    return route.fulfill({ json })
  })
  await page.goto('/#domains/17')
  await page.getByRole('tab', { name: 'Data quality', exact: true }).click()
  // A paused contribution group leaves the Domain's evidence view accessible.
  const quality = page.getByRole('tabpanel', { name: 'Data quality' })
  await expect(quality.getByRole('heading', { name: 'Data quality · International' })).toBeVisible()
  await expect(quality.locator('.domain-quality-metrics')).toHaveAttribute('aria-busy', 'false')
  await quality.screenshot({ path: testInfo.outputPath('domain-quality-contributions-off.png') })
  const card = page.getByRole('complementary', { name: 'Data management maturity', exact: true })
  const metrics = card.locator('.domain-maturity-metric')
  await expect(metrics).toHaveCount(3)

  // Check real text bounds, not only the card's overall scroll width.
  for (const width of [320, 390, 768, 1440, 1920]) {
    await page.setViewportSize({ width, height: 1000 })
    for (const theme of ['light', 'dark']) {
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      const empty = metrics.first()
      await expect(empty).toContainText('Not applicable — no eligible entities')
      await expect(empty.locator('[role="progressbar"]')).toHaveCount(0)
      const bounds = await empty.evaluate((element) => {
        const value = element.querySelector('.domain-maturity-metric__value')
        const description = element.querySelector('small')
        const card = element.closest('.domain-maturity-card').getBoundingClientRect()
        const message = value.getBoundingClientRect()
        const text = description.getBoundingClientRect()
        const range = document.createRange()
        range.selectNodeContents(description)
        const content = range.getBoundingClientRect()
        return {
          stacked: text.top >= message.bottom,
          aligned: Math.abs(text.left - message.left) < 1,
          contained: content.left >= card.left && content.right <= card.right,
        }
      })
      expect(bounds).toEqual({ stacked: true, aligned: true, contained: true })
      await expect(metrics.nth(1).getByRole('progressbar')).toHaveAttribute('aria-valuenow', '0')
      await card.screenshot({ path: testInfo.outputPath(`maturity-${width}-${theme}.png`) })
    }
  }
  // Empty indicators still expose their drilldown through keyboard activation.
  await metrics.first().hover()
  await metrics.first().focus()
  await expect(metrics.first()).toBeFocused()
  await metrics.first().press('Enter')
  await expect(page.getByRole('dialog')).toContainText('No records match this indicator.')
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
})

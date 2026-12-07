import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'
import { dataProductPage } from '../fixtures/data-products.mjs'

for (const theme of ['light', 'dark']) {
  for (const width of [390, 768, 1440]) {
    test(`catalogue and domain search have subtle focus at ${width}px in ${theme} mode`, async ({
      page,
    }) => {
      // Empty catalogue fixtures exercise real controls without changing application data.
      await page.route('**/api/**', (route) => {
        const url = new URL(route.request().url())
        // The Use Case portfolio renders KPI counters even when its result page is empty.
        if (url.pathname === '/api/use-cases/overview')
          return route.fulfill({
            json: {
              items: [],
              total: 0,
              offset: 0,
              limit: 20,
              summary: {
                total_use_cases: 0,
                critical_use_cases: 0,
                critical_with_dq_risks: 0,
                expected_annual_value: {
                  amount: null,
                  currency: null,
                  complete: false,
                  eligible_benefits: 0,
                  excluded_benefits: 0,
                  use_cases_without_eligible_value: 0,
                  reason: 'No annual value has been registered.',
                },
              },
            },
          })
        return route.fulfill({
          json:
            url.pathname === '/api/auth/session'
              ? {
                  id: 7,
                  username: 'alex',
                  firstname: 'Alex',
                  lastname: 'Example',
                  email: 'alex@example.test',
                  role: 'guest',
                  roles_and_responsibilities: [],
                }
              : url.pathname === '/api/data-products/discovery'
                ? dataProductPage([], url)
                : [
                      '/api/use-cases',
                      '/api/assets',
                      '/api/asset-types',
                      '/api/tags',
                      '/api/critical-data-elements',
                    ].includes(url.pathname)
                  ? { items: [], total: 0 }
                  : [],
        })
      })
      await privateAccessMode(page)
      await page.setViewportSize({ width, height: 900 })
      await page.addInitScript(
        (appearance) => localStorage.setItem('marketplace-appearance', appearance),
        theme,
      )
      for (const [route, searchLabel] of [
        ['products', 'Search data products'],
        ['use-cases', 'Search use cases'],
        ['assets', 'Search data assets'],
        ['glossary', 'Search glossaries'],
        ['business-terms', 'Search business terms'],
      ]) {
        await page.goto(`/#${route}`)
        // Open the collapsed Business Term filters so Tab moves within the page at narrow widths.
        if ((route === 'glossary' && width < 768) || (route === 'business-terms' && width <= 900))
          await page.getByRole('button', { name: 'Filters', exact: true }).click()
        const search = page.getByRole('searchbox', { name: searchLabel })
        const field = page.locator(
          route === 'glossary'
            ? '.glossary-filter-search'
            : route === 'business-terms'
              ? '.business-terms-filter-search'
              : route === 'assets'
                ? '.assets-browse__filters .domain-search'
                : '.marketplace-filter-bar .domain-search',
        )
        await search.click()
        await expect(search).toBeFocused()
        await expect(field).toHaveCSS('border-bottom-width', '1px')
        await expect(field).toHaveCSS(
          'outline-style',
          ['business-terms', 'assets', 'glossary'].includes(route) ? 'solid' : 'none',
        )
        await expect(field).toHaveCSS('box-shadow', 'none')
        const focusedBorder = await field.evaluate((el) => getComputedStyle(el).borderColor)
        await search.press('Tab')
        await expect(field).not.toHaveCSS('border-color', focusedBorder)
        await page.keyboard.press('Shift+Tab')
        await expect(search).toBeFocused()
        await expect(field).toHaveCSS('border-color', focusedBorder)

        if (['assets', 'glossary', 'business-terms'].includes(route)) continue

        // Opening Domain focuses its search automatically; Escape restores the trigger.
        const domain = page.getByRole('button', { name: /^Domain:/ })
        await domain.click()
        const domainSearch = page.getByRole('searchbox', { name: 'Search domains...' })
        const domainField = page.locator('.filter-dropdown__panel .domain-search')
        await expect(domainSearch).toBeFocused()
        await expect(domainField).toHaveCSS('border-bottom-width', '1px')
        await expect(domainField).toHaveCSS('outline-style', 'none')
        await expect(domainField).toHaveCSS('box-shadow', 'none')
        await domainSearch.fill('No matching domain')
        await expect(page.getByText('No domains found')).toBeVisible()
        await domainSearch.press('Escape')
        await expect(domain).toBeFocused()
        await expect(page.getByRole('dialog', { name: 'Filter by domain' })).toHaveCount(0)
      }
    })
  }
}

import { privateAccessMode } from '../fixtures/browser.mjs'
import { test, expect } from '@playwright/test'

async function prepareSearch(page) {
  // Empty results keep this navigation regression independent of catalogue records.
  const searches = []
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    if (url.pathname === '/api/auth/session')
      return route.fulfill({
        json: {
          id: 7,
          username: 'alex',
          firstname: 'Alex',
          lastname: 'Example',
          email: 'alex@example.test',
          role: 'guest',
          roles_and_responsibilities: [],
        },
      })
    if (url.pathname === '/api/search') {
      searches.push(url)
      return route.fulfill({
        json: {
          query: url.searchParams.get('q'),
          total: 0,
          results: [],
          counts: {
            data_assets: 0,
            data_products: 0,
            business_terms: 0,
            domains: 0,
            use_cases: 0,
            glossaries: 0,
            users: 0,
          },
          facets: { domains: [], source_systems: [], owners: [], statuses: [] },
        },
      })
    }
    return route.fulfill({ json: [] })
  })
  await privateAccessMode(page)
  return searches
}

for (const theme of ['light', 'dark']) {
  test(`search input text fits its icon and field in ${theme}`, async ({ page }, testInfo) => {
    // Search hints fit completely; long entered queries scroll within the input without losing their value.
    await prepareSearch(page)
    await page.addInitScript((mode) => localStorage.setItem('marketplace-appearance', mode), theme)
    for (const width of [320, 390, 768, 1024, 1440, 1920]) {
      await page.setViewportSize({ width, height: 1000 })
      await page.goto('/#search')
      const input = page.getByRole('combobox', { name: 'Search the Marketplace', exact: true })
      await expect(input).toHaveAttribute('placeholder', 'Search data')
      await input.fill('')
      await input.blur()
      const dimensions = await input.evaluate((element) => {
        const style = getComputedStyle(element)
        const box = element.getBoundingClientRect()
        const icon = element.parentElement.querySelector('.icon').getBoundingClientRect()
        const context = document.createElement('canvas').getContext('2d')
        context.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`
        return {
          availableWidth:
            element.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight),
          hintWidth: context.measureText(element.placeholder).width,
          availableHeight:
            element.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom),
          lineHeight: parseFloat(style.lineHeight),
          textStart: box.left + parseFloat(style.paddingLeft),
          iconEnd: icon.right,
        }
      })
      expect(dimensions.availableWidth).toBeGreaterThanOrEqual(dimensions.hintWidth)
      expect(dimensions.availableHeight).toBeGreaterThanOrEqual(dimensions.lineHeight)
      expect(dimensions.textStart).toBeGreaterThan(dimensions.iconEnd)
      await page
        .locator('.search-results-hero__search')
        .screenshot({ path: testInfo.outputPath(`hint-${width}.png`) })
      const query = 'Policyholder relationships, products and data quality'
      await input.fill(query)
      await input.press('End')
      await input.press('Escape')
      await expect(input).toHaveValue(query)
      await page
        .locator('.search-results-hero__search')
        .screenshot({ path: testInfo.outputPath(`query-${width}.png`) })
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
    }
  })
}

test('initial search uses sidebar content filters without duplicate category navigation', async ({
  page,
}, testInfo) => {
  // Content filtering stays available before searching and survives submission and reload.
  const searches = await prepareSearch(page)
  for (const width of [1440, 390]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height: 900 })
      await page.goto('/#search')
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
      await expect(page.getByRole('heading', { name: 'Search the Marketplace' })).toBeVisible()
      await expect(page.locator('.search-content-tabs')).toHaveCount(0)
      // Search artwork and its gradient belong to the full hero; the content cap adds no dividing line.
      const hero = page.locator('.entity-hero--bleed')
      await expect(hero).toHaveAttribute('data-hero-variant', 'graphical')
      await expect(hero).toHaveAttribute('data-hero-artwork', 'calm')
      await expect(page.locator('.marketplace-page-frame__hero')).toHaveCSS(
        'border-bottom-width',
        '0px',
      )
      expect(await hero.evaluate((element) => getComputedStyle(element).backgroundImage)).toContain(
        'hero-search-calm.svg',
      )
      expect(await hero.evaluate((element) => getComputedStyle(element).backgroundImage)).toContain(
        'linear-gradient',
      )
      const contentType = page.getByRole('checkbox', { name: /^Data products/ })
      const disclosure = page.locator('.marketplace-filter-panel__trigger')
      if (width <= 900) {
        await expect(disclosure).toBeVisible()
        if ((await disclosure.getAttribute('aria-expanded')) === 'false') await disclosure.click()
      }
      await expect(contentType).toBeVisible()
      await page.screenshot({ path: testInfo.outputPath(`initial-search-${width}-${theme}.png`) })
      await contentType.check()
      const search = page.getByRole('combobox', {
        name: 'Search the Marketplace',
        exact: true,
      })
      await search.fill('customer')
      await search.press('Enter')
      await expect(page).toHaveURL(/content_types=data_product/)
      await expect
        .poll(() =>
          searches.some((url) => url.searchParams.get('content_types') === 'data_product'),
        )
        .toBe(true)
      await page.reload()
      if (width <= 900) {
        await expect(disclosure).toBeVisible()
        if ((await disclosure.getAttribute('aria-expanded')) === 'false') await disclosure.click()
      }
      await expect(contentType).toBeChecked()
    }
  }
})

test('Enter preserves the discovery scope in the results URL and API query', async ({ page }) => {
  const searches = await prepareSearch(page)
  await page.goto('/#discover')
  await page.locator('#search-scope').click()
  await page.getByRole('option', { name: 'Data products', exact: true }).click()
  await page.locator('#marketplace-search').fill('Risk & Finance')
  await page.locator('#marketplace-search').press('Enter')
  await expect(page).toHaveURL(/#search\?q=Risk\+%26\+Finance&type=data-products$/)
  await expect(page.locator('#navigation-search-scope')).toContainText('Data products')
  await expect
    .poll(() =>
      searches.some(
        (url) =>
          url.searchParams.get('entity_type') === 'data_product' &&
          url.searchParams.get('limit') === '20',
      ),
    )
    .toBe(true)
})

for (const theme of ['light', 'dark']) {
  for (const width of [390, 768, 1440, 1920]) {
    test(`Search identity shares the page-header alignment at ${width}px in ${theme}`, async ({
      page,
    }, testInfo) => {
      await prepareSearch(page)
      await page.setViewportSize({ width, height: 1000 })
      await page.addInitScript(
        (appearance) => localStorage.setItem('marketplace-appearance', appearance),
        theme,
      )
      await page.goto('/#search?q=customer')
      const hero = page.locator('.search-results-hero')
      await expect(hero.getByRole('heading', { name: 'Search results', exact: true })).toBeVisible()
      await expect(hero).toContainText('Showing results for')
      const geometry = await hero.evaluate((element) => {
        const icon = element.querySelector('.search-results-hero__icon').getBoundingClientRect()
        const title = element.querySelector('h1').getBoundingClientRect()
        const breadcrumb = element.querySelector('.app-breadcrumb').getBoundingClientRect()
        const probe = document.createElement('div')
        probe.style.width = 'var(--entity-hero-icon-size)'
        element.append(probe)
        const expectedSize = probe.getBoundingClientRect().width
        probe.remove()
        return {
          iconTop: icon.top,
          titleTop: title.top,
          iconLeft: icon.left,
          breadcrumbLeft: breadcrumb.left,
          iconWidth: icon.width,
          expectedSize,
        }
      })
      expect(Math.abs(geometry.iconTop - geometry.titleTop)).toBeLessThan(1)
      expect(Math.abs(geometry.iconLeft - geometry.breadcrumbLeft)).toBeLessThan(1)
      expect(geometry.iconWidth).toBe(geometry.expectedSize)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({ path: testInfo.outputPath(`search-${width}-${theme}.png`) })
    })
  }
}

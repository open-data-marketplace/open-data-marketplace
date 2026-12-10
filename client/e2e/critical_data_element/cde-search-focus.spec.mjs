import { test, expect } from '../fixtures/browser.mjs'
import responses from '../fixtures/page-header-responses.json' with { type: 'json' }
import brandingDefaults from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

// Focus styling uses the catalogue's recorded reads without relying on a live account or database.
test.beforeEach(async ({ page }) => {
  await page.route('**/api/**', (route) => {
    const request = route.request()
    const url = new URL(request.url())
    if (url.pathname === '/api/branding/public')
      return route.fulfill({ json: { ...brandingDefaults, revision: 1 } })
    const key = `${request.method()} ${url.pathname}${url.search}`
    const response =
      responses[key] ??
      Object.entries(responses).find(([key]) => key.split('?')[0] === `GET ${url.pathname}`)?.[1]
    return route.fulfill({
      status: response?.status ?? 404,
      json: response?.body ?? { detail: 'No read-only fixture' },
    })
  })
})

for (const theme of ['light', 'dark']) {
  for (const width of [390, 768, 1440]) {
    test(`CDE filter heading matches Glossary at ${width}px in ${theme} mode`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 })
      await page.addInitScript(
        (appearance) => localStorage.setItem('marketplace-appearance', appearance),
        theme,
      )

      // Compare the same text roles and panel spacing across the two catalogue pages.
      const presentation = (panel) =>
        panel.evaluate((element) => {
          const row = element.querySelector('h2').parentElement
          const [heading, clear] = row.children
          const typography = (control) => {
            const style = getComputedStyle(control)
            return [
              style.fontFamily,
              style.fontSize,
              style.fontWeight,
              style.lineHeight,
              style.color,
            ]
          }
          const style = getComputedStyle(clear)
          const rowBounds = row.getBoundingClientRect()
          const panelBounds = element.getBoundingClientRect()
          return {
            heading: typography(heading),
            clear: typography(clear),
            clearPadding: style.paddingInline,
            clearHeight: clear.offsetHeight,
            topInset: rowBounds.top - panelBounds.top,
            leftInset: rowBounds.left - panelBounds.left,
            rightInset: panelBounds.right - rowBounds.right,
            nextControlGap: row.nextElementSibling.getBoundingClientRect().top - rowBounds.bottom,
          }
        })

      await page.goto('/#glossary')
      const glossary = page.locator('#glossary-filters')
      await expect(glossary).toBeVisible()
      const glossaryDisclosure = glossary.locator('.marketplace-filter-panel__trigger')
      if (await glossaryDisclosure.isVisible()) await glossaryDisclosure.click()
      await expect(glossary.getByRole('heading', { name: 'Filters', exact: true })).toBeVisible()
      // Compare enabled recovery actions; an unrestricted glossary correctly disables Clear all.
      await glossary.locator('#glossary-search').fill('Customer')
      const reference = await presentation(glossary)

      await page.goto('/#critical-data-elements')
      const filters = page.getByRole('complementary', { name: 'CDE filters' })
      await expect(filters).toBeVisible()
      const disclosure = filters.locator('.marketplace-filter-panel__trigger')
      if (await disclosure.isVisible()) await disclosure.click()
      await expect(filters.getByRole('heading', { name: 'Filters', exact: true })).toBeVisible()
      expect(await presentation(filters)).toEqual(reference)

      // The aligned action still clears scope when triggered by keyboard.
      await filters.getByRole('radio', { name: 'Enterprise' }).check()
      const clear = filters.getByRole('button', { name: 'Clear all' })
      await clear.focus()
      await expect(clear).toBeFocused()
      await clear.press('Enter')
      await expect(filters.getByRole('radio', { name: 'All', exact: true })).toBeChecked()
    })

    test(`CDE search has restrained pointer and keyboard focus at ${width}px in ${theme} mode`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: 900 })
      await page.addInitScript(
        (appearance) => localStorage.setItem('marketplace-appearance', appearance),
        theme,
      )
      await page.goto('/#critical-data-elements')
      const hero = page.locator('.cde-overview__hero')
      const filters = page.getByRole('complementary', { name: 'CDE filters' })
      const search = filters.getByRole('searchbox', { name: 'Search by Business Term' })
      const field = filters.locator('.marketplace-filter-panel__search .domain-search--compact')
      await expect(search).toBeVisible()
      await expect(hero.getByRole('searchbox')).toHaveCount(0)
      const border = await field.evaluate((element) => getComputedStyle(element).borderColor)

      // Search remains visibly focused without the stacked outline and glow.
      await search.click()
      await expect(search).toBeFocused()
      await expect(field).toHaveCSS('border-width', '1px')
      await expect(field).not.toHaveCSS('border-color', border)
      await expect(field).toHaveCSS('outline-style', 'none')
      await expect(field).toHaveCSS('box-shadow', 'none')

      // The same restrained indicator must remain when arriving by keyboard.
      await search.press('Shift+Tab')
      await page.keyboard.press('Tab')
      await expect(search).toBeFocused()
      await expect(field).not.toHaveCSS('border-color', border)
      await expect(field).toHaveCSS('outline-style', 'none')
      await expect(field).toHaveCSS('box-shadow', 'none')
    })
  }
}

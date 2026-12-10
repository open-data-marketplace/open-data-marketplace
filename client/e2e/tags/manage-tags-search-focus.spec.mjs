import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'

for (const theme of ['light', 'dark']) {
  for (const width of [390, 768, 1440]) {
    test(`Manage tags search has restrained focus at ${width}px in ${theme} mode`, async ({
      page,
    }) => {
      // A read-only administrator fixture opens the real dialog without changing catalogue data.
      await page.route('**/api/**', (route) => {
        const path = new URL(route.request().url()).pathname
        return route.fulfill({
          json:
            path === '/api/auth/session'
              ? {
                  id: 7,
                  username: 'alex',
                  firstname: 'Alex',
                  lastname: 'Example',
                  email: 'alex@example.test',
                  role: 'admin',
                  roles_and_responsibilities: [],
                }
              : ['/api/tags', '/api/tags/overview'].includes(path)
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
      await page.goto('/#tags')
      await page
        .getByLabel('Tags', { exact: true })
        .getByRole('button', { name: 'Manage tags', exact: true })
        .click()
      const search = page.getByRole('searchbox', { name: 'Search global tags' })
      const field = page.locator('.manage-tags-search')

      // Both pointer and keyboard users retain a single thin focus indicator.
      await search.click()
      await expect(search).toBeFocused()
      await expect(field).toHaveCSS('border-width', '1px')
      await expect(field).toHaveCSS('outline-style', 'none')
      await expect(field).toHaveCSS('box-shadow', 'none')
      const focusedBorder = await field.evaluate((el) => getComputedStyle(el).borderColor)
      await search.press('Shift+Tab')
      await expect(field).not.toHaveCSS('border-color', focusedBorder)
      await page.keyboard.press('Tab')
      await expect(search).toBeFocused()
      await expect(field).toHaveCSS('border-color', focusedBorder)
      await expect(field).toHaveCSS('outline-style', 'none')
      await expect(field).toHaveCSS('box-shadow', 'none')
    })
  }
}

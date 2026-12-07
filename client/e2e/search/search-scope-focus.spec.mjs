import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'

for (const theme of ['light', 'dark']) {
  for (const width of [390, 768, 1440]) {
    test(`search scope has subtle focus at ${width}px in ${theme} mode`, async ({ page }) => {
      // Keep the scope interaction independent of catalogue contents and real accounts.
      await page.route('**/api/**', (route) =>
        route.fulfill({
          json:
            new URL(route.request().url()).pathname === '/api/auth/session'
              ? {
                  id: 7,
                  username: 'alex',
                  firstname: 'Alex',
                  lastname: 'Example',
                  email: 'alex@example.test',
                  role: 'guest',
                  roles_and_responsibilities: [],
                }
              : [],
        }),
      )
      await privateAccessMode(page)
      await page.setViewportSize({ width, height: 900 })
      await page.addInitScript(
        (appearance) => localStorage.setItem('marketplace-appearance', appearance),
        theme,
      )
      await page.goto('/#discover')
      const scope = page.getByRole('combobox', { name: 'Search scope' })

      // Pointer selection and keyboard navigation retain a thin outline without a glow.
      await scope.click()
      await expect(scope).toHaveAttribute('aria-expanded', 'true')
      await expect(scope).toHaveCSS('outline-width', '1px')
      await expect(scope).toHaveCSS('box-shadow', 'none')
      await page.getByRole('option', { name: 'Data products', exact: true }).click()
      await expect(scope).toContainText('Data products')
      await scope.press('Tab')
      await page.keyboard.press('Shift+Tab')
      await expect(scope).toBeFocused()
      await expect(scope).toHaveCSS('outline-width', '1px')
      await expect(scope).toHaveCSS('box-shadow', 'none')
      await scope.press('ArrowDown')
      await expect(scope).toHaveAttribute('aria-expanded', 'true')
      await scope.press('Escape')
      await expect(scope).toHaveAttribute('aria-expanded', 'false')
    })
  }
}

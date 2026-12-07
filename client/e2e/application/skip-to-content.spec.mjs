import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'

test('keyboard skip link focuses content without changing the selected route', async ({ page }) => {
  // Keep the keyboard navigation check independent of catalogue contents.
  await page.route('**/api/**', async (route) => {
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
              role: 'guest',
              roles_and_responsibilities: [],
            }
          : [],
    })
  })
  // Keep this signed-in keyboard fixture aligned with the current configuration-first bootstrap.
  await privateAccessMode(page)
  await page.goto('/#discover')
  await expect(page.locator('.marketplace-app > footer.footer')).toHaveCount(0)
  const skipLink = page.getByRole('link', { name: 'Skip to content' })
  await expect(skipLink).toBeAttached()
  const originalUrl = page.url()

  // The first Tab exposes the existing focus treatment; Enter activates the native link.
  await page.keyboard.press('Tab')
  await expect(skipLink).toBeFocused()
  await expect(skipLink).toBeInViewport()
  await page.keyboard.press('Enter')
  await expect(page.locator('#main-content')).toBeFocused()
  await expect(page).toHaveURL(originalUrl)
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Discover trusted data')
})

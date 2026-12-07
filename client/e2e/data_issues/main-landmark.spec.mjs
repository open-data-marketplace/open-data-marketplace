import { test, expect } from '../fixtures/browser.mjs'

test.skip(!process.env.ISSUE_DETAIL_TEST_USERNAME, 'Requires development Issue reader credentials')

for (const id of [1, 11, 56]) {
  test(`Issue ${id} retains one main landmark and keyboard skip target`, async ({
    page,
  }, testInfo) => {
    // Read real Issue projections without changing governance records or account responsibilities.
    const response = await page.request.post('/api/auth/login', {
      headers: { 'x-marketplace-csrf': '1' },
      data: {
        username: process.env.ISSUE_DETAIL_TEST_USERNAME,
        password: process.env.ISSUE_DETAIL_TEST_PASSWORD,
      },
    })
    expect(response.ok()).toBe(true)
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.emulateMedia({ reducedMotion: 'reduce' })
    await page.goto(`/#data-issues/${id}`)
    await expect(page.locator('.issue-detail-content')).toBeVisible()
    for (const [width, height] of [
      [1440, 900],
      [1920, 1080],
      [768, 1024],
      [390, 844],
    ]) {
      for (const theme of ['light', 'dark']) {
        await page.setViewportSize({ width, height })
        await page.evaluate((value) => {
          document.documentElement.dataset.theme = value
          scrollTo(0, 0)
        }, theme)
        // The workspace landmark contains the detail body and remains the skip link's focus destination.
        await expect(page.locator('main')).toHaveCount(1)
        await expect(page.getByRole('main')).toHaveCount(1)
        await expect(page.getByRole('main')).toHaveAttribute('id', 'main-content')
        await expect(page.locator('#main-content .issue-detail-content')).toBeVisible()
        const skip = page.getByRole('link', { name: 'Skip to content', exact: true })
        await skip.focus()
        await skip.press('Enter')
        await expect(page.locator('#main-content')).toBeFocused()
        await expect(page).toHaveURL(new RegExp(`#data-issues/${id}$`))
        expect(
          await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
        ).toBe(true)
        await page.screenshot({
          path: testInfo.outputPath(`issue-${id}-${width}-${theme}.png`),
          fullPage: true,
          animations: 'disabled',
        })
      }
    }
    expect(errors).toEqual([])
  })
}

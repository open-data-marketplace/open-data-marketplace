import { test, expect } from '../fixtures/browser.mjs'
import { orangeCatalogue } from '../fixtures/orange-theme.mjs'

async function activityCatalogue(page) {
  // Keep activity browsing independent of real accounts and live API data.
  const state = await orangeCatalogue(page)
  const requests = []
  await page.route('**/api/marketplace-activities/feed?**', (route) => {
    const params = new URL(route.request().url()).searchParams
    requests.push(Object.fromEntries(params))
    const items = Array.from({ length: 45 }, (_, index) => ({
      id: index + 1,
      user_id: 7,
      entity_type: 'data_product',
      entity_id: 1,
      event_type: 'favorite',
      timestamp: '2026-10-24T10:00:00',
      entity_name: `Customer data product ${index + 1}`,
      glossary_id: null,
    })).filter((item) =>
      item.entity_name.toLowerCase().includes((params.get('search') ?? '').toLowerCase()),
    )
    return route.fulfill({
      json: {
        items: items.slice(Number(params.get('offset')), Number(params.get('offset')) + 20),
        total: items.length,
        summary: { views: 0, opens: 0, favorites: 45, search_clicks: 0 },
      },
    })
  })
  return { state, requests }
}

async function placeholderContrast(input) {
  // Measure the rendered hint against its actual opaque ancestor, including compact field styles.
  return input.evaluate((element) => {
    const luminance = (color) => {
      const channels = color
        .match(/[\d.]+/g)
        .slice(0, 3)
        .map(Number)
      const linear = channels.map((value) => {
        const channel = value / 255
        return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4
      })
      return linear[0] * 0.2126 + linear[1] * 0.7152 + linear[2] * 0.0722
    }
    let surface = element
    while (getComputedStyle(surface).backgroundColor === 'rgba(0, 0, 0, 0)')
      surface = surface.parentElement
    const background = getComputedStyle(surface).backgroundColor
    const placeholder = getComputedStyle(element, '::placeholder')
    const values = [luminance(placeholder.color), luminance(background)]
    return {
      foreground: placeholder.color,
      background,
      opacity: placeholder.opacity,
      ratio: (Math.max(...values) + 0.05) / (Math.min(...values) + 0.05),
    }
  })
}

for (const theme of ['light', 'dark']) {
  for (const [width, height] of [
    [390, 844],
    [768, 1024],
    [1440, 900],
    [1536, 1024],
    [1920, 1080],
  ]) {
    test(`search contrast and section title at ${width} in ${theme}`, async ({
      page,
    }, testInfo) => {
      // Reuse the assessment's fixtures and cover the existing narrow, tablet, and desktop layouts.
      const { state } = await activityCatalogue(page)
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      page.on('console', (message) => {
        if (message.type() === 'error') errors.push(message.text())
      })
      await page.setViewportSize({ width, height })
      await page.goto('/#products')
      await page.waitForLoadState('networkidle')
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
      const search = page.getByRole('searchbox', { name: 'Search data products', exact: true })
      await expect(search).toBeVisible()
      const contrast = await placeholderContrast(search)
      expect(contrast.opacity).toBe('1')
      expect(contrast.ratio).toBeGreaterThanOrEqual(4.5)
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
      ).toBeLessThanOrEqual(0)
      const restingBorder = await search
        .locator('..')
        .evaluate((form) => getComputedStyle(form).borderColor)
      await search.hover()
      await search.focus()
      await expect(search).toBeFocused()
      expect(
        await search.locator('..').evaluate((form) => getComputedStyle(form).borderColor),
      ).not.toBe(restingBorder)
      await page.screenshot({ path: testInfo.outputPath(`products-${width}-${theme}.png`) })

      // Directory navigation keeps its original content and uses the established title role.
      await page.goto('/#sections')
      await page.waitForLoadState('networkidle')
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
      const heading = page.getByRole('heading', { name: 'All Marketplace sections', level: 1 })
      await expect(heading).toHaveCSS('font-size', '32px')
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
      ).toBeLessThanOrEqual(0)
      const productLink = page.locator('.section-directory').getByRole('link', {
        name: /^Data products/i,
      })
      await productLink.focus()
      await expect(productLink).toBeFocused()
      await page.screenshot({ path: testInfo.outputPath(`sections-${width}-${theme}.png`) })
      await productLink.press('Enter')
      await expect(page).toHaveURL(/#products$/)

      await page.goto('/#activity?q=Customer&type=favorite&days=all&page=1')
      await page.waitForLoadState('networkidle')
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
      await expect(page.locator('.activity-row')).toHaveCount(20)
      await expect(
        page.getByRole('searchbox', { name: 'Search activities', exact: true }),
      ).toHaveValue('Customer')
      await page.screenshot({ path: testInfo.outputPath(`activity-${width}-${theme}.png`) })
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
      ).toBeLessThanOrEqual(0)
      expect(errors).toEqual([])
      expect(state.unexpected).toEqual([])
      await testInfo.attach('placeholder-contrast', {
        body: JSON.stringify(contrast, null, 2),
        contentType: 'application/json',
      })
    })
  }
}

test('activity resumes controls and pagination through Back, Forward, reload and return links', async ({
  page,
}) => {
  // A detail excursion must return to the same activity results without adding stops per keystroke.
  const { state, requests } = await activityCatalogue(page)
  await page.goto('/#activity')
  const search = page.getByRole('searchbox', { name: 'Search activities', exact: true })
  await expect(page.locator('.activity-row')).toHaveCount(20)
  const historyLength = await page.evaluate(() => history.length)
  await search.fill('Customer')
  await page.clock.runFor(300)
  await page.locator('#activity-type-filter').click()
  await page.getByRole('option', { name: 'Added to favorites', exact: true }).click()
  await page.locator('#activity-date-range').click()
  await page.getByRole('option', { name: 'All time', exact: true }).click()
  await page.clock.runFor(300)
  await page.getByRole('button', { name: 'Next page', exact: true }).click()
  await page.clock.runFor(300)
  await expect.poll(() => requests.at(-1)?.offset).toBe('20')
  expect(requests.at(-1)).toMatchObject({
    search: 'Customer',
    event_type: 'favorite',
    days: '0',
    offset: '20',
  })
  const destination = page.url()
  expect(await page.evaluate(() => history.length)).toBe(historyLength)
  await page.locator('.activity-row__cta').first().click()
  await expect(page).toHaveURL(/#products\/1$/)
  await page.goBack()
  await expect(search).toHaveValue('Customer')
  await expect(page).toHaveURL(destination)
  await expect.poll(() => requests.at(-1)?.offset).toBe('20')
  await page.goForward()
  await expect(page).toHaveURL(/#products\/1$/)
  await page.goBack()
  await expect(search).toHaveValue('Customer')
  const beforeReload = requests.length
  await page.reload()
  await expect(search).toHaveValue('Customer')
  await expect.poll(() => requests.length).toBe(beforeReload + 1)
  expect(requests.at(-1).offset).toBe('20')

  // Ordinary directory navigation starts fresh; browser Back and Forward above retain the exact URL.
  await page.goto('/#sections')
  await page.locator('.section-directory').getByRole('link', { name: 'Recent activity' }).click()
  await expect(page).toHaveURL(/#activity$/)
  await expect(search).toHaveValue('')
  await search.fill('missing')
  await page.clock.runFor(300)
  await expect(page.getByRole('heading', { name: 'No matching activity' })).toBeVisible()
  await page.getByRole('button', { name: 'Clear filters', exact: true }).click()
  await page.clock.runFor(300)
  await expect(page).toHaveURL(/#activity$/)
  await expect(search).toHaveValue('')
  await expect(page.locator('.activity-row')).toHaveCount(20)
  expect(requests.at(-1)).toEqual({ offset: '0', limit: '20', days: '30' })
  expect(state.unexpected).toEqual([])
})

for (const theme of ['light', 'dark']) {
  for (const [width, height] of [
    [390, 844],
    [1440, 900],
  ]) {
    test(`activity preserves restored controls across loading and retry at ${width} in ${theme}`, async ({
      page,
    }, testInfo) => {
      // Loading and recoverable failures must not discard the visitor's restored browsing controls.
      const { state } = await activityCatalogue(page)
      let release
      const pending = new Promise((resolve) => (release = resolve))
      let fail = true
      await page.route('**/api/marketplace-activities/feed?**', async (route) => {
        if (!fail) return route.fallback()
        await pending
        return route.fulfill({ status: 503, json: { detail: 'Activity temporarily unavailable' } })
      })
      await page.setViewportSize({ width, height })
      await page.goto('/#activity?q=Customer&type=favorite&days=all&page=1')
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
      await expect(page.getByRole('status', { name: 'Loading activity' })).toBeVisible()
      const feed = page.locator('.activity-feed-card')
      await feed.screenshot({ path: testInfo.outputPath('activity-loading.png') })
      release()
      await expect(page.getByRole('alert')).toContainText('Activity temporarily unavailable')
      const search = page.getByRole('searchbox', { name: 'Search activities', exact: true })
      await expect(search).toHaveValue('Customer')
      await feed.screenshot({ path: testInfo.outputPath('activity-error.png') })
      fail = false
      await page.getByRole('button', { name: 'Retry', exact: true }).click()
      await page.clock.runFor(300)
      await expect(page.locator('.activity-row')).toHaveCount(20)
      await expect(page.getByText('Showing 21–40 of 45 activities')).toBeVisible()
      await search.fill('missing')
      await page.clock.runFor(300)
      await expect(page.getByRole('heading', { name: 'No matching activity' })).toBeVisible()
      await feed.screenshot({ path: testInfo.outputPath('activity-empty.png') })
      await page.getByRole('button', { name: 'Clear filters', exact: true }).click()
      await page.clock.runFor(300)
      await expect(page.locator('.activity-row')).toHaveCount(20)
      await expect(page.getByRole('button', { name: 'Previous page', exact: true })).toBeDisabled()
      expect(state.unexpected).toEqual([])
    })
  }
}

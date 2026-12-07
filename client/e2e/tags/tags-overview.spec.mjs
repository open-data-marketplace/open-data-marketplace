import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

const tags = [
  ['Personal Data', 'Data protection and privacy compliance.', '#dceee3'],
  ['Customer Analytics', 'Customer insights and analytics.', '#e8eefc'],
  ['Regulatory Reporting', 'Regulatory and supervisory reporting.', '#fff0d8'],
  ['Reference Data', 'Shared codes, classifications and calendars.', '#ece8e2'],
].map(([name, description, color], index) => ({
  id: index + 1,
  name,
  description,
  color,
  slug: `tag-${index + 1}`,
  is_active: true,
  created_at: '2026-10-26',
  updated_at: '2026-10-26',
}))

async function catalogue(page) {
  // Isolated read projections exercise the real Vue page without modifying shared catalogue data.
  await uxCatalogue(page)
  await page.route(/\/api\/classifications\/statistics(?:\?|$)/, (route) =>
    route.fulfill({
      json: ['PUBLIC', 'INTERNAL', 'CONFIDENTIAL', 'HIGHLY_CONFIDENTIAL'].map((code, index) => ({
        id: index + 1,
        code,
        name: ['Public', 'Internal', 'Confidential', 'Highly Confidential'][index],
        rank: index + 1,
        description: 'Enterprise confidentiality definition.',
        effective_count: 10,
      })),
    }),
  )
  const state = { error: false, empty: false, total: 4 }
  await page.route(/\/api\/tags(?:\?|$)/, (route) =>
    state.error
      ? route.fulfill({ status: 503, json: { detail: 'Tags temporarily unavailable' } })
      : route.fulfill({
          json: {
            items: state.empty ? [] : tags,
            total: state.empty ? 0 : state.total,
          },
        }),
  )
  return state
}

test('Tags matches classification overview geometry across viewports and themes', async ({
  page,
}) => {
  await catalogue(page)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await mkdir('test-results/tags-overview', { recursive: true })
  for (const [width, height] of [
    [1440, 1000],
    [768, 1024],
    [390, 844],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height })
      await page.goto('/#classifications')
      await expect(page.locator('.classification-definition').first()).toBeVisible()
      await page.evaluate(() => document.fonts.ready)
      const referenceHero = await page.locator('.classification-overview__hero').boundingBox()
      const referenceGrid = await page.locator('.classification-definition-grid').boundingBox()
      await page.goto('/#tags')
      await expect(page.locator('.tags-overview__card')).toHaveCount(4)
      await page.evaluate(() => document.fonts.ready)
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
      const hero = await page.locator('.tags-overview__hero').boundingBox()
      const grid = await page.locator('.tags-overview__grid').boundingBox()
      // Narrow headings wrap according to their content rather than a fixed hero height.
      if (width >= 768) {
        // Distinct descriptions may add one natural line without changing the shared page composition.
        const lineHeight = await page
          .locator('.tags-overview__hero p')
          .last()
          .evaluate((el) => Number.parseFloat(getComputedStyle(el).lineHeight))
        expect(Math.abs(hero.height - referenceHero.height)).toBeLessThanOrEqual(lineHeight)
      }
      expect(grid.x).toBe(referenceGrid.x)
      expect(grid.width).toBe(referenceGrid.width)
      const columns = await page
        .locator('.tags-overview__grid')
        .evaluate((element) => getComputedStyle(element).gridTemplateColumns.split(' ').length)
      expect(columns).toBe(width <= 640 ? 1 : 2)
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
      ).toBeLessThanOrEqual(0)
      const card = page.locator('.tags-overview__card').first()
      await card.hover()
      await card.focus()
      await page.keyboard.press('Tab')
      await page.keyboard.press('Shift+Tab')
      await expect(card).toBeFocused()
      await expect(card).toHaveCSS('outline-style', 'solid')
      await page.screenshot({
        path: `test-results/tags-overview/${width}-${theme}.png`,
        fullPage: true,
      })
    }
  }
  expect(errors).toEqual([])
})

test('navbar, section directory, retry, empty state and pagination work', async ({ page }) => {
  const state = await catalogue(page)
  await page.goto('/#sections')
  await page.locator('.section-directory a[href="#tags"]').click()
  await expect(page.getByRole('heading', { name: 'Tags', exact: true })).toBeVisible()
  const more = page.getByRole('button', { name: 'More', exact: true })
  await more.click()
  const entry = page.locator('.more-panel a[href="#tags"]')
  await expect(entry).toHaveAttribute('aria-current', 'page')
  await entry.click()
  await expect(page.locator('.more-panel')).toBeHidden()
  await expect(page.locator('.tags-overview__card').first()).toHaveAttribute('href', '#tags/1')

  state.error = true
  await page.reload()
  await expect(page.getByRole('alert')).toContainText('Tags temporarily unavailable')
  state.error = false
  state.empty = true
  await page.getByRole('button', { name: 'Retry tags' }).click()
  await expect(page.getByRole('status')).toHaveText('No active tags are available.')
  state.empty = false
  state.total = 24
  await page.reload()
  const nextRequest = page.waitForRequest(
    (request) => new URL(request.url()).searchParams.get('offset') === '20',
  )
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  expect(new URL((await nextRequest).url()).searchParams.get('is_active')).toBe('true')
  await expect(page.getByRole('button', { name: 'Page 2', exact: true })).toHaveAttribute(
    'aria-current',
    'page',
  )
  await expect(page.getByRole('button', { name: 'Next', exact: true })).toBeDisabled()
})

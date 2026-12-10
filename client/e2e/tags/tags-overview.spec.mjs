import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

const tags = [
  ['Personal Data', 'Data protection and privacy compliance.', '#2a9d8f'],
  ['Customer Analytics', 'Customer insights and analytics.', '#8c63d8'],
  ['Regulatory Reporting', 'Regulatory and supervisory reporting.', '#e3aa42'],
  ['Reference Data', 'Shared codes, classifications and calendars.', null],
].map(([name, description, color], index) => ({
  id: index + 1,
  name,
  description,
  color,
  asset_count: (index + 1) * 11,
  slug: `tag-${index + 1}`,
  is_active: index !== 2,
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
  await page.route(/\/api\/tags\/overview(?:\?|$)/, (route) =>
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
}, testInfo) => {
  await catalogue(page)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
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
      await expect(page.locator('.tags-overview__table tbody tr')).toHaveCount(4)
      await page.evaluate(() => document.fonts.ready)
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
      const hero = await page.locator('.tags-overview__hero').boundingBox()
      const grid = await page.locator('.tags-overview__panel').boundingBox()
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
      const table = page.getByRole('region', { name: 'Tags catalogue' })
      expect(await table.evaluate((element) => element.scrollWidth - element.clientWidth)).toBe(0)
      await expect(table.getByRole('columnheader', { name: 'Tagged assets' })).toBeVisible()
      await expect(table.getByRole('cell', { name: '44', exact: true })).toBeVisible()
      // The tag color and the lifecycle badge stay visible together, even on a narrow screen.
      const configured = table.getByRole('row').filter({ hasText: 'Personal Data' })
      await expect(configured.getByRole('cell', { name: 'Active', exact: true })).toBeVisible()
      await expect(configured.getByRole('img', { name: '#2a9d8f' })).toHaveCSS(
        'background-color',
        'rgb(42, 157, 143)',
      )
      const inactive = table.getByRole('row').filter({ hasText: 'Regulatory Reporting' })
      await expect(inactive.getByRole('cell', { name: 'Inactive', exact: true })).toBeVisible()
      await expect(inactive.getByRole('img', { name: '#e3aa42' })).toBeVisible()
      await expect(table.getByRole('img', { name: 'Default color' })).toBeVisible()
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
      ).toBeLessThanOrEqual(0)
      await page.screenshot({
        path: testInfo.outputPath(`${width}-${theme}.png`),
        fullPage: true,
      })
      const card = page.getByRole('link', { name: 'Personal Data', exact: true })
      await card.hover()
      await card.focus()
      await page.keyboard.press('Tab')
      await page.keyboard.press('Shift+Tab')
      await expect(card).toBeFocused()
      await expect(card).toHaveCSS('outline-style', 'solid')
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
  await expect(page.getByRole('link', { name: 'Personal Data', exact: true })).toHaveAttribute(
    'href',
    '#tags/1',
  )

  const query = page.waitForRequest(
    (request) => new URL(request.url()).searchParams.get('search') === 'calendars',
  )
  await page.getByRole('searchbox', { name: 'Search tags or descriptions' }).fill('calendars')
  expect(new URL((await query).url()).searchParams.get('offset')).toBe('0')
  await page.getByRole('searchbox', { name: 'Search tags or descriptions' }).fill('')
  const sorting = page.waitForRequest(
    (request) => new URL(request.url()).searchParams.get('sort') === '-asset_count',
  )
  const sort = page.getByRole('button', { name: 'Tagged assets' })
  await sort.focus()
  await sort.press('Enter')
  await sorting
  await expect(sort).toBeFocused()
  await expect(page.getByRole('columnheader', { name: 'Tagged assets' })).toHaveAttribute(
    'aria-sort',
    'descending',
  )

  state.error = true
  await page.reload()
  await expect(page.getByRole('alert')).toContainText('Tags temporarily unavailable')
  state.error = false
  state.empty = true
  await page.getByRole('button', { name: 'Retry tags' }).click()
  await expect(page.getByRole('status')).toContainText(
    'No tags yet. Tags appear here once they are added to the Marketplace.',
  )
  const emptyMessage = page.getByText(
    'No tags yet. Tags appear here once they are added to the Marketplace.',
    { exact: true },
  )
  await expect(emptyMessage).toHaveCSS('font-size', '13px')
  await expect(emptyMessage).toHaveCSS('font-weight', '400')
  const emptyRow = page.getByRole('status')
  await expect(emptyRow).toHaveCSS('padding-block-start', '8px')
  await expect(emptyRow).toHaveCSS('padding-inline-start', '16px')
  await expect(page.getByRole('button', { name: 'Open tag management' })).toBeVisible()
  state.empty = false
  state.total = 24
  await page.reload()
  const nextRequest = page.waitForRequest(
    (request) => new URL(request.url()).searchParams.get('offset') === '20',
  )
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  expect(new URL((await nextRequest).url()).searchParams.get('sort')).toBe('name')
  await expect(page.getByRole('button', { name: 'Page 2', exact: true })).toHaveAttribute(
    'aria-current',
    'page',
  )
  await expect(page.getByRole('button', { name: 'Next', exact: true })).toBeDisabled()
})

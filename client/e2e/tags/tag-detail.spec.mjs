import { readFile, mkdir } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'

const fixturePath = process.env.MARKETPLACE_TAG_DETAIL_FIXTURE
const output = path.resolve('../docs/design/implemented/tags')
let fixture

test.skip(!fixturePath, 'requires isolated prepare_tag_detail_ui fixtures')
test.beforeAll(async () => {
  // Keep native authenticated API requests active during all ordinary discovery interactions.
  if (fixturePath) fixture = JSON.parse(await readFile(fixturePath, 'utf8'))
  await mkdir(output, { recursive: true })
})
async function session(browser, viewport = { width: 1536, height: 1024 }, dark = false) {
  // Native reader sessions keep entity-level authorization active in the browser.
  const context = await browser.newContext({ viewport, colorScheme: dark ? 'dark' : 'light' })
  await context.addCookies([
    {
      name: 'marketplace_session',
      value: fixture.sessions.reader,
      domain: '127.0.0.1',
      path: '/',
      httpOnly: true,
      sameSite: 'Lax',
    },
  ])
  const page = await context.newPage()
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  return { context, page, errors }
}
async function open(page, suffix = '', tagId = fixture.tag_id) {
  // Screenshots wait for committed server counts, never the transient loading state.
  await page.goto(`/#tags/${tagId}${suffix}`)
  await expect(page.locator('.search-results__status, .search-empty-state')).toBeVisible()
}
async function shot(page, name) {
  // Retain rendered browser pixels as evidence for the design comparison.
  await page.screenshot({ path: path.join(output, `tag-detail-${name}.png`), fullPage: true })
}

test('shared groups, tabs, pagination and existing result navigation', async ({ browser }) => {
  // Exercise the same shared results components across every supported Tag category.
  const { context, page, errors } = await session(browser)
  await open(page)
  await expect(page.locator('.tag-detail-count')).toHaveText('83 tagged items across Marketplace')
  await expect(page.getByText(fixture.hidden_name, { exact: true })).toHaveCount(0)
  await expect(page.locator('.search-result-section')).toHaveCount(3)
  await expect(page.locator('.compact-result-card')).toHaveCount(2)
  await shot(page, '01-all-desktop')
  const tabs = ['Data assets', 'Data products', 'Business terms', 'Use cases', 'Glossaries']
  for (const [index, label] of tabs.entries()) {
    await page.locator('.search-content-tab').filter({ hasText: label }).click()
    await expect(page.locator('.search-results__status')).toContainText('Showing')
    await expect(page.locator('.search-refreshing')).toHaveCount(0)
    await shot(page, `0${index + 2}-${label.toLowerCase().replaceAll(' ', '-')}-desktop`)
    if (index === 0) {
      await expect(page.locator('.universal-result-row')).toHaveCount(20)
      const first = await page.locator('.universal-result-title').first().textContent()
      await page.getByRole('button', { name: 'Next page' }).click()
      await expect(page.locator('.search-results__status')).toContainText('Showing 21–40 of 42')
      await expect(page.locator('.universal-result-title').first()).not.toHaveText(first)
      expect(await page.locator('.universal-result-title').first().textContent()).not.toBe(first)
      await shot(page, '14-pagination-desktop')
    }
  }
  await page.locator('.search-content-tab').filter({ hasText: /^All/ }).click()
  await expect(page.locator('.search-result-section')).toHaveCount(3)
  await page
    .locator('.search-result-section')
    .first()
    .getByRole('button', { name: 'View all' })
    .click()
  await expect(page).toHaveURL(/type=data-assets/)
  await expect(page.locator('.universal-result-row')).toHaveCount(20)
  const destination = await page.locator('.universal-result-title').first().getAttribute('href')
  await page.locator('.universal-result-title').first().click()
  await expect(page).toHaveURL(new RegExp(destination.replace('#', '#')))
  expect(errors).toEqual([])
  await context.close()
})

test('authorized facets, combined filtering, clear all and permanent tag scope', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser)
  await open(page)
  const sourceGroup = page
    .locator('.search-filter-group')
    .filter({ has: page.getByRole('button', { name: 'Source system' }) })
  await sourceGroup.getByRole('checkbox').first().check()
  await expect(page.locator('.search-results__status')).toHaveText('42 tagged items')
  await expect(page.locator('.search-refreshing')).toHaveCount(0)
  await shot(page, '07-selected-filters-desktop')
  await page.getByRole('button', { name: 'Clear all', exact: true }).click()
  await expect(page).toHaveURL(new RegExp(`#tags/${fixture.tag_id}$`))
  await expect(page.locator('.search-results__status')).toHaveText('83 tagged items')
  await open(page, '?domain_ids=9223372036854775800')
  await expect(page.locator('.search-empty-state')).toContainText(
    'No matching items. Try adjusting your filters.',
  )
  await shot(page, '15-filtered-empty-desktop')
  expect(errors).toEqual([])
  await context.close()
})

test('empty, inactive, missing and failure states', async ({ browser }) => {
  // Definitions with different lifecycle and availability states remain understandable.
  const { context, page, errors } = await session(browser)
  await open(page, '', fixture.empty_tag_id)
  await expect(page.locator('.search-empty-state')).toContainText(
    'No accessible items are associated with this tag.',
  )
  await shot(page, '08-empty-desktop')
  await open(page, '', fixture.inactive_tag_id)
  await expect(page.locator('.tag-detail-title')).toContainText('Inactive')
  await shot(page, '09-inactive-desktop')
  await page.goto('/#tags/2147483647')
  await expect(page.getByRole('heading', { name: 'Tag not found' })).toBeVisible()
  await shot(page, '16-missing-desktop')
  await page.route(`**/api/tags/${fixture.tag_id}/results?**`, (route) =>
    route.fulfill({ status: 503, json: { detail: 'Discovery temporarily unavailable.' } }),
  )
  await page.goto(`/#tags/${fixture.tag_id}`)
  await expect(page.getByRole('alert')).toContainText('Discovery temporarily unavailable.')
  await shot(page, '17-api-error-desktop')
  await page.unroute(`**/api/tags/${fixture.tag_id}/results?**`)
  await page.getByRole('button', { name: 'Retry' }).click()
  await expect(page.locator('.tag-detail-count')).toContainText('83')
  expect(errors).toEqual([])
  await context.close()
})

test('all five detail-page pills navigate by stable identifier', async ({ browser }) => {
  // Every shared Tags card must open the same stable-ID discovery route.
  const { context, page, errors } = await session(browser)
  const paths = {
    data_asset: 'assets',
    data_product: 'products',
    business_term: 'business-terms',
    use_case: 'use-cases',
    glossary: 'glossary',
  }
  for (const [kind, root] of Object.entries(paths)) {
    await page.goto(`/#${root}/${fixture.targets[kind]}`)
    const pill = page.locator(`.tags-card a[href="#tags/${fixture.tag_id}"]`)
    await expect(pill).toBeVisible()
    await pill.click()
    await expect(page).toHaveURL(new RegExp(`#tags/${fixture.tag_id}$`))
    await expect(page.locator('.tag-detail-count')).toContainText('83')
    if (kind === 'data_asset') await shot(page, '10-navigation-from-asset-pill-desktop')
  }
  expect(errors).toEqual([])
  await context.close()
})

test('tablet, mobile, dark mode and keyboard focus', async ({ browser }) => {
  // Retain readable, keyboard-operable results across Marketplace's supported layouts.
  for (const [name, width, height, dark] of [
    ['tablet', 820, 1180, false],
    ['mobile', 390, 844, false],
    ['dark', 1536, 1024, true],
  ]) {
    const { context, page, errors } = await session(browser, { width, height }, dark)
    await open(page)
    await expect(page.locator('.tag-detail-count')).toContainText('83')
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)
    expect(overflow).toBe(false)
    await page.locator('.search-content-tab').first().focus()
    await expect(page.locator('.search-content-tab').first()).toBeFocused()
    await shot(page, `${name === 'tablet' ? '11' : name === 'mobile' ? '12' : '13'}-${name}`)
    expect(errors).toEqual([])
    await context.close()
  }
})

test('loading avoids premature zero counts and aborted tabs do not replace newer results', async ({
  browser,
}) => {
  // Delay genuine reads rather than replacing authorization or catalogue data with mock responses.
  const { context, page, errors } = await session(browser)
  let resume
  const gate = new Promise((resolve) => {
    resume = resolve
  })
  await page.route(`**/api/tags/${fixture.tag_id}/results?**`, async (route) => {
    await gate
    await route.continue()
  })
  await page.goto(`/#tags/${fixture.tag_id}`)
  await expect(page.locator('.search-loading')).toBeVisible()
  await expect(page.locator('.search-content-tab span')).toHaveCount(0)
  await expect(page.locator('.tag-detail-count')).toHaveCount(0)
  await shot(page, '18-loading-desktop')
  resume()
  await expect(page.locator('.search-results__status')).toHaveText('83 tagged items')
  await page.unroute(`**/api/tags/${fixture.tag_id}/results?**`)
  await page.locator('.search-content-tab').filter({ hasText: 'Data assets' }).click()
  await page.locator('.search-content-tab').filter({ hasText: 'Data products' }).click()
  await expect(page.locator('.search-results__status')).toContainText('of 12 results')
  await expect(page.locator('.search-content-tab[aria-current="page"]')).toContainText(
    'Data products',
  )
  expect(errors).toEqual([])
  await context.close()
})

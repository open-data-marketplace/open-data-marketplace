import { readFile, mkdir } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'
const fixturePath = process.env.MARKETPLACE_CLASSIFICATION_FIXTURE
const output = path.resolve('../docs/design/implemented/classification-discovery')
let fixture
test.skip(!fixturePath, 'requires isolated prepare_classification_ui --discovery fixture')
test.beforeAll(async () => {
  // Private signed fixture sessions exercise ordinary authentication and read permissions.
  fixture = JSON.parse(await readFile(fixturePath, 'utf8'))
  await mkdir(output, { recursive: true })
})
async function session(
  browser,
  role = 'reader',
  viewport = { width: 1440, height: 1000 },
  dark = false,
) {
  // The running Vue app and real API/MySQL provide all records and classification decisions.
  const context = await browser.newContext({ viewport })
  await context.addCookies([
    {
      name: 'marketplace_session',
      value: fixture.sessions[role],
      domain: '127.0.0.1',
      path: '/',
      httpOnly: true,
      sameSite: 'Lax',
    },
  ])
  const page = await context.newPage()
  await page.addInitScript(
    (theme) => localStorage.setItem('marketplace-appearance', theme),
    dark ? 'dark' : 'light',
  )
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  return { context, page, errors }
}
async function shot(page, name) {
  // Capture stable browser-rendered UI while keeping reference designs unchanged.
  await page.locator('h1').click()
  await page.mouse.move(0, 0)
  await page.screenshot({ path: path.join(output, name), fullPage: true })
}
async function detail(page, slug, query = '') {
  // Wait for the shared result renderer rather than a transient header or loading badge.
  await page.goto(`/#classifications/${slug}${query}`)
  const labels = {
    public: 'Public',
    internal: 'Internal',
    confidential: 'Confidential',
    'highly-confidential': 'Highly Confidential',
  }
  await expect(page.getByRole('heading', { name: labels[slug], exact: true })).toBeVisible({
    timeout: 15000,
  })
  await expect(page.locator('.universal-result-row').first()).toBeVisible()
  await expect(page.locator('.search-loading')).toHaveCount(0)
}
test('four immutable definitions and all effective detail levels are discoverable', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser)
  try {
    await page.goto('/#classifications')
    await expect(page.locator('.classification-definition')).toHaveCount(4)
    await expect(page.getByRole('button', { name: /create|edit|delete/i })).toHaveCount(0)
    await shot(page, '01-classification-overview.png')
    for (const [slug, name] of [
      ['public', '02-public-detail.png'],
      ['internal', '03-internal-detail.png'],
      ['confidential', '04-confidential-detail.png'],
      ['highly-confidential', '05-highly-confidential-detail.png'],
    ]) {
      await detail(page, slug)
      await expect(page.locator('.search-content-tab')).toHaveCount(5)
      await shot(page, name)
    }
    await detail(page, 'confidential', '?type=data-assets')
    await expect(page.locator('.search-content-tab--active')).toContainText('Data assets')
    await expect(page.locator('.universal-result-row')).toHaveCount(20)
    await shot(page, '06-data-assets-filter.png')
    await page.getByRole('button', { name: 'Next page', exact: true }).click()
    await expect(page.locator('.universal-result-row')).toHaveCount(7)
    expect(page.url()).toContain('page=2')
    await detail(page, 'confidential', '?classification_origin=inherited')
    await expect(page.getByLabel('Effective source')).toHaveValue('inherited')
    await page.locator('.search-result-badges .classification-badge').first().hover()
    await expect(
      page.getByRole('tooltip').filter({ hasText: 'Inherited assignment' }),
    ).toBeVisible()
    await page.keyboard.press('Escape')
    await shot(page, '07-inherited-filter.png')
    await page.getByRole('button', { name: 'Clear all', exact: true }).click()
    expect(page.url()).toContain('#classifications/confidential')
    await expect(page.getByLabel('Effective source')).toHaveValue('all')
  } finally {
    expect(errors).toEqual([])
    await context.close()
  }
})
test('badge navigation, direct distinction, context filters and result navigation work', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser)
  try {
    await page.goto(`/#assets/${fixture.classification.table}`)
    const badge = page.locator('.asset-detail-hero__badges a[data-classification="CONFIDENTIAL"]')
    await expect(badge).toBeVisible()
    await badge.click()
    await expect(page.getByRole('heading', { name: 'Confidential', exact: true })).toBeVisible()
    await expect(page.locator('.universal-result-row').first()).toBeVisible()
    await shot(page, '08-navigation-from-asset-badge.png')
    await detail(page, 'internal', '?mode=direct&type=data-assets')
    await expect(page.locator('.universal-result-row')).toHaveCount(1)
    await expect(
      page.locator('.search-result-badges [data-classification="CONFIDENTIAL"]'),
    ).toHaveCount(1)
    await shot(page, '09-direct-assignment-distinction.png')
    await detail(page, 'confidential')
    await page.getByRole('checkbox', { name: /Customer Analytics Unity Catalog/ }).check()
    await expect(page.locator('.search-content-tab--active')).toContainText('All')
    await expect(page.locator('.search-result-section')).toHaveCount(1)
    expect(page.url()).toContain('source_system_ids=')
    await page.getByRole('button', { name: 'Clear all', exact: true }).click()
    await page.getByLabel('Search by entity name').fill('Customers')
    await page
      .locator('form[role="search"]')
      .getByRole('button', { name: 'Search', exact: true })
      .click()
    await expect(page.locator('.universal-result-row')).toHaveCount(1)
    await page.locator('.universal-result-title').click()
    await expect(page).toHaveURL(new RegExp(`#assets/${fixture.classification.table}$`))
    await expect(page.locator('.classification-card')).toContainText('Confidential')
  } finally {
    expect(errors).toEqual([])
    await context.close()
  }
})
test('classification badges explain assignments on hover and focus while remaining linked', async ({
  browser,
}) => {
  // Both result layouts keep provenance available without a separate source column.
  for (const [width, dark] of [
    [1440, false],
    [1280, false],
    [768, false],
    [390, false],
    [1440, true],
  ]) {
    const { context, page, errors } = await session(browser, 'reader', { width, height: 900 }, dark)
    try {
      for (const [level, query, inherited] of [
        ['internal', '?mode=direct', false],
        ['confidential', '?type=data-assets&classification_origin=inherited', true],
      ]) {
        await detail(page, level, query)
        await expect(page.locator('.search-result-badges > .classification-caption')).toHaveCount(0)
        const badge = page.locator('.search-result-badges .classification-badge').first()
        await badge.hover()
        const tooltip = page.locator('.classification-tooltip:popover-open')
        await expect(tooltip).toContainText(
          inherited ? /[Ii]nherited assignment/ : 'Direct classification: Internal',
        )
        if (inherited) await expect(tooltip).toContainText('Inherited from')
        const bounds = await tooltip.boundingBox()
        expect(bounds.x).toBeGreaterThanOrEqual(0)
        expect(bounds.x + bounds.width).toBeLessThanOrEqual(
          await page.evaluate(() => document.documentElement.clientWidth),
        )
        await page.screenshot({
          path: path.join(
            output,
            `hover-${inherited ? 'inherited' : 'direct'}-${width}-${dark ? 'dark' : 'light'}.png`,
          ),
        })
        await tooltip.hover()
        await expect(tooltip).toBeVisible()
        await page.keyboard.press('Escape')
        await expect(tooltip).toHaveCount(0)
        await badge.focus()
        await expect(tooltip).toBeVisible()
        // A lower direct assignment can still have a higher effective, linked badge.
        const destination = await badge.getAttribute('href')
        expect(destination).toMatch(/^#classifications\//)
        await page.keyboard.press('Escape')
        await badge.click()
        await expect(page).toHaveURL((url) => url.hash === destination)
        await page.mouse.move(0, 0)
      }
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
    } finally {
      expect(errors).toEqual([])
      await context.close()
    }
  }
})
test('responsive, dark, empty, missing and retry states remain accessible', async ({ browser }) => {
  for (const config of [
    {
      viewport: { width: 390, height: 844 },
      dark: false,
      file: '10-mobile-classification-detail.png',
    },
    {
      viewport: { width: 900, height: 1180 },
      dark: false,
      file: '11-tablet-classification-detail.png',
    },
    {
      viewport: { width: 1440, height: 1000 },
      dark: true,
      file: '12-dark-classification-detail.png',
    },
  ]) {
    const { context, page, errors } = await session(browser, 'reader', config.viewport, config.dark)
    try {
      await detail(page, 'confidential')
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await shot(page, config.file)
    } finally {
      expect(errors).toEqual([])
      await context.close()
    }
  }
  const { context, page, errors } = await session(browser)
  try {
    await page.goto('/#classifications/confidential?q=no-matching-governance-item')
    await expect(page.getByRole('heading', { name: 'Confidential', exact: true })).toBeVisible({
      timeout: 15000,
    })
    await expect(
      page.getByRole('heading', { name: 'No matching items. Try adjusting your filters.' }),
    ).toBeVisible()
    await shot(page, '13-filtered-empty-state.png')
    await page.goto('/#classifications/unclassified')
    await expect(
      page.getByRole('heading', { name: 'Classification not found', exact: true }),
    ).toBeVisible()
    await page.route('**/api/classifications/confidential/entities?**', (route) =>
      route.fulfill({
        status: 503,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Classification discovery temporarily unavailable' }),
      }),
    )
    await page.goto('/#classifications/confidential')
    await expect(page.locator('.search-error')).toContainText(
      'Classification discovery temporarily unavailable',
    )
    await shot(page, '14-api-error-state.png')
    await page.unroute('**/api/classifications/confidential/entities?**')
    await page.getByRole('button', { name: 'Retry', exact: true }).click()
    await expect(page.locator('.universal-result-row').first()).toBeVisible()
  } finally {
    expect(errors).toEqual([])
    await context.close()
  }
})

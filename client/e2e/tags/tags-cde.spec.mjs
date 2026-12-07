import { readFile, mkdir } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'

const fixturePath = process.env.MARKETPLACE_CDE_FIXTURE
const output = path.resolve('../docs/design/implemented/tags-cde')
let fixture
test.skip(!fixturePath, 'requires isolated prepare_cde_ui fixture')

async function session(
  browser,
  role = 'admin',
  viewport = { width: 1440, height: 1000 },
  dark = false,
) {
  // Real scoped sessions keep backend permissions authoritative during every browser interaction.
  const context = await browser.newContext({ viewport, colorScheme: dark ? 'dark' : 'light' })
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
async function detail(page, index = 0) {
  // Wait for both assignment data and its independent permission check before visual capture.
  await page.goto(`/#critical-data-elements/${fixture.cdes[index]}`)
  await expect(page.getByRole('heading', { name: 'Business Term definition' })).toBeVisible()
  await expect(page.locator('.tags-card')).toHaveAttribute('aria-busy', 'false')
}
async function shot(page, name) {
  // Preserve the reference designs; save only browser-rendered pixels as implementation evidence.
  await page.screenshot({
    path: path.join(output, name),
    fullPage: !(await page.locator('dialog[open]').count()),
  })
}
test.beforeAll(async ({ browser }) => {
  // These additions use normal assignment APIs on the explicitly isolated UI fixture, never demo inventory.
  fixture = JSON.parse(await readFile(fixturePath, 'utf8'))
  await mkdir(output, { recursive: true })
  const { context, page } = await session(browser)
  try {
    for (const id of fixture.cdes.slice(0, 12)) {
      const url = `/api/tags/entities/critical_data_element/${id}`
      const existing = await (await page.request.get(url)).json()
      const response = await page.request.patch(url, {
        headers: { 'X-Marketplace-CSRF': '1' },
        data: {
          tag_ids: [
            fixture.tags.GDPR,
            fixture.tags['Customer data'],
            fixture.tags['Critical data'],
          ],
          expected_tag_ids: existing.items.map((tag) => tag.id),
        },
      })
      expect(response.status()).toBe(200)
    }
  } finally {
    await context.close()
  }
})

test('CDE shared card, atomic assignment dialog and read-only authorization', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser)
  try {
    await detail(page)
    const tags = page.locator('.tags-card')
    await expect(tags.getByRole('link')).toHaveCount(3)
    await shot(page, '01-cde-detail-tags-desktop.png')
    await shot(page, '02-cde-detail-multiple-tags.png')
    await detail(page, 12)
    await expect(tags).toContainText('No tags assigned yet.')
    await shot(page, '03-cde-detail-empty.png')
    await detail(page, 1)
    await tags.getByRole('button', { name: 'Manage tags' }).click()
    await expect(page.getByRole('dialog', { name: 'Assign tags' })).toBeVisible()
    await expect(page.getByText('Selected tags (3)')).toBeVisible()
    await page.getByRole('button', { name: 'Cancel', exact: true }).click()
    await expect(page.getByRole('dialog')).toHaveCount(0)
  } finally {
    expect(errors).toEqual([])
    await context.close()
  }
  const steward = await session(browser, 'steward')
  try {
    await detail(steward.page, 1)
    await steward.page.getByRole('button', { name: 'Manage tags' }).click()
    const dialog = steward.page.getByRole('dialog', { name: 'Assign tags' })
    await expect(dialog).toContainText('Customer Analytics')
    await expect(dialog).toContainText('Steward')
    await shot(steward.page, '04-cde-assign-tags-steward.png')
    await dialog.getByRole('searchbox').fill('Finance')
    await dialog.getByRole('checkbox').check()
    await dialog.getByRole('button', { name: 'Save tags' }).click()
    await expect(steward.page.locator('.tags-card')).toContainText('Finance')
    await expect(dialog).toHaveCount(0)
  } finally {
    expect(steward.errors).toEqual([])
    await steward.context.close()
  }
  for (const role of ['reader', 'custodian']) {
    const read = await session(browser, role)
    try {
      await detail(read.page, 1)
      await expect(
        read.page.locator('.tags-card').getByRole('button', { name: 'Manage tags' }),
      ).toHaveCount(0)
      const denied = await read.page.request.post(
        `/api/tags/entities/critical_data_element/${fixture.cdes[1]}`,
        { headers: { 'X-Marketplace-CSRF': '1' }, data: { tag_id: fixture.tags['AI Ready'] } },
      )
      expect(denied.status()).toBe(403)
      if (role === 'reader') await shot(read.page, '05-cde-detail-read-only.png')
    } finally {
      await read.context.close()
    }
  }
})

test('Tag discovery includes CDE grouping, tabs, filters and existing detail routes', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser, 'reader')
  try {
    await detail(page)
    await page.locator('.tags-card').getByRole('link', { name: 'GDPR', exact: true }).click()
    await expect(page).toHaveURL(new RegExp(`#tags/${fixture.tags.GDPR}$`))
    const section = page
      .locator('.search-result-section')
      .filter({ has: page.getByRole('heading', { name: 'Critical data elements (12)' }) })
    await expect(section.locator('.universal-result-row')).toHaveCount(3)
    await shot(page, '06-tag-detail-all-with-cdes.png')
    await shot(page, '09-navigation-from-cde-tag.png')
    await section.getByRole('button', { name: 'View all' }).click()
    await expect(page).toHaveURL(/type=critical-data-elements/)
    await expect(page.locator('.universal-result-row')).toHaveCount(12)
    await shot(page, '07-tag-detail-cde-tab.png')
    const domain = page
      .locator('.search-filter-group')
      .filter({ has: page.getByRole('button', { name: 'Data domain', exact: true }) })
    await domain.getByRole('checkbox').first().check()
    await expect(page.locator('.universal-result-row')).toHaveCount(10)
    await shot(page, '08-tag-detail-cde-filtered.png')
    await page.getByRole('button', { name: 'Clear all', exact: true }).click()
    await expect(page).toHaveURL(new RegExp(`#tags/${fixture.tags.GDPR}$`))
    await page.getByRole('button', { name: 'Critical data elements (12)', exact: true }).click()
    await page.getByRole('link', { name: 'Policy Number', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Business Term definition' })).toBeVisible()
    await expect(page.locator('.tags-card')).toContainText('GDPR')
  } finally {
    expect(errors).toEqual([])
    await context.close()
  }
})

for (const [name, viewport, dark] of [
  ['10-cde-detail-mobile.png', { width: 390, height: 844 }, false],
  ['11-cde-detail-dark.png', { width: 1440, height: 1000 }, true],
  ['12-cde-detail-tablet.png', { width: 900, height: 1100 }, false],
]) {
  test(`responsive shared Tags card ${name}`, async ({ browser }) => {
    // Wide, narrow and themed layouts reuse existing cards and design tokens without special CDE styles.
    const { context, page, errors } = await session(browser, 'admin', viewport, dark)
    try {
      await detail(page)
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      ).toBe(true)
      await shot(page, name)
    } finally {
      expect(errors).toEqual([])
      await context.close()
    }
  })
}

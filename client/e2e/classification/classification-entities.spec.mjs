import { readFile, mkdir } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'
const fixturePath = process.env.MARKETPLACE_CLASSIFICATION_FIXTURE
const output = path.resolve('../docs/design/implemented/classification-entities')
let fixture
test.skip(!fixturePath, 'requires the isolated classification fixture')
test.beforeAll(async () => {
  // Session credentials remain private; every operation uses normal application authorization.
  fixture = JSON.parse(await readFile(fixturePath, 'utf8'))
  await mkdir(output, { recursive: true })
})
async function session(
  browser,
  role = 'admin',
  viewport = { width: 1440, height: 1000 },
  dark = false,
) {
  // Real Vue, API and MySQL fixtures validate permissions without production records or application bypasses.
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
async function shot(page, filename) {
  // Actual browser captures are separate from unchanged reference mockups.
  const impact = page.locator('dialog[open] .classification-impact')
  if (await impact.count()) await expect(impact).toHaveAttribute('aria-busy', 'false')
  await page.mouse.move(0, 0)
  await page.screenshot({
    path: path.join(output, filename),
    fullPage: !(await page.locator('dialog[open]').count()),
  })
}
async function gotoCard(page, route) {
  // Await authoritative classification results, not simply the first page heading.
  await page.goto('/#' + route)
  await expect(page.locator('.classification-card')).toHaveAttribute('aria-busy', 'false')
  await expect(page.locator('.classification-card [data-classification]').first()).toBeVisible()
}

test('CDE, Product and Tag pages reuse classification cards and page-batched badges', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser)
  try {
    await page.goto('/')
    const assignment = await page.request.post(
      `/api/tags/entities/critical_data_element/${fixture.classification.cde}`,
      { headers: { 'X-Marketplace-CSRF': '1' }, data: { tag_id: fixture.tags.GDPR } },
    )
    expect([201, 409]).toContain(assignment.status())
    await gotoCard(page, `critical-data-elements/${fixture.classification.cde}`)
    await expect(page.locator('.classification-card')).toContainText('Criticality is separate')
    await shot(page, '01-cde-detail.png')
    await page.getByRole('button', { name: 'Manage classification', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Manage classification', exact: true })
    await expect(dialog).toBeVisible()
    await expect(dialog.getByRole('radio', { name: /^Confidential/ })).toBeChecked()
    await shot(page, '07-cde-manage-classification.png')
    await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
    await page.goto('/#critical-data-elements')
    await expect(
      page.getByRole('columnheader', { name: 'Classification', exact: true }),
    ).toBeVisible()
    await expect(page.locator('tbody [data-classification="CONFIDENTIAL"]').first()).toBeVisible()
    await expect(page.getByRole('columnheader', { name: 'Criticality', exact: true })).toBeVisible()
    await shot(page, '02-cde-overview.png')
    await gotoCard(page, `products/${fixture.targets.data_product}`)
    await expect(page.locator('.classification-card')).toContainText('do not propagate back')
    await expect(
      page.locator('.data-assets-table [data-classification="CONFIDENTIAL"]').first(),
    ).toBeVisible()
    await shot(page, '03-data-product-detail.png')
    await page.goto('/#products')
    await expect(
      page.getByRole('columnheader', { name: 'Classification', exact: true }),
    ).toBeVisible()
    await expect(page.locator('tbody [data-classification="CONFIDENTIAL"]').first()).toBeVisible()
    await shot(page, '04-data-product-overview.png')
    await gotoCard(page, `tags/${fixture.tags.GDPR}`)
    await expect(page.getByLabel('Current classification propagation')).toContainText(
      'Classification can reach 8 linked entities',
    )
    await expect(page.locator('.search-result-badges [data-classification]')).toHaveCount(3)
    await shot(page, '05-tag-detail.png')
    const manage = page.getByRole('button', { name: 'Manage classification', exact: true })
    await manage.hover()
    const contrast = await manage.evaluate((element) => {
      // Compare rendered hover colors so a missing lazy stylesheet cannot silently reduce legibility.
      const style = getComputedStyle(element)
      const luminance = (color) => {
        const channels = color
          .match(/\d+/g)
          .slice(0, 3)
          .map(Number)
          .map((value) => value / 255)
          .map((value) => (value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4))
        return channels[0] * 0.2126 + channels[1] * 0.7152 + channels[2] * 0.0722
      }
      const first = luminance(style.color)
      const second = luminance(style.backgroundColor)
      return (Math.max(first, second) + 0.05) / (Math.min(first, second) + 0.05)
    })
    expect(contrast).toBeGreaterThanOrEqual(4.5)
    await page.getByRole('button', { name: 'Preview impact', exact: true }).click()
    await expect(dialog).toBeVisible()
    await dialog.getByRole('radio', { name: /^Highly Confidential/ }).check()
    await expect(dialog.getByLabel('Affected entity counts')).toContainText('Data asset: 5')
    await dialog.getByText('View affected entities', { exact: true }).click()
    await shot(page, '08-tag-impact-preview.png')
    await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
    await page.goto('/#admin/domains')
    await page.getByRole('button', { name: 'Manage tags', exact: true }).click()
    const management = page.getByRole('dialog', { name: 'Manage tags', exact: true })
    await expect(
      management.getByRole('columnheader', { name: 'Direct classification' }),
    ).toBeVisible()
    await expect(management.locator('tbody [data-classification="CONFIDENTIAL"]')).toHaveCount(1)
    await expect(
      management.locator('tbody [data-classification="UNCLASSIFIED"]').first(),
    ).toBeVisible()
    await management
      .getByRole('button', { name: 'Manage classification for GDPR', exact: true })
      .scrollIntoViewIfNeeded()
    await shot(page, '06-tag-management.png')
    await management
      .getByRole('button', { name: 'Manage classification for GDPR', exact: true })
      .click()
    await expect(dialog).toBeVisible()
    await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
    await expect(
      management.getByRole('button', { name: 'Manage classification for GDPR', exact: true }),
    ).toBeFocused()
  } finally {
    expect(errors).toEqual([])
    await context.close()
  }
})

test('removal exposes inherited Tags without reversing Asset confidentiality into Products', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser)
  try {
    await gotoCard(page, `products/${fixture.targets.data_product}`)
    await page.getByRole('button', { name: 'Manage classification', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Manage classification', exact: true })
    await expect(
      dialog.getByRole('button', { name: 'Remove direct classification', exact: true }),
    ).toBeVisible()
    await dialog.getByRole('button', { name: 'Remove direct classification', exact: true }).click()
    await dialog.getByRole('button', { name: 'Confirm removal', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    await expect(page.locator('.classification-card')).toContainText('Not assigned')
    await expect(
      page.locator('.classification-card [data-classification="CONFIDENTIAL"]'),
    ).toHaveCount(1)
    await expect(page.locator('.classification-card')).toContainText('Tag: GDPR')
    await shot(page, '09-product-tag-inheritance.png')
    const restored = await page.request.post('/api/classification-assignments', {
      headers: { 'X-Marketplace-CSRF': '1' },
      data: {
        target_type: 'DATA_PRODUCT',
        target_id: fixture.targets.data_product,
        classification_id: fixture.classification.levels.CONFIDENTIAL,
      },
    })
    expect(restored.status()).toBe(201)
  } finally {
    expect(errors).toEqual([])
    await context.close()
  }
})

test('readers see labels without management; narrow and dark views remain usable', async ({
  browser,
}) => {
  for (const config of [
    {
      role: 'reader',
      viewport: { width: 1440, height: 1000 },
      dark: false,
      file: '10-read-only-cde.png',
      route: `critical-data-elements/${fixture.classification.cde}`,
    },
    {
      role: 'admin',
      viewport: { width: 390, height: 844 },
      dark: false,
      file: '11-mobile-tag-detail.png',
      route: `tags/${fixture.tags.GDPR}`,
    },
    {
      role: 'admin',
      viewport: { width: 900, height: 1180 },
      dark: false,
      file: '12-tablet-product-detail.png',
      route: `products/${fixture.targets.data_product}`,
    },
    {
      role: 'admin',
      viewport: { width: 1440, height: 1000 },
      dark: true,
      file: '13-dark-cde-detail.png',
      route: `critical-data-elements/${fixture.classification.cde}`,
    },
  ]) {
    const { context, page, errors } = await session(
      browser,
      config.role,
      config.viewport,
      config.dark,
    )
    try {
      await gotoCard(page, config.route)
      if (config.role === 'reader') {
        await expect(
          page.getByRole('button', { name: 'Manage classification', exact: true }),
        ).toHaveCount(0)
        const denied = await page.request.get(
          `/api/classifications/propagation/TAG/${fixture.tags.GDPR}`,
        )
        expect(denied.status()).toBe(403)
      }
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      ).toBe(true)
      await shot(page, config.file)
    } finally {
      expect(errors).toEqual([])
      await context.close()
    }
  }
})

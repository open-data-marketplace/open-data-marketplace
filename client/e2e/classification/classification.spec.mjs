import { readFile, mkdir } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'
const fixturePath = process.env.MARKETPLACE_CLASSIFICATION_FIXTURE
const output = path.resolve('../docs/design/implemented/classification')
let fixture
test.skip(!fixturePath, 'requires isolated prepare_classification_ui fixture')
test.beforeAll(async () => {
  // Fixture credentials stay outside the repository and authenticate normal API policies.
  fixture = JSON.parse(await readFile(fixturePath, 'utf8'))
  await mkdir(output, { recursive: true })
})
async function session(
  browser,
  role = 'admin',
  viewport = { width: 1440, height: 1000 },
  dark = false,
) {
  // Every screenshot uses the actual Vue app and authorized isolated MySQL records.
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
async function detail(page, id) {
  // Wait for the complete shared parent/column batch before reading or capturing badges.
  await page.goto(`/#assets/${id}`)
  await expect(page.locator('.classification-card')).toHaveAttribute('aria-busy', 'false')
  await expect(page.locator('.classification-card [data-classification]').first()).toBeVisible()
}
async function shot(page, filename) {
  // References remain unchanged; only browser-rendered output belongs in implemented/.
  await page.screenshot({
    path: path.join(output, filename),
    fullPage: !(await page.locator('dialog[open]').count()),
  })
}

test('database, table, column and overview share server-resolved classification badges', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser)
  try {
    const ids = fixture.classification
    await detail(page, ids.database)
    await expect(page.locator('.classification-card')).toContainText(
      'descendant tables and columns',
    )
    await shot(page, '01-database-detail.png')
    await detail(page, ids.table)
    await expect(page.locator('.asset-detail-hero__badges [data-classification]')).toHaveAttribute(
      'data-classification',
      'CONFIDENTIAL',
    )
    await expect(page.locator('.asset-detail-columns tbody tr')).toHaveCount(5)
    await expect(
      page.locator('.asset-detail-columns [data-classification="HIGHLY_CONFIDENTIAL"]'),
    ).toHaveCount(1)
    await expect(
      page.locator('.asset-detail-columns [data-classification="CONFIDENTIAL"]'),
    ).toHaveCount(4)
    await expect(page.locator('.classification-card')).toContainText('Database: Customer Analytics')
    await shot(page, '02-table-detail.png')
    await page
      .locator('.classification-card')
      .getByRole('button', { name: 'View inheritance', exact: true })
      .click()
    await expect(page.locator('.classification-sources__path').first()).toBeVisible()
    await shot(page, '11-inheritance-paths.png')
    await detail(page, ids.columns[1])
    await expect(page.locator('.classification-card')).toContainText('Not assigned')
    await expect(page.locator('.asset-detail-hero__badges [data-classification]')).toHaveAttribute(
      'data-classification',
      'CONFIDENTIAL',
    )
    await shot(page, '03-column-inherited-detail.png')
    await page.goto('/#assets')
    await expect(
      page.getByRole('columnheader', { name: 'Classification', exact: true }),
    ).toBeVisible()
    await expect(page.locator('.assets-browse__table [data-classification]').first()).toBeVisible()
    await expect(
      page.locator('.assets-browse__table [data-classification="UNCLASSIFIED"]').first(),
    ).toBeVisible()
    await shot(page, '04-assets-overview.png')
  } finally {
    expect(errors).toEqual([])
    await context.close()
  }
})

test('administrator previews, updates, creates and removes a direct decision', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser)
  try {
    await detail(page, fixture.classification.table)
    await page.getByRole('button', { name: 'Manage classification', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Manage classification' })
    await expect(dialog).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(dialog).toHaveCount(0)
    await expect(
      page.getByRole('button', { name: 'Manage classification', exact: true }),
    ).toBeFocused()
    await page.getByRole('button', { name: 'Manage classification', exact: true }).click()
    await expect(dialog.getByRole('radio', { name: /^Internal/ })).toBeChecked()
    await expect(
      dialog.getByText('0 entities would change effective classification.'),
    ).toBeVisible()
    await shot(page, '05-manage-classification-dialog.png')
    await dialog.getByRole('radio', { name: /^Highly Confidential/ }).check()
    await expect(
      dialog.getByText('5 entities would change effective classification.'),
    ).toBeVisible()
    await dialog.getByRole('button', { name: 'Save classification', exact: true }).hover()
    await expect(
      dialog.getByRole('button', { name: 'Save classification', exact: true }),
    ).toHaveCSS('color', 'rgb(255, 255, 255)')
    await shot(page, '06-classification-impact-preview.png')
    await dialog.getByRole('radio', { name: /^Public/ }).check()
    await expect(
      dialog.getByText('0 entities would change effective classification.'),
    ).toBeVisible()
    await dialog.getByRole('button', { name: 'Save classification', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    await expect(page.locator('.classification-card [data-classification="PUBLIC"]')).toBeVisible()
    await expect(page.locator('.asset-detail-hero__badges [data-classification]')).toHaveAttribute(
      'data-classification',
      'CONFIDENTIAL',
    )
    await page.getByRole('button', { name: 'Manage classification', exact: true }).click()
    await dialog.getByRole('radio', { name: /^Internal/ }).check()
    await dialog.getByRole('button', { name: 'Save classification', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    await detail(page, fixture.classification.sandbox)
    await expect(
      page.locator('.classification-card [data-classification="UNCLASSIFIED"]'),
    ).toBeVisible()
    await shot(page, '12-unclassified-detail.png')
    await page.getByRole('button', { name: 'Manage classification', exact: true }).click()
    await dialog.getByRole('radio', { name: /^Internal/ }).check()
    await expect(dialog.getByText('1 entity would change effective classification.')).toBeVisible()
    await dialog.getByRole('button', { name: 'Save classification', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    await expect(page.locator('.asset-detail-hero__badges [data-classification]')).toHaveAttribute(
      'data-classification',
      'INTERNAL',
    )
    await page.getByRole('button', { name: 'Manage classification', exact: true }).click()
    await dialog.getByRole('button', { name: 'Remove direct classification', exact: true }).click()
    await dialog.getByRole('button', { name: 'Confirm removal', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    await expect(page.locator('.asset-detail-hero__badges [data-classification]')).toHaveAttribute(
      'data-classification',
      'UNCLASSIFIED',
    )
  } finally {
    expect(errors).toEqual([])
    await context.close()
  }
})

test('read-only, mobile, tablet and dark layouts retain accessible classification metadata', async ({
  browser,
}) => {
  for (const [name, role, viewport, dark] of [
    ['07-mobile-table-detail.png', 'admin', { width: 390, height: 844 }, false],
    ['08-tablet-table-detail.png', 'admin', { width: 900, height: 1180 }, false],
    ['09-dark-table-detail.png', 'admin', { width: 1440, height: 1000 }, true],
    ['10-read-only-table-detail.png', 'reader', { width: 1440, height: 1000 }, false],
  ]) {
    const { context, page, errors } = await session(browser, role, viewport, dark)
    try {
      await detail(page, fixture.classification.table)
      if (role === 'reader') {
        await expect(
          page.getByRole('button', { name: 'Manage classification', exact: true }),
        ).toHaveCount(0)
        const denied = await page.request.post('/api/classification-assignments', {
          headers: { 'X-Marketplace-CSRF': '1' },
          data: {
            target_type: 'DATA_ASSET',
            target_id: fixture.classification.sandbox,
            classification_id: fixture.classification.levels.PUBLIC,
          },
        })
        expect(denied.status()).toBe(403)
      }
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      ).toBeTruthy()
      await shot(page, name)
      if (viewport.width === 390) {
        await page.getByRole('button', { name: 'Manage classification', exact: true }).click()
        await expect(page.getByRole('dialog', { name: 'Manage classification' })).toBeVisible()
        await expect(page.getByRole('button', { name: 'Cancel', exact: true })).toBeVisible()
        await shot(page, '14-mobile-manage-dialog.png')
        await page.getByRole('button', { name: 'Cancel', exact: true }).click()
      }
    } finally {
      expect(errors).toEqual([])
      await context.close()
    }
  }
})

test('changing Tags refreshes inherited classification and request errors remain explicit', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser)
  try {
    await detail(page, fixture.classification.sandbox)
    await page.getByRole('button', { name: 'Manage tags', exact: true }).click()
    const tags = page.getByRole('dialog', { name: 'Assign tags' })
    await tags.getByRole('checkbox', { name: /GDPR/ }).check()
    await tags.getByRole('button', { name: 'Save tags', exact: true }).click()
    await expect(tags).toHaveCount(0)
    await expect(page.locator('.asset-detail-hero__badges [data-classification]')).toHaveAttribute(
      'data-classification',
      'CONFIDENTIAL',
    )
    await page.getByRole('button', { name: 'Manage tags', exact: true }).click()
    await tags.getByRole('checkbox', { name: /GDPR/ }).uncheck()
    await tags.getByRole('button', { name: 'Save tags', exact: true }).click()
    await expect(tags).toHaveCount(0)
    await expect(page.locator('.asset-detail-hero__badges [data-classification]')).toHaveAttribute(
      'data-classification',
      'UNCLASSIFIED',
    )
    // Transport failure is isolated to this browser; no application authorization is bypassed.
    await page.route('**/api/classifications/effective/batch', (route) =>
      route.fulfill({
        status: 503,
        contentType: 'application/json',
        body: '{"detail":"Classification temporarily unavailable."}',
      }),
    )
    await page.reload()
    await expect(page.locator('.classification-card [role="alert"]')).toContainText(
      'temporarily unavailable',
    )
    await expect(page.locator('.asset-detail-hero__badges [data-classification]')).toHaveCount(0)
    await shot(page, '13-classification-error.png')
    await page.unroute('**/api/classifications/effective/batch')
    await page.getByRole('button', { name: 'Retry classification', exact: true }).click()
    await expect(
      page.locator('.classification-card [data-classification="UNCLASSIFIED"]'),
    ).toBeVisible()
  } finally {
    expect(errors).toEqual([])
    await context.close()
  }
})

test('a concurrent administrator edit requires explicit reload before another save', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser)
  let reviewed
  try {
    await detail(page, fixture.classification.table)
    const query = `/api/classification-assignments?target_type=DATA_ASSET&target_id=${fixture.classification.table}`
    reviewed = (await (await page.request.get(query)).json()).items[0]
    await page.getByRole('button', { name: 'Manage classification', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Manage classification' })
    await dialog.getByRole('radio', { name: /^Public/ }).check()
    // An independent permitted request advances the row version after this dialog reviewed it.
    const concurrent = await page.request.patch(`/api/classification-assignments/${reviewed.id}`, {
      headers: { 'X-Marketplace-CSRF': '1', 'If-Match': `"${reviewed.row_version}"` },
      data: { classification_id: fixture.classification.levels.PUBLIC },
    })
    expect(concurrent.status()).toBe(200)
    await dialog.getByRole('button', { name: 'Save classification', exact: true }).click()
    await expect(dialog.getByRole('alert')).toContainText('assignment changed')
    await expect(dialog.getByRole('radio', { name: /^Public/ })).toBeChecked()
    await shot(page, '15-concurrent-edit-conflict.png')
    await dialog.getByRole('button', { name: 'Reload classification', exact: true }).click()
    await expect(dialog.getByText('Current direct assignment: Public')).toBeVisible()
    await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  } finally {
    // Restore only this explicitly isolated test assignment through the same checked API.
    if (reviewed) {
      const current = (
        await (
          await page.request.get(
            `/api/classification-assignments?target_type=DATA_ASSET&target_id=${fixture.classification.table}`,
          )
        ).json()
      ).items[0]
      const restored = await page.request.patch(`/api/classification-assignments/${current.id}`, {
        headers: { 'X-Marketplace-CSRF': '1', 'If-Match': `"${current.row_version}"` },
        data: { classification_id: reviewed.classification_id },
      })
      expect(restored.status()).toBe(200)
    }
    expect(errors).toEqual([])
    await context.close()
  }
})

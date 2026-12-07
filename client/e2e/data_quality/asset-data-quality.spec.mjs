import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

// This read-only suite deliberately uses the development demonstration catalogue.
test.skip(
  process.env.ASSET_QUALITY_LIVE !== '1',
  'Requires the seeded local development application',
)
const screenshots = '../test-results/asset-quality-detail/live'

async function seedAsset(request, rag) {
  const response = await request.get(
    `/api/public/data-quality/overview?rag_status=${rag}&limit=100`,
  )
  expect(response.ok()).toBeTruthy()
  const body = await response.json()
  const item = body.items.find((row) => rag !== 'unknown' || row.active_checks === 0)
  expect(item, `Seeded ${rag} Asset must exist`).toBeTruthy()
  return item
}

for (const rag of ['green', 'amber', 'red', 'unknown']) {
  test(`public Asset quality ${rag}: responsive layout, history and navigation`, async ({
    page,
    request,
  }) => {
    const item = await seedAsset(request, rag)
    const id = item.asset.id
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    const qualityReads = []
    page.on('request', (request) => {
      if (
        request.url().includes('/data-quality') &&
        !request.url().includes('/data-quality/aggregate')
      )
        qualityReads.push(request.url())
    })
    await page.goto(`/#assets/${id}`)
    await expect(page.getByRole('tab', { name: 'Overview', exact: true })).toBeVisible({
      timeout: 15_000,
    })
    expect(qualityReads).toHaveLength(0)
    await page.getByRole('tab', { name: 'Data quality', exact: true }).click()
    await expect(page).toHaveURL(new RegExp(`#assets/${id}\\?tab=data-quality`))
    await expect(page.getByRole('heading', { name: 'Quality checks', exact: true })).toBeVisible()
    await expect(page.getByText('Loading quality checks…')).toHaveCount(0)
    await expect(page.getByText('Loading quality trend…')).toHaveCount(0)
    await expect(page.getByText('Loading current quality…')).toHaveCount(0)
    await expect(page.getByText('Loading recent executions…')).toHaveCount(0)
    await expect(page.getByRole('alert')).toHaveCount(0)
    if (rag === 'unknown') {
      await expect(page.locator('.asset-quality__score')).toContainText('Not assessed')
      await expect(page.getByRole('progressbar')).toHaveCount(0)
      await expect(
        page.getByText('No active quality checks are configured in this scope.').first(),
      ).toBeVisible()
    } else {
      const aggregateResponse = await request.get(`/api/public/assets/${id}/data-quality/aggregate`)
      expect(aggregateResponse.ok()).toBeTruthy()
      const effective = await aggregateResponse.json()
      await expect(
        page.locator('.asset-quality__hierarchy').getByRole('progressbar'),
      ).toHaveAttribute('aria-valuenow', String(Number(effective.score)))
      await page.locator('#asset-quality-outcome').click()
      await page.getByRole('option', { name: 'Failed', exact: true }).click()
      await expect(page.locator('#asset-quality-outcome')).toContainText('Failed')
      await page.getByRole('button', { name: 'Clear all', exact: true }).click()
      await expect(page.getByText('Loading quality checks…')).toHaveCount(0)
      await page.getByRole('button', { name: 'View history →', exact: true }).click()
      await expect(page.getByText('Loading assessment history…')).toHaveCount(0)
      await expect(page.getByRole('table', { name: 'Persisted assessment history' })).toBeVisible()
      await page.locator('details.asset-quality__card > summary').click()
    }
    await mkdir(screenshots, { recursive: true })
    for (const [width, height] of [
      [1440, 1000],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      for (const theme of ['light', 'dark']) {
        await page.evaluate((theme) => {
          document.documentElement.dataset.theme = theme
          localStorage.setItem('theme', theme)
        }, theme)
        await page.evaluate(() => scrollTo(0, 0))
        await page.getByRole('tab', { name: 'Data quality', exact: true }).scrollIntoViewIfNeeded()
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
          true,
        )
        await page.screenshot({
          path: `${screenshots}/2026-10-28-asset-quality-${rag}-${width}-${theme}.png`,
          fullPage: true,
        })
      }
    }
    await page.setViewportSize({ width: 1440, height: 1000 })
    await page.evaluate(() => {
      document.documentElement.dataset.theme = 'light'
    })
    if (rag !== 'unknown') {
      await page
        .getByRole('table', { name: 'Current quality checks and recent observed results' })
        .first()
        .locator('tbody .asset-quality__link')
        .first()
        .click()
      const dialog = page.getByRole('dialog')
      await expect(dialog).toBeVisible()
      await expect(
        dialog.getByRole('heading', { name: 'Recent results', exact: true }),
      ).toBeVisible()
      await expect(dialog.getByText('Loading check history…')).toHaveCount(0)
      await dialog.screenshot({
        path: `${screenshots}/2026-10-28-asset-quality-${rag}-check-history.png`,
      })
      await page.keyboard.press('Escape')
      await expect(dialog).toHaveCount(0)
    }
    const readsBeforeTabChange = qualityReads.length
    await page.getByRole('tab', { name: 'Ownership', exact: true }).click()
    await expect(page.getByRole('tab', { name: 'Ownership', exact: true })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    await page.getByRole('tab', { name: 'Data quality', exact: true }).click()
    expect(qualityReads.length).toBe(readsBeforeTabChange)
    await page.reload()
    await expect(page.getByRole('tab', { name: 'Data quality', exact: true })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    await expect(page.getByRole('heading', { name: 'Quality checks', exact: true })).toBeVisible()
    expect(errors).toEqual([])
  })
}

test('Asset quality keeps a failed checks request separate and supports retry', async ({
  page,
  request,
}) => {
  const item = await seedAsset(request, 'green')
  await page.route('**/data-quality/checks?**', (route) =>
    route.fulfill({ status: 503, json: { detail: 'Quality checks temporarily unavailable' } }),
  )
  await page.goto(`/#assets/${item.asset.id}?tab=data-quality`)
  await expect(
    page.getByRole('button', { name: 'Retry quality checks', exact: true }),
  ).toBeVisible()
  await expect(page.locator('.asset-quality__hierarchy').getByRole('progressbar')).toBeVisible()
  await page.unroute('**/data-quality/checks?**')
  await page.getByRole('button', { name: 'Retry quality checks', exact: true }).click()
  await expect(
    page.getByRole('table', { name: 'Current quality checks and recent observed results' }).first(),
  ).toBeVisible()
})

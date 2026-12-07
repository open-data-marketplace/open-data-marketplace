import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

test.skip(process.env.ASSET_QUALITY_LIVE !== '1', 'Requires local seeded development catalogue')
const screenshots = '../docs/design/layout-audit'

async function seed(page, request, rag) {
  const response = await request.get(
    `/api/public/data-quality/overview?rag_status=${rag}&limit=100`,
  )
  expect(response.ok()).toBeTruthy()
  const body = await response.json()
  const item =
    (rag === 'red' && body.items.find((row) => row.asset.name === 'asset_attribute_type')) ||
    body.items.find((row) => rag !== 'unknown' || row.active_checks === 0)
  expect(item).toBeTruthy()
  await page.goto(`/#data-quality?quality=${rag}`)
  const trigger = page.getByRole('button', {
    name: `Explain data quality for ${item.asset.name}:`,
    exact: false,
  })
  await expect(trigger).toBeVisible({ timeout: 15_000 })
  return { item, trigger }
}

for (const rag of ['red', 'amber', 'green', 'unknown']) {
  test(`Actual ${rag} evidence: delayed hover, viewport placement, themes, pointer retention and navigation`, async ({
    page,
    request,
  }) => {
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    const { item, trigger } = await seed(page, request, rag)
    const reads = []
    page.on('request', (request) => {
      if (request.url().includes('/score-details')) reads.push(request.url())
    })
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.mouse.move(0, 0)
    await trigger.hover()
    await page.waitForTimeout(100)
    await expect(page.getByRole('dialog')).toHaveCount(0)
    const panel = page.getByRole('dialog')
    await expect(panel).toBeVisible()
    await expect(panel.getByRole('status')).toHaveCount(0)
    const response = await request.get(
      `/api/public/data-quality/assets/${item.asset.id}/score-details`,
    )
    const evidence = await response.json()
    await expect(panel).toContainText(`${evidence.passed_checks} Passed`)
    await expect(panel).toContainText(`${evidence.warned_checks} Warnings`)
    await expect(panel).toContainText(`${evidence.failed_checks} Failed`)
    expect(await panel.getByRole('listitem').count()).toBe(Math.min(5, evidence.total_checks))
    if (item.score === null) await expect(panel.getByRole('progressbar')).toHaveCount(0)
    else
      await expect(panel.getByRole('progressbar')).toHaveAttribute(
        'aria-valuenow',
        String(Number(evidence.score)),
      )
    const badge = await trigger.boundingBox()
    const floating = await panel.boundingBox()
    expect(floating.width).toBe(460)
    expect(floating.x).toBeGreaterThanOrEqual(16)
    expect(floating.x + floating.width).toBeLessThanOrEqual(1440 - 16)
    expect(floating.y).toBeGreaterThanOrEqual(16)
    expect(floating.y + floating.height).toBeLessThanOrEqual(900 - 14)
    const arrow = await panel.locator('.dq-score-popover__arrow').boundingBox()
    expect(Math.abs(arrow.x + arrow.width / 2 - (badge.x + badge.width / 2))).toBeLessThan(2)
    // Cross the real gap into the panel, then wait beyond its close delay.
    await panel.hover()
    await page.waitForTimeout(300)
    await expect(panel).toBeVisible()
    await mkdir(screenshots, { recursive: true })
    for (const [width, height] of [
      [1440, 900],
      [1920, 1080],
      [768, 1024],
    ]) {
      await page.setViewportSize({ width, height })
      await trigger.hover()
      await expect(panel).toBeVisible()
      for (const theme of ['light', 'dark']) {
        await page.evaluate((theme) => {
          document.documentElement.dataset.theme = theme
        }, theme)
        await page.screenshot({
          path: `${screenshots}/2026-10-28-quality-popover-${rag}-${width}-${theme}.png`,
        })
      }
    }
    await page.keyboard.press('Escape')
    await expect(panel).toHaveCount(0)
    await expect(trigger).toBeFocused()
    await trigger.press('Enter')
    await expect(panel).toBeVisible()
    await expect(panel).toBeFocused()
    expect(reads).toHaveLength(1)
    await page.keyboard.press('Tab')
    await expect(panel.getByRole('link', { name: 'View all checks' })).toBeFocused()
    await page.keyboard.press('Enter')
    await expect(page).toHaveURL(new RegExp(`#assets/${item.asset.id}\\?tab=data-quality`))
    await expect(page.getByRole('tab', { name: 'Data quality', exact: true })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    await expect(panel).toHaveCount(0)
    expect(errors).toEqual([])
  })
}

test('Flips near the top, shifts at right edge, anchors above near the bottom and only opens one panel', async ({
  page,
  request,
}) => {
  const { trigger } = await seed(page, request, 'red')
  await page.setViewportSize({ width: 1024, height: 768 })
  await trigger.scrollIntoViewIfNeeded()
  await trigger.evaluate((element) => {
    window.scrollBy(0, element.getBoundingClientRect().top - 100)
  })
  await trigger.hover()
  const panel = page.getByRole('dialog')
  await expect(panel).toHaveAttribute('data-placement', 'below')
  await expect(panel.getByRole('status')).toHaveCount(0)
  let box = await panel.boundingBox()
  expect(box.x + box.width).toBeLessThanOrEqual(1008)
  await page.screenshot({ path: `${screenshots}/2026-10-28-quality-popover-edge.png` })
  await page.keyboard.press('Escape')
  await page.setViewportSize({ width: 1440, height: 900 })
  await trigger.evaluate((element) => {
    window.scrollBy(0, element.getBoundingClientRect().top - 840)
  })
  await trigger.hover()
  await expect(panel).toHaveAttribute('data-placement', 'above')
  box = await panel.boundingBox()
  expect(box.y + box.height).toBeLessThan(900)
  await page.screenshot({ path: `${screenshots}/2026-10-28-quality-popover-bottom.png` })
  const other = page.locator('.dq-score-trigger').nth(1)
  await other.hover()
  await expect(page.getByRole('dialog')).toHaveCount(1)
  await expect(other).toHaveAttribute('aria-expanded', 'true')
  await page.mouse.move(0, 0)
  await page.locator('body').click({ position: { x: 1, y: 1 } })
  await expect(panel).toHaveCount(0)
})

test('Loading, error and retry keep the explanation open', async ({ page, request }) => {
  const { item, trigger } = await seed(page, request, 'red')
  let release
  const pending = new Promise((resolve) => {
    release = resolve
  })
  let requests = 0
  await page.route(`**/data-quality/assets/${item.asset.id}/score-details?**`, async (route) => {
    requests += 1
    if (requests === 1) {
      await pending
      return route.fulfill({ status: 503, json: { detail: 'Temporarily unavailable' } })
    }
    return route.continue()
  })
  await trigger.hover()
  const panel = page.getByRole('dialog')
  await expect(panel.getByRole('status')).toContainText('Loading current check results')
  release()
  await expect(panel.getByRole('alert')).toContainText('could not be loaded')
  await panel.getByRole('button', { name: 'Retry' }).click()
  await expect(panel.getByRole('list')).toBeVisible()
  expect(requests).toBe(2)
})

test('Touch opens, outside tap closes and Space activation retains visible focus', async ({
  browser,
  request,
}, testInfo) => {
  const context = await browser.newContext({
    baseURL: testInfo.project.use.baseURL,
    viewport: { width: 390, height: 844 },
    hasTouch: true,
    isMobile: true,
  })
  const page = await context.newPage()
  try {
    const response = await request.get('/api/public/data-quality/overview?rag_status=red&limit=1')
    const item = (await response.json()).items[0]
    await page.goto('/#data-quality?quality=red')
    const trigger = page.getByRole('button', {
      name: `Explain data quality for ${item.asset.name}:`,
      exact: false,
    })
    await trigger.tap()
    const panel = page.getByRole('dialog')
    await expect(panel).toBeVisible()
    await expect(panel.getByRole('status')).toHaveCount(0)
    const box = await panel.boundingBox()
    expect(box.x).toBeGreaterThanOrEqual(16)
    expect(box.x + box.width).toBeLessThanOrEqual(374)
    expect(box.y + box.height).toBeLessThanOrEqual(830)
    await page.screenshot({ path: `${screenshots}/2026-10-28-quality-popover-touch.png` })
    await page.touchscreen.tap(2, 2)
    await expect(panel).toHaveCount(0)
    await trigger.focus()
    await trigger.press('Space')
    await expect(panel).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(trigger).toBeFocused()
    expect(await trigger.evaluate((element) => getComputedStyle(element).outlineStyle)).not.toBe(
      'none',
    )
    await trigger.tap()
    const allChecks = panel.getByRole('link', { name: 'View all checks' })
    await allChecks.scrollIntoViewIfNeeded()
    await expect(allChecks).toBeInViewport()
    await allChecks.tap()
    await expect(page).toHaveURL(new RegExp(`#assets/${item.asset.id}\\?tab=data-quality`))
  } finally {
    await context.close()
  }
})

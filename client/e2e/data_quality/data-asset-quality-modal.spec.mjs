import { test, expect } from '../fixtures/browser.mjs'

test.skip(process.env.ASSET_QUALITY_LIVE !== '1', 'Requires local seeded development catalogue')
const screenshots = '../docs/design/layout-audit'
const names = { red: 'marketplace_activity', amber: 'glossary', green: 'relationship_type' }
const score = (value) =>
  value === null
    ? 'Not assessed'
    : `${new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 }).format(Number(value))}%`

async function selected(page, request, rag = 'red') {
  const response = await request.get('/api/public/data-products/7/assets')
  expect(response.ok()).toBeTruthy()
  const { items } = await response.json()
  const asset = items.find((item) => item.asset.name === names[rag])
  expect(asset).toBeTruthy()
  const evidence = await request.get(
    `/api/public/data-quality/assets/${asset.asset.id}/score-details`,
  )
  expect(evidence.ok()).toBeTruthy()
  await page.goto('/#products/7')
  const trigger = page.getByRole('button', { name: `View Data Quality for ${names[rag]}` })
  await expect(trigger).toBeVisible()
  return { asset, evidence: await evidence.json(), trigger }
}

for (const rag of ['red', 'amber', 'green']) {
  test(`Selected ${rag} Asset evidence, identity, responsive themes, native focus and navigation`, async ({
    page,
    request,
  }) => {
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.setViewportSize({ width: 1440, height: 900 })
    const { asset, evidence, trigger } = await selected(page, request, rag)
    const productScore = await page.locator('.data-quality-card__score').innerText()
    const reads = []
    page.on('request', (req) => {
      if (req.url().includes('score-details')) reads.push(req.url())
    })
    await trigger.focus()
    await trigger.press('Enter')
    const dialog = page.getByRole('dialog', { name: names[rag], exact: true })
    await expect(dialog.getByRole('table')).toBeVisible()
    await expect(dialog.getByRole('button', { name: `Close ${names[rag]}` })).toBeFocused()
    await page.keyboard.press('Tab')
    await expect(dialog.getByRole('link')).toBeFocused()
    await page.keyboard.press('Shift+Tab')
    await expect(dialog.getByRole('button', { name: `Close ${names[rag]}` })).toBeFocused()
    await page.locator('.data-quality-card__link').evaluate((element) => element.focus())
    await expect(dialog.getByRole('button', { name: `Close ${names[rag]}` })).toBeFocused()
    await expect(dialog.locator('.asset-quality-modal__score')).toContainText(score(evidence.score))
    expect(await dialog.getByRole('row').count()).toBe(evidence.checks.length + 1)
    expect(await dialog.locator('tbody td:first-child').allTextContents()).toEqual(
      evidence.checks.map((check) => check.name),
    )
    await expect(dialog.locator('.asset-quality-modal__metrics')).toContainText(
      `${evidence.total_checks}`,
    )
    await expect(dialog.locator('.asset-quality-modal__metrics')).toContainText(
      score(evidence.coverage),
    )
    await expect(dialog.getByRole('link')).toHaveAttribute(
      'href',
      `#assets/${asset.asset.id}?tab=data-quality`,
    )
    await expect(dialog).toContainText('Physical path unavailable')
    expect(reads).toHaveLength(1)
    for (const [width, height] of rag === 'red'
      ? [
          [1440, 900],
          [1920, 1080],
          [1190, 768],
          [1024, 768],
          [768, 1024],
          [390, 844],
        ]
      : [[1440, 900]]) {
      await page.setViewportSize({ width, height })
      for (const theme of ['light', 'dark']) {
        await page.evaluate((theme) => {
          document.documentElement.dataset.theme = theme
        }, theme)
        const bounds = await dialog.boundingBox()
        expect(bounds.width).toBeLessThanOrEqual(width - 30)
        expect(bounds.height).toBeLessThanOrEqual(height - 22)
        expect(bounds.x).toBeGreaterThanOrEqual(15)
        await expect(dialog.getByRole('link')).toBeVisible()
        expect((await dialog.getByRole('link').boundingBox()).height).toBeLessThanOrEqual(64)
        expect(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)
        expect(
          await dialog
            .locator('.tag-dialog__body')
            .evaluate((el) => el.scrollWidth <= el.clientWidth),
        ).toBe(true)
        await page.screenshot({
          path: `${screenshots}/2026-10-28-asset-quality-modal-${rag}-${width}-${theme}.png`,
        })
      }
    }
    await page.keyboard.press('Escape')
    await expect(dialog).toHaveCount(0)
    await expect(trigger).toBeFocused()
    expect(await page.locator('.data-quality-card__score').innerText()).toBe(productScore)
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.getByRole('tab', { name: 'Data assets', exact: true }).click()
    await page.getByRole('button', { name: `View Data Quality for ${names[rag]}` }).click()
    await expect(dialog.getByRole('table')).toBeVisible()
    await page.mouse.click(10, 10)
    await expect(dialog).toHaveCount(0)
    await page.getByRole('button', { name: `View Data Quality for ${names[rag]}` }).click()
    await dialog.getByRole('link').click()
    await expect(page).toHaveURL(new RegExp(`#assets/${asset.asset.id}\\?tab=data-quality`))
    await expect(page.getByRole('tab', { name: 'Data quality', exact: true })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    await expect(dialog).toHaveCount(0)
    expect(errors).toEqual([])
  })
}

test('Loading, retry, close, absent checks and missing evidence never show fabricated scores', async ({
  page,
  request,
}) => {
  const { trigger, evidence } = await selected(page, request)
  let release
  await page.route('**/data-quality/assets/*/score-details*', async (route) => {
    await new Promise((resolve) => {
      release = resolve
    })
    await route.fulfill({ json: evidence })
  })
  await trigger.click()
  let dialog = page.getByRole('dialog', { name: names.red, exact: true })
  await expect(dialog.getByRole('status')).toBeVisible()
  await dialog.getByRole('button', { name: `Close ${names.red}` }).click()
  await expect(dialog).toHaveCount(0)
  const completed = page.waitForResponse((response) => response.url().includes('score-details'))
  release()
  await completed
  await expect(dialog).toHaveCount(0)
  await page.unroute('**/data-quality/assets/*/score-details*')
  let mode = 'error'
  await page.route('**/data-quality/assets/*/score-details*', async (route) => {
    if (mode === 'error')
      return route.fulfill({ status: 503, json: { detail: 'Temporarily unavailable' } })
    const absent = mode === 'empty'
    await route.fulfill({
      json: {
        ...evidence,
        score: null,
        rag_status: 'unknown',
        coverage: '0',
        passed_checks: 0,
        warned_checks: 0,
        failed_checks: 0,
        error_checks: absent ? 0 : 1,
        missing_checks: absent ? 0 : 2,
        total_checks: absent ? 0 : 3,
        latest_execution_at: null,
        checks: absent
          ? []
          : evidence.checks.map((check, index) => ({
              ...check,
              outcome: index ? 'not_evaluated' : 'error',
              result: null,
            })),
      },
    })
  })
  await trigger.click()
  dialog = page.getByRole('dialog', { name: names.red, exact: true })
  await expect(dialog.getByRole('alert')).toContainText('could not be loaded')
  await page.screenshot({ path: `${screenshots}/2026-10-28-asset-quality-modal-error.png` })
  mode = 'empty'
  await dialog.getByRole('button', { name: 'Retry Asset quality' }).click()
  await expect(dialog).toContainText('No Data Quality Checks configured.')
  await expect(dialog.getByRole('progressbar')).toHaveCount(0)
  await expect(dialog.locator('.asset-quality-modal__score')).not.toContainText('0%')
  await page.screenshot({ path: `${screenshots}/2026-10-28-asset-quality-modal-empty.png` })
  await page.keyboard.press('Escape')
  mode = 'missing'
  await trigger.click()
  await expect(dialog).toContainText('1 technical execution errors')
  await expect(dialog).toContainText('Not evaluated')
  await expect(dialog.getByRole('progressbar')).toHaveCount(0)
  await page.screenshot({ path: `${screenshots}/2026-10-28-asset-quality-modal-missing.png` })
})

test('Bounded pagination, metadata units and switching Assets do not mix evidence', async ({
  page,
  request,
}) => {
  const { trigger, evidence } = await selected(page, request)
  const checks = Array.from({ length: 7 }, (_, index) => ({
    ...evidence.checks[0],
    id: index + 100,
    name: `Check ${index + 1}`,
    outcome: index === 0 ? 'fail' : 'pass',
    result: {
      ...evidence.checks[0].result,
      measured_value: index === 0 ? '1084232' : '91.2',
      measured_value_json: index === 0 ? { unit: 'rows' } : { unit: 'percent' },
      threshold_json:
        index === 0 ? { minimum: 1000000, unit: 'rows' } : { minimum: 95, unit: 'percent' },
    },
  }))
  const offsets = []
  await page.route('**/data-quality/assets/*/score-details*', async (route) => {
    const offset = Number(new URL(route.request().url()).searchParams.get('offset') || 0)
    offsets.push(offset)
    await route.fulfill({
      json: { ...evidence, total_checks: 7, offset, checks: checks.slice(offset, offset + 5) },
    })
  })
  await trigger.click()
  const dialog = page.getByRole('dialog', { name: names.red, exact: true })
  await expect(dialog.locator('tbody tr')).toHaveCount(5)
  await expect(dialog.locator('tbody tr').first()).toContainText('1,084,232 rows')
  await expect(dialog.locator('tbody tr').first()).toContainText('Minimum 1000000 rows')
  await dialog.getByRole('button', { name: 'Next checks' }).click()
  await expect(dialog.locator('tbody tr')).toHaveCount(2)
  await expect(dialog).toContainText('6–7 of 7')
  await expect(dialog.getByRole('button', { name: 'Next checks' })).toBeDisabled()
  await page.screenshot({ path: `${screenshots}/2026-10-28-asset-quality-modal-paged.png` })
  await dialog.getByRole('button', { name: 'Previous checks' }).click()
  await expect(dialog.locator('tbody tr')).toHaveCount(5)
  expect(offsets).toEqual([0, 5, 0])
  await page.keyboard.press('Escape')
  await page.unroute('**/data-quality/assets/*/score-details*')
  await page.getByRole('button', { name: `View Data Quality for ${names.green}` }).click()
  const green = page.getByRole('dialog', { name: names.green, exact: true })
  await expect(green.locator('.asset-quality-modal__score')).toContainText('100%')
  await expect(green).not.toContainText('Check 1')
  await expect(green).not.toContainText('Next checks')
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: /View quality details/ }).click()
  const product = page.getByRole('dialog', { name: 'Data quality details', exact: true })
  await expect(product.locator('tbody tr')).toHaveCount(3)
})

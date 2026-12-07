import { mkdir, writeFile } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

// Opt in to real local inventory; this test creates and discards only its own unpublished draft.
test.skip(process.env.SCAN_REVIEW_LIVE !== '1', 'Requires an explicit local review verification')
const sourceId = Number(process.env.SCAN_REVIEW_SOURCE_ID)
const evidence = '/tmp/marketplace-review-catalogs'
const headers = { 'X-Marketplace-CSRF': '1' }
const before = process.env.SCAN_REVIEW_BEFORE === '1'

test('catalog-only review and compact mapping actions against live inventory', async ({ page }) => {
  test.setTimeout(180000)
  page.setDefaultTimeout(15000)
  const browserErrors = []
  page.on('pageerror', (error) => browserErrors.push(error.message))
  await mkdir(evidence, { recursive: true })
  await page.goto('/')
  const login = await page.request.post('/api/auth/login', {
    headers,
    data: {
      username: process.env.MARKETPLACE_E2E_USERNAME,
      password: process.env.MARKETPLACE_E2E_PASSWORD,
    },
  })
  expect(login.ok()).toBe(true)
  await page.reload()
  const get = async (path) => {
    const response = await page.request.get(`/api${path}`)
    expect(response.ok(), path).toBe(true)
    return response.json()
  }
  const base = `/source-systems/${sourceId}`
  const source = await get(base)
  const runs = await get(`${base}/sync-runs?limit=100`)
  expect(runs.items.some((run) => ['queued', 'running'].includes(run.status))).toBe(false)
  const policies = await get(`${base}/scan-policies`)
  const policy = before
    ? policies.find((item) => item.id === source.active_scan_policy_id)
    : policies
        .filter((item) => item.status === 'published' && item.catalog_review_enabled)
        .sort((a, b) => b.version - a.version)[0]
  expect(policy).toBeTruthy()
  const input = {
    catalog_review_enabled: policy.catalog_review_enabled,
    default_scan_action: policy.default_scan_action,
    unmatched_domain_action: policy.unmatched_domain_action,
    scope_rules: policy.scope_rules.map(({ id: _id, ...rule }) => rule),
    domain_rules: policy.domain_rules.map(({ id: _id, ...rule }) => rule),
  }
  input.scope_rules.push({
    name: 'E2E catalog-only review verification',
    kind: 'schema',
    match: 'exact',
    pattern: 'never_match_review_e2e',
    action: 'exclude',
    enabled: true,
  })
  const created = await page.request.post(`/api${base}/scan-policies`, { headers, data: input })
  expect(created.ok()).toBe(true)
  const draft = await created.json()
  const measurements = []
  try {
    await page.goto(`/#admin/technical-metadata/source-systems/${sourceId}/settings`)
    await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
    await page
      .locator('.source-test')
      .getByRole('button', { name: 'Test connection', exact: true })
      .click()
    await page.getByRole('button', { name: 'Save setup & continue' }).click()
    await expect(
      page.getByRole('heading', { name: 'Resolve catalog scope', exact: true }),
    ).toBeVisible()
    await expect(page.getByRole('button', { name: 'Refresh discovery', exact: true })).toBeEnabled()
    await page.getByRole('button', { name: 'Review & publish', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Domain assignment preview' })).toBeVisible()
    await page.getByRole('tab', { name: 'New assets unknown', exact: true }).click()
    const list = page.locator('.scan-candidate-list')
    await expect(list.locator('li').first()).toBeVisible()
    if (before) {
      const button = list.getByRole('button', { name: 'Review mapping', exact: true }).first()
      measurements.push(
        await button.evaluate((element) => ({
          width: element.getBoundingClientRect().width,
          height: element.getBoundingClientRect().height,
          font: getComputedStyle(element).fontSize,
        })),
      )
      await page.screenshot({ path: `${evidence}/before.png`, fullPage: true })
    } else {
      const pending = await get(
        `${base}/scan-policies/${draft.id}/containers?kind=catalog&status=pending&eligible=false&limit=100`,
      )
      expect(pending.total).toBe(10)
      expect(
        pending.items.every(
          (item) =>
            item.kind === 'catalog' && !item.decision.eligible && item.pending_reason === 'review',
        ),
      ).toBe(true)
      await expect(list.locator('li')).toHaveCount(pending.total)
      for (const item of pending.items)
        await expect(list.getByText(item.name, { exact: true })).toBeVisible()
      for (const [width, height, theme] of [
        [1440, 1000, 'light'],
        [1920, 1080, 'dark'],
        [768, 1024, 'light'],
        [390, 844, 'dark'],
      ]) {
        await page.setViewportSize({ width, height })
        await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
        const button = list.getByRole('button', { name: /^Review mapping for/ }).first()
        await button.focus()
        await expect(button).toBeFocused()
        const geometry = await button.evaluate((element) => ({
          width: element.getBoundingClientRect().width,
          height: element.getBoundingClientRect().height,
          font: getComputedStyle(element).fontSize,
        }))
        expect(geometry.width).toBeLessThan(180)
        expect(geometry.height).toBeLessThanOrEqual(32)
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
          true,
        )
        measurements.push({ viewport: width, theme, ...geometry })
        await page.screenshot({ path: `${evidence}/review-${width}-${theme}.png`, fullPage: true })
        await list
          .locator('..')
          .screenshot({ path: `${evidence}/catalog-review-panel-${width}-${theme}.png` })
      }
      await list
        .getByRole('button', { name: /^Review mapping for/ })
        .first()
        .focus()
      await page.keyboard.press('Enter')
      await expect(
        page.getByRole('heading', { name: 'Resolve catalog scope', exact: true }),
      ).toBeVisible()
    }
    expect(browserErrors).toEqual([])
    expect((await get(base)).active_scan_policy_id).toBe(source.active_scan_policy_id)
    expect((await get(base)).asset_count).toBe(source.asset_count)
  } finally {
    const current = (await get(`${base}/scan-policies`)).find((item) => item.id === draft.id)
    if (current?.status === 'draft') {
      const removed = await page.request.delete(
        `/api${base}/scan-policies/${draft.id}?revision=${current.revision}`,
        { headers },
      )
      expect(removed.ok()).toBe(true)
    }
    await writeFile(
      `${evidence}/${before ? 'before' : 'after'}-measurements.json`,
      JSON.stringify(
        { draft: draft.id, active_policy: source.active_scan_policy_id, measurements },
        null,
        2,
      ),
    )
  }
})

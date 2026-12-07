import { test, expect } from '@playwright/test'
import { readFileSync, mkdirSync } from 'node:fs'

// This suite runs against an actual isolated MySQL API populated by the guarded fixture script.
const fixture = process.env.AUDIT_UI_FIXTURE
  ? JSON.parse(readFileSync(process.env.AUDIT_UI_FIXTURE, 'utf8'))
  : null
const evidence = process.env.E2E_ARTIFACT_DIR ?? '/tmp/audit-explorer-evidence'
test.skip(!fixture, 'Requires the isolated Audit Explorer MySQL browser fixture')

async function openExplorer(page) {
  // Use the existing Settings entry point and retain browser-session authorization end to end.
  await page.context().addCookies([
    {
      name: 'marketplace_session',
      value: fixture.session,
      url: process.env.E2E_BASE_URL ?? 'http://127.0.0.1:8080',
    },
  ])
  await expect
    .poll(async () => (await page.request.get('/api/auth/session')).status(), { timeout: 30000 })
    .toBe(200)
  await page.goto('/#discover')
  await page.locator('summary[aria-label$="profile"]').click()
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  await page
    .getByRole('complementary', { name: 'Settings navigation' })
    .getByRole('button', { name: 'Audit explorer', exact: true })
    .click()
  const panel = page.getByRole('region', { name: 'Audit explorer', exact: true })
  await expect(panel.getByRole('button', { name: 'Export results', exact: true })).toBeEnabled()
  await panel.locator('#explorer-data-domain').click()
  await page
    .getByRole('option', { name: `Audit fixture domain (#${fixture.domain_id})`, exact: true })
    .click()
  await expect(panel).toContainText(`${fixture.event_count} matching events`)
  return panel
}
async function capture(page, name) {
  // Screenshots preserve the supplied reference and label all generated synthetic evidence separately.
  mkdirSync(evidence, { recursive: true })
  await page.screenshot({ path: `${evidence}/${name}.png`, animations: 'disabled' })
}

test('real audit search, investigation, timeline, pagination, exports and responsive themes', async ({
  page,
}) => {
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.setViewportSize({ width: 1280, height: 924 })
  await page.emulateMedia({ colorScheme: 'light' })
  const panel = await openExplorer(page)
  await expect(panel.locator('tbody > tr')).toHaveCount(25)
  await capture(page, 'reference-1280-table')
  await panel
    .locator('tbody > tr')
    .filter({ hasText: 'Approved addendum' })
    .first()
    .getByRole('button', { name: 'View changes', exact: true })
    .click()
  await expect(panel.locator('.audit-change-details')).toBeVisible()
  await capture(page, 'reference-1280-expanded')
  await panel.locator('.audit-change-details').scrollIntoViewIfNeeded()
  await capture(page, 'expanded-context')
  await panel.getByRole('button', { name: 'Hide changes', exact: true }).click()
  await panel.getByRole('button', { name: 'Next', exact: true }).click()
  await expect(panel).toContainText('Page 2')
  await expect(panel.locator('tbody > tr')).toHaveCount(fixture.event_count - 25)
  await panel.getByRole('button', { name: 'Previous', exact: true }).click()
  await expect(panel).toContainText('Page 1')
  await panel.getByLabel('Search audit events', { exact: true }).fill('Net Revenue')
  await panel.getByLabel('Search audit events', { exact: true }).press('Enter')
  await expect(panel).toContainText(`${fixture.term_count} matching events`)
  await capture(page, 'filtered')
  await panel.locator('#explorer-action').click()
  await page.getByRole('option', { name: 'Updated', exact: true }).click()
  await expect(panel).toContainText(`${fixture.term_count} matching events`)
  await panel.locator('#explorer-actor').focus()
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('Enter')
  await expect(panel.locator('#explorer-actor')).toContainText('Users')
  await panel.locator('#explorer-source').click()
  await page.getByRole('option', { name: 'API', exact: true }).click()
  await expect(panel).toContainText(`${fixture.term_count} matching events`)
  const download = page.waitForEvent('download')
  await panel.getByRole('button', { name: 'Export results', exact: true }).click()
  const file = await download
  expect(file.suggestedFilename()).toBe('marketplace-audit.csv')
  const csv = readFileSync(await file.path(), 'utf8')
  expect(csv).toContain('Net Revenue')
  expect(csv).not.toContain('Approved addendum')
  await panel.getByLabel('Other export formats', { exact: true }).click()
  const structuredDownload = page.waitForEvent('download')
  await panel.getByRole('button', { name: 'Export JSON', exact: true }).click()
  const structured = JSON.parse(readFileSync(await (await structuredDownload).path(), 'utf8'))
  expect(structured).toHaveLength(fixture.term_count)
  expect(
    structured.every(
      (event) =>
        event.subject_type === 'business_term' &&
        event.operation === 'update' &&
        event.source === 'api' &&
        event.actor_kind === 'user',
    ),
  ).toBe(true)
  await panel.getByLabel('Other export formats', { exact: true }).click()

  await panel.getByRole('button', { name: 'Timeline', exact: true }).click()
  await expect(panel.locator('.audit-timeline')).toBeVisible()
  await panel.getByRole('button', { name: 'View changes', exact: true }).first().click()
  await capture(page, 'timeline')
  await panel.locator('.subject-chip').first().click()
  await expect(panel).toContainText(`${fixture.term_count} matching events`)
  await panel.getByRole('button', { name: 'Table', exact: true }).click()
  await panel.getByLabel('Search audit events', { exact: true }).fill('no-such-audit-fixture')
  await panel.getByLabel('Search audit events', { exact: true }).press('Enter')
  await expect(panel).toContainText('No audit events match')
  await capture(page, 'empty')
  await panel.getByRole('button', { name: 'Clear filters', exact: true }).click()
  await expect(panel.getByRole('button', { name: 'Export results', exact: true })).toBeEnabled()
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const [width, height] of [
      [1520, 1100],
      [1366, 768],
      [1024, 768],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      await panel.evaluate((element) => {
        element.scrollTop = 0
      })
      expect(
        await page
          .getByRole('dialog', { name: 'Settings', exact: true })
          .evaluate((element) => element.scrollWidth <= element.clientWidth),
      ).toBe(true)
      await capture(page, `settings-${theme}-${width}`)
    }
  }
  expect(errors).toEqual([])
})

test('loading, failure, retry, keyboard operation and protected API reads', async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 1520, height: 1100 })
  const panel = await openExplorer(page)
  let release
  let fail = false
  await page.route('**/api/admin/audit-log/records?**', async (route) => {
    // Deliberate transport faults exercise the real rendered application without modifying evidence.
    if (fail)
      return route.fulfill({
        status: 503,
        json: { detail: 'Audit service temporarily unavailable' },
      })
    await new Promise((resolve) => {
      release = resolve
    })
    await route.continue()
  })
  await panel.getByRole('button', { name: 'Search', exact: true }).click()
  await expect(
    panel.getByText('Loading audit events and statistics…', { exact: true }),
  ).toBeVisible()
  await capture(page, 'loading')
  release()
  await expect(panel.getByRole('button', { name: 'Export results', exact: true })).toBeEnabled()
  fail = true
  await panel.getByRole('button', { name: 'Search', exact: true }).click()
  await expect(panel).toContainText('Audit service temporarily unavailable')
  await capture(page, 'error')
  await page.unroute('**/api/admin/audit-log/records?**')
  await panel.getByRole('button', { name: 'Retry search', exact: true }).click()
  await expect(panel.getByRole('button', { name: 'Export results', exact: true })).toBeEnabled()
  await panel.getByLabel('Search audit events', { exact: true }).focus()
  await page.keyboard.press('Tab')
  expect(await page.evaluate(() => document.activeElement?.closest('dialog') !== null)).toBe(true)
  for (const path of ['records', 'records/1', 'statistics', 'subjects', 'export']) {
    const unauthorized = await request.get(`/api/admin/audit-log/${path}`)
    expect(unauthorized.status()).toBe(401)
    expect(unauthorized.headers()['cache-control']).toBe('no-store')
    const forbidden = await request.get(`/api/admin/audit-log/${path}`, {
      headers: { Cookie: `marketplace_session=${fixture.guest_session}` },
    })
    expect(forbidden.status()).toBe(403)
  }
})

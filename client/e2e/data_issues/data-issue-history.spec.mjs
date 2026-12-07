import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

test('history handles loading, retry, empty changes and read-only dismissal', async ({
  page,
}, testInfo) => {
  // Controlled read responses exercise UI states; real version integrity is covered by the MySQL lifecycle test.
  await uxCatalogue(page)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  const issue = {
    id: 7,
    reference: 'DI-HISTORY',
    title: 'Review policy identifiers',
    category: 'QUALITY',
    status: 'CLOSED',
    closure_outcome: 'REMEDIATED',
    severity: 'high',
    priority: 'high',
    owner: { id: 3, name: 'Ada Lovelace' },
    reporter: null,
    data_domain: { id: 11, name: 'Insurance reporting' },
    primary_subject: null,
    target_at: null,
    created_at: '2026-10-28T08:30:00Z',
    updated_at: '2026-10-29T08:30:00Z',
    blocked: false,
    overdue: false,
    version: 8,
    allowed_actions: [],
    description: 'Policy identifier correction.',
    expected_state: null,
    business_impact: null,
    origin: 'MANUAL',
    subjects: [],
    root_cause: null,
    acceptance_criteria: null,
    resolution_summary: 'Identifiers corrected.',
    blocked_reason: null,
    verified_at: null,
    closed_at: null,
    duplicate_of_id: null,
    risk_acceptance_rationale: null,
    risk_review_at: null,
  }
  const event = {
    id: 2,
    event_type: 'EDITED',
    actor_kind: 'user',
    actor_id: 3,
    actor_name: 'Ada Lovelace',
    occurred_at: '2026-10-29T08:30:00Z',
    reason: 'Corrected planning narrative',
    previous_value: null,
    new_value: null,
  }
  const version = {
    id: 22,
    revision_number: 2,
    parent_revision_id: 18,
    status: 'PLANNED',
    change_type: 'EDITED',
    actor_name: 'Ada Lovelace',
    reason: null,
    created_at: event.occurred_at,
  }
  const details = {
    event,
    current_version: version,
    previous_version: { ...version, id: 18, revision_number: 1, parent_revision_id: null },
    source: 'User',
    captured_fields: [
      {
        field: 'planning_notes',
        label: 'Planning notes',
        value: 'Compare policy identifiers after correction.',
        kind: 'text',
      },
    ],
    changes: [
      {
        field: 'description',
        label: 'Description',
        before: 'The separate backfill was required after scope review.',
        after:
          'The separate backfill was unnecessary after scope review; validation is covered by the remaining correction action across all daily reporting records.',
        kind: 'text',
      },
      { field: 'priority', label: 'Priority', before: 'High', after: 'Critical', kind: 'value' },
    ],
    additional_information: [],
  }
  const writes = []
  let release
  let mode = 'pending'
  await page.route('**/api/data-issues/7**', async (route) => {
    const request = route.request()
    if (request.method() !== 'GET') writes.push(request.method())
    const path = new URL(request.url()).pathname
    if (path.endsWith('/events/2')) {
      if (mode === 'pending')
        await new Promise((resolve) => {
          release = resolve
        })
      if (mode === 'error')
        return route.fulfill({ status: 503, json: { detail: 'History temporarily unavailable' } })
      return route.fulfill({ json: mode === 'empty' ? { ...details, changes: [] } : details })
    }
    if (path.endsWith('/events'))
      return route.fulfill({ json: { items: [event], next_cursor: null } })
    if (
      ['/actions', '/evidence', '/external-links', '/revisions'].some((suffix) =>
        path.endsWith(suffix),
      )
    )
      return route.fulfill({ json: [] })
    return route.fulfill({ json: issue })
  })
  await page.goto('/#data-issues/7')
  await page.getByRole('tab', { name: 'History', exact: true }).click()
  const row = page.locator('.history-line-item')
  await row.click()
  const dialog = page.getByRole('dialog', { name: 'History details' })
  await expect(dialog.getByRole('status')).toContainText('Loading history details')
  await expect(dialog.locator('.marketplace-loading-rows__row')).toHaveCount(3)
  await expect.poll(() => typeof release).toBe('function')
  await dialog.screenshot({ path: testInfo.outputPath('history-loading.png') })
  mode = 'error'
  release()
  await expect(dialog.getByRole('alert')).toContainText('History temporarily unavailable')
  await dialog.screenshot({ path: testInfo.outputPath('history-error.png') })
  mode = 'ready'
  await dialog.getByRole('button', { name: 'Retry' }).click()
  await expect(dialog.getByRole('heading', { name: 'Field changes (2)' })).toBeVisible()
  await expect(dialog.locator('del').first()).toContainText('required')
  await expect(dialog.locator('ins').first()).toContainText('unnecessary')
  for (const width of [1366, 390, 320]) {
    await page.setViewportSize({ width, height: width < 500 ? 844 : 900 })
    for (const theme of ['light', 'dark']) {
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      const bounds = await dialog.boundingBox()
      expect(bounds.x).toBeGreaterThanOrEqual(0)
      expect(bounds.x + bounds.width).toBeLessThanOrEqual(width)
      if (width > 600) {
        const captions = dialog.locator('.history-change').first().locator('.history-caption')
        const before = await captions.nth(0).boundingBox()
        const after = await captions.nth(1).boundingBox()
        expect(Math.abs(before.y - after.y)).toBeLessThanOrEqual(1)
      }
      expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
        true,
      )
      await dialog.screenshot({
        path: testInfo.outputPath(`history-details-${width}-${theme}.png`),
      })
    }
  }
  await dialog.locator('.history-changes-heading').scrollIntoViewIfNeeded()
  await dialog.screenshot({ path: testInfo.outputPath('history-diff-320-dark.png') })
  await page.keyboard.press('Escape')
  await expect(row).toBeFocused()
  mode = 'empty'
  await row.press('Space')
  await expect(dialog).toContainText('No field-level changes were recorded for this event.')
  await dialog.getByRole('button', { name: 'Close', exact: true }).click()
  await expect(row).toBeFocused()
  mode = 'ready'
  await row.press('Enter')
  await expect(dialog.getByRole('heading', { name: 'Field changes (2)' })).toBeVisible()
  await dialog.getByRole('button', { name: 'Close History details' }).click()
  await expect(row).toBeFocused()
  expect(writes).toEqual([])
  expect(errors).toEqual([])
})

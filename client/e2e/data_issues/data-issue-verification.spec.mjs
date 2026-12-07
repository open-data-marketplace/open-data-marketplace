import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

test('verification persists multipart outcomes, handles failures and shows Closed after reload', async ({
  page,
}) => {
  // Recorded API responses exercise the full browser flow without changing development issues.
  await uxCatalogue(page)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  const issue = {
    id: 7,
    reference: 'DI-VERIFICATION',
    title: 'Review recovery allocation',
    status: 'VERIFICATION',
    category: 'QUALITY',
    closure_outcome: null,
    severity: 'high',
    priority: 'high',
    owner: { id: 2, name: 'Amelie Laurent' },
    data_domain: { id: 11, name: 'Reinsurance' },
    primary_subject: null,
    target_at: '2026-11-24T12:00:00Z',
    created_at: '2026-10-29T08:00:00Z',
    updated_at: '2026-10-29T09:00:00Z',
    blocked: false,
    overdue: false,
    version: 8,
    allowed_actions: ['verify_and_close', 'reject_verification'],
    description: 'Recovery allocation needs review.',
    expected_state: 'Recovery records agree.',
    business_impact: 'Reinsurance analysis is delayed.',
    reporter: { id: 2, name: 'Amelie Laurent' },
    suggested_assignee_id: null,
    origin: 'MANUAL',
    root_cause: null,
    acceptance_criteria: 'All identifiers reconcile.',
    resolution_summary: 'Mappings repaired.',
    blocked_reason: null,
    verified_at: null,
    closed_at: null,
    duplicate_of_id: null,
    risk_acceptance_rationale: null,
    risk_review_at: null,
    subjects: [],
  }
  const writes = []
  let mode = 'error'
  let finish
  await page.route('**/api/users/identities?**', (route) => route.fulfill({ json: [] }))
  await page.route('**/api/data-issues/7**', async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (request.method() !== 'GET') writes.push({ path, body: request.postData() })
    if (path.endsWith('/complete-verification')) {
      if (mode === 'error')
        return route.fulfill({ status: 503, json: { detail: 'Evidence storage unavailable' } })
      if (mode === 'conflict') return route.fulfill({ status: 409, json: { detail: 'Changed' } })
      if (mode === 'pending')
        await new Promise((resolve) => {
          finish = resolve
        })
      const body = request.postData()
      const failed = body.includes('"verification_result":"FAILED"')
      Object.assign(issue, {
        status: failed ? 'IN_PROGRESS' : 'CLOSED',
        version: issue.version + 2,
        allowed_actions: failed ? ['submit_for_verification'] : ['reopen'],
        closure_outcome: failed ? null : 'REMEDIATED',
      })
      return route.fulfill({ json: issue })
    }
    if (path.endsWith('/submit-for-verification')) {
      Object.assign(issue, {
        status: 'VERIFICATION',
        version: issue.version + 2,
        allowed_actions: ['verify_and_close'],
      })
      return route.fulfill({ json: issue })
    }
    if (path.endsWith('/events')) return route.fulfill({ json: { items: [], next_cursor: null } })
    if (
      ['/actions', '/evidence', '/external-links', '/revisions'].some((suffix) =>
        path.endsWith(suffix),
      )
    )
      return route.fulfill({ json: [] })
    return route.fulfill({ json: issue })
  })
  await page.goto('/#data-issues/7')
  const trigger = page.getByRole('button', { name: 'Verification', exact: true })
  const dialog = page.getByRole('dialog', { name: 'Verify resolution', exact: true })
  for (const dismissal of ['Cancel', 'Close Verify resolution', 'Escape', 'backdrop']) {
    await trigger.click()
    if (dismissal === 'Escape') await page.keyboard.press('Escape')
    else if (dismissal === 'backdrop') await page.mouse.click(1, 1)
    else await dialog.getByRole('button', { name: dismissal, exact: true }).click()
    await expect(dialog).toHaveCount(0)
    await expect(trigger).toBeFocused()
  }
  expect(writes).toEqual([])
  await trigger.click()
  await dialog.locator('#verification-result').click()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeVisible()
  const primary = dialog.locator('.verification-primary')
  await primary.click()
  await expect(dialog.locator('#resolution-summary')).toBeFocused()
  await dialog.locator('#resolution-summary').fill('Corrected identifier mappings.')
  await primary.click()
  await expect(dialog.locator('#verification-notes')).toBeFocused()
  expect(writes).toEqual([])
  await dialog.locator('#verification-notes').fill('n'.repeat(1000))
  await expect(dialog.locator('#verification-notes-count')).toHaveText('1000/1000')
  await dialog.locator('#verification-comments').fill('Reviewed comments')
  await expect(dialog.locator('#verification-comments-count')).toHaveText('17/1000')
  await dialog.locator('input[type=file]').setInputFiles({
    name: 'review.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from('id,result\n1,valid'),
  })
  await primary.click()
  await expect(dialog.getByRole('alert')).toHaveText('Evidence storage unavailable')
  await expect(dialog.locator('.verification-files')).toContainText('review.csv')
  mode = 'conflict'
  await primary.click()
  await expect(dialog.getByRole('alert')).toContainText('Cancel and reload')
  await expect(primary).toBeDisabled()
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  await page.reload()
  await trigger.click()
  await dialog.locator('#verification-result').click()
  await page.getByRole('option', { name: 'Failed', exact: true }).click()
  await dialog.locator('#verification-notes').fill('An unresolved discrepancy remains.')
  mode = 'success'
  await expect(primary).toHaveText('Return to remediation')
  await primary.click()
  await expect(dialog).toHaveCount(0)
  await expect(page.locator('.issue-next-step .issue-status')).toHaveText('In progress')
  // Opening the review first persists the handoff instead of bypassing the lifecycle stage.
  await trigger.click()
  await expect(page.locator('.issue-next-step .issue-status')).toHaveText('Verification')
  await expect(dialog).toBeVisible()
  await dialog.locator('#verification-notes').fill('All repaired identifiers reconcile.')
  await dialog.locator('#resolution-summary').fill('Corrected identifier mappings.')
  await dialog.locator('#verification-comments').fill('Owner reviewed the result.')
  await dialog.locator('input[type=file]').setInputFiles({
    name: 'final.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from('id,result\n1,pass'),
  })
  mode = 'pending'
  await primary.click()
  await expect(primary).toHaveText('Saving…')
  await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeDisabled()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeVisible()
  // The Saving state can appear while the browser is still assembling the multipart request.
  await expect.poll(() => typeof finish).toBe('function')
  const count = writes.length
  await primary.dispatchEvent('click')
  expect(writes).toHaveLength(count)
  finish()
  await expect(dialog).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Closed', exact: true })).toBeDisabled()
  await expect(page.locator('.issue-next-step .issue-status')).toHaveText('Closed')
  const saved = writes.at(-1)
  expect(saved.path).toMatch(/complete-verification$/)
  expect(saved.body).toContain('"verification_result":"PASSED"')
  expect(saved.body).toContain('"verification_method":"DATA_QUALITY_CHECK"')
  expect(saved.body).toContain('"verification_comments":"Owner reviewed the result."')
  expect(saved.body).toContain('filename="final.csv"')
  await page.reload()
  await expect(page.getByRole('button', { name: 'Closed', exact: true })).toBeDisabled()
  expect(errors).toEqual([])
})

import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

test('remediation confirmation persists the reviewed start and offers Verification', async ({
  page,
}) => {
  // Recorded frontend projections keep this workflow preview independent of credentials and MySQL.
  await uxCatalogue(page)
  const issue = {
    id: 7,
    reference: 'DI-REMEDIATION-PREVIEW',
    title: 'Review recovery allocation',
    status: 'PLANNED',
    category: 'QUALITY',
    closure_outcome: null,
    severity: 'medium',
    priority: 'high',
    owner: { id: 2, name: 'Amelie Laurent' },
    data_domain: { id: 11, name: 'Reinsurance' },
    primary_subject: null,
    target_at: '2026-11-24T12:00:00Z',
    created_at: '2026-10-29T08:00:00Z',
    updated_at: '2026-10-29T09:00:00Z',
    blocked: false,
    overdue: false,
    version: 6,
    allowed_actions: ['start'],
    description: 'Recovery allocation needs review.',
    expected_state: 'Recovery records agree.',
    business_impact: 'Reinsurance analysis is delayed.',
    reporter: { id: 2, name: 'Amelie Laurent' },
    suggested_assignee_id: null,
    origin: 'MANUAL',
    root_cause: null,
    acceptance_criteria: null,
    resolution_summary: null,
    blocked_reason: null,
    verified_at: null,
    closed_at: null,
    duplicate_of_id: null,
    risk_acceptance_rationale: null,
    risk_review_at: null,
    subjects: [],
  }
  const actions = [1, 2].map((id) => ({
    id,
    issue_id: issue.id,
    title: `Agreed remediation action ${id}`,
    status: 'TODO',
    assigned_to_id: null,
    assigned_team_name: 'Data Engineering',
    target_at: issue.target_at,
    version: 1,
  }))
  const starts = []
  let finishStart
  await page.route('**/api/users/identities?**', (route) => route.fulfill({ json: [] }))
  await page.route('**/api/data-issues/7**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/start')) {
      starts.push(route.request().postDataJSON())
      if (starts.length === 1)
        return route.fulfill({ status: 503, json: { detail: 'Start temporarily unavailable' } })
      await new Promise((resolve) => {
        finishStart = resolve
      })
      Object.assign(issue, {
        status: 'IN_PROGRESS',
        version: 8,
        allowed_actions: ['submit_for_verification'],
      })
      return route.fulfill({ json: issue })
    }
    if (path.endsWith('/actions')) return route.fulfill({ json: actions })
    if (path.endsWith('/events')) return route.fulfill({ json: { items: [], next_cursor: null } })
    if (path.endsWith('/evidence') || path.endsWith('/external-links'))
      return route.fulfill({ json: [] })
    return route.fulfill({ json: issue })
  })
  await page.goto('/#data-issues/7')
  const start = page.getByRole('button', { name: 'Start in progress', exact: true })
  await expect(start).toBeVisible()
  const requests = []
  page.on('request', (request) => {
    if (request.url().includes('/api/data-issues/'))
      requests.push(`${request.method()} ${request.url()}`)
  })
  const dialog = page.getByRole('dialog', { name: 'Start remediation', exact: true })
  for (const dismissal of ['close', 'cancel', 'escape', 'backdrop']) {
    await start.click()
    await expect(dialog).toBeVisible()
    await expect(dialog.locator('dd')).toHaveText([
      'Amelie Laurent',
      'Nov 24, 2026',
      'High',
      '2 actions',
    ])
    await expect(dialog.locator('input, select, textarea, form')).toHaveCount(0)
    await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeFocused()
    const close = dialog.getByRole('button', { name: 'Close Start remediation', exact: true })
    const confirm = dialog.getByRole('button', { name: 'Start remediation', exact: true })
    await confirm.focus()
    await page.keyboard.press('Tab')
    await expect(close).toBeFocused()
    await page.keyboard.press('Shift+Tab')
    await expect(confirm).toBeFocused()
    if (dismissal === 'close') await close.click()
    if (dismissal === 'cancel')
      await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
    if (dismissal === 'escape') await page.keyboard.press('Escape')
    if (dismissal === 'backdrop') await page.mouse.click(1, 1)
    await expect(dialog).toHaveCount(0)
    await expect(start).toBeFocused()
  }
  expect(requests).toEqual([])
  await expect(page.locator('.issue-next-step .issue-status')).toHaveText('Planned')
  // A failed section load must not be presented as a successfully loaded empty plan.
  await page.route('**/api/data-issues/7/actions', (route) =>
    route.fulfill({ status: 503, json: { detail: 'Actions temporarily unavailable' } }),
  )
  await page.reload()
  await expect(start).toBeVisible()
  requests.length = 0
  await start.click()
  await expect(dialog.locator('dd').last()).toHaveText('Unavailable')
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  expect(requests).toEqual([])

  await page.unroute('**/api/data-issues/7/actions')
  await page.reload()
  await expect(start).toBeVisible()
  await start.click()
  const confirm = dialog.locator('.in-progress-primary')
  await confirm.click()
  await expect(dialog.getByRole('alert')).toHaveText('Start temporarily unavailable')
  await expect(confirm).toBeEnabled()
  await expect(page.locator('.issue-next-step .issue-status')).toHaveText('Planned')
  await confirm.click()
  await expect.poll(() => starts.length).toBe(2)
  await expect(confirm).toHaveText('Starting…')
  await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeDisabled()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeVisible()
  await confirm.dispatchEvent('click')
  expect(starts).toHaveLength(2)
  finishStart()
  await expect(dialog).toHaveCount(0)
  const verification = page.getByRole('button', { name: 'Verification', exact: true })
  await expect(verification).toBeVisible()
  await expect(page.locator('.issue-next-step .issue-status')).toHaveText('In progress')
  expect(starts).toEqual([
    { expected_version: 6, reason: 'Remediation started from the agreed plan.' },
    { expected_version: 6, reason: 'Remediation started from the agreed plan.' },
  ])
  await page.reload()
  await expect(verification).toBeVisible()
})

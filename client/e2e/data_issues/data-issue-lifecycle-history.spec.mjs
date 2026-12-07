import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

const stages = ['NEW', 'TRIAGE', 'PLANNED', 'IN_PROGRESS', 'VERIFICATION', 'CLOSED']
const labels = ['New', 'Triage', 'Planned', 'In progress', 'Verification', 'Closed']
const titles = [
  'Issue reported',
  'Triage details',
  'Planning details',
  'In progress details',
  'Verification details',
]

function history(stage) {
  // Earlier snapshots intentionally disagree with live priority and narrative values.
  const field = (key, label, value, kind = 'value') => ({ field: key, label, value, kind })
  const context = [
    field('owner_id', 'Responsible owner', 'Ada Lovelace'),
    field('priority', 'Priority', 'Medium'),
    field('target_at', 'Target resolution date', '2026-11-24T12:00:00Z', 'date'),
  ]
  const fields = {
    NEW: [
      field('reference', 'Issue ID', 'DI-STAGE-HISTORY'),
      field('title', 'Title', 'Original issue title', 'text'),
      field(
        'description',
        'Brief description of the issue',
        'Originally reported policy mismatch.',
        'text',
      ),
      field('reporter_id', 'Reported by', 'Grace Hopper'),
      field('data_domain_id', 'Affected data domain', 'Insurance reporting'),
    ],
    TRIAGE: [
      field('is_quality', 'Is this a data quality issue?', 'Yes'),
      field('quality_dimension', 'Issue type', 'Accuracy'),
      field('is_new', 'Is this a new issue?', 'Yes'),
      field('expected_state', 'Expected outcome', 'The original agreed outcome.', 'text'),
      field('severity', 'Severity', 'High'),
      field('data_domain_id', 'Responsible data domain', 'Insurance reporting'),
    ],
    PLANNED: [
      ...context,
      field(
        'remediation_approach',
        'Remediation approach',
        'The original agreed remediation plan.',
        'text',
      ),
      field('has_dependencies', 'Dependencies / blockers', 'No'),
      field(
        'actions.12.title',
        'Remediation action: Correct mappings / Action',
        'Correct mappings',
        'text',
      ),
      field(
        'actions.12.assigned_to_id',
        'Remediation action: Correct mappings / Owner',
        'Grace Hopper',
      ),
      field(
        'actions.12.target_at',
        'Remediation action: Correct mappings / Target date',
        '2026-11-20T12:00:00Z',
        'date',
      ),
    ],
    IN_PROGRESS: [...context, field('action_count', 'Remediation actions', '2')],
    VERIFICATION: [
      ...context,
      field('verification_result', 'Verification result', 'Passed'),
      field('verification_method', 'Verification method', 'Data comparison'),
      field(
        'verification_notes',
        'Verification notes',
        'Reconciled the repaired records against both sources.',
        'text',
      ),
      field(
        'verification_comments',
        'Additional comments',
        'Reviewed by the accountable owner.',
        'text',
      ),
      field('acceptance_criteria', 'Acceptance criteria', 'All identifiers agree.', 'text'),
      field('evidence.8.attachment_filename', 'Evidence: passed.csv / File', 'passed.csv'),
    ],
  }
  return {
    stage,
    history: {
      event: null,
      current_version: {
        id: stages.indexOf(stage) + 10,
        revision_number: stages.indexOf(stage) + 1,
        parent_revision_id: null,
        status: stage === 'VERIFICATION' ? 'CLOSED' : stage,
        change_type: stage === 'VERIFICATION' ? 'VERIFIED_AND_CLOSED' : stage,
        actor_name: 'Ada Lovelace',
        reason: null,
        created_at: '2026-10-29T08:30:00Z',
      },
      previous_version: null,
      source: 'User',
      captured_fields: fields[stage],
      changes: [],
      additional_information: [],
    },
  }
}

async function setup(page, previousIssue) {
  // All API requests are intercepted; navigation and historical reads cannot change development data.
  await uxCatalogue(page)
  const state = { mode: 'ready', release: null, writes: [], errors: [] }
  page.on('pageerror', (error) => state.errors.push(error.message))
  const issue = {
    id: 7,
    reference: 'DI-STAGE-HISTORY',
    title: 'The current edited issue',
    status: 'CLOSED',
    category: 'QUALITY',
    closure_outcome: 'REMEDIATED',
    severity: 'high',
    priority: 'high',
    owner: { id: 2, name: 'Current owner' },
    reporter: null,
    data_domain: { id: 11, name: 'Insurance reporting' },
    primary_subject: null,
    target_at: '2026-12-24T12:00:00Z',
    created_at: '2026-10-29T08:00:00Z',
    updated_at: '2026-10-29T09:00:00Z',
    blocked: false,
    overdue: false,
    version: 18,
    allowed_actions: [],
    description: 'The current edited problem.',
    expected_state: 'The current edited outcome.',
    business_impact: null,
    origin: 'MANUAL',
    subjects: [],
    root_cause: null,
    acceptance_criteria: null,
    resolution_summary: 'Current execution result.',
    blocked_reason: null,
    verified_at: null,
    closed_at: null,
    duplicate_of_id: null,
    risk_acceptance_rationale: null,
    risk_review_at: null,
  }
  await page.route('**/api/users/identities?**', (route) => route.fulfill({ json: [] }))
  await page.route('**/api/data-issues/**', async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (request.method() !== 'GET') {
      state.writes.push(path)
      return route.fulfill({ status: 500, json: { detail: 'Unexpected write' } })
    }
    if (path.includes('/lifecycle/')) {
      const stage = path.split('/').at(-1)
      const mode = state.mode
      if (mode === 'pending')
        await new Promise((resolve) => {
          state.release = resolve
        })
      if (mode === 'error')
        return route.fulfill({ status: 503, json: { detail: 'History temporarily unavailable' } })
      return route.fulfill({ json: mode === 'missing' ? { stage, history: null } : history(stage) })
    }
    if (path.endsWith('/events')) return route.fulfill({ json: { items: [], next_cursor: null } })
    if (/\/(actions|evidence|external-links|revisions)$/.test(path))
      return route.fulfill({ json: [] })
    if (previousIssue && path.endsWith(`/${previousIssue.id}`))
      return route.fulfill({ json: previousIssue })
    return route.fulfill({ json: issue })
  })
  return { issue, state }
}

for (const width of [1366, 390]) {
  for (const theme of ['light', 'dark']) {
    test(`historical lifecycle matrix and views ${width} ${theme}`, async ({ page }, testInfo) => {
      test.setTimeout(120000)
      const { issue, state } = await setup(page)
      await page.setViewportSize({ width, height: 900 })
      for (const [index, status] of stages.entries()) {
        issue.id = index + 7
        issue.status = status
        await page.goto(`/#data-issues/${issue.id}`)
        await page.evaluate((value) => {
          document.documentElement.dataset.theme = value
        }, theme)
        const bar = page.getByRole('region', { name: 'Issue lifecycle', exact: true })
        await expect(bar.locator('li')).toHaveCount(6)
        await expect(bar.locator('button')).toHaveCount(index)
        await expect(bar.locator('[aria-current="step"]')).toContainText(labels[index])
        await expect(bar.locator('[aria-current="step"] button, .is-future button')).toHaveCount(0)
        if (['IN_PROGRESS', 'CLOSED'].includes(status))
          await bar.screenshot({ path: testInfo.outputPath(`bar-${status}.png`) })
        for (let previous = 0; previous < index; previous++) {
          const trigger = bar.getByRole('button', { name: labels[previous], exact: true })
          await trigger.focus()
          await page.keyboard.press(previous % 2 ? 'Space' : 'Enter')
          const dialog = page.getByRole('dialog', { name: titles[previous], exact: true })
          await expect(dialog).toContainText(
            'Read-only information captured during this lifecycle stage.',
          )
          await expect(dialog).toContainText('Ada Lovelace')
          await expect(
            dialog.locator('form, input, select, textarea, [role="combobox"]'),
          ).toHaveCount(0)
          await expect(dialog.locator('footer button')).toHaveText(['Close'])
          if (previous === 0)
            await expect(dialog).toContainText('Originally reported policy mismatch.')
          if (previous === 1) {
            await expect(dialog).toContainText('The original agreed outcome.')
            await expect(dialog).not.toContainText('The current edited outcome.')
          }
          if (previous === 2) {
            await expect(dialog).toContainText('Medium')
            await expect(dialog).not.toContainText('High')
            await expect(dialog).toContainText('The original agreed remediation plan.')
            await expect(dialog).not.toContainText('Current execution result.')
          }
          if (previous === 3) await expect(dialog).toContainText('Remediation actions')
          if (previous === 4) {
            await expect(dialog).toContainText('Passed')
            await expect(dialog).toContainText('passed.csv')
          }
          if (status === 'CLOSED') {
            await dialog.screenshot({ path: testInfo.outputPath(`stage-${stages[previous]}.png`) })
            if (previous === 4) {
              await dialog.getByText('passed.csv', { exact: true }).scrollIntoViewIfNeeded()
              await dialog.screenshot({
                path: testInfo.outputPath('stage-VERIFICATION-scrolled.png'),
              })
            }
          }
          const close = dialog.getByRole('button', { name: 'Close', exact: true })
          const x = dialog.getByRole('button', { name: `Close ${titles[previous]}`, exact: true })
          await close.focus()
          await page.keyboard.press('Tab')
          await expect(x).toBeFocused()
          await page.keyboard.press('Shift+Tab')
          await expect(close).toBeFocused()
          if (previous % 3 === 0) await close.click()
          else if (previous % 3 === 1) await x.click()
          else await page.keyboard.press('Escape')
          await expect(dialog).toHaveCount(0)
          await expect(trigger).toBeFocused()
        }
      }
      expect(state.writes).toEqual([])
      expect(state.errors).toEqual([])
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
    })
  }
}

test('historical stage loading, missing data, retry and stale responses', async ({
  page,
}, testInfo) => {
  const { state } = await setup(page)
  await page.goto('/#data-issues/7')
  const bar = page.getByRole('region', { name: 'Issue lifecycle', exact: true })
  state.mode = 'error'
  await bar.getByRole('button', { name: 'Planned', exact: true }).click()
  let dialog = page.getByRole('dialog', { name: 'Planning details', exact: true })
  await expect(dialog.getByRole('alert')).toContainText('History temporarily unavailable')
  await dialog.screenshot({ path: testInfo.outputPath('error.png') })
  state.mode = 'ready'
  await dialog.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(dialog).toContainText('Medium')
  await page.keyboard.press('Escape')
  state.mode = 'missing'
  await bar.getByRole('button', { name: 'New', exact: true }).click()
  dialog = page.getByRole('dialog', { name: 'Issue reported', exact: true })
  await expect(dialog.getByRole('status')).toContainText('Historical details are not available')
  await dialog.screenshot({ path: testInfo.outputPath('missing.png') })
  await dialog.getByRole('button', { name: 'Close', exact: true }).click()
  state.mode = 'pending'
  await bar.getByRole('button', { name: 'Triage', exact: true }).click()
  dialog = page.getByRole('dialog', { name: 'Triage details', exact: true })
  await expect(dialog.getByRole('status')).toContainText('Loading lifecycle details')
  await expect.poll(() => state.release !== null).toBe(true)
  await dialog.screenshot({ path: testInfo.outputPath('loading.png') })
  await page.keyboard.press('Escape')
  state.mode = 'ready'
  await bar.getByRole('button', { name: 'Planned', exact: true }).click()
  dialog = page.getByRole('dialog', { name: 'Planning details', exact: true })
  await expect(dialog).toContainText('Medium')
  state.release()
  await expect(dialog).not.toContainText('The original agreed outcome.')
  await dialog.getByRole('button', { name: 'Close', exact: true }).click()
  expect(state.writes).toEqual([])
  expect(state.errors).toEqual([])
})

for (const width of [1440, 768, 390]) {
  for (const theme of ['light', 'dark']) {
    test(`Soda recurrence details ${width} ${theme}`, async ({ page }, testInfo) => {
      // Render issue metadata and verify that the recurrence link opens its predecessor.
      const reference = 'DI-0123456789ABCDEFFEDCBA9876543210'
      const previous = { id: 6, reference }
      const { issue, state } = await setup(page, previous)
      Object.assign(previous, issue, {
        id: 6,
        reference,
        title: 'Earlier customer quality failure',
      })
      Object.assign(issue, {
        title: 'Recurring customer quality failure',
        status: 'NEW',
        origin: 'DQ_MONITORING',
        quality_last_seen_at: '2026-11-21T12:00:00Z',
        recurred_from_issue: { id: previous.id, name: previous.reference },
      })
      await page.setViewportSize({ width, height: 900 })
      await page.goto(`/#data-issues/${issue.id}`)
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      const details = page.getByRole('region', { name: 'Record details' })
      await expect(details.getByText('Last seen')).toBeVisible()
      await expect(details.locator('dd').nth(2)).toContainText('2026')
      await details.screenshot({ path: testInfo.outputPath('record-details.png') })
      await page.getByRole('tab', { name: 'History', exact: true }).click()
      const history = page.getByRole('region', { name: 'History', exact: true })
      const link = history.getByRole('link', { name: previous.reference })
      await expect(link).toBeVisible()
      await page.keyboard.press('Tab')
      await expect(link).toHaveCSS('text-decoration-line', 'underline')
      await expect(link).toBeFocused()
      await history.screenshot({ path: testInfo.outputPath('recurrence-history.png') })
      await page.keyboard.press('Enter')
      await expect(page.getByRole('heading', { name: previous.title })).toBeVisible()
      await expect(page.getByText('Last seen', { exact: true })).toHaveCount(0)
      expect(state.errors).toEqual([])
      expect(state.writes).toEqual([])
    })
  }
}

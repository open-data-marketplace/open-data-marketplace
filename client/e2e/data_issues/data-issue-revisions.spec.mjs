import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

test('issue history compares complete versions on wide and narrow screens', async ({ page }) => {
  // A recorded API projection exercises the rendered version list without changing local issues.
  await uxCatalogue(page)
  const issue = {
    id: 7,
    reference: 'DI-REVISION-DEMO',
    title: 'Customer status is incomplete',
    category: 'QUALITY',
    status: 'TRIAGE',
    closure_outcome: null,
    severity: 'high',
    priority: 'high',
    owner: { id: 2, name: 'Ada' },
    data_domain: { id: 11, name: 'Customer' },
    primary_subject: null,
    target_at: null,
    created_at: '2026-10-29T08:00:00Z',
    updated_at: '2026-10-29T09:00:00Z',
    blocked: false,
    overdue: false,
    version: 3,
    allowed_actions: [],
    description: 'Customer status is missing.',
    expected_state: 'Every record has a status.',
    business_impact: 'Renewal reporting is delayed.',
    reporter: { id: 1, name: 'Reporter' },
    suggested_assignee_id: 2,
    origin: 'MANUAL',
    root_cause: null,
    acceptance_criteria: 'Statuses are complete.',
    resolution_summary: null,
    blocked_reason: null,
    verified_at: null,
    closed_at: null,
    duplicate_of_id: null,
    risk_acceptance_rationale: null,
    risk_review_at: null,
    subjects: [],
  }
  await page.route('**/api/data-issues/7**', (route) => {
    const path = new URL(route.request().url()).pathname
    // Version selection opens the current read-only History details contract.
    if (path.endsWith('/revisions/3'))
      return route.fulfill({
        json: {
          event: null,
          current_version: {
            id: 3,
            revision_number: 3,
            parent_revision_id: 2,
            status: 'TRIAGE',
            change_type: 'TRIAGE_STARTED',
            actor_name: 'Ada',
            reason: null,
            created_at: issue.updated_at,
          },
          previous_version: {
            id: 2,
            revision_number: 2,
            parent_revision_id: 1,
            status: 'NEW',
            change_type: 'EDITED',
            actor_name: 'Ada',
            reason: null,
            created_at: issue.created_at,
          },
          source: 'User',
          captured_fields: [],
          additional_information: [],
          changes: [
            { field: 'status', label: 'Status', before: 'New', after: 'Triage', kind: 'value' },
            {
              field: 'expected_state',
              label: 'Expected outcome',
              before: 'Some records have a status.',
              after: 'Every record has a status.',
              kind: 'text',
            },
          ],
        },
      })
    if (path.endsWith('/revisions'))
      return route.fulfill({
        json: [
          {
            id: 3,
            revision_number: 3,
            parent_revision_id: 2,
            status: 'TRIAGE',
            change_type: 'TRIAGE_STARTED',
            actor_name: 'Ada',
            reason: null,
            created_at: issue.updated_at,
          },
          {
            id: 2,
            revision_number: 2,
            parent_revision_id: 1,
            status: 'NEW',
            change_type: 'EDITED',
            actor_name: 'Ada',
            reason: null,
            created_at: issue.created_at,
          },
          {
            id: 1,
            revision_number: 1,
            parent_revision_id: null,
            status: 'NEW',
            change_type: 'CREATED',
            actor_name: 'Reporter',
            reason: null,
            created_at: issue.created_at,
          },
        ],
      })
    if (path.endsWith('/actions') || path.endsWith('/evidence') || path.endsWith('/external-links'))
      return route.fulfill({ json: [] })
    if (path.endsWith('/events')) return route.fulfill({ json: { items: [], next_cursor: null } })
    return route.fulfill({ json: issue })
  })
  await page.goto('/#data-issues/7')
  await page.getByRole('tab', { name: 'History', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Versions' })).toBeVisible()
  await page.getByRole('button', { name: 'Version 3 · Triage' }).click()
  await expect(page.getByRole('dialog', { name: 'History details' })).toContainText(
    'Expected outcome',
  )
  await expect(page.locator('.history-comparison del').filter({ hasText: 'Some' })).toBeVisible()
  await expect(page.locator('.history-comparison ins').filter({ hasText: 'Every' })).toBeVisible()
  await page.screenshot({ path: '/tmp/data-issue-revisions-wide-light.png', fullPage: true })
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'dark'
  })
  await page.screenshot({ path: '/tmp/data-issue-revisions-wide-dark.png', fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(page.locator('.history-comparison').first()).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.screenshot({ path: '/tmp/data-issue-revisions-narrow-dark.png', fullPage: true })
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'light'
  })
  await page.screenshot({ path: '/tmp/data-issue-revisions-narrow-light.png', fullPage: true })
})

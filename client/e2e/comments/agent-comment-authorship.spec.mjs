import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

async function prepare(page) {
  // The real issue page and shared comments render synthetic API records; live records are never modified.
  await uxCatalogue(page)
  await page.route('**/api/auth/session', (route) =>
    route.fulfill({
      json: {
        id: 42,
        username: 'alex',
        firstname: 'Alex',
        lastname: 'Morgan',
        email: 'alex@example.test',
        role: 'admin',
        is_disabled: false,
        roles_and_responsibilities: [],
      },
    }),
  )
  const issue = {
    id: 15,
    reference: 'DI-COMMENT-ACCEPTANCE',
    title: 'Customer identifier investigation',
    status: 'NEW',
    category: 'QUALITY',
    severity: 'high',
    priority: 'medium',
    closure_outcome: null,
    owner: null,
    reporter: { id: 42, name: 'Alex Morgan' },
    data_domain: { id: 11, name: 'Customer' },
    primary_subject: null,
    target_at: null,
    created_at: '2026-10-24T10:00:00Z',
    updated_at: '2026-10-24T10:00:00Z',
    blocked: false,
    overdue: false,
    version: 1,
    allowed_actions: [],
    description: 'Customer identifiers require investigation.',
    expected_state: null,
    business_impact: null,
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
  await page.route('**/api/data-issues/15**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/events')) return route.fulfill({ json: { items: [], next_cursor: null } })
    if (
      ['/actions', '/evidence', '/external-links', '/revisions'].some((suffix) =>
        path.endsWith(suffix),
      )
    )
      return route.fulfill({ json: [] })
    return route.fulfill({ json: issue })
  })
  const human = {
    id: 892,
    entity_type: 'data_issue',
    entity_id: 15,
    parent_id: null,
    author_id: 42,
    author_agent_id: null,
    author: { type: 'user', id: 42, display_name: 'Alex Morgan' },
    author_name: 'Alex Morgan',
    body: 'The customer identifier issue has been investigated and remediation is planned.',
    created_at: '2026-10-24T10:30:00Z',
    updated_at: '2026-10-24T10:30:00Z',
    deleted_at: null,
    row_version: 1,
    reply_count: 1,
    edited: false,
    can_edit: true,
    can_reply: true,
    can_delete: true,
  }
  const agent = {
    ...human,
    id: 893,
    author_id: null,
    author_agent_id: 7,
    author: { type: 'agent', id: 7, display_name: 'Data Quality Agent' },
    author_name: 'Data Quality Agent',
    body: 'The latest check still fails. This is an attributed investigation update.',
    can_edit: false,
  }
  const rows = [
    agent,
    human,
    {
      ...agent,
      id: 894,
      parent_id: 892,
      reply_count: 0,
      body: 'I will report the next execution result here.',
    },
    {
      ...human,
      id: 895,
      parent_id: 893,
      reply_count: 0,
      body: 'Thank you. Remediation is scheduled with the accountable owner.',
    },
  ]
  const writes = []
  await page.route('**/api/comments/**', async (route) => {
    const request = route.request(),
      path = new URL(request.url()).pathname
    if (request.method() === 'POST') {
      const data = request.postDataJSON()
      writes.push(data)
      const posted = {
        ...human,
        id: 900 + rows.length,
        parent_id: data.parent_id,
        body: data.body,
        reply_count: 0,
      }
      rows.push(posted)
      return route.fulfill({ json: posted, status: 201 })
    }
    if (request.method() === 'PATCH') {
      const current = rows.find((r) => path.endsWith('/' + r.id))
      Object.assign(current, {
        body: request.postDataJSON().body,
        edited: true,
        row_version: current.row_version + 1,
      })
      return route.fulfill({ json: current })
    }
    const parent = path.endsWith('/replies') ? Number(path.split('/').at(-2)) : null
    const items = rows.filter((row) => row.parent_id === parent)
    return route.fulfill({
      json: {
        items,
        total: items.length,
        comment_count: rows.length,
        viewer_id: 42,
        viewer_name: 'Alex Morgan',
        can_post: true,
      },
    })
  })
  return { writes }
}

for (const [label, width, height, theme] of [
  ['1440-light', 1440, 900, 'light'],
  ['1920-light', 1920, 1080, 'light'],
  ['768-dark', 768, 1024, 'dark'],
  ['390-dark', 390, 844, 'dark'],
]) {
  test(`shared issue comments preserve human and agent authors: ${label}`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    const state = await prepare(page)
    await page.goto('/#data-issues/15')
    await page.evaluate((value) => {
      localStorage.setItem('marketplace-theme', value)
      document.documentElement.dataset.theme = value
    }, theme)
    const section = page.getByRole('region', { name: 'Comments', exact: true })
    await section.scrollIntoViewIfNeeded()
    const human = section.locator('[data-comment-id="892"]')
    const agent = section.locator('[data-comment-id="893"]')
    await expect(human.locator(':scope > .comment-item strong')).toHaveText('Alex Morgan')
    await expect(human.locator(':scope > .comment-item .owner-avatar')).toHaveText('AM')
    await expect(agent.locator(':scope > .comment-item strong')).toHaveText('Data Quality Agent')
    await expect(agent.locator(':scope > .comment-item .owner-avatar')).toHaveText('DQ')
    await expect(agent.locator(':scope > .comment-item .comment-author-badge')).toHaveText(
      'AI Agent',
    )
    await expect(
      agent.locator(':scope > .comment-item').getByRole('button', { name: 'Edit', exact: true }),
    ).toHaveCount(0)
    await human.getByRole('button', { name: 'View 1 reply', exact: true }).click()
    await agent.getByRole('button', { name: 'View 1 reply', exact: true }).click()
    await expect(section.locator('[data-comment-id="894"] .comment-author-badge')).toHaveText(
      'AI Agent',
    )
    await expect(section.locator('[data-comment-id="895"] strong')).toHaveText('Alex Morgan')
    await section.screenshot({
      path: `test-results/agent-comments-${label}.png`,
      animations: 'disabled',
    })
    await page.screenshot({
      path: `test-results/agent-comments-page-${label}.png`,
      animations: 'disabled',
    })
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true)
    await agent
      .locator(':scope > .comment-item')
      .getByRole('button', { name: 'Reply', exact: true })
      .click()
    await agent.locator(':scope > form textarea').fill('Reviewed by the accountable person.')
    await agent.getByRole('button', { name: 'Post reply', exact: true }).click()
    await expect.poll(() => state.writes.length).toBe(1)
    expect(state.writes[0]).toEqual({ body: 'Reviewed by the accountable person.', parent_id: 893 })
    await human
      .locator(':scope > .comment-item')
      .getByRole('button', { name: 'Edit', exact: true })
      .click()
    await human.locator('textarea').first().fill('Remediation is confirmed for the next release.')
    await human.getByRole('button', { name: 'Save changes', exact: true }).click()
    await expect(human).toContainText('Remediation is confirmed for the next release.')
    expect(errors).toEqual([])
  })
}

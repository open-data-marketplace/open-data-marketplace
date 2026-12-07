import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

const issue = {
  id: 7,
  reference: 'DI-FOCUS',
  title: 'Review policy identifiers',
  status: 'NEW',
  category: 'QUALITY',
  severity: 'high',
  priority: 'high',
  owner: { id: 2, name: 'Amelie Laurent' },
  reporter: null,
  data_domain: { id: 11, name: 'Insurance reporting' },
  primary_subject: null,
  target_at: '2026-11-24T12:00:00Z',
  created_at: '2026-10-29T08:00:00Z',
  updated_at: '2026-10-29T09:00:00Z',
  blocked: false,
  overdue: false,
  version: 8,
  allowed_actions: ['start_triage', 'edit', 'manage_actions', 'close'],
  description: 'Policy identifier correction.',
  expected_state: null,
  business_impact: null,
  suggested_assignee_id: null,
  origin: 'MANUAL',
  subjects: [],
  root_cause: null,
  acceptance_criteria: null,
  resolution_summary: null,
  blocked_reason: null,
  verified_at: null,
  closed_at: null,
  duplicate_of_id: null,
  closure_outcome: null,
  risk_acceptance_rationale: null,
  risk_review_at: null,
}

const matches = [
  {
    ...issue,
    id: 128,
    reference: 'DI-000128',
    title: 'Missing policy identifiers in daily portfolio reporting',
    description:
      'Policy records arrive without an identifier after the overnight source-system load.',
    status: 'IN_PROGRESS',
    primary_subject: { name: 'Policy portfolio' },
    similarity_label: 'Very similar',
    similarity_score: 0.92,
    match_reasons: [
      { code: 'same_subject', text: 'Same affected data product' },
      { code: 'similar_problem', text: 'Similar problem description' },
    ],
  },
  {
    ...issue,
    id: 94,
    reference: 'DI-000094',
    title: 'Policy identifier mapping fails after the nightly refresh',
    description: 'The daily refresh leaves policy identifiers blank in downstream reporting.',
    status: 'CLOSED',
    primary_subject: { name: 'Policy portfolio' },
    resolution_summary: 'Corrected the identifier mapping and reprocessed the affected records.',
    similarity_label: 'Similar',
    similarity_score: 0.74,
    match_reasons: [
      { code: 'same_domain', text: 'Same data domain' },
      { code: 'similar_problem', text: 'Similar problem description' },
    ],
  },
]
async function fixture(page) {
  // All browser fixtures remain isolated from the development database and real issue writes.
  await uxCatalogue(page)
  const state = { writes: [], calls: [], failAI: false, emptyAI: false, hold: null }
  await page.route('**/api/users/identities?**', (r) => r.fulfill({ json: [] }))
  await page.route('**/api/data-issues**', async (route) => {
    const request = route.request(),
      url = new URL(request.url()),
      path = url.pathname
    if (request.method() !== 'GET') {
      state.writes.push(request.postDataJSON())
      return route.fulfill({
        json: {
          ...issue,
          status: 'CLOSED',
          version: 9,
          closure_outcome: 'DUPLICATE',
          duplicate_of_id: 128,
        },
      })
    }
    if (path === '/api/data-issues')
      return route.fulfill({
        json: {
          items: [issue, ...matches].filter(
            (m) => url.searchParams.get('scope') !== 'open' || m.status !== 'CLOSED',
          ),
          total: 3,
          offset: 0,
          limit: 20,
        },
      })
    if (path.endsWith('/events')) return route.fulfill({ json: { items: [], next_cursor: null } })
    if (/\/(actions|evidence|external-links|revisions|assignment-candidates)$/.test(path))
      return route.fulfill({ json: [] })
    const id = Number(path.split('/').at(-1))
    return route.fulfill({ json: id === 7 ? issue : matches.find((m) => m.id === id) })
  })
  await page.route('**/api/mcp/', async (route) => {
    if (route.request().method() === 'DELETE') return route.fulfill({ status: 204 })
    const message = route.request().postDataJSON()
    if (message.method === 'initialize')
      return route.fulfill({
        headers: { 'Mcp-Session-Id': 'fixture' },
        json: {
          jsonrpc: '2.0',
          id: message.id,
          result: {
            protocolVersion: '2024-11-05',
            capabilities: {},
            serverInfo: { name: 'fixture', version: '1' },
          },
        },
      })
    if (message.method === 'notifications/initialized') return route.fulfill({ status: 202 })
    state.calls.push(message.params)
    if (state.hold) await state.hold
    const result = state.failAI
      ? {
          isError: true,
          content: [
            {
              type: 'text',
              text: JSON.stringify({
                code: 'unavailable',
                message:
                  'AI suggestions are temporarily unavailable. Search by name or description.',
                retryable: true,
              }),
            },
          ],
        }
      : {
          structuredContent: {
            mode: 'existing_issue',
            query_summary: 'Current issue',
            returned_count: state.emptyAI ? 0 : 2,
            items: state.emptyAI
              ? []
              : matches.filter(
                  (m) => message.params.arguments.input.include_closed || m.status !== 'CLOSED',
                ),
            summary: 'Review these matches.',
            warnings: [],
            truncated: false,
          },
        }
    return route.fulfill({
      contentType: 'text/event-stream',
      body: `event: message\ndata: ${JSON.stringify({ jsonrpc: '2.0', id: message.id, result })}\n\n`,
    })
  })
  await page.goto('/#data-issues/7')
  await page.getByText('More actions', { exact: true }).click()
  await page
    .getByRole('button', { name: 'Close as duplicate, invalid or withdrawn', exact: true })
    .click()
  await page.getByLabel('Closure outcome').selectOption('DUPLICATE')
  await page.getByLabel('Reason', { exact: true }).fill('Reviewed as the same underlying problem.')
  await page.getByRole('button', { name: 'Find issue', exact: true }).click()
  await expect(
    page.getByRole('dialog', { name: 'Find an existing data quality issue', exact: true }),
  ).toBeVisible()
  return state
}

test('searches descriptions, handles AI loading/error/empty states, and fills a reviewed closure draft', async ({
  page,
}, testInfo) => {
  const state = await fixture(page)
  const finder = page.getByRole('dialog', {
    name: 'Find an existing data quality issue',
    exact: true,
  })
  await expect(finder.getByRole('button', { name: 'Use selected issue' })).toBeDisabled()
  await finder.getByLabel('Search by name or description').fill('overnight source-system load')
  await finder.getByRole('button', { name: 'Search', exact: true }).click()
  await expect(finder.getByRole('radio')).toHaveCount(1)
  await expect(finder.getByText(matches[0].title, { exact: true })).toBeVisible()
  await finder.getByLabel('Search by name or description').fill('')
  let release
  state.hold = new Promise((resolve) => {
    release = resolve
  })
  await finder.getByRole('button', { name: 'Find similar with AI', exact: true }).click()
  await expect(finder.getByRole('status')).toHaveText('Finding similar issues…')
  await expect(finder.getByRole('button', { name: 'Use selected issue' })).toBeDisabled()
  await page.screenshot({ path: testInfo.outputPath('loading.png') })
  release()
  state.hold = null
  await expect(finder.getByRole('radio')).toHaveCount(2)
  expect(state.calls.at(-1)).toMatchObject({
    name: 'data_issue_find_similar',
    arguments: { input: { issue_id: 7, category: 'QUALITY', include_closed: true, limit: 5 } },
  })
  await finder.getByLabel('Include closed issues').uncheck()
  await expect(finder.getByRole('radio')).toHaveCount(1)
  state.failAI = true
  await finder.getByRole('button', { name: 'Find similar with AI', exact: true }).click()
  await expect(finder.getByRole('alert')).toContainText(
    'AI suggestions are temporarily unavailable',
  )
  await page.screenshot({ path: testInfo.outputPath('error.png') })
  state.failAI = false
  state.emptyAI = true
  await finder.getByRole('button', { name: 'Try again', exact: true }).click()
  await expect(finder.getByText('No matching issues found.', { exact: false })).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('empty.png') })
  state.emptyAI = false
  await finder.getByLabel('Include closed issues').check()
  await expect(finder.getByRole('radio')).toHaveCount(2)
  await finder.getByRole('radio').first().check()
  await finder.getByRole('button', { name: 'Use selected issue' }).click()
  await expect(finder).toHaveCount(0)
  await expect(page.getByLabel('Existing issue ID')).toHaveValue('128')
  await expect(page.getByLabel('Reason', { exact: true })).toHaveValue(
    'Reviewed as the same underlying problem.',
  )
  expect(state.writes).toEqual([])
  // A separate confirmation submits the existing versioned closure command with the chosen identity.
  await page.getByRole('button', { name: 'Confirm', exact: true }).click()
  await expect.poll(() => state.writes.length).toBe(1)
  expect(state.writes[0]).toMatchObject({
    expected_version: 8,
    outcome: 'DUPLICATE',
    duplicate_of_id: 128,
    reason: 'Reviewed as the same underlying problem.',
  })
})

for (const width of [1440, 768, 390])
  for (const theme of ['light', 'dark']) {
    test(`matches the issue finder mockup at ${width}px in ${theme}`, async ({
      page,
    }, testInfo) => {
      // Compare the same selected-result state with the reviewed mockup in both themes and layouts.
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 })
      await fixture(page)
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      const finder = page.getByRole('dialog', {
        name: 'Find an existing data quality issue',
        exact: true,
      })
      await finder.getByRole('button', { name: 'Find similar with AI', exact: true }).click()
      await expect(finder.getByRole('radio')).toHaveCount(2)
      await finder.getByRole('radio').first().check()
      await finder.getByRole('radio').first().focus()
      await expect(finder.getByRole('radio').first()).toBeFocused()
      await page.screenshot({ path: testInfo.outputPath(`finder-${width}-${theme}.png`) })
      expect(await finder.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
        true,
      )
      await expect(finder.getByRole('button', { name: 'Use selected issue' })).toBeInViewport()
      await page.keyboard.press('Escape')
      await expect(finder).toHaveCount(0)
      await expect(page.getByRole('button', { name: 'Find issue', exact: true })).toBeFocused()
      await expect(page.getByLabel('Reason', { exact: true })).toHaveValue(
        'Reviewed as the same underlying problem.',
      )
    })
  }

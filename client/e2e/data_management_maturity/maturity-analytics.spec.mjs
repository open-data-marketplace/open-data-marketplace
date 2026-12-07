import { test, expect } from '../fixtures/browser.mjs'

// Synthetic analytical receipts keep this journey independent of providers and real catalogue data.
const evaluation = {
  evaluation_started_at: '2026-10-27T14:00:00Z',
  evaluation_completed_at: '2026-10-27T14:00:01Z',
  effective_contract_date: '2026-10-27',
  effective_contract_timezone: 'UTC',
  mode: 'current_live',
}
const key = 'data_assets_without_description'
const definition = {
  key,
  definition_version: '1.0.0',
  label: 'Assets without description',
  description: 'Current Asset documentation completeness.',
  entity_type: 'data_asset',
  classification: 'gap',
  desired_direction: 'lower_is_better',
  numerator_explanation: 'Eligible Assets without a description.',
  denominator_explanation: 'Eligible Assets.',
  domain_attribution: 'Source System Data Domain.',
  caveats: [],
  drilldown_supported: true,
}
const filters = {
  requested_domain_ids: [20],
  resolved_domain_ids: [20],
  domain_scope: 'direct',
  include_enterprise_shared: false,
  include_unassigned: false,
  kpi_keys: [key],
}
const metric = {
  kpi_key: key,
  definition_version: '1.0.0',
  numerator: 4,
  denominator: 10,
  percentage: 40,
  percentage_status: 'available',
}
const overview = {
  definitions: [definition],
  summary: [metric],
  filters,
  evaluation,
  rows: [
    { attribution: { kind: 'domain', domain_id: 20, domain_name: 'Finance' }, metrics: [metric] },
  ],
}

// The live maturity entry uses the unified assistant; legacy analytical cards are covered by component tests.
const conversationId = 'a7651ea6-3b73-4166-8a03-026de50a1fa2'
const questions = [
  ['Which Products have overlapping gaps?', 'Overlapping gaps need coordinated review.'],
  [
    'Which Source Systems account for missing descriptions?',
    'Source System documentation contributes to the current gaps.',
  ],
  [
    'Why do Products lack current contractual coverage?',
    'Contract coverage categories overlap and are non-additive.',
  ],
  ['Who should we involve in the review?', 'The assigned Data Product Owner remains accountable.'],
  [
    'Prepare a domain review briefing.',
    'This briefing describes current state; no actions have been allocated.',
  ],
]
async function prepare(page, partial = false) {
  // Exercise the same streamed conversation transport used by the full assistant without external providers.
  const submitted = []
  const source = {
    entity_type: 'data_product',
    entity_id: 101,
    name: 'Fixture Product',
    description: 'A bounded example for domain review.',
    status: 'published',
    url: '#products/101',
    evidence: [],
  }
  const conversation = {
    id: conversationId,
    title: 'Finance review',
    created_at: '2026-10-29T10:00:00Z',
    updated_at: '2026-10-29T10:00:00Z',
    turns: [],
  }
  await page.route('**/api/**', async (route) => {
    const request = route.request(),
      path = new URL(request.url()).pathname
    if (path === '/api/config/public')
      return route.fulfill({
        json: { access_mode: 'private', authentication_enabled: true, registration_enabled: false },
      })
    if (path === '/api/auth/session')
      return route.fulfill({
        json: {
          id: 7,
          username: 'analytics-fixture',
          firstname: 'Fixture',
          lastname: 'Steward',
          email: 'steward@example.test',
          role: 'central_data_steward',
          is_disabled: false,
          roles_and_responsibilities: [],
        },
      })
    if (path === '/api/agent/readiness') return route.fulfill({ json: { ready: true } })
    if (path === '/api/data-products/ownership-tasks/me/summary')
      return route.fulfill({ json: { open: 0, completed: 0 } })
    if (path === '/api/data-use-contracts/reviews/me/summary')
      return route.fulfill({ json: { pending: 0, approved: 0, rejected: 0, completed_by_me: 0 } })
    if (path === '/api/domains')
      return route.fulfill({
        json: [{ id: 20, name: 'Finance', description: 'Finance review scope.' }],
      })
    if (path === '/api/authorization/capabilities')
      return route.fulfill({ json: { read: true, create: false, edit: false } })
    if (path === '/api/data-management-maturity/overview') return route.fulfill({ json: overview })
    if (path === '/api/data-management-maturity/coverage/overview')
      return route.fulfill({
        status: 503,
        json: { detail: 'Coverage is outside this governance fixture' },
      })
    if (path === '/api/agent/conversations')
      return route.fulfill({ json: request.method() === 'POST' ? conversation : [] })
    if (path.endsWith('/investigation'))
      return route.fulfill({ json: { revision: 1, context: { evidence_refs: [] } } })
    if (path === `/api/agent/conversations/${conversationId}`)
      return route.fulfill({ json: conversation })
    if (
      path === `/api/agent/conversations/${conversationId}/messages` &&
      request.method() === 'POST'
    ) {
      const body = request.postDataJSON()
      submitted.push(body)
      const answer =
        questions.find(([question]) => question === body.message)?.[1] ?? questions[4][1]
      const text = `${answer} [Fixture Product](#products/101).${partial ? ' Some evidence is unavailable.' : ''}`
      const messageId = `2b705a33-b082-41df-b9be-${String(submitted.length).padStart(12, '0')}`
      const events = [
        { type: 'message_started', text: '', sequence: 1 },
        { type: 'answer_delta', text, sequence: 2 },
        { type: 'message_completed', text, sequence: 3, partial },
      ]
        .map(
          (event) =>
            `event: ${event.type}\ndata: ${JSON.stringify({ ...event, conversation_id: conversationId, message_id: messageId, sources: [source], degraded: false })}\n\n`,
        )
        .join('')
      return route.fulfill({ body: events, contentType: 'text/event-stream' })
    }
    return route.fulfill({
      status: 404,
      json: { detail: 'Outside the analytical conversation fixture' },
    })
  })
  return submitted
}
async function open(page) {
  // The drawer and full assistant share the selected domain scope and conversation.
  await page.goto('/#data-management-maturity?domains=20')
  await page.getByRole('button', { name: 'Ask AI about data management maturity' }).click()
  const panel = page.getByRole('dialog', { name: 'AI Assistant' })
  await expect(panel.getByRole('textbox', { name: 'Ask about marketplace data' })).toBeVisible()
  return panel
}
async function ask(panel, question, answer) {
  // Wait for the completed answer before sending another question in the same investigation.
  const input = panel.getByRole('textbox', { name: 'Ask about marketplace data' })
  await input.fill(question)
  await input.press('Enter')
  await expect(panel.getByText(answer, { exact: false }).first()).toBeVisible()
  await expect(input).toBeEnabled()
}
test('five analytical questions retain grounded links and the selected domain scope', async ({
  page,
}, testInfo) => {
  const submitted = await prepare(page)
  const panel = await open(page)
  for (const [question, answer] of questions) await ask(panel, question, answer)
  expect(submitted).toHaveLength(5)
  for (const request of submitted) {
    expect(request.page_context.origin).toBe('maturity')
    expect(request.page_context.scope.domain_ids).toEqual([20])
  }
  await expect(
    panel.getByRole('link', { name: 'Fixture Product', exact: true }).first(),
  ).toHaveAttribute('href', '#products/101')
  await page.screenshot({
    path: testInfo.outputPath('maturity-analytical-conversation.png'),
    fullPage: true,
  })
})
test('analytical conversations and partial evidence fit responsive panels in both themes', async ({
  page,
}, testInfo) => {
  await prepare(page, true)
  for (const [width, height, theme] of [
    [1440, 1000, 'light'],
    [768, 1024, 'dark'],
    [390, 844, 'light'],
    [390, 844, 'dark'],
  ]) {
    await page.setViewportSize({ width, height })
    const panel = await open(page)
    await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
    await ask(panel, ...questions[4])
    await expect(
      panel.getByText('Some evidence is unavailable.', { exact: false }).first(),
    ).toBeVisible()
    const box = await panel.boundingBox()
    expect(box.x).toBeGreaterThanOrEqual(0)
    expect(box.x + box.width).toBeLessThanOrEqual(width)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({
      path: testInfo.outputPath(`maturity-analytics-${width}-${theme}.png`),
      fullPage: true,
    })
    await panel.getByRole('button', { name: 'Close maturity assistant' }).click()
  }
})

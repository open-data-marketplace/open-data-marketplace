import { mkdir, readFile } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

// Fixture identities are deliberately synthetic; all provider and catalogue transport is intercepted.
const key = 'data_products_without_consuming_use_cases'
const definition = {
  key,
  definition_version: '1.0.0',
  label: 'Products without current contracted Use Cases',
  description: 'Current contractual coverage, not runtime consumption.',
  entity_type: 'data_product',
  classification: 'gap',
  desired_direction: 'lower_is_better',
  numerator_explanation: 'Published products without qualifying consumers.',
  denominator_explanation: 'Published Data Products.',
  domain_attribution: 'Direct Data Domain.',
  caveats: ['Discovery links do not establish contractual coverage.'],
  drilldown_supported: true,
}
const evaluation = {
  evaluation_started_at: '2026-10-27T14:00:00Z',
  evaluation_completed_at: '2026-10-27T14:00:01Z',
  effective_contract_date: '2026-10-27',
  effective_contract_timezone: 'UTC',
  mode: 'current_live',
}
const filters = {
  requested_domain_ids: [10, 20],
  resolved_domain_ids: [10, 20],
  domain_scope: 'direct',
  include_enterprise_shared: false,
  include_unassigned: false,
  kpi_keys: [key],
}
const metric = (numerator, denominator) => ({
  kpi_key: key,
  definition_version: '1.0.0',
  numerator,
  denominator,
  percentage: denominator ? (numerator / denominator) * 100 : null,
  percentage_status: denominator ? 'available' : 'not_applicable',
})
const overview = {
  definitions: [definition],
  summary: [metric(2, 4)],
  filters,
  evaluation,
  rows: [
    {
      attribution: { kind: 'domain', domain_id: 10, domain_name: 'Customer' },
      metrics: [metric(2, 4)],
    },
    {
      attribution: { kind: 'domain', domain_id: 20, domain_name: 'Finance' },
      metrics: [metric(0, 0)],
    },
  ],
}
const recordPage = {
  definition,
  population: 'numerator',
  applied_scope: { kind: 'summary', ...filters },
  metric: metric(7, 12),
  total: 7,
  page: 1,
  page_size: 5,
  evaluation,
  records: Array.from({ length: 5 }, (_, index) => ({
    id: 101 + index,
    display_name: `Fixture product ${101 + index}`,
    status: 'published',
    attribution: { kind: 'domain', domain_id: 10, domain_name: 'Customer' },
    matches_numerator: true,
    reason_code: 'no_current_contracted_use_cases',
    reason: 'No current contracted Use Cases.',
  })),
}
function answer(message, requestedScope) {
  let block = { kind: 'overview', data: overview }
  if (message.includes('products')) block = { kind: 'records', data: recordPage }
  if (message.toLowerCase().includes('quality'))
    block = {
      kind: 'quality_insights',
      tool_name: 'get_data_products_with_low_quality',
      data: {
        summary: {
          total_entities_evaluated: 4,
          findings: 1,
          coverage_gaps: 0,
          quality_risks: 1,
          partial_coverage: 1,
        },
        items: [
          {
            entity_type: 'data_product',
            entity_id: 22,
            name: 'Customer Product',
            url: '#products/22',
            finding_type: 'low_quality',
            severity: 'high',
            quality_score: '72.50',
            rag_status: 'red',
            assessment_coverage: '100.00',
            reason: 'The current assessment is red.',
            recommendation: 'Investigate the failed checks.',
            associated_assets: [
              {
                entity_type: 'data_asset',
                entity_id: 44,
                name: 'Customer table',
                url: '#assets/44',
              },
            ],
          },
        ],
        pagination: { limit: 25, offset: 0, total: 1, has_more: false },
        limitations: ['Current state only.'],
      },
    }
  if (message.startsWith('Explain'))
    block = {
      kind: 'explanation',
      data: {
        definition,
        entity: {
          entity_id: 106,
          entity_type: 'data_product',
          name: 'Fixture product 106',
          status: 'published',
          canonical_url: '#products/106',
        },
        authorization_scope: 'enterprise',
        applied_scope: recordPage.applied_scope,
        eligible: true,
        matches_numerator: true,
        reasons: [
          {
            code: 'no_current_contracted_use_cases',
            message: 'No current qualifying contractual consumers.',
          },
        ],
        evidence: [
          {
            kind: 'contract',
            evidence_id: 501,
            summary: 'Expired contract 501',
            qualifies: false,
            reason_code: 'contract_expired',
            details: {
              distinct_qualifying_consumer_count: 0,
              contract_id: 501,
              association_id: 601,
              status: 'expired',
              start_date: '2025-01-01',
              end_date: '2025-12-31',
              qualifies: false,
              reason_codes: ['contract_expired'],
            },
          },
        ],
        evidence_pagination: {
          total: 1,
          offset: 0,
          limit: 25,
          returned: 1,
          has_more: false,
          complete: true,
        },
        caveats: ['Contractual coverage is not runtime usage.'],
        evaluation,
      },
    }
  if (/reuse|value case/.test(message)) {
    const reuse = message.includes('reuse')
    block = {
      kind: reuse ? 'consumption_insights' : 'business_value_insights',
      data: {
        metadata: {
          threshold_used: reuse ? 2 : 1,
          filters_applied: { domain_ids: [10, 20] },
          total: 1,
          limit: 3,
          offset: 0,
          returned: 1,
          has_more: false,
          evidence_limit_per_item: 10,
          generated_at: '2026-10-27T14:00:00Z',
          ...(reuse
            ? {
                effective_contract_date: '2026-10-27',
                deduplication_basis:
                  'Distinct active Use Cases across discovery links and current approved contracts.',
              }
            : { statuses_evaluated: ['active'] }),
        },
        items: [
          reuse
            ? {
                data_product_id: 101,
                data_product_name: 'Fixture reuse Product',
                data_product_url: '#products/101',
                data_product_status: 'published',
                data_domain_id: 10,
                data_domain_name: 'Customer',
                finding_type: 'limited_consumption_evidence',
                consuming_use_case_count: 1,
                linked_active_use_case_count: 1,
                approved_contract_count: 0,
                implemented_contract_count: 0,
                consuming_use_cases: [],
                consuming_use_cases_truncated: false,
                reason: 'One registered consumer, below the minimum of two.',
                recommendation: 'Confirm the registered relationships.',
              }
            : {
                use_case_id: 55,
                use_case_name: 'Fixture value Initiative',
                use_case_url: '#use-cases/55',
                use_case_status: 'active',
                data_domain_id: 10,
                data_domain_name: 'Customer',
                use_case_owner_id: 7,
                finding_type: 'incomplete_business_value_evidence',
                business_value_count: 1,
                meaningful_business_value_count: 0,
                required_meaningful_business_values: 1,
                evidence: [
                  {
                    business_value_id: 66,
                    name: 'Faster reviews',
                    value_type: 'QUANTITATIVE',
                    category: 'PRODUCTIVITY',
                    estimated_value: null,
                    unit: null,
                    frequency: 'ONE_OFF',
                    recurrence_period: null,
                    impact: 'MEDIUM',
                    source: 'MANUAL',
                    meaningful: false,
                    failed_checks: ['invalid_measurement'],
                  },
                ],
                evidence_truncated: false,
                reason: 'Recorded measurement is incomplete.',
                recommendation: 'Strengthen the recorded measurement.',
              },
        ],
        limitations: [
          reuse
            ? 'Registered evidence, not runtime usage.'
            : 'Recorded completeness, not verified financial outcomes.',
        ],
      },
    }
  }
  if (message.includes('owns')) {
    block = {
      kind: 'responsibilities',
      data: {
        applied_scope: filters,
        evaluation,
        definitions: [],
        limitations: [],
        request: { entity_refs: [{ entity_type: 'data_product', entity_id: 101 }] },
        entity_total: 1,
        assignment_total: 1,
        records: [
          {
            entity: {
              entity_type: 'data_product',
              entity_id: 101,
              name: 'Fixture reuse Product',
              status: 'published',
              canonical_url: '#products/101',
            },
            attribution: { kind: 'domain', domain_id: 10, domain_name: 'Customer' },
            ownership_status: 'assigned',
            missing_roles: [],
            assignment_total: 1,
            assignments_truncated: false,
            assignments: [
              {
                role: 'data_product_owner',
                person: { id: 7, display_name: 'Fixture Owner', is_disabled: false },
                assignment_scope: 'Product',
                origin: 'direct',
                source_entity_type: 'data_product',
                source_entity_id: 101,
                accountability: 'established',
              },
            ],
          },
        ],
      },
    }
  }
  const downstream = message.includes('downstream')
  return {
    conversation_id: 'a7651ea6-3b73-4166-8a03-026de50a1fa2',
    message_id: '2b705a33-b082-41df-b9be-5863cbf59720',
    answer: downstream
      ? 'Technical lineage and downstream impact analysis are unavailable in this maturity assistant. Missing or unavailable lineage is not proof of no downstream impact.'
      : block.kind === 'explanation'
        ? 'This product has no current qualifying contractual consumer. Review the contract evidence.'
        : 'Here is the current governance evidence. No overall score is calculated.',
    needs_clarification: false,
    suggested_questions: [],
    blocks: downstream ? [] : [block],
    applied_scope: {
      ...filters,
      ...requestedScope,
      resolved_domain_ids: requestedScope.domain_ids ?? [10, 20],
    },
    evaluation,
    limitations: ['Current state only. Contractual coverage is not runtime usage.'],
  }
}
async function prepare(page) {
  let failure = false
  let forbidden = false
  let responseDelay = 150
  const messages = []
  await page.route('**/api/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    if (path === '/api/config/public')
      return route.fulfill({
        json: { access_mode: 'private', authentication_enabled: true, registration_enabled: false },
      })
    if (path === '/api/auth/session')
      return route.fulfill({
        json: {
          id: 7,
          username: 'test-admin',
          firstname: 'Fixture',
          lastname: 'Administrator',
          email: 'admin@example.test',
          role: 'admin',
          is_disabled: false,
          roles_and_responsibilities: [],
        },
      })
    if (path === '/api/authorization/capabilities')
      return route.fulfill({
        json: { resource_type: url.searchParams.get('resource_type'), read: true, edit: false },
      })
    if (path === '/api/domains')
      return route.fulfill({
        json: [
          { id: 10, name: 'Customer', description: '' },
          { id: 20, name: 'Finance', description: '' },
        ],
      })
    if (path === '/api/data-management-maturity/overview') return route.fulfill({ json: overview })
    if (path === '/api/data-management-maturity/coverage/overview')
      return route.fulfill({ json: { summary: [], rows: [], filters, evaluation } })
    if (path.endsWith('/records')) {
      if (url.searchParams.get('page') === '2')
        return route.fulfill({
          json: {
            ...recordPage,
            page: 2,
            records: [{ ...recordPage.records[0], id: 106, display_name: 'Fixture product 106' }],
          },
        })
      return route.fulfill({ json: recordPage })
    }
    if (path === '/api/data-management-maturity/assistant/messages') {
      const body = request.postDataJSON()
      messages.push(body)
      await new Promise((resolve) => setTimeout(resolve, responseDelay))
      if (forbidden) return route.fulfill({ status: 403, json: { detail: 'Forbidden' } })
      if (failure)
        return route.fulfill({
          status: 503,
          json: {
            detail: 'Unavailable. Reference: 0123456789abcdef0123456789abcdef',
          },
        })
      const response = answer(body.message, body.scope)
      if (body.message === 'Long analysis fixture')
        response.answer = 'Current registered maturity evidence. '.repeat(180)
      return route.fulfill({ json: response })
    }
    if (path === '/api/data-products/101' || path === '/api/data-products/106')
      return route.fulfill({
        status: 404,
        json: { detail: 'Fixture route reached' },
      })
    return route.fulfill({ json: [] })
  })
  return {
    messages,
    fail: (value) => {
      failure = value
    },
    forbid: () => {
      forbidden = true
    },
    delay: (milliseconds) => {
      responseDelay = milliseconds
    },
  }
}
const output = 'test-results/maturity-assistant-screenshots'
for (const theme of ['light', 'dark']) {
  for (const width of [1440, 390]) {
    test(`maturity Ask AI matches Products colours at ${width}px in ${theme} mode`, async ({
      page,
    }, testInfo) => {
      // Compare rendered states so both entry points stay aligned with the active brand palette.
      await prepare(page)
      const catalogue = JSON.parse(
        await readFile(new URL('../fixtures/page-header-responses.json', import.meta.url), 'utf8'),
      )
      await page.route('**/api/data-products/discovery?**', (route) =>
        route.fulfill({
          json: catalogue[
            'GET /api/data-products/discovery?search=&sort=name-asc&offset=0&limit=20'
          ].body,
        }),
      )
      await page.setViewportSize({ width, height: 900 })
      const colours = async (button) =>
        button.evaluate((element) => {
          const style = getComputedStyle(element)
          return {
            text: style.color,
            border: style.borderColor,
            background: style.backgroundColor,
            outline: style.outlineColor,
          }
        })
      const productColours = []
      for (const [route, label] of [
        ['products', 'Ask AI to find a data product'],
        ['data-management-maturity', 'Ask AI about data management maturity'],
      ]) {
        await page.goto(`/#${route}`)
        await page.evaluate((value) => {
          document.documentElement.dataset.theme = value
        }, theme)
        const button = page.getByRole('button', { name: label, exact: true })
        await expect(button).toBeEnabled()
        await page.mouse.move(0, 0)
        for (const state of ['default', 'hover', 'focus']) {
          if (state === 'hover') await button.hover()
          if (state === 'focus') {
            await page.mouse.move(0, 0)
            await button.focus()
            await expect(button).toBeFocused()
          }
          if (route === 'products') productColours.push(await colours(button))
          else expect(await colours(button)).toEqual(productColours.shift())
        }
        await page.screenshot({ path: testInfo.outputPath(`${route}-${theme}-${width}.png`) })
      }
    })
  }
}
async function ask(panel, text) {
  const input = panel.getByRole('textbox', { name: 'Ask about data management maturity' })
  await input.fill(text)
  await input.press('Enter')
  await expect(
    panel.getByText('Analysing current governance information…', { exact: true }),
  ).toBeVisible()
  await expect(input).toBeEnabled()
}

// These assertions target the retired maturity-only panel; the unified flow below is the active UI contract.
test.skip('reuse and value evidence preserve caveats; ownership does not imply downstream impact', async ({
  page,
}, testInfo) => {
  await prepare(page)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.goto('/#data-management-maturity?domains=10,20')
  await page.getByRole('button', { name: 'Ask AI about data management maturity' }).click()
  const panel = page.getByRole('dialog', { name: 'AI Assistant' })
  await ask(panel, 'Where have we invested in published products with little evidence of reuse?')
  const reuse = panel.getByRole('region', {
    name: 'Published Products with absent or limited reuse evidence',
  })
  await expect(reuse.getByRole('link', { name: 'Fixture reuse Product' })).toHaveAttribute(
    'href',
    '#products/101',
  )
  await expect(reuse).toContainText('Minimum: 2 consuming Use Cases')
  await expect(reuse).toContainText('not observed runtime usage')
  await expect(reuse).toContainText('Showing 1 of 1 findings')
  await reuse.screenshot({ path: testInfo.outputPath('reuse-evidence-card.png') })
  await ask(panel, 'Which initiatives still need their value case strengthened?')
  const value = panel.getByRole('region', {
    name: 'Use Cases needing stronger Business Value evidence',
  })
  await expect(value.getByRole('link', { name: 'Fixture value Initiative' })).toHaveAttribute(
    'href',
    '#use-cases/55',
  )
  await expect(value).toContainText('0 complete of 1 recorded')
  await expect(value).toContainText('not proof that an initiative has no business value')
  await value.getByText('Faster reviews · Incomplete').click()
  await expect(value.getByText('invalid measurement')).toBeVisible()
  await value.screenshot({ path: testInfo.outputPath('value-evidence-card.png') })
  for (const [width, height] of [
    [1440, 900],
    [768, 1024],
    [320, 740],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height })
      await page.evaluate((theme) => {
        document.documentElement.dataset.theme = theme
      }, theme)
      await value.scrollIntoViewIfNeeded()
      const bounds = await panel.boundingBox()
      expect(bounds.x).toBeGreaterThanOrEqual(0)
      expect(bounds.x + bounds.width).toBeLessThanOrEqual(width)
      const horizontalOverflow = await panel.evaluate(
        (element) => element.scrollWidth > element.clientWidth,
      )
      expect(horizontalOverflow).toBe(false)
      await page.screenshot({ path: testInfo.outputPath(`value-${width}-${theme}.png`) })
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 })
  await ask(panel, 'Who owns Data Product ID 101 from the returned finding?')
  await expect(panel.getByText('data product owner: Fixture Owner', { exact: true })).toBeVisible()
  await expect(panel.getByText('Enabled user', { exact: false })).toBeVisible()
  await ask(panel, 'Does that product affect downstream assets?')
  await expect(
    panel.getByText(/Missing or unavailable lineage is not proof of no downstream impact/),
  ).toBeVisible()
  expect(errors).toEqual([])
})

test.skip('maturity assistant grounds comparisons, records, explanations and overview navigation', async ({
  page,
}) => {
  const fixture = await prepare(page)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await mkdir(output, { recursive: true })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/#data-management-maturity?domains=10,20&display=percentages')
  const trigger = page.getByRole('button', { name: 'Ask AI about data management maturity' })
  await expect(trigger).toBeEnabled()
  await page.screenshot({ path: `${output}/maturity-assistant-closed.png` })
  await trigger.focus()
  await trigger.press('Enter')
  const panel = page.getByRole('dialog', { name: 'AI Assistant' })
  await expect(panel).toBeVisible()
  await expect(panel.getByRole('textbox')).toBeFocused()
  await page.screenshot({ path: `${output}/maturity-analytics-initial.png` })
  await expect(
    panel.getByRole('button', {
      name: 'Which products lack both Business Terms and contracted consumers?',
    }),
  ).toBeVisible()
  await ask(panel, 'Which domains need attention?')
  await expect(panel.getByRole('heading', { name: 'Current maturity comparison' })).toBeVisible()
  await expect(panel.getByText('Not applicable', { exact: false })).toBeVisible()
  await expect(panel.getByText('Customer', { exact: true })).toBeVisible()
  await expect(panel.getByText('Finance', { exact: true })).toBeVisible()
  expect(
    await panel.locator('.agent-message-region').locator('.maturity-assistant__scope').count(),
  ).toBe(0)
  await expect(
    panel.getByRole('button', { name: 'Start a new maturity conversation' }),
  ).toBeVisible()
  await page.screenshot({ path: `${output}/maturity-assistant-comparison.png` })
  await ask(panel, 'Show products without contracted use cases')
  await expect(panel.getByRole('link', { name: 'Fixture product 101' })).toBeVisible()
  await panel.getByRole('button', { name: 'Show more', exact: true }).click()
  await expect(panel.getByRole('link', { name: 'Fixture product 106' })).toBeVisible()
  await expect.poll(() => fixture.messages.length).toBe(2)
  await panel.getByRole('button', { name: 'Explain', exact: true }).click()
  await panel.getByText('Expired contract 501', { exact: true }).click()
  await expect(panel.getByText('contract_expired', { exact: true }).first()).toBeVisible()
  await page.screenshot({ path: `${output}/maturity-assistant-explanation.png` })
  await panel.getByRole('textbox').press('Escape')
  await expect(panel).toBeHidden()
  await expect(trigger).toBeFocused()
  expect(page.url()).toContain('display=percentages')
  await trigger.click()
  await expect(panel.getByRole('heading', { name: 'Record explanation' })).toBeVisible()
  await panel.getByRole('button', { name: 'Open in overview' }).last().click()
  await expect(page.getByRole('dialog', { name: /Products without current/ })).toBeVisible()
  expect(page.url()).toContain(`drill=${key}`)
  expect(page.url()).toContain('domains=10%2C20')
  await page.getByRole('button', { name: 'Close KPI records' }).click()
  await panel.getByRole('link', { name: 'Fixture product 106' }).last().click()
  await expect(page).toHaveURL(/#products\/106$/)
  expect(errors).toEqual([])
})

test.skip('saved evidence survives reload and opaque continuation advances the checked page', async ({
  page,
}, testInfo) => {
  await prepare(page)
  const conversation = 'a7651ea6-3b73-4166-8a03-026de50a1fa2'
  const evidence = '26d77784-340d-4905-8bed-6b6d5e7ae834'
  const continuation = '5ef3634c-9ec1-43e1-9e82-5ec01dcf4691'
  let continuationCalls = 0
  await page.route('**/api/data-management-maturity/assistant/messages', async (route) => {
    await route.fulfill({
      json: {
        ...answer('Show products', { domain_ids: [10, 20] }),
        conversation_id: conversation,
        answer:
          '7 eligible records; page 1 contains 5 records. The explanation could not be completed.',
        status: 'partial',
        blocks: [
          {
            kind: 'records',
            data: recordPage,
            evidence_id: evidence,
            continuation_ref: continuation,
          },
        ],
      },
    })
  })
  await page.route('**/api/data-management-maturity/assistant/investigations/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/continuations/' + continuation)) {
      continuationCalls++
      return route.fulfill({
        json: {
          page: {
            ...recordPage,
            page: 2,
            records: [{ ...recordPage.records[0], id: 106, display_name: 'Fixture product 106' }],
          },
          continuation_ref: null,
          notice: 'This is a fresh live query; records may have changed since the previous page.',
        },
      })
    }
    if (path.endsWith('/evidence/' + evidence))
      return route.fulfill({
        json: {
          evidence_id: evidence,
          summary: '7 eligible records; 5 shown.',
          source_capability: 'maturity_records',
          observed_at: evaluation.evaluation_completed_at,
          expires_at: '2026-10-30T14:00:00Z',
          payload: {},
        },
      })
    return route.fulfill({ json: { context: { evidence_refs: [evidence] }, revision: 2 } })
  })
  await page.goto('/#data-management-maturity?domains=10,20&display=percentages')
  await page.getByRole('button', { name: 'Ask AI about data management maturity' }).click()
  const panel = page.getByRole('dialog', { name: 'AI Assistant' })
  const question = panel.getByRole('textbox', { name: 'Ask about data management maturity' })
  await question.fill('Show products')
  await question.press('Enter')
  await expect(
    panel.getByText('The explanation could not be completed.', { exact: false }),
  ).toBeVisible()
  await panel.getByRole('button', { name: 'Show more' }).click()
  await expect(panel.getByText('Fixture product 106')).toBeVisible()
  expect(continuationCalls).toBe(1)
  await page.reload()
  await page.getByRole('button', { name: 'Ask AI about data management maturity' }).click()
  await expect(page.getByText('Restored evidence: 7 eligible records; 5 shown.')).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('slice1-restored-desktop-light.png') })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'dark'
  })
  await page.screenshot({ path: testInfo.outputPath('slice1-restored-390-dark.png') })
})

test.skip('maturity assistant handles errors, scopes, long conversations, responsive themes and lost access', async ({
  page,
}) => {
  const fixture = await prepare(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/#data-management-maturity?domains=10,20')
  await page.getByRole('button', { name: 'Ask AI about data management maturity' }).click()
  const panel = page.getByRole('dialog', { name: 'AI Assistant' })
  fixture.fail(true)
  await ask(panel, 'Compare Customer and Finance')
  await expect(panel.getByRole('alert')).toContainText('currently unavailable')
  await expect(panel.getByRole('alert')).toContainText(
    'Support reference: 0123456789abcdef0123456789abcdef',
  )
  fixture.fail(false)
  await panel.getByRole('button', { name: 'Retry question' }).click()
  await expect(panel.getByRole('heading', { name: 'Current maturity comparison' })).toBeVisible()
  await page.evaluate(() => {
    location.hash = 'data-management-maturity?domains=20'
  })

  await expect(panel).toBeVisible()
  for (let index = 0; index < 5; index++) await ask(panel, `Compare current coverage ${index}`)
  await page.screenshot({ path: `${output}/maturity-assistant-long.png` })
  const scrollBody = panel.locator('.agent-message-region')
  await scrollBody.evaluate((element) => {
    element.scrollTop = 0
  })
  await expect(panel.getByRole('button', { name: 'Jump to latest' })).toBeVisible()
  await panel.getByRole('button', { name: 'Jump to latest' }).click()
  await panel.getByRole('button', { name: 'Start a new maturity conversation' }).click()
  await ask(panel, 'Long analysis fixture')
  await expect(panel.locator('.maturity-assistant__prose')).toContainText(
    'Current registered maturity evidence.',
  )
  await page.screenshot({ path: `${output}/maturity-assistant-long-response.png` })
  await fixture.delay(10000)
  const composer = panel.getByRole('textbox', { name: 'Ask about data management maturity' })
  await composer.fill('Cancel the pending analysis')
  await composer.press('Enter')
  await expect(panel.getByRole('button', { name: 'Stop response' })).toBeVisible()
  await panel.getByRole('button', { name: 'Stop response' }).click()
  await expect(panel.getByRole('alert')).toContainText('Response cancelled')
  fixture.delay(150)
  for (const [width, height] of [
    [1440, 900],
    [1920, 1080],
    [768, 1024],
    [320, 740],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height })
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      const bounds = await panel.boundingBox()
      expect(bounds.x).toBeGreaterThanOrEqual(0)
      expect(bounds.x + bounds.width).toBeLessThanOrEqual(width)
      if (width >= 1100) {
        expect(bounds.width).toBe(1250)
        expect(Math.abs(bounds.x - (width - bounds.width) / 2)).toBeLessThanOrEqual(1)
      }
      expect(bounds.y + bounds.height).toBeLessThanOrEqual(height)
      expect(await panel.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
        true,
      )
      await expect(panel.getByRole('textbox')).toBeVisible()
      const composerBounds = await panel.locator('.agent-composer').boundingBox()
      expect(composerBounds.y + composerBounds.height).toBeLessThanOrEqual(height)
      expect(composerBounds.height).toBeGreaterThanOrEqual(48)
      if (width === 320) {
        const placeholderFit = await panel.locator('textarea').evaluate((element) => ({
          clientHeight: element.clientHeight,
          scrollHeight: element.scrollHeight,
        }))
        expect(placeholderFit.scrollHeight).toBeLessThanOrEqual(placeholderFit.clientHeight + 1)
      }
      await page.screenshot({ path: `${output}/maturity-assistant-${width}-${theme}.png` })
    }
  }
  await page.setViewportSize({ width: 720, height: 450 })
  await page.evaluate(() => {
    document.documentElement.style.fontSize = '200%'
  })
  await expect(panel.getByRole('textbox')).toBeVisible()
  const zoomComposer = await panel.locator('.agent-composer').boundingBox()
  expect(zoomComposer.y + zoomComposer.height).toBeLessThanOrEqual(450)
  await page.screenshot({ path: `${output}/maturity-assistant-zoom.png` })
  await page.evaluate(() => {
    document.documentElement.style.fontSize = ''
  })
  await panel.getByRole('button', { name: 'Start a new maturity conversation' }).click()
  await expect(panel.locator('article')).toHaveCount(0)
  fixture.forbid()
  await panel.getByRole('textbox').fill('Compare Customer')
  await panel.getByRole('textbox').press('Enter')
  await expect(panel).toHaveCount(0)
  await expect(page.getByRole('heading', { name: 'Access denied', exact: true })).toBeVisible()
})

test.skip('maturity assistant renders quality findings and navigates to related Assets', async ({
  page,
}, testInfo) => {
  await prepare(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/#data-management-maturity?domains=10,20')
  await page.getByRole('button', { name: 'Ask AI about data management maturity' }).click()
  const panel = page.getByRole('dialog', { name: 'AI Assistant' })

  await ask(panel, 'Show Data Products with low quality')

  await expect(panel.getByRole('heading', { name: 'Data Products with low quality' })).toBeVisible()
  await expect(panel.locator('.maturity-quality-insights h3')).toHaveText(
    'Data Products with low quality',
  )
  await expect(panel.getByText('72.50%')).toBeVisible()
  await expect(panel.getByText('Quality risks1')).toBeVisible()
  await panel.locator('.agent-message-region').evaluate((element) => {
    element.scrollTop = 0
  })
  await page.screenshot({ path: testInfo.outputPath('quality-insights.png') })
  await panel
    .locator('.maturity-quality-insights')
    .screenshot({ path: testInfo.outputPath('quality-insights-card.png') })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'dark'
  })
  const bounds = await panel.boundingBox()
  expect(bounds.x).toBeGreaterThanOrEqual(0)
  expect(bounds.x + bounds.width).toBeLessThanOrEqual(390)
  await panel.getByText('Assets (1)', { exact: true }).click()
  await panel.getByRole('link', { name: 'Customer table' }).click()
  await expect(page).toHaveURL(/#assets\/44$/)
})

test('unified maturity entry preserves one conversation, evidence and continuation', async ({
  page,
}, testInfo) => {
  await prepare(page)
  const conversationId = 'a7651ea6-3b73-4166-8a03-026de50a1fa2'
  const metricEvidenceId = '26d77784-340d-4905-8bed-6b6d5e7ae834'
  const recordsEvidenceId = '73f8094a-3e9c-4dca-8cf1-b8e8d6e665cb'
  const pageTwoEvidenceId = '56e3c54d-5426-430e-b831-cc48e211a83a'
  const continuationId = '5ef3634c-9ec1-43e1-9e82-5ec01dcf4691'
  const freshId = '4a87287f-a391-4c61-bd04-e73b8f130c31'
  const stored = []
  const submitted = []
  let currentEvidenceId = null
  let selectedId = null
  let conversationCreated = false
  let freshCreated = false
  const metricResult = {
    metric_id: 'data_product.registered_reuse_pct',
    definition_version: '1.0.0',
    evaluated_at: '2026-10-29T10:00:00Z',
    requested_domain_ids: [10, 20],
    resolved_domain_ids: [10, 20],
    include_enterprise_shared: false,
    include_unassigned: false,
    lifecycle_filters: ['published'],
    numerator: 7,
    denominator: 12,
    percentage: '58.3',
    measurement_status: 'measured',
    completeness: 'complete',
    breakdowns: {},
  }
  const recordResult = {
    metric_id: metricResult.metric_id,
    definition_version: '1.0.0',
    requested_domain_ids: [10, 20],
    resolved_domain_ids: [10, 20],
    include_enterprise_shared: false,
    include_unassigned: false,
    total: 6,
    offset: 0,
    limit: 5,
    records: Array.from({ length: 5 }, (_, index) => ({
      entity_id: 101 + index,
      name: `Fixture product ${101 + index}`,
    })),
    has_more: true,
    evaluated_at: '2026-10-29T10:00:00Z',
  }
  const conversation = () => ({
    id: conversationId,
    title: 'Customer Product reuse',
    created_at: '2026-10-29T10:00:00Z',
    updated_at: '2026-10-29T10:00:00Z',
    turns: stored,
  })
  await page.route('**/api/agent/**', async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (path === '/api/agent/readiness')
      return route.fulfill({ json: { ready: true, reason: 'ready' } })
    if (path === '/api/agent/conversations' && request.method() === 'GET')
      return route.fulfill({
        json: [
          ...(freshCreated
            ? [{ ...conversation(), id: freshId, title: 'New conversation', turns: [] }]
            : []),
          ...(conversationCreated ? [conversation()] : []),
        ],
      })
    if (path === '/api/agent/conversations' && request.method() === 'POST') {
      // The first question starts the maturity conversation. New chat creates a second identity.
      if (!conversationCreated) {
        conversationCreated = true
        return route.fulfill({ json: conversation() })
      }
      freshCreated = true
      return route.fulfill({
        json: { ...conversation(), id: freshId, title: 'New conversation', turns: [] },
      })
    }
    if (path === `/api/agent/conversations/${conversationId}`)
      return route.fulfill({ json: conversation() })
    if (path === `/api/agent/conversations/${freshId}`)
      return route.fulfill({
        json: { ...conversation(), id: freshId, title: 'New conversation', turns: [] },
      })
    if (path.includes(freshId) && path.endsWith('/investigation'))
      return route.fulfill({ json: { revision: 1, context: { evidence_refs: [] } } })
    if (path.endsWith('/investigation'))
      return route.fulfill({
        json: {
          revision: 2,
          context: {
            page_origin: 'maturity',
            page_context: {
              domain_ids: [10, 20],
              domain_scope: 'direct',
              include_enterprise_shared: false,
              include_unassigned: false,
            },
            explicit_scope: null,
            evidence_refs: currentEvidenceId ? [currentEvidenceId] : [],
            active_finding_set: currentEvidenceId === recordsEvidenceId ? continuationId : null,
          },
        },
      })
    if (path.includes('/evidence/') && request.method() === 'GET') {
      const isMetric = currentEvidenceId === metricEvidenceId
      return route.fulfill({
        json: {
          evidence_id: currentEvidenceId,
          source_capability: isMetric ? 'shared_metric' : 'shared_metric_records',
          summary: isMetric
            ? 'Data Product reuse %: 7 of 12 eligible entities; 58.3%.'
            : '6 matching records; 5 shown.',
          observed_at: '2026-10-29T10:00:00Z',
          expires_at: '2026-10-30T10:00:00Z',
          payload: isMetric
            ? { kind: 'shared_metric', result: metricResult }
            : { kind: 'shared_metric_records', block: recordResult },
        },
      })
    }
    if (path.endsWith(`/continuations/${continuationId}`))
      return route.fulfill({
        json: {
          page: {
            ...recordResult,
            offset: 5,
            records: [{ entity_id: 106, name: 'Fixture product 106' }],
            has_more: false,
          },
          continuation_ref: null,
          evidence_id: pageTwoEvidenceId,
          notice: 'This is a fresh live query; records may have changed since the previous page.',
        },
      })
    if (path.includes('/select/') && request.method() === 'POST') {
      selectedId = Number(path.split('/').at(-1))
      return route.fulfill({ json: { entity_type: 'data_product', entity_id: selectedId } })
    }
    if (path.endsWith('/messages') && request.method() === 'POST') {
      const body = request.postDataJSON()
      submitted.push(body)
      const answerText =
        submitted.length === 1
          ? 'Data Product reuse %: 7 of 12 eligible entities; 58.3%.'
          : submitted.length === 2
            ? '6 matching records; 5 shown.'
            : '6 matching records; 5 shown. The explanation could not be completed. Reference: 0123456789abcdef0123456789abcdef'
      currentEvidenceId = submitted.length === 1 ? metricEvidenceId : recordsEvidenceId
      const messageId = `2b705a33-b082-41df-b9be-${String(submitted.length).padStart(12, '0')}`
      stored.push({
        id: messageId,
        request_id: body.request_id,
        prompt: body.message,
        answer: answerText,
        status: submitted.length === 3 ? 'partial' : 'completed',
        sources: [],
        degraded: false,
        created_at: '2026-10-29T10:00:00Z',
      })
      const events = [
        { type: 'message_started', text: '', sequence: 1 },
        { type: 'answer_delta', text: answerText, sequence: 2 },
        {
          type: 'message_completed',
          text: answerText,
          sequence: 3,
          partial: submitted.length === 3,
        },
      ]
        .map(
          (event) =>
            `event: ${event.type}\ndata: ${JSON.stringify({ ...event, conversation_id: conversationId, message_id: messageId, sources: [], degraded: false })}\n\n`,
        )
        .join('')
      return route.fulfill({ body: events, contentType: 'text/event-stream' })
    }
    return route.fulfill({ status: 404, json: { detail: 'Unexpected fixture route' } })
  })
  await page.goto('/#data-management-maturity?domains=10,20')
  await page.getByRole('button', { name: 'Ask AI about data management maturity' }).click()
  const panel = page.getByRole('dialog', { name: 'AI Assistant' })
  await expect(panel.getByText('Applied scope:')).toBeVisible()
  const question = panel.getByRole('textbox', { name: 'Ask about marketplace data' })
  await question.fill('Customer Product reuse')
  await question.press('Enter')
  await expect(panel.getByText('7 of 12 eligible entities', { exact: false }).first()).toBeVisible()
  expect(submitted[0].page_context.origin).toBe('maturity')
  expect(submitted[0].page_context.scope.domain_ids).toEqual([10, 20])
  await panel.getByRole('button', { name: 'Show underlying records' }).click()
  await expect(panel.getByText('Fixture product 101')).toBeVisible()
  await panel.getByRole('button', { name: 'Fixture product 101' }).click()
  await expect(panel.getByText('Selected', { exact: true })).toBeVisible()
  expect(selectedId).toBe(101)
  await panel.getByRole('button', { name: 'Show next page' }).click()
  await expect(panel.getByText('Fixture product 106')).toBeVisible()
  await question.fill('Retry explanation')
  await question.press('Enter')
  await expect(
    panel.getByText('The explanation could not be completed. Checked evidence remains available.'),
  ).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('unified-desktop-light.png') })
  await page.reload()
  await page.getByRole('button', { name: 'Ask AI about data management maturity' }).click()
  await expect(page.getByText('Fixture product 101')).toBeVisible()
  await page.setViewportSize({ width: 390, height: 844 })
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'dark'
  })
  await panel.locator('.agent-message-region').evaluate((element) => {
    element.style.scrollBehavior = 'auto'
    element.scrollTop = element.scrollHeight
  })
  const bounds = await panel.boundingBox()
  expect(bounds.x).toBeGreaterThanOrEqual(0)
  expect(bounds.x + bounds.width).toBeLessThanOrEqual(390)
  await page.screenshot({ path: testInfo.outputPath('unified-narrow-dark.png') })
  await page.goto('/#ask-the-agent')
  await expect(page.getByText('Customer Product reuse').first()).toBeVisible()
  await page.getByRole('button', { name: 'New chat' }).click()
  // Explicit New chat saves its fresh server identity asynchronously before reload.
  await expect(page.getByText('What would you like to find?')).toBeVisible()
  await expect
    .poll(() => page.evaluate(() => sessionStorage.getItem('marketplace:assistant-conversation:7')))
    .toBe(freshId)
  await page.reload()
  await expect(page.getByText('What would you like to find?')).toBeVisible()
  await expect
    .poll(() => page.evaluate(() => sessionStorage.getItem('marketplace:assistant-conversation:7')))
    .toBe(freshId)
  expect(submitted).toHaveLength(3)
})

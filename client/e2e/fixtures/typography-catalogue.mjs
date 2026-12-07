import { orangeCatalogue } from './orange-theme.mjs'
import { scoreDetails, scoreItem } from '../../src/components/data_quality/scorePopoverFixtures.ts'
import recorded from './hero-responses.json' with { type: 'json' }

// Extend existing presentation fixtures only for endpoints introduced after the original recording.
const measurement = scoreDetails().checks[0].result
const points = [0, 1, 2].map((index) => ({
  ...measurement,
  id: index + 10,
  executed_at: `2026-10-${25 + index}T08:00:00Z`,
  measured_value: String(91 + index),
}))
const check = {
  id: 1,
  name: 'Customer ID completeness',
  asset_id: 5,
  description: 'Every customer needs an ID.',
  check_type: 'completeness',
  provider: 'soda',
  external_instance: null,
  external_check_id: null,
  external_url: null,
  definition: 'missing_count(customer_id) = 0',
  severity: 'critical',
  weight: '1',
  status: 'active',
  freshness_interval_hours: 24,
  created_at: '2026-10-25T08:00:00Z',
  updated_at: '2026-10-25T08:00:00Z',
  current_outcome: 'fail',
  latest_result: measurement,
  asset: { ...scoreDetails().asset, name: 'Customer master', data_domain_name: 'Customer' },
}
export async function catalogue(page) {
  // These read responses never create a model, change a quality outcome or contact a backend.
  const state = await orangeCatalogue(page)
  await page.route('**/api/**', async (route) => {
    const request = route.request(),
      name = new URL(request.url()).pathname
    if (request.method() !== 'GET') return route.fallback()
    if (name === '/api/business-terms') {
      const term = { ...recorded['GET /api/business-terms/242'].body, kind: 'business_term' }
      return route.fulfill({ json: [term] })
    }
    if (name === '/api/asset-types')
      return route.fulfill({
        json: { items: [{ id: 1, code: 'table', name: 'Table', asset_count: 1 }], total: 1 },
      })
    if (name === '/api/data-quality/overview')
      return route.fulfill({
        json: {
          items: [scoreItem()],
          total: 1,
          offset: 0,
          limit: 25,
          summary: {
            total_assets: 1,
            monitored_assets: 1,
            assessed_assets: 1,
            unassessed_assets: 0,
            total_active_checks: 3,
            green_assets: 0,
            amber_assets: 0,
            red_assets: 1,
            unknown_assets: 0,
            average_score: '66.67',
            average_coverage: '100',
          },
        },
      })
    if (name === '/api/data-quality/domains/overview')
      return route.fulfill({
        json: {
          items: [
            {
              domain_id: 11,
              domain_name: 'Customer',
              description: 'Customer identities and relationships.',
              icon: null,
              score: '66.67',
              rag_status: 'red',
              coverage: '100',
              asset_coverage: '100',
              total_assets: 1,
              monitored_assets: 1,
              assessed_assets: 1,
              unassessed_assets: 0,
              unknown_assessments: 0,
              total_active_checks: 3,
              passed_checks: 2,
              warned_checks: 0,
              failed_checks: 1,
              error_checks: 0,
              missing_checks: 0,
              assessed_at: '2026-10-27T08:00:00Z',
            },
          ],
          total: 1,
          offset: 0,
          limit: 1000,
          summary: {
            total_domains: 1,
            green_domains: 0,
            amber_domains: 0,
            red_domains: 1,
            unknown_domains: 0,
          },
        },
      })
    if (name === '/api/assets/425/data-quality')
      return route.fulfill({
        json: {
          asset: scoreDetails().asset,
          assessment: {
            ...scoreDetails(),
            id: 9,
            total_checks: 3,
            assessed_at: '2026-10-27T08:00:00Z',
          },
          latest_execution_at: '2026-10-27T08:00:00Z',
          checks: [check],
          check_count: 1,
        },
      })
    if (name === '/api/data-quality/executions')
      return route.fulfill({ json: { items: [], total: 0, offset: 0, limit: 5 } })
    if (name === '/api/data-quality/checks/1/business-rules') return route.fulfill({ json: [] })
    if (name === '/api/logical-data-models/import/options')
      return route.fulfill({
        json: { can_import: false, domains: [], application_domains: [], models: [] },
      })
    if (name === '/api/business-rules/management-domains') return route.fulfill({ json: [] })
    if (name === '/api/logical-data-models')
      return route.fulfill({
        json: {
          items: [
            {
              id: 7,
              name: 'Customer & Party Logical Data Model',
              code: 'CUSTOMER_PARTY',
              description: 'Shared customer identities and relationships.',
              status: 'published',
              data_domain: null,
              entity_count: 10,
              attribute_count: 72,
            },
          ],
          total: 1,
          offset: 0,
          limit: 25,
          summary: { model_count: 1, entity_count: 10, attribute_count: 72 },
          filters: {
            domains: [{ value: 'unassigned', label: 'Unassigned', count: 1 }],
            statuses: ['published'],
          },
        },
      })
    if (name === '/api/business-rules')
      return route.fulfill({
        json: {
          items: [
            {
              id: 7,
              rule_key: 'POLICY-DATES',
              version: 3,
              name: 'Policy dates must be consistent',
              code: 'BR-POL-001',
              description: 'End date follows start date.',
              rule_type: 'VALIDATION',
              status: 'published',
              severity: 'high',
              data_domain_id: 11,
              data_domain_name: 'Customer',
              logical_entity_count: 0,
              logical_attribute_count: 0,
              data_quality_check_count: 0,
            },
          ],
          total: 1,
          offset: 0,
          limit: 25,
          summary: { rule_count: 1, domain_count: 1, linked_check_rule_count: 0 },
        },
      })
    if (name === '/api/data-quality/trend')
      return route.fulfill({
        json: {
          points: [0, 1, 2].map((index) => ({
            date: `2026-10-${25 + index}`,
            average_score: String(90 + index),
            coverage: '100',
            assessed_assets: 1,
            total_assets: 1,
            rag_status: 'amber',
            assessed_at: '2026-10-27T08:00:00Z',
          })),
        },
      })
    if (name === '/api/data-quality/checks')
      return route.fulfill({
        json: {
          items: [check],
          total: 1,
          offset: 0,
          limit: 25,
          check_types: ['completeness'],
          summary: {
            active_checks: 1,
            passed_checks: 0,
            warned_checks: 0,
            failed_checks: 1,
            error_checks: 0,
            missing_checks: 0,
          },
        },
      })
    if (name === '/api/data-quality/checks/trends')
      return route.fulfill({ json: { days: 30, items: [{ check_id: 1, points }] } })
    if (name === '/api/data-quality/checks/1/results')
      return route.fulfill({ json: { items: points, total: points.length, offset: 0, limit: 10 } })
    return route.fallback()
  })
  return state
}

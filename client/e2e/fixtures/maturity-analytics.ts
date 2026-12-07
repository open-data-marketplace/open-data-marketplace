import type { OverlapResponse } from '../../src/services/generated/overlap_response'
import type { SourcesResponse } from '../../src/services/generated/sources_response'
import type { ContractDiagnosticsResponse } from '../../src/services/generated/contract_diagnostics_response'
import type { ResponsibilitiesResponse } from '../../src/services/generated/responsibilities_response'
import type { BriefingResponse } from '../../src/services/generated/briefing_response'
import type { GapRecord } from '../../src/services/generated/gap_record'

// Synthetic IDs and text exercise the whole analytical UI without accessing real catalogue records.
const descriptionKey = 'data_assets_without_description'
const ownerKey = 'data_assets_without_effective_data_owner'
const productKey = 'data_products_without_consuming_use_cases'
const termsKey = 'data_products_without_business_terms'
const scope = {
  requested_domain_ids: [20],
  resolved_domain_ids: [20],
  domain_scope: 'direct' as const,
  include_enterprise_shared: false,
  include_unassigned: false,
  kpi_keys: [descriptionKey, ownerKey] as const,
}
const evaluation = {
  evaluation_started_at: '2026-10-27T14:00:00Z',
  evaluation_completed_at: '2026-10-27T14:00:01Z',
  effective_contract_date: '2026-10-27',
  effective_contract_timezone: 'UTC' as const,
}
const definition = {
  key: descriptionKey as typeof descriptionKey,
  definition_version: '1.0.0',
  label: 'Assets without description',
  description: 'Current Asset documentation completeness.',
  entity_type: 'data_asset',
  classification: 'gap' as const,
  desired_direction: 'lower_is_better' as const,
  numerator_explanation: 'Eligible Assets without a description.',
  denominator_explanation: 'Eligible Assets.',
  domain_attribution: 'Source System Data Domain.',
  caveats: [],
}
const definitions = [
  definition,
  { ...definition, key: ownerKey, label: 'Assets without effective owner' },
  {
    ...definition,
    key: productKey,
    entity_type: 'data_product',
    label: 'Products without contracted consumers',
  },
  {
    ...definition,
    key: termsKey,
    entity_type: 'data_product',
    label: 'Products without Business Terms',
  },
] satisfies OverlapResponse['definitions']
const envelope = {
  applied_scope: { ...scope, kpi_keys: [descriptionKey, ownerKey] },
  evaluation,
  definitions,
  limitations: ['Current state only. Totals are exact; examples are bounded.'],
} satisfies Pick<OverlapResponse, 'applied_scope' | 'evaluation' | 'definitions' | 'limitations'>
const attribution = { kind: 'domain' as const, domain_id: 20, domain_name: 'Finance' }
const asset: GapRecord = {
  entity: {
    entity_id: 101,
    entity_type: 'data_asset',
    name: 'Fixture Asset',
    status: 'active',
    canonical_url: 'javascript:alert(1)',
  },
  attribution,
  matched_kpi_keys: [descriptionKey, ownerKey],
  reason_codes: ['blank_description', 'no_owner_assignment'],
}
const product: GapRecord = {
  ...asset,
  entity: {
    entity_id: 201,
    entity_type: 'data_product',
    name: 'Fixture Product',
    status: 'published',
    canonical_url: '#products/201',
  },
  matched_kpi_keys: [productKey, termsKey],
  reason_codes: ['no_current_contracted_use_cases', 'no_effective_business_term_link'],
}
const metric = (key: typeof descriptionKey | typeof ownerKey, count: number) => ({
  kpi_key: key,
  definition_version: '1.0.0',
  numerator: count,
  denominator: 10,
  percentage: count * 10,
  percentage_status: 'available' as const,
})
const pagination = { page: 1, page_size: 1, returned: 1, total: 3, has_more: true, complete: false }
export const overlap: OverlapResponse = {
  ...envelope,
  request: {
    domain_ids: [20],
    entity_type: 'data_asset',
    kpi_keys: [descriptionKey, ownerKey],
    match_mode: 'all_of',
    page: 1,
    page_size: 1,
  },
  eligible_total: 10,
  matching_total: 3,
  percentage: 30,
  percentage_status: 'available',
  indicators: [metric(descriptionKey, 4), metric(ownerKey, 5)],
  records: [asset],
  pagination,
}
const counts = {
  eligible_total: 10,
  missing_description: metric(descriptionKey, 4),
  missing_owner: metric(ownerKey, 5),
  both_total: 3,
  both_percentage: 30,
  percentage_status: 'available' as const,
}
export const sources: SourcesResponse = {
  ...envelope,
  request: { domain_ids: [20], page_size: 1, page: 1 },
  totals: counts,
  source_total: 3,
  rows: [
    {
      ...counts,
      source_system_id: 12,
      name: 'Fixture Finance Source',
      canonical_url: null,
      attribution,
      source_unassigned: false,
    },
  ],
  pagination,
}
export const diagnostics: ContractDiagnosticsResponse = {
  ...envelope,
  request: { domain_ids: [20], page: 1, page_size: 1, evidence_limit: 1 },
  eligible_total: 10,
  uncovered_total: 3,
  categories_non_additive: true,
  categories: [
    {
      code: 'expired_contract',
      definition: 'An associated contract ended before the effective date.',
      product_total: 3,
    },
    {
      code: 'pending_product_approval',
      definition: 'An associated Product approval is pending.',
      product_total: 2,
    },
  ],
  records: [
    {
      record: product,
      categories: ['expired_contract', 'pending_product_approval'],
      evidence: [
        {
          kind: 'contract_product_association',
          evidence_id: 900,
          summary: 'Expired contract evidence',
          details: { contract_id: 41, use_case_id: 7 },
          qualifies: false,
        },
      ],
      evidence_total: 2,
      evidence_truncated: true,
    },
  ],
  pagination,
}
export const responsibilities: ResponsibilitiesResponse = {
  ...envelope,
  request: { domain_ids: [20], entities: [{ entity_type: 'data_asset', entity_id: 101 }] },
  entity_total: 1,
  assignment_total: 1,
  records: [
    {
      entity: asset.entity,
      attribution,
      ownership_status: 'missing',
      assignments: [
        {
          role: 'data_steward',
          person: {
            id: 8,
            display_name: 'Fixture Steward <script>alert(1)</script>',
            is_disabled: true,
          },
          assignment_scope: 'Data Domain Finance',
          origin: 'related',
          source_entity_type: 'data_domain',
          source_entity_id: 20,
          accountability: 'supporting',
        },
      ],
      missing_roles: ['data_owner'],
      assignment_total: 1,
      assignments_truncated: false,
    },
  ],
}
export const briefing: BriefingResponse = {
  ...envelope,
  request: { domain_id: 20, example_limit: 1 },
  domain_id: 20,
  domain_name: 'Finance',
  overview: {
    definitions,
    filters: envelope.applied_scope,
    evaluation,
    summary: overlap.indicators,
    rows: [],
  },
  overlaps: [overlap],
  sources,
  contract_diagnostics: null,
  responsibilities,
  representative_findings: [asset],
  example_selection:
    'Bounded deterministic examples ordered by entity ID; totals use complete populations.',
  suggested_discussion_questions: ['Which missing assignments need investigation?'],
  section_availability: {
    overlaps: 'available',
    sources: 'available',
    contract_diagnostics: 'unavailable',
    responsibilities: 'available',
  },
  section_errors: {
    contract_diagnostics: 'Contract diagnostics are unavailable for this evaluation.',
  },
}

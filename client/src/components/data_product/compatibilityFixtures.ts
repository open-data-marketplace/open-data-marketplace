import type { ProductCompatibilityResponse } from '../../services/generated/product_compatibility_response'
import type { ReleaseResponse } from '../../services/generated/release_response'

export function compatibilityFixture(): {
  assessment: ProductCompatibilityResponse
  snapshot: ReleaseResponse['schema_snapshot']
} {
  // A removed inferred column and a renamed table affect two explicit Product memberships.
  const column = {
    asset_id: 6,
    kind: 'column',
    parent: 'address',
    catalog_name: 'postcode',
    attributes: { native_type: 'VARCHAR(10)', nullable: true },
    metadata: {},
  }
  return {
    snapshot: {
      snapshot_version: 2,
      elements: {
        'out/address': {
          asset_id: 5,
          kind: 'table',
          parent: null,
          catalog_name: 'customer_address',
        },
        'out//5/6': column,
        'out/profile': {
          asset_id: 7,
          kind: 'table',
          parent: null,
          catalog_name: 'customer_profile',
        },
      },
      asset_identities: { 'out//5/6': { parent_asset_id: 5 } },
      inferred_elements: ['out//5/6'],
    },
    assessment: {
      data_product_id: 30,
      version: '1.0.0',
      status: 'broken',
      checked_at: '2026-11-10T12:00:00Z',
      sources: [
        {
          source_system_id: 3,
          scan_run_id: 20,
          status: 'broken',
          created_at: '2026-11-10T12:00:00Z',
          warnings: [],
          findings: [
            {
              code: 'COLUMN_REMOVED',
              path: '/elements/out~1~15~16',
              category: 'breaking',
              scope: 'catalog_evidence',
              before: column,
              after: null,
            },
            {
              code: 'RELATIONSHIP_REMOVED',
              path: '/relationships/contains',
              category: 'breaking',
              scope: 'catalog_evidence',
              before: { type: 'contains', source_asset_id: 5, target_asset_id: 6 },
              after: null,
            },
            {
              code: 'CONSUMER_NAME_CHANGED',
              path: '/elements/out~1profile/catalog_name',
              category: 'breaking',
              scope: 'catalog_evidence',
              before: 'customer_profile',
              after: 'customer_master',
            },
            {
              code: 'PHYSICAL_MAPPING_CHANGED',
              path: '/elements/out~1profile/qualified_name',
              category: 'breaking',
              scope: 'catalog_evidence',
              before: 'mysql://source/db/customer_profile',
              after: 'mysql://source/db/customer_master',
            },
          ],
        },
      ],
    },
  }
}

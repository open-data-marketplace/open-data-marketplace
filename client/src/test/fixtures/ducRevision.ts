import { odcsYaml } from '../../services/odcsPresentation'
import type { RevisionResponse } from '../../services/generated/revision_response'
export function snapshot(): RevisionResponse {
  // Immutable evidence deliberately uses a display name different from its stable bound identity.
  const result: RevisionResponse = {
    id: 1,
    revision_number: 1,
    parent_revision_id: null,
    revision_type: 'requested',
    revision_status: 'committed',
    author: { user_id: 3 },
    created_at: '2026-10-31T09:00:00Z',
    submitted_at: null,
    approved_at: null,
    validation_status: 'valid',
    is_current: true,
    is_effective: false,
    change_summary: 'Original request',
    content_hash: 'a'.repeat(64),
    odcs_api_version: 'v3.2.0',
    product_changes: [],
    comparison_complete: true,
    policies: {
      columns: [
        {
          data_product_id: 10,
          table_asset_id: 20,
          column_asset_id: 30,
          action: 'include',
          reason: 'Requested',
        },
      ],
    },
    bindings: [
      {
        data_product_id: 10,
        table_asset_id: 20,
        odcs_object_id: 'table-20',
        canonical_location: 'unity_catalog://source/prod/customer/profile',
        classification_code: 'INTERNAL',
        columns: [
          {
            column_asset_id: 30,
            odcs_property_id: 'column-30',
            classification_code: 'CONFIDENTIAL',
            canonical_location: null,
          },
        ],
      },
    ],
    odcs_document: {
      apiVersion: 'v3.2.0',
      kind: 'DataContract',
      schema: [
        {
          id: 'table-20',
          name: 'customer_profile',
          properties: [
            {
              id: 'column-30',
              name: 'email_address',
              logicalType: 'string',
              physicalType: 'VARCHAR(255)',
              description: 'Contact address',
            },
          ],
        },
      ],
    },
  }
  result.odcs_yaml = odcsYaml(result.odcs_document!)
  return result
}

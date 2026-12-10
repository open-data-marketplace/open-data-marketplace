import type { fetchReferenceContract } from '../../services/developerApiReference'

export function referenceFixture(): Awaited<ReturnType<typeof fetchReferenceContract>> {
  // A small deployed contract deliberately includes operations without any bundled frontend guide.
  const entries = [
    ['issues', 'Issues', 'list-issues', 'List Issues', '/application/issues', 'get'],
    [
      'products',
      'Data Products',
      'list-products',
      'List Data Products',
      '/application/data-products',
      'get',
    ],
    [
      'quality',
      'Data Quality',
      'list-checks',
      'List Quality Checks',
      '/application/data-quality/checks',
      'get',
    ],
    [
      'glossaries',
      'Glossaries and Terms',
      'list-glossaries',
      'List Glossaries',
      '/application/glossaries',
      'get',
    ],
    [
      'responsibilities',
      'Domain responsibilities',
      'list-domain-responsibilities',
      'List domain responsibilities',
      '/application/domain/responsibilities',
      'get',
    ],
    [
      'scanning',
      'Catalog scanning',
      'queue-catalog-scan',
      'Queue a catalog scan',
      '/application/catalog-scan-jobs',
      'post',
    ],
    [
      'future',
      'Future operations',
      'new-server-operation',
      'New supported operation',
      '/future-report',
      'get',
    ],
    [
      'lineage',
      'Lineage',
      'get-asset-lineage',
      'Read persisted Asset lineage',
      '/application/assets/{asset_id}/lineage',
      'get',
    ],
    [
      'manual-sources',
      'Manual Asset maintenance',
      'manual-read',
      'Read Manual Assets',
      '/manual-sources/{source_code}/assets',
      'get',
    ],
  ] as const
  const contract: Awaited<ReturnType<typeof fetchReferenceContract>> = {
    openapi: '3.1.0',
    info: { version: '1' },
    paths: Object.fromEntries(
      entries.map(([group, group_title, id, summary, path, method]) => [
        path,
        {
          [method]: {
            operationId: id,
            summary,
            responses: { '200': { description: 'Success' } },
            'x-application-reference': { id, group, group_title },
            'x-access': {
              alternatives: [
                {
                  caller: 'external_application',
                  permissions: ['fixture_read'],
                  domain_scope: 'Exact accountable Data Domain.',
                  conditions: ['Both relationship endpoints must be readable.'],
                  human_approval: [],
                },
              ],
            },
          },
        },
      ]),
    ),
  }
  // Guide payloads are supplied by the deployed fixture, not a second frontend example list.
  for (const [path, id, group, title] of [
    ['/application/data-products', 'stage-product', 'products', 'Stage a Data Product'],
    [
      '/application/data-quality/checks/{check_id}/results',
      'publish-result',
      'quality',
      'Publish a Quality Result',
    ],
  ]) {
    const methods = (contract.paths[path] ??= {})
    methods.post = {
      operationId: id,
      'x-application-reference': {
        id,
        group,
        group_title: group,
        title,
        body: { fixture: 'backend-owned guide payload', confirmed: true },
      },
      'x-access': {
        alternatives: [
          { caller: 'external_application', domain_scope: 'Exact Data Domain.', permissions: [] },
        ],
      },
      parameters: [
        { name: 'Idempotency-Key', in: 'header', required: true, schema: { type: 'string' } },
      ],
      responses: { '202': { description: 'Accepted' } },
    }
  }
  // Walkthroughs resolve real operation IDs while fixture payloads prove requests still come from the backend contract.
  for (const [id, path, method] of [
    ['list-assets', '/application/assets', 'get'],
    ['get-asset', '/application/assets/{asset_id}', 'get'],
    ['update-asset-ownership', '/application/assets/{asset_id}/ownership', 'patch'],
    ['update-asset-description', '/application/assets/{asset_id}/description', 'patch'],
    ['list-scan-scope', '/application/scan-scope', 'get'],
    ['get-catalog-scan', '/application/catalog-scan-jobs/{job_id}', 'get'],
    [
      'read_assets_manual_sources__source_code__assets_get',
      '/manual-sources/{source_code}/assets',
      'get',
    ],
    [
      'create_asset_manual_sources__source_code__assets_post',
      '/manual-sources/{source_code}/assets',
      'post',
    ],
    [
      'update_asset_manual_sources__source_code__assets_patch',
      '/manual-sources/{source_code}/assets',
      'patch',
    ],
    [
      'relocate_asset_manual_sources__source_code__assets_relocate_post',
      '/manual-sources/{source_code}/assets/relocate',
      'post',
    ],
    ['create-glossary', '/application/glossaries', 'post'],
    ['edit-glossary', '/application/glossaries/{glossary_id}', 'put'],
    ['create-draft-term', '/application/business-terms', 'post'],
    ['get-term-workspace', '/application/business-terms/{term_id}/working', 'get'],
    ['edit-term-draft', '/application/business-terms/{term_id}/working', 'put'],
    ['publish-term', '/application/business-terms/{term_id}/working/publish', 'post'],
    ['get-term', '/application/business-terms/{term_id}', 'get'],
    ['create-issue', '/application/issues', 'post'],
    ['add-issue-evidence', '/application/issues/{issue_id}/evidence', 'post'],
    ['start-issue', '/application/issues/{issue_id}/start', 'post'],
    ['edit-issue', '/application/issues/{issue_id}', 'patch'],
    [
      'submit-for-verification-issue',
      '/application/issues/{issue_id}/submit-for-verification',
      'post',
    ],
    ['get-issue', '/application/issues/{issue_id}', 'get'],
    ['list-terms', '/application/business-terms', 'get'],
    ['list-asset-relationships', '/application/assets/{asset_id}/relationships', 'get'],
    ['list-term-relationships', '/application/business-terms/{term_id}/relationships', 'get'],
    ['list-relationship-types', '/application/glossaries/{glossary_id}/relationship-types', 'get'],
  ] as const) {
    const methods = (contract.paths[path] ??= {})
    methods[method] = {
      operationId: id,
      'x-application-reference': {
        id,
        group: path.startsWith('/manual-sources/') ? 'manual-sources' : 'walkthroughs',
        group_title: path.startsWith('/manual-sources/')
          ? 'Manual Asset maintenance'
          : 'Walkthrough operations',
        title:
          id === 'read_assets_manual_sources__source_code__assets_get' ? 'Read Manual Assets' : id,
        ...(method === 'get'
          ? {}
          : { body: { fixture: 'backend-owned guide payload' }, status: '201' }),
      },
      'x-access': {
        alternatives: [
          { caller: 'external_application', domain_scope: 'Exact Data Domain.', permissions: [] },
        ],
      },
      parameters: [
        ...(id === 'edit-term-draft' || id === 'publish-term'
          ? [{ name: 'If-Match', in: 'header', required: true, schema: { type: 'string' } }]
          : []),
        ...(id === 'create-issue'
          ? [
              {
                name: 'Idempotency-Key',
                in: 'header',
                required: true,
                schema: { type: 'string', format: 'uuid' },
              },
            ]
          : []),
        ...[
          'search',
          'asset_type',
          'direction',
          'depth',
          'level',
          'relationship_type_code',
          'global_asset_name',
          'after_id',
        ].map((name) => ({ name, in: 'query', schema: { type: 'string' } })),
      ],
      responses: { '200': { description: 'OK' } },
    }
  }
  return contract
}

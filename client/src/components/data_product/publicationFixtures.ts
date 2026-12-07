import type { DataProduct } from '../../services/dataProducts'
import type {
  ProductPublicationDetail,
  ReleaseYamlResponse,
} from '../../services/dataProductPublications'
import type { PublicationReleaseSummary } from '../../services/generated/publication_release_summary'

export const publicationProduct: DataProduct = {
  id: 30,
  name: 'Application & Platform Portfolio',
  definition: 'Technology inventory and lifecycle decisions.',
  type: 'subject-oriented',
  update_frequency: 'weekly',
  data_product_owner_id: 2,
  domain_id: 10,
  certification_status: false,
  status: 'published',
  icon: 'database',
  ownership_acknowledged: true,
  last_updated: '2026-10-31T10:00:00Z',
  family_id: 1,
  major_version: 1,
  publication_method: 'programmatic',
  current_published_version: '1.1.0',
  creation_method_known: true,
}
export const currentSummary: PublicationReleaseSummary = {
  id: 12,
  data_product_id: 30,
  version: '1.1.0',
  published_at: '2026-10-31T10:00:00Z',
  publisher: { kind: 'external_agent', id: 7, name: 'portfolio-publisher' },
  channel: 'api',
  provenance: null,
  change_summary: ['Added an explicitly mapped output.'],
  compatibility: 'passed',
}
export const publicationDetails: ProductPublicationDetail = {
  data_product_id: 30,
  family_id: 1,
  family_public_id: '00000000-0000-4000-8000-000000000001',
  major_version: 1,
  environment: 'production',
  predecessor_id: null,
  publication_method: 'programmatic',
  creation_method_known: true,
  creation_actor: { kind: 'user', id: 1, name: 'Original Creator' },
  current_release: currentSummary,
  siblings: [],
  next_major: { version: '2.0.0', family_id: 1, predecessor_id: 30, available: true, reason: null },
  permissions: {
    can_manage: true,
    can_publish: true,
    can_create_major: true,
    managed_version: true,
  },
}
export function yamlReceipt(version: string, yaml: string): ReleaseYamlResponse {
  return {
    release: { ...currentSummary, version },
    yaml_text: yaml,
    generated: false,
    source_label: 'Original submitted YAML.',
    filename: `application-platform-portfolio-v${version}.yaml`,
    unavailable_reason: null,
    is_current: version === '1.1.0',
    read_only: true,
    sections: [{ key: 'product', label: 'Product details', line: 2 }],
    checks: [
      { key: 'specification', label: 'Specification validation', status: 'unknown', detail: null },
      {
        key: 'asset_references',
        label: 'Asset-reference resolution',
        status: 'unknown',
        detail: null,
      },
      { key: 'owner', label: 'Owner verification', status: 'unknown', detail: null },
      {
        key: 'compatibility',
        label: 'Compatibility',
        status: 'initial',
        detail: 'Initial release',
      },
    ],
    checks_label: 'Checks at publication',
  }
}

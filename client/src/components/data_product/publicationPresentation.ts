import type { DataProduct } from '../../services/dataProducts'
import type { PublicationCheck } from '../../services/generated/publication_check'

export function publicationCheckDescription(check: PublicationCheck): string {
  if (check.status === 'initial') return 'Initial release'
  if (check.status === 'new_major') return 'New major release'
  if (check.status === 'passed' && check.detail === 'catalog_proven')
    return 'Catalog-compatible at publication'
  if (check.detail === 'unproven') return 'Compatibility unproven'
  return (
    check.detail ||
    (check.status === 'unknown'
      ? 'Evidence unavailable'
      : check.status === 'passed'
        ? 'Recorded as passed'
        : 'Recorded as failed')
  )
}

export function publicationMethod(
  method: DataProduct['publication_method'] | null | undefined,
  known: boolean,
  published = true,
) {
  if (!known || !method)
    return {
      label: 'Publication method unavailable',
      explanation: 'Creation provenance was not recorded.',
    }
  // Unpublished proposals describe creation provenance without claiming a release exists.
  if (!published)
    return {
      label: method === 'steward_ui' ? 'Created via UI' : 'Created via API / MCP',
      explanation:
        method === 'steward_ui'
          ? 'Created through the Marketplace UI.'
          : 'Created programmatically through an API or MCP.',
    }
  return method === 'steward_ui'
    ? { label: 'Steward-published', explanation: 'Created through the Marketplace UI.' }
    : {
        label: 'Engineering-published',
        explanation: 'Created programmatically through an API or MCP.',
      }
}

export function publicationChannel(channel: string | null | undefined): string {
  switch (channel) {
    case 'steward_ui':
      return 'UI'
    case 'api':
      return 'API'
    case 'mcp':
      return 'MCP'
    case 'native_assistant':
      return 'Assistant'
    case 'programmatic':
      return 'API / MCP'
    default:
      return 'Unavailable'
  }
}

export function releaseDate(value: string): string {
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(new Date(value))
}

export { yamlParts } from '../../services/contractYamlDiff'

export function declarationFilename(name: string, version: string): string {
  return `${
    name
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-|-$/g, '') || 'data-product'
  }-v${version}.yaml`
}

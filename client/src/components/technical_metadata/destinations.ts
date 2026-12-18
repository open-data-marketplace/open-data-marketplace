const root = 'admin/technical-metadata/'
export const sourceList = root + 'source-systems'
export const createSource = sourceList + '/create'

const sections = [
  'move-assets',
  'scan-queue',
  'metamodel-overview',
  'asset-types',
  'relationship-types',
  'attribute-definitions',
] as const
const sourceTabs = [
  'overview',
  'catalog-mapping',
  'catalogs',
  'databases',
  'tables',
  'columns',
  'relationships',
  'history',
  'settings',
  'edit',
  'filter-groups',
  'mapping-catalogs',
  'marketplace-catalogs',
  'reconciliation',
] as const
export type TechnicalMetadataTab = (typeof sections)[number] | 'source-systems'
export type SourceTab = (typeof sourceTabs)[number]

export function sourceRoute(id: number, tab: SourceTab = 'overview') {
  // Keep the short overview bookmark while accepting the explicit spelling on entry.
  return sourceList + '/' + id + (tab === 'overview' ? '' : '/' + tab)
}

export function sourceTab(key: string) {
  // Navigation controls supply strings. Only known sections can become links.
  return sourceTabs.find((tab) => tab === key)
}

export function technicalDestination(path: string) {
  // The shell already stripped the query and resolved legacy aliases.
  if (!path.startsWith(root)) return null
  const [section, id, detail = 'overview', extra] = path.slice(root.length).split('/')
  if (section !== 'source-systems') {
    const tab = sections.find((item) => item === section)
    return tab && id === undefined
      ? { tab, source: 'overview' as const, id: 0, creating: false }
      : null
  }
  const creating = path === createSource
  if (extra !== undefined || (id !== undefined && !creating && !/^\d+$/.test(id))) return null
  const source = sourceTab(detail)
  return source
    ? ({ tab: section, source, id: creating ? 0 : Number(id ?? 0), creating } as const)
    : null
}

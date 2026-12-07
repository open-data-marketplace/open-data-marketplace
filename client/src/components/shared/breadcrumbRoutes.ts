import type { EntityIdentity } from './entityVisuals'
import { viewReturnRoute } from '../../composables/usePersistentViewState'

// Static destinations mirror the custom hash dispatcher; entity names stay with their loaded pages.
export interface BreadcrumbItem {
  label: string
  to?: string
  href?: string
  entityType?: EntityIdentity
  assetType?: string
  icon?: string
  current?: boolean
}
export const breadcrumbRoutes: Record<string, string> = {
  discover: 'Home',
  domains: 'Domains',
  'admin/domains': 'Domains',
  'admin/technical-metadata/move-assets': 'Move assets',
  'admin/technical-metadata/scan-queue': 'Scan queue',
  'application-domains': 'Application domains',
  'admin/application-domains': 'Application domains',
  products: 'Data products',
  'use-cases': 'Use cases',
  glossary: 'Glossaries',
  assets: 'Data assets',
  'data-quality': 'Data quality',
  'data-quality/checks': 'Data quality checks',
  'critical-data-elements': 'Critical data elements',
  classifications: 'Classifications',
  tags: 'Tags',
  search: 'Search',
  users: 'Users',
  'data-use-contracts': 'Data use contracts',
  'admin/data-use-contracts': 'Data use contracts',
  requests: 'My requests',
  'data-management-maturity': 'Data management maturity',
  'logical-data-models': 'Logical data models',
  'business-rules': 'Business rules',
  'my-tasks': 'My tasks',
  'my-issues': 'My issues',
  activity: 'Recent activity',
  saved: 'My products',
  'ask-the-agent': 'Ask the agent',
  'admin/technical-metadata/source-systems': 'Source systems',
  'admin/technical-metadata/metamodel-overview': 'Metamodel Overview',
  'admin/technical-metadata/asset-types': 'Asset types',
  'admin/technical-metadata/relationship-types': 'Relationship types',
  'admin/technical-metadata/attribute-definitions': 'Attribute definitions',
}
export function resolveBreadcrumbs(route: string): BreadcrumbItem[] {
  // Unknown routes must not be redirected or presented as a made-up catalogue destination.
  const path = route.replace(/^#\/?|^\//, '').split('?')[0]
  const label = breadcrumbRoutes[path]
  return label ? [{ label, current: true }] : []
}
export function breadcrumbHref(destination: string): string {
  // Preserve query strings and IDs while adapting application paths to the existing hash dispatcher.
  return viewReturnRoute(
    destination.startsWith('#') ? destination : `#${destination.replace(/^\//, '')}`,
  )
}

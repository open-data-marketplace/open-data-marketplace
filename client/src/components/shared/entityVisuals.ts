import './entityVisuals.css'
import {
  Package,
  Lightbulb,
  Database,
  BookOpen,
  ShieldCheck,
  Network,
  Blocks,
  Tag,
  Shield,
  UserRound,
  Server,
  FileCheck2,
  CircleHelp,
  BadgeCheck,
  ClipboardCheck,
  ScrollText,
  ChartNoAxesCombined,
  Shapes,
  Box,
  ListFilter,
} from '@lucide/vue'

// Entity identity is independent of editable record artwork, lifecycle state and action branding.
export const PRIMARY_ENTITY_TYPES = [
  'data_product',
  'use_case',
  'data_asset',
  'glossary',
  'critical_data_element',
  'data_domain',
  'application_domain',
  'tag',
  'classification',
] as const
export const ENTITY_VISUALS = {
  business_rule: {
    icon: 'clipboard-check',
    component: ClipboardCheck,
    label: 'Business Rule',
    plural: 'Business Rules',
    token: 'business-rule',
  },
  business_layer: {
    icon: 'shapes',
    component: Shapes,
    label: 'Business layer',
    plural: 'Business layer',
    token: 'business-layer',
  },
  business_object: {
    icon: 'box',
    component: Box,
    label: 'Business Object',
    plural: 'Business Objects',
    token: 'business-layer',
  },
  business_attribute: {
    icon: 'list-filter',
    component: ListFilter,
    label: 'Business Attribute',
    plural: 'Business Attributes',
    token: 'business-layer',
  },
  logical_data_model: {
    icon: 'network',
    component: Network,
    label: 'Logical Data Model',
    plural: 'Logical Data Models',
    token: 'logical-data-model',
  },
  logical_entity: {
    icon: 'box',
    component: Box,
    label: 'Logical Entity',
    plural: 'Logical Entities',
    token: 'logical-data-model',
  },
  logical_attribute: {
    icon: 'list-filter',
    component: ListFilter,
    label: 'Logical Attribute',
    plural: 'Logical Attributes',
    token: 'logical-data-model',
  },
  data_product: {
    icon: 'package',
    component: Package,
    label: 'Data Product',
    plural: 'Data Products',
    token: 'data-product',
  },
  use_case: {
    icon: 'lightbulb',
    component: Lightbulb,
    label: 'Use Case',
    plural: 'Use Cases',
    token: 'use-case',
  },
  data_asset: {
    icon: 'database',
    component: Database,
    label: 'Data Asset',
    plural: 'Data Assets',
    token: 'data-asset',
  },
  glossary: {
    icon: 'book-open',
    component: BookOpen,
    label: 'Glossary',
    plural: 'Glossaries',
    token: 'glossary',
  },
  critical_data_element: {
    icon: 'shield-check',
    component: ShieldCheck,
    label: 'Critical Data Element',
    plural: 'Critical Data Elements',
    token: 'critical-data-element',
  },
  data_domain: {
    icon: 'network',
    component: Network,
    label: 'Data Domain',
    plural: 'Data Domains',
    token: 'data-domain',
  },
  application_domain: {
    icon: 'blocks',
    component: Blocks,
    label: 'Application Domain',
    plural: 'Application Domains',
    token: 'application-domain',
  },
  tag: { icon: 'tag', component: Tag, label: 'Tag', plural: 'Tags', token: 'tag' },
  classification: {
    icon: 'shield',
    component: Shield,
    label: 'Classification',
    plural: 'Classifications',
    token: 'classification',
  },
  data_quality: {
    icon: 'badge-check',
    component: BadgeCheck,
    label: 'Data Quality',
    plural: 'Data Quality',
    token: 'data-asset',
  },
  data_issue: {
    icon: 'clipboard-check',
    component: ClipboardCheck,
    label: 'Data Issue',
    plural: 'Data Issues',
    token: 'data-domain',
  },
  data_use_contract: {
    icon: 'scroll-text',
    component: ScrollText,
    label: 'Data Use Contract',
    plural: 'Data Use Contracts',
    token: 'data-use-contract',
  },
  data_management_maturity: {
    icon: 'chart-no-axes-combined',
    component: ChartNoAxesCombined,
    label: 'Data Management Maturity',
    plural: 'Data Management Maturity',
    token: 'application-domain',
  },
  // Existing vocabulary, accountability and technical/workflow identities retain their established meaning.
  business_term: {
    icon: 'book-open',
    component: BookOpen,
    label: 'Business Term',
    plural: 'Business Terms',
    token: 'glossary',
  },
  user: { icon: 'user-round', component: UserRound, label: 'User', plural: 'Users', token: 'tag' },
  source_system: {
    icon: 'server',
    component: Server,
    label: 'Source System',
    plural: 'Source Systems',
    token: 'data-domain',
  },
  access_request: {
    icon: 'file-check-2',
    component: FileCheck2,
    label: 'Access Request',
    plural: 'Access Requests',
    token: 'tag',
  },
} as const
export type EntityType = keyof typeof ENTITY_VISUALS
// Boundaries use explicit aliases; arbitrary casing/replacement must not create new canonical identities.
export const ENTITY_ALIASES = {
  domain: 'data_domain',
  domains: 'data_domain',
  'data-domain': 'data_domain',
  DATA_DOMAIN: 'data_domain',
  dataDomain: 'data_domain',
  DataDomain: 'data_domain',
  product: 'data_product',
  products: 'data_product',
  'data-product': 'data_product',
  DATA_PRODUCT: 'data_product',
  dataProduct: 'data_product',
  DataProduct: 'data_product',
  asset: 'data_asset',
  assets: 'data_asset',
  'data-asset': 'data_asset',
  DATA_ASSET: 'data_asset',
  dataAsset: 'data_asset',
  DataAsset: 'data_asset',
  'use-case': 'use_case',
  'use-cases': 'use_case',
  USE_CASE: 'use_case',
  useCase: 'use_case',
  UseCase: 'use_case',
  'application-domain': 'application_domain',
  'application-domains': 'application_domain',
  APPLICATION_DOMAIN: 'application_domain',
  applicationDomain: 'application_domain',
  ApplicationDomain: 'application_domain',
  'business-layer': 'business_layer',
  'business-rule': 'business_rule',
  'business-rules': 'business_rule',
  'logical-data-model': 'logical_data_model',
  'logical-data-models': 'logical_data_model',
  'logical-entities': 'logical_entity',
  'logical-attributes': 'logical_attribute',
  glossaries: 'glossary',
  GLOSSARY: 'glossary',
  Glossary: 'glossary',
  'critical-data-element': 'critical_data_element',
  'critical-data-elements': 'critical_data_element',
  CRITICAL_DATA_ELEMENT: 'critical_data_element',
  criticalDataElement: 'critical_data_element',
  CriticalDataElement: 'critical_data_element',
  tags: 'tag',
  TAG: 'tag',
  Tag: 'tag',
  classifications: 'classification',
  CLASSIFICATION: 'classification',
  Classification: 'classification',
  'data-quality': 'data_quality',
  data_quality: 'data_quality',
  DATA_QUALITY: 'data_quality',
  DataQuality: 'data_quality',
  'data-issue': 'data_issue',
  'data-issues': 'data_issue',
  DATA_ISSUE: 'data_issue',
  'data-use-contract': 'data_use_contract',
  'data-use-contracts': 'data_use_contract',
  DATA_USE_CONTRACT: 'data_use_contract',
  'data-management-maturity': 'data_management_maturity',
  'business-term': 'business_term',
  'business-terms': 'business_term',
  BUSINESS_TERM: 'business_term',
  'source-system': 'source_system',
  'source-systems': 'source_system',
  SOURCE_SYSTEM: 'source_system',
  users: 'user',
  USER: 'user',
} as const satisfies Record<string, EntityType>
export type EntityAlias = keyof typeof ENTITY_ALIASES
export type EntityIdentity = EntityType | EntityAlias
export const UNKNOWN_ENTITY_VISUAL = {
  icon: 'circle-help',
  component: CircleHelp,
  label: 'Unknown entity type',
  plural: 'Unknown entities',
  token: 'tag',
} as const
export function externalEntityType(value: unknown): EntityType | 'unknown' {
  // External adapters may encounter future providers; known internal references remain statically typed.
  if (typeof value !== 'string') return 'unknown'
  if (Object.prototype.hasOwnProperty.call(ENTITY_VISUALS, value)) return value as EntityType
  return Object.prototype.hasOwnProperty.call(ENTITY_ALIASES, value)
    ? ENTITY_ALIASES[value as EntityAlias]
    : 'unknown'
}
export function entityVisual(type: EntityIdentity) {
  // An invalid internal reference is a programming error, never a silent generic icon.
  const canonical = externalEntityType(type)
  if (canonical === 'unknown') throw new Error(`Unregistered Marketplace entity type: ${type}`)
  return ENTITY_VISUALS[canonical]
}

const routeEntities: Record<string, EntityType> = {
  'business-rules': 'business_rule',
  products: 'data_product',
  'logical-data-models': 'logical_data_model',
  domains: 'data_domain',
  'application-domains': 'application_domain',
  assets: 'data_asset',
  'business-layer': 'business_layer',
  glossary: 'glossary',
  'business-terms': 'business_term',
  'use-cases': 'use_case',
  'critical-data-elements': 'critical_data_element',
  classifications: 'classification',
  tags: 'tag',
  'data-quality': 'data_quality',
  'data-issues': 'data_issue',
  'data-use-contracts': 'data_use_contract',
  requests: 'data_use_contract',
  'my-tasks': 'data_use_contract',
  'data-management-maturity': 'data_management_maturity',
  users: 'user',
  'source-systems': 'source_system',
}
export function entityForRoute(route: string | undefined): EntityType | undefined {
  // Route hierarchy supplies identity without guessing human labels or fetching entity names.
  const parts =
    route
      ?.replace(/^#?\/?/, '')
      .split('?')[0]
      ?.split('/') ?? []
  const section =
    parts[0] === 'admin' ? (parts[1] === 'technical-metadata' ? parts[2] : parts[1]) : parts[0]
  return Object.prototype.hasOwnProperty.call(routeEntities, section)
    ? routeEntities[section]
    : undefined
}

export function entityVisualTokens(type: EntityIdentity | 'unknown') {
  // DOM and graph adapters share the same semantic theme references, including accessible dark foregrounds.
  const visual = type === 'unknown' ? UNKNOWN_ENTITY_VISUAL : entityVisual(type)
  // Business layer identities reuse the existing green palette in both appearances.
  if (visual.token === 'business-layer')
    return {
      color: 'light-dark(var(--green-700), var(--green-100))',
      background: 'light-dark(var(--green-050), var(--green-900))',
      primary: 'var(--green-700)',
    }
  return {
    color: `var(--entity-${visual.token}-color)`,
    background: `var(--entity-${visual.token}-background)`,
    primary: `var(--entity-${visual.token}-primary)`,
  }
}

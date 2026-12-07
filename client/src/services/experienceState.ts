import { shallowRef } from 'vue'
import type { FeatureScopeValues } from './generated/feature_scope_values'

const settings = shallowRef<FeatureScopeValues>({})

export function setApplicationExperiences(values: FeatureScopeValues | undefined) {
  // Replace all flags together after bootstrap or an acknowledged save.
  settings.value = values ?? {}
}

export function experienceEnabled(group: keyof FeatureScopeValues) {
  return settings.value[group] !== false
}

// Match direct routes and navigation links through the same experience map.
const groups: Readonly<Record<string, keyof FeatureScopeValues>> = {
  domains: 'catalogue_foundation_enabled',
  domain: 'catalogue_foundation_enabled',
  'catalogue-domains': 'catalogue_foundation_enabled',
  'application-domains': 'catalogue_foundation_enabled',
  'source-systems': 'catalogue_foundation_enabled',
  assets: 'catalogue_foundation_enabled',
  tags: 'catalogue_foundation_enabled',
  classifications: 'catalogue_foundation_enabled',
  glossary: 'glossary_business_terms_enabled',
  'business-terms': 'glossary_business_terms_enabled',
  products: 'delivery_consumption_enabled',
  product: 'delivery_consumption_enabled',
  'use-cases': 'delivery_consumption_enabled',
  'data-use-contracts': 'delivery_consumption_enabled',
  'access-requests': 'delivery_consumption_enabled',
  requests: 'delivery_consumption_enabled',
  saved: 'delivery_consumption_enabled',
  'business-layer': 'business_logical_modelling_enabled',
  'logical-data-models': 'business_logical_modelling_enabled',
  'critical-data-elements': 'business_logical_modelling_enabled',
  'data-quality': 'quality_remediation_enabled',
  'business-rules': 'quality_remediation_enabled',
  'data-issues': 'quality_remediation_enabled',
  'my-issues': 'quality_remediation_enabled',
}

export function experienceRouteEnabled(route: string) {
  const [path = '', query] = route.replace(/^#/, '').split('?')
  const [family = '', identity, section] = path.split('/')
  const params = new URLSearchParams(query)
  if (family === 'search') {
    const kind = params.get('type') ?? ''
    return !Object.prototype.hasOwnProperty.call(groups, kind) || experienceEnabled(groups[kind])
  }
  if (family === 'admin' && /(?:^|\/)source-systems(?:\/|$)/.test(path))
    return experienceEnabled('catalogue_foundation_enabled')
  if (family === 'users' && identity && section === 'data-issues')
    return experienceEnabled('quality_remediation_enabled')
  if (Object.prototype.hasOwnProperty.call(groups, family) && !experienceEnabled(groups[family]))
    return false
  if (identity && ['assets', 'domains', 'domain', 'products', 'product'].includes(family)) {
    const tab = params.get('tab')
    if (tab && Object.prototype.hasOwnProperty.call(groups, tab))
      return experienceEnabled(groups[tab])
    if (tab === 'data-products') return experienceEnabled('delivery_consumption_enabled')
    if (tab === 'data-assets') return experienceEnabled('catalogue_foundation_enabled')
  }
  return true
}

// Explicit dispatcher families define navigation ownership for collections, details and filtered entry points.
const sections: Readonly<Record<string, string>> = {
  discover: 'discover',
  search: 'discover',
  glossary: 'glossary',
  'business-terms': 'business-terms',
  'business-layer': 'business-layer',
  classifications: 'classifications',
  'critical-data-elements': 'critical-data-elements',
  domains: 'domains',
  'application-domains': 'application-domains',
  products: 'products',
  assets: 'assets',
  'data-quality': 'data-quality',
  'data-issues': 'data-issues',
  'use-cases': 'use-cases',
  tags: 'tags',
  sections: 'sections',
  'developer-portal': 'developer-portal',
  'data-management-maturity': 'data-management-maturity',
  'logical-data-models': 'logical-data-models',
  'business-rules': 'business-rules',
}
export function primaryNavigationRoute(route: string): string | undefined {
  // Business Terms keeps its overview and stable-ID detail family together beneath More.
  const [path = '', query] = route.replace(/^#/, '').split('?')
  const [family, child] = path.split('/')
  if (family === 'search' && new URLSearchParams(query).get('type') === 'business-terms')
    return 'business-terms'
  if (/^admin\/technical-metadata\/source-systems(?:\/|$)/.test(path)) return 'source-systems'
  if (family === 'admin')
    return child === 'domains' || child === 'application-domains' ? child : undefined
  // Unknown URLs must not inherit Object prototype names as catalogue destinations.
  return family && Object.prototype.hasOwnProperty.call(sections, family)
    ? sections[family]
    : undefined
}

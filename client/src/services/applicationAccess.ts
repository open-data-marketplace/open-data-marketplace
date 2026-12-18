import type { PublicConfiguration } from './generated/public_configuration'

export async function getPublicConfiguration(signal?: AbortSignal): Promise<PublicConfiguration> {
  // Bootstrap cannot infer a public deployment from a network error or malformed response.
  const response = await fetch('/api/config/public', {
    credentials: 'same-origin',
    cache: 'no-store',
    signal,
  })
  if (!response.ok) throw new Error('Application configuration is unavailable.')
  const value: unknown = await response.json()
  if (
    !value ||
    typeof value !== 'object' ||
    !('access_mode' in value) ||
    !['public', 'private'].includes(String(value.access_mode)) ||
    !('authentication_enabled' in value) ||
    typeof value.authentication_enabled !== 'boolean' ||
    !('registration_enabled' in value) ||
    typeof value.registration_enabled !== 'boolean'
  ) {
    throw new Error('Application configuration is invalid.')
  }
  return value as PublicConfiguration
}

export function normalizeRoutePath(path: string): string {
  // External deep links may encode route separators even though Marketplace uses hash paths.
  return path.replace(/%2f/gi, '/')
}

export function safeReturnRoute(value: string | null | undefined): string | undefined {
  // Return destinations are application hashes only: never URLs, relative traversal or executable schemes.
  if (
    !value ||
    value.length > 2048 ||
    /[\\\s]/.test(value) ||
    [...value].some((character) => character.charCodeAt(0) < 32)
  )
    return undefined
  const route = value.replace(/^#/, '')
  const queryStart = route.indexOf('?')
  const path = normalizeRoutePath(queryStart < 0 ? route : route.slice(0, queryStart))
  const query = queryStart < 0 ? '' : route.slice(queryStart)
  if (
    path.includes('..') ||
    !/^(?:discover|sections|developer-portal|domains|domain|catalogue-domains|application-domains|source-systems|products|product|use-cases|glossary|business-terms|business-layer|logical-data-models|business-rules|critical-data-elements|assets|data-quality|data-issues|classifications|tags|search|users|requests|my-tasks|my-issues|saved|activity|data-use-contracts|access-requests|ask-the-agent|data-management-maturity|admin|settings)(?:\/[a-zA-Z0-9_-]+)*$/.test(
      path,
    )
  )
    return undefined
  return `${path}${query}`
}

export function protectedRoute(route: string): boolean {
  // Administrative/personal workflows stay hidden while public catalogue views retain their existing UI.
  const path = route.split('?')[0] ?? ''
  // Source catalogue reads are public even though their established URLs live under admin.
  if (
    /^admin\/technical-metadata\/source-systems(?:\/\d+(?:\/(?:overview|catalogs|databases|tables|columns|history))?)?$/.test(
      path,
    )
  )
    return false
  return (
    path === 'business-rules' ||
    // AI mapping is a signed-in workflow, including direct links to saved analyses.
    /^(?:business-layer\/collections|glossary)\/\d+\/ai-mapper$/.test(path) ||
    /^logical-data-models(?:\/(?:import\/dbml|\d+\/(?:entities|diagram|attributes|ai-mapper)))?$/.test(
      path,
    ) ||
    /^(?:admin|requests|my-tasks|my-issues|saved|activity|data-issues|data-use-contracts|access-requests|ask-the-agent|data-management-maturity|settings)(?:\/|$)/.test(
      path,
    ) ||
    // The user directory is administrative, but individual owner profiles are public.
    path === 'users' ||
    /^users\/\d+\/data-issues$/.test(path) ||
    /\/(?:create|edit)(?:\/|$)/.test(path)
  )
}

export function publicDetailEndpoint(route: string): string | undefined {
  // Logout probes only known record reads; all other public navigation can safely remount normally.
  const [path] = route.split('?')
  const source = /^admin\/technical-metadata\/source-systems\/(\d+)(?:\/|$)/.exec(path ?? '')
  if (source) return `/public/source-systems/${source[1]}/catalogue-detail`
  const collection = /^business-layer\/collections\/(\d+)/.exec(path ?? '')
  if (collection) return `/public/glossaries/${collection[1]}`
  const mappings = [
    ['products', 'data-products'],
    ['glossary', 'glossaries'],
    ['business-terms', 'business-terms'],
    ['assets', 'assets'],
    ['critical-data-elements', 'critical-data-elements'],
    ['domains', 'domains'],
    ['tags', 'tags'],
    ['use-cases', 'use-cases'],
    ['application-domains', 'application-domains'],
    ['source-systems', 'source-systems'],
    ['users', 'users'],
  ] as const
  for (const [frontend, api] of mappings) {
    const match = new RegExp(`^${frontend}/(\\d+)(?:/.*)?$`).exec(path ?? '')
    if (match) return `/public/${api}/${match[1]}`
  }
  return undefined
}

export function routeDetailEndpoints(route: string): string[] {
  // Reuse public identity mappings; transport still selects public or authenticated projections.
  const endpoint = publicDetailEndpoint(route)
  const paths = endpoint ? [endpoint.slice('/public'.length)] : []
  const path = route.split('?')[0] ?? ''
  const privateDetail =
    /^(data-issues|data-use-contracts|access-requests|business-rules)\/(\d+)(?:\/edit)?$/.exec(path)
  if (privateDetail) paths.push(`/${privateDetail[1]}/${privateDetail[2]}`)
  const assetEdit = /^assets\/(\d+)\/edit$/.exec(path)
  if (assetEdit) paths.push(`/data-assets/${assetEdit[1]}/edit`)
  // Model views load their identity through browse/diagram reads, or an exact nested concept.
  const model =
    /^logical-data-models\/(\d+)\/(entities|attributes|diagram|explorer|ai-mapper)(?:\/(\d+)(?:\/edit)?)?$/.exec(
      path,
    )
  if (model) {
    const root = `/logical-data-models/${model[1]}`
    if (model[3]) {
      paths.push(`${root}/${model[2]}/${model[3]}`, `${root}/${model[2]}/${model[3]}/links`)
    } else {
      paths.push(`${root}/entities`, `${root}/attributes`, `${root}/diagram`)
    }
  }
  return paths
}

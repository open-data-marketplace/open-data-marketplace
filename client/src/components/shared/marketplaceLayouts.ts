export type MarketplaceContainer = 'wide'
export type MarketplaceLayoutFamily = 'A' | 'B' | 'C' | 'D' | 'E'

export interface MarketplacePageLayout {
  container: MarketplaceContainer
  family: MarketplaceLayoutFamily
}

export function marketplacePageLayout(route: string): MarketplacePageLayout {
  // Page selection belongs to navigation; the structural primitives never depend on catalogue entities.
  const path = route.replace(/^#/, '').split('?')[0] ?? ''
  if (
    /^search$/.test(path) ||
    /^logical-data-models\/\d+\/(?:entities|diagram|attributes|ai-mapper)(?:\/\d+(?:\/edit)?)?$/.test(
      path,
    ) ||
    /^business-terms\/\d+\/relationships$/.test(path)
  ) {
    return { container: 'wide', family: 'E' }
  }
  if (path === 'ask-the-agent' || /^assets\/\d+\/lineage\/create$/.test(path)) {
    // Creation tools keep the same capped page geometry as their originating Asset detail.
    return { container: 'wide', family: 'E' }
  }
  if (path === 'discover') {
    return { container: 'wide', family: 'A' }
  }
  if (
    /^tags\/\d+$/.test(path) ||
    /^classifications\/[^/]+$/.test(path) ||
    /^glossary\/\d+\/(?:relationships|graph)$/.test(path)
  ) {
    // Glossary graphs and scoped discovery align their hero and content with the shared catalogue width.
    return { container: 'wide', family: 'E' }
  }
  if (
    /^assets\/\d+$/.test(path) ||
    /^admin\/technical-metadata\/source-systems\/\d+(?:\/[^/]+)?$/.test(path)
  ) {
    return { container: 'wide', family: 'D' }
  }
  if (
    /^(data-use-contracts|admin\/data-use-contracts|requests|my-tasks|users|data-management-maturity)$/.test(
      path,
    ) ||
    /^(products|use-cases|assets|data-quality|data-issues|my-issues|domains|application-domains|critical-data-elements|glossary|business-terms|classifications|tags|logical-data-models|business-rules)$/.test(
      path,
    )
  ) {
    return { container: 'wide', family: 'B' }
  }
  if (/^glossary\/\d+(?:\/relationship-types)?$/.test(path)) {
    return { container: 'wide', family: 'B' }
  }
  if (
    /^admin\/technical-metadata\/(asset-types|relationship-types|attribute-definitions|source-systems(?:\/create)?)$/.test(
      path,
    )
  ) {
    return { container: 'wide', family: 'B' }
  }
  if (
    /^application-domains\/\d+\/(?:custodians|source-systems)$/.test(path) ||
    /^products\/\d+\/review$/.test(path) ||
    /^(domains|products|use-cases|business-terms|critical-data-elements|users|application-domains|data-use-contracts|data-issues|business-rules)\/\d+$/.test(
      path,
    )
  ) {
    return { container: 'wide', family: 'C' }
  }
  // Every route shares the same outer width; layout families describe the content within it.
  return { container: 'wide', family: 'A' }
}

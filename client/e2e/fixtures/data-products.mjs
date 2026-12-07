export function legacyProductPublicationDetail(productId, canManage = false) {
  // Each synthetic legacy fixture has an independent family and no validated release or provenance.
  return {
    data_product_id: productId,
    family_id: productId,
    family_public_id: `00000000-0000-4000-8000-${String(productId).padStart(12, '0')}`,
    major_version: 1,
    environment: 'production',
    predecessor_id: null,
    publication_method: 'steward_ui',
    creation_method_known: false,
    creation_actor: null,
    current_release: null,
    siblings: [],
    next_major: {
      version: '2.0.0',
      family_id: productId,
      predecessor_id: productId,
      available: false,
      reason: 'Adopt this legacy product before creating a new major version.',
    },
    permissions: {
      can_manage: canManage,
      can_publish: canManage,
      can_create_major: false,
      managed_version: false,
    },
  }
}

export function dataProductPage(products, url) {
  // Browser fixtures reproduce the bounded discovery contract without fetching a real catalogue.
  const query = url.searchParams.get('search')?.trim().toLowerCase() ?? ''
  const domains = url.searchParams.getAll('domain_ids').map(Number)
  const matches = products.filter(
    (product) =>
      (!domains.length || domains.includes(product.domain_id)) &&
      `${product.name} ${product.definition}`.toLowerCase().includes(query),
  )
  const offset = Number(url.searchParams.get('offset') ?? 0)
  const limit = Number(url.searchParams.get('limit') ?? 20)
  return {
    items: matches.slice(offset, offset + limit).map((product) => ({
      domain_name: 'Customer',
      owner_name: 'Fixture owner',
      data_quality: {
        score: null,
        rag_status: 'unknown',
        total_assets: 0,
        assessed_assets: 0,
        unassessed_assets: 0,
        asset_coverage: '0.00',
        coverage: '0.00',
        total_checks: 0,
        passed_checks: 0,
        warned_checks: 0,
        failed_checks: 0,
        error_checks: 0,
        last_assessed_at: null,
      },
      ...product,
    })),
    total: matches.length,
    catalogue_total: products.length,
    facets: {
      domains: [...new Set(products.map((product) => product.domain_id))].map((id) => ({
        id,
        name: 'Customer',
        count: products.filter((product) => product.domain_id === id).length,
      })),
      statuses: {},
      types: {},
      certifications: {},
    },
    quality_counts: { green: 0, amber: 0, red: 0, unknown: matches.length },
  }
}

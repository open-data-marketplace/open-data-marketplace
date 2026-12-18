import assert from 'node:assert/strict'

// Follow each static edge once, including shared chunks that can defeat a lazy route.
export function initialFiles(manifest, roots, label) {
  const found = new Set()
  function visit(key) {
    // Dynamic imports are excluded until the visitor opens that page or panel.
    if (found.has(key)) return
    assert(manifest[key], `Missing manifest entry: ${key}`)
    found.add(key)
    for (const imported of manifest[key].imports ?? []) visit(imported)
  }

  for (const root of roots) visit(root)
  assert(
    ![...found].some(
      (key) =>
        key.startsWith('src/') &&
        /LogicalConceptDetailPage|AssetLineagePanel|TermRelationshipExplorer|ServerSettingsDialog|TechnicalMetadataAdmin|UsersOverview|ContractViewDeployment|SourceSystemDetail|SourceScanProgressDialog|SourceScanQueue|DataQualityOverview|DataAssetsOverview|AppSelectTree|MarketplaceNotFound|AuthenticationRequiredPage|PasswordChangePopover/.test(
          key,
        ),
    ),
    `${label} eagerly loads detail, advanced or administrator content`,
  )
  // Worker URLs can live on a vendor chunk without the graph page being a static import.
  const files = new Set()
  for (const key of found) {
    const { file, css = [], assets = [] } = manifest[key]
    assert(
      ![file, ...assets].some((path) => /(^|\/)elk-worker[.-]/.test(path)),
      `${label} eagerly references the graph worker`,
    )
    files.add(file)
    for (const style of css) files.add(style)
  }
  return files
}

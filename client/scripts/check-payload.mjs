import assert from 'node:assert/strict'
import { readFile, readdir } from 'node:fs/promises'
import { resolve } from 'node:path'
import { gzipSync } from 'node:zlib'

// Guard actual production dependencies, including shared chunks that can defeat lazy loading.
const directory = resolve(process.argv[2] ?? 'dist')
const manifest = JSON.parse(await readFile(resolve(directory, '.vite/manifest.json'), 'utf8'))
function dependencies(key, found = new Set()) {
  // Dynamic imports are excluded until the visitor opens that page or panel.
  if (found.has(key)) return found
  assert(manifest[key], `Missing manifest entry: ${key}`)
  found.add(key)
  for (const imported of manifest[key].imports ?? []) dependencies(imported, found)
  return found
}
for (const [label, roots, jsBudget, cssBudget] of [
  // Expired-session recovery adds 583 gzip bytes to the 10,098-byte sign-in CSS baseline.
  ['Sign-in', ['index.html'], 50_000, 10_700],
  [
    'Discover',
    [
      'index.html',
      'src/components/application/WelcomePage.vue',
      'src/components/discover/MarketplaceHome.vue',
    ],
    // Responsive category shortcuts add 207 gzip bytes to the 100,393-byte baseline.
    // Lazy single-Domain tree selection adds 282 bytes to the subsequent 100,688-byte baseline.
    // Keep detail and advanced components deferred while allowing the measured layout behavior.
    // The deferred deployment card changes the shared shell preload metadata by a few bytes.
    // Deferred scan requests change only shell/preload content hashes: 101,006 → 101,034 gzip bytes.
    // Retain the original four-byte measured headroom; explicitly guard scan detail/progress deferral below.
    // Queue route/breadcrumb and preload hashes measure 101,084 gzip bytes.
    // The hierarchical quality picker changes shell/preload hashes to 101,111 gzip bytes.
    // Allow 20 bytes of hash variation; explicitly guard quality and queue-panel deferral below.
    // Shared multi-domain presentation measures 101,263 bytes; retain 20 bytes for preload hash variation.
    // Moving Asset search changes deferred preload metadata to 101,288 bytes; allow 20 bytes of hash variation.
    // NN with Design Imports and NN Branding measures 101,727 gzip bytes; allow 73 bytes of headroom.
    101_800,
    25_000,
  ],
]) {
  const keys = new Set(roots.flatMap((root) => [...dependencies(root)]))
  const files = new Set(
    [...keys].flatMap((key) => [manifest[key].file, ...(manifest[key].css ?? [])]),
  )
  for (const [extension, budget] of [
    ['.js', jsBudget],
    ['.css', cssBudget],
  ]) {
    let size = 0
    for (const file of files) {
      if (file.endsWith(extension))
        size += gzipSync(await readFile(resolve(directory, file))).length
    }
    console.log(`${label} ${extension}: ${size} gzip bytes / ${budget} budget`)
    assert(size <= budget, `${label} ${extension} exceeds its initial-load budget`)
  }
  assert(
    ![...keys].some(
      (key) =>
        key.startsWith('src/') &&
        /LogicalConceptDetailPage|AssetLineagePanel|TermRelationshipExplorer|ServerSettingsDialog|TechnicalMetadataAdmin|UsersOverview|ContractViewDeployment|SourceSystemDetail|SourceScanProgressDialog|SourceScanQueue|DataQualityOverview|DataAssetsOverview|AppSelectTree|MarketplaceNotFound|AuthenticationRequiredPage|PasswordChangePopover/.test(
          key,
        ),
    ),
    `${label} eagerly loads detail, advanced or administrator content`,
  )
}
for (const filename of await readdir(resolve(directory, 'static'))) {
  // Shared image URL modules are JavaScript chunks, not the photographic files they reference.
  if (filename.endsWith('.js') && manifest[`_${filename}`]?.file === `static/${filename}`) continue
  // Keep the original artwork in source control while serving only optimized photographic assets.
  if (/^(?:hero_|background-)/.test(filename)) {
    assert(filename.endsWith('.webp'), `Unoptimized photograph: ${filename}`)
    const content = await readFile(resolve(directory, 'static', filename))
    assert(content.length <= 180_000, `Photograph exceeds 180 KB: ${filename}`)
  }
}

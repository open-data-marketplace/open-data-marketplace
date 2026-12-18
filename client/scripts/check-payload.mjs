import assert from 'node:assert/strict'
import { readFile, readdir } from 'node:fs/promises'
import { resolve } from 'node:path'
import { initialFiles } from './initial-payload.mjs'
import { gzipSync } from 'node:zlib'

// Guard actual production dependencies, including shared chunks that can defeat lazy loading.
const directory = resolve(process.argv[2] ?? 'dist')
const manifest = JSON.parse(await readFile(resolve(directory, '.vite/manifest.json'), 'utf8'))
for (const [label, roots, jsBudget, cssBudget] of [
  // Fixed allowances cover preload hash churn. Report drift from the reviewed build.
  ['Sign-in', ['index.html'], [45_499, 50_000], [10_694, 10_694 + 128]],
  [
    'Discover',
    [
      'index.html',
      'src/components/application/WelcomePage.vue',
      'src/components/discover/MarketplaceHome.vue',
    ],
    [101_735, 101_735 + 128],
    [20_458, 25_000],
  ],
]) {
  const files = initialFiles(manifest, roots, label)
  for (const [extension, [baseline, budget]] of [
    ['.js', jsBudget],
    ['.css', cssBudget],
  ]) {
    let size = 0
    for (const file of files) {
      if (file.endsWith(extension))
        size += gzipSync(await readFile(resolve(directory, file))).length
    }
    console.log(
      `${label} ${extension}: ${size} gzip bytes / ${budget} budget (delta ${size - baseline})`,
    )
    assert(size <= budget, `${label} ${extension} exceeds its initial-load budget`)
  }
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

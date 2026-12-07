import { readFile, readdir } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const root = fileURLToPath(new URL('../', import.meta.url))

// Inspect every Vue component so route wrappers and shared editor shells cannot escape the inventory.
async function vueFiles(directory) {
  const entries = await readdir(directory, { withFileTypes: true })
  const nested = await Promise.all(
    entries.map((entry) => {
      const name = path.join(directory, entry.name)
      return entry.isDirectory() ? vueFiles(name) : entry.name.endsWith('.vue') ? [name] : []
    }),
  )
  return nested.flat().sort()
}
const files = await vueFiles(path.join(root, 'src/components'))
const welcome = await readFile(
  path.join(root, 'src/components/application/WelcomePage.vue'),
  'utf8',
)
const routeOwners = new Set(
  [...welcome.matchAll(/const\s+\w+\s*=\s*lazyComponent\([\s\S]*?import\('([^']+)'\)/g)].map(
    (match) => path.resolve(root, 'src/components/application', match[1]),
  ),
)
const pages = []
for (const file of files) {
  const source = await readFile(file, 'utf8')
  const template = source.match(/<template>([\s\S]*?)\n<\/template>/)?.[1] ?? ''
  const name = path.basename(file, '.vue')
  const routeOwner = routeOwners.has(file)
  const hasHeader = /<(?:EntityHero|MarketplacePageHeader|MarketplacePage)\b/.test(template)
  if (
    !routeOwner &&
    !hasHeader &&
    !/(?:Page|Overview|Discovery|Workspace|Admin|Detail)$/.test(name)
  )
    continue
  const flags = []
  if (file.includes(`${path.sep}shared${path.sep}`)) continue
  const framed = /<MarketplacePage\b/.test(template)
  const delegated =
    /<(?:GlossaryEditorShell|BusinessTermHero|LogicalModelWorkspace|DataProductEditor|UseCaseEditor)\b/.test(
      template,
    )
  const hero = /<EntityHero\b/.test(template)
  const header = /<MarketplacePageHeader\b/.test(template)
  // These are source-confirmed structural risks, not claims that each screen is broken in a browser.
  if (hero && !framed && !delegated) flags.push('page-assembles-hero')
  if (header && !hero && !framed && !delegated) flags.push('header-without-owned-frame')
  if (/class="[^"]*(?:container|app-container)[^"]*page-header--hero/.test(template))
    flags.push('page-owns-hero-gutters')
  if (/<AppBreadcrumb\b/.test(template) && !framed) flags.push('page-owns-breadcrumb-placement')
  if (/\.\S*(?:hero|header)\S*[^}]*\{[^}]*(?:padding|margin|min-height|height):/s.test(source))
    flags.push('local-header-geometry')
  if (/--app-content-max-width\s*:|max-width:\s*(?:none|\d+(?:px|rem))/.test(source))
    flags.push('local-width-rule')
  pages.push({
    component: name,
    file: path.relative(root, file).replaceAll(path.sep, '/'),
    role: routeOwner ? 'route-owner' : hasHeader ? 'shared-or-nested-page-shell' : 'nested-view',
    frame: framed
      ? 'shared-page-frame'
      : delegated
        ? 'delegated-shared-frame'
        : hero || header
          ? 'legacy-assembly'
          : 'delegated-or-custom',
    flags,
  })
}
const counts = Object.fromEntries(
  [...new Set(pages.flatMap((page) => page.flags))]
    .sort()
    .map((flag) => [flag, pages.filter((page) => page.flags.includes(flag)).length]),
)
process.stdout.write(
  `${JSON.stringify(
    {
      scope:
        'All Vue components scanned; route owners come from the hash dispatcher. Flags require contextual review.',
      scannedComponents: files.length,
      pageAndShellComponents: pages.length,
      framedComponents: pages.filter((page) => page.frame === 'shared-page-frame').length,
      counts,
      pages,
    },
    null,
    2,
  )}\n`,
)

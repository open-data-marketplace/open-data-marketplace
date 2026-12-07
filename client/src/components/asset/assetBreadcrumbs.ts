import type { AssetHierarchyNode } from '../../services/generated/asset_hierarchy_node'
import type { BreadcrumbItem } from '../shared/breadcrumbRoutes'

export function assetBreadcrumbs(
  nodes: AssetHierarchyNode[],
  currentName?: string,
): BreadcrumbItem[] {
  // Asset breadcrumbs omit the Source system while the unchanged hierarchy card retains it.
  const assets = nodes.filter((node) => node.type !== 'source_system')
  const context: BreadcrumbItem[] = [
    { label: 'Home', href: '#discover' },
    { label: 'Data assets', href: '#assets' },
  ]
  if (!assets.length) return currentName ? [...context, { label: currentName }] : context
  return [
    ...context,
    ...assets.map((node, index) => {
      const current = index === assets.length - 1
      return {
        label: current && currentName ? currentName : node.name,
        // Physical levels keep the same type-specific identity as the hierarchy card.
        entityType: 'data_asset' as const,
        assetType: node.type,
        current,
        href: current ? undefined : `#assets/${node.id}`,
      }
    }),
  ]
}

export function sourceSystemBreadcrumbs(name?: string): BreadcrumbItem[] {
  // Source pages return to the Source systems catalogue; a Source system is not a parent Asset.
  return [
    { label: 'Home', href: '#discover' },
    { label: 'Source systems', href: '#admin/technical-metadata/source-systems' },
    ...(name ? [{ label: name, entityType: 'source_system' as const, current: true }] : []),
  ]
}

import { h, render } from 'vue'
import { entityVisual, type EntityIdentity } from './entityVisuals'

const paths = new Map<EntityIdentity, string>()
export function entitySvgPaths(type: EntityIdentity): string {
  // D3 reuses the installed Lucide geometry once per identity, without a Vue instance for every graph node.
  const cached = paths.get(type)
  if (cached !== undefined) return cached
  const host = document.createElement('span')
  render(h(entityVisual(type).component), host)
  const geometry = host.querySelector('svg')?.innerHTML ?? ''
  render(null, host)
  if (!geometry) throw new Error(`Missing entity icon geometry: ${type}`)
  paths.set(type, geometry)
  return geometry
}

const masks = new Map<EntityIdentity, string>()
export function entitySvgMask(type: EntityIdentity): string {
  // Default VueFlow nodes keep their built-in handles; a cached decorative mask adds canonical identity.
  const existing = masks.get(type)
  if (existing) return existing
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="black" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${entitySvgPaths(type)}</svg>`
  const mask = `url("data:image/svg+xml,${encodeURIComponent(svg)}")`
  masks.set(type, mask)
  return mask
}

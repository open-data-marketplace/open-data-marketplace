import type { EntityIdentity } from '../shared/entityVisuals'

export const maturityEntities = {
  use_case: { route: 'use-cases', icon: 'use_case', label: 'Use Case' },
  data_product: { route: 'products', icon: 'data_product', label: 'Data Product' },
  data_asset: { route: 'assets', icon: 'data_asset', label: 'Data Asset' },
  critical_data_element: {
    route: 'critical-data-elements',
    icon: 'critical_data_element',
    label: 'Critical Data Element',
  },
} as const satisfies Record<string, { route: string; icon: EntityIdentity; label: string }>
export type MaturityEntityType = keyof typeof maturityEntities

export function maturityEntityType(type: string): MaturityEntityType | undefined {
  // Only known catalogue routes can become links; generated prose is never parsed for URLs.
  return (Object.keys(maturityEntities) as MaturityEntityType[]).find((key) => key === type)
}

export function maturityEntityRoute(type: MaturityEntityType, id: number): string {
  return `${maturityEntities[type].route}/${id}`
}

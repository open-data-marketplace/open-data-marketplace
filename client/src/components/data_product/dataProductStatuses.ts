import type { DataProduct } from '../../services/dataProducts'

export const DATA_PRODUCT_STATUSES: Record<
  DataProduct['status'],
  { label: string; description: string }
> = {
  ideation: { label: 'Ideation', description: 'Data product idea identified and validated.' },
  design: { label: 'Design', description: 'Requirements, ownership, purpose and design defined.' },
  build: { label: 'Build', description: 'Product is being developed, tested and documented.' },
  published: { label: 'Published', description: 'Product is available and consumable by users.' },
  contained: {
    label: 'Contained',
    description: 'Product is being phased out; access and dependencies are being managed.',
  },
  retired: {
    label: 'Retired',
    description: 'Product has been decommissioned and is no longer available.',
  },
}

export const dataProductStatusOptions = Object.entries(DATA_PRODUCT_STATUSES).map(
  ([value, status]) => ({
    value: value as DataProduct['status'],
    ...status,
  }),
)

export function availableDataProductStatuses(
  status?: DataProduct['status'],
  hasPublicationHistory = false,
) {
  // Published, Contained and Retired advance without returning to development or losing evidence.
  const forward = ['published', 'contained', 'retired']
  const start = status ? forward.indexOf(status) : -1
  return dataProductStatusOptions.filter((option) =>
    start >= 0
      ? forward.slice(start).includes(option.value)
      : !hasPublicationHistory || forward.includes(option.value),
  )
}

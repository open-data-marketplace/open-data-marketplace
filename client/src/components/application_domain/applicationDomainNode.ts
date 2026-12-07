import type { ApplicationDomain } from '../../services/applicationDomains'
import type { ExplorerSource } from '../../services/sourceSystems'

export type SourceSystemNodeAction = 'details' | 'edit' | 'reassign' | 'detach'
export interface SourceSystemNodeData {
  source: ExplorerSource
  selected: boolean
  matchesSearch: boolean
  canEdit: boolean
  canRemove: boolean
  onSelect: () => void
  onAction: (action: SourceSystemNodeAction) => void
}

export type ApplicationDomainNodeAction = 'details' | 'edit' | 'add-child' | 'delete'

export interface ApplicationDomainNodeData {
  domain: ApplicationDomain
  ownerName: string
  sourceSystemCount: number
  selected: boolean
  hasChildren: boolean
  expanded: boolean
  matchesSearch: boolean
  canEdit: boolean
  canAddChild: boolean
  deleting: boolean
  onSelect: () => void
  onToggle: () => void
  onAction: (action: ApplicationDomainNodeAction) => void
}

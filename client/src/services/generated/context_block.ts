import type { GovernanceContext } from './governance_context'

export interface ContextBlock {
  kind?: "context"
  data: GovernanceContext
}

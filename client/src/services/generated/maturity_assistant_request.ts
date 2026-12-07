import type { AssistantHistory } from './assistant_history'
import type { MaturityAssistantScope } from './maturity_assistant_scope'

export interface MaturityAssistantRequest {
  message: string
  conversation_id?: string | null
  history?: AssistantHistory[]
  scope: MaturityAssistantScope
}

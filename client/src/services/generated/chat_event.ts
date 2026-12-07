import type { ChatSource } from './chat_source'

export interface ChatEvent {
  type: "message_started" | "tool_started" | "tool_completed" | "answer_delta" | "sources_updated" | "message_completed" | "message_failed"
  conversation_id: string
  message_id: string
  sequence: number
  text?: string
  tool?: string | null
  sources?: ChatSource[]
  degraded?: boolean
  partial?: boolean
}

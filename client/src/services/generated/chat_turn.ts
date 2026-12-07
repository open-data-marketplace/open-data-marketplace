import type { ChatSource } from './chat_source'

export interface ChatTurn {
  id: string
  request_id?: string | null
  prompt: string
  answer: string
  status: "running" | "completed" | "partial" | "failed" | "cancelled"
  sources: ChatSource[]
  evidence_refs?: string[]
  degraded: boolean
  created_at: string
}

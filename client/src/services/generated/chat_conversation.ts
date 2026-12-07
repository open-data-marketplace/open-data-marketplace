import type { ChatTurn } from './chat_turn'

export interface ChatConversation {
  id: string
  title: string
  created_at: string
  updated_at: string
  turns?: ChatTurn[]
}

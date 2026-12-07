import type { CommentAuthor } from './comment_author'

export interface CommentResponse {
  id: number
  entity_type: "data_product" | "business_term" | "data_asset" | "use_case" | "critical_data_element" | "data_issue"
  entity_id: number
  parent_id: number | null
  author_id: number | null
  author_agent_id?: number | null
  author?: CommentAuthor | null
  author_name: string
  body: string | null
  deleted_at: string | null
  row_version: number
  created_at: string
  updated_at: string
  reply_count: number
  edited: boolean
  can_edit: boolean
  can_reply: boolean
  can_delete: boolean
}

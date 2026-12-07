import type { CommentResponse } from './comment_response'

export interface CommentPage {
  items: CommentResponse[]
  total: number
  comment_count: number
  can_post: boolean
  viewer_id: number
  viewer_name: string
}

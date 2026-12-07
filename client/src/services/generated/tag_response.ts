export interface TagResponse {
  name: string
  slug: string
  description?: string | null
  color?: string | null
  is_active?: boolean
  id: number
  created_at: string
  updated_at: string
}

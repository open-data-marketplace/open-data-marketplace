export interface TagCreate {
  name: string
  slug: string
  description?: string | null
  color?: string | null
  is_active?: boolean
}

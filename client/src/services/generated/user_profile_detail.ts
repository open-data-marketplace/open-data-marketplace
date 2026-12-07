export interface UserProfileDetail {
  id: number
  username: string
  firstname: string
  lastname: string
  display_name: string
  email: string | null
  role: "guest" | "admin" | "central_data_steward" | null
  is_disabled: boolean | null
  last_login_at?: string | null
  updated_at: string | null
}

export interface PublicationOwnerReference {
  id: number
  username: string
  email: string | null
  reference_kind: "username" | "email"
}

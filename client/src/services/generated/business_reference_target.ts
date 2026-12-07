export interface BusinessReferenceTarget {
  id: number
  name: string
  domain_id: number
  domain_name: string
  owner_id: number
  owner_name: string
  visibility: "public" | "private"
}

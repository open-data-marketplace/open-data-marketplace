export interface ConnectionMetadataSample {
  kind: "table" | "view"
  status: "verified" | "limited" | "unavailable" | "access_denied"
  missing_fields?: string[]
}

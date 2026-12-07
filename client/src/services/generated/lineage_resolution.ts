export interface LineageResolution {
  uri: string
  type: string
  status: "Matched" | "Create on import" | "Not found" | "Ambiguous" | "Invalid URI" | "Unauthorized" | "Duplicate reference"
  can_create?: boolean
  source_system_name?: string | null
  asset_id?: number | null
  name?: string | null
}

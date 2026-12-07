export interface BrandingPublic {
  schema_version?: 1
  preset?: "orange" | "blue" | "teal" | "purple" | "slate"
  organization_name?: string
  organization_short_name?: string
  application_name?: string
  browser_title?: string
  logo_alt?: string
  logo?: string | null
  favicon?: string | null
  hero?: string | null
  headline?: string
  introduction?: string
  focal_x?: number
  focal_y?: number
  overlay?: number
  revision?: number
}

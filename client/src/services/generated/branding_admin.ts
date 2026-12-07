import type { BrandingPublic } from './branding_public'
import type { BrandingValues } from './branding_values'

export interface BrandingAdmin {
  current: BrandingPublic
  defaults: BrandingValues
  updated_at: string | null
  updated_by: number | null
}

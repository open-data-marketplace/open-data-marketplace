import type { SodaImportPreviewCheck } from './soda_import_preview_check'

export interface SodaImportPreview {
  catalog_asset_id: number
  checks: SodaImportPreviewCheck[]
}

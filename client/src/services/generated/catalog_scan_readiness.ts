export interface CatalogScanReadiness {
  ready_for_publication_validation: boolean
  assessed_at: string | null
  basis?: "completed_job_catalog_scope"
  publication_validation_required?: true
}

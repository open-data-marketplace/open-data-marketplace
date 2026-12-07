export interface CatalogScanLineage {
  status: "disabled" | "success" | "partial" | "unsupported" | "unavailable" | "permission_denied" | "cancelled" | "error"
  complete?: boolean
}

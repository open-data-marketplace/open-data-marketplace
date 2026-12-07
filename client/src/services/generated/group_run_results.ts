export interface GroupRunResults {
  containers_seen?: number
  containers_excluded?: number
  pending?: number
  conflicts?: number
  assets_discovered?: number
  assets_created?: number
  assets_updated?: number
  assets_unchanged?: number
  domain_changes?: number
}

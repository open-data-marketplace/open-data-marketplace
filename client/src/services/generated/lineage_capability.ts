export interface LineageCapability {
  supported?: boolean
  provider?: string
  label?: string
  granularity?: ("table" | "view" | "collection")[]
  reason?: string
  fixture_available?: boolean
}

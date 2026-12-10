import type { SourceSystemDetailView } from '../../services/sourceSystems'

export function isUnconnectedSyntheticSource(system: SourceSystemDetailView): boolean {
  // A saved connection has a host even if it is disabled or uses anonymous authentication.
  // Catalogue projections omit that evidence, so only the full detail can confirm its absence.
  if (system.catalogueProjection || system.connection_configured || system.credentials_configured)
    return false

  // Older demo sources declare synthetic provenance in their saved name or description.
  return (
    system.source_type === 'synthetic' ||
    [system.name, system.description].some((value) =>
      /^synthetic\b/i.test(value?.trimStart() ?? ''),
    )
  )
}

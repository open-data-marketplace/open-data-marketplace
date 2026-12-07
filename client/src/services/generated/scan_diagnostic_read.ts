export interface ScanDiagnosticRead {
  stage: 'connection' | 'list_catalogs' | 'read_metadata' | 'finalization' | 'execution'
  severity: 'warning' | 'error'
  code: string
  occurrences: number
  message: string
  action: string
}

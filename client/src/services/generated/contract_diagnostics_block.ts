import type { ContractDiagnosticsResponse } from './contract_diagnostics_response'

export interface ContractDiagnosticsBlock {
  kind?: "contract_diagnostics"
  data: ContractDiagnosticsResponse
}

import type { SqlPhaseOutcome } from './sql_phase_outcome'

export interface SqlWarehouseOutcome {
  connector?: "databricks_sql_warehouse"
  phases?: SqlPhaseOutcome[]
}

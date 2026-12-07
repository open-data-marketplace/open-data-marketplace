import type { JsonValue } from './json_value'

export interface MaskingPolicyOption {
  policy_id: string
  version: string
  output_type: string | null
  parameter_schema: Record<string, JsonValue>
}

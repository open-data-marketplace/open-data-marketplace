export interface LogicalDiagramCompletenessWarning {
  code: "hidden_endpoint" | "relationship_ownership_mismatch" | "invalid_attribute_pair"
  message: string
}

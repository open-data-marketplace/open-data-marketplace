export interface LogicalDiagramModel {
  id: number
  name: string
  code: string
  description: string | null
  version: string | null
  status: "draft" | "published" | "retired"
}

export interface DataProductOwnershipTask {
  task_id: number
  id: number
  name: string
  domain_name: string
  status: "pending" | "completed"
  assigned_at: string | null
  completed_at: string | null
}

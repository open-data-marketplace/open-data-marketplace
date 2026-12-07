export interface ExternalLinkRead {
  id: number
  issue_id: number
  action_id: number | null
  external_system: string
  external_identifier: string
  url: string
}

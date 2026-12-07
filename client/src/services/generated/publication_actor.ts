export interface PublicationActor {
  kind: "user" | "external_agent" | "external_application"
  id: number
  name: string | null
}

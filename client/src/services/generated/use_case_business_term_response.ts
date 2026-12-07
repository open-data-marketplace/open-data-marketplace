export interface UseCaseBusinessTermResponse {
  id: number
  name: string
  glossary_id: number
  definition: string
  status: "draft" | "published"
}

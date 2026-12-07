export interface FieldChange {
  field: string
  before?: string | Record<string, string>[] | number | null
  after?: string | Record<string, string>[] | number | null
}

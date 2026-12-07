export interface SodaCatalogChoice {
  id: number
  name: string
  normalized_name: string
  locator?: string | null
  available?: boolean
  conflict?: string | null
}
